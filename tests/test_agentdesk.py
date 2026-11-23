"""Index Agent Desk (service/agentdesk_api.py): a read-only view of recorded agent work.

Fixtures only: the real stock-futures engine on a SYNTHETIC session (sf_fixtures),
hand-written paper-book / journal records and a small instrument master, all in
tmp_path. Nothing here touches data/ or places an order.
"""
import csv
import hashlib
import json
import os
import sqlite3
from datetime import datetime

import pytest

import agentdesk_api as A
import sf_fixtures as F
from sf_cli import replay
from sf_core import IST, ReplayClock, ist
from sf_data import FixtureData
from sf_engine import Engine
from sf_store import Store


# ------------------------------------------------------------------ fixtures

def _engine_db(root):
    """A real futures.db: the seven agents trading one synthetic session."""
    os.makedirs(os.path.join(root, "data", "futures"), exist_ok=True)
    db = os.path.join(root, "data", "futures", "futures.db")
    sc = F.bullish()
    day = sc.sessions[0]
    store = Store(db)
    clock = ReplayClock(ist(day, "09:15"))
    e = Engine(store, FixtureData(sc.build()), clock, F.demo_config(), env="fixture", modes=("intraday",))
    replay(e, clock, [day])
    return db, store, day


@pytest.fixture(scope="module")
def engine_root(tmp_path_factory):
    root = str(tmp_path_factory.mktemp("desk"))
    db, store, day = _engine_db(root)
    _master(root)
    _paper_book(root)
    _journal(root)
    return root, db, store, day


def _master(root):
    os.makedirs(os.path.join(root, "data", "instruments"), exist_ok=True)
    rows = [{"kind": "index_fut", "name": "NIFTY", "tradingsymbol": "NIFTY26NOVFUT", "expiry": "2026-11-23",
             "lot_size": 65, "tick_size": 0.1, "instrument_token": 1}]
    for n, lot, exp in (("NIFTY", 65, "2026-11-23"), ("BANKNIFTY", 30, "2026-11-23"), ("SENSEX", 20, "2026-11-26")):
        rows.append({"kind": "option", "name": n, "tradingsymbol": f"{n}X", "expiry": exp, "lot_size": lot})
    rows += [{"kind": "stock_fut", "name": s} for s in ("RELIANCE", "TCS", "INFY")]
    with open(os.path.join(root, "data", "instruments", "2026-11-20.json"), "w") as f:
        json.dump({"instruments": rows}, f)


PB = {"capital": 2000000, "next_id": 5, "skips": [{"date": "2026-11-18", "underlying": "NIFTY",
                                                    "reason": "no strategy card could be sized within the risk limit",
                                                    "final": True}],
      "trades": [
          {"id": 1, "book": "hold", "underlying": "NIFTY", "date": "2026-11-16", "opened": "2026-11-16T10:15+05:30",
           "key": "bear_put", "label": "Bear Put Spread", "view": "down", "lean": "down",
           "odds": {"up": 0.2, "down": 0.6, "sideways": 0.2}, "weak": False, "vol": "normal", "lots": 2, "lot_size": 65,
           "legs": [{"strike": 25500.0, "kind": "PE", "expiry": "2026-11-23", "qty": 1, "entry": 120.0},
                    {"strike": 25300.0, "kind": "PE", "expiry": "2026-11-23", "qty": -1, "entry": 60.0}],
           "max_loss_rs": 7800, "max_profit_rs": 18200, "target_rs": 9100, "stop_rs": -3900, "costs_rs": 300,
           "expiry": "2026-11-23", "status": "open", "mark": {"at": "2026-11-20T15:00+05:30", "pnl_rs": 1200},
           "closed": None, "exit_reason": None, "pnl_rs": None},
          {"id": 2, "book": "intraday", "underlying": "NIFTY", "date": "2026-11-16", "opened": "2026-11-16T10:15+05:30",
           "key": "bear_put", "label": "Bear Put Spread", "view": "down", "lean": "down", "odds": {"down": 0.6},
           "weak": False, "vol": "normal", "lots": 2, "lot_size": 65,
           "legs": [{"strike": 25500.0, "kind": "PE", "expiry": "2026-11-23", "qty": 1, "entry": 120.0},
                    {"strike": 25300.0, "kind": "PE", "expiry": "2026-11-23", "qty": -1, "entry": 60.0}],
           "max_loss_rs": 7800, "target_rs": 9100, "stop_rs": -3900, "costs_rs": 300, "expiry": "2026-11-23",
           "status": "closed", "closed": "2026-11-16T15:15+05:30", "exit_reason": "time (15:15)", "pnl_gross_rs": 900,
           "pnl_rs": 600, "mark": None},
          {"id": 3, "book": "intraday", "underlying": "NIFTY", "date": "2026-11-17", "opened": "2026-11-17T10:15+05:30",
           "key": "short_strangle", "label": "Short Strangle", "view": "sideways", "lean": "sideways", "odds": {},
           "weak": True, "vol": "rich", "lots": 1, "lot_size": 65, "legs": [], "max_loss_rs": 9000, "target_rs": 4000,
           "stop_rs": -4500, "costs_rs": 200, "expiry": "2026-11-23", "status": "closed",
           "closed": "2026-11-17T12:01+05:30", "exit_reason": "target", "pnl_gross_rs": 4200, "pnl_rs": 4000},
      ]}


