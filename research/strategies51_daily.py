"""The 51-strategy book's daily / positional rules on our continuous stock futures (218 F&O stocks, since July 2024).

Uses swing_lab's data, charges (one more round trip per roll held through) and its way of testing shorts (the same rule on
inverted prices). Each rule keeps the book's own stop and exit. Entry "above the signal candle's high" is a buy-stop that is
live for the next 3 sessions. Positions are capped at 60 sessions. Research only.

    python strategies51_daily.py CONT.parquet RESULT.json
"""
import json
import math
import sys

import numpy as np
import pandas as pd

import swing_lab as SL

HOLD = 60
X = SL.X


def base(f):
    c, h, l, v = f["c"], f["h"], f["l"], f["v"]
    n = len(c)
    for k in (3,):                                         # swing points confirmed k bars later
        H, L = np.full(n, np.nan), np.full(n, np.nan)
        hh = ll = np.nan
        for i in range(2 * k, n):
            j = i - k
            if h[j] == h[j - k:i + 1].max():
                hh = h[j]
            if l[j] == l[j - k:i + 1].min():
                ll = l[j]
            H[i], L[i] = hh, ll
        f["sh"], f["sl"] = H, L
    f["rsi"] = f["rsi14"]
    f["lo10"] = pd.Series(l).rolling(10).min().values
    f["green"] = c > f["o"]
    return f


# each returns (signal[], stop[], trigger[] or None, exit spec); trigger None = next open
def s14(f):                                                # rally, then a contracting range on falling volume, then a breakout
    h, l, v = pd.Series(f["h"]), pd.Series(f["l"]), pd.Series(f["v"])
    r1 = (h.rolling(10).max() - l.rolling(10).min()).shift(11).values
    r2 = (h.rolling(10).max() - l.rolling(10).min()).shift(1).values
    rally = (pd.Series(f["c"]).shift(20) / pd.Series(f["c"]).shift(50) - 1).values > .1
    dry = v.rolling(10).mean().shift(1).values < v.rolling(20).mean().shift(20).values
    top = h.rolling(10).max().shift(1).values
    return X(r2 < .65 * r1) & rally & dry & X(f["c"] > top) & f["green"] & X(f["v"] > 1.5 * f["vavg"]), l.rolling(10).min().values, None, ("rr", 2)


def s15(f):                                                # first retest of a 2%+ gap-up zone after a fall, bounce day opens up and closes green
    n, o, h, l, c = len(f["c"]), f["o"], f["h"], f["l"], f["c"]
    sig, stop, zones = np.zeros(n, bool), np.full(n, np.nan), []
    for i in range(30, n):
        if o[i] > 1.02 * c[i - 1] and l[i] > h[i - 1]:
            zones.append([h[i - 1], l[i], i, False])
        for z in zones[-8:]:
            if i - z[2] > 10 and not z[3] and l[i - 1] <= z[1] and c[i - 1] < c[i - 10]:
                if c[i - 1] < z[0] * .98:
                    z[3] = True
                elif o[i] > c[i - 1] and c[i] > o[i]:
                    sig[i], stop[i], z[3] = True, z[0] * .995, True
    return sig, stop, f["h"], ("rr", 3)


def s16(f):
    low = pd.Series(f["bbw"]).rolling(120).quantile(.2).values
    return X(SL.shift(f["bbw"]) <= SL.shift(low)) & X(f["bbw"] > SL.shift(f["bbw"])) & X(f["c"] > f["bbu"]), f["sma20"], f["h"], ("below", "sma20")


def s17(f):
    H, L = pd.Series(f["h"]), pd.Series(f["l"])
    m = lambda k: (H.rolling(k).max() + L.rolling(k).min()) / 2
    t, k = m(9), m(26)
    a, b = ((t + k) / 2).shift(26).values, m(52).shift(26).values
    top = np.fmax(a, b)
    f["kijun"] = k.values
    return X(f["c"] > top) & X(SL.shift(f["c"]) <= SL.shift(top)) & X(t.values > k.values), np.minimum(a, f["c"] * .995), None, ("below", "kijun")


def s41(f):                                                # previous month's pivots; uptrend, support at P / S1 / S2, confirming candle
    d = pd.DataFrame({"h": f["h"], "l": f["l"], "c": f["c"], "m": [str(x)[:7] for x in f["date"]]})
    g = d.groupby("m").agg(h=("h", "max"), l=("l", "min"), c=("c", "last")).shift(1)
    p = (g.h + g.l + g.c) / 3
    lv = np.array([d.m.map(x).values for x in (p, 2 * p - g.h, p - g.h + g.l)], float)
    hit = np.zeros(len(d), bool)
    for x in lv:
        hit |= X((f["l"] <= x) & (f["c"] > x))
    return hit & f["green"] & X(f["sma50"] > f["sma200"]) & X(f["c"] > f["sma200"]), f["l"] * .995, f["h"], ("rr", 2)


