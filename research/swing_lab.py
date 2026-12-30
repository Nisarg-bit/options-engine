"""Swing Lab (Phase 3a): Market Lab's daily swing rules, backtested on the F&O stocks' continuous
FUTURES series, long and short, with our futures costs, reported walk-forward.

Ported from Market Lab (https://github.com/heysanjeevv/market-lab, MIT; see THIRD_PARTY.md):
lab/swing.py (features, the 23 rules, the 7 exits, the day-by-day follow) and lab/features.py
(ema, rma, shift, supertrend). Changes from Market Lab:

  * Data: fut_daily.continuous() (front month, ratio-adjusted at rolls, splits and bonuses applied),
    not Yahoo cash bars; the market reference is continuous NIFTY futures.
  * Both sides. Market Lab tests delivery (long only). A short runs the SAME rule on inverted prices
    (1/price, so highs and lows swap: a breakout becomes a breakdown, a pullback in an uptrend becomes a
    rally in a downtrend), and the trade is then valued on the real prices with the stop above entry.
  * Costs: the paper agents' futures charges (futures/config/default.json) plus slippage, and one more
    round trip for every monthly roll a trade is held through.
  * Reporting: the rules are fixed (nothing is fitted), so "walk-forward" means each rule's results on the
    first IS_SHARE of the period and, separately, on the rest it was never ranked on; with trade counts
    and a 90% interval, and "not enough data" below MIN_TRADES.

Research only: nothing here is wired to the paper agents. A rule that looks good goes through the
existing shadow-candidate promotion rule like any other idea.

    python swing_lab.py                 # run, print the summary
    python swing_lab.py --out FILE      # also write {summary, radar, trades} JSON
"""
import json
import os
import sys
import time

import numpy as np
import pandas as pd

import project_paths

INDEX_SYMS = {"NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY", "NIFTYNXT50"}
START = 260                 # warm-up bars: the 200-day average and the 52-week high need them
IS_SHARE = 0.6              # first 60% of the signal period ranks the rules; the rest reports them
MIN_TRADES = 30             # fewer than this (in the out-of-sample part: MIN_OOS) is "not enough data"
MIN_OOS = 15
SLIP = 0.0005               # 0.05% a side on top of the charges: daily bars fill at the open
NOTIONAL = 1_000_000.0      # a typical one-lot stock-futures position, for the per-order brokerage


# ----------------------------------------------------------------------------- helpers (lab/features.py)
def ema(x, n):
    return pd.Series(x).ewm(span=n, adjust=False).mean().values


def rma(x, n):
    return pd.Series(x).ewm(alpha=1 / n, adjust=False).mean().values


def shift(x, k=1, fill=np.nan):
    out = np.empty_like(x, dtype=float)
    if k > 0:
        out[:k] = fill
        out[k:] = x[:-k]
    else:
        out[:] = x
    return out


def supertrend(h, l, c, atr, mult=3.0):
    hl2 = (h + l) / 2
    up, dn = hl2 - mult * atr, hl2 + mult * atr
    n = len(c)
    fu, fd, d = up.copy(), dn.copy(), np.ones(n)
    for i in range(1, n):
        fu[i] = max(up[i], fu[i - 1]) if c[i - 1] > fu[i - 1] else up[i]
        fd[i] = min(dn[i], fd[i - 1]) if c[i - 1] < fd[i - 1] else dn[i]
        d[i] = 1 if c[i] > fd[i - 1] else -1 if c[i] < fu[i - 1] else d[i - 1]
    return d, np.where(d > 0, fu, fd)


# ----------------------------------------------------------------------------- costs
def cost_frac(cfg=None, notional=NOTIONAL, slip=SLIP):
    """Round-trip cost as a fraction of the position: the paper agents' FUTSTK charges + slippage."""
    cfg = cfg or _find_costs()
    brok = 2 * cfg["brokerage_per_order_rs"] / notional
    stt = cfg["stt_sell_pct"] / 100
    txn = 2 * cfg["exchange_txn_pct"] / 100
    sebi = 2 * cfg["sebi_per_crore_rs"] / 1e7
    stamp = cfg["stamp_buy_pct"] / 100
    gst = cfg["gst_pct"] / 100 * (brok + txn + sebi)
    return brok + stt + txn + sebi + stamp + gst + 2 * slip


