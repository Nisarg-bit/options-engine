"""service/ml_tape.py: the Smart Money tape published to /ml for the Market Lab pages.

A two-session data root in the collector's layout (Friday and Monday, so the weekend gap is in play),
built in a temp folder; nothing touches the real data or Firebase.
"""
import json
import os
from datetime import date

import numpy as np
import pandas as pd
import pytest

import ml_tape as T

FRI, MON = date(2026, 12, 4), date(2026, 12, 7)


def minutes(day, sym, under, closes, vol=100):
    t0 = pd.Timestamp(f"{day} 09:15", tz="Asia/Kolkata").tz_convert("UTC")
    rows, prev = [], closes[0]
    for i, c in enumerate(closes):
        rows.append({"ts": t0 + pd.Timedelta(minutes=i), "tradingsymbol": sym, "underlying": under,
                     "open": prev, "high": max(prev, c) + 0.1, "low": min(prev, c) - 0.1, "close": c,
                     "volume": vol, "pv": c * vol})
        prev = c
    return rows


def write_part(root, base, day, part, rows):
    p = os.path.join(root, "data", base, f"date={day}", f"underlying={part}")
    os.makedirs(p, exist_ok=True)
    pd.DataFrame(rows).to_parquet(os.path.join(p, "part-00000.parquet"))


@pytest.fixture
def root(tmp_path, monkeypatch):
    r = str(tmp_path)
    rng = np.random.default_rng(1)
    for day, base in ((FRI, 100.0), (MON, 102.0)):
        eq = []
        for sym, drift in (("AAA", 0.02), ("BBB", -0.02), ("M&M", 0.0)):
            cl = base + np.cumsum(rng.normal(drift, 0.05, 200))
            eq += minutes(day, sym, sym, list(cl))
        write_part(r, "stocks_1m", day, "EQ", eq)
        write_part(r, "bars_1m", day, "INDEX", minutes(day, "NIFTY 50", "INDEX", list(25000 + np.cumsum(rng.normal(0, 3, 200))), vol=0))
    os.makedirs(os.path.join(r, "data", "instruments"))
    json.dump({"instruments": [{"kind": "stock", "tradingsymbol": s, "prev_close": 101.0} for s in ("AAA", "BBB", "M&M")],
               "expiries": {"NIFTY": ["2026-12-08"]}}, open(os.path.join(r, "data", "instruments", f"{MON}.json"), "w"))
    os.makedirs(os.path.join(r, "data", "hl52"))
    days = pd.bdate_range("2026-11-02", "2026-12-04")
    pd.DataFrame([{"date": d, "symbol": s, "high": 104.0, "low": 99.0, "close": 101.0} for d in days for s in ("AAA", "BBB", "M&M")]) \
        .to_parquet(os.path.join(r, "data", "hl52", "daily.parquet"))
    monkeypatch.setattr(T, "STOCKS", os.path.join(r, "data", "stocks_1m"))
    monkeypatch.setattr(T, "BARS", os.path.join(r, "data", "bars_1m"))
    monkeypatch.setattr(T, "INSTR", os.path.join(r, "data", "instruments"))
    monkeypatch.setattr(T, "HL52", os.path.join(r, "data", "hl52", "daily.parquet"))
    monkeypatch.setattr(T, "sector_map", lambda: {"AAA": "IT", "BBB": "BANK"})
    return r


def built(root):
    t = T.Tape()
    t.build(MON, now=pd.Timestamp(f"{MON} 15:30", tz="Asia/Kolkata").to_pydatetime())
    return t


def test_rows_in_market_labs_shape(root):
    t = built(root)
    rows = t.tree["rows"]
    assert set(rows) == {"AAA", "BBB", "M&M"}
    a = rows["AAA"]
    assert a["sym"] == "AAA" and a["sector"] == "IT" and rows["M&M"]["sector"] == "OTHERS"
    ltp, pct, fo, disp = a["q"]
    assert ltp == pytest.approx(round(t.parts.read(T.STOCKS, MON, "EQ").query("underlying=='AAA'").sort_values("ts")["close"].iloc[-1], 2))
    assert pct == pytest.approx(round((ltp / 101.0 - 1) * 100, 2), abs=0.01)
    assert disp == pytest.approx(round(fo / (5.0 / 101.0 * 100), 2), abs=0.02)     # range from hl52: (104-99)/101
    assert a["pdh"] == 104.0 and a["pdl"] == 99.0
    assert set(a["read"]) == {"struct", "ob", "fvg", "ev"}


