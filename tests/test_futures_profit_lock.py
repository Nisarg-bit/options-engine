"""Profit lock for stock futures (added 25 Nov 2026).

Rule: R = entry-to-initial-stop distance. At +1R (best executable price so far)
the stop moves to entry plus round-trip costs and one tick, so the exit covers
its own charges; from +1.5R it trails 1R behind the best price (+0.5R locked at
first, rising after). It never loosens. All data is synthetic fixture data.
"""
from datetime import timedelta

import pytest

import sf_fixtures as F
from sf_agents import profit_lock_stop
from sf_core import LONG, SHORT, ist, deep_merge
from test_stock_futures import D0, ev, make, only_trade, run_to, scan

LADDER = {"basis": "r_ladder", "breakeven_at_r": 1.0, "lock_at_r": 1.5, "trail_r": 1.0}
COSTS = {"brokerage_per_order_rs": 20.0, "stt_sell_pct": 0.02, "exchange_txn_pct": 0.00173,
         "sebi_per_crore_rs": 10.0, "stamp_buy_pct": 0.002, "gst_pct": 18.0}


def plan(entry=1000.0, risk=10.0, best=None):
    return {"profit_lock": LADDER, "initial_risk_px": risk, "lock_best": best or entry}


# ---------------------------------------------------------------- the formula

def test_nothing_moves_before_plus_one_r():
    stop, best = profit_lock_stop(LONG, 1000, plan(), 1009.9, 100, 0.05, COSTS)
    assert stop is None and best == 1009.9


def test_at_one_r_the_stop_is_entry_plus_costs_and_a_tick():
    stop, best = profit_lock_stop(LONG, 1000, plan(), 1010, 100, 0.05, COSTS)
    assert best == 1010 and 1000 < stop < 1001                # a little above entry: covers charges, no loss
    s_stop, _ = profit_lock_stop(SHORT, 1000, plan(), 990, 100, 0.05, COSTS)
    assert 999 < s_stop < 1000                                # short: a little below entry


def test_from_one_and_a_half_r_it_trails_one_r_behind_the_best():
    stop, _ = profit_lock_stop(LONG, 1000, plan(), 1015, 100, 0.05, COSTS)
    assert stop == pytest.approx(1005, abs=0.05)             # +0.5R locked
    stop, _ = profit_lock_stop(LONG, 1000, plan(), 1018, 100, 0.05, COSTS)
    assert stop == pytest.approx(1008, abs=0.05)             # +0.8R locked, rising with the best price
    s_stop, _ = profit_lock_stop(SHORT, 1000, plan(), 982, 100, 0.05, COSTS)
    assert s_stop == pytest.approx(992, abs=0.05)


def test_the_best_price_is_remembered_after_a_pullback():
    p = plan(best=1018)                                      # it already went to +1.8R
    stop, best = profit_lock_stop(LONG, 1000, p, 1003, 100, 0.05, COSTS)
    assert best == 1018 and stop == pytest.approx(1008, abs=0.05)


def test_stops_round_toward_more_profit():
    stop, _ = profit_lock_stop(LONG, 1000, plan(), 1015.03, 100, 0.05, COSTS)
    assert round(stop / 0.05, 6) == int(round(stop / 0.05)) and stop >= 1005.03 - 1e-9


# ---------------------------------------------------------------- through the agents

def locked_cfg():
    c = F.demo_config()
    for m in ("intraday", "swing"):
        c = deep_merge(c, {"profiles": {m: {"exit_plan": {"profit_lock": LADDER}}}})
    return c


def setq(sc, iid, start, end, bid):
    def f(x):
        x["bid"], x["ask"] = round(bid, 2), round(bid + 0.1, 2)
    sc.edit_quotes(iid, start, end, f)


def test_long_that_reaches_one_r_then_falls_back_exits_without_a_loss(tmp_path):
    sc, data, clock, st, e = make(tmp_path, F.bullish(), cfg=locked_cfg())
    scan(e)
    t = only_trade(st)
    p = st.trade(t["trade_id"])["body"]["exit_plan"]
    entry, r = t["entry_avg"], p["initial_risk_px"]
    assert r > 0 and p["stop_price"] < entry
    setq(sc, t["instrument_id"], ist(D0, "11:00"), ist(D0, "11:05"), entry + 1.1 * r)   # +1.1R
    setq(sc, t["instrument_id"], ist(D0, "11:05"), ist(D0, "15:30"), entry - 0.2 * r)   # back below entry
    run_to(e, clock, ist(D0, "11:08"))
    moved = ev(st, "ProfitLockMoved")
    assert moved and moved[0]["payload"]["to"] > entry
    t = only_trade(st)
    assert t["status"] == "CLOSED" and t["exit"]["reason"] == "stop"
    assert t["exit"]["trigger_price"] > entry
    # the stop is a trigger: the fill is the bid at the moment it is seen (here a gap below the stop)
    assert t["result"]["exit_avg"] < t["exit"]["trigger_price"]


