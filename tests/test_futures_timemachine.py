"""sf_timemachine: the stock-futures Time Machine, offline on synthetic sessions."""
import random
from datetime import datetime, timedelta

import pytest

import sf_timemachine as tm


def _session(day, rng, drift=0.0, base=1000.0, breakout=None):
    """75 five-minute bars for one IST day. breakout='up' forces bar 3 to close above the range."""
    bars, p = [], base
    for i in range(tm.SESSION_BARS):
        o = p
        c = o * (1 + drift + rng.gauss(0, 0.0015))
        if breakout == "up" and i == 3:
            c = o * 1.006
        h, l = max(o, c) * (1 + abs(rng.gauss(0, 0.0007))), min(o, c) * (1 - abs(rng.gauss(0, 0.0007)))
        ts = datetime(day.year, day.month, day.day, 9, 15, tzinfo=tm.IST) + timedelta(minutes=5 * i)
        bars.append({"ts": ts, "o": o, "h": h, "l": l, "c": c, "v": 1000 + i})
        p = c
    return bars


def _days(n=30, drift=0.0, seed=1):
    rng = random.Random(seed)
    d0, out, d = datetime(2026, 9, 1).date(), [], 0
    day = d0
    while d < n:
        if day.weekday() < 5:
            out += _session(day, rng, drift)
            d += 1
        day += timedelta(days=1)
    plan_day = day
    while plan_day.weekday() >= 5:
        plan_day += timedelta(days=1)
    out += _session(plan_day, rng, 0.0, breakout="up")
    return tm.sessions_from_bars(out), plan_day.isoformat()


def test_clock_and_session_shape():
    assert tm.SESSION_BARS == 75
    assert tm.bar_start(0) == "09:15" and tm.bar_end(74) == "15:30"
    assert tm.last_slot("15:15") == 71
    with pytest.raises(tm.TMError):
        tm.last_slot("15:17")


def test_sessions_drop_off_grid_and_outside_hours():
    ts = datetime(2026, 9, 1, 9, 15, tzinfo=tm.IST)
    bars = [{"ts": ts, "o": 1, "h": 1, "l": 1, "c": 1},
            {"ts": ts + timedelta(minutes=2), "o": 1, "h": 1, "l": 1, "c": 1},
            {"ts": ts - timedelta(minutes=5), "o": 1, "h": 1, "l": 1, "c": 1},
            {"ts": ts + timedelta(minutes=5), "o": None, "h": 1, "l": 1, "c": 1}]
    assert list(tm.sessions_from_bars(bars)["2026-09-01"]) == [0]


def test_plan_levels_uses_far_edge_two_r_and_the_cap():
    rule = dict(tm.DEFAULT_RULE)
    stop, target, risk_pct = tm.plan_levels("LONG", 102.0, 101.0, 100.0, rule)
    assert (stop, target) == (100.0, 106.0) and risk_pct == pytest.approx(1.961, abs=1e-3)
    stop, target, _ = tm.plan_levels("SHORT", 99.0, 101.0, 100.0, rule)
    assert (stop, target) == (101.0, 95.0)
    assert tm.plan_levels("LONG", 103.0, 102.0, 100.0, rule) is None      # 2.9 % > 2.5 % cap


def test_simulate_is_repeatable_and_sums_to_one():
    days, date = _days()
    sessions, _ = tm.full_sessions(days, date)
    pool = tm.build_pool(sessions)
    a = tm.simulate(pool, 100.0, 99.5, 101.0, 3, 71, "LONG", replays=2000, seed=7)
    b = tm.simulate(pool, 100.0, 99.5, 101.0, 3, 71, "LONG", replays=2000, seed=7)
    assert a == b
    assert a["p_target"] + a["p_stop"] + a["p_neither"] == pytest.approx(1.0, abs=1e-3)
    assert a["r_at_target"] == 2.0 and len(a["bands"]) == 71 - 3 + 1
    assert a["band_times"][0] == "09:35" and a["band_times"][-1] == "15:15"


def test_stop_first_when_a_bar_touches_both():
    pool = [[(1.0, 1.05, 0.95, 1.0)] for _ in range(tm.SESSION_BARS)]
    mc = tm.simulate(pool, 100.0, 99.0, 102.0, 3, 10, "LONG", replays=50, seed=1, window=0)
    assert mc["p_stop"] == 1.0


def test_drift_moves_the_odds():
    up, date = _days(drift=0.0006, seed=3)
    down, _ = _days(drift=-0.0006, seed=3)
    r_up = tm.time_machine(up, "UP", date, replays=3000)
    r_dn = tm.time_machine(down, "DN", date, replays=3000)
    assert r_up["side"] == "LONG" and r_up["entry_time"] == "09:35"
    assert r_up["mc"]["p_target"] > r_dn["mc"]["p_target"]
    assert r_up["mc"]["p_stop"] < r_dn["mc"]["p_stop"]


