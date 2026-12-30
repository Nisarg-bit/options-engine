"""Smart-money read of one intraday chart: swing structure (BOS / CHoCH), order blocks, fair value
gaps, liquidity (previous day high / low, opening range) and their sweeps, VWAP, and the day's events.

Ported from Market Lab (sm/structure.py and sm/smc.py), which is
    Copyright (c) 2026 Market Lab contributors, MIT licence: https://github.com/heysanjeevv/market-lab
The algorithms are unchanged so that the Smart Money page reads our data exactly as it reads its own.
What changed: one module instead of two (the server imports flat, and `structure` is too generic a
name there), only the parts the read needs, and `tape_read` (Market Lab's feed._read) lives here.

firebase/next/ml/mlsmc.js is the same code in JavaScript, for the pop-up chart's timeframes;
tests/test_smc.py holds the two to agreement.

Bars: a DataFrame with open, high, low, close (volume optional) and a tz-aware UTC DatetimeIndex.
Pattern finding only: these are chart shapes, not real resting orders, and not advice.
"""
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

IST = ZoneInfo("Asia/Kolkata")


# ----------------------------------------------------------------------------- structure
def atr(df, n=14):
    pc = df["close"].shift()
    tr = pd.concat([df["high"] - df["low"], (df["high"] - pc).abs(), (df["low"] - pc).abs()], axis=1).max(axis=1)
    return tr.ewm(alpha=1 / n, adjust=False).mean()


def swings(df, n=3):
    """Fractal pivots: a high higher than the n bars each side (and the mirror for lows).
    A pivot is only known n bars later, so `confirmed_at` is when it could be traded."""
    h, l = df["high"].values, df["low"].values
    out = []
    for i in range(n, len(df) - n):
        if h[i] == h[i - n:i + n + 1].max():
            out.append((df.index[i], "H", float(h[i]), df.index[i + n]))
        if l[i] == l[i - n:i + n + 1].min():
            out.append((df.index[i], "L", float(l[i]), df.index[i + n]))
    return pd.DataFrame(out, columns=["time", "kind", "price", "confirmed_at"])


def structure_events(df, sw):
    """Walk the closes: a close above the last confirmed swing high is a bullish break, below the
    last swing low a bearish one. Against the running trend it is a CHoCH, with it a BOS."""
    events, trend = [], 0
    hi = lo = None
    used_hi = used_lo = None
    sw = sw.sort_values("confirmed_at", kind="stable")
    j = 0
    times, closes = df.index, df["close"].values
    for i, t in enumerate(times):
        while j < len(sw) and sw["confirmed_at"].iloc[j] <= t:
            r = sw.iloc[j]
            if r["kind"] == "H":
                hi = r
            else:
                lo = r
            j += 1
        c = closes[i]
        if hi is not None and c > hi["price"] and used_hi is not hi["time"]:
            events.append((t, "CHoCH" if trend < 0 else "BOS", "bull", hi["price"]))
            trend, used_hi = 1, hi["time"]
        elif lo is not None and c < lo["price"] and used_lo is not lo["time"]:
            events.append((t, "CHoCH" if trend > 0 else "BOS", "bear", lo["price"]))
            trend, used_lo = -1, lo["time"]
    return pd.DataFrame(events, columns=["time", "type", "dir", "level"]), trend


def analyse(df, swing_n=3):
    df = df.copy()
    df["atr"] = atr(df)
    sw = swings(df, swing_n)
    ev, trend = structure_events(df, sw)
    return {"df": df, "events": ev, "bias": {1: "bullish", -1: "bearish", 0: "neutral"}[trend],
            "atr": round(float(df["atr"].iloc[-1]), 2)}


# ----------------------------------------------------------------------------- zones
def _day(idx):
    return pd.Index(idx.tz_convert(IST).date)


def _hm(t):
    return pd.Timestamp(t).tz_convert(IST).strftime("%H:%M")


def fvgs(df, lookback=300):
    """Three-candle gaps: bar i's low above bar i-2's high (bullish) or its high below bar i-2's low
    (bearish). Each one is tracked until price trades back into it (touched) or through it (filled)."""
    d = df.iloc[-lookback:]
    h, l = d["high"].values, d["low"].values
    out = []
    for i in range(2, len(d)):
        if l[i] > h[i - 2]:
            out.append({"dir": 1, "lo": float(h[i - 2]), "hi": float(l[i]), "i": i})
        elif h[i] < l[i - 2]:
            out.append({"dir": -1, "lo": float(h[i]), "hi": float(l[i - 2]), "i": i})
    for g in out:
        lo_after, hi_after = l[g["i"] + 1:], h[g["i"] + 1:]
        if g["dir"] > 0:
            g["touched"] = bool((lo_after <= g["hi"]).any())
            g["filled"] = bool((lo_after <= g["lo"]).any())
        else:
            g["touched"] = bool((hi_after >= g["lo"]).any())
            g["filled"] = bool((hi_after >= g["hi"]).any())
        g["time"] = d.index[g["i"]]
        g["status"] = "filled" if g["filled"] else "touched, not filled" if g["touched"] else "untouched"
    return out


