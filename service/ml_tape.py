"""Smart Money tape: the data behind the Market Lab pages (firebase/next/ml/), published to /ml.

The pages are Market Lab's own front end (MIT, see quant/smc.py). They expect a local server that
answers /api/sm/live in a few milliseconds. On the public site that server is Firebase, read over
REST, so instead of one big payload re-downloaded every few seconds the tape is a TREE whose leaves
change independently, and the page listens with EventSource: Firebase then sends only the leaves
that moved.

    /ml/tape/meta                 {time, market, session}
    /ml/tape/rows/<KEY>           one stock: {sym, name, sector, q, pdh, pdl, liq, read, trail}
                                  q = [ltp, % change, % from the open, displacement]  (the fast part)
    /ml/tape/idx/<NAME>           NIFTY, BANKNIFTY, SENSEX: {q, read, expiry, delay}
    /ml/tape/path/<KEY>/<m>       % from the open every 5 minutes (m = minutes since 09:15)
    /ml/tape/bars/<KEY>/<i>       today's 5-minute bars [o, h, l, c] for the tiles
    /ml/bars1m/<KEY>/<day>/<m>    1-minute bars [o, h, l, c, v] for the pop-up chart, last few sessions

Two cadences:
  fast  every FAST_S seconds in market hours: one batched Kite ohlc call for every stock and index,
        rewriting only q (one small leaf per stock).
  slow  every SLOW_S seconds: the collector's 1-minute bars (data/stocks_1m, data/bars_1m) give paths,
        5-minute bars, the smart-money read (quant/smc.py) and the chart bars.

Daily levels (previous day high / low / close, a normal day's range) come from data/hl52/daily.parquet,
which hl52.py keeps from NSE's equity bhavcopy.

Runs as its own process (deploy/options-mltape.service), so a slow read here can never hold up the
main publisher's 5-second ticker. Reads data, writes only to Firebase. Never places an order.

    python ml_tape.py                      run (needs FIREBASE_DB_URL, Kite token)
    python ml_tape.py --once --out t.json  build once from the newest session, write to a file
    python ml_tape.py --once --out t.json --day 2026-12-08 --no-quotes
"""
import ctypes
import gc
import glob
import itertools
import json
import os
import sys
import time
import traceback
from datetime import date, datetime, timedelta, timezone

import numpy as np
import pandas as pd

import project_paths
import smc

IST = timezone(timedelta(hours=5, minutes=30))
ROOT = project_paths.ROOT
STOCKS = os.path.join(ROOT, "data", "stocks_1m")
BARS = os.path.join(ROOT, "data", "bars_1m")
INSTR = os.path.join(ROOT, "data", "instruments")
HL52 = os.path.join(ROOT, "data", "hl52", "daily.parquet")

NODE = "/ml"
FAST_S = int(os.environ.get("ML_FAST_SECONDS", "10"))
SLOW_S = int(os.environ.get("ML_SLOW_SECONDS", "60"))
KEEP_SESSIONS = 5                      # chart bars kept per stock (1H needs ~5 sessions for a read)
INDICES = {"NIFTY 50": "NIFTY", "NIFTY BANK": "BANKNIFTY", "SENSEX": "SENSEX"}
KITE_INDEX = {"NIFTY": "NSE:NIFTY 50", "BANKNIFTY": "NSE:NIFTY BANK", "SENSEX": "BSE:SENSEX"}
ORIGIN = pd.Timestamp("2000-01-03 03:45", tz="UTC")       # 09:15 IST: 5-minute buckets start here
DEFAULT_RANGE = 2.0                    # % — a normal day's range when there is no history (Market Lab's default)


def key(sym):
    """Firebase keys cannot hold . $ # [ ] /; the row keeps the real symbol in `sym`."""
    for ch in ".$#[]/":
        sym = sym.replace(ch, "_")
    return sym


def r2(x):
    return None if x is None or (isinstance(x, float) and x != x) else round(float(x), 2)


def session_minute(ts):
    t = pd.Timestamp(ts).tz_convert(IST)
    return t.hour * 60 + t.minute - 555