def test_time_machine_document_and_history():
    days, date = _days()
    doc = tm.time_machine(days, "SYN", date, replays=1000)
    assert doc["mc"]["pool_sessions"] == 30
    assert doc["stop"] == doc["opening_range"]["low"]
    assert doc["target"] == pytest.approx(doc["entry"] + 2 * (doc["entry"] - doc["stop"]), abs=0.02)
    h = doc["history"]
    assert h["sessions"] == 30
    assert h["triggered"] == h["target"] + h["stop"] + h["lock"] + h["time_exit"]
    assert doc["verdict"]["head"]


def test_needs_twenty_sessions():
    days, date = _days(n=10)
    with pytest.raises(tm.TMError, match="needs 20"):
        tm.time_machine(days, "SYN", date, replays=100)


def test_verdict_thresholds_at_two_r():
    base = {"r_at_target": 2.0, "p_neither": 0.1, "avg_R": 0.1}
    assert tm.verdict(dict(base, p_target=0.30, p_stop=0.60))["head"] == "Close to break-even"   # 33 % vs 33 %
    assert tm.verdict(dict(base, p_target=0.40, p_stop=0.50))["head"] == "Leans toward the target"
    assert tm.verdict(dict(base, p_target=0.10, p_stop=0.80))["head"] == "Strongly toward the stop"
    assert tm.verdict(dict(base, p_target=0.0, p_stop=0.0))["head"] == "Neither side reached"


def test_mostly_open_gets_its_own_verdict():
    v = tm.verdict({"r_at_target": 2.0, "p_target": 0.002, "p_stop": 0.12, "p_neither": 0.878, "avg_R": -0.1})
    assert v["head"] == "Usually still open at 15:15" and v["tone"] == "flat"


def test_actual_outcome_stop_first_and_in_progress():
    bar = lambda h, l, c: {"o": c, "h": h, "l": l, "c": c, "v": 1}
    D = {4: bar(101, 99.4, 100), 5: bar(103, 100, 102)}
    assert tm.actual_outcome(D, "LONG", 100.0, 99.5, 102.0, 3, 71) == {"outcome": "stop", "time": "09:40", "R": -1.0}
    D = {4: bar(100.5, 99.8, 100), 5: bar(102.5, 100, 102)}
    assert tm.actual_outcome(D, "LONG", 100.0, 99.5, 102.0, 3, 71)["outcome"] == "target"
    D = {4: bar(100.5, 99.8, 100)}
    assert tm.actual_outcome(D, "LONG", 100.0, 99.5, 102.0, 3, 71)["outcome"] == "in_progress"


# ---------------------------------------------------------------- live pass on the agents' candidates

import json as _json
import sqlite3 as _sqlite3


def test_entry_slot_for_agent_bar():
    assert tm.entry_slot_for("2026-11-17T09:34:00+05:30") == 3      # entry 09:35 -> replay from the 09:35 bar
    assert tm.entry_slot_for("2026-11-17T09:36:00+05:30") == 4      # entry 09:37 -> replay from 09:40


def test_bars_1m_to_5m():
    rows = [{"ts": "2026-11-17T09:%02d:00+05:30" % m, "open": 100 + m, "high": 101 + m, "low": 99 + m,
             "close": 100.5 + m, "volume": 10} for m in range(15, 25)]
    b = tm.bars_1m_to_5m(rows)
    assert len(b) == 2 and b[0]["o"] == 115 and b[0]["c"] == 119.5 and b[0]["h"] == 120 and b[0]["v"] == 50


class _Kite:
    calls = 0

    def __init__(self, bars):
        self.bars = bars

    def historical_data(self, token, frm, to, interval):
        _Kite.calls += 1
        assert interval == "5minute"
        return [{"date": b["ts"], "open": b["o"], "high": b["h"], "low": b["l"], "close": b["c"], "volume": b["v"]}
                for b in self.bars if b["ts"].date() <= to]


class _Data:
    def __init__(self, rows):
        self.rows = rows

    def bars(self, sym, now, interval):
        return self.rows


def _store(path, day, cands, traded_scan=None):
    c = _sqlite3.connect(path)
    c.execute("CREATE TABLE events(seq INTEGER PRIMARY KEY, event_id TEXT, type TEXT, scan_id TEXT, mode TEXT, "
              "event_time TEXT, payload TEXT)")
    c.execute("CREATE TABLE trades(trade_id TEXT, scan_id TEXT, opened TEXT)")
    c.execute("INSERT INTO events(event_id,type,scan_id,mode,event_time,payload) VALUES(?,?,?,?,?,?)",
              ("e1", "CandidatesRanked", "intraday-x", "intraday", day + "T09:35:00+05:30",
               _json.dumps({"candidates": cands})))
    if traded_scan:
        c.execute("INSERT INTO trades VALUES('t1',?,?)", (traded_scan, day + "T09:36:00+05:30"))
    c.commit()
    c.close()


