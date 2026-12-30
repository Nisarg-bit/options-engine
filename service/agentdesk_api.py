"""Index Agent Desk: a READ-ONLY view of the agents and paper books that already run.

    GET /api/agentdesk            the desk model (markets, capabilities, workflows, recent runs)
    publisher node "agentdesk"    the same model, written to /agentdesk on Firebase
                                  (outside /live, so only visitors who open the desk download it)

What it reads, and nothing else:
  data/futures/futures.db       stock-futures agents: events, consumed marks (hand-off
                                evidence), scans, trades, orders, fills, configs
                                (opened read-only: sqlite mode=ro)
  data/paper_book.json          index-options paper book (NIFTY, BANKNIFTY): trades + skips
  data/journal/intraday_trades_v2.csv   NIFTY intraday straddle journal (daytrade.py)
  data/instruments/<newest>.json       contract resolution (symbols, expiries, lot sizes)
  data partition folders        market-data freshness (newest file time only; no parquet is read)
  data/futures/library.db       the research crew's status (shown separately; not on the trade path)

It never starts a scan, agent, collector, scheduler or broker; never calls Claude; never
writes to any of those files. Explanations are deterministic text built from the
recorded fields. Anything not recorded is reported as unavailable, not guessed.
"""
import csv
import glob
import hashlib
import json
import os
import sqlite3
from datetime import date, datetime, time as dtime, timedelta, timezone

import project_paths

IST = timezone(timedelta(hours=5, minutes=30))
SCHEMA = "agentdesk/1"
RUNS_PER_MODE = 30          # stock-futures scans per horizon kept in the published window
DETAILS_PER_WORKFLOW = 4    # newest runs per workflow published with full evidence (plus every stock-futures trade run)


def _root():
    return os.environ.get("OPTIONS_ENGINE_ROOT") or project_paths.ROOT


def _paths(root=None):
    root = root or _root()
    d = os.path.join(root, "data")
    return {"root": root, "data": d,
            "futures_db": os.environ.get("SF_DB") or os.path.join(d, "futures", "futures.db"),
            "paper_book": os.path.join(d, "paper_book.json"),
            "journal": os.path.join(d, "journal", "intraday_trades_v2.csv"),
            "instruments": os.path.join(d, "instruments"),
            "library": os.environ.get("SF_LIBRARY") or os.path.join(d, "futures", "library.db"),
            "options_db": os.environ.get("OA_DB") or os.path.join(d, "options_agents", "agents.db")}


def now_ist():
    return datetime.now(IST)


def _iso(t):
    return t.isoformat(timespec="seconds") if t else None


def _ro(path):
    if not os.path.exists(path):
        return None
    c = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=10)
    c.row_factory = sqlite3.Row
    return c


def _j(s, default=None):
    try:
        return json.loads(s) if s else default
    except (TypeError, ValueError):
        return default


# ====================================================================== market data + calendar

_CAL = {}


def _is_session(d):
    """Exchange calendar (XBOM, as the trading engine uses), built once per process."""
    try:
        if "c" not in _CAL:
            from sf_core import Calendar
            _CAL["c"] = Calendar(None)
        return _CAL["c"].is_session(d)
    except Exception:  # noqa: BLE001 -- the calendar library missing: weekdays
        return d.weekday() < 5


def market_state(now=None):
    now = now or now_ist()
    if not _is_session(now.date()):
        return {"open": False, "label": "Market closed", "detail": "not a trading session (exchange calendar XBOM)"}
    hm = now.strftime("%H:%M")
    if hm < "09:15":
        return {"open": False, "label": "Market closed", "detail": "before the 09:15 IST open"}
    if hm > "15:30":
        return {"open": False, "label": "Market closed", "detail": "after the 15:30 IST close"}
    return {"open": True, "label": "Market open", "detail": "09:15-15:30 IST session"}


def data_status(p, tier, part, now=None):
    """Freshness of one collected series from file times only (no data is read)."""
    now = now or now_ist()
    days = sorted(glob.glob(os.path.join(p["data"], tier, "date=*")))
    if not days:
        return {"status": "missing", "label": "No data on this machine", "series": f"{tier}/{part}"}
    for dd in reversed(days):
        files = glob.glob(os.path.join(dd, f"underlying={part}", "*.parquet"))
        if files:
            newest = max(os.path.getmtime(f) for f in files)
            at = datetime.fromtimestamp(newest, IST)
            session = os.path.basename(dd)[5:]
            ms = market_state(now)
            age = (now - at).total_seconds() / 60
            if ms["open"]:
                st = ("fresh", "Data fresh") if age <= 5 else ("stale", f"Data stale ({age:.0f} min old)")
            else:
                st = ("closed", f"Market closed; last data {session}")
            return {"status": st[0], "label": st[1], "series": f"{tier}/{part}", "session": session,
                    "last_file_at": _iso(at), "age_min": round(age, 1)}
    return {"status": "missing", "label": f"No {part} data collected", "series": f"{tier}/{part}"}


def instruments_master(p):
    files = sorted(glob.glob(os.path.join(p["instruments"], "*.json")))
    if not files:
        return None
    try:
        with open(files[-1], encoding="utf-8") as f:
            m = json.load(f)
        m["_file"] = os.path.basename(files[-1])
        return m
    except (OSError, ValueError):
        return None


SEGMENT = {"NIFTY": "NFO", "BANKNIFTY": "NFO", "SENSEX": "BFO"}    # pipeline/instruments.py UNIVERSE
INDEX_NAME = {"NIFTY": "NIFTY 50", "BANKNIFTY": "NIFTY BANK", "SENSEX": "SENSEX"}


def contracts(m, und):
    """Contract facts from the instrument master (never inferred from another index)."""
    if not m:
        return {"futures": None, "options": None, "file": None}
    rows = m.get("instruments") or []
    fut = next((r for r in rows if r.get("kind") == "index_fut" and r.get("name") == und), None)
    opts = [r for r in rows if r.get("kind") == "option" and r.get("name") == und]
    o = None
    if opts:
        o = {"segment": SEGMENT.get(und), "expiries": sorted({str(r.get("expiry")) for r in opts}),
             "lot_size": opts[0].get("lot_size"), "contracts": len(opts),
             "tick_size": opts[0].get("tick_size"), "example": opts[0].get("tradingsymbol")}
    f = None
    if fut:
        f = {"tradingsymbol": fut.get("tradingsymbol"), "segment": SEGMENT.get(und), "expiry": fut.get("expiry"),
             "lot_size": fut.get("lot_size"), "tick_size": fut.get("tick_size"), "token": fut.get("instrument_token")}
    return {"futures": f, "options": o, "file": m.get("_file")}


def stock_universe(m):
    if not m:
        return []
    return sorted({r["name"] for r in m.get("instruments") or [] if r.get("kind") == "stock_fut"})


# ====================================================================== stock futures (seven agents)

SF_AGENTS = [
    ("scheduler", "Scheduler", "Requests a scan on the configured timetable (sf_engine)."),
    ("1-market-regime", "Market regime",
     "Checks NIFTY 50 against its Fibonacci zone and the NIFTY near-month future against session VWAP, "
     "then decides which directions may trade."),
    ("2-sector-ranking", "Sector ranking",
     "Ranks sectors by absolute and relative return against NIFTY and keeps those that qualify for a permitted direction."),
    ("3-stock-screening", "Stock screening",
     "Runs the strategy's entry checks on completed bars for stocks in qualifying sectors and ranks the ones that pass."),
    ("4-desk-verification", "Verification",
     "Re-checks the top candidate's turnover, money flow and open-interest build-up just before entry."),
    ("5-futures-entry", "Futures entry",
     "Applies the risk limits and exit-plan checks, reserves capacity, submits the paper order and activates the exit plan."),
    ("paper_broker", "Paper broker", "Fills paper orders against recorded top-of-book quotes and adds estimated costs."),
    ("6-position-monitor", "Position monitor", "Checks each open position against its exit plan on every tick."),
    ("7-paper-exit", "Paper exit", "Claims the exit, submits the closing paper order and records the closed position."),
    ("notifier", "Notifier", "Sends a Telegram message when a position opens or closes."),
]
# Configured hand-offs, from each agent's `consumes` and the events it emits (futures/sf_agents.py).
SF_EDGES = [
    ("scheduler", "1-market-regime", "ScanRequested", "event"),
    ("1-market-regime", "2-sector-ranking", "RegimeClassified", "event"),
    ("2-sector-ranking", "3-stock-screening", "SectorsRanked", "event"),
    ("3-stock-screening", "4-desk-verification", "CandidatesRanked", "event"),
    ("4-desk-verification", "5-futures-entry", "CandidateVerified", "event"),
    ("5-futures-entry", "4-desk-verification", "CandidateRejected", "event"),
    ("5-futures-entry", "paper_broker", "EntryOrderSubmitted (orders table)", "order"),
    ("paper_broker", "5-futures-entry", "OrderFilled", "event"),
    ("5-futures-entry", "6-position-monitor", "PositionOpened (trades table, polled)", "poll"),
    ("6-position-monitor", "7-paper-exit", "ExitIntent", "event"),
    ("7-paper-exit", "paper_broker", "ExitOrderSubmitted (orders table)", "order"),
    ("5-futures-entry", "notifier", "PositionOpened", "event"),
    ("7-paper-exit", "notifier", "PositionClosed", "event"),
]
STOP_STAGE = {"market_regime": "1-market-regime", "sector_ranking": "2-sector-ranking",
              "stock_screening": "3-stock-screening", "verification": "4-desk-verification", "entry": "5-futures-entry"}
ORDER = [a[0] for a in SF_AGENTS]
CONSUMES = {"1-market-regime": ("ScanRequested",), "2-sector-ranking": ("RegimeClassified",),       # sf_agents.*.consumes
            "3-stock-screening": ("SectorsRanked",), "4-desk-verification": ("CandidatesRanked", "CandidateRejected"),
            "5-futures-entry": ("CandidateVerified", "ApprovalDecided", "OrderFilled"), "7-paper-exit": ("ExitIntent",)}


def _reason_key(r):
    """Group entry rejections by rule: numbers, symbols and contract names removed."""
    import re
    t = str(r or "")
    m = re.match(r"exit plan: opening-range stop is [\d.]+% away, beyond the hard limit of ([\d.]+)%", t)
    if m:
        return f"stop beyond the {m.group(1)}% hard limit"
    if re.match(r"contract: \S+: spread [\d.]+ ticks > ([\d.]+)", t):
        return f"futures spread wider than {re.match(r'.*> ([\d.]+)', t).group(1)} ticks"
    t = re.sub(r"\s*[A-Z0-9&-]{3,}FUT:?", "", t)
    t = re.sub(r"\d+(\.\d+)?", "N", t)
    t = t.split(" -- ")[0].replace("limit: ", "").replace(" limit N reached", " limit reached")
    return t[:80]