def _find_costs():
    """The "costs" block of the futures desk's config, wherever it sits in the file.
    Repo: futures/config/default.json. Server (one flat folder): futures_config.json (as sf_core finds it)."""
    paths = [os.path.join(project_paths.ROOT, "futures", "config", "default.json"), os.path.join(project_paths.ROOT, "futures_config.json")]
    path = next((p for p in paths if os.path.exists(p)), paths[0])
    with open(path) as f:
        doc = json.load(f)
    stack = [doc]
    while stack:
        x = stack.pop()
        if isinstance(x, dict):
            if "stt_sell_pct" in x and "brokerage_per_order_rs" in x:
                return x
            stack.extend(x.values())
        elif isinstance(x, list):
            stack.extend(x)
    raise KeyError("no futures costs block in futures/config/default.json")


# ----------------------------------------------------------------------------- data
def invert(d):
    """The same bars upside down (1/price): highs and lows swap, a fall becomes a rise. Volume unchanged."""
    return pd.DataFrame({"open": 1 / d["open"], "high": 1 / d["low"], "low": 1 / d["high"], "close": 1 / d["close"],
                         "volume": d["volume"]}, index=d.index)


def nifty_table(d):
    """date -> close, 200-day average, 63-day % change, from a daily NIFTY frame (index = dates)."""
    c = d["close"]
    t = pd.DataFrame({"c": c.values, "sma200": c.rolling(200).mean().values, "roc63": c.pct_change(63).values * 100},
                     index=[x.date() for x in d.index])
    return t[~t.index.duplicated(keep="last")]


def series_from(cont):
    """{symbol: daily OHLCV frame indexed by date, with the roll flags} from fut_daily.continuous()."""
    out = {}
    for sym, g in cont.groupby("symbol"):
        g = g.sort_values("date")
        out[sym] = pd.DataFrame({"open": g["open"].values, "high": g["high"].values, "low": g["low"].values,
                                 "close": g["close"].values, "volume": g["volume"].astype(float).values,
                                 "roll": g["roll"].values.astype(bool),
                                 "bad_roll": (g["bad_roll"] if "bad_roll" in g else pd.Series(False, index=g.index)).values.astype(bool)},
                                index=pd.DatetimeIndex(g["date"]))
    return out


