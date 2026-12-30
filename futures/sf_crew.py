"""The research crew: independent agents that run in parallel and hand work to
each other through a durable message bus (backend only; no web UI).

    python futures/sf_crew.py run       # run the whole crew (systemd: options-futures-research)
    python futures/sf_crew.py status    # agents, inboxes, recent hand-offs
    python futures/sf_crew.py trace ID  # every hand-off of one research cycle

Agents (AI = Claude through LangChain; the others are deterministic code,
because the numeric engine stays authoritative):

  scout      AI  research.requested -> searches the web for published rules
                 (Claude + web_search tool)                    -> ideas.found
  analyst    AI  research.requested -> small tweaks of the active strategies
                 ideas.found -> turns findings into rule specs (structured
                 output), compiles them to the strategy schema -> candidate.proposed
  validator      candidate.proposed -> schema/data/lock checks, dedupe, library
                 record                                       -> candidate.valid
  tester         candidate.valid -> historical replay with real costs, frozen
                 forward-shadow registration                  -> evidence.ready
                 replay.requested -> builder "Replay" jobs
  explainer  AI  evidence.ready -> plain explanation of the measured numbers,
                 suggestion card, durable approval request    -> suggestion.ready
  reviewer   AI  review.tick (every 15 min) -> watches closed paper trades,
                 automatic pauses and shadow results; on a losing streak or a
                 pause it writes a review and asks for research
                                                  -> review.alert + new cycle
  notifier       suggestion.ready / review.alert / agent.failed -> Telegram

A coordinator turns queued research jobs (cadence every 3 sessions, Research
now, the reviewer) into research.requested messages and closes a cycle when
none of its messages are pending.

How the agents talk: a message has a topic; every agent subscribed to the
topic gets its own copy in its inbox (library.db table agent_messages). An
agent claims messages from its inbox, does its task, and in ONE transaction
marks the message done and posts its outgoing messages. So work flows on as
soon as each piece is ready: while the scout is still searching, the
analyst's tweaks are already being validated and replayed. Each agent has
bounded concurrency (the tester runs one replay at a time: the server has 2 GB).

Reliability: every message has an idempotency key (posting it twice creates it
once); handlers are idempotent (library dedupe by content hash, suggestion
upsert per version, replay registry reuse by name); failures are retried with
backoff (3 attempts) and then marked DEAD and reported; a message whose agent
died is re-claimed after its lease expires; the research pause and the
market-hours guard stop new work. Online text is untrusted data: no agent can
activate a strategy, change policy or reach secrets; approval stays with you
(sf_graph approval workflow / sf_approval).
"""
import argparse
import json
import os
import socket
import sys
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor

if __name__ == "__main__":                      # repo checkout: project_paths lives one level up
    sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import sf_library as L  # noqa: E402
import sf_research as RS
from sf_core import iso

SCHEMA = """
CREATE TABLE IF NOT EXISTS agent_messages(id INTEGER PRIMARY KEY AUTOINCREMENT, idem_key TEXT UNIQUE,
  correlation_id TEXT, topic TEXT, sender TEXT, recipient TEXT, priority INTEGER DEFAULT 5, payload TEXT,
  status TEXT, attempts INTEGER DEFAULT 0, max_attempts INTEGER DEFAULT 3, available_at REAL, claimed_by TEXT,
  heartbeat REAL, created TEXT, finished TEXT, result TEXT, error TEXT, parent_id INTEGER);
CREATE INDEX IF NOT EXISTS am_inbox ON agent_messages(recipient, status, priority, id);
CREATE INDEX IF NOT EXISTS am_corr ON agent_messages(correlation_id, status);
CREATE TABLE IF NOT EXISTS agent_status(name TEXT PRIMARY KEY, worker TEXT, state TEXT, busy INTEGER,
  heartbeat TEXT, processed INTEGER DEFAULT 0, failed INTEGER DEFAULT 0, last TEXT);
"""