def _check(c):
    """One recorded check, normalised. Units are only shown when the record has them."""
    if "metric" in c:
        return {"name": c.get("metric"), "observed": c.get("value"), "op": c.get("op"),
                "threshold": c.get("threshold"), "result": c.get("result")}
    return {"name": c.get("name"), "observed": c.get("detail"), "result": c.get("result")}


def _event_text(t, p, ev):
    s = ev.get("producer")
    if t == "ScanRequested":
        return "Scan requested"
    if t == "RegimeClassified":
        return f"Market regime {p.get('regime')}: permitted {', '.join(p.get('permitted') or []) or 'none'}"
    if t == "SectorsRanked":
        q = [x.get("sector") for d in (p.get("by_direction") or {}).values()
             for x in (d.get("qualifying") or d.get("qualified") or []) if isinstance(x, dict)]
        return "Sectors ranked" + (f": qualified {', '.join(q[:5])}" if q else "")
    if t == "CandidatesRanked":
        cs = p.get("candidates") or []
        return f"{len(cs)} candidate(s) ranked" + (f": {', '.join(c.get('symbol', '?') for c in cs[:5])}" if cs else "")
    if t == "VerificationResult":
        return f"Verification {p.get('status')} for {p.get('symbol') or (p.get('candidate') or {}).get('symbol') or 'candidate'}"
    if t == "CandidateVerified":
        return f"{(p.get('candidate') or {}).get('symbol')} verified (rank {p.get('rank')})"
    if t == "CandidateRejected":
        return f"{p.get('symbol')} rejected: {p.get('reason')}"
    if t == "EntryOrderSubmitted":
        return f"Paper order submitted: {p.get('side')} {p.get('lots')} lot ({p.get('units')} units) {p.get('tradingsymbol')}"
    if t == "OrderFilled":
        return f"Paper fill {p.get('purpose') or ''} {p.get('side') or ''} {p.get('qty') or ''} @ {p.get('price')}".replace("  ", " ")
    if t == "PositionOpened":
        return "Position opened"
    if t == "ExitPlanActivated":
        return f"Exit plan active ({(p.get('plan') or {}).get('plan_version')})"
    if t == "OverrideRequested":
        return "Exit-plan override window opened (default plan stays active)"
    if t == "TrailingStopMoved":
        return f"Trailing stop moved to {p.get('to') or p.get('stop')}"
    if t == "ProfitLockMoved":
        lr = p.get("locked_r")
        return (f"Profit lock: stop raised to {p.get('to')} "
                + ("(no loss: entry plus costs)" if lr is not None and lr < 0.25 else f"(+{lr}R locked)" if lr is not None else "")
                + (f", best so far +{p.get('best_r')}R" if p.get("best_r") is not None else ""))
    if t == "ExitIntent":
        return f"Exit triggered: {p.get('primary')}"
    if t == "ExitClaimed":
        return f"Exit claimed ({p.get('reason')})"
    if t == "ExitOrderSubmitted":
        return f"Closing paper order: {p.get('side')} {p.get('units')} units ({p.get('reason')})"
    if t == "PositionClosed":
        r = p.get("result") or {}
        return f"Position closed ({p.get('reason')}): net {r.get('net_pnl')} Rs after {r.get('costs')} Rs costs" \
            if r else f"Position {p.get('status', 'closed').lower()} ({p.get('reason')})"
    if t == "ScanStopped":
        return f"Run stopped at {p.get('stage')}: {p.get('reason')}"
    if t == "ExitUnresolved":
        return "Exit unresolved: needs attention"
    return f"{t} ({s})"


def call_chip(t, p=None):
    """A one-word status for one recorded call (the Agent Pilot feed). From the record only."""
    p = p or {}
    if t in ("ScanStopped", "RunStopped", "CandidateRejected", "EntrySkipped"):
        return "stop"
    if t == "VerificationResult":
        return "ok" if p.get("status") == "PASS" else "fail"
    if t == "RegimeClassified":
        return "ok" if p.get("permitted") else "stop"
    if t in ("EntryOrderSubmitted", "OrderFilled", "PositionOpened"):
        return "exit" if p.get("purpose") == "CLOSE" else "trade"
    if t in ("ExitIntent", "ExitClaimed", "ExitOrderSubmitted", "PositionClosed"):
        return "exit"
    if t in ("ExitUnresolved", "MonitorError"):
        return "error"
    return "ok"


def _small(p, keep=None, depth=0):
    """Keep payloads readable and Firebase-sized: shallow, trimmed."""
    if isinstance(p, dict):
        items = [(k, v) for k, v in p.items() if not keep or k in keep]
        return {k: _small(v, None, depth + 1) for k, v in items[:30]} if depth < 4 else "…"
    if isinstance(p, list):
        return [_small(v, None, depth + 1) for v in p[:25]] if depth < 4 else "…"
    if isinstance(p, str) and len(p) > 400:
        return p[:400] + "…"
    return p


def sf_strategy(c, cv):
    r = c.execute("SELECT body FROM configs WHERE version=?", (cv,)).fetchone() if cv else None
    b = _j(r["body"], {}) if r else {}
    ref = b.get("strategy_ref") or {}
    return {"name": ref.get("name") or b.get("label") or "deployed v1 rules",
            "version": ref.get("version_id") or f"config v{cv}" if cv else None, "config_version": cv}


def sf_runs(p, limit=RUNS_PER_MODE, only=None):
    """Recent stock-futures scans as runs, built only from recorded events.
    The window is the newest `limit` scans per horizon plus every scan that led
    to a paper trade (so any trade can be followed to its exit). `only`: one scan id."""
    c = _ro(p["futures_db"])
    if c is None:
        return [], {"available": False, "reason": "futures.db not found on this machine"}
    try:
        scans = []
        if only:
            scans = [dict(r) for r in c.execute("SELECT * FROM scans WHERE scan_id=?", (only,))]
        else:
            for mode in ("intraday", "swing"):
                scans += [dict(r) for r in c.execute("SELECT * FROM scans WHERE mode=? ORDER BY started DESC LIMIT ?",
                                                      (mode, limit))]
            have = {s["scan_id"] for s in scans}
            scans += [dict(r) for r in c.execute("SELECT s.* FROM scans s WHERE s.scan_id IN (SELECT DISTINCT scan_id FROM "
                                                  "trades) ORDER BY s.started DESC LIMIT 60") if r["scan_id"] not in have]
        if not scans:
            return [], {"available": True, "max_seq": None}
        ids = [s["scan_id"] for s in scans]
        q = ",".join("?" * len(ids))
        trades = {r["trade_id"]: dict(r) for r in c.execute(f"SELECT * FROM trades WHERE scan_id IN ({q})", ids)}
        tids = list(trades)
        evs = [dict(r) for r in c.execute(
            f"SELECT * FROM events WHERE scan_id IN ({q})" + (f" OR trade_id IN ({','.join('?' * len(tids))})" if tids else "")
            + " ORDER BY seq", ids + tids)]
        eids = [e["event_id"] for e in evs]
        consumed, failures = {}, {}
        for i in range(0, len(eids), 500):
            chunk = eids[i:i + 500]
            qq = ",".join("?" * len(chunk))
            for r in c.execute(f"SELECT consumer, event_id, at FROM consumed WHERE event_id IN ({qq})", chunk):
                consumed.setdefault(r["event_id"], []).append({"consumer": r["consumer"], "at": r["at"]})
            for r in c.execute(f"SELECT consumer, event_id, attempts, last_error FROM failures WHERE event_id IN ({qq})",
                               chunk):
                failures.setdefault(r["event_id"], []).append(dict(r))
        orders = {}
        fills = {}
        if tids:
            tq = ",".join("?" * len(tids))
            for r in c.execute(f"SELECT * FROM orders WHERE trade_id IN ({tq})", tids):
                orders.setdefault(r["trade_id"], []).append(dict(r))
            for r in c.execute(f"SELECT * FROM fills WHERE trade_id IN ({tq}) ORDER BY ts", tids):
                fills.setdefault(r["trade_id"], []).append(dict(r))
        max_seq = c.execute("SELECT MAX(seq) FROM events").fetchone()[0]
        strat = {}
        by_scan = {}
        trade_scan = {t["trade_id"]: t["scan_id"] for t in trades.values()}
        for e in evs:
            sid = e["scan_id"] or trade_scan.get(e["trade_id"])
            by_scan.setdefault(sid, []).append(e)
        runs = []
        for s in scans:
            cv = s.get("config_version")
            if cv not in strat:
                strat[cv] = sf_strategy(c, cv)
            runs.append(_sf_run(s, by_scan.get(s["scan_id"], []), consumed, failures,
                                [t for t in trades.values() if t["scan_id"] == s["scan_id"]], orders, fills, strat[cv]))
        runs.sort(key=lambda r: r["started"] or "", reverse=True)
        return runs, {"available": True, "max_seq": max_seq}
    finally:
        c.close()