# ----------------------------------------------------------------------------- features (lab/swing.py)
def features(d, nifty):
    o, h, l, c, v = (d[k].values.astype(float) for k in ("open", "high", "low", "close", "volume"))
    n = len(c)
    f = {"o": o, "h": h, "l": l, "c": c, "v": v, "n": n, "date": np.array([x.date() for x in d.index])}
    tr = np.maximum(h - l, np.maximum(abs(h - shift(c, 1, c[0])), abs(l - shift(c, 1, c[0]))))
    f["atr"] = rma(tr, 14)
    s = pd.Series(c)
    for k in (5, 10, 20, 50, 100, 200):
        f[f"sma{k}"] = s.rolling(k).mean().values
    for k in (10, 20, 50):
        f[f"ema{k}"] = ema(c, k)
    dlt = np.diff(c, prepend=c[0])
    for k in (2, 14):
        f[f"rsi{k}"] = 100 - 100 / (1 + rma(np.maximum(dlt, 0), k) / np.maximum(rma(np.maximum(-dlt, 0), k), 1e-12))
    sd = s.rolling(20).std().values
    f["bbu"], f["bbl"] = f["sma20"] + 2 * sd, f["sma20"] - 2 * sd
    f["bbw"] = 4 * sd / f["sma20"]
    f["bbw_min"] = pd.Series(f["bbw"]).rolling(120).min().values
    f["hh20"] = shift(pd.Series(h).rolling(20).max().values)
    f["hh55"] = shift(pd.Series(h).rolling(55).max().values)
    f["hh252"] = shift(pd.Series(h).rolling(252).max().values)
    f["ll10"] = pd.Series(l).rolling(10).min().values
    f["ll20"] = pd.Series(l).rolling(20).min().values
    f["vavg"] = shift(pd.Series(v).rolling(50).mean().values)
    m = ema(c, 12) - ema(c, 26)
    f["macd"], f["macds"] = m, ema(m, 9)
    f["st"], f["stl"] = supertrend(h, l, c, rma(tr, 10), 3.0)
    up, dn = h - shift(h, 1, h[0]), shift(l, 1, l[0]) - l
    pdm, mdm = np.where((up > dn) & (up > 0), up, 0), np.where((dn > up) & (dn > 0), dn, 0)
    a = np.maximum(f["atr"], 1e-12)
    pdi, mdi = 100 * rma(pdm, 14) / a, 100 * rma(mdm, 14) / a
    f["adx"], f["pdi"], f["mdi"] = rma(100 * abs(pdi - mdi) / np.maximum(pdi + mdi, 1e-12), 14), pdi, mdi
    rng = h - l
    f["nr7"] = rng <= pd.Series(rng).rolling(7).min().values
    f["inside"] = (h < shift(h)) & (l > shift(l))
    f["roc63"] = s.pct_change(63).values * 100
    f["roc126"] = s.pct_change(126).values * 100
    f["gap"] = (o / shift(c) - 1) * 100
    f["chg"] = (c / shift(c) - 1) * 100
    body = abs(c - o)
    f["bull_engulf"] = (c > o) & (shift(c) < shift(o)) & (c >= shift(o)) & (o <= shift(c))
    f["hammer"] = ((np.minimum(o, c) - l) >= 2 * body) & ((h - np.maximum(o, c)) <= 0.3 * np.maximum(rng, 1e-9))
    nx = nifty.reindex(f["date"])
    f["mkt_up"] = (nx["c"] > nx["sma200"]).fillna(False).values
    f["mkt_roc63"] = nx["roc63"].values
    f["rs63"] = f["roc63"] - f["mkt_roc63"]
    f["uptrend"] = (c > f["sma200"]) & (f["sma50"] > f["sma200"]) & (f["ema20"] > f["sma50"])
    return f


def X(cond):
    return np.nan_to_num(np.asarray(cond, float)) > 0


# ----------------------------------------------------------------------------- the rules: (signal, stop)
def s_breakout20(f): return X(f["c"] > f["hh20"]) & f["uptrend"], f["c"] - 2 * f["atr"]
def s_breakout55(f): return X(f["c"] > f["hh55"]) & f["uptrend"], f["c"] - 2.5 * f["atr"]
def s_52wk(f): return X(f["c"] > f["hh252"]) & X(f["v"] > 1.5 * f["vavg"]), f["c"] - 2.5 * f["atr"]


def s_pullback20(f):
    touch = X(f["l"] <= f["ema20"]) & X(f["c"] > f["ema20"]) & X(f["c"] > f["o"])
    return touch & f["uptrend"], np.fmin(f["l"], shift(f["l"])) - 0.5 * f["atr"]


def s_pullback50(f):
    touch = X(f["l"] <= f["sma50"] * 1.01) & X(f["c"] > f["sma50"]) & X(f["c"] > f["o"])
    return touch & X(f["c"] > f["sma200"]) & X(f["sma50"] > f["sma200"]), f["l"] - 0.5 * f["atr"]


def s_rsi2(f): return X(f["rsi2"] < 10) & X(f["c"] > f["sma200"]), f["c"] - 2.5 * f["atr"]