# ----------------------------------------------------------------------------- reading the collector's parts
class Parts:
    """Every Parquet part of one partition for one session, re-reading only parts that changed.
    Keeps one session per partition, so a long-running process does not grow day after day."""

    def __init__(self):
        self.cache = {}                 # (base, part) -> (day, {path: (sig, df)})

    def read(self, base, day, part):
        k = (base, part)
        d, files = self.cache.get(k, (None, {}))
        if d != str(day):
            files = {}
        frames, keep = [], {}
        for path in sorted(glob.glob(os.path.join(base, f"date={day}", f"underlying={part}", "*.parquet"))):
            try:
                st = os.stat(path)
            except OSError:
                continue
            sig = (st.st_mtime, st.st_size)
            hit = files.get(path)
            if hit and hit[0] == sig:
                keep[path] = hit
                frames.append(hit[1])
                continue
            try:
                df = pd.read_parquet(path, columns=["ts", "tradingsymbol", "underlying", "open", "high", "low",
                                                    "close", "volume", "pv"])
            except Exception:  # noqa: BLE001 -- half-written part; the next pass gets it
                if hit:
                    keep[path] = hit
                    frames.append(hit[1])
                continue
            keep[path] = (sig, df)
            frames.append(df)
        self.cache[k] = (str(day), keep)
        return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()


def sessions(base=None):
    base = base or STOCKS
    out = []
    for p in glob.glob(os.path.join(base, "date=*")):
        try:
            out.append(date.fromisoformat(os.path.basename(p).split("=", 1)[1]))
        except ValueError:
            pass
    return sorted(out)


def instruments(day):
    """The day's instrument master: stocks with their previous close, and the index expiries."""
    try:
        d = json.load(open(os.path.join(INSTR, f"{day}.json")))
    except (OSError, ValueError):
        return {}, {}
    stocks = {r["tradingsymbol"]: r for r in d.get("instruments", []) if r.get("kind") == "stock"}
    exps = {k: v[0] for k, v in (d.get("expiries") or {}).items() if v}
    return stocks, exps


def sector_map():
    try:
        import sectors as SEC
        return {k: str(v.get("sector") or "Others").upper() for k, v in SEC.load().items()}
    except Exception:  # noqa: BLE001 -- chips fall back to OTHERS, the tape still works
        return {}


def daily_levels(day, path=None):
    """{symbol: {"pdh", "pdl", "pdc", "range", "daily"}} from sessions BEFORE `day`.
    range = average (high - low) / close over the last 20 sessions, in %."""
    try:
        h = pd.read_parquet(path or HL52)
    except Exception:  # noqa: BLE001
        return {}
    h = h[pd.to_datetime(h["date"]).dt.date < day]
    out = {}
    for sym, g in h.groupby("symbol"):
        g = g.sort_values("date").tail(30)
        if g.empty:
            continue
        last = g.iloc[-1]
        rng = ((g["high"] - g["low"]) / g["close"] * 100).tail(20)
        idx = pd.DatetimeIndex([pd.Timestamp(str(pd.Timestamp(x).date()) + " 15:30", tz="Asia/Kolkata").tz_convert("UTC")
                                for x in g["date"]])
        out[sym] = {"pdh": float(last["high"]), "pdl": float(last["low"]), "pdc": float(last["close"]),
                    "range": float(rng.mean()) if len(rng) >= 5 else DEFAULT_RANGE,
                    "daily": pd.DataFrame({"high": g["high"].values, "low": g["low"].values,
                                           "close": g["close"].values}, index=idx)}
    return out


# ----------------------------------------------------------------------------- building the tape
def minute_frame(g):
    """One symbol's 1-minute bars as an OHLCV frame on a UTC index."""
    g = g.sort_values("ts").drop_duplicates("ts", keep="last")
    idx = pd.DatetimeIndex(pd.to_datetime(g["ts"], utc=True))
    return pd.DataFrame({"open": g["open"].values, "high": g["high"].values, "low": g["low"].values,
                         "close": g["close"].values, "volume": g["volume"].fillna(0).astype(float).values}, index=idx)


def bars5(m1):
    if m1 is None or m1.empty:
        return None
    df = m1.resample("5min", origin=ORIGIN).agg({"open": "first", "high": "max", "low": "min", "close": "last",
                                                 "volume": "sum"}).dropna(subset=["close"])
    return df


def path5(m1, base):
    """% from the open, one point every 5 minutes plus the latest minute: {minute: value}."""
    if m1 is None or m1.empty or not base:
        return {}
    out = {}
    mins = [session_minute(t) for t in m1.index]
    vals = (m1["close"].values / base - 1) * 100
    for m, v in zip(mins, vals):
        if 0 <= m <= 375 and m % 5 == 0:
            out[str(m)] = round(float(v), 3)
    if mins and 0 <= mins[-1] <= 375:
        out[str(mins[-1])] = round(float(vals[-1]), 3)
    return out


