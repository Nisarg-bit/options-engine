"""LangGraph workflows for strategy research and approval.

Two kinds of durable workflow, each checkpointed in
data/futures/agent_checkpoints.db (SqliteSaver), each on its own thread:

  research  thread "research:<cycle idem key>", one per research cycle
            plan -> discover -> [recover] -> specify -> validate -> evaluate
                 -> shadow -> explain -> suggest -> open_approvals -> finish
            The nodes call the SAME step functions as the plain runner
            (sf_research.Cycle), so both paths behave identically. A crash or
            failed attempt resumes from the last completed node (the job is
            retried by the worker and the graph continues from its checkpoint).
            Discovery failures go to the `recover` node (failure handling) and
            the cycle carries on with tuned candidates only.

  approval  thread "approval:<suggestion id>", one per suggestion
            prepare -> await_approval (durable interrupt) -> apply -> END
            The thread waits for the user for as long as needed (days,
            restarts): the interrupt is stored in the checkpoint. The API
            authenticates the operator server-side and only then resumes the
            thread with the decision. The decision is bound to the exact
            version id, evidence hash and lock changes shown in the request;
            if any changed, the apply step refuses and the thread returns to
            prepare -> await with the new evidence. CONTINUE also returns to
            waiting. Each thread is independent: one waiting approval never
            blocks research or other approvals.

Shadow forward collection is NOT a graph: it is the long-running paper worker
(ShadowSet) plus refresh_forward() in each cycle, so the short research
workflow never waits on it.

Every node writes NodeStarted / NodeCompleted / NodeFailed / NodeWaiting
events into library.db; the backend status endpoint (/api/futures/agents/workflows) reads
those persisted events (it does not need the graph objects).

Requires langgraph>=1.2 and langgraph-checkpoint-sqlite>=3.1 (see
requirements-agents.txt). Without them, sf_research falls back to its plain
runner and the API applies decisions directly; behaviour is the same, only
the checkpoint/resume layer is missing (available() tells which).
"""
import json
import os
import sqlite3
import threading
import time
import uuid
from typing import Any, Dict, List, Optional, TypedDict

import project_paths
import sf_library as L

CHECKPOINTS = os.environ.get("SF_CHECKPOINTS") or os.path.join(project_paths.ROOT, "data", "futures", "agent_checkpoints.db")

RESEARCH_NODES = ["plan", "discover", "recover", "specify", "validate", "evaluate", "shadow", "explain", "suggest",
                  "open_approvals", "finish"]
APPROVAL_NODES = ["prepare", "await_approval", "apply"]
NODE_LABELS = {"plan": "Research planning", "discover": "Online discovery", "recover": "Failure handling",
               "specify": "Specification", "validate": "Schema and data validation",
               "evaluate": "Historical evaluation", "shadow": "Forward shadow registration",
               "explain": "Explanation", "suggest": "Suggestion", "open_approvals": "Open approval requests",
               "finish": "Cycle summary", "prepare": "Prepare approval request",
               "await_approval": "Waiting for your approval", "apply": "Apply the approved action"}


def available():
    """Installed? Checked WITHOUT importing: the paper-trading worker calls
    workflows() for its snapshot and must not load langgraph into memory
    (the server has ~2 GB in total)."""
    from importlib import metadata
    try:
        metadata.version("langgraph")
        metadata.version("langgraph-checkpoint-sqlite")
        return True
    except metadata.PackageNotFoundError:
        return False


# ------------------------------------------------------------------ checkpointer (one per process + path)

_SAVERS, _LOCK = {}, threading.Lock()


def saver(path=None):
    from langgraph.checkpoint.sqlite import SqliteSaver
    path = path or CHECKPOINTS
    with _LOCK:
        if path not in _SAVERS:
            os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
            conn = sqlite3.connect(path, check_same_thread=False, timeout=30)
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA busy_timeout=30000")
            s = SqliteSaver(conn)
            s.setup()
            _SAVERS[path] = s
        return _SAVERS[path]


def _cfg(thread):
    return {"configurable": {"thread_id": thread}}