def s_3down(f):
    d3 = X(f["c"] < shift(f["c"])) & X(shift(f["c"]) < shift(f["c"], 2)) & X(shift(f["c"], 2) < shift(f["c"], 3))
    return d3 & f["uptrend"], f["c"] - 2.5 * f["atr"]


def s_bb_low(f): return X(f["c"] < f["bbl"]) & X(f["c"] > f["sma200"]), f["c"] - 2.5 * f["atr"]


def s_squeeze(f):
    tight = X(shift(f["bbw"]) <= shift(f["bbw_min"]) * 1.1)
    return tight & X(f["c"] > f["bbu"]) & X(f["c"] > f["sma200"]), f["sma20"] - 0.5 * f["atr"]


def s_nr7(f):
    was = shift(f["nr7"].astype(float), 1, 0) > 0
    return was & X(f["c"] > shift(f["h"])) & f["uptrend"], shift(f["l"]) - 0.3 * f["atr"]


def s_inside(f):
    was = shift(f["inside"].astype(float), 1, 0) > 0
    return was & X(f["c"] > shift(f["h"], 2)) & f["uptrend"], shift(f["l"]) - 0.3 * f["atr"]


def s_flag(f):
    pole = (shift(f["c"], 5) / shift(f["c"], 15) - 1) * 100
    fh = shift(pd.Series(f["h"]).rolling(5).max().values)
    fl = shift(pd.Series(f["l"]).rolling(5).min().values)
    ok = X(pole > 12) & X((fh - fl) < 2.0 * f["atr"]) & X(f["c"] > fh)
    return ok & X(f["c"] > f["sma50"]), fl - 0.3 * f["atr"]


def s_ema_cross(f):
    x = X(f["ema20"] > f["sma50"]) & X(shift(f["ema20"]) <= shift(f["sma50"]))
    return x & X(f["c"] > f["sma200"]), f["c"] - 2.5 * f["atr"]


def s_golden(f):
    return X(f["sma50"] > f["sma200"]) & X(shift(f["sma50"]) <= shift(f["sma200"])), f["c"] - 3 * f["atr"]


def s_macd(f):
    x = X(f["macd"] > f["macds"]) & X(shift(f["macd"]) <= shift(f["macds"])) & X(f["macd"] > 0)
    return x & f["uptrend"], f["c"] - 2.5 * f["atr"]


def s_supertrend(f): return (f["st"] > 0) & (shift(f["st"]) < 0) & X(f["c"] > f["sma200"]), f["stl"]


def s_adx(f):
    strong = X(f["adx"] > 25) & X(f["pdi"] > f["mdi"])
    dip = X(f["c"] > f["ema10"]) & X(shift(f["c"]) <= shift(f["ema10"]))
    return strong & dip & f["uptrend"], f["ll10"] - 0.3 * f["atr"]


def s_engulf(f):
    return f["bull_engulf"] & X(f["l"] <= f["ema20"] * 1.01) & f["uptrend"], np.fmin(f["l"], shift(f["l"])) - 0.3 * f["atr"]


def s_hammer(f):
    near = X(f["l"] <= f["sma50"] * 1.01) | X(f["l"] <= f["ema20"])
    return f["hammer"] & near & f["uptrend"], f["l"] - 0.3 * f["atr"]


def s_pocket(f):
    v, c = f["v"], f["c"]
    down_v = np.where(c < shift(c), v, 0)
    mx = shift(pd.Series(down_v).rolling(10).max().values)
    return X(c > shift(c)) & X(v > mx) & X(c > f["ema10"]) & f["uptrend"] & X(f["l"] <= f["sma50"] * 1.05), f["c"] - 2 * f["atr"]


def s_gap_go(f):
    return X(f["gap"] > 3) & X(f["v"] > 2.5 * f["vavg"]) & X(f["c"] > f["o"]) & X(f["c"] > f["sma50"]), f["l"] - 0.3 * f["atr"]