def trail_of(path, now_m):
    """Where the stock stood 15 minutes ago (the bead's trail)."""
    pts = sorted((int(m), v) for m, v in path.items())
    before = [v for m, v in pts if m <= now_m - 15]
    return before[-1] if before else None


def stock_row(sym, m1, lv, sector, prev_close, quote=None):
    """One stock's row, in Market Lab's /api/sm/live shape (rank and side are set by the page)."""
    if m1 is None or m1.empty:
        return None, {}, {}
    q = quote or {}
    ltp = q.get("ltp") or float(m1["close"].iloc[-1])
    prev = q.get("prev") or prev_close or (lv or {}).get("pdc")
    opn = q.get("open") or float(m1["open"].iloc[0])
    if not (ltp and prev and opn):
        return None, {}, {}
    fo = (ltp / opn - 1) * 100
    rng = (lv or {}).get("range") or DEFAULT_RANGE
    b5 = bars5(m1)
    path = path5(m1, opn)
    hi = max(float(m1["high"].max()), q.get("high") or 0)
    lo = min(float(m1["low"].min()), q.get("low") or 1e18)
    row = {"sym": sym, "name": sym, "sector": sector or "OTHERS",
           "q": [r2(ltp), r2((ltp / prev - 1) * 100), r2(fo), r2(fo / rng)]}
    if lv:
        row["pdh"], row["pdl"] = r2(lv["pdh"]), r2(lv["pdl"])
        row["liq"] = [k for k, hit in (("PDH", hi > lv["pdh"]), ("PDL", 0 < lo < lv["pdl"])) if hit]
    rd = smc.tape_read(b5, (lv or {}).get("daily"))
    row["read"] = rd and {k: rd[k] for k in ("struct", "ob", "fvg", "ev")}
    bars = {str(i): [r2(x) for x in r] for i, r in enumerate(b5[["open", "high", "low", "close"]].values)} if b5 is not None else {}
    return row, path, bars


def index_row(name, m1, prev_close, daily, expiry, quote=None):
    if m1 is None or m1.empty:
        return None, {}, {}
    q = quote or {}
    ltp = q.get("ltp") or float(m1["close"].iloc[-1])
    base = float(m1["close"].iloc[0])           # Market Lab's base for an index: the first minute's close
    prev = q.get("prev") or prev_close
    b5 = bars5(m1)
    rd = smc.tape_read(b5, daily)
    row = {"q": [r2(ltp), r2((ltp / prev - 1) * 100) if prev else None, r2((ltp / base - 1) * 100)],
           "read": rd, "expiry": expiry, "delay": 0}
    bars = {str(i): [r2(x) for x in r] for i, r in enumerate(b5[["open", "high", "low", "close"]].values)} if b5 is not None else {}
    return row, path5(m1, base), bars


def chart_bars(m1):
    """{minute: [o, h, l, c, v]} for the pop-up chart."""
    out = {}
    for t, r in zip(m1.index, m1[["open", "high", "low", "close", "volume"]].values):
        m = session_minute(t)
        if -15 <= m <= 400:
            out[str(m)] = [r2(r[0]), r2(r[1]), r2(r[2]), r2(r[3]), int(r[4])]
    return out


class Bars:
    """One stock's chart bars for one session, as arrays: same content as chart_bars()'s dict, about 40
    bytes a bar instead of several hundred. Five sessions of every stock are some 400,000 bars, and as
    dicts of lists they were most of this process's memory. Never changed once made, so the same object
    can stand for "what is held" and "what was written"."""
    __slots__ = ("minutes", "prices", "volume")

    def __init__(self, bars):
        self.minutes = np.array([int(m) for m in bars], dtype=np.int16)
        self.prices = np.array([[np.nan if x is None else x for x in b[:4]] for b in bars.values()],
                               dtype=np.float64).reshape(-1, 4)
        self.volume = np.array([b[4] for b in bars.values()], dtype=np.int64)

    def dict(self):
        return {str(m): [None if x != x else x for x in p] + [v]
                for m, p, v in zip(self.minutes.tolist(), self.prices.tolist(), self.volume.tolist())}

    def items(self):
        return self.dict().items()


def market_status(now=None, day=None):
    now = now or datetime.now(IST)
    if day is not None and day != now.date():
        return "closed"
    if now.weekday() >= 5:
        return "closed"
    hm = now.strftime("%H:%M")
    if "09:00" <= hm < "09:15":
        return "pre-open"
    return "open" if "09:15" <= hm < "15:30" else "closed"