def _emit(lib, type_, thread, node, payload=None, sid=None, vid=None):
    with lib.tx() as c:
        lib.emit(c, type_, dict(payload or {}, node=node, thread=thread,
                                label=NODE_LABELS.get(node, node)), thread, sid, vid)


def _redact(obj, limit=400):
    """Small, secret-free event payloads: drop long strings and anything key-like."""
    if isinstance(obj, dict):
        return {k: ("[redacted]" if any(s in k.lower() for s in ("key", "token", "secret", "password", "auth"))
                    else _redact(v, limit)) for k, v in list(obj.items())[:40]}
    if isinstance(obj, list):
        return [_redact(v, limit) for v in obj[:20]]
    if isinstance(obj, str) and len(obj) > limit:
        return obj[:limit] + "..."
    return obj


def _node(lib, name, fn, summary=None):
    """Wrap a node: persisted start/complete/fail events around the step."""
    def run(state):
        thread = state["thread"]
        _emit(lib, "NodeStarted", thread, name, {"attempt_at": L.now_iso()})
        t0 = time.time()
        try:
            out = fn(state) or {}
        except Exception as e:
            from langgraph.errors import GraphInterrupt
            if isinstance(e, GraphInterrupt):
                raise
            _emit(lib, "NodeFailed", thread, name, {"error": f"{type(e).__name__}: {e}"[:600],
                                                    "seconds": round(time.time() - t0, 2)})
            raise
        info = summary(out) if summary else {}
        _emit(lib, "NodeCompleted", thread, name, dict(_redact(info), seconds=round(time.time() - t0, 2)))
        return out
    return run


# ------------------------------------------------------------------ research graph

def _transient(e):
    """Retry timeouts, lost connections and service errors; never programming or
    validation errors (those would fail the same way again)."""
    return not isinstance(e, (ValueError, TypeError, KeyError, IndexError, AttributeError, AssertionError,
                              NameError, ImportError, PermissionError))


class ResearchState(TypedDict, total=False):
    thread: str
    job: Dict[str, Any]
    started: float
    plan: Dict[str, Any]
    disc: Dict[str, Any]
    cands: List[Dict[str, Any]]
    accepted: List[Dict[str, Any]]
    evaluated: List[Dict[str, Any]]
    results: List[Dict[str, Any]]
    approvals: List[str]
    summary: Dict[str, Any]


