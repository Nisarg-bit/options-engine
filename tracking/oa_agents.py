"""Index options agents: NIFTY, BANKNIFTY and SENSEX paper trading as a multi-agent system.

The RULES are the paper book's (tracking/paper_book.py) and the Options page's
view (quant/regime.py via service/options_view_api.py), unchanged. Each agent
calls the same functions the paper book's single step calls, so for the same
inputs the decision is identical. What changes is the structure: every step is
an agent that reacts to recorded events, so each decision, input, hand-off and
reason is kept (data/options_agents/agents.db, the same event store as the
stock-futures agents: events + consumed marks + trades/orders/fills).

    RunRequested ─▶ 1 market-data ─▶ MarketDataReady
    MarketDataReady ─▶ 2 direction ─▶ DirectionScored        } run in parallel:
    MarketDataReady ─▶ 3 volatility ─▶ VolatilityAssessed     } independent inputs
    DirectionScored ─▶ 4 range ─▶ RangeAssessed
    RangeAssessed + VolatilityAssessed ─▶ 5 view ─▶ ViewFormed            (join)
    ViewFormed ─▶ 6 strategy-selection ─▶ StrategiesRanked
    StrategiesRanked ─▶ 7 card-choice ─▶ CardChosen
    CardChosen ─▶ 8 entry-intraday / 8 entry-hold ─▶ PositionOpened | EntrySkipped   (parallel books)
    (every minute) 9 position-monitor ─▶ ExitIntent
    ExitIntent ─▶ 10 paper-exit ─▶ PositionClosed
    Any step can end a run with RunStopped and its reason.

PAPER ONLY: nothing here can place an order. Deterministic: no model is called.
Runs ALONGSIDE the old paper book (its own ledger) until you retire one of them.
SENSEX uses the same rules on its own data (BSE, its own expiries and lot size
from the instrument master); breadth and money flow are the NSE F&O universe,
shared by all three indices, as on the Options page.

Driven once a minute by the publisher (publisher.py node "options_agents").
"""
import json
import os
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, time as dtime

import project_paths
import paper_book as PB

IST = PB.IST
UNDERLYINGS = ("NIFTY", "BANKNIFTY", "SENSEX")
BOOKS = PB.BOOKS
CONFIG = {"schema": "options-agents/1", "label": "Paper-book rules as agents (tracking/paper_book.py + quant/regime.py)",
          "rules_version": "paper-book-1", "underlyings": list(UNDERLYINGS), "books": list(BOOKS),
          "entry": PB.ENTRY.strftime("%H:%M"), "last_entry": PB.LAST_ENTRY.strftime("%H:%M"),
          "close": PB.CLOSE.strftime("%H:%M"), "target_of_max_profit": PB.TARGET_OF_MAX_PROFIT,
          "stop_of_max_loss": PB.STOP_OF_MAX_LOSS, "capital": PB.CAPITAL, "risk_pct": 0.01}


def db_path():
    return os.environ.get("OA_DB") or os.path.join(project_paths.ROOT, "data", "options_agents", "agents.db")


def _iso(t):
    return t.isoformat(timespec="seconds")


# ====================================================================== data providers (injectable for tests)

class Deps:
    """Where the agents get their inputs. The defaults are the same sources the
    paper book uses (/api/options_view inputs, collector chain mids)."""

    def __init__(self, shared=None, gather=None, price=None, is_trading_day=None):
        self._shared, self._gather, self._price, self._td = shared, gather, price, is_trading_day

    def shared(self):
        if self._shared:
            return self._shared()
        import options_view_api as OV
        return OV.shared_inputs()

    def gather(self, und, sh):
        if self._gather:
            return self._gather(und, sh)
        import options_view_api as OV
        return OV.gather_inputs(und, sh["day"], sh["breadth"], sh["flow"], sh["vix_pct"], sh["day_sigma"])

    def price(self, und, expiry, strike, kind, now=None):
        if self._price:
            return self._price(und, expiry, strike, kind)
        import paper_book_api as PBA
        return PBA.price(und, expiry, strike, kind, now)

    def quote(self, und, expiry, strike, kind, now=None):
        """(bid, ask), or None: then the trade keeps the card's cost estimate."""
        if self._price:
            return None                                     # injected test prices carry no book
        import paper_book_api as PBA
        return PBA.quote(und, expiry, strike, kind, now)

    def is_trading_day(self, d):
        if self._td:
            return self._td(d)
        import market as MK
        return MK.is_trading_day(d)


