"""Phase 2.1: daily cash history of the F&O stocks (pipeline/stock_daily.py)."""
import json
from datetime import date

import pandas as pd
import pytest

import stock_daily as SD

CSV = (b"TradDt,BizDt,Sgmt,Src,FinInstrmTp,FinInstrmId,ISIN,TckrSymb,SctySrs,XpryDt,FininstrmActlXpryDt,StrkPric,"
       b"OptnTp,FinInstrmNm,OpnPric,HghPric,LwPric,ClsPric,LastPric,PrvsClsgPric,UndrlygPric,SttlmPric,OpnIntrst,"
       b"ChngInOpnIntrst,TtlTradgVol,TtlTrfVal,TtlNbOfTxsExctd\n"
       b"2026-12-08,2026-12-08,CM,NSE,STK,1,INE040A01034,HDFCBANK,EQ,,,,,HDFC,867.9,877.95,867.05,870.9,870,869,,,,,"
       b"32458821,28338260000,500000\n"
       b"2026-12-08,2026-12-08,CM,NSE,STK,2,INE040A01034,HDFCBANK,BE,,,,,HDFC,1,9999,1,1,1,1,,,,,1,1,1\n"
       b"2026-12-08,2026-12-08,CM,NSE,STK,3,INE758T01015,ETERNAL,EQ,,,,,ETERNAL,300,305,298,302,302,301,,,,,10,3000,5\n"
       b"2026-12-08,2026-12-08,CM,NSE,STK,4,INE000000000,TINYCO,EQ,,,,,T,5,6,4,5,5,5,,,,,1,5,1\n")


def test_parse_keeps_eq_rows_by_symbol_or_isin():
    df = SD.parse(CSV, symbols={"HDFCBANK"}, isins={"INE758T01015"})
    assert sorted(df["symbol"]) == ["ETERNAL", "HDFCBANK"]                  # TINYCO and the BE row dropped
    r = df[df["symbol"] == "HDFCBANK"].iloc[0]
    assert [r["open"], r["high"], r["low"], r["close"], r["prev_close"]] == [867.9, 877.95, 867.05, 870.9, 869.0]
    assert r["volume"] == 32458821 and r["trades"] == 500000 and r["isin"] == "INE040A01034"


def row(d, sym, isin, o, h, l, c, pc, v=1000):
    return {"date": pd.Timestamp(d), "symbol": sym, "isin": isin, "open": o, "high": h, "low": l, "close": c,
            "prev_close": pc, "volume": v, "value": c * v, "trades": 10}


@pytest.fixture
def paths(tmp_path):
    return str(tmp_path / "daily.parquet"), str(tmp_path / "absent.json")


def fake_fetcher(days, calls):
    """days: {date: [row dicts]}; any other weekday has no file."""
    def f(d, session=None, symbols=None, isins=None):
        calls.append(d)
        rows = [r for r in days.get(d, []) if r["symbol"] in (symbols or ()) or r["isin"] in (isins or ())]
        return pd.DataFrame(rows) if d in days else None
    return f


def test_update_backfills_without_trimming_and_remembers_holidays(paths):
    path, absent = paths
    d1, d2, hol, d4 = date(2024, 7, 1), date(2024, 7, 2), date(2024, 7, 3), date(2024, 7, 4)
    days = {d: [row(d, "AAA", "I1", 10, 11, 9, 10, 10)] for d in (d1, d2, d4)}
    calls = []
    added, missing = SD.update(since=d1, today=date(2026, 12, 9), fetcher=fake_fetcher(days, calls), symbols={"AAA"},
                               pause=0, path=path, absent_path=absent)
    assert added == 3 and str(hol) in json.load(open(absent))
    calls.clear()
    SD.update(since=d1, today=date(2026, 12, 9), fetcher=fake_fetcher(days, calls), symbols={"AAA"},
              pause=0, path=path, absent_path=absent)
    assert d1 not in calls and hol not in calls                            # known days and holidays not asked again
    df = SD.load_raw(path)
    assert pd.Timestamp(d1) in set(df["date"])                             # two years later, still there


