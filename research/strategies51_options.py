"""The 51-strategy book, tested on our own recorded NIFTY option quotes. Research only: no orders, no live state.

Covers the 13 option strategies (chapter 6) and the 23 price strategies that can run on an index intraday chart. The
daily stock strategies are in strategies51_daily.py. Rules come from "51 Trading Strategies - Rules Summary"; where the
book leaves something to judgement the choice made here is written beside the rule, and was made BEFORE seeing results.

Fills: a signal read on minute t is filled on minute t+1, buying at the recorded ask and selling at the recorded bid, so
the spread is measured and not assumed. Charges are pricing.fill_costs per executed order. `slip` adds premium points per
leg per side on top as a stress test. Price strategies buy the at-the-money option of the nearest expiry.
The index price is the put-call parity forward of the nearest expiry (one value a minute, so highs and lows are of minute
closes). Volume is the total option volume of that minute.

    python strategies51_options.py cache BARS OUT.npz-dir      # compact the raw minute bars once
    python strategies51_options.py run OUT.npz-dir RESULT.json
"""
import glob
import json
import math
import os
import sys
from datetime import date

import numpy as np
import pandas as pd

import pricing as P

N, LOT, CLOSE_T, LAST_T = 375, 65, 360, 374            # minute 0 = 09:15; 360 = 15:15
hm = lambda s: (int(s[:2]) - 9) * 60 + int(s[3:]) - 15


VIX = {}


# ------------------------------------------------------------------ data
def load_vix(path):
    x = pd.read_csv(path)
    c = next(v for v in x.columns if v.lower() in ("close", "vix"))
    VIX.update(dict(zip(pd.to_datetime(x[x.columns[0]]).dt.date.astype(str), x[c].astype(float))))


def cache(src, out, only=None):
    os.makedirs(out, exist_ok=True)
    for p in sorted(glob.glob(os.path.join(src, "date=*"))):
        d = os.path.basename(p)[5:]
        dst = os.path.join(out, d + ".npz")
        fs = glob.glob(os.path.join(p, "underlying=NIFTY", "*.parquet"))
        if os.path.exists(dst) or not fs or (only is not None and d not in only):
            continue
        x = pd.concat([pd.read_parquet(f, columns=["ts", "expiry", "strike", "opt_type", "bid", "ask", "oi", "volume", "tick_count"])
                       for f in fs], ignore_index=True)
        x["expiry"] = pd.to_datetime(x["expiry"]).dt.date.astype(str)
        ts = pd.to_datetime(x["ts"], utc=True).dt.tz_convert("Asia/Kolkata")
        x["m"] = ts.dt.hour * 60 + ts.dt.minute - 555
        x = x[(x.m >= 0) & (x.m < N)]
        data = {}
        for j, e in enumerate(sorted(v for v in x.expiry.unique() if v >= d)[:2]):
            y = x[x.expiry == e].drop_duplicates(["m", "strike", "opt_type"], keep="last")
            ks = np.sort(y.strike.unique())
            si = np.searchsorted(ks, y.strike.values)
            ci = (y.opt_type.values == "PE").astype(int)
            good = ((y.bid > 0) & (y.ask >= y.bid)).values
            a = {n: np.full((N, len(ks), 2), np.nan, np.float32) for n in ("bid", "ask", "oi", "vol")}
            mi = y.m.values
            a["bid"][mi[good], si[good], ci[good]] = y.bid.values[good]
            a["ask"][mi[good], si[good], ci[good]] = y.ask.values[good]
            a["oi"][mi, si, ci] = y.oi.values
            a["vol"][mi, si, ci] = y.volume.values
            data.update({f"k{j}": ks, f"e{j}": np.array(e), **{f"{n}{j}": v for n, v in a.items()}})
        np.savez_compressed(dst, **data)
        print(d, {k: v.shape for k, v in data.items() if k[0] == "k"}, flush=True)


def ffill(a, limit=5):
    """Carry the last quote for at most `limit` minutes."""
    a = a.copy()
    age = np.zeros(a.shape[1:], int)
    for t in range(1, len(a)):
        miss = np.isnan(a[t])
        age = np.where(miss, age + 1, 0)
        use = miss & (age <= limit)
        a[t][use] = a[t - 1][use]
    return a


class Day:
    def __init__(self, path):
        z = np.load(path)
        self.d = os.path.basename(path)[:-4]
        self.exp, self.b = [], {}
        for j in (0, 1):
            if f"k{j}" not in z:
                continue
            e = str(z[f"e{j}"])
            self.exp.append(e)
            self.b[e] = {"k": z[f"k{j}"], "ix": {float(k): i for i, k in enumerate(z[f"k{j}"])}, "bid": ffill(z[f"bid{j}"]),
                         "ask": ffill(z[f"ask{j}"]), "oi": ffill(z[f"oi{j}"], 60), "vol": z[f"vol{j}"]}
        self.dte = (date.fromisoformat(self.exp[0]) - date.fromisoformat(self.d)).days
        f = self.b[self.exp[0]]
        mid = (f["bid"] + f["ask"]) / 2
        self.vol = np.nansum(f["vol"], axis=(1, 2))
        self.f = np.full(N, np.nan)
        for t in range(N):
            g = np.abs(mid[t, :, 0] - mid[t, :, 1])
            if np.isfinite(g).any():
                i = np.nanargmin(g)
                self.f[t] = f["k"][i] + mid[t, i, 0] - mid[t, i, 1]
        self.cover = np.isfinite(self.f).mean()
        self.f = pd.Series(self.f).ffill(limit=10).values

    def q(self, t, e, k, cp, side):
        """Price to trade at minute t: ask to buy, bid to sell. None when there is no quote in the last 5 minutes."""
        b = self.b.get(e)
        i = b and b["ix"].get(float(k))
        if i is None or not 0 <= t < N:
            return None
        v = float(b["ask" if side > 0 else "bid"][t, i, 0 if cp == "CE" else 1])
        return v if math.isfinite(v) and v > 0 else None

    def mid(self, t, e, k, cp):
        a, b = self.q(t, e, k, cp, 1), self.q(t, e, k, cp, -1)
        return (a + b) / 2 if a and b else None

    def atm(self, t):
        return float(round(self.f[t] / 50) * 50) if math.isfinite(self.f[t]) else None

    def near_premium(self, t, e, cp, target):
        b = self.b[e]
        m = (b["bid"][t, :, 0 if cp == "CE" else 1] + b["ask"][t, :, 0 if cp == "CE" else 1]) / 2
        m = np.where((b["k"] >= self.f[t]) if cp == "CE" else (b["k"] <= self.f[t]), m, np.nan)   # out of the money side
        return float(b["k"][np.nanargmin(np.abs(m - target))]) if np.isfinite(m).any() else None


