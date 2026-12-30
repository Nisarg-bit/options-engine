"""Strategies that other people publish or claim online, replayed on our own recorded option quotes (14 Dec 2026).

Same fills and charges as strategies51_options.py: a signal on minute t fills on minute t+1 at the recorded ask / bid, real
per-order charges on top. Rules are restated from the source named beside each one. Research only.

    python web_strategies.py cache-bn BARS BN.npz-dir
    python web_strategies.py run NIFTY.npz-dir BN.npz-dir RESULT.json
"""
import glob
import json
import math
import os
import sys

import numpy as np
import pandas as pd

import strategies51_options as O

hm, N = O.hm, O.N


def atm(d, t, step):
    return float(round(d.f[t] / step) * step) if math.isfinite(d.f[t]) else None


def pair(B, d, t, k):
    L = [s for s in (B.open_short(d, t, d.exp[0], k, c) for c in ("CE", "PE")) if s]
    if len(L) < 2:
        [B.close_short(d, t + 1, s) for s in L]
        return []
    return L


def trailing_straddle(d, B, step):
    """QuantsApp, 'Straddle with trailing leg stops': 11:00 ATM pair, 30% stop on each, 5 points lower per 5 gained, out 14:30."""
    L, end = pair(B, d, hm("11:00"), atm(d, hm("11:00") - 1, step)), hm("14:30")
    for s in L:
        s["best"] = s["p"]
    for t in range(hm("11:01"), end - 1):
        for s in L:
            m = s["open"] and d.q(t, s["e"], s["k"], s["cp"], 1)
            if m:
                s["best"] = min(s["best"], m)
                if m >= 1.3 * s["p"] - 5 * int((s["p"] - s["best"]) // 5):
                    B.close_short(d, t + 1, s)
    [B.close_short(d, end, s) for s in L]


def stop_to_cost(d, B, step):
    """QuantsApp, 'Straddle, stop to cost': 09:20 ATM pair, 25% stops; when one stops the other's stop goes to entry; out 15:10."""
    L, end = pair(B, d, hm("09:20"), atm(d, hm("09:20") - 1, step)), hm("15:10")
    for s in L:
        s["stop"] = 1.25 * s["p"]
    for t in range(hm("09:21"), end - 1):
        for s in L:
            m = s["open"] and d.q(t, s["e"], s["k"], s["cp"], 1)
            if m and m >= s["stop"]:
                B.close_short(d, t + 1, s)
                for o in L:
                    if o["open"]:
                        o["stop"] = o["p"]
    [B.close_short(d, end, s) for s in L]


def plain_straddle(stop_rs=None):
    """TradesViz, '09:20 short straddle' with or without a rupee stop on the pair; out 15:15."""
    def fn(d, B, step):
        L, end = pair(B, d, hm("09:20"), atm(d, hm("09:20") - 1, step)), O.CLOSE_T
        for t in range(hm("09:21"), end - 1):
            if L and stop_rs:
                m = [d.q(t, s["e"], s["k"], s["cp"], 1) for s in L]
                if all(m) and (sum(m) - sum(s["p"] for s in L)) * O.LOT >= stop_rs:
                    return [B.close_short(d, t + 1, s) for s in L] and None
        [B.close_short(d, end, s) for s in L]
    return fn


def strangle(off):
    def fn(d, B, step):
        k, t = atm(d, hm("09:20") - 1, step), hm("09:20")
        L = [s for s in (B.open_short(d, t, d.exp[0], k + off, "CE"), B.open_short(d, t, d.exp[0], k - off, "PE")) if s]
        [B.close_short(d, O.CLOSE_T, s) for s in L]
    return fn


def stacking(d, B, step):
    """QuantsApp, 'Expiry-day stacking straddle': expiry day 09:30, ATM pair with 500-point wings, another pair each time the
    ATM moves 50 (100 when VIX is 14+), six at most; 2.25x stop a leg, re-sold once back at its first price and above Rs 5."""
    if d.dte:
        return
    e, end, st, sold, live, hedges = d.exp[0], hm("15:17"), 50 if STEP_VIX.get(d.d, 15) < 14 else 100, [], [], []
    for t in range(hm("09:30") - 1, end - 1):
        k = atm(d, t, 50)
        if k and len(sold) < 6 and t < hm("15:10") and all(abs(k - x) >= st for x in sold):
            legs = pair(B, d, t + 1, k)
            if legs:
                sold.append(k)
                live += legs
                hedges += [h for h in (B.open_long(d, t + 1, e, k + 500, "CE"), B.open_long(d, t + 1, e, k - 500, "PE")) if h]
                for s in legs:
                    s["t"] = t + 1
        for j, s in enumerate(live):
            if t <= s.get("t", 0):
                continue
            m = d.q(t, e, s["k"], s["cp"], 1 if s["open"] else -1)
            if s["open"] and m and m >= 2.25 * s["p"]:
                B.close_short(d, t + 1, s)
            elif not s["open"] and m and 5 < m <= s["p"] and t < hm("15:10"):
                n = B.open_short(d, t + 1, e, s["k"], s["cp"])
                if n:
                    n.update(p=s["p"], t=t + 1)
                    live[j] = n
    [B.close_short(d, end, s) for s in live]
    [B.close_long(d, end, h) for h in hedges]


def first5(d, B, step):
    """QuantsApp, 'First 5-minute candle breakout': buy the ATM option beyond the 09:15-09:20 range; 30-point stop, 60 target."""
    hi, lo = np.nanmax(d.f[:5]), np.nanmin(d.f[:5])
    for t in range(5, hm("14:30")):
        g = 1 if d.f[t] > hi else -1 if d.f[t] < lo else 0
        if g:
            return index_trade(d, B, t, g, d.f[t] - 30 * g, d.f[t] + 60 * g, atm(d, t, step))


def index_trade(d, B, t, g, stop, tgt, k, leave=None):
    s = B.open_long(d, t + 1, d.exp[0], k, "CE" if g > 0 else "PE")
    if not s:
        return t
    for u in range(t + 1, O.CLOSE_T - 1):
        if (d.f[u] - stop) * g <= 0 or (tgt is not None and (d.f[u] - tgt) * g >= 0) or (leave and leave(u)):
            B.close_long(d, u + 1, s)
            return u
    B.close_long(d, O.CLOSE_T, s)
    return O.CLOSE_T


def pin_fade(d, B, step):
    """QuantsApp, 'Expiry day OI pin fade': 11:00 (or 13:00), spot 30+ points from the middle of the two biggest OI strikes ->
    buy the ATM option back towards it; 30% premium stop, target the pin, out 15:15."""
    if d.dte:
        return
    b = d.b[d.exp[0]]
    for t in (hm("11:00"), hm("13:00")):
        pin = np.mean([b["k"][np.nanargmax(b["oi"][t, :, c])] for c in (0, 1)])
        x = d.f[t] - pin
        if abs(x) > 30:
            g = -1 if x > 0 else 1
            s = B.open_long(d, t + 1, d.exp[0], atm(d, t, step), "CE" if g > 0 else "PE")
            for u in range(t + 2, O.CLOSE_T - 1) if s else ():
                m = d.q(u, s["e"], s["k"], s["cp"], -1)
                if (d.f[u] - pin) * g >= 0 or (m and m <= .7 * s["p"]):
                    return B.close_long(d, u + 1, s)
            return s and B.close_long(d, O.CLOSE_T, s)


def ema_setups(days):
    """Two discretionary YouTube methods written as fixed rules (our reading of them, 5-minute bars)."""
    b = O.bars(days, 5)
    o, h, l, c, D, T = (b[k] for k in ("o", "h", "l", "c", "day", "t"))
    e20, pv = O.ema(c, 20), O.pivots(days)
    b15 = O.bars(days, 15)
    e15 = O.ema(b15["c"], 20)
    k15 = np.array(b15["day"]) * 1000 + np.array(b15["t"])
    last = [float(d.f[np.isfinite(d.f)][-1]) for d in days]
    cross, pull = {}, {}
    for i in range(30, len(c)):
        d, t = int(D[i]), int(T[i])
        if not 30 <= t <= hm("14:30") or d == 0:
            continue
        if c[i] < e20[i] <= c[i - 1] and c[i] < o[i]:
            cross.setdefault(d, []).append((t, -1, h[i]))
        if c[i] > e20[i] >= c[i - 1] and c[i] > o[i]:
            cross.setdefault(d, []).append((t, 1, l[i]))
        j = np.searchsorted(k15, d * 1000 + t, "right") - 1
        up = c[i] > max(last[d - 1], pv[d]["P"], e15[j])
        dn = c[i] < min(last[d - 1], pv[d]["P"], e15[j])
        if up and l[i] <= e20[i] < c[i] and c[i] > o[i]:
            pull.setdefault(d, []).append((t, 1, None))
        if dn and h[i] >= e20[i] > c[i] and c[i] < o[i]:
            pull.setdefault(d, []).append((t, -1, None))
    line = [dict() for _ in days]
    for i in range(len(c)):
        line[D[i]][int(T[i])] = (c[i], e20[i])
    return cross, pull, line


STEP_VIX = {}


def set_step_vix(days):
    """The volatility level the stacking straddle's step uses: next-week ATM IV of the previous session (no VIX file here)."""
    for i, d in enumerate(days):
        p = days[i - 1] if i else d
        k, e = p.atm(370), p.exp[-1]
        st = sum(p.mid(370, e, k, c) or math.nan for c in ("CE", "PE")) if k else math.nan
        yr = max(1, (O.date.fromisoformat(e) - O.date.fromisoformat(p.d)).days) / 365
        STEP_VIX[d.d] = 100 * st / (.8 * p.f[370] * math.sqrt(yr)) if math.isfinite(st) else 15


def run(days, step, which, slip=0.0):
    cross, pull, line = ema_setups(days)
    res = {}
    for n, fn in which.items():
        res[n] = {}
        for i, d in enumerate(days):
            B = O.Book(slip)
            if fn == "cross" or fn == "pull":
                busy, k = -1, 0
                for t, g, lv in (cross if fn == "cross" else pull).get(i, []):
                    if t <= busy or k >= 2:
                        continue
                    k += 1
                    if fn == "cross":                    # @Trade Aur Work: candle breaks the 20 EMA, small stop, trail out on a close back over it
                        out = lambda u, g=g: u in line[i] and (line[i][u][0] - line[i][u][1]) * g < 0
                        stop = lv if 5 < (d.f[t] - lv) * g < 30 else d.f[t] - 20 * g
                        busy = index_trade(d, B, t, g, stop, None, atm(d, t, step), out)
                    else:                                # Trading Desk India: everything one way, wait for the retrace, ITM option, 1:3
                        busy = index_trade(d, B, t, g, d.f[t] - 20 * g, d.f[t] + 60 * g, atm(d, t, step) - 2 * step * g)
            else:
                fn(d, B, step)
            if B.fills:
                res[n][d.d] = B
    return res


def report(tag, days, step, which, out):
    dates = [d.d for d in days]
    split = dates[int(len(dates) * .6)]
    base, hard = run(days, step, which), run(days, step, which, .5)
    for n, r in base.items():
        net = {d: B.net()[0] for d, B in r.items() if B.ok}
        s = O.stats(net, dates, split)
        s.update(costs=round(sum(B.net()[2] for B in r.values() if B.ok)), gross=round(sum(B.net()[1] for B in r.values() if B.ok)),
                 stress=round(sum(B.net()[0] for B in hard[n].values() if B.ok)), last5={d: round(net.get(d, 0)) for d in dates[-5:]})
        out[f"{tag} {n}"] = s
        print(f"{tag:5s} {n:28s} days {s['days']:3d} net {s['net']:8d} (1st {s['first']:7d} 2nd {s['second']:7d}) gross {s['gross']:7d} cost {s['costs']:6d} "
              f"stress {s['stress']:8d} win {s['win'] or 0:.0f} pf {s['pf']} dd {s['dd']} t {s['t']} last5 {list(s['last5'].values())}")


def load(src):
    d = [O.Day(p) for p in sorted(glob.glob(os.path.join(src, "*.npz")))]
    return [x for x in d if x.cover >= .9]


def cache_bn(src, out):
    """strategies51_options.cache, for BANKNIFTY."""
    real = glob.glob
    O.glob.glob = lambda p, **k: real(p.replace("underlying=NIFTY", "underlying=BANKNIFTY"), **k)
    O.cache(src, out)


if __name__ == "__main__":
    if sys.argv[1] == "cache-bn":
        cache_bn(*sys.argv[2:4])
        sys.exit()
    res = {}
    days = load(sys.argv[2])
    set_step_vix(days)
    NIFTY = {"Trailing-stop straddle": trailing_straddle, "Stacking straddle (expiry)": stacking, "Straddle, stop to cost": stop_to_cost,
             "Straddle, Rs 3,000 stop": plain_straddle(3000), "Straddle, no stop": plain_straddle(), "First 5-min breakout": first5,
             "OI pin fade (expiry)": pin_fade, "20 EMA break": "cross", "Trend + retrace": "pull"}
    print(len(days), "NIFTY sessions", days[0].d, days[-1].d)
    report("NIFTY", days, 50, NIFTY, res)
    if len(sys.argv) > 4:
        bn = load(sys.argv[3])
        O.LOT = 30
        print(len(bn), "BANKNIFTY sessions", bn[0].d, bn[-1].d)
        report("BANK", bn, 100, {"Straddle, no stop": plain_straddle(), "Straddle, Rs 3,000 stop": plain_straddle(3000), "Strangle, 500 out": strangle(500),
                                 "Trailing-stop straddle": trailing_straddle}, res)
    json.dump(res, open(sys.argv[-1], "w"), indent=1)
