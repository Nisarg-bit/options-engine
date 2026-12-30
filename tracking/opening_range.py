"""The intraday paper rule: NIFTY opening-range continuation, stepped once a minute by paper_book.step().

The rules are the ones frozen in October 2026 (confirmation_long_forward_v1) and replayed in
research/strategies51_options.continuation:

  range   highest and lowest NIFTY level (put-call parity, one reading a minute) from 09:20 to 09:44
  signal  from 09:45, two readings in a row beyond the same side of that range. If nothing has broken
          by 13:29, the side of the middle of the range the index is on at that minute
  trade   buy the at-the-money call (up) or put (down) of the nearest expiry at the ask
  exit    when the trade is down 35% of the premium after charges, else 15:00. No profit target
  size    0.5% of the paper book at risk: lots such that the 35% stop costs about Rs 10,000, the
          same money the spreads it replaced lost at their stop (half of a 1% maximum loss)

One trade a day. A day with fewer than 20 of the 25 range readings is skipped. Paper only: nothing here can
place an order. The state lives in the paper book's own file, so a restart in the middle of the day resumes.
"""
from datetime import time as dtime

import pricing as P

KEY, LABEL = "opening_range", "Opening-range breakout"
RANGE = (dtime(9, 20), dtime(9, 44))
FIRST, FALLBACK = dtime(9, 45), dtime(13, 29)
OUT = dtime(15, 0)
STOP, RISK, MIN_READINGS, STEP = 0.35, 0.005, 20, 50


def charges(trade, exit_px):
    n = trade["lot_size"] * trade["lots"]
    return P.fill_costs([("buy", trade["legs"][0]["entry"], n), ("sell", exit_px, n)], P.current_costs_for("NIFTY"))


def day_state(st, today):
    s = st.get("opening_range")
    if not s or s.get("date") != today:
        s = st["opening_range"] = {"date": today, "range": [], "prev": 0, "last": None, "done": None}
    return s


def step(st, now, forward, quote, capital):
    """Record this minute, and open the day's trade when the signal comes. Returns a sentence or None."""
    t, hhmm = now.time(), now.strftime("%H:%M")
    if t < RANGE[0] or t >= dtime(14, 30):
        return None
    s = day_state(st, now.date().isoformat())
    if s["done"] or s["last"] == hhmm:
        return None
    x = forward(now)
    if not x:
        return None
    level, expiry, lot = x
    gap = s["last"] is not None and (int(hhmm[:2]) * 60 + int(hhmm[3:])) - (int(s["last"][:2]) * 60 + int(s["last"][3:])) > 2
    s["last"], s["level"] = hhmm, round(level, 2)
    if t < FIRST:
        s["range"].append(round(level, 2))
        return None
    if len(s["range"]) < MIN_READINGS:
        s["done"] = f"no trade: only {len(s['range'])} of 25 opening readings"
        return f"intraday NIFTY: {s['done']}"
    hi, lo = max(s["range"]), min(s["range"])
    s.update(high=hi, low=lo)
    side = 1 if level > hi else -1 if level < lo else 0
    go = side if side and side == s["prev"] and not gap else 0
    why = "two readings in a row beyond the opening range"
    s["prev"] = side
    if not go and dtime(13, 29) <= t:
        go, why = (1 if level >= (hi + lo) / 2 else -1), "no breakout by 13:29, so the side of mid-range it is on"
    if not go:
        return None
    strike, kind = float(round(level / STEP) * STEP), "CE" if go > 0 else "PE"
    q = quote and quote("NIFTY", expiry, strike, kind)
    if not q:
        s["prev"] = side                                    # no price this minute: try again on the next one
        return None
    ask = float(q[1])
    per_lot = STOP * ask * lot
    lots = int(RISK * capital // per_lot)
    if lots < 1:
        s["done"] = f"no trade: one lot would risk Rs {per_lot:,.0f}, over the 0.5% limit"
        return f"intraday NIFTY: {s['done']}"
    cost = round(ask * lot * lots)
    tr = {"id": st["next_id"], "book": "intraday", "underlying": "NIFTY", "date": now.date().isoformat(), "opened": now.isoformat(timespec="minutes"),
          "key": KEY, "label": LABEL, "rule": KEY, "why": why, "view": "up" if go > 0 else "down", "lean": "up" if go > 0 else "down", "odds": None,
          "weak": False, "vol": None, "lots": lots, "lot_size": lot, "legs": [{"strike": strike, "kind": kind, "expiry": expiry, "qty": 1, "entry": ask}],
          "max_loss_rs": cost, "max_profit_rs": None, "target_rs": None, "stop_rs": round(-STOP * cost), "costs_rs": 0, "cost_model": "measured",
          "expiry": expiry, "status": "open", "mark": None, "closed": None, "exit_reason": None, "pnl_rs": None}
    tr["costs_rs"] = round(charges(tr, ask) + (ask - float(q[0])) / 2 * lot * lots)      # marks are mids: the sale gives up half the spread
    st["next_id"] += 1
    st["trades"].append(tr)
    s["done"] = f"traded at {hhmm}"
    return f"opened intraday NIFTY {strike:g} {kind} x{lots} at {ask:g}: {why}"


def exit_reason(trade, gross, now):
    if gross is not None and gross - trade["costs_rs"] <= trade["stop_rs"]:
        return "stop"
    today = now.date().isoformat()
    if trade["date"] < today:
        return "time (closed late: missed 15:00)"
    return "time (15:00)" if now.time() >= OUT else None


def status(st, day):
    """What the site says about today's rule."""
    s = st.get("opening_range") or {}
    out = {"key": KEY, "label": LABEL}
    if s.get("date") != day.isoformat():
        return {**out, "state": "waiting", "text": "Waiting for the 9:20 to 9:44 opening range."}
    if s.get("done"):
        tr = next((t for t in st["trades"] if t.get("rule") == KEY and t["date"] == s["date"]), None)
        return {**out, "state": "traded" if tr else "no_trade", "text": s["done"], "high": s.get("high"), "low": s.get("low")}
    if s.get("high") is None:
        return {**out, "state": "range", "text": f"Building the opening range: {len(s['range'])} of 25 readings."}
    return {**out, "state": "watching", "high": s["high"], "low": s["low"], "level": s.get("level"),
            "text": f"Watching for two readings in a row above {s['high']:,.0f} or below {s['low']:,.0f}."}