class Tape:
    """The tape's state: the tree last built, the leaves last written, the levels for the day."""

    def __init__(self):
        self.parts = Parts()
        self.tree = None
        self.charts = {}              # key -> {day: Bars}
        self.written = {}             # flat path -> value, for the tape itself
        self.written_charts = {}      # key -> {day: Bars}, the chart sessions as last written
        self.day = None
        self.levels, self.sectors, self.stocks, self.expiries = {}, {}, {}, {}
        self.index_prev = {}          # name -> (prev close, daily frame)
        self.index_base = {}          # name -> the first minute's close (an index's "open" for the tape)
        self.quotes = {}

    # -- once a day
    def start_day(self, day):
        self.day = day
        self.stocks, self.expiries = instruments(day)
        self.levels = daily_levels(day)
        self.sectors = sector_map()
        # Earlier sessions for the chart. A running process already holds them from the days it built
        # (yesterday's bars are in self.charts since yesterday), so only a fresh start reads old parts:
        # a cold read of a past session is hundreds of files, and it would land at 09:15.
        prev = [d for d in sessions() if d < day][-(KEEP_SESSIONS - 1):]
        have = set().union(*(set(v) for v in self.charts.values())) if self.charts else set()
        for d in prev:
            if str(d) not in have:
                self._chart_day(d)
        self.index_prev = self._index_prev(day)

    def _index_prev(self, day):
        """Previous session's close and a two-row daily frame per index, from the chart bars already held."""
        out = {}
        for name in INDICES.values():
            days = sorted(d for d in self.charts.get(name, {}) if d < str(day))
            if not days:
                continue
            held = self.charts[name][days[-1]].dict()
            bars = list(held.values())
            if not bars:
                continue
            idx = pd.DatetimeIndex([pd.Timestamp(f"{days[-1]} 15:30", tz="Asia/Kolkata").tz_convert("UTC")])
            d1 = pd.DataFrame({"high": [max(b[1] for b in bars)], "low": [min(b[2] for b in bars)],
                               "close": [held[max(held, key=int)][3]]}, index=idx)
            # read() wants at least two daily rows and takes the LAST one before today. The filler goes a day
            # EARLIER, so it can never be the one taken, whatever the gap to today (weekends, holidays).
            filler = pd.DataFrame({"high": [np.nan], "low": [np.nan], "close": [np.nan]}, index=idx - pd.Timedelta(days=1))
            out[name] = (float(d1["close"].iloc[0]), pd.concat([filler, d1]))
        return out

    def _chart_day(self, day):
        eq = self.parts.read(STOCKS, day, "EQ")
        for sym, g in (eq.groupby("underlying") if not eq.empty else []):
            self.charts.setdefault(key(sym), {})[str(day)] = Bars(chart_bars(minute_frame(g)))
        ix = self.parts.read(BARS, day, "INDEX")
        for ts, name in INDICES.items():
            g = ix[ix["tradingsymbol"] == ts] if not ix.empty else ix
            if len(g):
                self.charts.setdefault(name, {})[str(day)] = Bars(chart_bars(minute_frame(g)))

    # -- every SLOW_S
    def build(self, day, now=None):
        if day != self.day:
            self.start_day(day)
        now = now or datetime.now(IST)
        eq = self.parts.read(STOCKS, day, "EQ")
        ix = self.parts.read(BARS, day, "INDEX")
        rows, paths, bars = {}, {}, {}
        last_m = 0
        for sym, g in (eq.groupby("underlying") if not eq.empty else []):
            m1 = minute_frame(g)
            k = key(sym)
            prev_close = (self.stocks.get(sym) or {}).get("prev_close")
            row, p, b = stock_row(sym, m1, self.levels.get(sym), self.sectors.get(sym), prev_close, self.quotes.get(sym))
            if row is None:
                continue
            last_m = max(last_m, session_minute(m1.index[-1]))
            rows[k], paths[k], bars[k] = row, p, b
            self.charts.setdefault(k, {})[str(day)] = Bars(chart_bars(m1))
        idx = {}
        for ts, name in INDICES.items():
            g = ix[ix["tradingsymbol"] == ts] if not ix.empty else ix
            if not len(g):
                continue
            m1 = minute_frame(g)
            self.index_base[name] = float(m1["close"].iloc[0])
            pc, daily = self.index_prev.get(name, (None, None))
            row, p, b = index_row(name, m1, pc, daily, self.expiries.get(name), self.quotes.get(name))
            if row is None:
                continue
            idx[name], paths[name], bars[name] = row, p, b
            self.charts.setdefault(name, {})[str(day)] = Bars(chart_bars(m1))
        now_m = min(last_m, 375)
        for k, row in rows.items():
            row["trail"] = trail_of(paths[k], now_m)
        for days in self.charts.values():                # keep the last few sessions only
            for d in sorted(days)[:-KEEP_SESSIONS]:
                days.pop(d)
        self.tree = {"meta": {"time": now.isoformat(timespec="seconds"), "market": market_status(now, day),
                              "session": str(day)},
                     "rows": rows, "idx": idx, "path": paths, "bars": bars}
        return self.tree

    # -- every FAST_S
    def apply_quotes(self, quotes, now=None):
        """Refresh q (price, change, move since the open, displacement) from a batched quote."""
        self.quotes = quotes
        if not self.tree:
            return
        for k, row in self.tree["rows"].items():
            qt = quotes.get(row["sym"])
            if not qt or not qt.get("ltp") or not qt.get("prev") or not qt.get("open"):
                continue
            lv = self.levels.get(row["sym"]) or {}
            fo = (qt["ltp"] / qt["open"] - 1) * 100
            row["q"] = [r2(qt["ltp"]), r2((qt["ltp"] / qt["prev"] - 1) * 100), r2(fo), r2(fo / (lv.get("range") or DEFAULT_RANGE))]
        for name, row in self.tree["idx"].items():
            qt = quotes.get(name)
            base = self.index_base.get(name)
            if not qt or not qt.get("ltp"):
                continue
            row["q"] = [r2(qt["ltp"]), r2((qt["ltp"] / qt["prev"] - 1) * 100) if qt.get("prev") else row["q"][1],
                        r2((qt["ltp"] / base - 1) * 100) if base else row["q"][2]]
        self.tree["meta"]["time"] = (now or datetime.now(IST)).isoformat(timespec="seconds")