def test_empty_symbol_list_refuses_to_run(paths):
    path, absent = paths
    with pytest.raises(RuntimeError):
        SD.update(since=date(2024, 7, 1), today=date(2024, 7, 10), fetcher=fake_fetcher({}, []), symbols=set(),
                  pause=0, path=path, absent_path=absent)


def test_a_file_without_our_stocks_is_not_recorded_as_a_holiday(paths):
    path, absent = paths
    d = date(2024, 7, 1)
    days = {d: [row(d, "OTHER", "I9", 1, 1, 1, 1, 1)]}                    # a real file, none of our stocks
    SD.update(since=d, today=date(2024, 7, 10), fetcher=fake_fetcher(days, []), symbols={"AAA"},
              pause=0, path=path, absent_path=absent)
    assert str(d) not in json.load(open(absent))


def test_rename_is_joined_on_isin_under_the_newest_symbol(paths):
    path, absent = paths
    d1, d2 = date(2025, 3, 3), date(2025, 3, 4)
    days = {d1: [row(d1, "ZOMATO", "INE758T01015", 200, 210, 195, 205, 200)],
            d2: [row(d2, "ETERNAL", "INE758T01015", 205, 212, 204, 210, 205)]}
    SD.update(since=d1, today=date(2025, 3, 10), fetcher=fake_fetcher(days, []), symbols={"ETERNAL"},
              pause=0, path=path, absent_path=absent)
    df = SD.load(path)
    assert df["symbol"].tolist() == ["ETERNAL", "ETERNAL"] and df["close"].tolist() == [205.0, 210.0]


def frame(rows):
    return pd.DataFrame(rows)


def test_split_found_from_adjusted_previous_close_and_earlier_prices_scaled(tmp_path):
    # 1:2 split effective 3 Mar: NSE shows prev_close 500 (= 1000 adjusted), close 505.
    rows = [row("2025-02-27", "XYZ", "OLD", 990, 1000, 980, 990, 985, v=100),
            row("2025-02-28", "XYZ", "OLD", 995, 1010, 990, 1000, 990, v=100),
            row("2025-03-03", "XYZ", "NEW", 500, 510, 498, 505, 500, v=200)]
    p = str(tmp_path / "d.parquet")
    frame(rows).to_parquet(p)
    ev = SD.events(SD.load_raw(p))
    assert ev == [{"symbol": "XYZ", "date": "2025-03-03", "factor": 0.5}]
    adj = SD.load(p)
    assert adj["close"].tolist() == [495.0, 500.0, 505.0]                  # no fake -50% day
    assert adj["volume"].tolist() == [200, 200, 200]
    raw = SD.load(p, adjusted=False)
    assert raw["close"].tolist() == [990.0, 1000.0, 505.0]


def test_a_missing_day_is_not_mistaken_for_a_split(tmp_path):
    # AAA has no row on 28 Feb (other stocks traded), so its 27 Feb -> 3 Mar jump is not compared.
    rows = [row("2025-02-27", "AAA", "I1", 100, 101, 99, 100, 100), row("2025-02-27", "BBB", "I2", 50, 51, 49, 50, 50),
            row("2025-02-28", "BBB", "I2", 50, 51, 49, 50, 50),
            row("2025-03-03", "AAA", "I1", 80, 81, 79, 80, 90), row("2025-03-03", "BBB", "I2", 50, 51, 49, 50, 50)]
    p = str(tmp_path / "d.parquet")
    frame(rows).to_parquet(p)
    assert SD.events(SD.load_raw(p)) == []


@pytest.mark.parametrize("sym,prev,o,c,f", [
    ("HDFCBANK", 1964.1, 979.5, 973.4, 0.5),        # 1:1 bonus, 26 Aug 2025 (NSE's prev_close stays 1964.1)
    ("BAJFINANCE", 9331.0, 956.0, 938.0, 0.1),      # 1:2 split + 4:1 bonus, 16 Jun 2025
    ("BSE", 6996.5, 2358.0, 2448.0, 1 / 3),          # 2:1 bonus, 23 May 2025
])
def test_real_bonuses_and_splits_are_found_from_the_gap(tmp_path, sym, prev, o, c, f):
    rows = [row("2025-05-22", sym, "I1", prev, prev, prev, prev, prev), row("2025-05-23", sym, "I1", o, o, c, c, prev)]
    p = str(tmp_path / "d.parquet")
    frame(rows).to_parquet(p)
    ev = SD.events(SD.load_raw(p), override_path=str(tmp_path / "none.json"))
    assert len(ev) == 1 and ev[0]["factor"] == pytest.approx(f, abs=1e-6)