def test_live_once_replays_agent_candidates_and_caches(tmp_path):
    rng = random.Random(5)
    hist, d, day = [], datetime(2026, 9, 1).date(), None
    n = 0
    while n < 25:
        if d.weekday() < 5:
            hist += _session(d, rng)
            n += 1
        d += timedelta(days=1)
    while d.weekday() >= 5:
        d += timedelta(days=1)
    day = d.isoformat()
    today5 = _session(d, rng, breakout="up")[:6]                      # 09:15 .. 09:40
    rows = []
    for b in today5:                                                  # each 5-min bar as five 1-min rows
        for j in range(5):
            rows.append({"ts": (b["ts"] + timedelta(minutes=j)).isoformat(), "open": b["o"], "high": b["h"],
                         "low": b["l"], "close": b["c"], "volume": 1})
    oh = max(b["h"] for b in today5[:3]); ol = min(b["l"] for b in today5[:3])
    cand = {"symbol": "SYN", "direction": "LONG", "bar_ts": day + "T09:34:00+05:30", "last_price": today5[3]["c"],
            "rank": 0, "sector": "IT", "metrics": {"or_high": oh, "or_low": ol}}
    db = str(tmp_path / "f.db")
    _store(db, day, [cand], traded_scan="intraday-x")
    (tmp_path / "data" / "instruments").mkdir(parents=True)
    (tmp_path / "data" / "instruments" / ("%s.json" % day)).write_text(_json.dumps(
        {"instruments": [{"tradingsymbol": "SYN", "instrument_token": 7, "kind": "stock"}]}))
    out = str(tmp_path / "tm.json")
    now = datetime.fromisoformat(day + "T09:41:00+05:30")
    _Kite.calls = 0
    kite = _Kite(hist)
    doc = tm.live_once(str(tmp_path), db, out, now=now, kite=kite, data=_Data(rows), replays=500, log=lambda m: None)
    assert not doc["skipped"], doc["skipped"]
    c = doc["candidates"][0]
    assert c["symbol"] == "SYN" and c["entered"] is True and c["entry_time"] == "09:35"
    assert c["stop"] == round(ol, 2) and c["mc"]["pool_sessions"] == 25
    # second pass: kept from the file, Kite not called again
    doc2 = tm.live_once(str(tmp_path), db, out, now=now, kite=kite, data=_Data(rows), replays=500, log=lambda m: None)
    assert _Kite.calls == 1 and doc2["candidates"][0]["mc"] == c["mc"]


# ---------------------------------------------------------------- every symbol (explorer)

def test_profile_breakout_and_no_breakout():
    days, date = _days()
    p = tm.profile(days, "SYN", date, replays=300)
    assert p["status"] == "breakout" and p["kind"] == "stock" and "mc" in p
    flat = {d: s for d, s in days.items() if d != date}
    flat[date] = {i: {"o": 1000, "h": 1000.5, "l": 999.5, "c": 1000, "v": 1} for i in range(10)}
    q = tm.profile(flat, "SYN", date, replays=300)
    assert q["status"] == "no_breakout" and q["history"]["sessions"] == 30 and "mc" not in q
    r = tm.summary_row(p)
    assert r["side"] == "LONG" and 0 <= r["p_target"] <= 1 and r["h_fired"] == p["history"]["triggered"]
    assert set(tm.summary_row(q)) >= {"symbol", "status", "h_fired"}


def test_index_profile_drops_vwap():
    days, date = _days()
    for s in days.values():
        for b in s.values():
            b["v"] = 0
    assert tm.profile(days, "NIFTY", date, replays=200, kind="index")["kind"] == "index"


def test_write_sweep_files_and_keys(tmp_path):
    days, date = _days()
    docs = [tm.profile(days, "M&M", date, replays=200), tm.profile(days, "NIFTY", date, replays=200, kind="index")]
    idx = tm.write_sweep(str(tmp_path), date, docs, [], "test", datetime.now(tm.IST), 200)
    assert [r["symbol"] for r in idx["rows"]] == ["NIFTY", "M&M"]            # indices first
    assert (tmp_path / "sym" / "M_M.json").exists() and (tmp_path / "index.json").exists()
    assert tm.node_key("BAJAJ-AUTO") == "BAJAJ-AUTO" and tm.node_key("A.B/C") == "A_B_C"