# ----------------------------------------------------------------------------- replay archive (Phase 2.3)
# One compact copy of a finished session, for the page's Replay mode (Market Lab's own replay bar):
#   /replay/stocks/index/<day>   {stocks, kb}
#   /replay/stocks/<day>         {meta, rows: {KEY: {sym, name, sector, pdh, pdl, x: [prev, open, range]}},
#                                 idx: {NAME: {expiry, x: [prev, base]}}, path, bars, reads: {KEY: {m: read}}}
# The browser (ml/mlapi.js) rebuilds the tape as it stood at any 5-minute mark from these: price from the
# bars, change from x, displacement from x[2], the trail from the path, sweeps from pdh / pdl, and the read
# that was showing then (recorded here with the same smc.tape_read the live tape uses, only when it changed).
REPLAY = "/replay/stocks"
REPLAY_KEEP = 60                      # sessions kept; older ones are pruned


def _steady(rd):
    """A read without its price-relative parts (each zone's dist_pct), which move with every bar. The
    browser recomputes them from the price at the replayed minute; what is left only changes on an
    actual structure event, so most stocks record a handful of entries a day instead of one per bar."""
    out = dict(rd)
    for k in ("ob", "fvg"):
        if isinstance(out.get(k), dict):
            out[k] = {kk: vv for kk, vv in out[k].items() if kk != "dist_pct"}
    for k in ("order_blocks", "fvgs"):
        if isinstance(out.get(k), list):
            out[k] = [{kk: vv for kk, vv in z.items() if kk != "dist_pct"} if isinstance(z, dict) else z for z in out[k]]
    return out


def pack_read(rd):
    """A tile's steady read as a short list, field names dropped (the archive repeats it per change):
    [struct [type, dir, time] | 0, ob [dir, lo, hi, time, tested 1/0] | 0, fvg [dir, lo, hi, time, status] | 0].
    ml/mlapi.js unpacks it back to Market Lab's dict shape."""
    s, o, f = rd.get("struct"), rd.get("ob"), rd.get("fvg")
    return [[s.get("type"), s.get("dir"), s.get("time")] if s else 0,
            [o.get("dir"), o.get("lo"), o.get("hi"), o.get("time"), 1 if o.get("tested") else 0] if o else 0,
            [f.get("dir"), f.get("lo"), f.get("hi"), f.get("time"), f.get("status")] if f else 0]


