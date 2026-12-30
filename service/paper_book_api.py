"""/api/paper_book and the once-a-minute agent step (driven by publisher.py).

Prices come from the collector's live chain (api.build_chain mids); the views
come from /api/options_view. See tracking/paper_book.py for the rules.
"""
from datetime import date, datetime

from fastapi import APIRouter

import paper_book as PB

router = APIRouter()
_chains = {}            # (und, expiry) -> (minute, {(strike, kind): (mid, bid, ask)})


def _leg(und, expiry, strike, kind, now=None):
    import api
    minute = (now or datetime.now(PB.IST)).strftime("%Y-%m-%d %H:%M")
    key = (und, expiry)
    hit = _chains.get(key)
    if not hit or hit[0] != minute:
        rows, _d, _n, _ts = api.build_chain(api.latest_session(), und, date.fromisoformat(expiry))
        book = {}
        for r in rows or []:
            for k in ("CE", "PE"):
                x = r.get(k) or {}
                if x.get("mid") is not None:
                    book[(float(r["strike"]), k)] = (x["mid"], x.get("bid"), x.get("ask"))
        _chains[key] = hit = (minute, book)
    return hit[1].get((float(strike), kind))


def price(und, expiry, strike, kind, now=None):
    x = _leg(und, expiry, strike, kind, now)
    return x[0] if x else None


def quote(und, expiry, strike, kind, now=None):
    """(bid, ask) on the collector's latest book, or None."""
    x = _leg(und, expiry, strike, kind, now)
    return (x[1], x[2]) if x and x[1] and x[2] else None


def forward(now):
    """(put-call parity level, nearest expiry, lot) for NIFTY at this minute, or None. Same index series as the test."""
    import api
    day = api.latest_session()
    if str(day) != now.date().isoformat():
        return None
    bars = api.last_bars(day, "NIFTY")
    if bars is None or bars.empty:
        return None
    live = [e for e in bars["expiry"].unique() if str(e)[:10] >= now.date().isoformat()]
    if not live:
        return None
    exp = min(str(e)[:10] for e in live)
    _leg("NIFTY", exp, 0, "CE", now)                       # fills the cache for this minute
    book = _chains[("NIFTY", exp)][1]
    best = min((abs(book[(k, "CE")][0] - book[(k, "PE")][0]), k) for k, c in book if c == "CE" and (k, "PE") in book) \
        if any(c == "CE" and (k, "PE") in book for k, c in book) else None
    if not best:
        return None
    k = best[1]
    lot, source = api.lot_for("NIFTY", day)
    if source == "fallback":                                # an unverified lot size is not traded on
        return None
    return k + book[(k, "CE")][0] - book[(k, "PE")][0], exp, lot


def run_step(now=None):
    """Advance the book one minute and save it. Never raises."""
    import market as MK
    import options_view_api as OV
    now = now or datetime.now(PB.IST)
    st = PB.load()
    try:
        events = PB.step(st, now, OV.api_options_view, price, MK.is_trading_day, quote=quote, forward=forward)
    except Exception as e:  # noqa: BLE001 -- the agent must not take the publisher down
        return [f"step failed: {type(e).__name__}: {e}"]
    if events or any(t["status"] == "open" for t in st["trades"]) or st["skips"] or st.get("opening_range"):
        PB.save(st)
    for e in events:
        print("paper_book:", e)
    return events


@router.get("/api/paper_book")
def api_paper_book():
    return PB.summary(PB.load())


def publish():
    """What publisher.py writes to /live/paper_book: step, then the summary."""
    ev = run_step()
    out = PB.summary(PB.load())
    out["events"] = ev
    return out