def research_graph(lib, deps, checkpointer=None):
    """deps: kwargs for sf_research.Cycle (store, runner, discover, policy, root,
    notify, explainer, base_cfg). Objects stay in this closure; the checkpointed
    state holds only small JSON data and artifact ids."""
    from langgraph.graph import END, START, StateGraph
    from langgraph.types import RetryPolicy
    import sf_research as RS

    def cycle(state):
        return RS.Cycle(lib, state["job"], **deps)

    def plan(s):
        return {"plan": cycle(s).plan(), "started": s.get("started") or time.time()}

    def discover(s):
        try:
            d = cycle(s).discover(s["plan"])
        except Exception as e:  # noqa: BLE001 -- routed to the recover node, the cycle continues
            d = {"error": f"{type(e).__name__}: {e}"[:600], "ideas": [], "source_ids": []}
        return {"disc": d}

    def recover(s):
        cy = cycle(s)
        cy.log(f"discovery failed ({s['disc'].get('error')}); continuing with tuned candidates only")
        return {"disc": dict(s["disc"], recovered=True)}

    def specify(s):
        cy = cycle(s)
        return {"cands": cy.tune(s["plan"]) + cy.specify(s["plan"], s["disc"])}

    def validate(s):
        return {"accepted": cycle(s).validate(s["plan"], s["cands"])}

    def evaluate(s):
        return {"evaluated": cycle(s).evaluate(s["plan"], s["accepted"])}

    def shadow(s):
        return {"evaluated": cycle(s).shadow(s["evaluated"])}

    def explain(s):
        return {"evaluated": cycle(s).explain(s["evaluated"])}

    def suggest(s):
        return {"results": cycle(s).suggest(s["evaluated"])}

    def open_approvals(s):
        ids = []
        for r in s.get("results") or []:
            sg = lib.suggestion(r["suggestion"])
            if sg and sg["status"] in ("OPEN", "CONTINUE"):
                ensure_approval(lib, r["suggestion"], checkpointer=checkpointer)
                ids.append(r["suggestion"])
        return {"approvals": ids}

    def finish(s):
        t0 = s.get("started") or time.time()
        return {"summary": cycle(s).finish(s["disc"], s["accepted"], s["evaluated"], s["results"], t0)}

    g = StateGraph(ResearchState)
    retry = RetryPolicy(max_attempts=int(os.environ.get("SF_GRAPH_RETRY_ATTEMPTS", "3")),
                        initial_interval=float(os.environ.get("SF_GRAPH_RETRY_S", "2.0")), backoff_factor=3.0,
                        retry_on=_transient)
    summ = {
        "plan": lambda o: {"queries": len(o["plan"]["queries"]), "active": len(o["plan"]["active"])},
        "discover": lambda o: {"provider": o["disc"].get("provider"), "fixture": o["disc"].get("fixture"),
                               "ideas": len(o["disc"].get("ideas") or []), "error": o["disc"].get("error"),
                               "status": o["disc"].get("status")},
        "recover": lambda o: {"continued_without_discovery": True},
        "specify": lambda o: {"candidates": len(o["cands"]),
                              "names": [c["body"].get("name") for c in o["cands"]]},
        "validate": lambda o: {"accepted": sum(1 for a in o["accepted"] if a.get("version_id") and not a.get("rejected")),
                               "rejected": sum(1 for a in o["accepted"] if a.get("rejected")),
                               "duplicates": sum(1 for a in o["accepted"] if a.get("duplicate_of"))},
        "evaluate": lambda o: {"evaluated": [{"name": e.get("name"), "label": (e.get("evidence") or {}).get("label"),
                                              "note": e.get("evaluation")} for e in o["evaluated"]]},
        "shadow": lambda o: {"shadow": [{"name": e.get("name"), "shadow": e.get("shadow")} for e in o["evaluated"]]},
        "explain": lambda o: {"explained": sum(1 for e in o["evaluated"] if (e.get("evidence") or {}).get("explanation"))},
        "suggest": lambda o: {"suggestions": [{"id": r["suggestion"], "name": r["name"], "label": r["label"]}
                                              for r in o["results"]]},
        "open_approvals": lambda o: {"waiting": o["approvals"]},
        "finish": lambda o: {"minutes": o["summary"].get("minutes")},
    }
    fns = dict(plan=plan, discover=discover, recover=recover, specify=specify, validate=validate, evaluate=evaluate,
               shadow=shadow, explain=explain, suggest=suggest, open_approvals=open_approvals, finish=finish)
    for n in RESEARCH_NODES:
        g.add_node(n, _node(lib, n, fns[n], summ[n]),
                   retry_policy=retry if n in ("plan", "specify", "evaluate", "suggest") else None)
    g.add_edge(START, "plan")
    g.add_edge("plan", "discover")
    g.add_conditional_edges("discover", lambda s: "recover" if s["disc"].get("error") else "specify",
                            ["recover", "specify"])
    g.add_edge("recover", "specify")
    for a, b in zip(RESEARCH_NODES[3:], RESEARCH_NODES[4:]):
        g.add_edge(a, b)
    g.add_edge("finish", END)
    return g.compile(checkpointer=checkpointer or saver())


def run_research(lib, job, checkpointer=None, **deps):
    """Run (or resume) one cycle's graph. Same job -> same thread: a retry after a
    crash continues from the last completed node instead of starting over."""
    thread = f"research:{job['idem_key']}"
    graph = research_graph(lib, deps, checkpointer)
    cfg = _cfg(thread)
    st = graph.get_state(cfg)
    if st.next:                                     # an earlier attempt stopped mid-way: resume it
        _emit(lib, "NodeStarted", thread, "recover", {"resumed_from": list(st.next), "attempt_at": L.now_iso()})
        _emit(lib, "NodeCompleted", thread, "recover", {"resumed_from": list(st.next),
                                                        "detail": "resumed from the last checkpoint"})
        out = graph.invoke(None, cfg, durability="sync")
    elif st.values.get("summary"):                  # already finished (duplicate delivery)
        return st.values["summary"]
    else:
        out = graph.invoke({"thread": thread, "job": dict(job), "started": time.time()}, cfg, durability="sync")
    return out["summary"]