def _sf_run(scan, evs, consumed, failures, trades, orders, fills, strategy):
    nodes = {a: {"status": "not_reached", "outputs": [], "inputs": [], "conditions": [], "events": []} for a in ORDER}
    handoffs, timeline = [], []
    stop = next((e for e in evs if e["type"] == "ScanStopped"), None)
    stop_payload = _j(stop["payload"], {}) if stop else {}
    stop_agent = stop["producer"] if stop else None
    by_type = {}
    for e in evs:
        p = _j(e["payload"], {})
        by_type.setdefault(e["type"], []).append((e, p))
        prod = e["producer"]
        item = {"event_id": e["event_id"], "seq": e["seq"], "type": e["type"], "at": e["processed_time"],
                "event_time": e["event_time"], "trade_id": e["trade_id"], "text": _event_text(e["type"], p, e)}
        timeline.append(dict(item, agent=prod, chip=call_chip(e["type"], p)))
        ref = {"event_id": e["event_id"], "type": e["type"], "at": e["processed_time"], "from": prod}
        if prod in nodes:
            nodes[prod]["outputs"].append(ref)
        for k in consumed.get(e["event_id"], []):
            if k["consumer"] in nodes:
                nodes[k["consumer"]]["inputs"].append(dict(ref, consumed_at=k["at"]))
                handoffs.append({"from": prod, "to": k["consumer"], "event_id": e["event_id"], "type": e["type"],
                                 "at": k["at"], "evidence": "consumed"})
        for f in failures.get(e["event_id"], []):
            if f["consumer"] in nodes:
                nodes[f["consumer"]]["error"] = {"attempts": f["attempts"], "error": (f["last_error"] or "")[:400],
                                                 "event_id": e["event_id"]}
    # ID-linked hand-offs (no consumed mark exists for these by design)
    subs = {p.get("client_order_id"): e for e, p in by_type.get("EntryOrderSubmitted", []) + by_type.get("ExitOrderSubmitted", [])}
    for e, p in by_type.get("OrderFilled", []):
        src = subs.get(p.get("client_order_id"))
        if src is not None:
            handoffs.append({"from": src["producer"], "to": "paper_broker", "event_id": src["event_id"],
                             "type": src["type"], "at": e["processed_time"], "evidence": "client_order_id",
                             "link": p.get("client_order_id")})
    opened = {e["trade_id"]: e for e, _ in by_type.get("PositionOpened", [])}
    for e, p in by_type.get("ExitIntent", []):
        if e["trade_id"] in opened:
            handoffs.append({"from": "5-futures-entry", "to": "6-position-monitor", "event_id": opened[e["trade_id"]]["event_id"],
                             "type": "PositionOpened", "at": e["processed_time"], "evidence": "trade_id",
                             "link": e["trade_id"]})

    def first(t):
        x = by_type.get(t)
        return x[0] if x else (None, None)

    # ---- per-agent status, conditions and plain-English result
    nodes["scheduler"]["status"] = "completed" if by_type.get("ScanRequested") else "unknown"
    e, p = first("RegimeClassified")
    n = nodes["1-market-regime"]
    if p is not None:
        n["conditions"] = [_check(x) for x in (p.get("evidence") or {}).get("checks") or []]
        n["output"] = {"regime": p.get("regime"), "permitted": p.get("permitted"), "reasons": p.get("reasons"),
                       "confirm_bar": (p.get("evidence") or {}).get("confirm_bar")}
        n["status"] = "completed" if p.get("permitted") else "rejected"
        n["reason"] = (f"Market regime {p.get('regime')}; directions permitted: {', '.join(p['permitted'])}"
                       if p.get("permitted") else f"Market regime {p.get('regime')}: no direction permitted, so no trade")
    e, p = first("SectorsRanked")
    n = nodes["2-sector-ranking"]
    if p is not None:
        n["status"] = "completed"
        conds = []
        for d, blk in (p.get("by_direction") or {}).items():
            for a in (blk.get("assessed") or [])[:12]:
                if isinstance(a, dict):
                    conds.append({"name": f"{d} {a.get('sector')}", "observed": a.get("reason") or a.get("detail"),
                                  "result": a.get("result")})
                elif isinstance(a, list) and len(a) >= 3:
                    conds.append({"name": f"{d} {a[0]}", "observed": a[2], "result": a[1]})
        n["conditions"] = conds
        qual = {d: [x.get("sector") if isinstance(x, dict) else x for x in (blk.get("qualifying") or blk.get("qualified") or [])]
                for d, blk in (p.get("by_direction") or {}).items()}
        n["output"] = {"benchmark_return_pct": p.get("benchmark_return_pct"), "benchmark_window": p.get("benchmark_window"),
                       "qualifying": qual}
        names = "; ".join(f"{d}: {', '.join(str(x) for x in v[:5])}" for d, v in qual.items() if v)
        n["reason"] = (f"Qualifying sectors ({names})" if names else "No sector qualified for a permitted direction")
    e, p = first("CandidatesRanked")
    n = nodes["3-stock-screening"]
    if p is not None:
        cands = p.get("candidates") or []
        n["status"] = "completed" if cands else "rejected"
        n["candidates"] = [{"symbol": x.get("symbol"), "direction": x.get("direction"), "rank": x.get("rank"),
                            "sector": x.get("sector"), "bar_ts": x.get("bar_ts"), "available_at": x.get("available_at"),
                            "checks": [_check(ch) for ch in x.get("checks") or []], "qualified": True} for x in cands[:15]]
        n["candidates"] += [{"symbol": x.get("symbol"), "direction": x.get("direction"), "sector": x.get("sector"),
                             "reason": x.get("reason"), "checks": [_check(ch) for ch in x.get("checks") or []],
                             "qualified": False} for x in (p.get("rejected") or [])[:12] if isinstance(x, dict)]
        n["output"] = {"expires_at": p.get("expires_at"), "tie_break": p.get("tie_break"), "count": len(cands)}
        n["reason"] = (f"{len(cands)} stock(s) passed every screening check" if cands
                       else "No stock in the qualifying sectors passed screening")
    n = nodes["4-desk-verification"]
    vr = by_type.get("VerificationResult", [])
    if vr:
        n["conditions"] = [dict(_check(ch), name=f"{(p.get('symbol') or (p.get('candidate') or {}).get('symbol') or '')} "
                                                  f"{_check(ch)['name']}".strip())
                           for e, p in vr for ch in (p.get("checks") or [])]
        n["status"] = "completed" if by_type.get("CandidateVerified") else "rejected"
        n["reason"] = (f"{len(by_type.get('CandidateVerified', []))} candidate(s) passed verification" if by_type.get("CandidateVerified")
                       else "No ranked candidate passed verification")
    n = nodes["5-futures-entry"]
    rej = by_type.get("CandidateRejected", [])
    sub = by_type.get("EntryOrderSubmitted", [])
    if rej:
        n["rejections"] = [{"symbol": p.get("symbol"), "rank": p.get("rank"), "reason": p.get("reason"),
                            "at": e["processed_time"]} for e, p in rej]
    if sub:
        e, p = sub[0]
        n["status"] = "completed"
        n["output"] = {k: p.get(k) for k in ("tradingsymbol", "side", "direction", "lots", "units", "expiry",
                                             "client_order_id")}
        plan = first("ExitPlanActivated")[1]
        if plan:
            n["output"]["exit_plan"] = _small((plan or {}).get("plan"))
        n["reason"] = f"Paper order submitted for {p.get('tradingsymbol')} ({p.get('side')}, {p.get('lots')} lot)"
    elif rej:
        n["status"] = "rejected"
        n["reason"] = f"Every verified candidate was rejected at entry; last: {rej[-1][1].get('reason')}"
    n = nodes["paper_broker"]
    fl = by_type.get("OrderFilled", [])
    if fl:
        n["status"] = "completed"
        n["output"] = [{k: p.get(k) for k in ("client_order_id", "purpose", "side", "qty", "price", "ts")} |
                       {"costs_total": (p.get("costs") or {}).get("total"),
                        "quote_ts": (p.get("evidence") or {}).get("quote_ts"),
                        "model": (p.get("evidence") or {}).get("model")} for e, p in fl]
        n["reason"] = f"{len(fl)} paper fill(s) recorded"
    elif sub:
        n["status"] = "waiting"
        n["reason"] = "Order submitted; no fill recorded yet (shown as Submitted until the ledger says otherwise)"
    elif scan["status"] == "RUNNING":
        n["status"], n["reason"] = "waiting", "Not reached yet (run in progress)"
    else:
        n["status"] = "skipped"
        n["reason"] = "Not reached: no paper order was submitted in this run"
    n6, n7, nn = nodes["6-position-monitor"], nodes["7-paper-exit"], nodes["notifier"]
    closed = by_type.get("PositionClosed", [])
    if trades:
        if closed:
            n6["status"] = "completed"
        else:
            n6["status"] = "running"
            n6["reason"] = "Monitoring the open position against its exit plan"
        ei = by_type.get("ExitIntent", [])
        if ei:
            e, p = ei[-1]
            n6["output"] = {"primary": p.get("primary"), "triggered": p.get("triggered"), "precedence": p.get("precedence"),
                            "observed_price": p.get("observed_price"), "trigger_price": p.get("trigger_price"),
                            "details": _small(p.get("details"))}
            n6["reason"] = f"Exit triggered by {p.get('primary')}"
        if closed:
            e, p = closed[-1]
            n7["status"] = "completed"
            n7["reason"] = _event_text("PositionClosed", p, e)
            n7["output"] = _small(p.get("result"), {"direction", "entry_side", "exit_side", "entry_avg", "exit_avg",
                                                     "closed_units", "gross_pnl", "costs", "net_pnl"})
        elif by_type.get("ExitClaimed"):
            n7["status"] = "running"
            n7["reason"] = "Exit claimed; closing fill not recorded yet"
        if by_type.get("ExitUnresolved"):
            n7["status"] = "error"
            n7["reason"] = "Exit unresolved: see the trade's exception"
        nn["status"] = "completed" if nn["inputs"] else "unknown"
    elif scan["status"] == "RUNNING":
        for x in (n6, n7, nn):
            x["status"], x["reason"] = "waiting", "Not reached yet (run in progress; no position opened so far)"
    else:
        for x, why in ((n6, "Idle: this run opened no position"), (n7, "Idle: no position to exit"),
                       (nn, "Nothing to announce: no position from this run")):
            x["status"], x["reason"] = "skipped", why
    # ---- where the run stopped
    if stop is not None and stop_agent in nodes:
        sn = nodes[stop_agent]
        if sn["status"] in ("not_reached", "completed", "unknown"):
            sn["status"] = "rejected"
        sn["reason"] = f"Stopped the run: {stop_payload.get('reason')}"
        sn["stop"] = {"stage": stop_payload.get("stage"), "reason": stop_payload.get("reason"),
                      "evidence": _small(stop_payload.get("evidence"))}
        after = False
        for a in ORDER[:ORDER.index("paper_broker")]:
            if after and nodes[a]["status"] == "not_reached":
                nodes[a]["status"] = "skipped"
                nodes[a]["reason"] = f"Not reached: the run stopped at {stop_agent}"
            if a == stop_agent:
                after = True
    # The real blocker. Verification and entry loop: entry rejects a verified candidate,
    # verification tries the next one, and when the list runs out VERIFICATION writes the
    # stop event. If any candidate passed verification and entry rejected it, the entry
    # agent was the blocker; say so, and keep the recorded stop event visible.
    effective_stop = stop_agent
    blocker_reason = None
    n_ver = len(by_type.get("CandidateVerified", []))
    if stop_agent == "4-desk-verification" and n_ver and rej and not sub:
        effective_stop = "5-futures-entry"
        groups = {}
        for _, rp in rej:
            key = _reason_key(rp.get("reason"))
            groups.setdefault(key, []).append(rp.get("symbol"))
        parts = [f"{k} ({', '.join(str(x) for x in v[:4])}{'…' if len(v) > 4 else ''})" for k, v in
                 sorted(groups.items(), key=lambda kv: -len(kv[1]))]
        blocker_reason = f"{n_ver} candidate(s) passed verification, then entry rejected them: " + "; ".join(parts[:3])
        nv = nodes["4-desk-verification"]
        n_fail = sum(1 for _, vp in by_type.get("VerificationResult", []) if vp.get("status") != "PASS")
        nv["status"] = "completed"
        nv["reason"] = (f"{n_ver} candidate(s) passed verification and {n_fail} failed. When no candidate was left "
                        "it recorded the run's stop event (the entry agent was the blocker).")
        ne = nodes["5-futures-entry"]
        ne["status"] = "rejected"
        ne["reason"] = f"Rejected every verified candidate: " + "; ".join(parts[:3])
        ne["stop"] = {"stage": "entry (effective)", "reason": blocker_reason,
                      "recorded_by": "4-desk-verification", "recorded_reason": stop_payload.get("reason")}
    # an agent whose input was consumed but who left no output and no failure: completed without output
    for a, n in nodes.items():
        if n.get("error"):
            n["status"] = "error"
            n["reason"] = f"Failed after {n['error']['attempts']} attempt(s): {n['error']['error']}"
        if n["status"] == "not_reached" and n["inputs"] and a not in ("6-position-monitor", "7-paper-exit"):
            n["status"] = "completed"
            n["reason"] = n.get("reason") or "Handled its input; no output event recorded"
        if n["status"] == "not_reached" and scan["status"] == "RUNNING":
            n["status"] = "waiting"
            mine = {i["event_id"] for i in n["inputs"]}
            ready = [e for e in evs if e["type"] in CONSUMES.get(a, ()) and e["event_id"] not in mine]
            n["reason"] = (f"Input ready ({ready[0]['type']} at {ready[0]['processed_time'][11:19]} IST), not processed yet"
                           if ready else "Waiting for an earlier agent (run in progress)")
        if n["status"] == "not_reached":
            n["status"] = "unknown"
            n["reason"] = n.get("reason") or "No record of this agent for this run"
        ins = [i["at"] for i in n["inputs"]]
        outs = [o["at"] for o in n["outputs"]]
        n["input_at"] = min(ins) if ins else None
        n["completed_at"] = max(outs) if outs else (max(i["consumed_at"] for i in n["inputs"]) if n["inputs"] else None)
        n["started_at"] = None          # not recorded: agents log decisions, not start times
        n["duration_s"] = None
        n["events"] = sorted([o["event_id"] for o in n["outputs"]] + [i["event_id"] for i in n["inputs"]])[:40]
        n["inputs"] = n["inputs"][:12]
        n["outputs"] = n["outputs"][:12]
    trade = _sf_trade(trades[0], orders, fills, by_type) if trades else None
    outcome = ("trade" if trades else "no_trade")
    if trades and not closed:
        outcome = "position_open"
    reason = (blocker_reason or stop_payload.get("reason") if stop else
              (f"Paper trade {trades[0]['trade_id']}" if trades else "Run in progress" if scan["status"] == "RUNNING"
               else "No stop reason recorded"))
    cand_syms = sorted({c.get("symbol") for c in (nodes["3-stock-screening"].get("candidates") or []) if c.get("symbol")})
    contract = (trade or {}).get("contract")
    return {"run_id": scan["scan_id"], "workflow": f"sf-{scan['mode']}", "horizon": scan["mode"],
            "market": "STOCKS", "instrument": "futures", "started": scan["started"], "updated": scan["updated"],
            "status": scan["status"], "outcome": outcome, "outcome_reason": reason,
            "stopped_at": effective_stop, "recorded_stop_by": stop_agent, "strategy": strategy, "symbols": cand_syms,
            "contract": contract, "nodes": nodes, "handoffs": handoffs, "timeline": timeline[:80], "trade": trade,
            "signal": {"direction": (trade or {}).get("direction"), "basis": "candidate direction (market signal)"}
            if trade else None}


