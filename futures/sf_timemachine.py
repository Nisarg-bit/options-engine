"""Time Machine for the stock-futures desk: the honest odds of one intraday
setup before the agents enter it. Standard library only.

Ported from the trader-timemachine skill (github.com/Jakeschincariol/day-trader-skill,
MIT, Jake Schincariol) and moved from New York to NSE hours and to this
desk's own intraday rule (config profiles.intraday):

    session        09:15 to 15:30 IST, 75 five-minute bars (slot 0 = 09:15)
    opening range  the first 15 minutes, bars 09:15, 09:20, 09:25
    entry          the close of the first bar after the range to close beyond it
    stop           the far edge of the opening range (long: its low; short: its high)
    stop cap       a stop further than hard_max_stop_pct (2.5 %) from the entry is
                   rejected, as the agents reject it
    target         entry +/- 2R
    profit lock    (25 Nov 2026, as the desk) once the best price reaches +1R the stop
                   moves to entry plus costs (about 0.035 % round trip); from +1.5R it
                   trails 1R behind the best price. A bar's high/low moves the lock for
                   LATER bars only. An exit at a locked stop is outcome "lock", not "stop".
    time exit      15:15: the bar that starts 15:10 is the last one

Two answers for every candidate:

1. Replays (Monte Carlo). For every bar slot of the day, each past full
   session's bar is kept as ratios to the previous close (open, high, low,
   close) / prev close. One replay starts at the entry and walks the rest of
   the session to 15:15; for bar i it picks slot j = i + randint(-2, 2), kept
   in 1..74, then one past bar from that slot, scaled to the current price.
   The stop is checked before the target in every bar, so a bar that touches
   both counts as the stop (the desk's bar_ambiguity = stop_first). 10,000
   replays, seed 19: same bars, same seed, same numbers on any machine.
2. History. The same rule run on every past full session in the data, with
   the session VWAP filter (long: close above VWAP; short: below) the screen
   uses. The NIFTY-relative and turnover checks are NOT applied here: this
   asks how the price pattern behaved, not whether the screen would have
   picked the stock.

The verdict compares the target's share of the replays that hit a side,
target / (target + stop), with the share that breaks even at the target's R,
1 / (1 + R): 33 % at 2R. Under 5 points away: close to break-even; 5 to 15:
leans; 15 or more: strongly.

A simulation built from the stock's own recent bars is not a prediction:
results, news, a ban-period entry or a halt can do what those sessions never
did. Research and paper trading only; nothing here places an order.

    python futures/sf_timemachine.py demo --out firebase/next/timemachine.json
    python futures/sf_timemachine.py demo --symbols RELIANCE,TCS --json
"""
import argparse
import json
import random
import statistics
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30))     # India has no daylight time
OPEN_MIN = 9 * 60 + 15
CLOSE_MIN = 15 * 60 + 30
SESSION_BARS = (CLOSE_MIN - OPEN_MIN) // 5         # 75
MIN_SESSIONS = 20
BAND_Q = (0.05, 0.25, 0.5, 0.75, 0.95)
BAND_PATHS = 2000
COIN_FLIP = 0.05
STRONG = 0.15
MANY_NEITHER = 0.40

DEFAULT_RULE = {"or_minutes": 15, "target_r": 2.0, "hard_max_stop_pct": 2.5,
                "time_exit": "15:15", "vwap": True,
                "profit_lock": {"breakeven_at_r": 1.0, "lock_at_r": 1.5, "trail_r": 1.0}, "cost_pct": 0.035}

# Liquid F&O stocks for the local demo scan (Yahoo symbols are these + ".NS").
DEMO_SYMBOLS = ("RELIANCE", "HDFCBANK", "ICICIBANK", "INFY", "TCS", "SBIN", "BHARTIARTL",
                "LT", "AXISBANK", "KOTAKBANK", "ITC", "MARUTI", "TATASTEEL", "SUNPHARMA",
                "BAJFINANCE", "M&M", "HINDALCO", "TITAN", "ADANIENT", "WIPRO")


class TMError(Exception):
    pass


# ---------------------------------------------------------------- clock

def hhmm(minutes):
    return "%02d:%02d" % divmod(minutes, 60)


def parse_hhmm(s):
    h, m = str(s).split(":")
    return int(h) * 60 + int(m)


def bar_start(slot):
    return hhmm(OPEN_MIN + 5 * slot)


def bar_end(slot):
    return hhmm(OPEN_MIN + 5 * (slot + 1))


def last_slot(time_exit):
    """The index of the last bar that closes at or before the time exit."""
    m = parse_hhmm(time_exit)
    if (m - OPEN_MIN) % 5 or not OPEN_MIN < m <= CLOSE_MIN:
        raise TMError("the time exit %s must be on the 5-minute grid inside the session" % time_exit)
    return (m - OPEN_MIN) // 5 - 1


# ---------------------------------------------------------------- bars and sessions

def sessions_from_bars(bars):
    """[{'ts': datetime (bar start, any tz), o, h, l, c, v}] -> {date_iso: {slot: bar}}.
    Bars off the 5-minute grid or outside 09:15-15:30 IST are dropped."""
    days = {}
    for b in bars:
        t = b["ts"].astimezone(IST)
        m = t.hour * 60 + t.minute - OPEN_MIN
        if m < 0 or m % 5 or m // 5 >= SESSION_BARS:
            continue
        if not all(isinstance(b.get(k), (int, float)) and b[k] > 0 for k in ("o", "h", "l", "c")):
            continue
        days.setdefault(t.date().isoformat(), {})[m // 5] = {
            "o": float(b["o"]), "h": float(b["h"]), "l": float(b["l"]), "c": float(b["c"]),
            "v": float(b.get("v") or 0)}
    return days


MAX_FILL = 2