# ------------------------------------------------------------------ approval graph

class ApprovalState(TypedDict, total=False):
    thread: str
    suggestion_id: str
    request: Dict[str, Any]
    decision: Dict[str, Any]
    result: Dict[str, Any]
    error: Optional[str]
    history: List[Dict[str, Any]]


ACTIONS = ("REPLACE", "ALONGSIDE", "CONTINUE", "DISMISS", "EDIT_COPY", "DISABLE", "ARCHIVE")


def approval_graph(lib, apply_fn, checkpointer=None):
    """apply_fn(suggestion_id, decision, actor) -> (ok, result) does the actual,
    deterministic work (sf_approval.apply_decision)."""
    from langgraph.graph import END, START, StateGraph
    from langgraph.types import interrupt

    def prepare(s):
        sg = lib.suggestion(s["suggestion_id"])
        if sg is None:
            raise KeyError(f"no suggestion {s['suggestion_id']}")
        ev = sg["evidence"] or {}
        return {"request": {"suggestion_id": sg["id"], "strategy_id": sg["strategy_id"],
                            "version_id": sg["version_id"], "evidence_hash": sg["evidence_hash"],
                            "lock_changes": [lc.get("lock") for lc in sg["lock_changes"] or []],
                            "title": sg["title"], "kind": sg["kind"], "label": ev.get("label"),
                            "prepared_at": L.now_iso()}}

    def await_approval(s):
        # Durable pause. Nothing before interrupt() has side effects (the node
        # re-runs from the top when resumed), except the idempotent event below.
        req = s["request"]
        seen = lib.q1("SELECT seq FROM events WHERE type='NodeWaiting' AND correlation_id=? AND payload LIKE ?",
                      s["thread"], f'%"{req["evidence_hash"]}"%')
        if not seen:
            _emit(lib, "NodeWaiting", s["thread"], "await_approval",
                  {"evidence_hash": req["evidence_hash"], "version_id": req["version_id"], "title": req["title"],
                   "error": s.get("error")}, req["strategy_id"], req["version_id"])
        decision = interrupt(dict(req, previous_error=s.get("error")))
        return {"decision": decision}

    def apply(s):
        d, req = s["decision"] or {}, s["request"]
        act = (d.get("action") or "").upper()
        hist = list(s.get("history") or [])
        if act == "REFRESH":                         # the suggestion's evidence moved on: re-prepare, no decision
            return {"result": None, "error": None, "history": hist}
        if act not in ACTIONS:
            err = f"unknown action {act!r}"
        elif d.get("version_id") and d["version_id"] != req["version_id"]:
            err = "this decision was made for a different version: review the current version and decide again"
        elif act in ("REPLACE", "ALONGSIDE") and d.get("evidence_hash") != req["evidence_hash"]:
            err = "the evidence changed after you opened it: review the new evidence and approve again"
        elif act in ("REPLACE", "ALONGSIDE") and sorted(d.get("lock_changes_approved") or []) != sorted(req["lock_changes"]):
            err = ("the lock changes approved do not match the lock changes this version needs: "
                   + (", ".join(req["lock_changes"]) or "none"))
        else:
            ok, res = apply_fn(s["suggestion_id"], dict(d, evidence_hash=req["evidence_hash"]), d.get("actor"))
            hist.append({"action": act, "actor": d.get("actor"), "at": L.now_iso(), "ok": ok,
                         "idem": d.get("idem")})
            if ok:
                return {"result": res if isinstance(res, dict) else {"result": res}, "error": None, "history": hist}
            err = str(res)
        hist.append({"action": act, "actor": d.get("actor"), "at": L.now_iso(), "ok": False, "error": err,
                     "idem": d.get("idem")})
        return {"result": None, "error": err, "history": hist}

    def after_apply(s):
        if s.get("error"):
            return "prepare"                         # refused: re-read the evidence and wait again
        if (s["decision"].get("action") or "").upper() in ("CONTINUE", "REFRESH"):
            return "prepare"                         # keep collecting evidence; still awaiting a decision
        return END

    g = StateGraph(ApprovalState)
    g.add_node("prepare", _node(lib, "prepare", prepare, lambda o: {"version_id": o["request"]["version_id"],
                                                                   "evidence_hash": o["request"]["evidence_hash"]}))
    g.add_node("await_approval", _node(lib, "await_approval", await_approval,
                                       lambda o: {"action": (o.get("decision") or {}).get("action"),
                                                  "actor": (o.get("decision") or {}).get("actor")}))
    g.add_node("apply", _node(lib, "apply", apply, lambda o: {"ok": not o.get("error"), "error": o.get("error"),
                                                             "result": o.get("result")}))
    g.add_edge(START, "prepare")
    g.add_edge("prepare", "await_approval")
    g.add_edge("await_approval", "apply")
    g.add_conditional_edges("apply", after_apply, ["prepare", END])
    return g.compile(checkpointer=checkpointer or saver())


