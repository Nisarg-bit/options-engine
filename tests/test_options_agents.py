"""Index options agents (tracking/oa_agents.py): the paper book's rules as agents.

Equivalence is the point: for the same inputs and prices, the agents must open
and close exactly the trades the old paper book does. Fixture inputs only; no
collector data, no network, no orders.
"""
import json
from datetime import date, datetime

import pytest

import oa_agents as OA
import options_view_api as OV
import paper_book as PB
from sf_core import IST
from sf_store import Store

D = date(2026, 11, 20)


def at(hm, d=D):
    h, m = map(int, hm.split(":"))
    return datetime(d.year, d.month, d.day, h, m, tzinfo=IST)


def card(key, label, legs, max_loss, max_profit, margin=60000, fees=200, slip=100, avail=True):
    return {"key": key, "label": label, "group": "spread", "max_loss_rs": max_loss, "max_profit_rs": max_profit,
            "margin_est": margin, "legs": legs, "fees_rs": fees, "slippage_rs": slip, "available": avail,
            "pop": 0.5, "net_ev_rs": 10, "net_premium_rs": -1000}


def legs(exp, *spec):
    return [{"strike": k, "kind": t, "expiry": exp, "qty": q, "premium": p} for k, t, q, p in spec]


def inputs(und="NIFTY", ret=0.9, last=25600.0, or_hi=25500.0, or_lo=25400.0, breadth=0.4, flow=0.3, pcr_chg=0.2,
           vix_pct=0.5, rich=1.1, sup=25200.0, res=25900.0, exp="2026-11-23", lot=65, cat=None):
    return {"underlying": und, "index_symbol": OV.INDEX_SYMBOL[und], "spot": last, "last": last, "prev_close": 25400.0,
            "ret_pct": ret, "or_high": or_hi, "or_low": or_lo, "day_high": None if last is None else last + 40,
            "day_low": None if or_lo is None else or_lo - 20,
            "support": sup, "resistance": res, "pcr_oi": 1.0, "pcr_oi_change": pcr_chg, "max_pain": 25500,
            "breadth_ratio": breadth, "flow_ratio": flow, "vix_pct": vix_pct, "day_sigma_pct": 0.8,
            "rich_ratio": rich, "catalogue": cat if cat is not None else CATALOGUE(exp), "expiry": exp, "dte": 3,
            "lot": lot, "as_of": "2026-11-20T10:15:00+05:30"}


def CATALOGUE(exp):
    return [
        card("bull_call_spread", "Bull Call Spread", legs(exp, (25500.0, "CE", 1, 120.0), (25700.0, "CE", -1, 50.0)), 4550, 8450),
        card("bull_put_spread", "Bull Put Spread", legs(exp, (25400.0, "PE", -1, 90.0), (25200.0, "PE", 1, 40.0)), 9750, 3250),
        card("iron_condor", "Iron Condor", legs(exp, (25800.0, "CE", -1, 40.0), (26000.0, "CE", 1, 12.0),
                                                (25200.0, "PE", -1, 38.0), (25000.0, "PE", 1, 11.0)), 9200, 3700),
        card("bear_put_spread", "Bear Put Spread", legs(exp, (25500.0, "PE", 1, 110.0), (25300.0, "PE", -1, 45.0)), 4225, 8775),
    ]


class Prices:
    """Mid prices per (und, expiry, strike, kind); a 'move' shifts every leg."""
    def __init__(self, inp):
        self.base = {(inp["underlying"], l["expiry"], l["strike"], l["kind"]): l["premium"]
                     for c in inp["catalogue"] for l in c["legs"]}
        self.shift = {}

    def __call__(self, und, exp, strike, kind, now=None):
        k = (und, exp, float(strike), kind)
        b = self.base.get(k)
        return None if b is None else max(0.05, b + self.shift.get(kind, 0.0))