def full_sessions(days, before, need=SESSION_BARS, max_fill=MAX_FILL):
    """Sessions complete from 09:15 through bar need-1, strictly before `before`,
    oldest first, and the short ones left out (special sessions, gaps). Up to
    max_fill missing bars after the first are filled with a flat bar at the
    previous close (no trade in that 5 minutes); each kept session reports how
    many it needed."""
    full, short = [], []
    for d in sorted(days):
        if d >= before:
            continue
        s = days[d]
        missing = [i for i in range(need) if i not in s]
        if 0 in missing or len(missing) > max_fill:
            short.append({"date": d, "bars": sum(1 for i in range(need) if i in s)})
            continue
        D = []
        for i in range(need):
            if i in s:
                D.append(s[i])
            else:
                pc = D[-1]["c"]
                D.append({"o": pc, "h": pc, "l": pc, "c": pc, "v": 0.0, "filled": True})
        full.append((d, D))
    return full, short


def opening_range(D, n):
    rows = [D[i] for i in range(n)]
    return max(b["h"] for b in rows), min(b["l"] for b in rows)


def session_vwap(D, upto):
    """VWAP through bar `upto` from 5-minute typical price x volume (an
    approximation of the collector's 1-minute traded-value VWAP). None without volume."""
    pv = vol = 0.0
    for i in range(upto + 1):
        if i not in D:
            return None
        b = D[i]
        pv += (b["h"] + b["l"] + b["c"]) / 3.0 * b["v"]
        vol += b["v"]
    return pv / vol if vol > 0 else None


def find_breakout(D, rule, last):
    """The first bar after the opening range whose close is beyond it (and on the
    right side of VWAP when the rule asks). -> (slot, side, oh, ol) or None."""
    n = rule["or_minutes"] // 5
    if not all(i in D for i in range(n)):
        return None
    oh, ol = opening_range(D, n)
    if oh <= ol:
        return None
    for i in range(n, last + 1):
        if i not in D:
            return None
        c = D[i]["c"]
        side = "LONG" if c > oh else "SHORT" if c < ol else None
        if side is None:
            continue
        if rule.get("vwap"):
            vw = session_vwap(D, i)
            if vw is not None and ((side == "LONG" and c <= vw) or (side == "SHORT" and c >= vw)):
                continue
        return i, side, oh, ol
    return None


def plan_levels(side, entry, oh, ol, rule):
    """(stop, target, risk_pct) for the desk's rule, or None when the stop is beyond the cap."""
    long = side == "LONG"
    stop = ol if long else oh
    risk = (entry - stop) if long else (stop - entry)
    if risk <= 0:
        return None
    risk_pct = 100.0 * risk / entry
    if risk_pct > rule["hard_max_stop_pct"]:
        return None
    target = entry + rule["target_r"] * risk if long else entry - rule["target_r"] * risk
    return round(stop, 2), round(target, 2), round(risk_pct, 3)


# ---------------------------------------------------------------- the simulation

def lock_level(long, entry, risk, best, pl, cost_pct):
    """The stop the profit lock implies for the best price so far, or None below breakeven_at_r."""
    if not pl or risk <= 0:
        return None
    g = ((best - entry) if long else (entry - best)) / risk
    if g < pl["breakeven_at_r"]:
        return None
    be = entry * (1 + cost_pct / 100) if long else entry * (1 - cost_pct / 100)
    if g >= pl["lock_at_r"]:
        tr = best - pl["trail_r"] * risk if long else best + pl["trail_r"] * risk
        return max(be, tr) if long else min(be, tr)
    return be


def walk_bar(long, o, h, l, st):
    """Advance one position through one bar. st = {entry, risk, stop, stop0, target, best, pl, cost}.
    Stop first (the desk's bar_ambiguity = stop_first), then target; otherwise the bar's
    best price may raise the lock for the next bar. Returns None or (outcome, exit_price)."""
    stop, target = st["stop"], st["target"]
    if (l <= stop) if long else (h >= stop):
        if stop != st["stop0"]:                       # a locked stop: exit there, or at the open on a gap through it
            px = min(stop, o) if long else max(stop, o)
            return "lock", px
        return "stop", stop
    if (h >= target) if long else (l <= target):
        return "target", target
    if st["pl"]:
        st["best"] = max(st["best"], h) if long else min(st["best"], l)
        new = lock_level(long, st["entry"], st["risk"], st["best"], st["pl"], st["cost"])
        if new is not None and ((new > stop) if long else (new < stop)):
            st["stop"] = new
    return None


def new_state(entry, stop, target, rule):
    risk = abs(entry - stop)
    return {"entry": entry, "risk": risk, "stop": stop, "stop0": stop, "target": target, "best": entry,
            "pl": (rule or {}).get("profit_lock"), "cost": (rule or {}).get("cost_pct", 0.0)}


def r_of(long, entry, risk, px):
    return ((px - entry) if long else (entry - px)) / risk

def build_pool(sessions):
    n = len(sessions[0][1])
    pool = [[] for _ in range(n)]
    for _, D in sessions:
        for i in range(1, n):
            pc = D[i - 1]["c"]
            pool[i].append((D[i]["o"] / pc, D[i]["h"] / pc, D[i]["l"] / pc, D[i]["c"] / pc))
    return pool


def pct(a, q):
    return a[min(len(a) - 1, int(q * len(a)))]