def read_changes(b5, daily, fields=("struct", "ob", "fvg", "ev")):
    """{minute: read} at every 5-minute mark where the tile's read changed (0 = no read yet), plus
    "ev": the day's structure events [minute, +1/-1] once, from the last read.

    Minute m shows the bars before it, so the read at m uses the first m // 5 bars. The event list
    only grows during the day, so it is stored once and the browser keeps the events before m,
    instead of repeating the whole list in every entry."""
    out, last, ev = {}, "unset", []
    if b5 is None or not len(b5):
        return out
    for i in range(1, len(b5) + 1):
        rd = smc.tape_read(b5.iloc[:i], daily) if i >= 12 else None
        if rd and rd.get("ev"):
            ev = rd["ev"]
        rd = _steady({k: rd[k] for k in (fields or rd) if k in rd and k != "ev"}) if rd else None
        if rd and fields:                                   # a stock tile: packed (indices keep the full dict)
            rd = pack_read(rd)
        if rd != last:
            out[str(5 * i)] = rd if rd else 0
            last = rd
    if ev:
        out["ev"] = ev
    return out


def archive_day(day):
    """The replay archive of one finished session (a plain dict, not yet written)."""
    t = Tape()
    t.day = day
    t.stocks, t.expiries = instruments(day)
    t.levels = daily_levels(day)
    t.sectors = sector_map()
    earlier = [d for d in sessions() if d < day]
    if earlier:
        t._chart_day(earlier[-1])                  # the previous session's index bars: prev close and daily frame
    t.index_prev = t._index_prev(day)
    end = datetime.combine(day, datetime.min.time(), IST).replace(hour=15, minute=30)
    tree = t.build(day, now=end)
    eq, ix = t.parts.read(STOCKS, day, "EQ"), t.parts.read(BARS, day, "INDEX")
    rows, idx, reads = {}, {}, {}
    for sym, g in (eq.groupby("underlying") if not eq.empty else []):
        k = key(sym)
        live_row = tree["rows"].get(k)
        if not live_row:
            continue
        m1, lv = minute_frame(g), t.levels.get(sym) or {}
        prev = (t.stocks.get(sym) or {}).get("prev_close") or lv.get("pdc")
        rows[k] = {"sym": sym, "name": live_row.get("name", sym), "sector": live_row.get("sector", "OTHERS"),
                   "x": [r2(prev), r2(float(m1["open"].iloc[0])), round(float(lv.get("range") or DEFAULT_RANGE), 4)]}
        if "pdh" in live_row:
            rows[k]["pdh"], rows[k]["pdl"] = live_row["pdh"], live_row["pdl"]
        reads[k] = read_changes(bars5(m1), lv.get("daily"))
    for ts, name in INDICES.items():
        g = ix[ix["tradingsymbol"] == ts] if not ix.empty else ix
        if not len(g) or name not in tree["idx"]:
            continue
        m1 = minute_frame(g)
        pc, daily = t.index_prev.get(name, (None, None))
        idx[name] = {"expiry": tree["idx"][name].get("expiry"), "x": [r2(pc), r2(float(m1["close"].iloc[0]))]}
        reads[name] = read_changes(bars5(m1), daily, fields=None)
    return {"meta": {"session": str(day), "built": datetime.now(IST).isoformat(timespec="seconds"), "stocks": len(rows)},
            "rows": rows, "idx": idx, "path": tree["path"], "bars": tree["bars"], "reads": reads}


def archived_days():
    try:
        return set((db().reference(f"{REPLAY}/index").get(shallow=True) or {}).keys())
    except Exception:  # noqa: BLE001
        return set()


def publish_archive(arch, keep=REPLAY_KEEP, dry=False):
    """Write one session's archive and its index entry, then prune sessions beyond `keep`."""
    day, body = arch["meta"]["session"], clean(arch)
    kb = round(len(json.dumps(body, separators=(",", ":"), default=str)) / 1024)
    if dry:
        return kb, []
    db().reference(f"{REPLAY}/{day}").set(body)
    db().reference(f"{REPLAY}/index/{day}").set({"stocks": arch["meta"]["stocks"], "kb": kb})
    have = sorted(archived_days())
    old = have[:-keep] if len(have) > keep else []
    if old:
        db().reference(REPLAY).update({**{d: None for d in old}, **{f"index/{d}": None for d in old}})
    return kb, old


def run_archive(days, dry=False):
    for d in days:
        t0 = time.time()
        try:
            arch = archive_day(d)
            kb, pruned = publish_archive(arch, dry=dry)
            print(f"replay {d}: {arch['meta']['stocks']} stocks, {kb} KB in {time.time() - t0:.0f}s"
                  f"{' (dry)' if dry else ''}{f', pruned {pruned}' if pruned else ''}", flush=True)
        except Exception as e:  # noqa: BLE001 -- one bad day must not stop the rest
            print(f"replay {d}: {type(e).__name__}: {e}", flush=True)