def _noop_apply(*a):
    return False, "no apply function in this context"


def ensure_approval(lib, suggestion_id, apply_fn=None, checkpointer=None):
    """Start the suggestion's approval thread if it is not already waiting.
    Idempotent: a waiting thread is left alone."""
    graph = approval_graph(lib, apply_fn or _noop_apply, checkpointer)
    thread = f"approval:{suggestion_id}"
    cfg = _cfg(thread)
    st = graph.get_state(cfg)
    if st.next:                                      # waiting (or stopped mid-way: continue it)
        if any(t.interrupts for t in st.tasks):
            return thread
        graph.invoke(None, cfg, durability="sync")
        return thread
    graph.invoke({"thread": thread, "suggestion_id": suggestion_id, "history": (st.values or {}).get("history") or []},
                 cfg, durability="sync")
    return thread


def pending_request(lib, suggestion_id, checkpointer=None):
    """The interrupt payload the thread is waiting on (None when not waiting)."""
    graph = approval_graph(lib, _noop_apply, checkpointer)
    st = graph.get_state(_cfg(f"approval:{suggestion_id}"))
    for t in st.tasks:
        for i in t.interrupts:
            return i.value
    return None


def decide(lib, suggestion_id, decision, actor, apply_fn, checkpointer=None):
    """Resume the suggestion's approval thread with the user's decision.
    CALL ONLY AFTER the operator was authenticated server-side (sf_api). The
    actor written into the decision is the authenticated one, never the
    client's. Returns (ok, result_or_error)."""
    from langgraph.types import Command
    if lib.suggestion(suggestion_id) is None:
        return False, "no such suggestion"
    ensure_approval(lib, suggestion_id, apply_fn, checkpointer)
    graph = approval_graph(lib, apply_fn, checkpointer)
    cfg = _cfg(f"approval:{suggestion_id}")
    idem = str(decision.get("idem") or uuid.uuid4().hex)
    done = lib.get(f"decision:{idem}")
    if done is not None:                             # the same request delivered twice
        return done["ok"], done["result"]
    req = pending_request(lib, suggestion_id, checkpointer)
    if req and req["evidence_hash"] != lib.suggestion(suggestion_id)["evidence_hash"]:
        # New evidence arrived while waiting: re-prepare the request first, so a
        # decision made on the CURRENT evidence is checked against it.
        graph.invoke(Command(resume={"action": "REFRESH"}), cfg, durability="sync")
    out = graph.invoke(Command(resume=dict(decision, actor=actor, idem=idem, at=L.now_iso())), cfg,
                       durability="sync")
    last = (out.get("history") or [{}])[-1]
    if last.get("idem") != idem:
        return False, "the decision was not applied (workflow did not reach the apply step)"
    ok = bool(last.get("ok"))
    res = out.get("result") if ok else last.get("error")
    if ok and (decision.get("action") or "").upper() == "CONTINUE":
        res = {"status": "CONTINUE"}
    with lib.tx() as c:
        lib.put(c, f"decision:{idem}", {"ok": ok, "result": res})
    return ok, res