# ====================================================================== agents

class Agent:
    name = "agent"
    consumes = ()

    def __init__(self, eng):
        self.e = eng

    @property
    def st(self):
        return self.e.store

    def emit(self, c, type_, now, payload, src=None, **kw):
        if src is not None:
            for k in ("scan_id", "trade_id", "mode", "config_version", "instrument_id"):
                kw.setdefault(k, src.get(k))
        return self.st.emit(c, type_, self.name, now, payload, **kw)

    def run_event(self, run, type_):
        r = self.st.q1("SELECT payload FROM events WHERE scan_id=? AND type=? ORDER BY seq DESC LIMIT 1", run, type_)
        return json.loads(r["payload"]) if r else None

    def stop(self, c, src, now, reason, stage):
        final = now.time() >= PB.LAST_ENTRY
        body = {"reason": reason, "stage": stage, "final": final}
        c.execute("UPDATE scans SET status='STOPPED', updated=?, body=? WHERE scan_id=? AND status='RUNNING'",
                  (_iso(now), json.dumps(body), src["scan_id"]))
        self.emit(c, "RunStopped", now, body, src=src, event_id=f"{src['scan_id']}:stopped")

    def handle(self, c, ev, now):
        raise NotImplementedError

    def poll(self, now):
        pass


class MarketData(Agent):
    name = "1-market-data"
    consumes = ("RunRequested",)

    def handle(self, c, ev, now):
        und = ev["instrument_id"]
        try:
            sh = self.e.shared_inputs()
            inp = self.e.deps.gather(und, sh)
        except Exception as e:  # noqa: BLE001 -- the paper book records the same as a (retried) skip
            detail = getattr(e, "detail", None) or str(e)
            return self.stop(c, ev, now, f"market data unavailable: {detail}", "market_data")
        cat = inp.get("catalogue") or []
        pub = {k: v for k, v in inp.items() if k != "catalogue"}
        self.emit(c, "MarketDataReady", now, {"inputs": pub, "catalogue": cat, "catalogue_count": len(cat),
                                               "session": str(sh.get("day")), "vix_last": sh.get("vix_last")},
                  src=ev, event_id=f"{ev['scan_id']}:data")


class Direction(Agent):
    name = "2-direction"
    consumes = ("MarketDataReady",)

    def handle(self, c, ev, now):
        import options_view_api as OV
        import regime as RG
        i = ev["payload"]["inputs"]
        parts = OV.parts_from(i)
        d, have = RG.direction(parts)
        self.emit(c, "DirectionScored", now, {
            "score": None if d is None else round(d, 4), "_score_exact": d,
            "inputs": [{"key": k, "name": RG.DIR_NAMES[k], "value": None if parts[k] is None else round(parts[k], 3),
                        "weight": RG.DIR_WEIGHTS[k], "used": k in have} for k in RG.DIR_WEIGHTS],
            "raw": {k: i.get(k) for k in ("ret_pct", "day_sigma_pct", "last", "or_high", "or_low", "breadth_ratio",
                                          "flow_ratio", "pcr_oi_change")}}, src=ev, event_id=f"{ev['scan_id']}:direction")


class Volatility(Agent):
    name = "3-volatility"
    consumes = ("MarketDataReady",)

    def handle(self, c, ev, now):
        import regime as RG
        i = ev["payload"]["inputs"]
        v = RG.vol_state(i.get("vix_pct"), i.get("rich_ratio"))
        self.emit(c, "VolatilityAssessed", now, {"vol": v, "vix_pct": i.get("vix_pct"), "rich_ratio": i.get("rich_ratio")},
                  src=ev, event_id=f"{ev['scan_id']}:volatility")


class Range(Agent):
    name = "4-range"
    consumes = ("DirectionScored",)

    def handle(self, c, ev, now):
        import options_view_api as OV
        import regime as RG
        md = self.run_event(ev["scan_id"], "MarketDataReady")
        i = md["inputs"]
        inside, used = OV.walls_from(i)
        s = RG.sideways_score(ev["payload"].get("_score_exact"), inside, used)
        self.emit(c, "RangeAssessed", now, {
            "sideways_score": None if s is None else round(s, 4), "_sideways_exact": s, "inside_walls": inside,
            "range_used": None if used is None else round(used, 3), "support": i.get("support"),
            "resistance": i.get("resistance"), "ref": i.get("last") or i.get("spot")},
            src=ev, event_id=f"{ev['scan_id']}:range")