def engine(tmp_path, ins, prices, name="oa.db"):
    deps = OA.Deps(shared=lambda: {"day": D, "vix_last": 15.0, "vix_pct": 0.5, "day_sigma": 0.9, "breadth": 0.4,
                                   "flow": 0.3},
                   gather=lambda und, sh: ins[und] if not isinstance(ins[und], Exception) else (_ for _ in ()).throw(ins[und]),
                   price=prices, is_trading_day=lambda d: d.weekday() < 5)
    return OA.OptionsEngine(Store(str(tmp_path / name)), deps)


def old_book(ins, prices, times):
    st = PB.empty_state()
    for t in times:
        PB.step(st, t, lambda: {"indices": {u: OV.view_from_inputs(i) for u, i in ins.items()
                                            if u in PB.INDICES and not isinstance(i, Exception)}},
                prices, lambda d: d.weekday() < 5)
    return st


def strip(t):
    return {k: t[k] for k in ("book", "underlying", "key", "label", "lots", "target_rs", "stop_rs", "costs_rs",
                              "max_loss_rs", "view", "weak", "status", "exit_reason", "pnl_rs")} | \
        {"legs": [(l["strike"], l["kind"], l["qty"], l["entry"]) for l in t["legs"]]}


def agent_trades(e):
    return [tr["body"]["pb"] for tr in e.store.trades()]


# ------------------------------------------------------------------ equivalence with the paper book

@pytest.mark.parametrize("scenario", ["up", "unclear", "down"])
def test_agents_open_and_close_exactly_what_the_paper_book_does(tmp_path, scenario):
    kw = {"up": {}, "unclear": {"ret": 0.05, "last": 25450.0, "breadth": 0.0, "flow": 0.0, "pcr_chg": 0.0},
          "down": {"ret": -1.0, "last": 25300.0, "breadth": -0.5, "flow": -0.4, "pcr_chg": -0.3}}[scenario]
    ins = {"NIFTY": inputs(**kw), "BANKNIFTY": inputs("BANKNIFTY", lot=30, **kw)}
    pa, pb = Prices(ins["NIFTY"]), Prices(ins["NIFTY"])
    pa.base.update(Prices(ins["BANKNIFTY"]).base)
    pb.base.update(Prices(ins["BANKNIFTY"]).base)
    times = [at("10:15"), at("10:16")]
    old = old_book(ins, pa, times)
    e = engine(tmp_path, dict(ins, SENSEX=RuntimeError("SENSEX not in this scenario")), pb)
    for t in times:
        e.step(t)
    new = [t for t in agent_trades(e) if t["underlying"] in PB.INDICES]
    assert sorted(map(strip, new), key=str) == sorted(map(strip, old["trades"]), key=str)
    assert new                                                       # something was traded in each scenario
    # a move later in the day: both books exit at the same minute, for the same reason and P&L
    for p in (pa, pb):
        p.shift = {"CE": 60.0, "PE": -60.0} if scenario != "down" else {"CE": -60.0, "PE": 60.0}
    later = [at("11:00"), at("15:15")]
    for t in later:
        PB.step(old, t, lambda: {}, pa, lambda d: True)
        e.step(t)
    new = [t for t in agent_trades(e) if t["underlying"] in PB.INDICES]
    assert sorted(map(strip, new), key=str) == sorted(map(strip, old["trades"]), key=str)


def test_no_view_and_unsized_cards_stop_with_the_paper_books_reasons(tmp_path):
    ins = {"NIFTY": inputs(ret=None, last=None, or_hi=None, or_lo=None, breadth=None, flow=None, pcr_chg=None),
           "BANKNIFTY": inputs("BANKNIFTY", cat=[card("bull_call_spread", "Bull Call Spread",
                                                       legs("2026-11-23", (63000.0, "CE", 1, 300.0)), 60_000, 9_000)]),
           "SENSEX": RuntimeError("chain too thin for 2026-11-26")}
    p = Prices(ins["NIFTY"])
    e = engine(tmp_path, ins, p)
    e.step(at("10:15"))
    runs = {r["mode"]: r for r in e.store.q("SELECT * FROM scans")}
    body = {k: json.loads(v["body"]) for k, v in runs.items()}
    assert "not enough live data" in body["NIFTY"]["reason"] and body["NIFTY"]["stage"] == "view"
    assert "risk limit" in body["BANKNIFTY"]["reason"] and body["BANKNIFTY"]["stage"] == "card_choice"
    assert "chain too thin" in body["SENSEX"]["reason"] and body["SENSEX"]["stage"] == "market_data"
    assert not any(b["final"] for b in body.values())                # retried next minute, like the paper book
    old = old_book({k: v for k, v in ins.items()}, p, [at("10:15")])
    old_reasons = {s["underlying"]: s["reason"] for s in old["skips"]}
    assert old_reasons["BANKNIFTY"] in body["BANKNIFTY"]["reason"]
    e.step(at("10:16"))
    assert len(e.store.q("SELECT * FROM scans WHERE mode='NIFTY'")) == 2   # one attempt per minute
    e.step(at("15:00"))
    finals = e.store.q("SELECT body FROM scans WHERE mode='NIFTY' AND json_extract(body,'$.final')=1")
    assert finals
    e.step(at("15:00"))
    assert len(e.store.q("SELECT * FROM scans WHERE mode='NIFTY'")) == 3   # a final 'no entry' ends the day