def thread_states(lib, checkpointer=None):
    """Current checkpoint state of every workflow thread (for the view)."""
    s = checkpointer or saver()
    seen, out = set(), []
    for cp in s.list(None):
        t = cp.config["configurable"]["thread_id"]
        if t in seen:
            continue
        seen.add(t)
        out.append({"thread": t, "checkpoint_id": cp.config["configurable"].get("checkpoint_id"),
                    "step": (cp.metadata or {}).get("step"), "at": cp.checkpoint.get("ts")})
    return out


# ------------------------------------------------------------------ backend workflow status (from persisted events; no web page)

def workflows(lib, store=None, limit=12):
    """Research and approval runs plus the trading pipeline, from persisted events."""
    rows = lib.q("SELECT * FROM events WHERE type IN ('NodeStarted','NodeCompleted','NodeFailed','NodeWaiting') "
                 "ORDER BY seq DESC LIMIT 4000")
    runs = {}
    for r in reversed(rows):
        p = json.loads(r["payload"] or "{}")
        th = r["correlation_id"] or p.get("thread")
        run = runs.setdefault(th, {"thread": th, "kind": th.split(":", 1)[0], "nodes": {}, "first": r["at"],
                                   "last": r["at"], "status": "running"})
        run["last"] = r["at"]
        n = run["nodes"].setdefault(p.get("node"), {"node": p.get("node"), "label": p.get("label"), "status": "pending",
                                                    "events": []})
        st = {"NodeStarted": "running", "NodeCompleted": "done", "NodeFailed": "failed",
              "NodeWaiting": "waiting"}[r["type"]]
        if not (st == "running" and n["status"] == "waiting"):
            n["status"] = st
        n["events"] = (n["events"] + [{"type": r["type"], "at": r["at"], "payload": p}])[-6:]
    for run in runs.values():
        ns = run["nodes"]
        if run["kind"] == "research":
            run["status"] = ("done" if ns.get("finish", {}).get("status") == "done" else
                             "failed" if any(x["status"] == "failed" for x in ns.values()) else "running")
            if run["status"] == "failed" and any(x["status"] == "running" for x in ns.values()):
                run["status"] = "running"
        else:
            sid = run["thread"].split(":", 1)[1]
            sg = lib.suggestion(sid)
            run["suggestion"] = {k: sg.get(k) for k in ("id", "title", "status", "version_id", "kind")} if sg else None
            last_apply = ns.get("apply", {})
            if ns.get("await_approval", {}).get("status") == "waiting" or \
                    (sg and sg["status"] in ("OPEN", "CONTINUE") and last_apply.get("status") != "running"):
                run["status"] = "waiting"
            elif last_apply.get("status") == "done":
                run["status"] = "done"
            if run["status"] == "waiting":
                ns.setdefault("await_approval", {"node": "await_approval", "label": NODE_LABELS["await_approval"],
                                                 "events": []})["status"] = "waiting"
    research = sorted([r for r in runs.values() if r["kind"] == "research"], key=lambda r: r["last"], reverse=True)
    approvals = sorted([r for r in runs.values() if r["kind"] == "approval"],
                       key=lambda r: (r["status"] != "waiting", r["last"]), reverse=False)
    approvals = [a for a in approvals if a["status"] == "waiting"] + \
        sorted([a for a in approvals if a["status"] != "waiting"], key=lambda r: r["last"], reverse=True)
    job = lib.active_job("research_cycle")
    pol = __import__("sf_research").effective_policy(lib)
    return {"graph_runtime": available(), "checkpoints": os.path.relpath(CHECKPOINTS, project_paths.ROOT),
            "research_nodes": [{"node": n, "label": NODE_LABELS[n]} for n in RESEARCH_NODES],
            "approval_nodes": [{"node": n, "label": NODE_LABELS[n]} for n in APPROVAL_NODES],
            "research": research[:limit], "approvals": approvals[:limit * 2],
            "queued_job": {k: job.get(k) for k in ("id", "status", "created", "idem_key")} if job else None,
            "research_paused": pol.get("research_paused"),
            "trading": trading_pipeline(store, limit) if store is not None else None}


