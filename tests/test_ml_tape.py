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
    up = T.diff(t.written, T.flatten(t.tree))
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
    up = dict(T.chart_changes(t.written_charts, t.charts))
    gone = {p for p, v in up.items() if v is None}
    assert gone == {f"bars1m/{k}/{FRI}" for k in ("AAA", "BBB", "M&M", "NIFTY")}


# ----------------------------------------------------------------------------- replay archive (Phase 2.3)
def test_archive_day_has_what_the_browser_needs_to_rebuild_any_minute(root):
    a = T.archive_day(MON)
    assert a["meta"]["session"] == str(MON) and a["meta"]["stocks"] == 3
    r = a["rows"]["M&M"]                                           # & is a legal Firebase key character
    assert r["sym"] == "M&M" and r["sector"] == "OTHERS" and len(r["x"]) == 3
    assert r["x"][0] == 101.0                                      # previous close from the instrument master
    assert a["rows"]["AAA"]["sector"] == "IT" and "pdh" in a["rows"]["AAA"]
    assert set(a["path"]) >= {"AAA", "BBB", "M&M", "NIFTY"} and set(a["bars"]) >= {"AAA", "NIFTY"}
    assert len(a["bars"]["AAA"]) == 40                             # 200 minutes = 40 five-minute bars
    assert "NIFTY" in a["idx"] and len(a["idx"]["NIFTY"]["x"]) == 2


def test_reads_are_recorded_only_when_they_change(root):
    a = T.archive_day(MON)
    rd = a["reads"]["AAA"]
    assert rd["5"] == 0                                           # under 12 bars: no read yet
    marks = sorted(int(m) for m in rd if m != "ev")
    assert marks == sorted(set(marks)) and all(m % 5 == 0 and 5 <= m <= 200 for m in marks)
    vals = [rd[str(m)] for m in marks]
    assert all(not (isinstance(v, dict) and "ev" in v) for v in vals)   # events stored once, not per entry
    assert all(vals[i] != vals[i + 1] for i in range(len(vals) - 1))   # consecutive entries differ


def test_publish_archive_dry_reports_size_and_writes_nothing(root, monkeypatch):
    monkeypatch.setattr(T, "db", lambda: (_ for _ in ()).throw(AssertionError("no Firebase in a dry run")))
    kb, pruned = T.publish_archive(T.archive_day(MON), dry=True)
    assert kb > 0 and pruned == []


def test_archived_reads_drop_the_price_relative_distance():
    rd = {"struct": {"type": "BOS", "dir": "bull", "time": "10:30"},
          "ob": {"dir": 1, "lo": 99.0, "hi": 100.0, "time": "10:05", "dist_pct": -0.5, "tested": False},
          "fvg": None, "ev": [[75, 1]]}
    s = T._steady(rd)
    assert "dist_pct" not in s["ob"] and s["ob"]["lo"] == 99.0 and s["struct"] == rd["struct"] and s["fvg"] is None
    assert rd["ob"]["dist_pct"] == -0.5                            # the original is not changed


def test_pack_read_keeps_every_field_the_tile_shows():
    rd = {"struct": {"type": "CHoCH", "dir": "bull", "time": "11:20"},
          "ob": {"dir": 1, "lo": 99.0, "hi": 100.0, "time": 1796630000, "tested": True}, "fvg": None}
    assert T.pack_read(rd) == [["CHoCH", "bull", "11:20"], [1, 99.0, 100.0, 1796630000, 1], 0]
    assert T.pack_read({"struct": None, "ob": None, "fvg": None}) == [0, 0, 0]


# ----------------------------------------------------------------------------- compact chart bars
def test_compact_bars_give_back_exactly_what_went_in():
    bars = {"-3": [1.1, 2.25, 0.07, 1.0, 0], "0": [None, 101.35, 99.99, 100.0, 9_876_543_210], "375": [5.0, 5.0, 5.0, 5.0, 7]}
    assert T.Bars(bars).dict() == bars
    assert T.Bars({}).dict() == {}
    assert json.dumps(T.Bars(bars).dict()) == json.dumps(bars)


def test_a_new_minute_writes_only_its_own_chart_bars(root):
    t = built(root)
    T.publish(t, dry=True)
    was = t.charts["AAA"][str(MON)].dict()
    t.charts["AAA"][str(MON)] = T.Bars({**was, "199": [1.0, 2.0, 0.5, 1.5, 10], "200": [1.0, 2.0, 0.5, 1.5, 10]})
    assert set(dict(T.chart_changes(t.written_charts, t.charts))) == {f"bars1m/AAA/{MON}/199", f"bars1m/AAA/{MON}/200"}


def test_a_failed_write_is_tried_again_in_full(root, monkeypatch):
    t = built(root)
    want, _ = T.publish(built(root), dry=True)

    class Down:
        def reference(self, path):
            raise ConnectionError("no network")
    monkeypatch.setattr(T, "db", lambda: Down())
    with pytest.raises(ConnectionError):
        T.publish(t)
    assert T.publish(t, dry=True)[0] == want