class View(Agent):
    """Joins the range and volatility branches; acts once both are recorded."""
    name = "5-view"
    consumes = ("RangeAssessed", "VolatilityAssessed")

    def handle(self, c, ev, now):
        import regime as RG
        run = ev["scan_id"]
        rg = self.run_event(run, "RangeAssessed")
        vo = self.run_event(run, "VolatilityAssessed")
        if rg is None or vo is None:
            return                                   # the other branch has not finished: wait for it
        if self.st.q1("SELECT 1 FROM events WHERE event_id=?", f"{run}:view") or \
                self.st.q1("SELECT 1 FROM events WHERE event_id=?", f"{run}:stopped"):
            return
        di = self.run_event(run, "DirectionScored")
        d, s = di.get("_score_exact"), rg.get("_sideways_exact")
        if d is None and s is None:
            return self.stop(c, ev, now, "no view: not enough live data for a view yet", "view")
        o = RG.odds(d, s)
        call = RG.call(o)
        self.emit(c, "ViewFormed", now, {"odds": o, "call": call, "lean": max(o, key=o.get),
                                         "direction_score": di.get("score"), "sideways_score": rg.get("sideways_score"),
                                         "vol_state": vo["vol"]["state"],
                                         "note": "odds are scores turned into shares of 100, not calibrated probabilities"},
                  src=ev, event_id=f"{run}:view")


class StrategySelection(Agent):
    name = "6-strategy-selection"
    consumes = ("ViewFormed",)

    def handle(self, c, ev, now):
        import regime as RG
        v = ev["payload"]
        md = self.run_event(ev["scan_id"], "MarketDataReady")
        weak = v["call"] == "unclear"
        side = v["lean"] if weak else v["call"]
        cards = RG.pick(side, v["vol_state"], md.get("catalogue"), capital=CONFIG["capital"], risk_pct=CONFIG["risk_pct"])
        self.emit(c, "StrategiesRanked", now, {"side": side, "weak": weak, "call": v["call"], "cards": cards,
                                               "vol_state": v["vol_state"]}, src=ev, event_id=f"{ev['scan_id']}:ranked")


class CardChoice(Agent):
    name = "7-card-choice"
    consumes = ("StrategiesRanked",)

    def handle(self, c, ev, now):
        p = ev["payload"]
        iv = {"available": True, "call": p["call"],
              "strategies": [] if p["weak"] else p["cards"], "lean_strategies": p["cards"] if p["weak"] else []}
        card, why = PB.choose(iv)
        if not card:
            return self.stop(c, ev, now, why, "card_choice")
        self.emit(c, "CardChosen", now, {"card": card, "weak": card.get("weak")}, src=ev,
                  event_id=f"{ev['scan_id']}:card")