class Book:
    """Fills for one trade or one session, priced at the next minute's quote."""
    def __init__(self, slip=0.0, wing=0):
        self.fills, self.slip, self.wing, self.ok, self.entries = [], slip, wing, True, 0

    def fill(self, day, t, e, k, cp, side, retry=True):
        for u in range(t, min(t + 15, N) if retry else t + 1):
            p = day.q(u, e, k, cp, side)
            if p:
                p = max(0.05, p + side * self.slip)
                self.fills.append(("buy" if side > 0 else "sell", p, LOT))
                return p
        self.ok = False
        return None

    def open_short(self, day, t, e, k, cp):
        """Sell one option (and buy its wing when this book caps risk)."""
        w = k + self.wing * (1 if cp == "CE" else -1)
        if not day.q(t, e, k, cp, -1) or (self.wing and not day.q(t, e, w, cp, 1)):
            return None
        p = self.fill(day, t, e, k, cp, -1)
        wp = self.fill(day, t, e, w, cp, 1) if self.wing else 0.0
        self.entries += 1
        return {"e": e, "k": k, "cp": cp, "p": p, "w": w if self.wing else None, "wp": wp, "open": True}

    def close_short(self, day, t, s):
        if s["open"]:
            self.fill(day, t, s["e"], s["k"], s["cp"], 1)
            if s["w"] is not None:
                self.fill(day, t, s["e"], s["w"], s["cp"], -1)
            s["open"] = False

    def open_long(self, day, t, e, k, cp):
        if not day.q(t, e, k, cp, 1):
            return None
        p = self.fill(day, t, e, k, cp, 1)
        self.entries += 1
        return {"e": e, "k": k, "cp": cp, "p": p, "open": True}

    def close_long(self, day, t, s):
        if s["open"]:
            self.fill(day, t, s["e"], s["k"], s["cp"], -1)
            s["open"] = False

    def net(self):
        g = sum((p if side == "sell" else -p) * q for side, p, q in self.fills)
        c = P.fill_costs(self.fills, P.current_costs_for("NIFTY")) if self.fills else 0.0
        return g - c, g, c


# ------------------------------------------------------------------ chapter 6, same day
def s62(d, B, times=("09:16", "10:16", "11:16", "12:16")):
    """Sell the ~Rs 40 call and put at four times. Stop 100% above; once the premium halves the stop drops to entry."""
    e, open_ = d.exp[0], []
    at = {hm(x) for x in times}
    for t in range(1, CLOSE_T):
        for s in open_:
            if s["open"]:
                m = d.q(t, e, s["k"], s["cp"], 1)
                if m:
                    if m <= .5 * s["p"]:
                        s["stop"] = min(s["stop"], s["p"])
                    if m >= s["stop"]:
                        B.close_short(d, t + 1, s)
        if t in at:
            for cp in ("CE", "PE"):
                k = d.near_premium(t, e, cp, 40)
                s = k and B.open_short(d, t + 1, e, k, cp)
                if s:
                    s["stop"] = 2 * s["p"]
                    open_.append(s)
    for s in open_:
        B.close_short(d, CLOSE_T, s)


def s63(d, B):
    """09:20: highest-OI call and put. Buy whichever rises 10% first, before 12:15. Stop 20%, target 40%, 30 minutes."""
    e, t0 = d.exp[0], hm("09:20")
    b = d.b[e]
    ref = {}
    for c, cp in enumerate(("CE", "PE")):
        oi = np.where(np.isfinite(b["bid"][t0, :, c]), b["oi"][t0, :, c], np.nan)
        if np.isfinite(oi).any():
            k = float(b["k"][np.nanargmax(oi)])
            ref[cp] = (k, d.mid(t0, e, k, cp))
    for t in range(t0 + 1, hm("12:15")):
        for cp, (k, p0) in ref.items():
            m = p0 and d.mid(t, e, k, cp)
            if m and m >= 1.1 * p0:
                s = B.open_long(d, t + 1, e, k, cp)
                if s:
                    return hold_long(d, B, s, t + 1, .8 * s["p"], 1.4 * s["p"], t + 31)


def hold_long(d, B, s, t, stop, target, last):
    for u in range(t + 1, min(last, CLOSE_T - 1)):
        m = d.q(u, s["e"], s["k"], s["cp"], -1)
        if m and (m <= stop or (target and m >= target)):
            return B.close_long(d, u + 1, s)
    B.close_long(d, min(last, CLOSE_T), s)


def s64(d, B, dirs=None):
    """Sell the ATM put while the 5-minute Supertrend(10,3) is up, the ATM call while it is down; flip on change."""
    s, cur = None, 0
    for t in range(hm("09:20") - 1, CLOSE_T - 5, 5):
        g = dirs[t]
        if g and g != cur:
            if s:
                B.close_short(d, t + 1, s)
            s, cur = B.open_short(d, t + 1, d.exp[0], d.atm(t), "PE" if g > 0 else "CE"), g
    if s:
        B.close_short(d, CLOSE_T, s)


def s65(d, B):
    """Sell the straddle 3% below its VWAP after 09:45, exit when it touches VWAP. Three trades, none after 15:00.
    The straddle is the strike at the money at 09:45; VWAP uses that strike's own volume."""
    e, k = d.exp[0], d.atm(30)
    i = d.b[e]["ix"].get(k)
    if i is None:
        return
    b = d.b[e]
    px = ((b["bid"] + b["ask"]) / 2)[:, i, :].sum(axis=1)
    v = np.nan_to_num(b["vol"][:, i, :]).sum(axis=1)
    ok = np.isfinite(px)
    vw = np.cumsum(np.where(ok, px, 0) * v) / np.maximum(np.cumsum(np.where(ok, v, 0)), 1)
    pos, n = None, 0
    for t in range(34, CLOSE_T - 1, 5):
        if not ok[t]:
            continue
        if pos and px[t] >= vw[t]:
            [B.close_short(d, t + 1, s) for s in pos]
            pos = None
        elif not pos and n < 3 and t < hm("15:00") and px[t] <= .97 * vw[t]:
            pos = [s for s in (B.open_short(d, t + 1, e, k, c) for c in ("CE", "PE")) if s]
            n += 1
    for s in pos or []:
        B.close_short(d, CLOSE_T, s)


def s66(d, B):
    """09:30 ATM call and put; buy a leg once it is up 15%. Stop 25%, target 100%, else 15:15."""
    e, t0 = d.exp[0], hm("09:30")
    k = d.atm(t0)
    for cp in ("CE", "PE"):
        p0 = d.mid(t0, e, k, cp)
        for t in range(t0 + 1, hm("14:45")):
            m = p0 and d.mid(t, e, k, cp)
            if m and m >= 1.15 * p0:
                s = B.open_long(d, t + 1, e, k, cp)
                if s:
                    hold_long(d, B, s, t + 1, .75 * s["p"], 2 * s["p"], CLOSE_T)
                break


def s68(d, B, off=150):
    """09:30 strangle 150 points out; exit when the pair costs 40 points more than was collected, else 15:15."""
    e, t0 = d.exp[0], hm("09:30")
    k = d.atm(t0)
    L = [s for s in (B.open_short(d, t0 + 1, e, k + off, "CE"), B.open_short(d, t0 + 1, e, k - off, "PE")) if s]
    if len(L) < 2:
        [B.close_short(d, t0 + 2, s) for s in L]
        return
    for t in range(t0 + 2, CLOSE_T - 1):
        m = [d.q(t, e, s["k"], s["cp"], 1) for s in L]
        if all(m) and sum(m) >= L[0]["p"] + L[1]["p"] + 40:
            [B.close_short(d, t + 1, s) for s in L]
            return
    [B.close_short(d, CLOSE_T, s) for s in L]