def order_blocks(df, events, lookback=300):
    """For every structure break, the last opposite-colour candle before the move that broke it.
    Tested once price comes back into it; broken on a close through it."""
    d = df.iloc[-lookback:]
    o, h, l, c = (d[k].values for k in ("open", "high", "low", "close"))
    idx = {t: i for i, t in enumerate(d.index)}
    out = []
    for _, e in events.iterrows():
        k = idx.get(e["time"])
        if k is None:
            continue
        s = 1 if e["dir"] == "bull" else -1
        j = None
        for m in range(k - 1, max(k - 15, 0), -1):        # walk back to the start of the impulse
            if (c[m] < o[m]) if s > 0 else (c[m] > o[m]):
                j = m
                break
        if j is None:
            continue
        ob = {"dir": s, "lo": float(l[j]), "hi": float(h[j]), "time": d.index[j], "formed": d.index[k], "type": e["type"]}
        after = slice(k + 1, len(d))
        ob["tested"] = bool(((l[after] <= ob["hi"]) if s > 0 else (h[after] >= ob["lo"])).any())
        ob["broken"] = bool(((c[after] < ob["lo"]) if s > 0 else (c[after] > ob["hi"])).any())
        out.append(ob)
    return out


def vwap(df):
    """Volume-weighted average price of each IST day (needs volume; an index has none)."""
    if "volume" not in df or df["volume"].fillna(0).sum() == 0:
        return None
    tp = (df["high"] + df["low"] + df["close"]) / 3
    day = _day(df.index)
    v = df["volume"].fillna(0)
    return (tp * v).groupby(day.values).cumsum() / v.groupby(day.values).cumsum().replace(0, np.nan)