TRADING_STAGES = [("market", "Market direction"), ("sector", "Sector qualification"), ("stock", "Stock ranking"),
                  ("verification", "Verification"), ("entry", "Entry"), ("monitoring", "Monitoring"), ("exit", "Exit")]
_T_TYPE = {"ScanRequested": "market", "RegimeClassified": "market", "SectorsRanked": "sector",
           "CandidatesRanked": "stock", "VerificationResult": "verification", "CandidateVerified": "verification",
           "CandidateRejected": "verification", "EntryApprovalRequested": "entry", "EntryOrderSubmitted": "entry",
           "OrderFilled": "entry", "PositionOpened": "entry", "ExitPlanActivated": "monitoring",
           "TrailingStopMoved": "monitoring", "ProfitLockMoved": "monitoring", "QuoteStale": "monitoring", "MonitorError": "monitoring",
           "ExitIntent": "exit", "ExitClaimed": "exit", "ExitOrderSubmitted": "exit", "PositionClosed": "exit",
           "ExitUnresolved": "exit"}
_T_STOP = {"market_regime": "market", "sector_ranking": "sector", "stock_screening": "stock",
           "verification": "verification", "entry": "entry"}


def trading_pipeline(store, limit=12):
    """Recent scans of the paper-trading agents as a stage pipeline (market ->
    sector -> stock -> verification -> entry -> monitoring -> exit), with each
    stage's status and evidence. Read-only."""
    c = store.con()
    scans = c.execute("SELECT scan_id, mode, MIN(event_time) t FROM events WHERE type='ScanRequested' "
                      "GROUP BY scan_id ORDER BY t DESC LIMIT ?", (limit,)).fetchall()
    out = []
    for s in scans:
        sid, mode, t = s[0], s[1], s[2]
        evs = c.execute("SELECT type, trade_id, event_time, payload FROM events WHERE scan_id=? ORDER BY seq",
                        (sid,)).fetchall()
        trades = {e[1] for e in evs if e[1]}
        if trades:
            q = ",".join("?" * len(trades))
            evs = list(evs) + c.execute(f"SELECT type, trade_id, event_time, payload FROM events WHERE trade_id IN ({q}) "
                                        "AND (scan_id IS NULL OR scan_id<>?) ORDER BY seq", (*trades, sid)).fetchall()
        st = {k: {"stage": k, "label": lab, "status": "pending", "events": []} for k, lab in TRADING_STAGES}
        result, stopped = "running", False
        for typ, _tid, et, pl in evs:
            p = json.loads(pl) if pl else {}
            if typ == "ScanStopped":
                k = _T_STOP.get(p.get("stage"), "market")
                st[k]["status"] = "stopped"
                st[k]["events"].append({"type": typ, "at": et, "reason": p.get("reason")})
                result = f"stopped at {st[k]['label'].lower()}"
                stopped = True
                continue
            k = _T_TYPE.get(typ)
            if not k or stopped:            # e.g. an empty CandidatesRanked written after the stop
                continue
            st[k]["status"] = "failed" if typ in ("ExitUnresolved", "MonitorError") else \
                ("done" if st[k]["status"] != "stopped" else "stopped")
            st[k]["events"] = (st[k]["events"] + [{"type": typ, "at": et, "detail": _redact(
                {x: p.get(x) for x in ("regime", "permitted", "symbol", "status", "reason", "direction", "price",
                                       "net_pnl", "exit_reason", "rank") if x in p})}])[-5:]
            if typ == "PositionClosed":
                result = "closed"
            elif typ == "PositionOpened" and result == "running":
                result = "position open"
        if result == "position open":
            st["monitoring"]["status"] = "running" if st["monitoring"]["status"] == "pending" else st["monitoring"]["status"]
        out.append({"scan_id": sid, "mode": mode, "at": t, "result": result, "stages": list(st.values()),
                    "trades": sorted(trades)})
    return out