def _sf_trade(t, orders, fills, by_type):
    b = _j(t.get("body"), {})
    tid = t["trade_id"]
    res = b.get("result") or {}
    fl = [{"fill_id": f["fill_id"], "side": f["side"], "purpose": f["purpose"], "qty": f["qty"], "price": f["price"],
           "ts": f["ts"], "costs_total": ((_j(f.get("body"), {}) or {}).get("costs") or {}).get("total")}
          for f in fills.get(tid, [])]
    od = [{"client_order_id": o["client_order_id"], "side": o["side"], "purpose": o["purpose"], "status": o["status"],
           "requested_qty": o["requested_qty"], "filled_qty": o["filled_qty"], "created": o["created"]}
          for o in orders.get(tid, [])]
    plan = b.get("exit_plan")
    return {"trade_id": tid, "status": t["status"], "direction": t["direction"],
            "underlying": t["underlying"], "contract": b.get("tradingsymbol"), "instrument_id": t["instrument_id"],
            "expiry": b.get("expiry"), "lots": b.get("lots"), "lot_size": b.get("lot_size"),
            "units": b.get("requested_qty"), "tick_size": b.get("tick_size"), "sector": b.get("sector"),
            "opened": t["opened"], "closed": t["closed"], "orders": od, "fills": fl,
            "entry_avg": res.get("entry_avg") or b.get("entry_avg"), "exit_avg": res.get("exit_avg"),
            "entry_side": res.get("entry_side"), "exit_side": res.get("exit_side"),
            "gross_pnl": res.get("gross_pnl"), "costs": res.get("costs"), "net_pnl": res.get("net_pnl"),
            "mtm": b.get("mtm"), "mark": b.get("mark"), "mark_at": b.get("mark_at"),
            "exit_reason": (b.get("exit") or {}).get("reason"), "exit_plan": _small(plan),
            "plan_history": _small(b.get("plan_history")), "config_version": t["config_version"],
            "signal_bar": (b.get("candidate") or {}).get("bar_ts"),
            "pnl_basis": "net of recorded estimated costs" if res.get("costs") is not None else "costs not recorded"}


# ====================================================================== index options paper book

PB_AGENTS = [
    ("options-view", "Options view",
     "Rule-based market view for the index (quant/regime.py via /api/options_view): direction call, odds as shares "
     "of 100 (not calibrated probabilities) and matching strategy cards priced on the live chain."),
    ("card-selection", "Strategy card choice",
     "paper_book.choose(): takes the top card that sizes to at least one lot within the risk limit "
     "(the leading side's card, marked weak, when the view is unclear)."),
    ("entry-intraday", "Entry: intraday book", "paper_book.open_trade() for the intraday book (target/stop, else 15:15 the same day)."),
    ("entry-hold", "Entry: hold book", "paper_book.open_trade() for the hold book (target/stop, else 15:15 on expiry day)."),
    ("marking", "Marking", "paper_book.mark_pnl() once a minute at chain mid prices; the latest mark is kept."),
    ("exit", "Exit", "paper_book.exit_reason() / close_trade(): target, stop or time; P&L after estimated costs."),
]
PB_EDGES = [("options-view", "card-selection", "index view", "call"),
            ("card-selection", "entry-intraday", "chosen card", "call"),
            ("card-selection", "entry-hold", "chosen card", "call"),
            ("entry-intraday", "marking", "open trade", "ledger"), ("entry-hold", "marking", "open trade", "ledger"),
            ("marking", "exit", "latest mark", "call")]


def pb_runs(p, und):
    try:
        with open(p["paper_book"], encoding="utf-8") as f:
            st = json.load(f)
    except (OSError, ValueError):
        return [], {"available": False, "reason": "data/paper_book.json not found on this machine"}
    trades = [t for t in st.get("trades") or [] if t.get("underlying") == und]
    skips = [s for s in st.get("skips") or [] if s.get("underlying") == und]
    dates = sorted({t["date"] for t in trades} | {s["date"] for s in skips}, reverse=True)
    runs = []
    for d in dates:
        day = [t for t in trades if t["date"] == d]
        sk = next((s for s in skips if s["date"] == d), None)
        runs.append(_pb_run(und, d, day, sk, trades))
    return runs, {"available": True, "trades": len(trades), "skips": len(skips)}


def _pb_run(und, d, day, skip, all_trades):
    nodes = {a: {"status": "unknown", "conditions": [], "events": []} for a, _, _ in PB_AGENTS}
    timeline = []
    t0 = day[0] if day else None
    if t0:
        nodes["options-view"].update(status="completed", reason=f"View: {t0.get('view')} (lean {t0.get('lean')})",
                                     output={"call": t0.get("view"), "lean": t0.get("lean"), "odds": t0.get("odds"),
                                             "odds_note": "scores turned into shares of 100, not calibrated probabilities",
                                             "vol_state": t0.get("vol"), "weak": t0.get("weak")},
                                     completed_at=None, note="the view's own computation time is not recorded; "
                                                             "this is the snapshot stored with the trade")
        nodes["card-selection"].update(status="completed",
                                       reason=f"Chose {t0.get('label')} ({t0.get('lots')} lot(s))"
                                              + (" from the leading side because the view was unclear" if t0.get("weak") else ""),
                                       output={"card": t0.get("key"), "label": t0.get("label"), "lots": t0.get("lots"),
                                               "lot_size": t0.get("lot_size"), "max_loss_rs": t0.get("max_loss_rs"),
                                               "max_profit_rs": t0.get("max_profit_rs"), "legs": t0.get("legs")})
        timeline.append({"at": t0.get("opened"), "agent": "card-selection", "text": f"Card chosen: {t0.get('label')}"})
    elif skip:
        nodes["options-view"].update(status="unknown", reason="Not recorded for a skipped day")
        nodes["card-selection"].update(status="rejected", reason=f"No entry: {skip.get('reason')}",
                                       output={"final": skip.get("final")})
        timeline.append({"at": None, "agent": "card-selection",
                         "text": f"No entry ({'final' if skip.get('final') else 'not final yet'}): {skip.get('reason')}"})
        for a in ("entry-intraday", "entry-hold", "marking", "exit"):
            nodes[a].update(status="skipped", reason="Not reached: no card was chosen")
    for book in ("intraday", "hold"):
        a = f"entry-{book}"
        t = next((x for x in day if x["book"] == book), None)
        if t:
            nodes[a].update(status="completed", completed_at=t.get("opened"), trade_id=t.get("id"),
                            reason=f"Paper entry #{t['id']} at {t.get('opened', '')[11:16]} IST",
                            output={"legs": t.get("legs"), "lots": t.get("lots"), "target_rs": t.get("target_rs"),
                                    "stop_rs": t.get("stop_rs"), "costs_rs": t.get("costs_rs"), "expiry": t.get("expiry")})
            timeline.append({"at": t.get("opened"), "agent": a, "text": f"{book} book: entry #{t['id']} {t.get('label')} "
                                                                          f"x{t.get('lots')}"})
        elif t0:
            blocker = next((x for x in all_trades if x["book"] == book and x["date"] < d
                            and (x.get("closed") is None or x["closed"][:10] >= d)), None)
            nodes[a].update(status="skipped",
                            reason=(f"No entry: hold trade #{blocker['id']} in this book was still open "
                                    f"(derived from the ledger)") if blocker else
                            "No entry recorded for this book on this date; the step's reason is not persisted")
    opens = [t for t in day if t.get("status") == "open"]
    closed = [t for t in day if t.get("status") == "closed"]
    if day:
        last_marks = [t.get("mark") for t in day if t.get("mark")]
        nodes["marking"].update(status="running" if opens else "completed",
                                reason=("Marking open trade(s) every minute" if opens else "Marking ended at exit"),
                                output={"latest_marks": [{"trade_id": t["id"], "book": t["book"], **(t.get("mark") or {})}
                                                         for t in day]},
                                note="only the latest mark is stored, not the minute-by-minute history")
        if closed:
            nodes["exit"].update(status="completed" if not opens else "running",
                                 reason="; ".join(f"#{t['id']} {t['book']}: {t.get('exit_reason')} at "
                                                  f"{(t.get('closed') or '')[11:16]} IST, net {t.get('pnl_rs')} Rs" for t in closed),
                                 completed_at=max(t.get("closed") or "" for t in closed))
            for t in closed:
                timeline.append({"at": t.get("closed"), "agent": "exit",
                                 "text": f"{t['book']} book: exit #{t['id']} {t.get('exit_reason')}, net {t.get('pnl_rs')} Rs"})
        else:
            nodes["exit"].update(status="waiting", reason="Exit conditions not met yet")
    timeline.sort(key=lambda x: x["at"] or "")
    trade_objs = [_pb_trade(t, und) for t in day]
    outcome = "no_trade" if not day else ("position_open" if opens else "trade")
    return {"run_id": f"pb:{und}:{d}", "workflow": f"pb-{und}", "horizon": "intraday+hold", "market": und,
            "instrument": "options", "started": (t0 or {}).get("opened") or f"{d}T09:30:00+05:30", "updated": None,
            "status": "OPEN" if opens else "DONE", "outcome": outcome,
            "outcome_reason": (skip or {}).get("reason") if not day else f"{len(day)} paper trade(s)",
            "strategy": {"name": f"Paper book: {(t0 or {}).get('label') or 'no card'}",
                         "version": "rules in tracking/paper_book.py (not versioned)"},
            "contract": ", ".join(f"{l['strike']:g}{l['kind']} {l['expiry']} x{l['qty']:+d}" for l in (t0 or {}).get("legs") or []) or None,
            "nodes": nodes, "handoffs": [], "timeline": timeline, "trades": trade_objs,
            "trade": trade_objs[0] if trade_objs else None,
            "signal": {"direction": (t0 or {}).get("view"), "basis": "options view call (market signal)"} if t0 else None,
            "handoff_note": "This workflow is one function the publisher runs every minute. It records outcomes "
                            "(trades and skip reasons), not hand-offs, so its lines are configured links only."}