def _paper_book(root):
    with open(os.path.join(root, "data", "paper_book.json"), "w") as f:
        json.dump(PB, f)


def _journal(root):
    os.makedirs(os.path.join(root, "data", "journal"), exist_ok=True)
    cols = ["date", "underlying", "expiry", "dte", "status", "entry", "atm", "structure", "credit", "stop_level",
            "target_level", "exit", "exit_reason", "net_rs", "fees_rs", "lot"]
    with open(os.path.join(root, "data", "journal", "intraday_trades_v2.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, cols)
        w.writeheader()
        w.writerow({"date": "2026-11-19", "underlying": "NIFTY", "expiry": "2026-11-23", "dte": 4, "status": "settled",
                    "entry": "09:45", "atm": 25500, "structure": "straddle", "credit": 210.5, "stop_level": 273.6,
                    "exit": "15:00", "exit_reason": "time", "net_rs": 1830, "fees_rs": 120, "lot": 65})


def _digest(path):
    return hashlib.sha256(open(path, "rb").read()).hexdigest() if os.path.exists(path) else None


def build(root):
    return A.build(root=root, with_details=True)


# ------------------------------------------------------------------ stock futures: traced from records

def test_a_paper_trade_is_traced_from_signal_to_recorded_exit(engine_root):
    root, db, store, day = engine_root
    idx, det = build(root)
    wf = next(w for w in idx["workflows"] if w["id"] == "sf-intraday")
    trade_runs = [r for r in wf["runs"] if r["has_trade"]]
    assert trade_runs, "the fixture session should produce at least one paper trade"
    run = det[trade_runs[-1]["run_id"]]
    n = run["nodes"]
    for a in ("scheduler", "1-market-regime", "2-sector-ranking", "3-stock-screening", "4-desk-verification",
              "5-futures-entry", "paper_broker"):
        assert n[a]["status"] == "completed", (a, n[a])
    t = run["trade"]
    led = store.q("SELECT side, price, ts FROM fills WHERE trade_id=? ORDER BY ts", t["trade_id"])
    assert [(f["side"], f["price"]) for f in t["fills"]] == [(f["side"], f["price"]) for f in led]   # ledger = authority
    kinds = {h["evidence"] for h in run["handoffs"]}
    assert "consumed" in kinds and "client_order_id" in kinds                       # proven hand-offs only
    for h in run["handoffs"]:
        if h["evidence"] == "consumed":                                            # every line has a consumed mark
            assert store.q1("SELECT 1 FROM consumed WHERE event_id=? AND consumer=?", h["event_id"], h["to"])
    assert t["direction"] in ("LONG", "SHORT") and t["entry_side"] in ("BUY", "SELL")  # signal vs order side kept apart
    assert run["signal"]["direction"] == t["direction"]
    if t["status"] == "CLOSED":
        assert n["7-paper-exit"]["status"] == "completed" and t["net_pnl"] is not None and t["exit_reason"]
    else:
        assert n["6-position-monitor"]["status"] == "running"
    assert n["1-market-regime"]["conditions"] and n["3-stock-screening"]["candidates"]
    assert n["1-market-regime"]["started_at"] is None and n["1-market-regime"]["duration_s"] is None   # not invented


def test_a_no_trade_run_says_where_and_why_it_stopped(engine_root):
    root, *_ = engine_root
    idx, det = build(root)
    wf = next(w for w in idx["workflows"] if w["id"] == "sf-intraday")
    stopped = [r for r in wf["runs"] if r["outcome"] == "no_trade" and r["stopped_at"] and r["detail"]]
    assert stopped
    run = det[stopped[0]["run_id"]]
    sa = run["stopped_at"]
    assert run["nodes"][sa]["status"] == "rejected" and run["nodes"][sa]["stop"]["reason"]
    assert run["outcome_reason"] == run["nodes"][sa]["stop"]["reason"]
    order = [a for a, *_ in A.SF_AGENTS]
    for a in order[order.index(sa) + 1:order.index("paper_broker")]:
        nd = run["nodes"][a]                       # verification and entry loop, so an agent after the stop
        assert nd["status"] == "skipped" or nd["events"], (a, nd)   # point is either not reached or has its own records
    assert run["nodes"]["6-position-monitor"]["status"] == "skipped"
    assert "Idle" in run["nodes"]["6-position-monitor"]["reason"]


def _concurrent_db(root):
    """Two overlapping scans (same agents, different runs) and an open position."""
    os.makedirs(os.path.join(root, "data", "futures"), exist_ok=True)
    s = Store(os.path.join(root, "data", "futures", "futures.db"))
    now = datetime(2026, 11, 20, 11, 0, tzinfo=IST)
    s.put_config(F.demo_config(), now, "test")
    with s.tx() as c:
        for sid, mode in (("intraday-A", "intraday"), ("swing-B", "swing")):
            c.execute("INSERT INTO scans(scan_id,mode,config_version,status,started,updated,body) VALUES(?,?,?,?,?,?,?)",
                      (sid, mode, 1, "RUNNING", now.isoformat(), now.isoformat(), "{}"))
            s.emit(c, "ScanRequested", "scheduler", now, {}, mode=mode, scan_id=sid, config_version=1, event_id=f"{sid}:req")
        c.execute("INSERT INTO consumed VALUES('1-market-regime','intraday-A:req',?)", (now.isoformat(),))
        s.emit(c, "RegimeClassified", "1-market-regime", now, {"regime": "BULLISH", "permitted": ["LONG"],
               "evidence": {"checks": [{"name": "NIFTY 50 close vs zone", "detail": "25558 vs [25308, 25387]",
                                        "result": "ABOVE"}]}}, mode="intraday", scan_id="intraday-A", config_version=1,
               event_id="intraday-A:regime")
        # swing-B: input waiting for the market agent; intraday-A: sector agent has its input waiting
        c.execute("INSERT INTO scans(scan_id,mode,config_version,status,started,updated,body) VALUES(?,?,?,?,?,?,?)",
                  ("intraday-OLD", "intraday", 1, "ENTERED", "2026-11-20T10:00:00+05:30", now.isoformat(), "{}"))
        c.execute("INSERT INTO trades(trade_id,scan_id,mode,direction,underlying,instrument_id,status,config_version,"
                  "opened,closed,updated,body) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                  ("T1", "intraday-OLD", "intraday", "SHORT", "TCS", "TCS-FUT", "OPEN", 1, "2026-11-20T10:01:00+05:30",
                   None, now.isoformat(), json.dumps({"tradingsymbol": "TCS26NOVFUT", "lots": 1, "lot_size": 175,
                                                      "requested_qty": 175, "result": {"entry_side": "SELL"}})))
        s.emit(c, "PositionOpened", "5-futures-entry", now, {"entry_side": "SELL"}, mode="intraday",
               scan_id="intraday-OLD", trade_id="T1", event_id="T1:opened")
    return s


def test_overlapping_runs_with_the_same_agents_stay_independent(tmp_path):
    root = str(tmp_path)
    _concurrent_db(root)
    idx, det = build(root)
    a = det["intraday-A"]
    b = det["swing-B"]
    assert a["nodes"]["1-market-regime"]["status"] == "completed"
    assert b["nodes"]["1-market-regime"]["status"] == "waiting"                   # same agent, other run: not merged
    assert all(e.startswith("intraday-A") for e in a["nodes"]["1-market-regime"]["events"])
    assert all(e.startswith("swing-B") for e in b["nodes"]["1-market-regime"]["events"])
    sums = {r["run_id"]: r for w in idx["workflows"] for r in w["runs"]}
    active = [r for r in sums.values() if r["status"] == "RUNNING" or r["outcome"] == "position_open"]
    busy = {(r["run_id"], ag) for r in active for ag, st in r["states"].items() if st in ("running", "waiting")}
    agents_busy = {ag for _, ag in busy}
    assert {"1-market-regime", "6-position-monitor"} <= agents_busy               # genuinely active at the same time
    old = det["intraday-OLD"]
    assert old["outcome"] == "position_open" and old["trade"]["direction"] == "SHORT" and old["trade"]["entry_side"] == "SELL"


def test_opening_the_desk_changes_nothing(engine_root):
    root, db, store, day = engine_root
    files = [db, os.path.join(root, "data", "paper_book.json"),
             os.path.join(root, "data", "journal", "intraday_trades_v2.csv")]
    before = [_digest(f) for f in files]
    n_ev = store.q1("SELECT COUNT(*) n FROM events")["n"]
    n_ord = store.q1("SELECT COUNT(*) n FROM orders")["n"]
    for _ in range(3):
        idx, det = build(root)
        for rid in list(det)[:5]:
            A.run_detail(rid, root=root)
    assert [_digest(f) for f in files] == before                                  # no file written
    assert store.q1("SELECT COUNT(*) n FROM events")["n"] == n_ev                  # no scan, no agent step
    assert store.q1("SELECT COUNT(*) n FROM orders")["n"] == n_ord                 # no order command
    c = A._ro(db)
    with pytest.raises(sqlite3.OperationalError):                                  # the desk's connection cannot write
        c.execute("INSERT INTO control(key,value,updated,actor) VALUES('x','y','z','desk')")
    c.close()


def test_builds_are_deterministic_and_keyed_by_run(engine_root):
    root, *_ = engine_root
    i1 = A.build(root=root)
    i2 = A.build(root=root)
    assert i1["fingerprint"] == i2["fingerprint"]
    ids = [r["run_id"] for w in i1["workflows"] for r in w["runs"]]
    assert len(ids) == len(set(ids))                                               # a run id appears once


# ------------------------------------------------------------------ index options and the journal

def test_paper_book_shows_the_selected_legs_not_a_guess(engine_root):
    root, *_ = engine_root
    idx, det = build(root)
    run = det["pb:NIFTY:2026-11-16"]
    assert run["signal"]["direction"] == "down"                                     # bearish market signal ...
    legs = run["trades"][0]["legs"]
    assert {(l["type"], l["side"]) for l in legs} == {("PE", "BUY"), ("PE", "SELL")}   # ... and the actual legs
    assert run["nodes"]["marking"]["status"] == "running"                           # hold trade still open
    assert run["handoffs"] == [] and "outcomes" in run["handoff_note"]             # no invented hand-offs
    skip = det["pb:NIFTY:2026-11-18"]
    assert skip["outcome"] == "no_trade" and skip["nodes"]["card-selection"]["status"] == "rejected"
    assert "risk limit" in skip["nodes"]["card-selection"]["reason"]
    nxt = det["pb:NIFTY:2026-11-17"]
    assert nxt["nodes"]["entry-hold"]["status"] == "skipped"
    assert "#1" in nxt["nodes"]["entry-hold"]["reason"] and "ledger" in nxt["nodes"]["entry-hold"]["reason"]


def test_journal_runs_and_the_capability_map(engine_root):
    root, *_ = engine_root
    idx, det = build(root)
    j = det["dt:NIFTY:2026-11-19"]
    assert j["nodes"]["exit-scoring"]["status"] == "completed" and j["trade"]["net_pnl"] == 1830
    caps = idx["capabilities"]
    assert set(caps) == {"NIFTY:futures", "NIFTY:options", "BANKNIFTY:futures", "BANKNIFTY:options",
                         "SENSEX:futures", "SENSEX:options", "STOCKS:futures"}
    assert caps["NIFTY:futures"]["contract"]["ok"] and not caps["NIFTY:futures"]["paper_execution"]["ok"]
    assert caps["NIFTY:futures"]["agent_decisions"]["status"] == "input-only"
    assert not caps["SENSEX:futures"]["contract"]["ok"]                            # never inferred from NIFTY
    assert caps["SENSEX:options"]["contract"]["ok"] and "BFO" in caps["SENSEX:options"]["contract"]["detail"]
    assert caps["SENSEX:options"]["strategy"]["ok"] and caps["SENSEX:options"]["paper_execution"]["ok"]   # options agents
    assert not caps["SENSEX:options"]["agent_decisions"]["ok"]           # but no run recorded in this fixture yet
    assert caps["BANKNIFTY:options"]["paper_execution"]["ok"] and caps["STOCKS:futures"]["paper_execution"]["ok"]
    m = {x["id"]: x for x in idx["markets"]}
    assert m["SENSEX"]["contracts"]["options"]["lot_size"] == 20 and m["NIFTY"]["contracts"]["options"]["lot_size"] == 65


def test_missing_records_are_reported_not_faked(tmp_path):
    idx = A.build(root=str(tmp_path))
    for w in idx["workflows"]:
        assert w["runs"] == [] and w["meta"].get("available") is False and w["meta"].get("reason")
    assert not idx["capabilities"]["STOCKS:futures"]["agent_decisions"]["ok"]
    assert idx["feeds"]["STKFUT"]["status"] == "missing"


# ------------------------------------------------------------------ transport

def test_api_routes_and_firebase_safe_publish(engine_root, monkeypatch):
    pytest.importorskip("httpx")
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    root, *_ = engine_root
    monkeypatch.setenv("OPTIONS_ENGINE_ROOT", root)
    monkeypatch.delenv("SF_DB", raising=False)
    app = FastAPI()
    app.include_router(A.router)
    cl = TestClient(app)
    idx = cl.get("/api/agentdesk").json()
    assert idx["schema"] == "agentdesk/1" and "_details" not in json.dumps(idx)
    rid = idx["workflows"][0]["runs"][0]["run_id"]
    assert cl.get("/api/agentdesk/run", params={"id": rid}).json()["run_id"] == rid
    assert cl.get("/api/agentdesk/run", params={"id": "nope"}).status_code == 404
    pi, runs = A.publish()
    bad = set(".$#[]/")
    def keys(o):
        if isinstance(o, dict):
            for k, v in o.items():
                assert not (set(str(k)) & bad), k
                keys(v)
        elif isinstance(o, list):
            for v in o:
                keys(v)
    keys(pi)
    keys(runs)
    assert all(not (set(k) & bad) for k in runs)


def test_publisher_writes_only_what_changed(engine_root, monkeypatch):
    root, *_ = engine_root
    monkeypatch.setenv("OPTIONS_ENGINE_ROOT", root)
    monkeypatch.delenv("SF_DB", raising=False)
    import publisher as P
    P._desk_seen.clear()
    first = P.publish_agentdesk(dry=True)
    assert first.startswith("agentdesk")
    assert P.publish_agentdesk(dry=True) == ""                                     # nothing moved: nothing written


def test_agent_pilot_calls_feed_says_which_agent_decided_what(engine_root):
    root, *_ = engine_root
    idx = A.build(root=root)
    wf = next(w for w in idx["workflows"] if w["id"] == "sf-intraday")
    calls = wf["calls"]
    assert calls and len(calls) <= A.CALLS_PER_WORKFLOW
    agents = {a["id"] for a in wf["agents"]}
    assert all(c["agent"] in agents | {"paper_broker", "scheduler"} for c in calls)       # every call names its agent
    assert all(c["chip"] in ("ok", "fail", "stop", "trade", "exit", "error") for c in calls)
    assert [c["at"] for c in calls] == sorted((c["at"] for c in calls), reverse=True)     # newest first
    runs = {r["run_id"] for r in wf["runs"]}
    assert all(c["run_id"] in runs for c in calls)                                       # each call opens its own run
    assert A.call_chip("OrderFilled", {"purpose": "CLOSE"}) == "exit"
    assert A.call_chip("VerificationResult", {"status": "FAIL"}) == "fail"
    assert A.call_chip("RegimeClassified", {"permitted": []}) == "stop"


def test_the_real_blocker_is_named_when_entry_rejects_verified_candidates(tmp_path):
    """Verification writes the stop event when its list runs out, but if a candidate
    passed verification and entry rejected it, the entry agent was the blocker."""
    root = str(tmp_path)
    os.makedirs(os.path.join(root, "data", "futures"))
    s = Store(os.path.join(root, "data", "futures", "futures.db"))
    now = datetime(2026, 11, 20, 14, 30, tzinfo=IST)
    s.put_config(F.demo_config(), now, "test")
    sid = "intraday-X"
    with s.tx() as c:
        c.execute("INSERT INTO scans(scan_id,mode,config_version,status,started,updated,body) VALUES(?,?,?,?,?,?,?)",
                  (sid, "intraday", 1, "STOPPED", now.isoformat(), now.isoformat(), "{}"))
        kw = dict(mode="intraday", scan_id=sid, config_version=1)
        s.emit(c, "VerificationResult", "4-desk-verification", now, {"status": "PASS", "symbol": "CANBK", "checks": []},
               event_id=f"{sid}:v1", **kw)
        s.emit(c, "CandidateVerified", "4-desk-verification", now, {"candidate": {"symbol": "CANBK"}, "rank": 0},
               event_id=f"{sid}:ok1", **kw)
        s.emit(c, "CandidateRejected", "5-futures-entry", now, {"symbol": "CANBK", "rank": 0, "reason":
               "exit plan: opening-range stop is 3.10% away, beyond the hard limit of 2.5%"}, event_id=f"{sid}:r1", **kw)
        s.emit(c, "VerificationResult", "4-desk-verification", now, {"status": "FAIL", "symbol": "SBIN", "checks": []},
               event_id=f"{sid}:v2", **kw)
        s.emit(c, "ScanStopped", "4-desk-verification", now, {"stage": "verification",
               "reason": "no candidate could be entered (CANBK REJECTED, SBIN FAIL)"}, event_id=f"{sid}:stopped", **kw)
    run = A.run_detail(sid, root=root)
    assert run["stopped_at"] == "5-futures-entry" and run["recorded_stop_by"] == "4-desk-verification"
    assert "passed verification, then entry rejected them" in run["outcome_reason"]
    assert "stop beyond the 2.5% hard limit (CANBK)" in run["outcome_reason"]
    assert run["nodes"]["4-desk-verification"]["status"] == "completed"
    assert run["nodes"]["5-futures-entry"]["status"] == "rejected"
    assert run["nodes"]["5-futures-entry"]["stop"]["recorded_reason"].startswith("no candidate could be entered")