class Entry(Agent):
    consumes = ("CardChosen",)

    def __init__(self, eng, book):
        super().__init__(eng)
        self.book = book
        self.name = f"8-entry-{book}"

    def handle(self, c, ev, now):
        run, und = ev["scan_id"], ev["instrument_id"]
        card = ev["payload"]["card"]
        if self.book == "intraday" and PB.rule_active(now.date()):
            self.emit(c, "EntrySkipped", now, {"book": self.book, "blocker": None, "reason":
                      "spreads are no longer day-traded; the intraday paper book follows the opening-range rule"},
                      src=ev, event_id=f"{run}:skip:{self.book}")
            return self.e.settle_run(c, run, now)
        blocker = c.execute("SELECT trade_id FROM trades WHERE underlying=? AND mode=? AND status='OPEN'",
                            (und, self.book)).fetchone()
        if blocker:
            self.emit(c, "EntrySkipped", now, {"book": self.book, "reason": "previous trade in this book still open",
                                               "blocker": blocker[0]}, src=ev, event_id=f"{run}:skip:{self.book}")
            return self.e.settle_run(c, run, now)
        md = self.run_event(run, "MarketDataReady")
        vw = self.run_event(run, "ViewFormed")
        view = {"call": vw["call"], "lean": vw["lean"], "odds": vw["odds"], "vol": {"state": vw["vol_state"]},
                "lot": md["inputs"].get("lot")}
        tmp = PB.empty_state()
        t = PB.open_trade(tmp, self.book, und, card, view, now)              # the paper book's own numbers
        if PB.rule_active(now.date()):
            PB.apply_costs(t, lambda *a: self.e.deps.quote(*a, now=now))
        tid = f"oa-{und}-{self.book}-{now.date().isoformat()}"
        t.update(id=tid, run=run)
        lot = t.get("lot_size") or 1
        fills = []
        for k, l in enumerate(t["legs"]):
            coid = f"{tid}-OPEN-L{k + 1}"
            side = "BUY" if l["qty"] > 0 else "SELL"
            units = abs(l["qty"]) * lot * t["lots"]
            contract = f"{und} {l['expiry']} {l['strike']:g} {l['kind']}"
            order = {"client_order_id": coid, "trade_id": tid, "instrument_id": contract, "side": side, "purpose": "OPEN",
                     "direction": vw["call"], "status": "FILLED", "requested_qty": units, "filled_qty": units,
                     "created": _iso(now)}
            self.st.put_order(c, order, now)
            self.emit(c, "EntryOrderSubmitted", now, {"client_order_id": coid, "contract": contract, "side": side,
                                                       "units": units, "purpose": "OPEN"}, src=ev, trade_id=tid,
                      event_id=f"{coid}:submitted")
            f = {"fill_id": f"{coid}-F1", "client_order_id": coid, "trade_id": tid, "side": side, "purpose": "OPEN",
                 "qty": units, "price": l["entry"], "ts": _iso(now),
                 "body": {"model": "card premium (chain mid at the decision, as the paper book)", "contract": contract}}
            c.execute("INSERT OR IGNORE INTO fills(fill_id,client_order_id,trade_id,side,purpose,qty,price,ts,body) "
                      "VALUES(?,?,?,?,?,?,?,?,?)", (f["fill_id"], coid, tid, side, "OPEN", units, l["entry"], f["ts"],
                                                    json.dumps(f["body"])))
            self.emit(c, "OrderFilled", now, {"client_order_id": coid, "side": side, "qty": units, "price": l["entry"],
                                              "purpose": "OPEN", "contract": contract, "model": f["body"]["model"]},
                      src=ev, trade_id=tid, event_id=f"{coid}:filled")
            fills.append(f)
        rec = {"trade_id": tid, "scan_id": run, "mode": self.book, "direction": vw["call"], "underlying": und,
               "instrument_id": f"{und} {t['expiry']}", "status": "OPEN", "config_version": self.e.cfg_version,
               "opened_at": _iso(now), "closed_at": None, "pb": t, "mark_history": []}
        self.st.put_trade(c, rec, now)
        self.emit(c, "PositionOpened", now, {"book": self.book, "label": t["label"], "lots": t["lots"],
                                             "legs": t["legs"], "target_rs": t["target_rs"], "stop_rs": t["stop_rs"],
                                             "costs_rs": t["costs_rs"], "expiry": t["expiry"], "weak": t["weak"]},
                  src=ev, trade_id=tid, event_id=f"{tid}:opened")
        self.e.settle_run(c, run, now)


class PositionMonitor(Agent):
    name = "9-position-monitor"

    def poll(self, now):
        if now.time() < dtime(9, 16):
            return
        for tr in self.st.trades("status='OPEN'"):
            b = tr["body"]
            t = b["pb"]
            g = PB.mark_pnl(t, lambda und, exp, k, kind: self.e.deps.price(und, exp, k, kind, now))
            minute = now.strftime("%Y-%m-%dT%H:%M")
            with self.st.tx() as c:
                if g is not None:
                    t["mark"] = {"at": now.isoformat(timespec="minutes"), "pnl_rs": round(g - t["costs_rs"])}
                    hist = b.setdefault("mark_history", [])
                    if not hist or hist[-1][0] != minute:
                        hist.append([minute, t["mark"]["pnl_rs"]])
                why = PB.exit_reason(t, g, now)
                b["pb"] = t
                self.st.put_trade(c, b, now)
                if why:
                    gg = g if g is not None else (t["mark"]["pnl_rs"] + t["costs_rs"] if t.get("mark") else None)
                    if gg is not None:
                        self.emit(c, "ExitIntent", now, {"reason": why, "gross_rs": round(gg),
                                                         "mark": t.get("mark"), "fresh_price": g is not None},
                                  scan_id=tr["scan_id"], trade_id=tr["trade_id"], mode=tr["mode"],
                                  instrument_id=tr["underlying"], config_version=tr["config_version"],
                                  event_id=f"{tr['trade_id']}:exit-intent")