# ------------------------------------------------------------------ SENSEX, parallel branches, hand-offs

def test_sensex_trades_on_its_own_contracts_and_lot(tmp_path):
    ins = {"NIFTY": RuntimeError("off"), "BANKNIFTY": RuntimeError("off"),
           "SENSEX": inputs("SENSEX", last=83300.0, or_hi=83100.0, or_lo=82900.0, sup=82500.0, res=84000.0,
                            exp="2026-11-26", lot=20, cat=[card("bull_call_spread", "Bull Call Spread",
                                                                 legs("2026-11-26", (83000.0, "CE", 1, 300.0),
                                                                      (83400.0, "CE", -1, 120.0)), 3600, 4400)])}
    e = engine(tmp_path, ins, Prices(ins["SENSEX"]))
    e.step(at("10:15"))
    trs = e.store.trades("underlying='SENSEX'")
    assert {t["mode"] for t in trs} == {"intraday", "hold"}
    t = trs[0]["body"]["pb"]
    assert t["lot_size"] == 20 and t["expiry"] == "2026-11-26" and t["legs"][0]["strike"] == 83000.0
    f = e.store.fills(f"trade_id='{trs[0]['trade_id']}'")
    assert {x["side"] for x in f} == {"BUY", "SELL"} and f[0]["qty"] == abs(t["legs"][0]["qty"]) * 20 * t["lots"]


def test_every_hand_off_is_recorded_and_the_branches_run_in_parallel(tmp_path):
    ins = {"NIFTY": inputs(), "BANKNIFTY": RuntimeError("off"), "SENSEX": RuntimeError("off")}
    e = engine(tmp_path, ins, Prices(ins["NIFTY"]))
    e.step(at("10:15"))
    run = e.store.q1("SELECT scan_id FROM scans WHERE mode='NIFTY'")["scan_id"]
    ev = e.store.events("scan_id=?", run)
    types = [x["type"] for x in ev]
    for t in ("RunRequested", "MarketDataReady", "DirectionScored", "VolatilityAssessed", "RangeAssessed",
              "ViewFormed", "StrategiesRanked", "CardChosen", "PositionOpened"):
        assert t in types, t
    md = next(x for x in ev if x["type"] == "MarketDataReady")
    consumers = {r["consumer"] for r in e.store.q("SELECT consumer FROM consumed WHERE event_id=?", md["event_id"])}
    assert consumers == {"2-direction", "3-volatility"}                 # one result, fanned out to two agents
    card_ev = next(x for x in ev if x["type"] == "CardChosen")
    consumers = {r["consumer"] for r in e.store.q("SELECT consumer FROM consumed WHERE event_id=?", card_ev["event_id"])}
    assert consumers == {"8-entry-intraday", "8-entry-hold"}
    view_inputs = {r["consumer"] for r in e.store.q(
        "SELECT k.consumer FROM consumed k JOIN events e ON e.event_id=k.event_id WHERE e.scan_id=? "
        "AND e.type IN ('RangeAssessed','VolatilityAssessed')", run)}
    assert view_inputs == {"5-view"}                                    # the join consumed both branches