# ----------------------------------------------------------------------------- writing only what moved
def flatten(tree):
    """Leaves at the depth the page reads them: meta/<f>, rows/<k>/<f>, idx/<k>/<f>, path/<k>/<m>,
    bars/<k>/<i>. A leaf may itself be a dict or list (read, liq, q); it is rewritten whole."""
    out = {}
    for f, v in (tree.get("meta") or {}).items():
        out[f"tape/meta/{f}"] = v
    for top in ("rows", "idx", "path", "bars"):
        for k, d in (tree.get(top) or {}).items():
            for f, v in d.items():
                out[f"tape/{top}/{k}/{f}"] = v
    return out


def diff(old, new):
    """The multi-path update that turns `old` into `new`: changed leaves, and None for removed ones."""
    up = {p: v for p, v in new.items() if old.get(p) != v}
    for p in old:
        if p not in new:
            up[p] = None
    return up


def chart_changes(old, new):
    """The chart leaves that turn `old` into `new`, one at a time so a first write never holds them all.
    A session that aged out is one delete of its day node, not ~375 removed leaves per stock."""
    for k, days in new.items():
        for d, bars in days.items():
            was = old.get(k, {}).get(d)
            if was is bars:
                continue
            for m, v in diff(was.dict() if was else {}, bars.dict()).items():
                yield f"bars1m/{k}/{d}/{m}", v
    for k, days in old.items():
        for d in days:
            if d not in new.get(k, {}):
                yield f"bars1m/{k}/{d}", None


def prune_remote(tape, dry=False):
    """Chart sessions left in Firebase by an earlier run (the process was down when they aged out)."""
    keep = set(tape.charts.get("NIFTY", {}))
    if not keep or dry:
        return 0
    there = db().reference(f"{NODE}/bars1m/NIFTY").get(shallow=True) or {}
    stale = [d for d in there if d not in keep]
    if stale:
        db().reference(NODE).update({f"bars1m/{k}/{d}": None for k in tape.charts for d in stale})
    return len(stale)


def clean(v):
    """RTDB drops None inside objects and rejects NaN: drop both, keep everything else."""
    if isinstance(v, dict):
        return {k: clean(x) for k, x in v.items() if x is not None and not (isinstance(x, float) and x != x)}
    if isinstance(v, list):
        return [None if (isinstance(x, float) and x != x) else clean(x) for x in v]
    return v


_db = None


def db():
    global _db
    if _db is None:
        import firebase_admin
        from firebase_admin import credentials, db as rtdb
        url = os.environ.get("FIREBASE_DB_URL", "").strip()
        cred = os.environ.get("FIREBASE_CREDENTIALS", "/home/ubuntu/.firebase-service-account.json")
        if not url:
            sys.exit("FIREBASE_DB_URL is not set -- put it in /home/ubuntu/.env")
        if not firebase_admin._apps:
            firebase_admin.initialize_app(credentials.Certificate(cred), {"databaseURL": url})
        _db = rtdb
    return _db


def publish(tape, charts_too=True, dry=False):
    new = flatten(tape.tree or {})
    moved = diff(tape.written, new).items()
    if charts_too:
        moved = itertools.chain(moved, chart_changes(tape.written_charts, tape.charts))
    moved, n, size = iter(moved), 0, 0
    while part := dict(itertools.islice(moved, 5000)):
        body = {p: (None if v is None else clean(v)) for p, v in part.items()}     # slices, not one 5 MB request
        if not dry:
            db().reference(NODE).update(body)
        n += len(body)
        size += len(json.dumps(body, default=str))
    if n:
        tape.written = new
        if charts_too:
            tape.written_charts = {k: dict(days) for k, days in tape.charts.items()}
    return n, size


def release_memory():
    """Hand the memory a slow pass freed back to the system (glibc keeps it otherwise; see publisher.py)."""
    gc.collect()
    try:
        ctypes.CDLL("libc.so.6").malloc_trim(0)
    except (OSError, AttributeError):                    # not glibc (Windows, macOS): nothing to do
        pass


