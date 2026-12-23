"""Phase 2.2: sectors over a week and a month, against NIFTY (market_pulse.sector_periods)."""
from datetime import date

import pandas as pd
import pytest

import market_pulse as MP
import pulse_api as PA


def test_window_return_after_the_close_uses_the_newest_completed_close():
    closes = [100, 101, 102, 103, 104, 110]                 # 6 sessions, the newest completed = 110
    assert MP.window_return(closes, 5) == pytest.approx(10.0)          # 110 vs 100, five sessions back
    assert MP.window_return(closes[:5], 5) is None                     # not enough history


def test_window_return_while_live_counts_today_as_one_session():
    closes = [100, 101, 102, 103, 104]                      # today's session not in the history yet
    assert MP.window_return(closes, 5, live=120) == pytest.approx(20.0)  # 120 vs 100: four completed + today
    assert MP.window_return(closes[:4], 5, live=120) is None


def smap():
    return {"available": True, "sectors": [
        {"sector": "Bank", "chg_pct": 1.0, "n": 3, "stocks": [{"symbol": "A"}, {"symbol": "B"}, {"symbol": "C"}]},
        {"sector": "IT", "chg_pct": -0.5, "n": 1, "stocks": [{"symbol": "D"}]}]}


def test_sector_is_the_median_of_its_stocks_and_compared_with_nifty():
    rets = {"A": {"1w": 1.0, "1m": 2.0}, "B": {"1w": 3.0, "1m": 10.0}, "C": {"1w": 50.0, "1m": None},
            "D": {"1w": None, "1m": None}}
    out = MP.sector_periods(smap(), rets, {"1d": 0.4, "1w": 1.5, "1m": 2.5})
    bank, it = out["sectors"]
    assert bank["ret_1w"] == 3.0 and bank["n_1w"] == 3                 # median: one 50% mover cannot carry it
    assert bank["rel_1w"] == 1.5 and bank["rel_1d"] == 0.6
    assert bank["ret_1m"] == 6.0 and bank["n_1m"] == 2 and bank["rel_1m"] == 3.5
    assert it["ret_1w"] is None and it["rel_1w"] is None and it["n_1w"] == 0
    assert bank["stocks"][1]["ret_1m"] == 10.0                         # per stock, for the sector page
    assert out["nifty"] == {"1d": 0.4, "1w": 1.5, "1m": 2.5}


def test_unavailable_sector_map_is_left_alone():
    assert MP.sector_periods({"available": False}, {}, {}) == {"available": False}


def test_stock_period_returns_live_and_after_the_evening_job(monkeypatch):
    days = [date(2026, 12, d) for d in (1, 2, 3, 4, 7, 8)]
    monkeypatch.setattr(PA, "daily_closes", lambda: {"A": (days, [100, 101, 102, 103, 104, 105.0])})
    tbl = pd.DataFrame({"last": [110.0]}, index=["A"])
    live = PA.stock_period_returns(date(2026, 12, 9), tbl, periods={"1w": 5})
    assert live["A"]["1w"] == pytest.approx(round(100 * (110 / 101 - 1), 2))   # today + four completed sessions
    done = PA.stock_period_returns(date(2026, 12, 8), tbl, periods={"1w": 5})
    assert done["A"]["1w"] == pytest.approx(5.0)                                 # 105 vs 100, from the history


def test_no_history_means_no_week_or_month(monkeypatch):
    monkeypatch.setattr(PA, "daily_closes", lambda: {})
    assert PA.stock_period_returns(date(2026, 12, 9), pd.DataFrame({"last": [1.0]}, index=["A"])) == {}