# ----------------------------------------------------------------------------- the read
def read(df, swing=2, daily=None):
    """Everything the chart's levels panel shows for one intraday frame (None under 30 bars).

    daily: optional frame with high / low / close per day, for the previous day's levels; without
    it they come from the previous session in `df`."""
    if len(df) < 30:
        return None
    a = analyse(df, swing)
    d = a["df"]
    ev = a["events"]
    day = _day(d.index)
    today = d[np.asarray(day == day[-1])]
    prev = d[np.asarray(day == sorted(set(day))[-2])] if len(set(day)) > 1 else None
    last = float(d["close"].iloc[-1])
    out = {"price": last, "bias": a["bias"], "atr": a["atr"]}
    tev = ev[ev["time"] >= today.index[0]] if len(ev) else ev
    le = ev.iloc[-1] if len(ev) else None
    out["structure"] = {"last": None if le is None else {"type": le["type"], "dir": le["dir"], "level": round(float(le["level"]), 2),
                                                          "time": _hm(le["time"]), "today": bool(le["time"] >= today.index[0])},
                        "breaks_today": int(len(tev))}
    obs = [x for x in order_blocks(d, ev) if not x["broken"]]
    fv = [x for x in fvgs(d) if not x["filled"]]

    def near(zs):
        return sorted(zs, key=lambda z: abs((z["lo"] + z["hi"]) / 2 - last))[:3]

    def fmt(z):
        edge = z["hi"] if last > z["hi"] else z["lo"] if last < z["lo"] else last
        return {"dir": z["dir"], "lo": round(z["lo"], 2), "hi": round(z["hi"], 2), "time": int(z["time"].timestamp()),
                "dist_pct": round((edge / last - 1) * 100, 2),
                **({"tested": z["tested"]} if "tested" in z else {"status": z["status"]})}

    out["order_blocks"] = [fmt(z) for z in near(obs)]
    out["fvgs"] = [fmt(z) for z in near(fv)]
    liq = {}
    if daily is not None and len(daily) >= 2:
        ddays = _day(daily.index)
        pdrow = daily[np.asarray(ddays < day[-1])].iloc[-1]
        liq["pdh"], liq["pdl"], liq["pdc"] = float(pdrow["high"]), float(pdrow["low"]), float(pdrow["close"])
    elif prev is not None and len(prev):
        liq["pdh"], liq["pdl"], liq["pdc"] = float(prev["high"].max()), float(prev["low"].min()), float(prev["close"].iloc[-1])
    lt = today.index.tz_convert(IST)
    m = (lt.hour * 60 + lt.minute) - 555
    orng = today[np.asarray(m < 15)]
    if len(orng):
        liq["or_hi"], liq["or_lo"] = float(orng["high"].max()), float(orng["low"].min())
    swept = []
    for k, side in (("pdh", 1), ("pdl", -1)):
        if k in liq:
            hit = today[today["high"] > liq[k]] if side > 0 else today[today["low"] < liq[k]]
            if len(hit):
                swept.append(f"{k.upper()} {_hm(hit.index[0])}")
    liq["swept"] = swept
    out["liquidity"] = {k: (round(v, 2) if isinstance(v, float) else v) for k, v in liq.items()}
    vw = vwap(d)
    if vw is not None:
        out["vwap"] = round(float(vw.iloc[-1]), 2)
        up = today[today["close"] >= today["open"]]["volume"].sum()
        tot = today["volume"].sum()
        out["buyers_pct"] = round(float(up / tot * 100)) if tot else None
    evs = []
    if "pdc" in liq and len(today):
        o = float(today["open"].iloc[0])
        gap = (o / liq["pdc"] - 1) * 100
        if abs(gap) >= 0.2:
            fill = today[today["low"] <= liq["pdc"]] if gap > 0 else today[today["high"] >= liq["pdc"]]
            evs.append((today.index[0], f"Gap {'up' if gap > 0 else 'down'} {gap:+.1f}%"))
            if len(fill):
                evs.append((fill.index[0], "Gap filled"))
    for _, e in tev.iterrows():
        evs.append((e["time"], f"{e['type']} {'up' if e['dir'] == 'bull' else 'down'}"))
    for z in fvgs(d):
        if z["time"] >= today.index[0]:
            evs.append((z["time"], f"FVG formed ({'bull' if z['dir'] > 0 else 'bear'})"))
    for z in order_blocks(d, ev):
        if z["formed"] >= today.index[0]:
            evs.append((z["formed"], f"Order block formed ({'bull' if z['dir'] > 0 else 'bear'})"))
    for s in swept:
        k, hm = s.split(" ")
        evs.append((pd.Timestamp(f"{day[-1]} {hm}", tz=IST), f"{k} swept"))
    evs.sort(key=lambda x: x[0])
    gaps = [(t, x) for t, x in evs if x.startswith("Gap")]
    rest = [(t, x) for t, x in evs if not x.startswith("Gap")]
    out["events"] = [{"time": _hm(t), "text": x} for t, x in gaps + rest[-(16 - len(gaps)):]]
    out["chart"] = {"events": [{"time": int(r["time"].timestamp()), "type": r["type"], "dir": r["dir"], "level": float(r["level"])}
                               for _, r in ev.iterrows()][-40:],
                    "obs": [{**fmt(z), "end": None} for z in obs[-6:]], "fvgs": [fmt(z) for z in fv[-8:]],
                    "vwap": [{"time": int(t.timestamp()), "value": round(float(v), 2)} for t, v in vw.items()
                             if t >= today.index[0] and not np.isnan(v)] if vw is not None else []}
    return out


def session_minute(ts):
    """Minutes since 09:15 IST of one timestamp."""
    t = pd.Timestamp(ts).tz_convert(IST)
    return t.hour * 60 + t.minute - 555


def tape_read(df, daily=None):
    """The compact read a Smart Money tile carries (Market Lab's feed._read): last structure break,
    nearest order block and FVG, liquidity, and today's breaks as [session minute, +1 / -1]."""
    if df is None or len(df) < 12:
        return None
    try:
        r = read(df, 2, daily)
    except Exception:  # noqa: BLE001 -- a bad frame costs one tile, never the tape
        return None
    if not r:
        return None
    st = r["structure"]["last"]
    t0 = int(df.index[0].timestamp())
    return {"struct": st and {"type": st["type"], "dir": st["dir"], "time": st["time"]},
            "ob": (r["order_blocks"] or [None])[0], "fvg": (r["fvgs"] or [None])[0], "liq": r["liquidity"],
            "ev": [[int(session_minute(pd.Timestamp(e["time"], unit="s", tz="UTC"))), 1 if e["dir"] == "bull" else -1]
                   for e in r["chart"]["events"] if e["time"] >= t0]}