def _pb_trade(t, und):
    legs = [{"contract": f"{und} {l['expiry']} {l['strike']:g} {l['kind']}",
             "side": "SELL" if l["qty"] < 0 else "BUY", "position": "short" if l["qty"] < 0 else "long",
             "qty_lots_per_unit": l["qty"], "entry_premium": l["entry"], "expiry": l["expiry"],
             "strike": l["strike"], "type": l["kind"]} for l in t.get("legs") or []]
    return {"trade_id": f"pb-{t['id']}", "book": t["book"], "status": t["status"], "label": t.get("label"),
            "underlying": und, "contract": ", ".join(x["contract"] for x in legs), "legs": legs,
            "direction": t.get("view"), "lots": t.get("lots"), "lot_size": t.get("lot_size"),
            "opened": t.get("opened"), "closed": t.get("closed"), "exit_reason": t.get("exit_reason"),
            "target_rs": t.get("target_rs"), "stop_rs": t.get("stop_rs"), "costs": t.get("costs_rs"),
            "gross_pnl": t.get("pnl_gross_rs"), "net_pnl": t.get("pnl_rs"), "mark": t.get("mark"),
            "fills": [], "fills_note": "the paper book records entry premiums and the exit time, not separate fill events",
            "pnl_basis": "net of estimated costs (catalogue fees + slippage)"}


# ====================================================================== NIFTY intraday straddle journal

DT_AGENTS = [
    ("session-data", "Session data", "Collected option-chain minutes for the session (collector parquet)."),
    ("entry-rule", "Entry rule", "daytrade.py: the session's structure at the entry minute, priced at the recorded credit."),
    ("stop-target", "Stop / target", "daytrade.py: stop and target levels from the credit; checked against later minutes."),
    ("exit-scoring", "Exit and scoring", "daytrade.py: exit reason, P&L after fees, and the move attribution."),
]
DT_EDGES = [("session-data", "entry-rule", "session minutes", "call"), ("entry-rule", "stop-target", "credit", "call"),
            ("stop-target", "exit-scoring", "exit", "call")]


def dt_runs(p, und="NIFTY", limit=40):
    try:
        with open(p["journal"], encoding="utf-8") as f:
            rows = [r for r in csv.DictReader(f) if (r.get("underlying") or "NIFTY") == und]
    except OSError:
        return [], {"available": False, "reason": "data/journal/intraday_trades_v2.csv not found on this machine"}
    rows.sort(key=lambda r: r.get("date") or "", reverse=True)
    return [_dt_run(und, r) for r in rows[:limit]], {"available": True, "rows": len(rows)}


def _num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def _dt_run(und, r):
    d = r.get("date")
    st = (r.get("status") or "").lower()
    nodes = {a: {"status": "unknown", "conditions": [], "events": []} for a, _, _ in DT_AGENTS}
    nodes["session-data"].update(status="completed", reason=f"Session {d}, expiry {r.get('expiry')} ({r.get('dte')} DTE)",
                                 output={"quality_flags": r.get("quality_flags"), "sample_eligible": r.get("sample_eligible"),
                                         "lot_source": r.get("lot_source")})
    nodes["entry-rule"].update(status="completed" if r.get("credit") else "rejected",
                               reason=(f"{r.get('structure')} at ATM {r.get('atm')} for a credit of {r.get('credit')} pts"
                                       if r.get("credit") else "No entry recorded"),
                               output={k: r.get(k) for k in ("entry", "atm", "structure", "credit", "implied_sigma",
                                                             "richness", "richness_pct", "cost_model")},
                               conditions=[{"name": "implied vs trailing realised", "observed": r.get("richness"),
                                            "result": "RECORDED"}] if r.get("richness") else [])
    nodes["stop-target"].update(status="completed" if r.get("exit") else ("running" if st == "open" else "unknown"),
                                output={k: r.get(k) for k in ("stop_level", "target_level", "mae_pct")},
                                reason=f"Stop {r.get('stop_level')}, target {r.get('target_level') or 'none (off by default)'}")
    if r.get("exit"):
        nodes["exit-scoring"].update(status="completed",
                                     reason=f"Exit {r.get('exit_reason')} at {r.get('exit')}: net {r.get('net_rs')} Rs after {r.get('fees_rs')} Rs fees",
                                     output={k: r.get(k) for k in ("exit", "exit_reason", "cover", "pnl_pts", "fees_rs",
                                                                   "net_rs", "decay_pts", "direction_pts", "vol_pts")})
    else:
        nodes["exit-scoring"].update(status="waiting" if st == "open" else "unknown", reason="No exit recorded yet")
    trade = {"trade_id": f"dt-{und}-{d}", "status": st or "unknown", "contract": f"{und} {r.get('expiry')} "
             f"{r.get('atm')} {r.get('structure')}", "legs": [], "direction": None, "lots": 1, "lot_size": r.get("lot"),
             "opened": f"{d}T{r.get('entry') or ''}" if r.get("entry") and ":" in (r.get("entry") or "") else d,
             "closed": None, "exit_reason": r.get("exit_reason"), "costs": _num(r.get("fees_rs")),
             "net_pnl": _num(r.get("net_rs")), "entry_premium_pts": _num(r.get("credit")),
             "fills": [], "fills_note": "the journal scores one structure per session from recorded minutes; no order events",
             "pnl_basis": "net of fees (fees_rs)"} if r.get("credit") else None
    return {"run_id": f"dt:{und}:{d}", "workflow": f"dt-{und}", "horizon": "intraday", "market": und,
            "instrument": "options", "started": f"{d}T09:15:00+05:30", "status": st.upper() or "UNKNOWN",
            "outcome": "trade" if r.get("credit") else "no_trade",
            "outcome_reason": r.get("exit_reason") or st, "contract": trade and trade["contract"],
            "strategy": {"name": f"Intraday journal: {r.get('structure')}", "version": f"cost model {r.get('cost_model') or '—'}"},
            "nodes": nodes, "handoffs": [], "timeline": [
                {"at": f"{d}", "agent": "entry-rule", "text": nodes["entry-rule"]["reason"]},
                {"at": f"{d}", "agent": "exit-scoring", "text": nodes["exit-scoring"]["reason"]}],
            "trade": trade, "trades": [trade] if trade else [], "signal": None,
            "handoff_note": "One function (daytrade.py) computes the whole row from the session's minutes; "
                            "there are no agent hand-offs to show."}



# ====================================================================== index options agents (tracking/oa_agents.py)

OA_AGENTS = [
    ("scheduler", "Scheduler", "Starts one attempt per index each minute between 09:30 and 15:00 until the index has today's trade."),
    ("1-market-data", "Market data", "Gathers the index bars, option chain levels, PCR, VIX percentile, F&O breadth and money flow, "
                                     "and the priced strategy catalogue (the Options page's inputs)."),
    ("2-direction", "Direction", "Scores trend, opening range, breadth, money flow and OI flow and combines them (quant/regime.direction)."),
    ("3-volatility", "Volatility", "Classifies volatility from the VIX percentile and whether premium is rich or cheap (regime.vol_state)."),
    ("4-range", "Range", "Scores how range-bound the day is from the option walls and the range used (regime.sideways_score)."),
    ("5-view", "View", "Joins direction, range and volatility into odds and a call: up, down, sideways or unclear "
                       "(odds are shares of 100, not probabilities)."),
    ("6-strategy-selection", "Strategy selection", "Ranks the playbook's loss-capped strategies for the view and sizes them "
                                                   "to the 1% risk and 50% margin rules (regime.pick)."),
    ("7-card-choice", "Card choice", "Takes the top card that sizes to at least one lot (paper_book.choose); the leading side's "
                                     "card, marked weak, when the view is unclear."),
    ("8-entry-intraday", "Entry: intraday book", "Opens the intraday paper position (target, stop, else 15:15 the same day)."),
    ("8-entry-hold", "Entry: hold book", "Opens the hold paper position (target, stop, else 15:15 on expiry day)."),
    ("9-position-monitor", "Position monitor", "Marks each open position at chain mids every minute and checks target, stop and time."),
    ("10-paper-exit", "Paper exit", "Closes the paper position and records the exit and P&L after estimated costs."),
]
OA_EDGES = [("scheduler", "1-market-data", "RunRequested", "event"),
            ("1-market-data", "2-direction", "MarketDataReady", "event"),
            ("1-market-data", "3-volatility", "MarketDataReady", "event"),
            ("2-direction", "4-range", "DirectionScored", "event"),
            ("4-range", "5-view", "RangeAssessed", "event"),
            ("3-volatility", "5-view", "VolatilityAssessed", "event"),
            ("5-view", "6-strategy-selection", "ViewFormed", "event"),
            ("6-strategy-selection", "7-card-choice", "StrategiesRanked", "event"),
            ("7-card-choice", "8-entry-intraday", "CardChosen", "event"),
            ("7-card-choice", "8-entry-hold", "CardChosen", "event"),
            ("8-entry-intraday", "9-position-monitor", "PositionOpened (trades table, polled)", "poll"),
            ("8-entry-hold", "9-position-monitor", "PositionOpened (trades table, polled)", "poll"),
            ("9-position-monitor", "10-paper-exit", "ExitIntent", "event")]