def simulate(pool, entry, stop, target, k, last, side="LONG", replays=10000, seed=19, window=2, rule=None):
    """Monte Carlo replays of bars k+1..last from the entry at bar k's close."""
    long = side == "LONG"
    risk = (entry - stop) if long else (stop - entry)
    r_target = round(((target - entry) if long else (entry - target)) / risk, 4)
    top = len(pool) - 1

    def slot(rng, i):
        return i if window == 0 else min(top, max(1, i + rng.randint(-window, window)))

    rng = random.Random(seed)
    choice = rng.choice
    outcomes, closes, hit_at, lock_R = [], [], [], []
    for _ in range(replays):
        p, outcome, when, xp = entry, None, None, None
        st = new_state(entry, stop, target, rule)
        for i in range(k + 1, last + 1):
            o, h, l, c = choice(pool[slot(rng, i)])
            if outcome is None:
                hit = walk_bar(long, p * o, p * h, p * l, st)
                if hit:
                    outcome, xp = hit
                    when = i
            p = p * c
        outcomes.append(outcome or "close")
        closes.append(p)
        hit_at.append(when)
        lock_R.append(r_of(long, entry, risk, xp) if outcome == "lock" else None)
    cnt = {x: outcomes.count(x) for x in ("target", "stop", "lock", "close")}
    Rs = [r_target if o == "target" else -1.0 if o == "stop" else lr if o == "lock" else r_of(long, entry, risk, p)
          for o, p, lr in zip(outcomes, closes, lock_R)]
    green = sum(1 for o, R in zip(outcomes, Rs) if o == "target" or (o in ("close", "lock") and R > 0))
    locks = [x for x in lock_R if x is not None]
    tgt_bars = sorted(w - k for o, w in zip(outcomes, hit_at) if o == "target")
    srt = sorted(closes)

    rng = random.Random(seed)
    choice = rng.choice
    allp = []
    for _ in range(min(BAND_PATHS, replays)):
        p, path = entry, [entry]
        for i in range(k + 1, last + 1):
            p = p * choice(pool[slot(rng, i)])[3]
            path.append(p)
        allp.append(path)
    bands = []
    for j in range(last - k + 1):
        col = sorted(pp[j] for pp in allp)
        bands.append([round(pct(col, q), 2) for q in BAND_Q])
    return {
        "replays": replays, "seed": seed, "window": window, "bars_left": last - k,
        "p_target": round(cnt["target"] / replays, 4), "p_stop": round(cnt["stop"] / replays, 4),
        "p_neither": round(cnt["close"] / replays, 4), "p_green": round(green / replays, 4),
        "p_lock": round(cnt["lock"] / replays, 4), "lock_avg_R": round(statistics.mean(locks), 3) if locks else None,
        "profit_lock": (rule or {}).get("profit_lock"),
        "avg_R": round(statistics.mean(Rs), 3), "r_at_target": r_target,
        "median_exit": round(pct(srt, 0.5), 2), "p5_exit": round(pct(srt, 0.05), 2),
        "p95_exit": round(pct(srt, 0.95), 2),
        "median_minutes_to_target": 5 * tgt_bars[len(tgt_bars) // 2] if tgt_bars else None,
        "band_q": list(BAND_Q), "band_times": [bar_end(i) for i in range(k, last + 1)], "bands": bands,
    }


def history_replay(sessions, rule, last):
    """The rule on every past full session: breakout, stop-first, then target, else 15:15."""
    trades, capped = [], 0
    for d, D in sessions:
        Dm = dict(enumerate(D))
        hit = find_breakout(Dm, rule, last)
        if hit is None:
            continue
        kk, side, oh, ol = hit
        long = side == "LONG"
        e = round(D[kk]["c"], 2)
        lv = plan_levels(side, e, oh, ol, rule)
        if lv is None:
            capped += 1
            continue
        s, t, _ = lv
        risk = (e - s) if long else (s - e)
        oc, xp, st = None, None, new_state(e, s, t, rule)
        for b in D[kk + 1:last + 1]:
            hit = walk_bar(long, b["o"], b["h"], b["l"], st)
            if hit:
                oc, xp = hit
                break
        cl = D[last]["c"]
        R = rule["target_r"] if oc == "target" else -1.0 if oc == "stop" else \
            r_of(long, e, risk, xp) if oc == "lock" else r_of(long, e, risk, cl)
        trades.append({"date": d, "time": bar_end(kk), "side": side, "entry": e, "stop": s, "target": t,
                       "outcome": oc or "time_exit", "R": round(R, 2)})
    return {
        "sessions": len(sessions), "triggered": len(trades), "stop_cap_rejected": capped,
        "target": sum(1 for x in trades if x["outcome"] == "target"),
        "stop": sum(1 for x in trades if x["outcome"] == "stop"),
        "lock": sum(1 for x in trades if x["outcome"] == "lock"),
        "time_exit": sum(1 for x in trades if x["outcome"] == "time_exit"),
        "avg_R": round(statistics.mean(x["R"] for x in trades), 3) if trades else None,
        "trades": trades[-12:],
    }


# ---------------------------------------------------------------- verdict

def lean(mc):
    pt, ps = mc["p_target"], mc["p_stop"]
    if pt + ps <= 0:
        return None
    r = mc.get("r_at_target") or 1.0
    share, even = pt / (pt + ps), 1.0 / (1.0 + r)
    return share - even, share, even


def verdict(mc, time_exit="15:15"):
    lv = lean(mc)
    if lv is None:
        return {"tone": "flat", "head": "Neither side reached",
                "line": "No replay reached the target or the stop by %s: the price then decides every one." % time_exit}
    d, share, even = lv
    if mc["p_neither"] >= 0.8:
        return {"tone": "flat", "head": "Usually still open at %s" % time_exit,
                "line": ("%.0f%% of replays reached neither the stop nor the target, so the %s price "
                         "decides most outcomes: the 2R target is far for this stock's usual day."
                         % (100 * mc["p_neither"], time_exit)),
                "notes": ["Of the replays that did reach a side, %.0f%% hit the target first "
                          "(%.0f%% needed to break even at %gR)." % (100 * share, 100 * even,
                                                                      round(mc.get("r_at_target") or 1, 2))]
                         + (["%.0f%% were closed by the profit lock (average %+.2fR)." % (100 * mc["p_lock"], mc.get("lock_avg_R") or 0)]
                            if mc.get("p_lock") else [])}
    if abs(d) < COIN_FLIP:
        tone, head = "flat", "Close to break-even"
    elif abs(d) < STRONG:
        tone, head = ("up", "Leans toward the target") if d > 0 else ("down", "Leans toward the stop")
    else:
        tone, head = ("up", "Strongly toward the target") if d > 0 else ("down", "Strongly toward the stop")
    r = mc.get("r_at_target") or 1.0
    line = ("At %gR the target has to come first in %.0f%% of the replays that reach a side to break even; "
            "it did in %.0f%%." % (round(r, 2), 100 * even, 100 * share))
    notes = []
    if mc.get("p_lock"):
        notes.append("%.0f%% of replays were closed by the profit lock after reaching +1R (average %+.2fR), "
                     "so they are neither a loss nor a full target." % (100 * mc["p_lock"], mc.get("lock_avg_R") or 0))
    if mc["p_neither"] > MANY_NEITHER:
        notes.append("%.0f%% of replays hit neither by %s, so the 15:15 price decides those."
                     % (100 * mc["p_neither"], time_exit))
    if abs(d) >= COIN_FLIP and mc["avg_R"] and (mc["avg_R"] > 0) != (d > 0):
        notes.append("Average R is %+.2f all the same: the replays that hit neither pull it the other way."
                     % mc["avg_R"])
    return {"tone": tone, "head": head, "line": line, "notes": notes}


# ---------------------------------------------------------------- one candidate

def actual_outcome(D, side, entry, stop, target, k, last, rule=None):
    """What the plan day really did after the entry, with the same stop-first rule.
    'in_progress' when the data stops before the time exit and nothing was hit."""
    long = side == "LONG"
    risk = (entry - stop) if long else (stop - entry)
    seen, st = None, new_state(entry, stop, target, rule)
    for i in range(k + 1, last + 1):
        if i not in D:
            continue
        b, seen = D[i], i
        hit = walk_bar(long, b["o"], b["h"], b["l"], st)
        if hit and hit[0] == "stop":
            return {"outcome": "stop", "time": bar_end(i), "R": -1.0}
        if hit and hit[0] == "lock":
            return {"outcome": "lock", "time": bar_end(i), "price": round(hit[1], 2), "R": round(r_of(long, entry, risk, hit[1]), 2)}
        if hit:
            return {"outcome": "target", "time": bar_end(i), "R": round(((target - entry) if long else (entry - target)) / risk, 2)}
    if seen is None or max(D) < last:
        return {"outcome": "in_progress", "time": bar_end(seen) if seen is not None else None, "R": None}
    cl = D[seen]["c"]
    return {"outcome": "time_exit", "time": bar_end(last), "price": round(cl, 2),
            "R": round(((cl - entry) if long else (entry - cl)) / risk, 2)}


def time_machine(days, symbol, date, rule=None, replays=10000, seed=19, window=2, side=None, entry_slot=None,
                 entry=None, or_levels=None):
    """Bars for one symbol (sessions_from_bars output) + the plan day -> the candidate's document.
    With side/entry_slot unset, the breakout is found on the plan day with the desk's rule.
    An agent candidate passes side, entry_slot (the last 5-minute bar before the replay
    starts), its own entry price and its own opening range (or_levels = (high, low)), so
    the replay tests exactly the levels the agents would trade."""
    rule = dict(DEFAULT_RULE, **(rule or {}))
    last = last_slot(rule["time_exit"])
    D = days.get(date) or {}
    if entry_slot is None:
        hit = find_breakout(D, rule, last)
        if hit is None:
            raise TMError("%s had no opening-range breakout on %s before %s" % (symbol, date, rule["time_exit"]))
        k, side, oh, ol = hit
    else:
        k = entry_slot
        if entry is None and k not in D:
            raise TMError("no %s bar for %s on %s" % (bar_start(k), symbol, date))
        if or_levels:
            oh, ol = float(or_levels[0]), float(or_levels[1])
        elif all(i in D for i in range(rule["or_minutes"] // 5)):
            oh, ol = opening_range(D, rule["or_minutes"] // 5)
        else:
            raise TMError("no opening range for %s on %s" % (symbol, date))
    if k >= last:
        raise TMError("the %s entry leaves nothing to replay before %s" % (bar_end(k), rule["time_exit"]))
    entry = round(float(entry) if entry is not None else D[k]["c"], 2)
    lv = plan_levels(side, entry, oh, ol, rule)
    if lv is None:
        raise TMError("%s %s: the stop at the range edge is more than %.1f%% away, so the desk would reject it"
                      % (symbol, side.lower(), rule["hard_max_stop_pct"]))
    stop, target, risk_pct = lv
    sessions, short = full_sessions(days, date, need=last + 1)
    if len(sessions) < MIN_SESSIONS:
        raise TMError("only %d full sessions of %s before %s; the time machine needs %d"
                      % (len(sessions), symbol, date, MIN_SESSIONS))
    mc = simulate(build_pool(sessions), entry, stop, target, k, last, side, replays, seed, window, rule)
    mc.update(pool_sessions=len(sessions), pool_from=sessions[0][0], pool_to=sessions[-1][0],
              time_exit=rule["time_exit"])
    after, p = [], entry
    for i in range(k + 1, last + 1):
        p = D[i]["c"] if i in D else p          # a missing bar keeps the last close, so the chart stays aligned
        after.append(p)
    return {
        "symbol": symbol, "date": date, "side": side, "entry_time": bar_end(k),
        "opening_range": {"high": round(oh, 2), "low": round(ol, 2)},
        "entry": entry, "stop": stop, "target": target, "risk_pct": risk_pct,
        "actual_after_entry": [round(x, 2) for x in after],
        "actual": actual_outcome(D, side, entry, stop, target, k, last, rule),
        "mc": mc, "history": history_replay(sessions, rule, last),
        "verdict": verdict(mc, rule["time_exit"]),
        "short_sessions_left_out": len(short),
        "bars_filled": sum(1 for _, S in sessions for b in S if b.get("filled")),
    }


# ---------------------------------------------------------------- local demo data: Yahoo NSE 5-minute bars

UA = "Mozilla/5.0 (compatible; options-engine-timemachine/1.0)"


def yahoo_bars(symbol, pause=0.6, ysym=None):
    """60 days of 5-minute bars for an NSE stock (or `ysym`, a Yahoo symbol such as
    ^NSEI) from Yahoo's free chart endpoint (unofficial, can lag or change). For the
    local preview only; the server uses Kite and the collector's own bars."""
    ysym = urllib.request.quote(ysym or symbol + ".NS")
    last_err = None
    for host in ("query2", "query1"):
        url = "https://%s.finance.yahoo.com/v8/finance/chart/%s?range=60d&interval=5m" % (host, ysym)
        try:
            time.sleep(pause)
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=25) as r:
                doc = json.loads(r.read().decode("utf-8"))
            break
        except (urllib.error.URLError, ValueError) as e:
            last_err = e
    else:
        raise TMError("could not read Yahoo for %s: %s" % (symbol, last_err))
    res = ((doc.get("chart") or {}).get("result") or [None])[0]
    if not res or not res.get("timestamp"):
        raise TMError("Yahoo returned no bars for %s" % symbol)
    q = res["indicators"]["quote"][0]
    out = []
    for i, ts in enumerate(res["timestamp"]):
        out.append({"ts": datetime.fromtimestamp(ts, tz=timezone.utc), "o": q["open"][i], "h": q["high"][i],
                    "l": q["low"][i], "c": q["close"][i], "v": q["volume"][i]})
    return out


def demo(symbols, replays=10000, seed=19, now=None, log=print):
    """Scan the demo stocks on the latest session that has a complete breakout bar
    and run the time machine on each breakout. -> the timemachine.json document."""
    now = (now or datetime.now(timezone.utc)).astimezone(IST)
    rule = dict(DEFAULT_RULE)
    last = last_slot(rule["time_exit"])
    per = {}
    for s in symbols:
        try:
            bars = yahoo_bars(s)
        except TMError as e:
            log("  skip %s: %s" % (s, e))
            continue
        # drop the bar still forming
        bars = [b for b in bars if b["ts"] + timedelta(minutes=5) <= now]
        per[s] = sessions_from_bars(bars)
        log("  %s: %d sessions" % (s, len(per[s])))
    if not per:
        raise TMError("no data for any demo stock")
    date = max(max(d) for d in per.values() if d)
    cands, skipped = [], []
    for s, days in per.items():
        try:
            cands.append(time_machine(days, s, date, rule, replays, seed))
        except TMError as e:
            skipped.append({"symbol": s, "reason": str(e)})
    cands.sort(key=lambda c: -(lean(c["mc"]) or (-9,))[0])
    return {
        "created_by": "sf_timemachine", "created_at": now.isoformat(timespec="seconds"),
        "source": "yahoo-5m-demo", "date": date, "rule": rule,
        "scanned": len(per), "candidates": cands, "skipped": skipped,
        "note": ("Local demo: a plain opening-range breakout scan of %d liquid F&O stocks on Yahoo's free "
                 "5-minute bars, not the agents' own candidates. Each card replays the rest of the session "
                 "%d times from the stock's own last sessions. A simulation, not a prediction." % (len(per), replays)),
    }


# ---------------------------------------------------------------- live: the agents' own candidates

def bars_1m_to_5m(rows):
    """RepoData 1-minute rows (ts iso, open, high, low, close, volume) -> 5-minute bars
    for sessions_from_bars. A 5-minute bar is built from whatever minutes are in it."""
    from sf_core import parse_ts
    out = {}
    for r in rows:
        t = parse_ts(r["ts"]).astimezone(IST)
        m = t.hour * 60 + t.minute - OPEN_MIN
        if m < 0:
            continue
        start = t.replace(minute=t.minute - m % 5, second=0, microsecond=0)
        b = out.get(start)
        if b is None:
            out[start] = {"ts": start, "o": r["open"], "h": r["high"], "l": r["low"], "c": r["close"],
                          "v": r.get("volume") or 0}
        else:
            b["h"], b["l"], b["c"] = max(b["h"], r["high"]), min(b["l"], r["low"]), r["close"]
            b["v"] += r.get("volume") or 0
    return [out[k] for k in sorted(out)]


def entry_slot_for(bar_ts):
    """The 5-minute slot the replay starts after: the agents enter at the close of the
    1-minute bar `bar_ts`; the replay walks the 5-minute bars that start after it
    (the rest of a part-done 5-minute bar is left out)."""
    from sf_core import parse_ts
    t = parse_ts(bar_ts).astimezone(IST)
    end = t.hour * 60 + t.minute + 1 - OPEN_MIN          # minutes after 09:15 at the entry
    return -(-end // 5) - 1


def stock_tokens(root, day):
    """{symbol: instrument_token} for the cash stocks in the latest instrument master."""
    import glob
    import os
    files = sorted(f for f in glob.glob(os.path.join(root, "data", "instruments", "*.json"))
                   if os.path.basename(f)[:10] <= day)
    if not files:
        return {}
    with open(files[-1]) as f:
        m = json.load(f)
    return {i["tradingsymbol"]: i["instrument_token"] for i in m.get("instruments", []) if i.get("kind") == "stock"}


def kite_history(kite, token, symbol, day, cache_dir, lookback_days=95):
    """Past 5-minute bars for one stock from Kite's historical API, cached on disk per
    symbol and refreshed at most once a day (past sessions never change). -> bar list."""
    import os
    os.makedirs(cache_dir, exist_ok=True)
    path = os.path.join(cache_dir, "%s.json" % node_key(symbol))
    try:
        with open(path) as f:
            c = json.load(f)
        if c.get("fetched_for") == day and c.get("token") == token:
            return [dict(b, ts=datetime.fromisoformat(b["ts"])) for b in c["bars"]]
    except (OSError, ValueError, KeyError):
        pass
    d = datetime.fromisoformat(day).date()
    rows = kite.historical_data(token, d - timedelta(days=lookback_days), d - timedelta(days=1), "5minute")
    bars = []
    for r in rows or []:
        t = r["date"]
        if isinstance(t, str):
            t = datetime.fromisoformat(t)
        if t.tzinfo is None:
            t = t.replace(tzinfo=IST)
        bars.append({"ts": t, "o": r["open"], "h": r["high"], "l": r["low"], "c": r["close"], "v": r.get("volume", 0)})
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump({"symbol": symbol, "token": token, "fetched_for": day,
                   "bars": [dict(b, ts=b["ts"].isoformat()) for b in bars]}, f)
    os.replace(tmp, path)
    return bars


def candidates_today(db_path, day, mode="intraday"):
    """Every candidate the screening agent ranked today, newest scan first, read-only.
    -> [(scan_id, event_time, candidate)] and the set of scan_ids that became trades."""
    import sqlite3
    c = sqlite3.connect("file:%s?mode=ro" % db_path, uri=True, timeout=10)
    try:
        rows = c.execute("SELECT scan_id, event_time, payload FROM events WHERE type='CandidatesRanked' "
                         "AND mode=? AND substr(event_time,1,10)=? ORDER BY seq DESC", (mode, day)).fetchall()
        traded = {r[0] for r in c.execute("SELECT DISTINCT scan_id FROM trades WHERE substr(opened,1,10)=?", (day,))}
    finally:
        c.close()
    out = []
    for scan_id, at, payload in rows:
        for cand in json.loads(payload).get("candidates") or []:
            out.append((scan_id, at, cand))
    return out, traded


def live_once(root, db_path, out_path, now=None, kite=None, data=None, rule=None, replays=10000, seed=19,
              log=print):
    """One pass: replay every new candidate of today's intraday scans and write out_path.
    Candidates already in out_path (same scan and symbol) are kept, not recomputed.
    -> the document written, or None when there was nothing to do."""
    import os
    now = (now or datetime.now(timezone.utc)).astimezone(IST)
    day = now.date().isoformat()
    rule = dict(DEFAULT_RULE, **(rule or {}))
    cands, traded = candidates_today(db_path, day)
    prev = {}
    try:
        with open(out_path) as f:
            old = json.load(f)
        if old.get("date") == day:
            prev = {(c["scan_id"], c["symbol"]): c for c in old.get("candidates", [])}
            prev.update({(s.get("scan_id"), s["symbol"]): s for s in old.get("skipped", []) if s.get("scan_id")})
    except (OSError, ValueError):
        pass
    if not cands and not prev:
        return None
    tokens = None
    if data is None:
        from sf_data import RepoData
        data = RepoData(root)
    docs, skipped = [], []
    for scan_id, at, cand in cands:
        sym = cand["symbol"]
        key = (scan_id, sym)
        if key in prev:
            (docs if "mc" in prev[key] else skipped).append(dict(prev[key], entered=scan_id in traded))
            continue
        try:
            if tokens is None:
                tokens = stock_tokens(root, day)
            if sym not in tokens:
                raise TMError("%s is not in the instrument master" % sym)
            if kite is None:
                from session import get_kite
                kite = get_kite()
            hist = kite_history(kite, tokens[sym], sym, day, os.path.join(root, "data", "futures", "tm_cache"))
            today = bars_1m_to_5m(data.bars(sym, now, "1m"))
            days = sessions_from_bars(hist + today)
            m = cand.get("metrics") or {}
            or_lv = (m["or_high"], m["or_low"]) if m.get("or_high") and m.get("or_low") else None
            doc = time_machine(days, sym, day, rule, replays, seed, side=cand["direction"],
                               entry_slot=entry_slot_for(cand["bar_ts"]), entry=cand.get("last_price") or m.get("close"),
                               or_levels=or_lv)
            doc.update(scan_id=scan_id, scanned_at=at, rank=cand.get("rank"), sector=cand.get("sector"),
                       entered=scan_id in traded, breakout_bar=cand["bar_ts"])
            docs.append(doc)
            log("  %s %s %s: target %.1f%% stop %.1f%% | %s" % (scan_id, sym, cand["direction"],
                100 * doc["mc"]["p_target"], 100 * doc["mc"]["p_stop"], doc["verdict"]["head"]))
        except Exception as e:                                          # noqa: BLE001  one bad stock never stops the rest
            skipped.append({"scan_id": scan_id, "symbol": sym, "reason": str(e)[:300]})
            log("  %s %s skipped: %s" % (scan_id, sym, e))
    docs.sort(key=lambda c: (c.get("scanned_at") or "", -(c.get("rank") or 0)), reverse=True)
    out = {
        "created_by": "sf_timemachine", "created_at": now.isoformat(timespec="seconds"),
        "source": "kite-5m-history+collector", "date": day, "rule": rule,
        "scanned": len({c[2]["symbol"] for c in cands}), "candidates": docs, "skipped": skipped,
        "note": ("The agents' own candidates today. Each card replays the rest of the session %d times from the "
                 "stock's own recent sessions (Kite 5-minute history; today from the collector), plus the same "
                 "rule on each of those days. Advisory only: it never changes what the agents do. "
                 "A simulation, not a prediction." % replays),
    }
    tmp = out_path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(out, f, separators=(",", ":"), default=str)
    os.replace(tmp, out_path)
    return out


# ---------------------------------------------------------------- every symbol: all stock futures + the indices

# Site name -> (Kite / collector trading symbol, Yahoo symbol for the local demo).
INDICES = {"NIFTY": ("NIFTY 50", "^NSEI"), "BANKNIFTY": ("NIFTY BANK", "^NSEBANK"), "SENSEX": ("SENSEX", "^BSESN")}
SWEEP_REPLAYS = 2000          # lighter than a candidate's 10,000: ~220 symbols share one pass
SWEEP_EVERY_S = 12 * 60


def node_key(symbol):
    """A Firebase-safe key: no . $ # [ ] / and no '&' surprises in a URL."""
    return "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in symbol)


def profile(days, symbol, date, rule=None, replays=SWEEP_REPLAYS, seed=19, kind="stock"):
    """One symbol's Time Machine card for the explorer. Every symbol gets the history
    of the rule on its own sessions; one that broke out today also gets the replays.
    status: breakout | capped (stop beyond the cap) | no_breakout | no_data."""
    rule = dict(DEFAULT_RULE, **(rule or {}))
    if kind == "index":
        rule["vwap"] = False                      # an index has no volume, so no VWAP
    last = last_slot(rule["time_exit"])
    sessions, _ = full_sessions(days, date, need=last + 1)
    if len(sessions) < MIN_SESSIONS:
        raise TMError("only %d full sessions before %s; needs %d" % (len(sessions), date, MIN_SESSIONS))
    try:
        doc = time_machine(days, symbol, date, rule, replays, seed)
        doc.update(kind=kind, status="breakout")
        return doc
    except TMError as e:
        reason = str(e)
    D = days.get(date) or {}
    n = rule["or_minutes"] // 5
    orl = opening_range(D, n) if all(i in D for i in range(n)) else None
    status = "no_data" if not D else "capped" if "more than" in reason else "no_breakout"
    return {"symbol": symbol, "date": date, "kind": kind, "status": status, "reason": reason,
            "opening_range": {"high": round(orl[0], 2), "low": round(orl[1], 2)} if orl else None,
            "last_price": round(D[max(D)]["c"], 2) if D else None, "last_time": bar_end(max(D)) if D else None,
            "history": history_replay(sessions, rule, last), "pool_sessions": len(sessions)}


def summary_row(doc):
    """The explorer's list row: small enough that ~220 of them load at once."""
    h = doc.get("history") or {}
    row = {"symbol": doc["symbol"], "kind": doc.get("kind", "stock"), "status": doc.get("status"),
           "h_fired": h.get("triggered"), "h_target": h.get("target"), "h_stop": h.get("stop"), "h_lock": h.get("lock"),
           "h_avg_R": h.get("avg_R")}
    if doc.get("status") == "breakout":
        m, v = doc["mc"], doc.get("verdict") or {}
        row.update(side=doc["side"], entry_time=doc["entry_time"], entry=doc["entry"],
                   p_target=m["p_target"], p_stop=m["p_stop"], p_neither=m["p_neither"], p_lock=m.get("p_lock"),
                   head=v.get("head"), tone=v.get("tone"))
    return row


def _write_json(path, doc):
    import os
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(doc, f, separators=(",", ":"), default=str)
    os.replace(tmp, path)


def write_sweep(out_dir, day, docs, skipped, source, now, replays):
    """out_dir/index.json (every row) + out_dir/sym/<key>.json (one card each)."""
    import os
    for d in docs:
        _write_json(os.path.join(out_dir, "sym", node_key(d["symbol"]) + ".json"), d)
    rows = [summary_row(d) for d in docs]
    order = {"index": 0, "stock": 1}
    rows.sort(key=lambda r: (order.get(r["kind"], 2), r["symbol"]))
    idx = {"created_at": now.isoformat(timespec="seconds"), "date": day, "source": source, "replays": replays,
           "rule": DEFAULT_RULE, "rows": rows, "skipped": skipped,
           "counts": {"symbols": len(rows), "breakouts": sum(1 for r in rows if r["status"] == "breakout")}}
    _write_json(os.path.join(out_dir, "index.json"), idx)
    return idx


def kite_today(kite, token, day):
    """Today's 5-minute bars from Kite (for the indices, which the collector keeps
    under another name). Not cached: today is still moving."""
    d = datetime.fromisoformat(day).date()
    out = []
    for r in kite.historical_data(token, d, d, "5minute") or []:
        t = r["date"] if not isinstance(r["date"], str) else datetime.fromisoformat(r["date"])
        if t.tzinfo is None:
            t = t.replace(tzinfo=IST)
        out.append({"ts": t, "o": r["open"], "h": r["high"], "l": r["low"], "c": r["close"], "v": r.get("volume", 0)})
    return out


def index_tokens(root, day):
    import glob
    import os
    files = sorted(f for f in glob.glob(os.path.join(root, "data", "instruments", "*.json"))
                   if os.path.basename(f)[:10] <= day)
    if not files:
        return {}
    with open(files[-1]) as f:
        m = json.load(f)
    by = {i["tradingsymbol"]: i["instrument_token"] for i in m.get("instruments", []) if i.get("kind") == "index"}
    return {site: by[ts] for site, (ts, _) in INDICES.items() if ts in by}


def futures_universe(root, day):
    """Every stock with a future in the latest instrument master."""
    import glob
    import os
    files = sorted(f for f in glob.glob(os.path.join(root, "data", "instruments", "*.json"))
                   if os.path.basename(f)[:10] <= day)
    if not files:
        return []
    with open(files[-1]) as f:
        m = json.load(f)
    return sorted({i["name"] for i in m.get("instruments", []) if i.get("kind") == "stock_fut"})


def sweep_once(root, out_dir, now=None, kite=None, data=None, replays=SWEEP_REPLAYS, seed=19, pause=0.35, log=print):
    """Every stock future and NIFTY / BANKNIFTY / SENSEX: history of the rule, and the
    replays for whichever broke out today. Kite history is cached per symbol per day, so
    only the first pass of a day makes ~220 historical calls (paced under Kite's limit)."""
    import os
    now = (now or datetime.now(timezone.utc)).astimezone(IST)
    day = now.date().isoformat()
    if data is None:
        from sf_data import RepoData
        data = RepoData(root)
    if kite is None:
        from session import get_kite
        kite = get_kite()
    cache = os.path.join(root, "data", "futures", "tm_cache")
    stoks, itoks = stock_tokens(root, day), index_tokens(root, day)
    docs, skipped = [], []
    jobs = [(s, "index") for s in INDICES] + [(s, "stock") for s in futures_universe(root, day)]
    for sym, kind in jobs:
        try:
            tok = itoks.get(sym) if kind == "index" else stoks.get(sym)
            if tok is None:
                raise TMError("not in the instrument master")
            cached = os.path.exists(os.path.join(cache, node_key(sym) + ".json"))
            hist = kite_history(kite, tok, sym, day, cache)
            if not cached:
                time.sleep(pause)
            if kind == "index":
                today = kite_today(kite, tok, day)
                time.sleep(pause)
            else:
                today = bars_1m_to_5m(data.bars(sym, now, "1m"))
            docs.append(profile(sessions_from_bars(hist + today), sym, day, None, replays, seed, kind))
        except Exception as e:                                          # noqa: BLE001  one bad symbol never stops the rest
            skipped.append({"symbol": sym, "kind": kind, "reason": str(e)[:200]})
    idx = write_sweep(out_dir, day, docs, skipped, "kite-5m-history+collector", now, replays)
    log("sweep: %d symbols, %d breakouts, %d skipped" % (len(docs), idx["counts"]["breakouts"], len(skipped)))
    return idx


def sweep_due(out_dir, now, every=SWEEP_EVERY_S):
    import os
    try:
        return now.timestamp() - os.path.getmtime(os.path.join(out_dir, "index.json")) >= every
    except OSError:
        return True


def demo_all(symbols, out_dir, replays=SWEEP_REPLAYS, seed=19, now=None, log=print):
    """Local preview of the explorer: the same sweep on Yahoo's free 5-minute bars."""
    now = (now or datetime.now(timezone.utc)).astimezone(IST)
    per = {}
    jobs = [(s, "index", INDICES[s][1]) for s in INDICES] + [(s, "stock", None) for s in symbols]
    for sym, kind, ysym in jobs:
        try:
            bars = [b for b in yahoo_bars(sym, ysym=ysym) if b["ts"] + timedelta(minutes=5) <= now]
            per[sym] = (kind, sessions_from_bars(bars))
        except TMError as e:
            per[sym] = (kind, e)
    day = max(max(d) for k, d in per.values() if isinstance(d, dict) and d)
    docs, skipped = [], []
    for sym, (kind, days) in per.items():
        try:
            if isinstance(days, Exception):
                raise days
            docs.append(profile(days, sym, day, None, replays, seed, kind))
        except TMError as e:
            skipped.append({"symbol": sym, "kind": kind, "reason": str(e)[:200]})
    idx = write_sweep(out_dir, day, docs, skipped, "yahoo-5m-demo", now, replays)
    log("demo sweep %s: %d symbols, %d breakouts, %d skipped" % (day, len(docs), idx["counts"]["breakouts"], len(skipped)))
    return idx


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("demo", help="local preview: scan demo stocks on Yahoo data and replay each breakout")
    p.add_argument("--symbols", help="comma list of NSE symbols (default: 20 liquid F&O stocks)")
    p.add_argument("--replays", type=int, default=10000)
    p.add_argument("--seed", type=int, default=19)
    p.add_argument("--out", help="write the JSON here")
    p.add_argument("--json", action="store_true", help="print the JSON")
    q = sub.add_parser("live", help="replay today's agent candidates and write data/futures/timemachine.json")
    q.add_argument("--root", help="project root (default: the project's data folder)")
    q.add_argument("--db", help="futures.db (default: <root>/data/futures/futures.db)")
    q.add_argument("--out", help="output JSON (default: <root>/data/futures/timemachine.json)")
    q.add_argument("--replays", type=int, default=10000)
    q.add_argument("--sweep", choices=("due", "always", "never"), default="due",
                   help="also run the all-symbols sweep (default: when the last one is 12+ minutes old)")
    q.add_argument("--day", help="sweep this finished session (YYYY-MM-DD) now, whatever the clock says")
    r = sub.add_parser("demo-all", help="local preview of the explorer: every symbol in --symbols-file on Yahoo data")
    r.add_argument("--symbols-file", required=True, help="JSON list of NSE stock names")
    r.add_argument("--out-dir", required=True)
    r.add_argument("--replays", type=int, default=SWEEP_REPLAYS)
    a = ap.parse_args(argv)
    if a.cmd == "live":
        import os
        root = a.root
        if not root:
            try:
                import project_paths
                root = project_paths.ROOT
            except ImportError:
                root = os.environ.get("OPTIONS_ENGINE_ROOT") or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        db = a.db or os.path.join(root, "data", "futures", "futures.db")
        out = a.out or os.path.join(root, "data", "futures", "timemachine.json")
        now = datetime.now(IST)
        lg = lambda m: print(m, file=sys.stderr)                     # noqa: E731
        tm_dir = os.path.join(root, "data", "futures", "tm_all")
        # One pass at a time: a manual run and the timer must never write the same files.
        lock_path = os.path.join(root, "data", "futures", ".timemachine.lock")
        try:
            import fcntl
            _lock = open(lock_path, "w")
            try:
                fcntl.flock(_lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                print("Time machine: another pass is running, this one exits.", file=sys.stderr)
                return 0
        except ImportError:                                             # Windows (local runs): no lock needed
            pass
        if a.day:                     # a finished session on demand (e.g. the first fill after a deploy)
            sweep_once(root, tm_dir, now=datetime.fromisoformat(a.day + "T15:30:00+05:30"), log=lg)
            return 0
        if now.weekday() >= 5 or not (OPEN_MIN + 15 <= now.hour * 60 + now.minute <= CLOSE_MIN):
            print("Time machine: outside 09:30-15:30 IST on a weekday, nothing to do.", file=sys.stderr)
            return 0
        if os.path.exists(db):
            try:
                doc = live_once(root, db, out, replays=a.replays, log=lg)
                print("Time machine: %s" % ("no candidates yet today" if doc is None else
                      "%d replayed, %d skipped -> %s" % (len(doc["candidates"]), len(doc["skipped"]), out)), file=sys.stderr)
            except Exception as e:                                      # noqa: BLE001  the sweep still runs
                print("Time machine: candidates failed: %s" % e, file=sys.stderr)
        has_today = os.path.isdir(os.path.join(root, "data", "stocks_1m", "date=%s" % now.date().isoformat()))
        if not has_today:             # a holiday or a dead collector: keep the last session's sweep on the page
            print("Time machine: no collector bars for today, sweep skipped.", file=sys.stderr)
        elif a.sweep == "always" or (a.sweep == "due" and sweep_due(tm_dir, now)):
            sweep_once(root, tm_dir, log=lg)
        return 0
    if a.cmd == "demo-all":
        with open(a.symbols_file) as f:
            syms = json.load(f)
        demo_all(syms, a.out_dir, a.replays, log=lambda m: print(m, file=sys.stderr))
        return 0
    syms = [x.strip().upper() for x in a.symbols.split(",")] if a.symbols else list(DEMO_SYMBOLS)
    try:
        doc = demo(syms, a.replays, a.seed, log=lambda m: print(m, file=sys.stderr))
    except TMError as e:
        print("Time machine: %s" % e, file=sys.stderr)
        return 1
    text = json.dumps(doc, separators=(",", ":"))
    if a.out:
        with open(a.out, "w", encoding="utf-8") as f:
            f.write(text)
    if a.json:
        print(text)
    print("%s: %d breakouts of %d stocks scanned." % (doc["date"], len(doc["candidates"]), doc["scanned"]),
          file=sys.stderr)
    for c in doc["candidates"]:
        m = c["mc"]
        print("  %-11s %-5s %s entry %.2f stop %.2f target %.2f | target %4.1f%% stop %4.1f%% neither %4.1f%% | "
              "history %d/%d target | %s" % (c["symbol"], c["side"], c["entry_time"], c["entry"], c["stop"],
                                             c["target"], 100 * m["p_target"], 100 * m["p_stop"],
                                             100 * m["p_neither"], c["history"]["target"],
                                             c["history"]["triggered"], c["verdict"]["head"]), file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
