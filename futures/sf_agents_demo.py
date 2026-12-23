"""Local, offline demo of the research crew (no API key, no network, no cost).

    python futures/sf_agents_demo.py              # run the demo, print what happened
    python futures/sf_agents_demo.py --serve 8770 # ...then open the dashboard on it

In a throw-away folder (or --root DIR) it:
  1. Paper-trades one SYNTHETIC session with the real engine (sf_fixtures).
  2. Runs the crew (sf_crew): scout, analyst, validator, tester, explainer,
     reviewer and notifier work in parallel and pass messages to each other.
     FIXTURE search (canned sources), MOCK model (labelled template text),
     SYNTHETIC replays (the first one fails once, to show a retry).
  3. Shows the approval requests the explainer opened (durable interrupts).
  4. Simulates a restart: a separate Python process resumes one approval.
  5. Feeds 4 losing paper trades: the reviewer alerts and wakes the crew.
  6. Prints the crew status table.

Nothing here touches data/ in the repository or any real account.
"""
import argparse
import json
import os
import secrets
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)


def setup_env(root):
    os.makedirs(os.path.join(root, "data", "futures"), exist_ok=True)
    os.environ.update({
        "OPTIONS_ENGINE_ROOT": root,
        "SF_LIBRARY": os.path.join(root, "data", "futures", "library.db"),
        "SF_DB": os.path.join(root, "data", "futures", "futures.db"),
        "SF_CHECKPOINTS": os.path.join(root, "data", "futures", "agent_checkpoints.db"),
        "SF_SNAPSHOT": os.path.join(root, "data", "futures", "snapshot.json"),
        "SF_SEARCH_PROVIDER": "fixture", "SF_LLM_PROVIDER": "mock", "SF_GRAPH_RETRY_S": "0.05"})
    os.environ.pop("ANTHROPIC_API_KEY", None)          # the demo never calls a paid API
    for d in (HERE, REPO):
        if d not in sys.path:
            sys.path.insert(0, d)


def fake_runner(fail_times=0):
    """SYNTHETIC replay results (deterministic), labelled as such in the registry name."""
    state = {"n": 0}

    def run(name, cfg, sessions, purpose, window="research"):
        state["n"] += 1
        if state["n"] <= fail_times:
            raise TimeoutError("SIMULATED: replay worker lost")
        import sf_metrics as M
        seed = sum(map(ord, name)) % 7
        rows = []
        for i, s in enumerate(sessions):
            for k in range(1 + (seed + i) % 3):
                net = (420 - 90 * ((seed + k + i) % 5))
                rows.append({"mode": cfg["strategy_ref"]["mode"], "direction": "LONG", "class": "settled",
                             "net_pnl": float(net), "gross_pnl": float(net + 60), "costs": 60.0,
                             "opened_at": f"{s}T10:05:00+05:30", "closed_at": f"{s}T14:40:00+05:30",
                             "entry_avg": 100.0, "closed_units": 100, "trade_id": f"SYN-{name}-{s}-{k}"})
        return {"name": f"SYNTHETIC-{name}", "status": "DONE", "trades": rows, "metrics": M.by_mode_direction(rows),
                "stressed_metrics": M.by_mode_direction(M.stressed(rows)), "config_hash": "synthetic",
                "data": {"data_sha256": "synthetic"}, "code": {"code_sha256": "demo"},
                "costs": cfg["shared"]["costs"], "fill_policy": cfg["shared"]["fill_policy"]}
    return run


def trade_fixture_session(root):
    import sf_api
    import sf_fixtures as F
    from sf_cli import replay
    from sf_core import ReplayClock, ist
    from sf_data import FixtureData
    from sf_engine import Engine
    from sf_store import Store
    sc = F.bullish()
    day = sc.sessions[0]
    store = Store(os.environ["SF_DB"])
    clock = ReplayClock(ist(day, "09:15"))
    e = Engine(store, FixtureData(sc.build()), clock, F.demo_config(), env="fixture", modes=("intraday",))
    replay(e, clock, [day])
    return store, e, sf_api


def child_approve(root, sg_id):
    """Runs in a NEW process: read the waiting interrupt from disk and resume it."""
    setup_env(root)
    from datetime import datetime
    import sf_approval as AP
    import sf_fixtures as F
    import sf_graph as G
    import sf_library as L
    from sf_core import IST
    from sf_store import Store
    lib, store = L.Library(), Store(os.environ["SF_DB"])
    req = G.pending_request(lib, sg_id)
    print(f"  [new process {os.getpid()}] found the waiting request for {req['title']!r} "
          f"(version {req['version_id']}, evidence {req['evidence_hash'][:10]}...)")
    ok, res = G.decide(lib, sg_id, {"action": "ALONGSIDE", "version_id": req["version_id"],
                                     "evidence_hash": req["evidence_hash"], "lock_changes_approved": req["lock_changes"],
                                     "idem": "demo-approve-1"}, "demo-operator",
                       lambda sg, d, actor: AP.apply_decision(lib, store, F.demo_config(), datetime.now(IST), sg, d,
                                                              actor, None, L.load_policy()))
    print(f"  [new process] decision applied: ok={ok} -> {json.dumps(res, default=str)[:160]}")