def test_paths_bars_and_trail(root):
    t = built(root)
    p = t.tree["path"]["AAA"]
    assert all(int(m) % 5 == 0 for m in list(p)[:-1]) and "0" in p and "199" in p
    assert len(t.tree["bars"]["AAA"]) == 40                            # 200 minutes in 5-minute bars
    assert t.tree["rows"]["AAA"]["trail"] == p["180"]                  # 15 minutes before minute 199, on the 5-minute grid


def test_index_uses_previous_session_across_the_weekend(root):
    t = built(root)
    n = t.tree["idx"]["NIFTY"]
    assert n["expiry"] == "2026-12-08" and n["delay"] == 0
    fri = t.parts.read(T.BARS, FRI, "INDEX")
    assert n["read"]["liq"]["pdh"] == pytest.approx(round(fri["high"].max(), 2))


def test_charts_keep_every_session_up_to_the_limit(root, monkeypatch):
    t = built(root)
    assert set(t.charts["AAA"]) == {str(FRI), str(MON)}
    monkeypatch.setattr(T, "KEEP_SESSIONS", 1)
    t.build(MON)
    assert set(t.charts["AAA"]) == {str(MON)}


def test_quotes_rewrite_only_the_fast_leaf(root):
    t = built(root)
    first = T.flatten(t.tree)
    t.apply_quotes({"AAA": {"ltp": 110.0, "open": 100.0, "prev": 101.0}, "NIFTY": {"ltp": 25100.0, "prev": 25000.0}})
    up = T.diff(first, T.flatten(t.tree))
    assert set(up) == {"tape/rows/AAA/q", "tape/idx/NIFTY/q", "tape/meta/time"}
    assert up["tape/rows/AAA/q"][:3] == [110.0, 8.91, 10.0]


def test_publish_writes_only_what_moved(root):
    t = built(root)
    n1, _ = T.publish(t, dry=True)
    assert n1 > 100
    assert T.publish(t, dry=True) == (0, 0)
    t.tree["rows"].pop("BBB")
    up = T.diff(t.written, T.flatten(t.tree) | {p: v for p, v in t.written.items() if p.startswith("bars1m/")})
    assert up and all(v is None for p, v in up.items() if "/BBB/" in p)


def test_firebase_keys_are_safe():
    assert T.key("M&M") == "M&M" and T.key("BAJAJ-AUTO") == "BAJAJ-AUTO" and T.key("A.B$C") == "A_B_C"


def test_market_status():
    ist = T.IST
    from datetime import datetime
    assert T.market_status(datetime(2026, 12, 7, 10, 0, tzinfo=ist)) == "open"
    assert T.market_status(datetime(2026, 12, 7, 9, 5, tzinfo=ist)) == "pre-open"
    assert T.market_status(datetime(2026, 12, 7, 15, 30, tzinfo=ist)) == "closed"
    assert T.market_status(datetime(2026, 12, 5, 10, 0, tzinfo=ist)) == "closed"            # Saturday
    assert T.market_status(datetime(2026, 12, 7, 10, 0, tzinfo=ist), day=FRI) == "closed"   # old data is never "open"


def test_new_day_reuses_the_sessions_already_held(root, monkeypatch):
    t = T.Tape()
    t.build(FRI)
    reads = []
    orig = T.Tape._chart_day
    monkeypatch.setattr(T.Tape, "_chart_day", lambda self, d: (reads.append(d), orig(self, d)))
    t.build(MON)
    assert reads == []                                   # Friday came from memory, not from its parts again
    assert set(t.charts["AAA"]) == {str(FRI), str(MON)}
    assert t.tree["idx"]["NIFTY"]["read"]["liq"]["pdh"] == pytest.approx(
        round(t.parts.read(T.BARS, FRI, "INDEX")["high"].max(), 2))


def test_an_aged_out_session_is_one_delete_per_stock(root, monkeypatch):
    t = built(root)
    T.publish(t, dry=True)
    monkeypatch.setattr(T, "KEEP_SESSIONS", 1)
    t.build(MON)
    up = T.collapse_deletes(T.diff(t.written, T.flatten(t.tree) | T.flatten_charts(t.charts)),
                            T.flatten(t.tree) | T.flatten_charts(t.charts))
    gone = {p for p, v in up.items() if v is None}
    assert gone == {f"bars1m/{k}/{FRI}" for k in ("AAA", "BBB", "M&M", "NIFTY")}
