"""Phase 3a: Swing Lab engine (research/swing_lab.py), the parts that differ from Market Lab."""
import numpy as np
import pandas as pd
import pytest

import swing_lab as SL


def frame(closes, start="2024-01-01", roll_at=()):
    idx = pd.bdate_range(start, periods=len(closes))
    c = np.asarray(closes, float)
    o = np.r_[c[0], c[:-1]]
    return pd.DataFrame({"open": o, "high": np.maximum(o, c) * 1.002, "low": np.minimum(o, c) * 0.998, "close": c,
                         "volume": 1000.0, "roll": [i in roll_at for i in range(len(c))]}, index=idx)


def test_invert_swaps_highs_and_lows():
    d = frame([100, 110, 90])
    v = SL.invert(d)
    assert v["high"].iloc[1] == pytest.approx(1 / d["low"].iloc[1]) and v["low"].iloc[1] == pytest.approx(1 / d["high"].iloc[1])
    assert (v["high"] >= v["low"]).all() and v["close"].iloc[2] == pytest.approx(1 / 90)


def test_cost_reads_the_agents_futures_charges():
    cfg = {"brokerage_per_order_rs": 20.0, "stt_sell_pct": 0.02, "exchange_txn_pct": 0.00173, "sebi_per_crore_rs": 10.0,
           "stamp_buy_pct": 0.002, "gst_pct": 18.0}
    c = SL.cost_frac(cfg, notional=1_000_000, slip=0.0005)
    assert c == pytest.approx(0.00131, abs=2e-5)
    assert SL.cost_frac(cfg, slip=0) < c


def _trend(n=400, drift=0.004, seed=0):
    rng = np.random.default_rng(seed)
    return 100 * np.exp(np.cumsum(drift + rng.normal(0, 0.01, n)))


def test_shorts_win_in_a_falling_market_and_longs_in_a_rising_one():
    up, down = frame(_trend(drift=0.004)), frame(_trend(drift=-0.004, seed=1))
    nifty_up, nifty_dn = SL.nifty_table(up), SL.nifty_table(down)
    for d, nf, good in ((up, nifty_up, "long"), (down, nifty_dn, "short")):
        rows = pd.DataFrame(SL.run_symbol("X", d, nf, SL.nifty_table(SL.invert(d)), cost=0.0, start=260), columns=SL.COLS)
        assert len(rows) and set(rows["side"]) <= {"long", "short"}
        by = rows.groupby("side")["gross"].mean()
        assert by.get(good, -9) > 0
    rows = pd.DataFrame(SL.run_symbol("X", down, nifty_dn, SL.nifty_table(SL.invert(down)), cost=0.0, start=260), columns=SL.COLS)
    s = rows[rows["side"] == "short"].iloc[0]
    assert s["stop"] > s["entry"]                                      # a short's stop sits above its entry, in real prices
    assert s["gross"] == pytest.approx((s["entry"] - s["exit_px"]) / s["entry"] * 100, abs=0.05)


def test_a_roll_held_through_costs_one_more_round_trip():
    d = frame(_trend(drift=0.004), roll_at=set(range(262, 400, 20)))
    nf = SL.nifty_table(d)
    rows = pd.DataFrame(SL.run_symbol("X", d, nf, SL.nifty_table(SL.invert(d)), cost=0.001, start=260), columns=SL.COLS)
    held = rows[rows["rolls"] > 0].iloc[0]
    assert held["net"] == pytest.approx(held["gross"] - 0.1 * (1 + held["rolls"]), abs=0.01)


def test_summary_splits_in_and_out_of_sample_and_flags_thin_rules():
    t = pd.DataFrame([{"side": "long", "strat": "A", "exit": "time5", "d_in": f"2025-{m:02d}-01", "days": 5, "net": 1.0, "R": 0.5}
                      for m in range(1, 11)])
    s = SL.summary(t)
    r = s["rules"][0]
    assert s["split"] == "2025-07-01" and r["is"]["n"] == 6 and r["oos"]["n"] == 4
    assert r["status"] == "not enough data" and r["holds_up"] is False