AGENTS = {
    "scout": {"topics": ["research.requested"], "concurrency": 1, "ai": True, "research": True,
              "role": "searches the web for published, testable trading rules"},
    "analyst": {"topics": ["research.requested", "ideas.found"], "concurrency": 2, "ai": True, "research": True,
                "role": "turns findings and tweaks into strategy specifications"},
    "validator": {"topics": ["candidate.proposed"], "concurrency": 2, "ai": False, "research": True,
                  "role": "checks schema, data, locks and duplicates; records versions"},
    "tester": {"topics": ["candidate.valid", "replay.requested"], "concurrency": 1, "ai": False, "research": True,
               "role": "replays candidates on recorded sessions; registers forward shadow"},
    "explainer": {"topics": ["evidence.ready"], "concurrency": 2, "ai": True, "research": True,
                  "role": "explains measured results; opens suggestions and approval requests"},
    "reviewer": {"topics": ["review.tick"], "concurrency": 1, "ai": True, "research": False,
                 "role": "watches paper results and pauses; asks for research when needed"},
    "notifier": {"topics": ["suggestion.ready", "review.alert", "agent.failed"], "concurrency": 1, "ai": False,
                 "research": False, "role": "sends Telegram messages"},
}
SUBS = {}
for _n, _a in AGENTS.items():
    for _t in _a["topics"]:
        SUBS.setdefault(_t, []).append(_n)

LEASE_S = 1800            # a RUNNING message whose agent stopped heart-beating is re-claimed after this
BACKOFF_S = (5, 30, 120)


def _now():
    return time.time()


def setup(lib):
    lib.conn().executescript(SCHEMA)


# ------------------------------------------------------------------ the bus

def post(lib, c, topic, payload, corr, sender, key, priority=5, parent=None, max_attempts=3):
    """Post `topic` to every subscribed agent (inside the caller's transaction).
    Idempotent per (correlation, topic, recipient, key)."""
    n = 0
    for rcp in SUBS.get(topic, []):
        cur = c.execute("INSERT OR IGNORE INTO agent_messages(idem_key,correlation_id,topic,sender,recipient,priority,"
                        "payload,status,max_attempts,available_at,created,parent_id) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                        (f"{corr}|{topic}|{rcp}|{key}", corr, topic, sender, rcp, priority,
                         json.dumps(payload, default=str), "QUEUED", max_attempts, _now(), L.now_iso(), parent))
        n += cur.rowcount
    return n


def send(lib, topic, payload, corr, sender, key, priority=5):
    with lib.tx() as c:
        return post(lib, c, topic, payload, corr, sender, key, priority)


def claim(lib, agent, worker, n):
    if n <= 0:
        return []
    t = _now()
    with lib.tx() as c:
        rows = c.execute("SELECT * FROM agent_messages WHERE recipient=? AND ((status='QUEUED' AND available_at<=?) "
                         "OR (status='RUNNING' AND heartbeat<?)) ORDER BY priority, id LIMIT ?",
                         (agent, t, t - LEASE_S, n)).fetchall()
        out = []
        for r in rows:
            c.execute("UPDATE agent_messages SET status='RUNNING', claimed_by=?, heartbeat=?, attempts=attempts+1 "
                      "WHERE id=?", (worker, t, r["id"]))
            m = dict(r)
            m["attempts"] += 1
            m["payload"] = json.loads(m["payload"] or "{}")
            out.append(m)
        return out


def complete(lib, msg, result, outgoing, agent):
    """Mark done and post the agent's outgoing messages in one transaction."""
    with lib.tx() as c:
        for topic, payload, key, prio in outgoing:
            post(lib, c, topic, payload, msg["correlation_id"], agent, key, prio, parent=msg["id"])
        c.execute("UPDATE agent_messages SET status='DONE', finished=?, result=?, error=NULL WHERE id=?",
                  (L.now_iso(), json.dumps(result, default=str), msg["id"]))
        c.execute("UPDATE agent_status SET processed=processed+1, last=? WHERE name=?", (msg["topic"], agent))