# ----------------------------------------------------------------------------- quotes
def kite_quotes(symbols):
    """One batched Kite ohlc call: {symbol or index name: {ltp, open, high, low, prev}}."""
    import session as kite_session
    kite = kite_session.get_kite()
    want = [f"NSE:{s}" for s in symbols] + list(KITE_INDEX.values())
    back = {v: k for k, v in KITE_INDEX.items()}
    out = {}
    for i in range(0, len(want), 900):                   # ohlc takes up to 1,000 instruments a call
        for inst, v in kite.ohlc(want[i:i + 900]).items():
            o = v.get("ohlc") or {}
            name = back.get(inst, inst.split(":", 1)[1])
            out[name] = {"ltp": v.get("last_price"), "open": o.get("open"), "high": o.get("high"),
                         "low": o.get("low"), "prev": o.get("close")}
    return out


# ----------------------------------------------------------------------------- loop
def run_once(day=None, quotes=True, out=None):
    t = Tape()
    day = day or (sessions()[-1] if sessions() else None)
    if day is None:
        sys.exit("no stock sessions in data/stocks_1m")
    t.start_day(day)
    if quotes:
        try:
            t.quotes = kite_quotes([r for r in t.stocks])
        except Exception as e:  # noqa: BLE001
            print(f"quotes skipped: {e}", flush=True)
    end = datetime.combine(day, datetime.min.time(), IST).replace(hour=15, minute=30)
    t.build(day, now=min(datetime.now(IST), end) if day == datetime.now(IST).date() else end)
    tree = {"tape": t.tree, "bars1m": {k: {d: b.dict() for d, b in days.items()} for k, days in t.charts.items()}}
    if out:
        with open(out, "w") as f:
            json.dump(clean(tree), f, separators=(",", ":"), default=str)
        print(f"wrote {out}: {len(t.tree['rows'])} stocks, {len(t.tree['idx'])} indices, "
              f"{os.path.getsize(out) / 1024:.0f} KB", flush=True)
    return tree


def main():
    if "--archive" in sys.argv:
        # python ml_tape.py --archive              the newest finished session
        # python ml_tape.py --archive --day D      one session
        # python ml_tape.py --archive --backfill   every collected session not archived yet (oldest first)
        a, now = sys.argv, datetime.now(IST)
        done = [d for d in sessions() if d < now.date() or market_status(now) == "closed" and now.strftime("%H:%M") >= "15:35"]
        if "--day" in a:
            days = [date.fromisoformat(a[a.index("--day") + 1])]
        elif "--backfill" in a:
            have = archived_days()
            days = [d for d in done if str(d) not in have][-REPLAY_KEEP:]
        else:
            days = done[-1:]
        run_archive(days, dry="--dry" in a)
        return 0
    if "--once" in sys.argv:
        a = sys.argv
        day = date.fromisoformat(a[a.index("--day") + 1]) if "--day" in a else None
        out = a[a.index("--out") + 1] if "--out" in a else None
        run_once(day, quotes="--no-quotes" not in a, out=out)
        return 0
    tape, last_slow, last_fast, quote_err, pruned = Tape(), 0.0, 0.0, 0.0, None
    print(f"ml_tape up · fast {FAST_S}s · slow {SLOW_S}s", flush=True)
    while True:
        try:
            now = datetime.now(IST)
            live = market_status(now) == "open"
            days = sessions()
            day = days[-1] if days else None
            if day and time.time() - last_slow >= (SLOW_S if live else SLOW_S * 10):
                last_slow = time.time()
                t0 = time.time()
                tape.build(day, now)
                n, size = publish(tape)
                if n:
                    print(f"{now:%H:%M:%S} slow {len(tape.tree['rows'])} stocks, {n} leaves, {size / 1024:.1f} KB "
                          f"in {time.time() - t0:.1f}s", flush=True)
                if pruned != day:
                    pruned = day
                    k = prune_remote(tape)
                    if k:
                        print(f"pruned {k} old chart session(s) from Firebase", flush=True)
                release_memory()
            if live and tape.tree and time.time() - last_fast >= FAST_S:
                last_fast = time.time()
                try:
                    q = kite_quotes([v["sym"] for v in tape.tree["rows"].values()])
                except Exception as e:  # noqa: BLE001 -- no quote this round; the minute bars still move the tape
                    if time.time() - quote_err > 300:
                        quote_err = time.time()
                        print(f"quotes failed: {type(e).__name__}: {str(e)[:160]}", flush=True)
                    q = None
                if q:
                    tape.apply_quotes(q)
                    publish(tape, charts_too=False)
        except Exception:  # noqa: BLE001 -- one bad pass must not end the tape for the day
            traceback.print_exc()
        time.sleep(1)


if __name__ == "__main__":
    sys.exit(main() or 0)