def test_a_real_crash_is_not_a_split(tmp_path):
    # IndusInd-style fall of 27% (open 0.73 of the last close): not near any split ratio
    rows = [row("2025-03-10", "INDUSINDBK", "I1", 900, 905, 895, 900, 900),
            row("2025-03-11", "INDUSINDBK", "I1", 657, 680, 650, 672, 900)]
    p = str(tmp_path / "d.parquet")
    frame(rows).to_parquet(p)
    assert SD.events(SD.load_raw(p), override_path=str(tmp_path / "none.json")) == []


def test_override_file_adds_and_removes(tmp_path):
    rows = [row("2025-02-27", "XYZ", "I1", 1000, 1000, 1000, 1000, 1000), row("2025-02-28", "XYZ", "I1", 500, 505, 498, 500, 1000),
            row("2025-02-27", "ABC", "I2", 100, 100, 100, 100, 100), row("2025-02-28", "ABC", "I2", 100, 100, 100, 100, 100)]
    p = str(tmp_path / "d.parquet")
    frame(rows).to_parquet(p)
    ov = tmp_path / "actions_override.json"
    ov.write_text(json.dumps({"remove": [{"symbol": "XYZ", "date": "2025-02-28"}],
                              "add": [{"symbol": "ABC", "date": "2025-02-28", "factor": 0.8}]}))
    assert SD.events(SD.load_raw(p), override_path=str(ov)) == [{"symbol": "ABC", "date": "2025-02-28", "factor": 0.8}]
    assert SD.load(p, override_path=str(ov))["close"].tolist()[:2] == [80.0, 100.0]   # ABC adjusted by hand


def test_shipped_overrides_parse_and_are_real_dates():
    add, remove = SD._override()
    assert {a["symbol"] for a in add} >= {"ADANIPOWER", "NBCC", "TMPV"} and not remove
    assert all(0 < a["factor"] < 1 and len(a["date"]) == 10 for a in add)


def test_weekend_special_sessions_are_fetched(paths):
    path, absent = paths
    sat = date(2025, 2, 1)                                                 # Budget-day session
    days = {sat: [row(sat, "AAA", "I1", 10, 11, 9, 10, 10)]}
    added, _ = SD.update(since=sat, today=date(2025, 2, 3), fetcher=fake_fetcher(days, []), symbols={"AAA"},
                         pause=0, path=path, absent_path=absent)
    assert added == 1


def test_daily_payload_shape(tmp_path, monkeypatch):
    rows = [row("2025-02-27", "M&M", "I1", 990, 1000, 980, 990, 985, v=100),
            row("2025-02-28", "M&M", "I1", 500, 510, 498, 505, 990, v=200)]
    p = str(tmp_path / "d.parquet")
    frame(rows).to_parquet(p)
    monkeypatch.setattr(SD, "STORE", p)
    monkeypatch.setattr(SD, "load_raw", lambda path=p: pd.read_parquet(p))
    out = SD.payloads(SD.load(p, override_path=str(tmp_path / "none.json")))
    assert list(out) == ["M&M"] and out["M&M"]["sym"] == "M&M"
    m = out["M&M"]
    assert m["t"] == ["2025-02-27", "2025-02-28"] and m["c"] == [495.0, 505.0]     # adjusted for the 1:2 split
    assert m["v"] == [200, 200] and m["actions"] == [{"date": "2025-02-28", "factor": 0.5}]
    assert SD.fb_key("A.B$C#D[E]F/G") == "A_B_C_D_E_F_G"


def test_ordinary_days_have_no_events(tmp_path):
    rows = [row("2025-02-27", "AAA", "I1", 100, 101, 99, 100, 99.5), row("2025-02-28", "AAA", "I1", 100, 103, 99, 102, 100)]
    p = str(tmp_path / "d.parquet")
    frame(rows).to_parquet(p)
    assert SD.events(SD.load_raw(p)) == []
    assert SD.load(p)["adj"].tolist() == [1.0, 1.0]