class PaperExit(Agent):
    name = "10-paper-exit"
    consumes = ("ExitIntent",)

    def handle(self, c, ev, now):
        tr = self.st.trade(ev["trade_id"])
        if tr is None or tr["status"] != "OPEN":
            return
        b = tr["body"]
        t = b["pb"]
        p = ev["payload"]
        if t.get("cost_model") == "measured":
            PB.apply_costs(t, lambda *a: self.e.deps.quote(*a, now=now), closing=True)
        PB.close_trade(t, p["gross_rs"], now, p["reason"])                      # the paper book's own numbers
        lot = t.get("lot_size") or 1
        for k, l in enumerate(t["legs"]):
            coid = f"{tr['trade_id']}-CLOSE-L{k + 1}"
            side = "SELL" if l["qty"] > 0 else "BUY"
            units = abs(l["qty"]) * lot * t["lots"]
            px = self.e.deps.price(tr["underlying"], l["expiry"], l["strike"], l["kind"], now)
            contract = f"{tr['underlying']} {l['expiry']} {l['strike']:g} {l['kind']}"
            self.st.put_order(c, {"client_order_id": coid, "trade_id": tr["trade_id"], "instrument_id": contract,
                                  "side": side, "purpose": "CLOSE", "direction": tr["direction"], "status": "FILLED",
                                  "requested_qty": units, "filled_qty": units, "created": _iso(now)}, now)
            body = {"model": "chain mid at exit" if px is not None else
                    "no fresh price at exit: P&L from the last mark (paper-book rule)", "contract": contract}
            c.execute("INSERT OR IGNORE INTO fills(fill_id,client_order_id,trade_id,side,purpose,qty,price,ts,body) "
                      "VALUES(?,?,?,?,?,?,?,?,?)", (f"{coid}-F1", coid, tr["trade_id"], side, "CLOSE", units, px,
                                                    _iso(now), json.dumps(body)))
            self.emit(c, "OrderFilled", now, {"client_order_id": coid, "side": side, "qty": units, "price": px,
                                              "purpose": "CLOSE", "contract": contract, "model": body["model"]},
                      src=ev, event_id=f"{coid}:filled")
        b.update(pb=t, status="CLOSED", closed_at=_iso(now))
        self.st.put_trade(c, b, now)
        self.emit(c, "PositionClosed", now, {"reason": p["reason"], "pnl_gross_rs": t["pnl_gross_rs"],
                                             "pnl_rs": t["pnl_rs"], "costs_rs": t["costs_rs"]},
                  src=ev, event_id=f"{tr['trade_id']}:closed")


# ====================================================================== engine