OA_ORDER = [a[0] for a in OA_AGENTS]
OA_CONSUMES = {"1-market-data": ("RunRequested",), "2-direction": ("MarketDataReady",), "3-volatility": ("MarketDataReady",),
               "4-range": ("DirectionScored",), "5-view": ("RangeAssessed", "VolatilityAssessed"),
               "6-strategy-selection": ("ViewFormed",), "7-card-choice": ("StrategiesRanked",),
               "8-entry-intraday": ("CardChosen",), "8-entry-hold": ("CardChosen",), "10-paper-exit": ("ExitIntent",)}
OA_STAGE = {"market_data": "1-market-data", "view": "5-view", "card_choice": "7-card-choice"}


def oa_runs(p, und, limit=30, only=None):
    c = _ro(p["options_db"])
    if c is None:
        return [], {"available": False, "reason": "the options agents have not run yet (no agents.db)"}
    try:
        if only:
            scans = [dict(r) for r in c.execute("SELECT * FROM scans WHERE scan_id=?", (only,))]
        else:
            scans = [dict(r) for r in c.execute("SELECT * FROM scans WHERE mode=? ORDER BY started DESC LIMIT ?", (und, limit))]
            have = {x["scan_id"] for x in scans}
            scans += [dict(r) for r in c.execute("SELECT * FROM scans WHERE mode=? AND status='ENTERED' ORDER BY started DESC "
                                                  "LIMIT 40", (und,)) if r["scan_id"] not in have]
        runs = []
        for sc in scans:
            trades = [dict(r) for r in c.execute("SELECT * FROM trades WHERE scan_id=?", (sc["scan_id"],))]
            tids = [t["trade_id"] for t in trades]
            q = f" OR trade_id IN ({','.join('?' * len(tids))})" if tids else ""
            evs = [dict(r) for r in c.execute(f"SELECT * FROM events WHERE scan_id=?{q} ORDER BY seq", [sc["scan_id"]] + tids)]
            cons = {}
            for e in evs:
                for r in c.execute("SELECT consumer, at FROM consumed WHERE event_id=?", (e["event_id"],)):
                    cons.setdefault(e["event_id"], []).append(dict(r))
            fails = {}
            for e in evs:
                for r in c.execute("SELECT consumer, attempts, last_error FROM failures WHERE event_id=?", (e["event_id"],)):
                    fails.setdefault(e["event_id"], []).append(dict(r))
            fills = {t: [dict(r) for r in c.execute("SELECT * FROM fills WHERE trade_id=? ORDER BY ts", (t,))] for t in tids}
            orders = {t: [dict(r) for r in c.execute("SELECT * FROM orders WHERE trade_id=?", (t,))] for t in tids}
            cv = sc.get("config_version")
            cfg = c.execute("SELECT body FROM configs WHERE version=?", (cv,)).fetchone() if cv else None
            cfg = _j(cfg["body"], {}) if cfg else {}
            runs.append(_oa_run(und, sc, evs, cons, fails, trades, fills, orders, cfg))
        runs.sort(key=lambda r: r["started"] or "", reverse=True)
        return runs, {"available": True, "runs": len(runs)}
    finally:
        c.close()


def _oa_run(und, sc, evs, cons, fails, trades, fills, orders, cfg):
    nodes = {a: {"status": "not_reached", "outputs": [], "inputs": [], "conditions": [], "events": []} for a in OA_ORDER}
    handoffs, timeline, by = [], [], {}
    for e in evs:
        pl = _j(e["payload"], {})
        by.setdefault(e["type"], []).append((e, pl))
        prod = e["producer"]
        ref = {"event_id": e["event_id"], "type": e["type"], "at": e["processed_time"], "from": prod}
        timeline.append({"event_id": e["event_id"], "type": e["type"], "at": e["processed_time"], "agent": prod,
                         "chip": call_chip(e["type"], pl),
                         "trade_id": e["trade_id"], "text": _oa_text(e["type"], pl)})
        if prod in nodes:
            nodes[prod]["outputs"].append(ref)
        for k in cons.get(e["event_id"], []):
            if k["consumer"] in nodes:
                nodes[k["consumer"]]["inputs"].append(dict(ref, consumed_at=k["at"]))
                handoffs.append({"from": prod, "to": k["consumer"], "event_id": e["event_id"], "type": e["type"],
                                 "at": k["at"], "evidence": "consumed"})
        for f in fails.get(e["event_id"], []):
            if f["consumer"] in nodes:
                nodes[f["consumer"]]["error"] = {"attempts": f["attempts"], "error": (f["last_error"] or "")[:400]}
    opened = {e["trade_id"]: e for e, _ in by.get("PositionOpened", [])}
    for e, _ in by.get("ExitIntent", []):
        if e["trade_id"] in opened:
            o = opened[e["trade_id"]]
            handoffs.append({"from": o["producer"], "to": "9-position-monitor", "event_id": o["event_id"],
                             "type": "PositionOpened", "at": e["processed_time"], "evidence": "trade_id", "link": e["trade_id"]})

    def last(t):
        x = by.get(t)
        return x[-1][1] if x else None

    nodes["scheduler"]["status"] = "completed" if by.get("RunRequested") else "unknown"
    md = last("MarketDataReady")
    if md:
        i = md.get("inputs") or {}
        nodes["1-market-data"].update(status="completed", reason=f"Inputs gathered for {und} (session {md.get('session')}, "
                                                                f"expiry {i.get('expiry')}, {md.get('catalogue_count')} priced strategies)",
                                      output={k: i.get(k) for k in ("index_symbol", "last", "prev_close", "ret_pct", "or_low",
                                                                    "or_high", "day_low", "day_high", "support", "resistance",
                                                                    "pcr_oi", "pcr_oi_change", "vix_pct", "rich_ratio",
                                                                    "breadth_ratio", "flow_ratio", "expiry", "dte", "lot", "as_of")},
                                      note="breadth and money flow are the NSE F&O universe, shared by all three indices")
    di = last("DirectionScored")
    if di:
        nodes["2-direction"].update(status="completed", reason=f"Direction score {di.get('score')}",
                                    conditions=[{"name": x["name"], "observed": x["value"], "op": "weight",
                                                 "threshold": x["weight"], "result": "USED" if x["used"] else "MISSING"}
                                                for x in di.get("inputs") or []],
                                    output={"score": di.get("score"), "raw_inputs": di.get("raw")})
    vo = last("VolatilityAssessed")
    if vo:
        v = vo.get("vol") or {}
        nodes["3-volatility"].update(status="completed", reason=f"Volatility {v.get('state')}, premium {v.get('premium')}",
                                     conditions=[{"name": "VIX one-year percentile", "observed": vo.get("vix_pct"),
                                                  "op": "low < 0.33, high > 0.67", "result": str(v.get("state")).upper()},
                                                 {"name": "premium vs fair straddle (ratio)", "observed": vo.get("rich_ratio"),
                                                  "op": "rich > 1.05, cheap < 0.95", "result": str(v.get("premium")).upper()}])
    rg = last("RangeAssessed")
    if rg:
        nodes["4-range"].update(status="completed", reason=f"Sideways score {rg.get('sideways_score')}",
                                conditions=[{"name": "price inside the option walls", "observed":
                                             f"{rg.get('ref')} vs support {rg.get('support')} / resistance {rg.get('resistance')}",
                                             "result": {True: "INSIDE", False: "OUTSIDE"}.get(rg.get("inside_walls"), "UNAVAILABLE")},
                                            {"name": "share of the day's expected range used", "observed": rg.get("range_used"),
                                             "result": "RECORDED"}])
    vw = last("ViewFormed")
    if vw:
        nodes["5-view"].update(status="completed", reason=f"Call {vw.get('call')} (lean {vw.get('lean')})",
                               output={"odds": vw.get("odds"), "call": vw.get("call"), "lean": vw.get("lean"),
                                       "direction_score": vw.get("direction_score"), "sideways_score": vw.get("sideways_score"),
                                       "vol_state": vw.get("vol_state"), "note": vw.get("note")})
    sr = last("StrategiesRanked")
    if sr:
        cards = sr.get("cards") or []
        nodes["6-strategy-selection"].update(
            status="completed" if cards else "rejected",
            reason=(f"{len(cards)} strategy card(s) for a {sr.get('side')} view, vol {sr.get('vol_state')}"
                    + (" (weak lead: the view was unclear)" if sr.get("weak") else "")) if cards else "No card fits this view",
            output=[{"label": x.get("label"), "lots": (x.get("sizing") or {}).get("lots"),
                     "max_loss_rs": x.get("max_loss_rs"), "max_profit_rs": x.get("max_profit_rs"),
                     "sizing_note": (x.get("sizing") or {}).get("reason"), "why": x.get("why")} for x in cards])
    cc = last("CardChosen")
    if cc:
        cd = cc.get("card") or {}
        nodes["7-card-choice"].update(status="completed", reason=f"Chose {cd.get('label')} x{(cd.get('sizing') or {}).get('lots')}"
                                      + (" (weak lead)" if cc.get("weak") else ""),
                                      output={"card": cd.get("key"), "label": cd.get("label"), "legs": cd.get("legs"),
                                              "sizing": cd.get("sizing")})
    for book in ("intraday", "hold"):
        a = f"8-entry-{book}"
        op = next((pl for e, pl in by.get("PositionOpened", []) if pl.get("book") == book), None)
        sk = next((pl for e, pl in by.get("EntrySkipped", []) if pl.get("book") == book), None)
        if op:
            nodes[a].update(status="completed", reason=f"Opened {op.get('label')} x{op.get('lots')} (target {op.get('target_rs')}, "
                                                       f"stop {op.get('stop_rs')} Rs)", output=op)
        elif sk:
            nodes[a].update(status="skipped", reason=f"No entry: {sk.get('reason')} ({sk.get('blocker')})", output=sk)
    stop = by.get("RunStopped")
    if stop:
        e, pl = stop[-1]
        sa = e["producer"]
        if sa in nodes:
            nodes[sa]["status"] = "rejected"
            nodes[sa]["reason"] = f"Stopped the run: {pl.get('reason')}" + ("" if pl.get("final") else " (retried next minute)")
            nodes[sa]["stop"] = pl
            after = False
            for a in OA_ORDER[:OA_ORDER.index("9-position-monitor")]:
                if after and nodes[a]["status"] == "not_reached":
                    nodes[a].update(status="skipped", reason=f"Not reached: the run stopped at {sa}")
                if a == sa:
                    after = True
    open_t = [t for t in trades if t["status"] == "OPEN"]
    if trades:
        ei = last("ExitIntent")
        if open_t:
            nodes["9-position-monitor"].update(status="running", reason="Marking open paper position(s) every minute")
        if ei:
            nodes["9-position-monitor"].update(status="running" if open_t else "completed",
                                               reason=f"Exit triggered: {ei.get('reason')}", output=ei)
        pc = by.get("PositionClosed")
        if pc:
            nodes["10-paper-exit"].update(status="running" if open_t else "completed",
                                          reason="; ".join(f"{pl.get('reason')}: net {pl.get('pnl_rs')} Rs after {pl.get('costs_rs')} Rs costs"
                                                           for _, pl in pc))
        elif open_t:
            nodes["10-paper-exit"].update(status="waiting", reason="Exit conditions not met yet")
    elif sc["status"] != "RUNNING":
        for a, why in (("9-position-monitor", "Idle: this run opened no position"), ("10-paper-exit", "Idle: nothing to exit")):
            if nodes[a]["status"] == "not_reached":
                nodes[a].update(status="skipped", reason=why)
    for a, n in nodes.items():
        if n.get("error"):
            n["status"] = "error"
            n["reason"] = f"Failed after {n['error']['attempts']} attempt(s): {n['error']['error']}"
        if n["status"] == "not_reached" and sc["status"] == "RUNNING":
            mine = {i["event_id"] for i in n["inputs"]}
            ready = [e for e in evs if e["type"] in OA_CONSUMES.get(a, ()) and e["event_id"] not in mine]
            n["status"] = "waiting"
            n["reason"] = (f"Input ready ({ready[0]['type']} at {ready[0]['processed_time'][11:19]} IST), not processed yet"
                           if ready else "Waiting for an earlier agent (run in progress)")
        if n["status"] == "not_reached":
            n.update(status="unknown", reason=n.get("reason") or "No record of this agent for this run")
        ins = [i["at"] for i in n["inputs"]]
        outs = [o["at"] for o in n["outputs"]]
        n["input_at"] = min(ins) if ins else None
        n["completed_at"] = max(outs) if outs else (max(i["consumed_at"] for i in n["inputs"]) if n["inputs"] else None)
        n["started_at"], n["duration_s"] = None, None
        n["events"] = sorted([o["event_id"] for o in n["outputs"]] + [i["event_id"] for i in n["inputs"]])[:40]
        n["inputs"], n["outputs"] = n["inputs"][:12], n["outputs"][:12]
    tobjs = [_oa_trade(t, fills.get(t["trade_id"], []), orders.get(t["trade_id"], [])) for t in trades]
    body = _j(sc.get("body"), {}) or {}
    outcome = "no_trade" if not trades else ("position_open" if open_t else "trade")
    return {"run_id": sc["scan_id"], "workflow": f"oa-{und}", "horizon": "intraday+hold", "market": und,
            "instrument": "options", "started": sc["started"], "updated": sc["updated"], "status": sc["status"],
            "outcome": outcome, "outcome_reason": body.get("reason") if not trades else f"{len(trades)} paper trade(s)",
            "stopped_at": next((e["producer"] for e, _ in by.get("RunStopped", [])), None),
            "strategy": {"name": cfg.get("label") or "paper-book rules as agents", "version":
                         f"{cfg.get('rules_version', '—')} · config v{sc.get('config_version')}"},
            "symbols": [], "contract": tobjs[0]["contract"] if tobjs else None,
            "nodes": nodes, "handoffs": handoffs, "timeline": timeline[:80], "trades": tobjs,
            "trade": tobjs[0] if tobjs else None,
            "signal": {"direction": (vw or {}).get("call"), "basis": "options view call (market signal)"} if vw else None}