def fail(lib, msg, err, agent):
    dead = msg["attempts"] >= msg["max_attempts"]
    with lib.tx() as c:
        if dead:
            c.execute("UPDATE agent_messages SET status='DEAD', finished=?, error=? WHERE id=?",
                      (L.now_iso(), err[-2000:], msg["id"]))
            post(lib, c, "agent.failed", {"agent": agent, "topic": msg["topic"], "message": msg["id"],
                                          "error": err.splitlines()[0][:300] if err else ""},
                 msg["correlation_id"], agent, f"dead:{msg['id']}", 1, parent=msg["id"])
        else:
            back = BACKOFF_S[min(msg["attempts"] - 1, len(BACKOFF_S) - 1)]
            c.execute("UPDATE agent_messages SET status='QUEUED', available_at=?, error=? WHERE id=?",
                      (_now() + back, err[-2000:], msg["id"]))
        c.execute("UPDATE agent_status SET failed=failed+1 WHERE name=?", (agent,))
    return "DEAD" if dead else "RETRY"


def pending(lib, corr):
    return lib.q1("SELECT COUNT(*) n FROM agent_messages WHERE correlation_id=? AND status IN ('QUEUED','RUNNING')",
                  corr)["n"]


# ------------------------------------------------------------------ the crew

class Crew:
    def __init__(self, lib=None, store=None, notify=None, runner=None, discover=None, base_cfg=None, root=None,
                 policy=None, blocked=None, checkpointer=None, review_s=900, poll_s=2.0, explainer=None,
                 reviewer_note=None, specifier=None):
        self.lib = lib or L.Library()
        setup(self.lib)
        self.store, self.notify, self.runner, self.disc_fn = store, notify, runner, discover
        self.base_cfg, self.root, self._policy, self.checkpointer = base_cfg, root, policy, checkpointer
        self.blocked = blocked or (lambda: RS.market_hours_block())
        self.review_s, self.poll_s = review_s, poll_s
        pol = self.policy()
        deps = RS.runtime_deps(pol)
        self.explainer = explainer or deps.get("explainer")
        self.reviewer_note = reviewer_note
        self.specifier = specifier
        if self.reviewer_note is None:
            try:
                import sf_llm
                self.reviewer_note = sf_llm.reviewer_for(pol)
            except ImportError:
                self.reviewer_note = None
        self.worker = f"{socket.gethostname()}:{os.getpid()}"
        self._stop = threading.Event()
        self._threads = []
        self._busy = {n: 0 for n in AGENTS}
        self._lock = threading.Lock()
        with self.lib.tx() as c:
            for n in AGENTS:
                c.execute("INSERT INTO agent_status(name,worker,state,busy,heartbeat) VALUES(?,?,?,?,?) "
                          "ON CONFLICT(name) DO UPDATE SET worker=excluded.worker, state='idle', busy=0",
                          (n, self.worker, "idle", 0, L.now_iso()))

    def policy(self):
        return self._policy or RS.effective_policy(self.lib)

    def paused(self):
        return bool(RS.effective_policy(self.lib).get("research_paused"))

    # -------------------------------------------------------------- cycle context
    def cycle(self, corr):
        st = self.lib.get(f"crew_cycle@{corr}")
        cy = RS.Cycle(self.lib, st["job"], base_cfg=self.base_cfg, store=self.store, runner=self.runner,
                      discover=self.disc_fn, policy=self.policy(), root=self.root, notify=None,
                      explainer=self.explainer)
        return cy, st["plan"]

    # -------------------------------------------------------------- coordinator
    def coordinate(self):
        """Start queued research cycles, hand builder replays to the tester, close finished cycles."""
        if not self.paused() and not self.blocked():
            job = self.lib.claim("research_cycle", self.worker)
            if job:
                self.start_cycle(job)
        if not self.blocked():
            rj = self.lib.claim("replay", self.worker)
            if rj:
                send(self.lib, "replay.requested", {"job": rj}, f"replay:{rj['id']}", "coordinator", "start", 2)
        for corr, jid in list((self.lib.get("crew_open") or {}).items()):
            self.lib.progress(jid, step="crew working", pending=pending(self.lib, corr))
            if pending(self.lib, corr) == 0:
                self.finish_cycle(corr, jid)

    def start_cycle(self, job):
        corr = job["correlation_id"]
        st = self.lib.get(f"crew_cycle@{corr}")
        if not st:                                         # a re-claimed job keeps its original plan
            cy = RS.Cycle(self.lib, job, base_cfg=self.base_cfg, store=self.store, runner=self.runner,
                          discover=self.disc_fn, policy=self.policy(), root=self.root)
            plan = cy.plan()
            st = {"job": job, "plan": plan, "t0": time.time()}
        with self.lib.tx() as c:
            self.lib.put(c, f"crew_cycle@{corr}", st)
            op = self.lib.get("crew_open") or {}
            op[corr] = job["id"]
            self.lib.put(c, "crew_open", op)
            post(self.lib, c, "research.requested", {"cycle": job["idem_key"], "trigger": json.loads(
                job.get("payload") or "{}").get("trigger")}, corr, "coordinator", "start", 3)
        return corr

    def finish_cycle(self, corr, jid):
        rows = self.lib.q("SELECT recipient, topic, status, result, error FROM agent_messages WHERE correlation_id=? "
                          "ORDER BY id", corr)
        res = lambda r: json.loads(r["result"] or "null")  # noqa: E731
        disc = next((res(r)["disc"] for r in rows if r["recipient"] == "scout" and r["status"] == "DONE"),
                    {"status": "no discovery result", "ideas": []})
        accepted = [res(r)["item"] for r in rows if r["recipient"] == "validator" and r["status"] == "DONE"]
        evaluated = [res(r)["item"] for r in rows if r["recipient"] == "tester" and r["status"] == "DONE"
                     and res(r).get("item")]
        results = [x for r in rows if r["recipient"] == "explainer" and r["status"] == "DONE"
                   for x in res(r)["results"]]
        cy, _ = self.cycle(corr)
        st = self.lib.get(f"crew_cycle@{corr}")
        out = cy.finish(disc, accepted, evaluated, results, st["t0"])
        out["crew"] = {"messages": len(rows),
                       "dead": [{"agent": r["recipient"], "topic": r["topic"], "error": (r["error"] or "")[:200]}
                                for r in rows if r["status"] == "DEAD"]}
        self.lib.finish(jid, True, out)
        with self.lib.tx() as c:
            op = self.lib.get("crew_open") or {}
            op.pop(corr, None)
            self.lib.put(c, "crew_open", op)
        return out

    # -------------------------------------------------------------- the agents' tasks
    def handle(self, agent, msg):
        return getattr(self, f"_{agent}")(msg)

    def _scout(self, msg):
        cy, plan = self.cycle(msg["correlation_id"])
        search = RS.provider_status(cy.policy)["search"]
        try:
            if search["provider"] == "anthropic_web" and search.get("configured") and not self.disc_fn \
                    and _has_langchain():
                import sf_llm                                   # AI: Claude searches, the analyst extracts
                findings, sources, usage = sf_llm.discover(plan["queries"], cy.policy, cy.log)
                disc = {"status": search["detail"], "provider": search["provider"], "fixture": False,
                        "findings": findings, "ideas": [], "usage": usage, "queries": plan["queries"],
                        "source_ids": cy.record_sources(sources, plan["queries"], search)}
            else:
                disc = cy.discover(plan)                        # fixture / raw SDK: ideas already extracted
        except Exception as e:  # noqa: BLE001 -- a failed search is reported; the analyst's tweaks continue
            disc = {"error": f"{type(e).__name__}: {e}"[:600], "ideas": [], "source_ids": []}
            cy.log(f"scout: search failed ({disc['error']})")
        out = []
        if disc.get("ideas") or disc.get("findings"):
            out.append(("ideas.found", {"disc": disc}, "found", 2))
        return {"disc": disc}, out

    def _analyst(self, msg):
        cy, plan = self.cycle(msg["correlation_id"])
        if msg["topic"] == "research.requested":
            cands = cy.tune(plan)
            prio = 4
        else:
            disc = dict(msg["payload"]["disc"])
            if disc.get("findings") and not disc.get("ideas"):
                spec = self.specifier
                if spec is None:
                    import sf_llm                               # AI: structured rule extraction
                    spec = lambda f: sf_llm.specify(f, cy.policy)  # noqa: E731
                search = RS.provider_status(cy.policy)["search"]
                disc["ideas"] = cy.record_ideas(spec(disc["findings"]), search)
            cands = cy.specify(plan, disc)
            prio = 3                                            # new ideas before tweaks (shadow budget)
        out = [("candidate.proposed", {"candidate": c}, RS.SS.version_hash(c["body"]), prio) for c in cands]
        return {"candidates": [c["body"].get("name") for c in cands]}, out

    def _validator(self, msg):
        cy, plan = self.cycle(msg["correlation_id"])
        item = cy.validate(plan, [msg["payload"]["candidate"]])[0]
        out = []
        if item.get("version_id") and not item.get("rejected") and not item.get("duplicate_of") \
                and not item.get("proposal_only"):
            out.append(("candidate.valid", {"item": item}, item["version_id"], msg["priority"]))
        return {"item": item}, out

    def _tester(self, msg):
        if msg["topic"] == "replay.requested":
            job = msg["payload"]["job"]
            try:
                r = RS.run_replay_job(self.lib, job)
                self.lib.finish(job["id"], True, r)
            except Exception as e:  # noqa: BLE001
                self.lib.finish(job["id"], False, error=f"{type(e).__name__}: {e}")
                raise
            return {"replay": r}, []
        corr = msg["correlation_id"]
        cy, plan = self.cycle(corr)
        used = self.lib.get(f"crew_replay_s@{corr}", 0)
        item = dict(msg["payload"]["item"])
        if used / 60 > cy.b["replay_minutes_per_cycle"]:
            item["evaluation"] = "deferred: replay budget for this cycle used up"
            return {"item": item}, []
        t0 = time.time()
        ev = cy.shadow(cy.evaluate(plan, [item]))
        with self.lib.tx() as c:
            self.lib.put(c, f"crew_replay_s@{corr}", self.lib.get(f"crew_replay_s@{corr}", 0) + time.time() - t0)
        it = ev[0] if ev else item
        out = [("evidence.ready", {"item": it}, it["version_id"], msg["priority"])] if it.get("evidence") else []
        return {"item": {k: it.get(k) for k in ("name", "version_id", "evaluation", "shadow")}}, out

    def _explainer(self, msg):
        cy, _ = self.cycle(msg["correlation_id"])
        items = cy.explain([msg["payload"]["item"]])
        results = cy.suggest(items)
        import sf_graph as G
        for r in results:
            sg = self.lib.suggestion(r["suggestion"])
            if sg and sg["status"] in ("OPEN", "CONTINUE") and G.available():
                G.ensure_approval(self.lib, r["suggestion"], checkpointer=self.checkpointer)
        out = [("suggestion.ready", r, r["suggestion"], 3) for r in results if r.get("notify")]
        return {"results": results}, out

    def _reviewer(self, msg):
        """Watch closed paper trades and automatic pauses; refresh shadow evidence."""
        pol = self.policy()
        RS.refresh_forward(self.lib, pol, "review", None)
        if self.store is None:
            return {"checked": 0}, []
        cur = self.lib.get("reviewer_cursor", 0)
        rows = self.store.q("SELECT seq, type, mode, payload FROM events WHERE seq>? AND type IN "
                            "('PositionClosed','EntriesPausedAutomatically') ORDER BY seq", cur)
        out, alerts = [], []
        streak_n = int((pol.get("crew") or {}).get("losing_streak", 4))
        for r in rows:
            if r["type"] == "EntriesPausedAutomatically":
                alerts.append({"reason": "entries were paused automatically: "
                               + "; ".join(json.loads(r["payload"]).get("reasons") or []), "mode": r["mode"] or "all",
                               "seq": r["seq"], "trades": 0, "net_rs": 0})
        for mode in ("intraday", "swing"):
            closed = [json.loads(x["payload"]) for x in self.store.q(
                "SELECT payload FROM events WHERE type='PositionClosed' AND mode=? ORDER BY seq DESC LIMIT ?",
                mode, streak_n)]
            nets = [(p.get("result") or {}).get("net_pnl") for p in closed if p.get("status") == "CLOSED"]
            new = any(x["mode"] == mode and x["type"] == "PositionClosed" for x in rows)
            if new and len(nets) == streak_n and all(n is not None and n < 0 for n in nets):
                alerts.append({"reason": f"{streak_n} losing {mode} paper trades in a row", "mode": mode,
                               "trades": streak_n, "net_rs": round(sum(nets), 2), "seq": rows[-1]["seq"]})
        for a in alerts:
            try:
                note = (self.reviewer_note or (lambda f: f["reason"]))(a)
            except Exception as e:  # noqa: BLE001 -- the review note is optional
                note = f"{a['reason']} (review note unavailable: {type(e).__name__})"
            job, created = (None, False) if self.paused() else RS.research_now(self.lib, f"reviewer: {a['reason']}")
            out.append(("review.alert", dict(a, note=note, research_job=job and job["id"], created=created),
                        f"alert:{a['seq']}:{a['mode']}", 2))
        if rows:
            with self.lib.tx() as c:
                self.lib.put(c, "reviewer_cursor", rows[-1]["seq"])
        return {"checked": len(rows), "alerts": len(alerts)}, out

    def _notifier(self, msg):
        p, t = msg["payload"], msg["topic"]
        link = self.policy().get("notifications", {}).get("link", "")
        if t == "suggestion.ready":
            text = (f"Stock futures research: new suggestion '{p.get('name')}' ({p.get('label')} evidence). "
                    f"Review: {link}/{p.get('suggestion')}")
        elif t == "review.alert":
            text = f"Stock futures reviewer: {p.get('note')}"
        else:
            text = f"Stock futures research agent '{p.get('agent')}' gave up on a task: {p.get('error')}"
        if self.notify:
            self.notify(text)
        return {"sent": bool(self.notify), "text": text}, []

    # -------------------------------------------------------------- running
    def _run_one(self, agent, msg):
        self._status(agent, "busy", msg["topic"])
        try:
            result, out = self.handle(agent, msg)
            complete(self.lib, msg, result, out, agent)
        except Exception as e:  # noqa: BLE001 -- recorded, retried with backoff, then DEAD + notified
            fail(self.lib, msg, f"{type(e).__name__}: {e}\n{traceback.format_exc()[-1500:]}", agent)
        finally:
            with self._lock:
                self._busy[agent] -= 1
            self._status(agent, "idle")

    def _status(self, agent, state, current=None):
        try:
            with self.lib.tx() as c:
                c.execute("UPDATE agent_status SET state=?, busy=?, heartbeat=?, worker=? WHERE name=?",
                          (state if state != "busy" else f"busy: {current}", self._busy[agent], L.now_iso(),
                           self.worker, agent))
        except Exception:  # noqa: BLE001 -- status is informational
            pass

    def dispatch(self, agent, pool):
        """Claim as many messages as the agent has free slots and run them in parallel."""
        a = AGENTS[agent]
        if a["research"] and (self.paused() or self.blocked()):
            return 0
        with self._lock:
            free = a["concurrency"] - self._busy[agent]
        msgs = claim(self.lib, agent, self.worker, free)
        for m in msgs:
            with self._lock:
                self._busy[agent] += 1
            pool.submit(self._run_one, agent, m)
        return len(msgs)

    def heartbeat_running(self):
        with self.lib.tx() as c:
            c.execute("UPDATE agent_messages SET heartbeat=? WHERE status='RUNNING' AND claimed_by=?",
                      (_now(), self.worker))

    def tick_review(self):
        b = int(_now() // self.review_s)
        send(self.lib, "review.tick", {"at": L.now_iso()}, "review", "clock", f"tick:{b}", 6)

    def start(self):
        pools = {n: ThreadPoolExecutor(max_workers=a["concurrency"], thread_name_prefix=n) for n, a in AGENTS.items()}
        self._pools = pools

        def agent_loop(n):
            while not self._stop.is_set():
                try:
                    got = self.dispatch(n, pools[n])
                except Exception:  # noqa: BLE001 -- keep the agent alive (e.g. database busy)
                    got = 0
                self._stop.wait(0.05 if got else self.poll_s)

        def coordinator_loop():
            last_review = 0
            while not self._stop.is_set():
                try:
                    self.coordinate()
                    self.heartbeat_running()
                    if _now() - last_review >= self.review_s:
                        self.tick_review()
                        last_review = _now()
                except Exception:  # noqa: BLE001
                    traceback.print_exc()
                self._stop.wait(self.poll_s)
        for n in AGENTS:
            t = threading.Thread(target=agent_loop, args=(n,), name=f"agent-{n}", daemon=True)
            t.start()
            self._threads.append(t)
        t = threading.Thread(target=coordinator_loop, name="coordinator", daemon=True)
        t.start()
        self._threads.append(t)
        return self

    def stop(self, wait=True):
        self._stop.set()
        for t in self._threads:
            t.join(timeout=10)
        for p in getattr(self, "_pools", {}).values():
            p.shutdown(wait=wait)

    def drain(self, timeout=120):
        """Wait until no message is pending and no cycle is open (tests, demo)."""
        end = time.time() + timeout
        while time.time() < end:
            busy = sum(self._busy.values())
            q = self.lib.q1("SELECT COUNT(*) n FROM agent_messages WHERE status IN ('QUEUED','RUNNING')")["n"]
            if not busy and not q and not (self.lib.get("crew_open") or {}) and not self.lib.active_job("research_cycle"):
                return True
            time.sleep(0.1)
        return False


def _has_langchain():
    from importlib import metadata
    try:
        metadata.version("langchain-anthropic")
        return True
    except metadata.PackageNotFoundError:
        return False


# ------------------------------------------------------------------ status (terminal)

def status(lib, limit=25):
    setup(lib)
    agents = lib.q("SELECT * FROM agent_status ORDER BY name")
    inbox = {r["recipient"]: r for r in lib.q(
        "SELECT recipient, SUM(status='QUEUED') queued, SUM(status='RUNNING') running, SUM(status='DEAD') dead, "
        "SUM(status='DONE') done FROM agent_messages GROUP BY recipient")}
    recent = lib.q("SELECT id, correlation_id, topic, sender, recipient, status, attempts, created, finished, error "
                   "FROM agent_messages ORDER BY id DESC LIMIT ?", limit)
    return {"agents": [dict(a, role=AGENTS.get(a["name"], {}).get("role"), ai=AGENTS.get(a["name"], {}).get("ai"),
                            inbox=inbox.get(a["name"])) for a in agents],
            "open_cycles": lib.get("crew_open") or {}, "recent": recent,
            "research_paused": RS.effective_policy(lib).get("research_paused")}


def trace(lib, corr):
    return lib.q("SELECT id, parent_id, topic, sender, recipient, status, attempts, created, finished, "
                 "substr(result,1,200) result, substr(error,1,200) error FROM agent_messages WHERE correlation_id=? "
                 "ORDER BY id", corr)


def _print_status(s):
    print(f"research paused: {s['research_paused']}   open cycles: {list(s['open_cycles']) or 'none'}\n")
    print(f"{'agent':<10} {'AI':<3} {'state':<28} {'queued':>6} {'run':>4} {'done':>5} {'dead':>4}  role")
    for a in s["agents"]:
        ib = a["inbox"] or {}
        print(f"{a['name']:<10} {'yes' if a['ai'] else '':<3} {str(a['state'])[:28]:<28} {ib.get('queued') or 0:>6} "
              f"{ib.get('running') or 0:>4} {ib.get('done') or 0:>5} {ib.get('dead') or 0:>4}  {a['role']}")
    print("\nrecent hand-offs (newest first):")
    for m in s["recent"]:
        print(f"  #{m['id']:<5} {m['created'][5:16]} {m['sender']:>11} -> {m['recipient']:<10} {m['topic']:<19} "
              f"{m['status']:<7} {(m['error'] or '').splitlines()[0][:60] if m['error'] else ''}")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("run")
    st = sub.add_parser("status")
    st.add_argument("--json", action="store_true")
    tr = sub.add_parser("trace")
    tr.add_argument("correlation_id")
    a = ap.parse_args(argv)
    lib = L.Library()
    if a.cmd == "status":
        s = status(lib)
        print(json.dumps(s, indent=1, default=str)) if a.json else _print_status(s)
        return 0
    if a.cmd == "trace":
        for m in trace(lib, a.correlation_id):
            print(json.dumps(m, default=str))
        return 0
    from sf_store import Store
    import sf_api
    try:
        import notify as N
        send_fn = N.send
    except Exception:  # noqa: BLE001
        send_fn = None
    crew = Crew(lib, store=Store(os.environ.get("SF_DB", sf_api.DB_DEFAULT)), notify=send_fn).start()
    print(f"crew running ({', '.join(AGENTS)}) as {crew.worker}", flush=True)
    try:
        while True:
            time.sleep(60)
    except KeyboardInterrupt:
        crew.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