class OptionsEngine:
    def __init__(self, store=None, deps=None):
        from sf_store import Store
        if store is None:
            os.makedirs(os.path.dirname(db_path()), exist_ok=True)
            store = Store(db_path())
        self.store, self.deps = store, deps or Deps()
        self.cfg_version = store.put_config(CONFIG, datetime.now(IST), "options-agents")
        self.agents = [MarketData(self), Direction(self), Volatility(self), Range(self), View(self),
                       StrategySelection(self), CardChoice(self), Entry(self, "intraday"), Entry(self, "hold"),
                       PositionMonitor(self), PaperExit(self)]
        self.by_name = {a.name: a for a in self.agents}
        self._shared = (None, None)
        self._lock = threading.Lock()

    def shared_inputs(self):
        """Market-wide inputs, fetched once per minute and shared by the three indices' runs."""
        with self._lock:
            minute, val = self._shared
            key = datetime.now(IST).strftime("%Y-%m-%d %H:%M")
            if minute != key:
                val = self.deps.shared()
                self._shared = (key, val)
            return val

    # ------------------------------------------------------------ runs
    def schedule(self, now):
        """The paper book's entry rule: between 09:30 and 15:00, one attempt per
        minute per index until it has today's trade or a final 'no entry'."""
        if not (PB.ENTRY <= now.time() <= PB.LAST_ENTRY):
            return []
        today = now.date().isoformat()
        out = []
        for und in UNDERLYINGS:
            if self.store.q1("SELECT 1 FROM trades WHERE underlying=? AND substr(opened,1,10)=?", und, today):
                continue
            if self.store.q1("SELECT 1 FROM scans WHERE mode=? AND substr(started,1,10)=? AND status='STOPPED' "
                             "AND json_extract(body,'$.final')=1", und, today):
                continue
            if self.store.q1("SELECT 1 FROM scans WHERE mode=? AND status='RUNNING'", und):
                continue
            run = f"opt-{und}-{now.strftime('%Y%m%d-%H%M')}"
            with self.store.tx() as c:
                if c.execute("SELECT 1 FROM scans WHERE scan_id=?", (run,)).fetchone():
                    continue
                c.execute("INSERT INTO scans(scan_id,mode,config_version,status,started,updated,body) VALUES(?,?,?,?,?,?,?)",
                          (run, und, self.cfg_version, "RUNNING", _iso(now), _iso(now), "{}"))
                self.store.emit(c, "RunRequested", "scheduler", now, {"as_of": _iso(now), "underlying": und},
                                mode=und, scan_id=run, instrument_id=und, config_version=self.cfg_version,
                                event_id=f"{run}:requested")
            out.append(run)
        return out

    def settle_run(self, c, run, now):
        """After the entry agents: ENTERED if a book opened, STOPPED when both declined."""
        opened = c.execute("SELECT COUNT(*) FROM events WHERE scan_id=? AND type='PositionOpened'", (run,)).fetchone()[0]
        skipped = c.execute("SELECT COUNT(*) FROM events WHERE scan_id=? AND type='EntrySkipped'", (run,)).fetchone()[0]
        if opened:
            c.execute("UPDATE scans SET status='ENTERED', updated=? WHERE scan_id=?", (_iso(now), run))
        elif skipped >= len(BOOKS):
            c.execute("UPDATE scans SET status='STOPPED', updated=?, body=? WHERE scan_id=?",
                      (_iso(now), json.dumps({"reason": "both books still hold an open trade", "stage": "entry",
                                              "final": now.time() >= PB.LAST_ENTRY}), run))

    # ------------------------------------------------------------ driving
    def consume(self, agent, now, limit=200):
        n = 0
        for ev in self.store.pending(agent.name, agent.consumes, limit):
            try:
                with self.store.tx() as c:
                    if not self.store.claim(c, agent.name, ev["event_id"], now):
                        continue
                    agent.handle(c, ev, now)
                n += 1
            except Exception as e:  # noqa: BLE001 -- rolled back; retried, then dead-lettered
                self.store.record_failure(agent.name, ev["event_id"], f"{type(e).__name__}: {e}")
                if os.environ.get("OA_RAISE"):
                    raise
        return n

    def step(self, now=None):
        """One minute of work. Independent agents run in parallel threads."""
        now = now or datetime.now(IST)
        if not self.deps.is_trading_day(now.date()):
            return {"runs": [], "work": 0}
        runs = self.schedule(now)
        work = 0
        mon, ex = self.by_name["9-position-monitor"], self.by_name["10-paper-exit"]
        mon.poll(now)
        work += self.consume(ex, now)
        stages = [["1-market-data"], ["2-direction", "3-volatility"], ["4-range"], ["5-view"],
                  ["6-strategy-selection"], ["7-card-choice"], ["8-entry-intraday", "8-entry-hold"]]
        for _ in range(3):
            moved = 0
            for group in stages:
                if len(group) == 1:
                    moved += self.consume(self.by_name[group[0]], now)
                else:
                    with ThreadPoolExecutor(max_workers=len(group), thread_name_prefix="oa") as pool:
                        moved += sum(pool.map(lambda n: self.consume(self.by_name[n], now), group))
            work += moved
            if not moved:
                break
        return {"runs": runs, "work": work}


_ENGINE = {}


def run_step(now=None):
    """For publisher.py: one minute of the options agents. Never raises."""
    try:
        if "e" not in _ENGINE:
            _ENGINE["e"] = OptionsEngine()
        out = _ENGINE["e"].step(now)
        return f"options_agents runs {len(out['runs'])} work {out['work']}" if (out["runs"] or out["work"]) else ""
    except Exception as e:  # noqa: BLE001 -- must never take the publisher down
        return f"options_agents failed: {type(e).__name__}: {e}"