def s69(d, B, prem=None):
    """09:30: sell ATM (or the ~Rs 125) call and put, 25% stop on each, re-sell after a stop, three trades a side-day."""
    e, t0 = d.exp[0], hm("09:30")
    pick = lambda t, cp: d.near_premium(t, e, cp, prem) if prem else d.atm(t)
    live, n = [], 0
    for cp in ("CE", "PE"):
        s = B.open_short(d, t0 + 1, e, pick(t0, cp), cp)
        if s:
            live.append(s)
    n = 1
    for t in range(t0 + 2, CLOSE_T - 1):
        for j, s in enumerate(live):
            m = s["open"] and d.q(t, e, s["k"], s["cp"], 1)
            if m and m >= 1.25 * s["p"]:
                B.close_short(d, t + 1, s)
                if n < 3 and t < hm("14:45"):
                    n += 1
                    s2 = B.open_short(d, t + 1, e, pick(t, s["cp"]), s["cp"])
                    if s2:
                        live[j] = s2
    [B.close_short(d, CLOSE_T, s) for s in live]


def s611(d, B):
    """15:00: sell the ATM pair and the ~Rs 150 pair once each is down 5%. 9% stop on the Rs 150 legs, 5-for-10 trail."""
    e, t0, end = d.exp[0], hm("15:00"), LAST_T - 1
    todo = [(d.atm(t0), cp, 0) for cp in ("CE", "PE")] + [(d.near_premium(t0, e, cp, 150), cp, 1) for cp in ("CE", "PE")]
    ref = [(k, cp, st, d.mid(t0, e, k, cp)) for k, cp, st in todo if k]
    live, done = [], set()
    for t in range(t0 + 1, end - 1):
        for j, (k, cp, st, p0) in enumerate(ref):
            m = d.mid(t, e, k, cp)
            if j not in done and p0 and m and m <= .95 * p0:
                s = B.open_short(d, t + 1, e, k, cp)
                done.add(j)
                if s:
                    s.update(st=st, stop=1.09 * s["p"], best=s["p"])
                    live.append(s)
        for s in live:
            m = s["open"] and s["st"] and d.q(t, e, s["k"], s["cp"], 1)
            if m:
                s["best"] = min(s["best"], m)
                if m >= s["stop"] - 5 * int((s["p"] - s["best"]) // 10):
                    B.close_short(d, t + 1, s)
    [B.close_short(d, end, s) for s in live]


def s612(d, B, start="10:00", sl=.4):
    """10:00 ATM call and put; sell a leg once it is down 10%. 40% stop; when one stops, the other's stop goes to entry."""
    e, t0 = d.exp[0], hm(start)
    k = d.atm(t0)
    ref = {cp: d.mid(t0, e, k, cp) for cp in ("CE", "PE")}
    live, hit = {}, False
    for t in range(t0 + 1, CLOSE_T - 1):
        for cp, p0 in ref.items():
            if cp not in live and p0 and t < hm("14:45"):
                m = d.mid(t, e, k, cp)
                if m and m <= .9 * p0:
                    s = B.open_short(d, t + 1, e, k, cp)
                    if s:
                        s["stop"], s["t"] = s["p"] * (1 if hit else 1 + sl), t
                        live[cp] = s
        for cp, s in live.items():
            m = s["open"] and t > s["t"] + 1 and d.q(t, e, k, cp, 1)
            if m and m >= s["stop"]:
                B.close_short(d, t + 1, s)
                hit = True
                for o in live.values():
                    if o["open"]:
                        o["stop"] = min(o["stop"], o["p"])
    [B.close_short(d, CLOSE_T, s) for s in live.values()]


# ------------------------------------------------------------------ chapter 6, overnight (need the list of days)
def multi(days, mk):
    """Overnight strategies: each returns {entry date: net}."""
    out = {n: {} for n in ("6.1", "6.7", "6.10", "6.13")}
    for i, d in enumerate(days):
        nxt = days[i + 1] if i + 1 < len(days) else None
        # 6.10: 11:00, call two strikes in the money; buy once up 20%; 30% stop; out 09:30 next morning
        B, t0, e = mk(), hm("11:00"), d.exp[0] if d.dte > 0 else d.exp[-1]
        k = (d.atm(t0) or 0) - 100
        p0 = d.mid(t0, e, k, "CE")
        if nxt and p0 and e in nxt.b:
            for t in range(t0 + 1, LAST_T - 1):
                m = d.mid(t, e, k, "CE")
                if m and m >= 1.2 * p0:
                    s = B.open_long(d, t + 1, e, k, "CE")
                    for u in range(t + 2, LAST_T - 1) if s else ():
                        m = d.q(u, e, k, "CE", -1)
                        if m and m <= .7 * s["p"]:
                            B.close_long(d, u + 1, s)
                            break
                    if s and s["open"]:
                        B.close_long(nxt, hm("09:30"), s)
                    break
            out["6.10"][d.d] = B
        # 6.7: second-last session before expiry, 10:00, sell 100 out each side; 90% leg stops; out 09:55 on expiry day
        ed = next((x for x in days if x.d == d.exp[0]), None)
        left = [x for x in days if d.d <= x.d <= d.exp[0]]
        if ed and len(left) == 3:
            B, e, t0 = mk(), d.exp[0], hm("10:00")
            k = round(d.f[t0] / 100) * 100
            L = [s for s in (B.open_short(d, t0 + 1, e, k + 100, "CE"), B.open_short(d, t0 + 1, e, k - 100, "PE")) if s]
            for x in left:
                for t in range(t0 + 2 if x is d else 1, hm("09:54") if x is ed else LAST_T - 1):
                    for s in L:
                        m = s["open"] and x.q(t, e, s["k"], s["cp"], 1)
                        if m and m >= 1.9 * s["p"]:
                            B.close_short(x, t + 1, s)
            [B.close_short(ed, hm("09:55"), s) for s in L]
            out["6.7"][d.d] = B
        # first session after an expiry: 6.1 at 10:00 (calendar; sold premium = 2 x the previous close of India VIX)
        new = i > 0 and days[i - 1].exp[0] != d.exp[0] and len(d.exp) > 1
        if new and ed:
            B, t0, e, e2 = mk(), hm("10:00"), d.exp[0], d.exp[1]
            B.wing = 0                                                   # the bought next-week options are the hedge
            kk, yr = d.atm(t0), (date.fromisoformat(e2) - date.fromisoformat(d.d)).days / 365
            st = sum(d.mid(t0, e2, kk, c) or math.nan for c in ("CE", "PE"))
            iv = 100 * st / (.8 * d.f[t0] * math.sqrt(yr))                 # at-the-money IV stands in when VIX is not on file
            tgt = 2 * VIX.get(days[i - 1].d, iv if math.isfinite(iv) else 14.0)
            legs = []
            for cp, sg in (("CE", 1), ("PE", -1)):
                k = d.near_premium(t0, e, cp, tgt)
                s = k and B.open_short(d, t0 + 1, e, k, cp)
                l = k and B.open_long(d, t0 + 1, e2, k + 100 * sg, cp)
                legs += [x for x in (s, l) if x]
            if len(legs) == 4:
                debit = -sum((p if sd == "sell" else -p) for sd, p, _ in B.fills)
                out["6.1"][d.d] = B
                for x in left:
                    done = False
                    for t in range(t0 + 5 if x is d else 5, CLOSE_T - 1 if x is ed else LAST_T - 1, 5):
                        v = 0
                        for s in legs:
                            m = x.mid(t, s["e"], s["k"], s["cp"])
                            v = None if v is None or m is None else v + (m if s["e"] == e2 else -m)
                        if v is not None and v - debit <= -75:            # 75% of a planned 100-point loss
                            close_all(B, x, t + 1, legs, e2)
                            done = True
                            break
                    if done:
                        break
                else:
                    close_all(B, ed, CLOSE_T, legs, e2)
        # 6.13: at the expiry close buy next week's ATM straddle; 50% leg stops; out after three sessions
        if d.dte == 0 and i + 3 < len(days) and len(d.exp) > 1:
            B, e = mk(), d.exp[1]
            k = d.atm(LAST_T - 3)
            L = [s for s in (B.open_long(d, LAST_T - 2, e, k, c) for c in ("CE", "PE")) if s]
            for s in L:
                s["stop"] = .5 * s["p"]
            seq = days[i + 1:i + 4]
            for x in seq:
                for t in range(1, LAST_T - 1):
                    for s in L:
                        m = s["open"] and x.q(t, e, k, s["cp"], -1)
                        if m and m <= s["stop"]:
                            B.close_long(x, t + 1, s)
                            for o in L:
                                if o["open"] and x.q(t, e, k, o["cp"], -1):
                                    o["stop"] = max(o["stop"], .5 * x.q(t, e, k, o["cp"], -1))
            [B.close_long(seq[-1], LAST_T - 2, s) for s in L]
            out["6.13"][d.d] = B
    return out


def close_all(B, x, t, legs, e2):
    for s in legs:
        (B.close_long if s["e"] == e2 else B.close_short)(x, t, s)


# ------------------------------------------------------------------ indicators on a continuous intraday chart
def bars(days, tf):
    o = {k: [] for k in ("o", "h", "l", "c", "v", "day", "t")}
    for i, d in enumerate(days):
        for a in range(0, N - tf + 1, tf):
            x = d.f[a:a + tf]
            x = x[np.isfinite(x)]
            if len(x):
                for k, v in zip(o, (x[0], x.max(), x.min(), x[-1], d.vol[a:a + tf].sum(), i, a + tf - 1)):
                    o[k].append(v)
    return {k: np.array(v, float if k not in ("day", "t") else int) for k, v in o.items()}


ema = lambda x, n: pd.Series(x).ewm(span=n, adjust=False).mean().values
sma = lambda x, n: pd.Series(x).rolling(n).mean().values
rma = lambda x, n: pd.Series(x).ewm(alpha=1 / n, adjust=False).mean().values


def rsi(c, n=14):
    x = np.diff(c, prepend=c[0])
    return 100 - 100 / (1 + rma(np.maximum(x, 0), n) / np.maximum(rma(np.maximum(-x, 0), n), 1e-9))


def supertrend(b, n, m):
    pc = np.r_[b["c"][0], b["c"][:-1]]
    a = rma(np.maximum(b["h"] - b["l"], np.maximum(abs(b["h"] - pc), abs(b["l"] - pc))), n)
    md, c = (b["h"] + b["l"]) / 2, b["c"]
    fu, fd, g = md - m * a, md + m * a, np.ones(len(c), int)
    for i in range(1, len(c)):
        u, w = md[i] - m * a[i], md[i] + m * a[i]
        fu[i] = max(u, fu[i - 1]) if c[i - 1] > fu[i - 1] else u
        fd[i] = min(w, fd[i - 1]) if c[i - 1] < fd[i - 1] else w
        g[i] = 1 if c[i] > fd[i - 1] else -1 if c[i] < fu[i - 1] else g[i - 1]
    return g, np.where(g > 0, fu, fd)


def swings(b, k):
    """Last swing high / low CONFIRMED by bar i (k bars each side), and the ones before them."""
    n = len(b["c"])
    H, L, H2, L2 = (np.full(n, np.nan) for _ in range(4))
    h = l = h2 = l2 = np.nan
    for i in range(n):
        j = i - k
        if j >= k:
            if b["h"][j] == b["h"][j - k:i + 1].max():
                h2, h = h, b["h"][j]
            if b["l"][j] == b["l"][j - k:i + 1].min():
                l2, l = l, b["l"][j]
        H[i], L[i], H2[i], L2[i] = h, l, h2, l2
    return H, L, H2, L2


def session_vwap(b):
    vw, sd = np.zeros(len(b["c"])), np.zeros(len(b["c"]))
    for d in np.unique(b["day"]):
        i = b["day"] == d
        p, v = (b["h"][i] + b["l"][i] + b["c"][i]) / 3, np.maximum(b["v"][i], 1)
        w = np.cumsum(v)
        m = np.cumsum(p * v) / w
        vw[i], sd[i] = m, np.sqrt(np.maximum(np.cumsum(p * p * v) / w - m * m, 0))
    return vw, sd


def pivots(days):
    out = [None]
    for d in days[:-1]:
        f = d.f[np.isfinite(d.f)]
        h, l, c = f.max(), f.min(), f[-1]
        p = (h + l + c) / 3
        bc = (h + l) / 2
        out.append({"P": p, "R1": 2 * p - l, "S1": 2 * p - h, "R2": p + h - l, "S2": p - h + l, "bc": min(bc, 2 * p - bc), "tc": max(bc, 2 * p - bc),
                    "w": abs(2 * p - 2 * bc) / p})
    return out


# ------------------------------------------------------------------ price strategies: lists of set-ups
def S(day, t, g, trig=None, stop=None, tgt=None, rr=2.0, wait=15, exit_=None, hold=None):
    return dict(day=day, t=t, g=g, trig=trig, stop=stop, tgt=tgt, rr=rr, wait=wait, exit=exit_, hold=hold)


def price_setups(days):
    out = {}
    b5, b1, b15, b30, b3 = (bars(days, n) for n in (5, 1, 15, 30, 3))
    pv = pivots(days)
    X = lambda b: (b["o"], b["h"], b["l"], b["c"], b["day"], b["t"])

    def each(b, fn, first=0, last=hm("14:45")):
        L = []
        for i in range(60, len(b["c"])):
            if first <= b["t"][i] <= last:
                r = fn(i, int(b["day"][i]), int(b["t"][i]))
                L += r if isinstance(r, list) else [r] if r else []
        return L

    # ---- 30-minute swing rules, tested flat by 15:15
    o, h, l, c, D, T = X(b30)
    mid, sd, e9, ma50, r30 = sma(c, 20), pd.Series(c).rolling(20).std().values, ema(c, 9), sma(c, 50), rsi(c)
    up, lo, bw = mid + 2 * sd, mid - 2 * sd, 4 * sd / mid

    def f11(i, d, t):                                # gap of 0.25%+ against the 50-bar trend into the band, first 3 bars
        j = i - (t // 30)
        if t // 30 > 2 or j < 1:
            return
        gap = o[j] / c[j - 1] - 1
        if c[j - 1] > ma50[j - 1] and gap < -.0025 and l[j:i + 1].min() <= lo[i] and c[i] > o[i]:
            return S(d, t, 1, h[i], l[j:i + 1].min(), up[i], wait=30)
        if c[j - 1] < ma50[j - 1] and gap > .0025 and h[j:i + 1].max() >= up[i] and c[i] < o[i]:
            return S(d, t, -1, l[i], h[j:i + 1].max(), lo[i], wait=30)
    out["1.1"] = each(b30, f11)
    hh, ll = pd.Series(h).rolling(14).max().values, pd.Series(l).rolling(14).min().values
    wr, m14 = -100 * (hh - c) / np.maximum(hh - ll, 1e-9), sma(c, 14)

    def f12(i, d, t):                                # %R was extreme in the last 8 bars, came back through -50, turned
        if c[i] > m14[i] and wr[i - 8:i].max() > -20 and -65 < wr[i - 1] < -35 and wr[i] > wr[i - 1] and c[i] > o[i]:
            return S(d, t, 1, h[i], l[i - 3:i + 1].min(), wait=30)
        if c[i] < m14[i] and wr[i - 8:i].min() < -80 and -65 < wr[i - 1] < -35 and wr[i] < wr[i - 1] and c[i] < o[i]:
            return S(d, t, -1, l[i], h[i - 3:i + 1].max(), wait=30)
    out["1.2"] = each(b30, f12)
    H3, L3, _, _ = swings(b30, 3)
    mc = ema(c, 12) - ema(c, 26)
    ms = ema(mc, 9)

    def f13(i, d, t):                                # long only: pullback of 23.6-78.6% with a MACD cross up
        if H3[i] > L3[i] and .236 <= (H3[i] - l[i]) / (H3[i] - L3[i]) <= .786 and mc[i] > ms[i] and mc[i - 1] <= ms[i - 1] and c[i] > o[i]:
            return S(d, t, 1, c[i], L3[i], wait=30)
    out["1.3"] = each(b30, f13)
    bwlow = pd.Series(bw).rolling(40).quantile(.25).values

    def f16(i, d, t):
        if bw[i - 1] <= bwlow[i - 1] and bw[i] > bw[i - 1]:
            g = 1 if c[i] > up[i] else -1 if c[i] < lo[i] else 0
            if g:
                return S(d, t, g, h[i] if g > 0 else l[i], mid[i], rr=0, wait=30, exit_=("cross", 30, mid))
    out["1.6"] = each(b30, f16)

    # ---- 5-minute rules
    o, h, l, c, D, T = X(b5)
    ma200, r5, e5, e9, e21 = sma(c, 200), rsi(c), ema(c, 5), ema(c, 9), ema(c, 21)
    st7, sl7 = supertrend(b5, 7, 3)
    H, L, H2, L2 = swings(b5, 5)
    vw, vs = session_vwap(b5)

    def f21(i, d, t):
        if i < 220 or not H[i] > L[i]:
            return
        R = H[i] - L[i]
        for a, nx in ((.382, .5), (.5, .618), (.618, .786)):
            if c[i] > ma200[i] > ma200[i - 10] and l[i] <= H[i] - a * R <= c[i] and c[i] > o[i]:
                return S(d, t, 1, h[i], H[i] - nx * R, max(H[i], h[i] + 2 * (h[i] - H[i] + nx * R)))
            if c[i] < ma200[i] < ma200[i - 10] and h[i] >= L[i] + a * R >= c[i] and c[i] < o[i]:
                return S(d, t, -1, l[i], L[i] + nx * R, min(L[i], l[i] - 2 * (L[i] + nx * R - l[i])))
    out["2.1"] = each(b5, f21)

    def f22(i, d, t):
        p = pv[d]
        if not p:
            return
        if c[i] > p["R1"] and c[i - 1] <= p["R1"] and st7[i] > 0 and c[i] > o[i]:
            return S(d, t, 1, c[i], sl7[i], rr=0, exit_=("flip", 5, st7))
        if c[i] < p["S1"] and c[i - 1] >= p["S1"] and st7[i] < 0 and c[i] < o[i]:
            return S(d, t, -1, c[i], sl7[i], rr=0, exit_=("flip", 5, st7))
    out["2.2"] = each(b5, f22, 10)

    def f23(i, d, t):
        if c[i - 1] < vw[i - 1] - 2 * vs[i - 1] and c[i - 1] < o[i - 1] and c[i] > o[i]:
            return S(d, t, 1, h[i], l[i], vw[i])
        if c[i - 1] > vw[i - 1] + 2 * vs[i - 1] and c[i - 1] > o[i - 1] and c[i] < o[i]:
            return S(d, t, -1, l[i], h[i], vw[i])
    out["2.3"] = each(b5, f23, 30)
    vo = 100 * (ema(b5["v"], 5) / np.maximum(ema(b5["v"], 10), 1) - 1)
    ma50 = sma(c, 50)

    def f24(i, d, t):
        if ma50[i] > ma50[i - 10] and r5[i - 3:i + 1].min() < 35 and vo[i - 3:i + 1].min() < -20 and c[i] > o[i]:
            return S(d, t, 1, h[i], l[i - 5:i + 1].min(), rr=0, exit_=("rsi", 5, r5, 70, 30))
        if ma50[i] < ma50[i - 10] and r5[i - 3:i + 1].max() > 65 and vo[i - 3:i + 1].max() > 20 and c[i] < o[i]:
            return S(d, t, -1, l[i], h[i - 5:i + 1].max(), rr=0, exit_=("rsi", 5, r5, 70, 30))
    out["2.4"] = each(b5, f24)

    def lv(d):
        p = pv[d]
        return sorted([p[k] for k in ("S2", "S1", "P", "R1", "R2")]) if p else []

    def nextlv(d, x, g, gap):
        z = [v for v in lv(d) if (v - x) * g > gap]
        return (min(z) if g > 0 else max(z)) if z else None

    def f25(i, d, t):                                # touch of a pivot from the trend side that closes back off it
        for v in lv(d):
            if l[i] <= v < c[i] and c[i] > o[i] and c[i - 4] > v and l[i - 1] > v * .9995:
                return S(d, t, 1, h[i], min(l[i], v) - 1, nextlv(d, c[i], 1, 15))
            if h[i] >= v > c[i] and c[i] < o[i] and c[i - 4] < v and h[i - 1] < v * 1.0005:
                return S(d, t, -1, l[i], max(h[i], v) + 1, nextlv(d, c[i], -1, 15))
    out["2.5"] = each(b5, f25, 10)
    b60 = bars(days, 60)
    r60, key = rsi(b60["c"]), list(zip(b60["day"], b60["t"]))
    hr = np.array([r60[max(0, np.searchsorted([a * 1000 + q for a, q in key], D[i] * 1000 + T[i], "right") - 1)] for i in range(len(c))])

    def f26(i, d, t):
        if hr[i] > 50 and r5[i - 1] < 35 and r5[i] > r5[i - 1] and c[i] > o[i]:
            return S(d, t, 1, h[i], l[i], rr=0, exit_=("rsi", 5, r5, 70, 30))
        if hr[i] < 50 and r5[i - 1] > 65 and r5[i] < r5[i - 1] and c[i] < o[i]:
            return S(d, t, -1, l[i], h[i], rr=0, exit_=("rsi", 5, r5, 70, 30))
    out["2.6"] = each(b5, f26)
    w = np.array([p["w"] if p else np.nan for p in pv])

    def f27(i, d, t):                                # narrow / wide against the median width of the previous 10 sessions
        if d < 6:
            return
        narrow = w[d] < np.nanmedian(w[max(1, d - 10):d])
        for v in lv(d) + [pv[d]["bc"], pv[d]["tc"]]:
            if narrow:
                if c[i - 1] <= v < c[i] and c[i] > o[i]:
                    return S(d, t, 1, h[i], l[i], nextlv(d, c[i], 1, 15))
                if c[i - 1] >= v > c[i] and c[i] < o[i]:
                    return S(d, t, -1, l[i], h[i], nextlv(d, c[i], -1, 15))
            else:
                if l[i] <= v < c[i] and c[i] > o[i] and c[i - 1] > v:
                    return S(d, t, 1, h[i], l[i], nextlv(d, c[i], 1, 15))
                if h[i] >= v > c[i] and c[i] < o[i] and c[i - 1] < v:
                    return S(d, t, -1, l[i], h[i], nextlv(d, c[i], -1, 15))
    out["2.7"] = each(b5, f27, 10)

    def f31(i, d, t):
        if H[i] > H2[i] and L[i] > L2[i] and c[i] > H[i] >= c[i - 1] and r5[i] > 55:
            return S(d, t, 1, h[i], L[i])
        if H[i] < H2[i] and L[i] < L2[i] and c[i] < L[i] <= c[i - 1] and r5[i] < 45:
            return S(d, t, -1, l[i], H[i])
    out["3.1"] = each(b5, f31)

    blocks = []

    def f32(i, d, t):                                # block = last opposite candle before a strong break of structure
        rng = np.mean(h[i - 20:i] - l[i - 20:i])
        if c[i] > H[i] >= c[i - 1] and c[i] - o[i] > 1.2 * rng:
            j = next((j for j in range(i - 1, i - 10, -1) if c[j] < o[j]), None)
            if j:
                blocks.append([1, l[j], h[j], i])
        if c[i] < L[i] <= c[i - 1] and o[i] - c[i] > 1.2 * rng:
            j = next((j for j in range(i - 1, i - 10, -1) if c[j] > o[j]), None)
            if j:
                blocks.append([-1, l[j], h[j], i])
        for z in blocks[-6:]:
            if 3 < i - z[3] < 150:
                if z[0] > 0 and l[i] <= z[2] and c[i] > z[1] and c[i] > o[i]:
                    blocks.remove(z)
                    return S(d, t, 1, h[i], min(l[i], z[1]))
                if z[0] < 0 and h[i] >= z[1] and c[i] < z[2] and c[i] < o[i]:
                    blocks.remove(z)
                    return S(d, t, -1, l[i], max(h[i], z[2]))
    out["3.2"] = each(b5, f32)
    F4, G4, _, _ = swings(b5, 4)

    def f34(i, d, t):
        if c[i] > ma50[i] and c[i] > F4[i] >= c[i - 1] and c[i] > o[i]:
            return S(d, t, 1, None, max(G4[i], ma50[i] - 5) if G4[i] < c[i] else ma50[i])
        if c[i] < ma50[i] and c[i] < G4[i] <= c[i - 1]:
            return S(d, t, -1, None, min(F4[i], ma50[i] + 5) if F4[i] > c[i] else ma50[i])
    out["3.4"] = each(b5, f34)
    du, dl = pd.Series(h).rolling(20).max().values, pd.Series(l).rolling(20).min().values

    def f36(i, d, t):                                # tag, 3+ bars off the band by a quarter of the channel, tag again
        m, q = (du[i] + dl[i]) / 2, (du[i] - dl[i]) / 4
        if h[i] >= du[i - 1] and h[i - 12:i - 3].max() >= du[i - 4] and l[i - 3:i].min() < du[i - 1] - q:
            return S(d, t, 1, None, m)
        if l[i] <= dl[i - 1] and l[i - 12:i - 3].min() <= dl[i - 4] and h[i - 3:i].max() > dl[i - 1] + q:
            return S(d, t, -1, None, m)
    out["3.6"] = each(b5, f36)

    def f55(i, d, t):
        if t < 5 or t > 60:
            return
        if l[i] > e5[i]:
            return S(d, t, -1, l[i], h[i], rr=3)
        if h[i] < e5[i]:
            return S(d, t, 1, h[i], l[i], rr=3)
    out["5.5"] = each(b5, f55)
    r12 = pd.Series(h).rolling(12).max().values - pd.Series(l).rolling(12).min().values
    r12m = pd.Series(r12).rolling(75).median().values

    def f71(i, d, t):
        x = e9[i - 6:i + 1] - e21[i - 6:i + 1]
        if r12[i - 1] < r12m[i - 1]:
            if c[i] > h[i - 12:i].max() and x[-1] > 0 and x.min() <= 0:
                return S(d, t, 1, h[i], min(l[i], e21[i]))
            if c[i] < l[i - 12:i].min() and x[-1] < 0 and x.max() >= 0:
                return S(d, t, -1, l[i], max(h[i], e21[i]))
    out["7.1"] = each(b5, f71)
    Hs, Ls, Hs2, Ls2 = swings(b5, 2)

    def f77(i, d, t):                                # two lower swing highs/lows inside a rising 50 SMA, then a green bar
        if ma50[i] > ma50[i - 10] and c[i] > ma50[i] and Ls[i] < Ls2[i] and Hs[i] < Hs2[i] and c[i] > o[i] and c[i - 1] < o[i - 1]:
            return S(d, t, 1, h[i], min(Ls[i], l[i]), rr=1)
        if ma50[i] < ma50[i - 10] and c[i] < ma50[i] and Hs[i] > Hs2[i] and Ls[i] > Ls2[i] and c[i] < o[i] and c[i - 1] > o[i - 1]:
            return S(d, t, -1, l[i], max(Hs[i], h[i]), rr=1)
    out["7.7"] = each(b5, f77)

    # ---- 15-minute pin bars inside a 20-bar range
    o, h, l, c, D, T = X(b15)

    def f73(i, d, t):
        R1, S1 = h[i - 20:i].max(), l[i - 20:i].min()
        rg, body = h[i] - l[i], abs(c[i] - o[i])
        if rg <= 0 or body > .35 * rg or (R1 - S1) / c[i] > .015:
            return
        if min(o[i], c[i]) - l[i] > .6 * rg and l[i] <= S1 + .1 * (R1 - S1):
            return S(d, t, 1, None, c[i] - (R1 - c[i]) / 2, R1)
        if h[i] - max(o[i], c[i]) > .6 * rg and h[i] >= R1 - .1 * (R1 - S1):
            return S(d, t, -1, None, c[i] + (c[i] - S1) / 2, S1)
    out["7.3"] = each(b15, f73)

    # ---- 3-minute: SAR + RSI + Heikin Ashi
    o, h, l, c, D, T = X(b3)
    hc = (o + h + l + c) / 4
    ho = o.copy()
    for i in range(1, len(c)):
        ho[i] = (ho[i - 1] + hc[i - 1]) / 2
    sar, g3 = psar(h, l)
    r3 = rsi(c)
    ok = lambda i: 1 if hc[i] > ho[i] and g3[i] > 0 and r3[i] > 50 else -1 if hc[i] < ho[i] and g3[i] < 0 and r3[i] < 50 else 0

    def f51(i, d, t):
        g = ok(i)
        if g and ok(i - 1) != g:
            return S(d, t, g, h[i] if g > 0 else l[i], sar[i], wait=9)
    out["5.1"] = each(b3, f51, 9)

    # ---- 1-minute scalps
    o, h, l, c, D, T = X(b1)
    o = np.r_[c[0], c[:-1]]                          # one price a minute: a bar runs from the last close to this one
    h, l = np.maximum(o, c), np.minimum(o, c)
    mid, sd, r1 = sma(c, 20), pd.Series(c).rolling(20).std().values, rsi(c)
    vw, vs = session_vwap(b1)

    def f52(i, d, t):
        a = slice(i - 20, i - 3)
        if l[i - 1] <= mid[i - 1] - 2 * sd[i - 1] and l[i - 1] < l[a].min() and r1[i - 1] > r1[a].min() + 2 and c[i] > o[i]:
            return S(d, t, 1, None, l[i - 1] - 1, mid[i] + 2 * sd[i])
        if h[i - 1] >= mid[i - 1] + 2 * sd[i - 1] and h[i - 1] > h[a].max() and r1[i - 1] < r1[a].max() - 2 and c[i] < o[i]:
            return S(d, t, -1, None, h[i - 1] + 1, mid[i] - 2 * sd[i])
    out["5.2"] = each(b1, f52, 25)

    def f53(i, d, t):
        tol = .0003 * c[i]
        if r1[i - 3:i + 1].min() < 32 and abs(l[i - 1] - vw[i]) < tol and c[i] > vw[i] and c[i] > o[i]:
            return S(d, t, 1, None, vw[i] - 2 * tol, vw[i] + 2 * vs[i])
        if r1[i - 3:i + 1].max() > 68 and abs(h[i - 1] - vw[i]) < tol and c[i] < vw[i] and c[i] < o[i]:
            return S(d, t, -1, None, vw[i] + 2 * tol, vw[i] - 2 * vs[i])
    out["5.3"] = each(b1, f53, 20)

    def f54(i, d, t):
        a = c[i - 5:i]
        rg, typ = a.max() - a.min(), np.mean(np.abs(np.diff(c[i - 60:i]))) * 2
        if 0 < rg < typ:
            if c[i] > a.max() and c[i] > c[i - 30] and c[i] > vw[i]:
                return S(d, t, 1, None, a.min(), rr=3, hold=10)
            if c[i] < a.min() and c[i] < c[i - 30] and c[i] < vw[i]:
                return S(d, t, -1, None, a.max(), rr=3, hold=10)
    out["5.4"] = each(b1, f54, 20)
    g10, _ = supertrend(b5, 10, 3)
    st = [dict() for _ in days]
    for i in range(len(g10)):
        st[b5["day"][i]][int(b5["t"][i])] = int(g10[i])
    return out, st


def psar(h, l, a0=.02, am=.2):
    n = len(h)
    s, g = np.zeros(n), np.ones(n, int)
    s[0], ep, a = l[0], h[0], a0
    for i in range(1, n):
        s[i] = s[i - 1] + a * (ep - s[i - 1])
        g[i] = g[i - 1]
        if g[i] > 0:
            s[i] = min(s[i], l[i - 1], l[max(0, i - 2)])
            if l[i] < s[i]:
                g[i], s[i], ep, a = -1, ep, l[i], a0
            elif h[i] > ep:
                ep, a = h[i], min(am, a + a0)
        else:
            s[i] = max(s[i], h[i - 1], h[max(0, i - 2)])
            if h[i] > s[i]:
                g[i], s[i], ep, a = 1, ep, h[i], a0
            elif l[i] < ep:
                ep, a = l[i], min(am, a + a0)
    return s, g


def run_setups(days, L, mk, maps, cap=2):
    """One position at a time, at most `cap` entries a session. Returns {date: Book} and index points per trade."""
    by, out, pts = {}, {}, []
    for s in L:
        by.setdefault(s["day"], []).append(s)
    for i, d in enumerate(days):
        B, busy, n = mk(), -1, 0
        for s in by.get(i, []):
            if n >= cap or s["t"] <= busy:
                continue
            t, g, f = s["t"], s["g"], d.f
            if s["trig"] is not None:
                t = next((u for u in range(t + 1, min(t + 1 + s["wait"], hm("15:00"))) if (f[u] - s["trig"]) * g > 0), None)
                if t is None:
                    continue
            px, stop = f[t], s["stop"]
            R = (px - stop) * g if stop is not None and math.isfinite(stop) else None
            if not R or R <= 0 or R > .02 * px or t + 2 >= CLOSE_T:
                continue
            tgt = s["tgt"] if s["tgt"] is not None else (px + g * s["rr"] * R if s["rr"] else None)
            if tgt is not None and (tgt - px) * g <= 0:
                continue
            pos = B.open_long(d, t + 1, d.exp[0], d.atm(t), "CE" if g > 0 else "PE")
            if not pos:
                continue
            n += 1
            x = CLOSE_T - 1
            for u in range(t + 1, CLOSE_T - 1):
                if (f[u] - stop) * g <= 0 or (tgt is not None and (f[u] - tgt) * g >= 0) or (s["hold"] and u - t >= s["hold"]) \
                        or (s["exit"] and leave(s["exit"], maps, i, u, g, f[u])):
                    x = u
                    break
            B.close_long(d, x + 1, pos)
            pts.append((f[min(x + 1, N - 1)] - f[t + 1]) * g)
            busy = x
        if n:
            out[d.d] = B
    return out, pts


def leave(ex, maps, i, u, g, px):
    kind, tf, arr = ex[0], ex[1], ex[2]
    j = maps[tf].get((i, u))
    if j is None:
        return False
    if kind == "cross":
        return (px - arr[j]) * g < 0
    if kind == "flip":
        return arr[j] != g
    return (arr[j - 1] > ex[3] >= arr[j]) if g > 0 else (arr[j - 1] < ex[4] <= arr[j])


# ------------------------------------------------------------------ the older frozen rule, for comparison
def continuation(d, B):
    """confirmation_long_forward_v1: first two closes in a row outside the 09:20-09:44 range, from 09:45; buy the ATM
    option that way; 35% net stop, no target, out 15:00. Mid-range direction at 13:29 when nothing broke."""
    f, e = d.f, d.exp[0]
    a = f[5:30]
    if not np.isfinite(a).all():
        return
    hi, lo, prev, sig = a.max(), a.min(), 0, None
    for t in range(30, hm("13:29") + 1):
        z = 1 if f[t] > hi else -1 if f[t] < lo else 0
        if z and z == prev:
            sig = (t, z)
            break
        prev = z
    t, g = sig or (hm("13:29"), 1 if f[hm("13:29")] >= (hi + lo) / 2 else -1)
    s = B.open_long(d, t + 1, e, d.atm(t), "CE" if g > 0 else "PE")
    if s:
        hold_long(d, B, s, t + 1, .67 * s["p"], None, hm("15:00"))


NAMES = {"6.1": "VIX-based weekly calendar", "6.2": "Multi-time option selling", "6.3": "Option buying from highest OI", "6.4": "Supertrend option selling",
         "6.5": "Straddle premium vs VWAP", "6.6": "Momentum option buying", "6.7": "Expiry decay strangle", "6.8": "Combined stop strangle",
         "6.9": "Theta decay straddle (ATM)", "6.9b": "Theta decay (Rs 125)", "6.10": "BTST ITM call buying", "6.11": "3:00 PM decay selling",
         "6.12": "Momentum selling", "6.13": "Swing ATM straddle buying", "1.1": "Bollinger gap-to-band", "1.2": "Williams %R pullback",
         "1.3": "MACD + Fibonacci", "1.6": "Bollinger squeeze breakout", "2.1": "200 MA + Fibonacci", "2.2": "Supertrend + pivots",
         "2.3": "VWAP 2-SD reversion", "2.4": "RSI + volume oscillator", "2.5": "Pivot pullback", "2.6": "Double RSI", "2.7": "CPR trend / range day",
         "3.1": "Dow Theory breaks", "3.2": "Smart Money order blocks", "3.4": "Fractals + 50 SMA", "3.6": "Donchian pullback", "5.1": "SAR + RSI + Heikin Ashi",
         "5.2": "RSI divergence + Bollinger", "5.3": "RSI + VWAP scalp", "5.4": "1-minute consolidation", "5.5": "5 EMA first hour", "7.1": "9/21 EMA + range break",
         "7.3": "Pin bar in a range", "7.7": "Two-legged pullback", "OR": "Opening-range continuation (ours, frozen in Oct)"}


def run_all(days, slip=0.0):
    res = {}
    sell = {"6.2": s62, "6.5": s65, "6.8": s68, "6.9": s69, "6.9b": lambda d, B: s69(d, B, 125), "6.11": s611, "6.12": s612}
    setups, st = price_setups(days)
    maps = {tf: {(int(a), int(t)): i for i, (a, t) in enumerate(zip(b["day"], b["t"]))} for tf, b in ((5, bars(days, 5)), (30, bars(days, 30)))}
    idx = {d.d: i for i, d in enumerate(days)}
    sell["6.4"] = lambda d, B: s64(d, B, DefaultMap(st[idx[d.d]]))
    for wing, tag in ((0, "naked"), (300, "capped")):
        mk = lambda: Book(slip, wing)
        for n, fn in sell.items():
            res[f"{n} {tag}"] = {}
            for d in days:
                B = mk()
                fn(d, B)
                if B.fills:
                    res[f"{n} {tag}"][d.d] = B
        m = multi(days, mk)
        res[f"6.7 {tag}"] = m["6.7"]
        if not wing:
            for n in ("6.1", "6.10", "6.13"):
                res[n] = m[n]
    for n, fn in (("6.3", s63), ("6.6", s66), ("OR", continuation)):
        res[n] = {}
        for d in days:
            B = Book(slip)
            fn(d, B)
            if B.fills:
                res[n][d.d] = B
    pts = {}
    for n, L in setups.items():
        res[n], pts[n] = run_setups(days, L, lambda: Book(slip), maps)
    return res, pts


class DefaultMap(dict):
    def __missing__(self, k):
        return 0


def stats(series, dates, split):
    x = np.array([series.get(d, 0.0) for d in dates])
    act = np.array([v for v in series.values()])
    cum = np.cumsum(x)
    tr = [series.get(d, 0.0) for d in dates if d < split]
    te = [series.get(d, 0.0) for d in dates if d >= split]
    neg = -act[act < 0].sum()
    return {"days": int(len(act)), "net": round(float(x.sum())), "first": round(sum(tr)), "second": round(sum(te)),
            "win": round(float((act > 0).mean() * 100)) if len(act) else None, "pf": round(float(act[act > 0].sum() / neg), 2) if neg > 0 else None,
            "dd": round(float((np.maximum.accumulate(np.r_[0, cum]) - np.r_[0, cum]).max())),
            "t": round(float(act.mean() / act.std(ddof=1) * math.sqrt(len(act))), 2) if len(act) > 2 and act.std() > 0 else None,
            "worst": round(float(act.min())) if len(act) else None}


def main(src, out, vix=None):
    if vix:
        load_vix(vix)
    days = [Day(p) for p in sorted(glob.glob(os.path.join(src, "*.npz")))]
    skipped = [(d.d, round(float(d.cover), 2)) for d in days if d.cover < .9]
    days = [d for d in days if d.cover >= .9]
    dates = [d.d for d in days]
    split = dates[int(len(dates) * .6)]
    table, daily = {}, {}
    base, pts = run_all(days)
    stress, _ = run_all(days, .5)
    for n, r in base.items():
        net = {d: B.net()[0] for d, B in r.items() if B.ok}
        s = stats(net, dates, split)
        s["gross"] = round(sum(B.net()[1] for B in r.values() if B.ok))
        s["costs"] = round(sum(B.net()[2] for B in r.values() if B.ok))
        s["bad"] = sum(not B.ok for B in r.values())
        s["trades"] = sum(B.entries for B in r.values())
        s["stress"] = round(sum(B.net()[0] for B in stress[n].values() if B.ok))
        s["name"] = NAMES[n.split()[0]]
        s["index_pts"] = round(float(np.sum(pts[n])), 1) if n in pts and len(pts[n]) else None
        table[n], daily[n] = s, {k: round(v, 1) for k, v in net.items()}
    json.dump({"sessions": len(days), "first_day": dates[0], "last_day": dates[-1], "split": split, "skipped": skipped, "lot": LOT, "table": table,
               "daily": daily}, open(out, "w"), indent=1)
    print(f"{len(days)} sessions {dates[0]} to {dates[-1]}, second part from {split}; skipped {skipped}")
    for n, s in sorted(table.items(), key=lambda kv: -kv[1]["net"]):
        print(f"{n:12s} {s['name'][:34]:34s} days {s['days']:3d} tr {s['trades']:4d} net {s['net']:8d} (1st {s['first']:7d} 2nd {s['second']:7d}) "
              f"gross {s['gross']:8d} cost {s['costs']:6d} stress {s['stress']:8d} win {s['win']} pf {s['pf']} dd {s['dd']} t {s['t']} pts {s['index_pts']} bad {s['bad']}")


if __name__ == "__main__":
    cache(*sys.argv[2:4]) if sys.argv[1] == "cache" else main(*sys.argv[2:5])