def test_a_hold_trade_blocks_only_its_own_book_and_says_so(tmp_path):
    ins = {"NIFTY": inputs(), "BANKNIFTY": RuntimeError("off"), "SENSEX": RuntimeError("off")}
    p = Prices(ins["NIFTY"])
    e = engine(tmp_path, ins, p)
    e.step(at("10:15"))
    e.step(at("15:15"))                                                  # intraday closes, hold stays (expiry later)
    nxt = date(2026, 11, 23)                                             # Monday: the hold trade's expiry day
    e.step(at("10:15", nxt))
    sk = e.store.events("type='EntrySkipped'")
    assert sk and sk[0]["payload"]["book"] == "hold" and sk[0]["payload"]["blocker"].startswith("oa-NIFTY-hold-")
    assert e.store.trades(f"mode='intraday' AND substr(opened,1,10)='{nxt.isoformat()}'")


def test_restart_and_repeat_never_duplicate(tmp_path):
    ins = {"NIFTY": inputs(), "BANKNIFTY": RuntimeError("off"), "SENSEX": RuntimeError("off")}
    p = Prices(ins["NIFTY"])
    e = engine(tmp_path, ins, p)
    e.step(at("10:15"))
    e.step(at("10:15"))
    e2 = engine(tmp_path, ins, p)                                        # a restarted publisher
    e2.step(at("10:16"))
    assert len(e2.store.trades()) == 2                                   # intraday + hold, once
    assert e2.store.q1("SELECT COUNT(*) n FROM events WHERE type='PositionOpened'")["n"] == 2


def test_no_work_on_a_holiday_and_no_model_call(tmp_path, monkeypatch):
    import sys
    monkeypatch.setitem(sys.modules, "anthropic", None)                  # importing it would fail loudly
    ins = {"NIFTY": inputs(), "BANKNIFTY": RuntimeError("off"), "SENSEX": RuntimeError("off")}
    e = engine(tmp_path, ins, Prices(ins["NIFTY"]))
    assert e.step(at("10:15", date(2026, 11, 22)))["work"] == 0         # Sunday
    e.step(at("10:15"))
    assert e.store.trades()


def test_the_desk_shows_each_options_run_with_its_evidence(tmp_path, monkeypatch):
    import agentdesk_api as A
    ins = {"NIFTY": inputs(), "BANKNIFTY": inputs("BANKNIFTY", lot=30), "SENSEX": RuntimeError("chain too thin")}
    p = Prices(ins["NIFTY"])
    p.base.update(Prices(ins["BANKNIFTY"]).base)
    db = tmp_path / "data" / "options_agents" / "agents.db"
    db.parent.mkdir(parents=True)
    e = OA.OptionsEngine(Store(str(db)), engine(tmp_path, ins, p).deps)
    e.step(at("10:15"))
    idx, det = A.build(root=str(tmp_path), with_details=True)
    wf = {w["id"]: w for w in idx["workflows"]}
    n_run = det[wf["oa-NIFTY"]["runs"][0]["run_id"]]
    assert n_run["nodes"]["2-direction"]["status"] == "completed" and n_run["nodes"]["2-direction"]["conditions"]
    assert {h["to"] for h in n_run["handoffs"] if h["from"] == "1-market-data"} == {"2-direction", "3-volatility"}
    assert n_run["trade"]["legs"] and n_run["signal"]["direction"] in ("up", "down", "sideways", "unclear")
    s_run = det[wf["oa-SENSEX"]["runs"][0]["run_id"]]
    assert s_run["outcome"] == "no_trade" and s_run["nodes"]["1-market-data"]["status"] == "rejected"
    assert "chain too thin" in s_run["outcome_reason"]
    b_run = det[wf["oa-BANKNIFTY"]["runs"][0]["run_id"]]
    assert all(ev.startswith(b_run["run_id"]) or ev.startswith("oa-BANKNIFTY")
               for ev in b_run["nodes"]["8-entry-hold"]["events"])                       # never mixed with NIFTY
    assert A.run_detail(n_run["run_id"], root=str(tmp_path))["run_id"] == n_run["run_id"]