def _oa_text(t, p):
    return {"RunRequested": "Run requested",
            "MarketDataReady": f"Market data ready ({p.get('catalogue_count')} priced strategies)",
            "DirectionScored": f"Direction score {p.get('score')}",
            "VolatilityAssessed": f"Volatility {(p.get('vol') or {}).get('state')}, premium {(p.get('vol') or {}).get('premium')}",
            "RangeAssessed": f"Sideways score {p.get('sideways_score')}",
            "ViewFormed": f"View: {p.get('call')} (lean {p.get('lean')})",
            "StrategiesRanked": f"{len(p.get('cards') or [])} card(s) ranked for {p.get('side')}",
            "CardChosen": f"Card chosen: {(p.get('card') or {}).get('label')}",
            "EntryOrderSubmitted": f"Paper order {p.get('side')} {p.get('units')} {p.get('contract')}",
            "OrderFilled": f"Paper fill {p.get('purpose')} {p.get('side')} {p.get('qty')} {p.get('contract')} @ {p.get('price')}",
            "PositionOpened": f"{p.get('book')} book opened {p.get('label')} x{p.get('lots')}",
            "EntrySkipped": f"{p.get('book')} book: no entry, {p.get('reason')}",
            "ExitIntent": f"Exit triggered: {p.get('reason')}",
            "PositionClosed": f"Position closed ({p.get('reason')}): net {p.get('pnl_rs')} Rs",
            "RunStopped": f"Run stopped at {p.get('stage')}: {p.get('reason')}"}.get(t, t)


def _oa_trade(t, fills, orders):
    b = _j(t.get("body"), {}) or {}
    pb = b.get("pb") or {}
    und = t["underlying"]
    legs = [{"contract": f"{und} {l['expiry']} {l['strike']:g} {l['kind']}", "side": "SELL" if l["qty"] < 0 else "BUY",
             "position": "short" if l["qty"] < 0 else "long", "entry_premium": l["entry"], "expiry": l["expiry"],
             "strike": l["strike"], "type": l["kind"]} for l in pb.get("legs") or []]
    return {"trade_id": t["trade_id"], "book": t["mode"], "status": t["status"].lower(), "label": pb.get("label"),
            "underlying": und, "contract": ", ".join(x["contract"] for x in legs), "legs": legs,
            "direction": t["direction"], "lots": pb.get("lots"), "lot_size": pb.get("lot_size"),
            "opened": t["opened"], "closed": t["closed"], "exit_reason": pb.get("exit_reason"),
            "target_rs": pb.get("target_rs"), "stop_rs": pb.get("stop_rs"), "costs": pb.get("costs_rs"),
            "gross_pnl": pb.get("pnl_gross_rs"), "net_pnl": pb.get("pnl_rs"), "mark": pb.get("mark"),
            "mark_history": (b.get("mark_history") or [])[-400:],
            "fills": [{"fill_id": f["fill_id"], "side": f["side"], "purpose": f["purpose"], "qty": f["qty"],
                       "price": f["price"], "ts": f["ts"], "contract": (_j(f.get("body"), {}) or {}).get("contract"),
                       "model": (_j(f.get("body"), {}) or {}).get("model")} for f in fills],
            "orders": [{"client_order_id": o["client_order_id"], "side": o["side"], "purpose": o["purpose"],
                        "status": o["status"], "requested_qty": o["requested_qty"], "filled_qty": o["filled_qty"]}
                       for o in orders],
            "pnl_basis": "net of estimated costs (catalogue fees + slippage), as the paper book"}

# ====================================================================== capability map + desk

def _cap(ok, detail, kind=None):
    return {"ok": ok, "status": kind or ("verified" if ok else "missing"), "detail": detail}


def capabilities(p, m, sf_meta, pb_meta, dt_meta, sf_all, oa_meta=None):
    oa_meta = oa_meta or {}
    cn = {u: contracts(m, u) for u in ("NIFTY", "BANKNIFTY", "SENSEX")}
    ds = {u: data_status(p, "bars_1m", u) for u in ("NIFTY", "BANKNIFTY", "SENSEX")}
    idx = data_status(p, "stocks_1m", "IDXFUT")
    stk = data_status(p, "stocks_1m", "STKFUT")
    src = f"instrument master {m.get('_file')}" if m else "no instrument master on this machine"
    out = {}
    for u in ("NIFTY", "BANKNIFTY", "SENSEX"):
        f = cn[u]["futures"]
        out[f"{u}:futures"] = {
            "contract": _cap(bool(f), f"{f['tradingsymbol']} ({f['segment']}, expiry {f['expiry']}, lot {f['lot_size']}, "
                                      f"tick {f['tick_size']}) from {src}" if f else
                                      f"no {u} index future in the collected universe ({src})"),
            "market_data": _cap(bool(f) and idx["status"] != "missing",
                                f"{idx['label']} (stocks_1m/IDXFUT)" if f else "not collected"),
            "strategy": _cap(False, "no strategy trades index futures" + (
                "; the NIFTY future is an input (VWAP proxy) to the stock-futures Market regime agent" if u == "NIFTY" else "")),
            "agent_decisions": _cap(u == "NIFTY" and sf_meta.get("available", False),
                                    "used by 1-market-regime in every stock-futures scan" if u == "NIFTY"
                                    else "no agent evaluates it", "input-only" if u == "NIFTY" else None),
            "paper_execution": _cap(False, "the paper engine trades stock futures (FUTSTK) only"),
        }
        o = cn[u]["options"]
        traded = u in ("NIFTY", "BANKNIFTY")
        oam = oa_meta.get(u) or {}
        out[f"{u}:options"] = {
            "contract": _cap(bool(o), f"{o['contracts']} contracts on {o['segment']}, expiries {', '.join(o['expiries'][:3])}, "
                                      f"lot {o['lot_size']}; tick size not in the master" if o else f"no {u} options in {src}"),
            "market_data": _cap(ds[u]["status"] != "missing", f"{ds[u]['label']} (bars_1m/{u})"),
            "strategy": _cap(True, "options agents (tracking/oa_agents.py, paper-book rules)" + (
                ", the old paper book" if traded else "") + (" and the intraday straddle journal" if u == "NIFTY" else "")),
            "agent_decisions": _cap(bool(oam.get("runs")) or (traded and bool(pb_meta.get(u, {}).get("trades"))),
                                    f"{oam.get('runs', 0)} options-agent run(s)"
                                    + (f"; {pb_meta.get(u, {}).get('trades', 0)} old paper-book trade(s)" if traded else "")),
            "paper_execution": _cap(True, "options agents' own paper ledger (intraday + hold books)"
                                    + ("; the old paper book runs alongside" if traded else "")),
        }
    out["STOCKS:futures"] = {
        "contract": _cap(bool(stock_universe(m)), f"{len(stock_universe(m))} stock futures (nearest month) from {src}"),
        "market_data": _cap(stk["status"] != "missing", f"{stk['label']} (stocks_1m/STKFUT)"),
        "strategy": _cap(True, "seven-agent engine (futures/sf_agents.py), Intraday and Swing profiles"),
        "agent_decisions": _cap(bool(sf_all), f"{len(sf_all)} recent scan(s) with recorded events"),
        "paper_execution": _cap(True, "paper broker with recorded top-of-book fills (futures/sf_broker.py)"),
    }
    return out, {"NIFTY": ds["NIFTY"], "BANKNIFTY": ds["BANKNIFTY"], "SENSEX": ds["SENSEX"], "IDXFUT": idx, "STKFUT": stk}