def s_vcp(f):
    r10 = shift(pd.Series(f["h"]).rolling(10).max().values) - shift(pd.Series(f["l"]).rolling(10).min().values)
    hh10 = shift(pd.Series(f["h"]).rolling(10).max().values)
    return X(r10 < 1.8 * f["atr"] * 2) & X(f["c"] >= 0.92 * f["hh252"]) & X(f["c"] > hh10) & f["uptrend"] & X(f["v"] > 1.3 * f["vavg"]), \
        shift(pd.Series(f["l"]).rolling(10).min().values) - 0.3 * f["atr"]


def s_rs_leader(f):
    dip = X(f["c"] > f["ema10"]) & X(shift(f["c"]) <= shift(f["ema10"]))
    return dip & X(f["rs63"] > 15) & f["uptrend"], f["ll10"] - 0.3 * f["atr"]


STRATS = {
    "20-day breakout": (s_breakout20, "trend"), "55-day breakout (Turtle)": (s_breakout55, "trend"), "52-week high + volume": (s_52wk, "trend"),
    "Pullback to 20 EMA": (s_pullback20, "trend"), "Pullback to 50 SMA": (s_pullback50, "trend"), "RSI(2) dip": (s_rsi2, "mr"),
    "3 down days in uptrend": (s_3down, "mr"), "Close under lower Bollinger": (s_bb_low, "mr"), "Volatility squeeze break": (s_squeeze, "trend"),
    "NR7 breakout": (s_nr7, "trend"), "Inside-day breakout": (s_inside, "trend"), "Bull flag": (s_flag, "trend"),
    "EMA20/SMA50 cross": (s_ema_cross, "trend"), "Golden cross": (s_golden, "trend"), "MACD cross > 0": (s_macd, "trend"),
    "Supertrend flip": (s_supertrend, "trend"), "ADX trend dip-buy": (s_adx, "trend"), "Bullish engulfing @EMA": (s_engulf, "trend"),
    "Hammer @MA": (s_hammer, "trend"), "Pocket pivot": (s_pocket, "trend"), "Earnings-style gap & go": (s_gap_go, "trend"),
    "VCP tightening break": (s_vcp, "trend"), "RS leader dip-buy": (s_rs_leader, "trend"),
}
EXITS = ["trail3", "ema20", "rr2_20", "rr3_40", "time5", "time10", "mr5"]
EXIT_NAMES = {"trail3": "3-ATR trailing stop", "ema20": "Close below 20 EMA", "rr2_20": "2R target, 20 days", "rr3_40": "3R target, 40 days",
              "time5": "5 days", "time10": "10 days", "mr5": "Close above 5-day average"}


def follow(f, ie, stop, mode):
    """Long from day ie's open. Returns (exit day, exit price). Market Lab's rules, unchanged."""
    o, h, l, c, atr = f["o"], f["h"], f["l"], f["c"], f["atr"]
    e = o[ie]
    r = e - stop
    n = f["n"]
    tgt = {"rr2_20": e + 2 * r, "rr3_40": e + 3 * r}.get(mode)
    maxd = {"rr2_20": 20, "rr3_40": 40, "time5": 5, "time10": 10, "mr5": 10, "trail3": 120, "ema20": 120}[mode]
    st, peak = stop, e
    for j in range(ie, min(n, ie + maxd)):
        if j > ie and o[j] <= st:
            return j, o[j]
        if l[j] <= st:
            return j, st
        if tgt is not None and h[j] >= tgt:
            return j, max(tgt, o[j]) if j > ie else tgt
        if mode == "mr5" and c[j] > f["sma5"][j]:
            return j, c[j]
        if mode == "ema20" and c[j] < f["ema20"][j] and j > ie:
            return j, c[j]
        if mode == "trail3":
            peak = max(peak, c[j])
            if peak >= e + r:
                st = max(st, e)
            st = max(st, peak - 3 * atr[j])
    j = min(n - 1, ie + maxd - 1)
    return j, c[j]