def test_long_that_pulls_back_gently_keeps_its_profit(tmp_path):
    sc, data, clock, st, e = make(tmp_path, F.bullish(), cfg=locked_cfg())
    scan(e)
    t = only_trade(st)
    entry, r = t["entry_avg"], st.trade(t["trade_id"])["body"]["exit_plan"]["initial_risk_px"]
    setq(sc, t["instrument_id"], ist(D0, "11:00"), ist(D0, "11:05"), entry + 1.7 * r)   # +1.7R: lock +0.7R
    stop_after = None
    run_to(e, clock, ist(D0, "11:04"))
    stop_after = st.trade(t["trade_id"])["body"]["exit_plan"]["stop_price"]
    assert stop_after == pytest.approx(entry + 0.7 * r, abs=0.15)
    # an orderly pullback that trades through the locked level
    for i, k in enumerate((1.2, 0.9, 0.7, 0.68)):
        setq(sc, t["instrument_id"], ist(D0, "11:05") + timedelta(minutes=i), ist(D0, "15:30"), entry + k * r)
    run_to(e, clock, ist(D0, "11:12"))
    t = only_trade(st)
    assert t["status"] == "CLOSED" and t["exit"]["reason"] == "stop"
    assert t["result"]["net_pnl"] > 0                        # profit kept after costs


def test_short_is_mirrored(tmp_path):
    sc, data, clock, st, e = make(tmp_path, F.bearish(), cfg=locked_cfg())
    scan(e)
    t = only_trade(st)
    assert t["direction"] == SHORT
    entry, r = t["entry_avg"], st.trade(t["trade_id"])["body"]["exit_plan"]["initial_risk_px"]

    def setask(start, end, ask):
        def f(x):
            x["bid"], x["ask"] = round(ask - 0.1, 2), round(ask, 2)
        sc.edit_quotes(t["instrument_id"], start, end, f)
    setask(ist(D0, "11:00"), ist(D0, "11:05"), entry - 1.6 * r)                         # +1.6R for a short
    run_to(e, clock, ist(D0, "11:04"))
    stop = st.trade(t["trade_id"])["body"]["exit_plan"]["stop_price"]
    assert stop == pytest.approx(entry - 0.6 * r, abs=0.15) and stop < entry
    for i, k in enumerate((1.0, 0.7, 0.58)):
        setask(ist(D0, "11:05") + timedelta(minutes=i), ist(D0, "15:30"), entry - k * r)
    run_to(e, clock, ist(D0, "11:10"))
    t = only_trade(st)
    assert t["exit"]["reason"] == "stop" and t["result"]["net_pnl"] > 0


def test_below_one_r_the_original_stop_is_untouched(tmp_path):
    sc, data, clock, st, e = make(tmp_path, F.bullish(), cfg=locked_cfg())
    scan(e)
    t = only_trade(st)
    p0 = st.trade(t["trade_id"])["body"]["exit_plan"]
    setq(sc, t["instrument_id"], ist(D0, "11:00"), ist(D0, "11:10"), t["entry_avg"] + 0.8 * p0["initial_risk_px"])
    run_to(e, clock, ist(D0, "11:10"))
    assert not ev(st, "ProfitLockMoved")
    assert st.trade(t["trade_id"])["body"]["exit_plan"]["stop_price"] == p0["stop_price"]


def test_without_the_rule_nothing_changes(tmp_path):
    c = F.demo_config()
    c["profiles"]["intraday"]["exit_plan"].pop("profit_lock", None)   # the rule switched off
    sc, data, clock, st, e = make(tmp_path, F.bullish(), cfg=c)
    scan(e)
    t = only_trade(st)
    p0 = st.trade(t["trade_id"])["body"]["exit_plan"]
    assert "initial_risk_px" not in p0
    setq(sc, t["instrument_id"], ist(D0, "11:00"), ist(D0, "11:10"), t["entry_avg"] * 1.004)
    run_to(e, clock, ist(D0, "11:10"))
    assert not ev(st, "ProfitLockMoved")


def test_strategy_schema_accepts_and_describes_the_ladder():
    import json
    import sf_strategy as SS
    from sf_core import load_config
    cfg = load_config()                                       # the deployed rules now carry the ladder
    for m in ("intraday", "swing"):
        assert cfg["profiles"][m]["exit_plan"]["profit_lock"]["breakeven_at_r"] == 1.0
    tpls, _ = SS.templates_from_config(cfg)
    for tp in tpls:
        assert tp["exits"]["profit_lock"]["lock_at_r"] == 1.5
        assert not [x for x in SS.validate(tp)["errors"] if "profit_lock" in x]
        assert "profit lock: at +1.0R" in SS.describe(tp)
        assert SS.compile_config(tp, cfg)["profiles"][tp["mode"]]["exit_plan"]["profit_lock"]["trail_r"] == 1.0
    bad = json.loads(json.dumps(tpls[0]))
    bad["exits"]["profit_lock"] = {"basis": "r_ladder", "breakeven_at_r": 2, "lock_at_r": 1, "trail_r": 1}
    assert any("profit_lock" in x for x in SS.validate(bad)["errors"])