def test_sweep_once_with_fakes(tmp_path):
    rng = random.Random(9)
    hist, d, n = [], datetime(2026, 9, 1).date(), 0
    while n < 22:
        if d.weekday() < 5:
            hist += _session(d, rng)
            n += 1
        d += timedelta(days=1)
    while d.weekday() >= 5:
        d += timedelta(days=1)
    day = d.isoformat()
    today5 = _session(d, rng, breakout="up")
    rows = [{"ts": b["ts"].isoformat(), "open": b["o"], "high": b["h"], "low": b["l"], "close": b["c"], "volume": 5}
            for b in today5]
    (tmp_path / "data" / "instruments").mkdir(parents=True)
    (tmp_path / "data" / "instruments" / ("%s.json" % day)).write_text(_json.dumps({"instruments": [
        {"tradingsymbol": "SYN", "name": "SYN", "instrument_token": 7, "kind": "stock"},
        {"tradingsymbol": "SYN26DECFUT", "name": "SYN", "instrument_token": 8, "kind": "stock_fut"},
        {"tradingsymbol": "NIFTY 50", "instrument_token": 256265, "kind": "index"}]}))

    class K(_Kite):
        def historical_data(self, token, frm, to, interval):
            if frm == to:                                         # today's index bars
                return [{"date": b["ts"], "open": b["o"], "high": b["h"], "low": b["l"], "close": b["c"], "volume": 0}
                        for b in today5]
            return super().historical_data(token, frm, to, interval)

    now = datetime.fromisoformat(day + "T15:30:00+05:30")
    idx = tm.sweep_once(str(tmp_path), str(tmp_path / "out"), now=now, kite=K(hist), data=_Data(rows),
                        replays=200, pause=0, log=lambda m: None)
    syms = {r["symbol"]: r for r in idx["rows"]}
    assert set(syms) == {"NIFTY", "SYN"} and syms["SYN"]["status"] == "breakout"
    assert {s["symbol"] for s in idx["skipped"]} == {"BANKNIFTY", "SENSEX"}       # not in this master
    assert tm.sweep_due(str(tmp_path / "out"), now) is False


# ---------------------------------------------------------------- profit lock (25 Nov 2026), as the desk

def test_lock_level_ladder():
    pl = tm.DEFAULT_RULE["profit_lock"]
    assert tm.lock_level(True, 100.0, 1.0, 100.9, pl, 0.035) is None             # below +1R: nothing
    assert tm.lock_level(True, 100.0, 1.0, 101.0, pl, 0.035) == pytest.approx(100.035)   # +1R: entry + costs
    assert tm.lock_level(True, 100.0, 1.0, 101.5, pl, 0.035) == pytest.approx(100.5)     # +1.5R: +0.5R
    assert tm.lock_level(False, 100.0, 1.0, 98.2, pl, 0.035) == pytest.approx(99.2)      # short mirrored


def test_actual_outcome_locks_profit_then_exits_on_the_pullback():
    bar = lambda o, h, l, c: {"o": o, "h": h, "l": l, "c": c, "v": 1}
    rule = tm.DEFAULT_RULE
    # entry 100, stop 99.5 (R = 0.5), target 101; bar 4 reaches +1.6R, bar 5 falls back to 100.2
    D = {4: bar(100, 100.8, 99.9, 100.7), 5: bar(100.7, 100.7, 100.2, 100.3)}
    a = tm.actual_outcome(D, "LONG", 100.0, 99.5, 101.0, 3, 71, rule)
    assert a["outcome"] == "lock" and a["R"] == pytest.approx(0.6, abs=0.01)   # stop 100.8 - 0.5 = 100.3
    # without the rule the same day is still open
    assert tm.actual_outcome(D, "LONG", 100.0, 99.5, 101.0, 3, 71)["outcome"] == "in_progress"


def test_simulate_with_the_lock_sums_to_one_and_reports_it():
    days, date = _days()
    sessions, _ = tm.full_sessions(days, date)
    pool = tm.build_pool(sessions)
    m = tm.simulate(pool, 100.0, 99.5, 101.0, 3, 71, "LONG", replays=2000, seed=7, rule=tm.DEFAULT_RULE)
    assert m["p_target"] + m["p_stop"] + m["p_lock"] + m["p_neither"] == pytest.approx(1.0, abs=1e-3)
    assert m["p_lock"] > 0 and m["lock_avg_R"] >= 0                    # a locked exit is never a loss here
    off = tm.simulate(pool, 100.0, 99.5, 101.0, 3, 71, "LONG", replays=2000, seed=7)
    assert m["p_stop"] <= off["p_stop"]                                 # the lock can only turn losses away


def test_history_lock_trades_are_never_full_losses():
    days, date = _days()
    doc = tm.time_machine(days, "SYN", date, replays=500)
    for t in doc["history"]["trades"]:
        if t["outcome"] == "lock":
            assert t["R"] >= 0