COLS = ["side", "sym", "strat", "exit", "d_in", "d_out", "days", "entry", "exit_px", "stop", "gross", "net", "R", "risk",
        "rolls", "mkt_ok", "rs63", "ref"]           # ref: the (adjusted) futures close on the entry day, to place the trade on a cash chart


def run_symbol(sym, d, nifty, nifty_inv, cost, start=START):
    """Every trade of every rule and exit, both sides, on one stock's continuous futures series."""
    if d is None or len(d) < start + 40:
        return []
    d = d[d["volume"] > 0]
    d = d[~d.index.duplicated(keep="last")]
    rolls = d["roll"].values.astype(bool) if "roll" in d else np.zeros(len(d), bool)
    closes = d["close"].values
    rows = []
    for side in ("long", "short"):
        ser = d if side == "long" else invert(d)
        f = features(ser, nifty if side == "long" else nifty_inv)
        bad = np.abs(np.nan_to_num(f["chg"])) > 35                    # a bad print the adjustment missed
        if "bad_roll" in d:                                           # contracts that would not join up (fut_daily)
            bad = bad | d["bad_roll"].values.astype(bool)
        for name, (fn, kind) in STRATS.items():
            sig, stop = fn(f)
            sig = np.asarray(sig, bool)
            sig[:start] = False
            for mode in EXITS:
                if kind == "trend" and mode == "mr5":
                    continue
                busy = -1
                for i in np.nonzero(sig)[0]:
                    ie = i + 1
                    if ie >= f["n"] - 1 or ie <= busy or not np.isfinite(stop[i]):
                        continue
                    e = f["o"][ie]
                    r = e - stop[i]
                    if r <= 0 or r / e > 0.25 or bad[max(0, i - 5):ie + 1].any():
                        continue
                    j, px = follow(f, ie, stop[i], mode)
                    if bad[ie:j + 1].any():
                        continue
                    busy = j
                    if side == "long":
                        E, P, S = e, px, stop[i]
                        g = (P - E) / E
                    else:                                             # back to real prices: entry 1/e, stop 1/stop above
                        E, P, S = 1 / e, 1 / px, 1 / stop[i]
                        g = (E - P) / E
                    risk = abs(S - E) / E
                    nroll = int(rolls[ie + 1:j + 1].sum())            # rolls held through cost one more round trip each
                    net = g - cost * (1 + nroll)
                    rows.append((side, sym, name, mode, str(f["date"][ie]), str(f["date"][j]), j - ie + 1, round(E, 2), round(P, 2),
                                 round(S, 2), round(g * 100, 3), round(net * 100, 3), round(net / risk, 3), round(risk * 100, 2),
                                 nroll, bool(f["mkt_up"][i]), float(f["rs63"][i]) if np.isfinite(f["rs63"][i]) else None,
                                 round(float(closes[ie]), 2)))
    return rows


def run_all(cont, cost=None, symbols=None):
    """All trades, as a DataFrame(COLS), from fut_daily.continuous()."""
    cost = cost_frac() if cost is None else cost
    ser = series_from(cont)
    if "NIFTY" not in ser:
        raise RuntimeError("no NIFTY futures in the continuous series (fut_daily keeps index futures for this)")
    nf = nifty_table(ser["NIFTY"])
    nfi = nifty_table(invert(ser["NIFTY"]))
    out = []
    for sym in sorted(symbols or ser):
        if sym in INDEX_SYMS:
            continue
        out.extend(run_symbol(sym, ser[sym], nf, nfi, cost))
    return pd.DataFrame(out, columns=COLS)


# ----------------------------------------------------------------------------- reporting
def _stats(t):
    n = len(t)
    if not n:
        return {"n": 0}
    R, net = t["R"].values, t["net"].values
    win = float((net > 0).mean() * 100)
    gains, losses = net[net > 0].sum(), -net[net < 0].sum()
    sd = float(R.std(ddof=1)) if n > 1 else 0.0
    half = 1.645 * sd / np.sqrt(n) if n > 1 else None
    return {"n": int(n), "win": round(win, 1), "avg_net": round(float(net.mean()), 3), "avg_R": round(float(R.mean()), 3),
            "pf": round(float(gains / losses), 2) if losses > 0 else None, "days": round(float(t["days"].mean()), 1),
            "ci90": [round(float(R.mean() - half), 3), round(float(R.mean() + half), 3)] if half is not None else None}


