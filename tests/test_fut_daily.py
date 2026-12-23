"""Phase 3a, step 1: stock-futures daily history and the continuous front-month series."""
from datetime import date

import pandas as pd
import pytest

import fut_daily as FD

D = pd.Timestamp


def contract(d, sym, exp, c, oi=1000, lot=500):
    return {"date": D(d), "symbol": sym, "expiry": D(exp), "open": c, "high": c + 1, "low": c - 1, "close": c,
            "settle": c, "oi": oi, "volume": 10, "lot": lot}


def raw_two_months():
    # Jan contract expires 2025-01-30 (Thu); Feb 2025-02-27. Sessions 27..31 Jan.
    days = ["2025-01-27", "2025-01-28", "2025-01-29", "2025-01-30", "2025-01-31"]
    rows = []
    for i, d in enumerate(days):
        if d <= "2025-01-30":
            rows.append(contract(d, "AAA", "2025-01-30", 100 + i))       # front
        rows.append(contract(d, "AAA", "2025-02-27", 102 + i))           # next: 2 points of carry
    return pd.DataFrame(rows)


def test_parse_keeps_stock_and_index_futures_only():
    df = pd.DataFrame({"FinInstrmTp": ["STF", "STO", "IDF"], "TradDt": ["2026-12-09"] * 3, "TckrSymb": ["HDFCBANK", "X", "NIFTY"],
                       "XpryDt": ["2026-12-29"] * 3, "OpnPric": [874.5, 1, 1], "HghPric": [875.6, 1, 1], "LwPric": [862.65, 1, 1],
                       "ClsPric": [869.2, 1, 1], "SttlmPric": [869.2, 1, 1], "OpnIntrst": [229002800, 1, 1],
                       "TtlTradgVol": [13892, 1, 1], "NewBrdLotQty": [650, 1, 1]})
    p = FD.parse(df, date(2026, 12, 9))
    assert list(p["symbol"]) == ["HDFCBANK", "NIFTY"]                  # options (STO) dropped; NIFTY futures kept
    assert p.iloc[0]["lot"] == 650 and p.iloc[0]["close"] == 869.2


def test_a_roll_with_an_impossible_carry_is_flagged_not_adjusted():
    raw = raw_two_months()
    raw.loc[raw["expiry"] == D("2025-02-27"), ["close", "settle"]] *= 2   # next month "worth" double: a bad print
    s = FD.continuous(raw, roll_days=2, actions={}, rename={})
    assert s["bad_roll"].tolist() == [False, False, True, False, False]
    assert s["close"].iloc[0] == 100                                     # earlier prices left alone


def test_rolls_two_sessions_before_expiry_and_adjusts_earlier_prices():
    s = FD.continuous(raw_two_months(), roll_days=2, actions={}, rename={})
    # 27 Jan: 3 sessions left in Jan (28, 29, 30) -> stay; 28 Jan: 2 left -> stay; 29 Jan: 1 left -> roll to Feb
    assert [e.strftime("%m-%d") for e in s["expiry"]] == ["01-30", "01-30", "02-27", "02-27", "02-27"]
    assert s["roll"].tolist() == [False, False, True, False, False]
    # roll factor = Feb close / Jan close on 28 Jan = 103 / 101
    f = 103 / 101
    assert s["close"].iloc[0] == pytest.approx(100 * f) and s["close"].iloc[1] == pytest.approx(101 * f)
    assert s["close"].iloc[2] == 104 and s["raw_close"].iloc[2] == 104
    # the series moves +1 a day before and after the roll: no fake carry jump
    r = s["close"].pct_change().iloc[1:]
    assert r.max() < 0.011


def test_corporate_action_from_the_cash_history_is_applied():
    s = FD.continuous(raw_two_months(), roll_days=2, actions={"AAA": [(D("2025-01-31"), 0.5)]}, rename={})
    assert s["close"].iloc[-1] == 106 and s["close"].iloc[-2] == pytest.approx(105 * 0.5)


def test_rename_joins_old_and_new_symbols():
    raw = raw_two_months()
    raw.loc[raw["date"] <= D("2025-01-28"), "symbol"] = "OLDCO"
    raw.loc[raw["date"] > D("2025-01-28"), "symbol"] = "NEWCO"
    s = FD.continuous(raw, roll_days=2, actions={}, rename={"OLDCO": "NEWCO"})
    assert set(s["symbol"]) == {"NEWCO"} and len(s) == 5


def test_update_remembers_holidays_and_never_trims(tmp_path):
    p, a = str(tmp_path / "raw.parquet"), str(tmp_path / "absent.json")
    have = {date(2024, 7, 1): pd.DataFrame([contract("2024-07-01", "AAA", "2024-07-25", 100)])}
    n, m = FD.update(since=date(2024, 7, 1), today=date(2024, 7, 10), fetcher=lambda d, session=None: have.get(d),
                     pause=0, path=p, absent_path=a)
    assert n == 1 and m == 9
    assert len(FD.load_raw(p)) == 1