def s42(f):
    return X(f["rsi"] > 60) & X(SL.shift(f["rsi"]) <= 60) & (f["st"] > 0), np.fmax(f["stl"], f["lo10"]), f["h"], ("flip",)


def s43(f):                                                # a stock-level version: its 63-day strength against NIFTY turns positive
    return X(f["rs63"] > 0) & X(SL.shift(f["rs63"]) <= 0) & X(f["c"] > f["sma50"]), f["c"] - 3 * f["atr"], None, ("below", "sma50")


def s44(f):
    r, n = f["rsi"], len(f["c"])
    sig = np.zeros(n, bool)
    for i in range(30, n):
        if r[i] > 30 >= r[i - 1]:
            w = r[i - 20:i]
            lows = [j for j in range(1, 19) if w[j] < 30 and w[j] <= w[j - 1] and w[j] < w[j + 1]]
            sig[i] = len(lows) >= 2 and lows[-1] - lows[0] >= 3
    return sig, f["lo10"], None, ("rsi", 70)


def s72(f):
    c, v = pd.Series(f["c"]), pd.Series(f["v"])
    rally = (c.shift(16) / c.rolling(40).min().shift(16) - 1).values > .15
    top, bot = pd.Series(f["h"]).rolling(15).max().shift(1).values, pd.Series(f["l"]).rolling(15).min().shift(1).values
    tight, dry = X((top - bot) / bot < .1), X(v.rolling(10).mean().shift(1).values < v.rolling(30).mean().shift(15).values)
    return rally & tight & dry & X(f["c"] > top) & f["green"] & X(f["v"] > 2 * f["vavg"]), bot, f["h"], ("rr", 3)


def s74(f):                                                # breakout of a 40-day range, back to it within 15 sessions, long lower wick
    n, sig, stop = len(f["c"]), None, f["l"] * .997
    sig = np.zeros(n, bool)
    top, bot = pd.Series(f["h"]).rolling(40).max().shift(1).values, pd.Series(f["l"]).rolling(40).min().shift(1).values
    lev, at = np.nan, -99
    for i in range(60, n):
        if f["c"][i] > top[i] and (top[i] - bot[i]) / bot[i] < .15 and i - at > 15:
            lev, at = top[i], i
        rg = f["h"][i] - f["l"][i]
        if 2 < i - at <= 15 and rg > 0 and f["l"][i] <= lev * 1.005 and f["c"][i] > lev * .995 and min(f["o"][i], f["c"][i]) - f["l"][i] > .5 * rg:
            sig[i], at = True, -99
    return sig, stop, f["h"], ("rr", 3)


def s76(f):
    n, h, l, c = len(f["c"]), f["h"], f["l"], f["c"]
    R = lambda a, b: (pd.Series(h).rolling(a).max().shift(b) / pd.Series(l).rolling(a).min().shift(b) - 1).values
    r1, r2, r3, top = R(20, 26), R(15, 11), R(10, 1), pd.Series(h).rolling(50).max().shift(1).values
    dry = X(pd.Series(f["v"]).rolling(10).mean().shift(1).values < f["vavg"])
    return X(r2 < .75 * r1) & X(r3 < .75 * r2) & dry & X(c > top) & X(f["v"] > 1.5 * f["vavg"]) & X(c > f["sma200"]), SL.shift(f["lo10"]), None, ("rr", 3)


RULES = {"1.4": ("Triangle breakout", s14, 1), "1.5": ("Institutional gap zones", s15, 2), "1.6": ("Bollinger squeeze (daily)", s16, 2), "1.7": ("Ichimoku cloud", s17, 2),
         "4.1": ("Pivots, positional", s41, 2), "4.2": ("Supertrend + RSI 60/40", s42, 2), "4.3": ("Relative strength", s43, 1), "4.4": ("M and W on RSI", s44, 2),
         "7.2": ("Rally-base-breakout", s72, 1), "7.4": ("Retest of breakout", s74, 1), "7.6": ("Volatility contraction", s76, 1)}