def summary(trades, is_share=IS_SHARE):
    """Per side, rule and exit: in-sample (first is_share of the signal dates), out-of-sample and all."""
    if trades.empty:
        return {"split": None, "rules": []}
    dates = sorted(trades["d_in"].unique())
    split = dates[int(len(dates) * is_share)]
    rows = []
    for (side, strat, ex), t in trades.groupby(["side", "strat", "exit"]):
        ins, oos = t[t["d_in"] < split], t[t["d_in"] >= split]
        a, i, o = _stats(t), _stats(ins), _stats(oos)
        enough = a["n"] >= MIN_TRADES and o["n"] >= MIN_OOS
        rows.append({"side": side, "strat": strat, "exit": ex, "exit_name": EXIT_NAMES[ex], "all": a, "is": i, "oos": o,
                     "status": "ok" if enough else "not enough data",
                     "holds_up": bool(enough and i.get("avg_R", 0) > 0 and o.get("avg_R", 0) > 0)})
    rows.sort(key=lambda r: (r["status"] != "ok", -(r["oos"].get("avg_R") or -9)))
    return {"split": split, "first": dates[0], "last": dates[-1], "trades": int(len(trades)), "rules": rows,
            "min_trades": MIN_TRADES, "min_oos": MIN_OOS}


def radar(cont, symbols=None):
    """Rules whose signal fired on the LAST session: [{sym, side, strat, close, stop, risk_pct}]."""
    ser = series_from(cont)
    nf, nfi = nifty_table(ser["NIFTY"]), nifty_table(invert(ser["NIFTY"]))
    out = []
    for sym in sorted(symbols or ser):
        d = ser[sym]
        if sym in INDEX_SYMS or len(d) < START:
            continue
        for side in ("long", "short"):
            f = features(d if side == "long" else invert(d), nf if side == "long" else nfi)
            for name, (fn, _) in STRATS.items():
                sig, stop = fn(f)
                if not np.asarray(sig, bool)[-1] or not np.isfinite(stop[-1]):
                    continue
                c = f["c"][-1]
                C, S = (c, stop[-1]) if side == "long" else (1 / c, 1 / stop[-1])
                risk = abs(S - C) / C * 100
                if 0 < risk <= 25:
                    out.append({"sym": sym, "side": side, "strat": name, "date": str(f["date"][-1]), "close": round(C, 2),
                                "stop": round(S, 2), "risk_pct": round(risk, 2)})
    return out


if __name__ == "__main__":
    import fut_daily as FD
    t0 = time.time()
    cont = FD.continuous()
    tr = run_all(cont)
    sm = summary(tr)
    ok = [r for r in sm["rules"] if r["status"] == "ok"]
    print(f"{len(tr)} trades, {tr['sym'].nunique()} stocks, {sm['first']} .. {sm['last']} (split {sm['split']}), "
          f"{len(ok)} of {len(sm['rules'])} rule/exit pairs with enough trades, {time.time() - t0:.0f}s")
    for r in ok[:15]:
        print(f"  {r['side']:5s} {r['strat']:28s} {r['exit_name']:24s} OOS n={r['oos']['n']:4d} avgR={r['oos']['avg_R']:+.2f} "
              f"win={r['oos']['win']:4.1f}%  IS avgR={r['is'].get('avg_R', 0):+.2f}  {'holds up' if r['holds_up'] else ''}")
    if "--out" in sys.argv:
        p = sys.argv[sys.argv.index("--out") + 1]
        with open(p, "w") as f:
            json.dump({"summary": sm, "radar": radar(cont), "trades": tr.to_dict("records")}, f, default=str)