SUMMARY_KEYS = ("run_id", "workflow", "horizon", "market", "instrument", "started", "updated", "status", "outcome",
                "outcome_reason", "stopped_at", "symbols", "contract")


def summary(r):
    s = {k: r.get(k) for k in SUMMARY_KEYS}
    s["states"] = {a: n.get("status") for a, n in (r.get("nodes") or {}).items()}
    s["strategy"] = (r.get("strategy") or {}).get("name")
    s["has_trade"] = bool(r.get("trade"))
    return s


CALLS_PER_WORKFLOW = 60


def recent_calls(runs, n=CALLS_PER_WORKFLOW):
    """The newest recorded agent calls across this workflow's runs: who decided what, when."""
    out = []
    for r in runs:
        for k, t in enumerate(r.get("timeline") or []):
            txt = t.get("text") or ""
            chip = t.get("chip") or ("stop" if txt.startswith("No entry") or "stopped" in txt.lower() else
                                     "exit" if txt.lower().startswith(("exit", "intraday book: exit", "hold book: exit")) or " exit " in txt else "ok")
            out.append({"at": t.get("at"), "agent": t.get("agent"), "run_id": r["run_id"], "chip": chip,
                        "text": txt[:180], "trade_id": t.get("trade_id"), "_k": (str(t.get("at") or ""), k)})
    out.sort(key=lambda x: x["_k"], reverse=True)          # time, then record order within a run
    for x in out:
        x.pop("_k", None)
    return out[:n]


def _wf(id_, name, market, instrument, horizons, agents, edges, runs, meta, extra=None):
    runs = sorted(runs, key=lambda r: r.get("started") or "", reverse=True)
    keep = {r["run_id"] for r in runs[:DETAILS_PER_WORKFLOW if id_.startswith(("sf-", "oa-")) else 10]}
    if id_.startswith(("sf-", "oa-")):              # every agent-system trade stays traceable to its exit
        keep |= {r["run_id"] for r in runs if r.get("trade")}
    return dict({"id": id_, "name": name, "market": market, "instrument": instrument, "horizons": horizons,
                 "agents": [{"id": a, "name": n, "description": d} for a, n, d in agents],
                 "edges": [{"from": f, "to": t, "via": v, "kind": k} for f, t, v, k in edges],
                 "runs": [dict(summary(r), detail=r["run_id"] in keep) for r in runs],
                 "calls": recent_calls(runs),
                 "_details": {r["run_id"]: r for r in runs if r["run_id"] in keep},
                 "meta": meta}, **(extra or {}))


def run_detail(run_id, root=None):
    """Full evidence for any one run, on demand (logged-in dashboard)."""
    p = _paths(root)
    if run_id.startswith("pb:"):
        _, und, d = run_id.split(":", 2)
        return next((r for r in pb_runs(p, und)[0] if r["run_id"] == run_id), None)
    if run_id.startswith("opt-"):
        und = run_id.split("-")[1]
        runs, _ = oa_runs(p, und, only=run_id)
        return runs[0] if runs else None
    if run_id.startswith("dt:"):
        _, und, d = run_id.split(":", 2)
        return next((r for r in dt_runs(p, und, limit=10_000)[0] if r["run_id"] == run_id), None)
    runs, _ = sf_runs(p, only=run_id)
    return runs[0] if runs else None


def research_status(p):
    try:
        if not os.path.exists(p["library"]):
            return None
        c = _ro(p["library"])
        try:
            ag = [dict(r) for r in c.execute("SELECT name, state, heartbeat, processed, failed FROM agent_status ORDER BY name")]
            jobs = [dict(r) for r in c.execute("SELECT id, status, created, finished FROM jobs WHERE kind='research_cycle' "
                                               "ORDER BY created DESC LIMIT 3")]
        except sqlite3.Error:
            return None
        finally:
            c.close()
        return {"agents": ag, "jobs": jobs,
                "note": "The research crew proposes strategies for your approval. It is not on the path of any entry."}
    except Exception:  # noqa: BLE001
        return None


def build(root=None, now=None, with_details=False):
    """The desk index (and, with_details, {run_id: full run}). Pure read; safe to
    call from the API and the publisher."""
    p = _paths(root)
    now = now or now_ist()
    m = instruments_master(p)
    sf_all, sf_meta = sf_runs(p)
    pb = {u: pb_runs(p, u) for u in ("NIFTY", "BANKNIFTY")}
    dt, dt_meta = dt_runs(p, "NIFTY")
    caps, feeds = capabilities(p, m, sf_meta, {u: v[1] for u, v in pb.items()}, dt_meta, sf_all,
                               {u: oa_runs(p, u, limit=1)[1] for u in ("NIFTY", "BANKNIFTY", "SENSEX")})
    wfs = [
        _wf("sf-intraday", "Stock futures: seven agents (Intraday)", "STOCKS", "futures", ["intraday"], SF_AGENTS,
            SF_EDGES, [r for r in sf_all if r["horizon"] == "intraday"], sf_meta, {"feed": "STKFUT"}),
        _wf("sf-swing", "Stock futures: seven agents (Swing)", "STOCKS", "futures", ["swing"], SF_AGENTS, SF_EDGES,
            [r for r in sf_all if r["horizon"] == "swing"], sf_meta, {"feed": "STKFUT"}),
    ]
    oa = {u: oa_runs(p, u) for u in ("NIFTY", "BANKNIFTY", "SENSEX")}
    for u in ("NIFTY", "BANKNIFTY", "SENSEX"):
        wfs.append(_wf(f"oa-{u}", f"{INDEX_NAME[u]} options: agents (paper-book rules)", u, "options", ["intraday", "hold"],
                       OA_AGENTS, OA_EDGES, oa[u][0], oa[u][1], {"feed": u}))
    for u in ("NIFTY", "BANKNIFTY"):
        wfs.append(_wf(f"pb-{u}", f"{INDEX_NAME[u]} options: paper book", u, "options", ["intraday", "hold"],
                       PB_AGENTS, PB_EDGES, pb[u][0], pb[u][1], {"feed": u}))
    wfs.append(_wf("dt-NIFTY", "NIFTY 50 options: intraday straddle journal", "NIFTY", "options", ["intraday"],
                   DT_AGENTS, DT_EDGES, dt, dt_meta, {"feed": "NIFTY"}))
    nifty_regime = [{"run_id": r["run_id"], "started": r["started"], "horizon": r["horizon"],
                     "status": r["nodes"]["1-market-regime"]["status"], "reason": r["nodes"]["1-market-regime"].get("reason"),
                     "conditions": r["nodes"]["1-market-regime"]["conditions"]} for r in sf_all[:12]]
    markets = [{"id": "NIFTY", "label": "NIFTY 50", "kind": "index", "index": "NIFTY 50"},
               {"id": "BANKNIFTY", "label": "BANK NIFTY", "kind": "index", "index": "NIFTY BANK"},
               {"id": "SENSEX", "label": "SENSEX", "kind": "index", "index": "SENSEX"},
               {"id": "STOCKS", "label": "Stock Futures", "kind": "stocks"}]
    for mk in markets:
        mk["contracts"] = contracts(m, mk["id"]) if mk["kind"] == "index" else None
    out = {"schema": SCHEMA, "generated": _iso(now), "tz": "Asia/Kolkata (IST)", "mode": "PAPER",
           "market": market_state(now), "feeds": feeds, "markets": markets, "capabilities": caps,
           "workflows": wfs, "stock_universe": stock_universe(m),
           "related": {"NIFTY:futures": {"title": "Where the NIFTY future is used today",
                                          "text": "The stock-futures Market regime agent reads the NIFTY near-month future "
                                                  "as its VWAP source. Its recent decisions:", "items": nifty_regime}},
           "research": research_status(p),
           "cursor": {"futures_max_seq": sf_meta.get("max_seq"),
                      "paper_book_trades": sum((v[1].get("trades") or 0) for v in pb.values()),
                      "journal_rows": dt_meta.get("rows")}}
    details = {}
    for w in wfs:
        details.update(w.pop("_details"))
    out["fingerprint"] = hashlib.sha1(json.dumps({k: v for k, v in out.items() if k not in ("generated", "market", "feeds")},
                                                 sort_keys=True, default=str).encode()).hexdigest()[:16]
    return (out, details) if with_details else out


# ====================================================================== API + publisher

try:
    from fastapi import APIRouter
    router = APIRouter()

    @router.get("/api/agentdesk")
    def api_agentdesk():
        return build()

    @router.get("/api/agentdesk/run")
    def api_agentdesk_run(id: str):
        from fastapi import HTTPException
        r = run_detail(id)
        if r is None:
            raise HTTPException(404, f"no recorded run {id}")
        return r
except ImportError:          # the builder works without FastAPI (tests, publisher)
    router = None


def fb_key(run_id):
    return "".join("_" if ch in ".$#[]/" else ch for ch in run_id)


def publish():
    """For publisher.py: (index, {firebase key: run detail}), Firebase-safe."""
    try:
        from sf_api import firebase_safe
    except ImportError:
        def firebase_safe(x):
            return x
    idx, det = build(with_details=True)
    return firebase_safe(idx), {fb_key(k): firebase_safe(v) for k, v in det.items()}