def run(root):
    setup_env(root)
    import sf_crew as C
    import sf_fixtures as F
    import sf_graph as G
    import sf_library as L
    import sf_research as RS
    from datetime import datetime
    from sf_core import IST
    print(f"demo folder: {root}\n")
    print("1) paper-trading one SYNTHETIC session with the real engine ...")
    store, engine, sf_api = trade_fixture_session(root)
    print(f"   {len(store.trades())} paper trade(s), {len(store.q('SELECT 1 FROM events'))} events\n")

    lib = L.Library()
    L.import_templates(lib, F.demo_config())
    RS.complete_sessions = lambda mode, root=None: [{"session": s, "complete": True, "parts": {}}
                                                     for s in ("2026-11-18", "2026-11-19", "2026-11-20")]
    sent = []
    flaky = fake_runner(fail_times=1)            # the first replay fails once: watch the tester retry
    crew = C.Crew(lib, store=store, notify=sent.append, base_cfg=F.demo_config(), runner=flaky,
                  policy=L.load_policy(), blocked=lambda: False, poll_s=0.05, review_s=3600)
    C.BACKOFF_S = (0.2, 0.2, 0.2)                # demo only: retry quickly
    crew.start()
    try:
        print("2) research cycle: the crew works in parallel (FIXTURE search, MOCK model, SYNTHETIC replays) ...")
        job, _ = RS.research_now(lib, "demo")
        crew.drain(120)
        hops = C.trace(lib, job["correlation_id"])
        print(f"   {len(hops)} hand-offs; first ones in order:")
        for m in hops[:14]:
            extra = f" (attempts {m['attempts']})" if m["attempts"] > 1 else ""
            print(f"   #{m['id']:<3} {m['sender']:>11} -> {m['recipient']:<10} {m['topic']:<19} {m['status']}{extra}")
        res = json.loads(lib.q1("SELECT result FROM jobs WHERE id=?", job["id"])["result"])
        for r in res["results"]:
            print(f"   suggestion {r['suggestion']}: {r['name']} [{r['label']}]")
        print(f"   Telegram texts the notifier would send: {len(sent)}\n")

        print("3) approval requests waiting for you (opened by the explainer):")
        waiting = [r["suggestion"] for r in res["results"] if G.pending_request(lib, r["suggestion"])]
        for w in waiting:
            print(f"   {w} waiting: {lib.suggestion(w)['title']}")
        print()
        if waiting:
            print("4) simulated restart: a separate process resumes the first approval ...")
            p = subprocess.run([sys.executable, os.path.abspath(__file__), "--root", root, "--child-approve",
                                waiting[0]], capture_output=True, text=True, timeout=300)
            print(p.stdout.rstrip() or p.stderr[-2000:])
            act = json.loads(store.control("active_strategies") or "[]")
            print("   active strategies now:", ", ".join(f"{a['mode']}#{a['priority']} {a['name']}" for a in act))
            print()

        print("5) the reviewer notices 4 losing paper trades in a row and wakes the crew ...")
        now = datetime.now(IST)
        with store.tx() as c:
            for i in range(4):
                store.emit(c, "PositionClosed", "demo", now, {"status": "CLOSED", "result": {"net_pnl": -250.0 - i}},
                           mode="intraday", trade_id=f"demo-loss-{i}", event_id=f"closed:demo-loss-{i}")
        C.send(lib, "review.tick", {"at": "demo"}, "review", "demo", "tick:demo-step-5")
        time.sleep(1)
        crew.drain(120)
        alert = lib.q1("SELECT payload FROM agent_messages WHERE topic='review.alert' ORDER BY id DESC LIMIT 1")
        if alert:
            a = json.loads(alert["payload"])
            print(f"   reviewer -> notifier: {a['note']}")
            print(f"   reviewer -> coordinator: research job {a['research_job']} "
                  f"({'new' if a['created'] else 'already queued'}), now finished by the crew")
        print()
    finally:
        crew.stop()
    s = C.status(lib)
    print("6) crew status (python futures/sf_crew.py status):")
    C._print_status(s)
    sf_api.write_snapshot(store, engine)


def serve(root, port):
    setup_env(root)
    token = secrets.token_urlsafe(12)
    os.environ["DASH_TOKEN"] = token                   # local demo only, never a real credential
    for k in ("DASH_USER", "DASH_PASS"):
        os.environ.pop(k, None)
    for d in ("service", "quant", "pipeline", "strategy", "signals", "tracking", "research", "tools"):
        sys.path.insert(0, os.path.join(REPO, d))
    import shutil
    site = os.path.join(root, "site")                  # the API serves ROOT/site (a copy of firebase/public)
    shutil.rmtree(site, ignore_errors=True)
    shutil.copytree(os.path.join(REPO, "firebase", "public"), site)
    import uvicorn
    import api
    print(f"\nDashboard (local demo): http://127.0.0.1:{port}/?k={token}#futures   (Ctrl+C to stop)")
    uvicorn.run(api.app, host="127.0.0.1", port=port, log_level="warning")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--root")
    ap.add_argument("--serve", type=int)
    ap.add_argument("--child-approve")
    a = ap.parse_args()
    sys.stdout.reconfigure(line_buffering=True)
    root =a.root or tempfile.mkdtemp(prefix="nifty-agents-demo-")
    if a.child_approve:
        return child_approve(root, a.child_approve)
    run(root)
    if a.serve:
        serve(root, a.serve)


if __name__ == "__main__":
    sys.exit(main())