def trades(f, sig, stop, trig, ex, rolls, cost, inv):
    o, h, l, c, n = f["o"], f["h"], f["l"], f["c"], f["n"]
    out, busy = [], -1
    for i in np.flatnonzero(sig):
        if i < 200 or i <= busy or i + 1 >= n or not np.isfinite(stop[i]):
            continue
        j, e = i + 1, None
        if trig is None:
            e = o[j]
        else:
            for j in range(i + 1, min(i + 4, n)):
                if h[j] > trig[i]:
                    e = max(o[j], trig[i])
                    break
        s = stop[i]
        if e is None or s >= e or (e - s) / e > .25:
            continue
        R, tgt, x, px = e - s, e + ex[1] * (e - s) if ex[0] == "rr" else None, None, None
        s0 = s
        for k in range(j, min(j + HOLD, n)):
            if l[k] <= s and not (k == j and trig is not None and o[k] < trig[i] and c[k] > s):
                x, px = k, min(o[k], s) if k > j else s
                break
            if tgt and h[k] >= tgt:
                x, px = k, max(tgt, o[k]) if k > j else tgt
                break
            if k > j and ((ex[0] == "below" and c[k] < f[ex[1]][k]) or (ex[0] == "flip" and f["st"][k] < 0) or (ex[0] == "rsi" and f["rsi"][k] >= ex[1])):
                x, px = (k + 1, o[k + 1]) if k + 1 < n else (k, c[k])
                break
            if ex[0] == "flip":
                s = max(s, f["stl"][k])
        if x is None:
            x = min(j + HOLD, n) - 1
            px = c[x]
        E, Q, K = (1 / e, 1 / px, 1 / s0) if inv else (e, px, s0)
        g = (Q / E - 1) * (-1 if inv else 1)
        net = g - cost * (1 + int(rolls[j + 1:x + 1].sum()))
        out.append({"d": str(f["date"][j]), "net": net * 100, "R": net / (abs(E - K) / E), "days": x - j + 1})
        busy = x
    return out


def table(cont):
    """Every daily rule over the continuous futures: {first, last, split, cost_pct, table}."""
    ser, cost = SL.series_from(cont), SL.cost_frac()
    nf, nfi = SL.nifty_table(ser["NIFTY"]), SL.nifty_table(SL.invert(ser["NIFTY"]))
    T = {(n, s): [] for n, r in RULES.items() for s in (("long", "short") if r[2] == 2 else ("long",))}
    for sym, d in ser.items():
        if sym in SL.INDEX_SYMS or len(d) < 260:
            continue
        rolls = d["roll"].values
        bad = d["bad_roll"].values.any() if "bad_roll" in d else False
        if bad:
            continue
        for side in ("long", "short"):
            f = base(SL.features(d if side == "long" else SL.invert(d), nf if side == "long" else nfi))
            for n, (_, fn, _) in RULES.items():
                if (n, side) in T:
                    sig, stop, trig, ex = fn(f)
                    T[n, side] += [dict(t, sym=sym) for t in trades(f, sig, stop, trig, ex, rolls, cost, side == "short")]
    dates = sorted({t["d"] for v in T.values() for t in v})
    split = dates[int(len(dates) * .6)]
    res = {}
    for (n, side), v in T.items():
        if not v:
            res[f"{n} {side}"] = {"name": RULES[n][0], "n": 0}
            continue
        x = pd.DataFrame(v)
        by = x.groupby(x.d.str[:7]).net.mean()                       # months as the independent unit: trades overlap
        a, b = x[x.d < split], x[x.d >= split]
        res[f"{n} {side}"] = {"name": RULES[n][0], "n": len(x), "avg_pct": round(x.net.mean(), 2), "first_pct": round(a.net.mean(), 2) if len(a) else None,
                              "second_pct": round(b.net.mean(), 2) if len(b) else None, "n2": len(b), "avg_R": round(x.R.mean(), 2), "win": round((x.net > 0).mean() * 100),
                              "days": round(x.days.mean(), 1), "t_month": round(by.mean() / by.std(ddof=1) * math.sqrt(len(by)), 2) if len(by) > 2 else None}
    return {"split": split, "first": dates[0], "last": dates[-1], "cost_pct": round(cost * 100, 3), "table": res}


def main(src, dst):
    out = table(pd.read_parquet(src))
    json.dump(out, open(dst, "w"), indent=1)
    print(f"entries {out['first']} to {out['last']}, second part from {out['split']}, cost {out['cost_pct']}%")
    for k, v in sorted(out["table"].items(), key=lambda kv: -(kv[1].get("avg_pct") or -99)):
        print(k.ljust(10), json.dumps(v))


if __name__ == "__main__":
    main(*sys.argv[1:3])
