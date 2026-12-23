"""Nightly Swing Lab + research notes (Phases 3a and 3b), run on the server after the close.

  1. fut_daily --update        today's F&O bhavcopy into the futures history
  2. swing_lab                 every rule, both sides, on the continuous futures; summary, radar, per stock
  3. research_fetch --update   Yahoo + Wikipedia for stocks whose data is over a week old (about 30 a night)
  4. research_note             every note rebuilt (prices and sector strength change daily)
  5. publish                   /swing/summary, /swing/radar, /swing/sym/<KEY>, /research/<KEY>

Research only: nothing here touches /live or the paper agents.

    python lab_nightly.py            # all of it
    python lab_nightly.py --dry      # build, print sizes, write nothing to Firebase
    python lab_nightly.py --no-fetch # skip steps 1 and 3 (use the data on disk)
"""
import json
import os
import sys
import time
from datetime import date, timedelta

import numpy as np
import pandas as pd

import project_paths  # noqa: F401 -- flat on the server; PYTHONPATH="pipeline;research;service" locally

SWING, RESEARCH = "/swing", "/research"
SYM_TRADES = 40            # per stock: its latest trades from the rules that held up
MIN_SYM_N = 5              # per stock: rule/exit pairs with at least this many trades


def fb_key(sym):
    for ch in ".$#[]/":
        sym = sym.replace(ch, "_")
    return sym


def _clean(x):
    """JSON-safe: numpy scalars to Python, NaN to None."""
    if isinstance(x, dict):
        return {k: _clean(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_clean(v) for v in x]
    if isinstance(x, (np.bool_,)):
        return bool(x)
    if isinstance(x, (np.integer,)):
        return int(x)
    if isinstance(x, (np.floating, float)):
        return None if not np.isfinite(x) else round(float(x), 4)
    return x


def swing_nodes(cont, trades=None):
    """{"summary": ..., "radar": [...], "sym": {KEY: ...}} for Firebase."""
    import swing_lab as S
    tr = S.run_all(cont) if trades is None else trades
    sm = S.summary(tr)
    held = {(r["side"], r["strat"], r["exit"]) for r in sm["rules"] if r["holds_up"]}
    rd = S.radar(cont)
    best = {}                                          # per (side, rule): the exit with the best out-of-sample result
    for r in sm["rules"]:
        if r["status"] != "ok":
            continue
        k = (r["side"], r["strat"])
        if k not in best or (r["oos"].get("avg_R") or -9) > (best[k]["oos"].get("avg_R") or -9):
            best[k] = r
    for s in rd:                                       # tell the radar how each rule has done
        b = best.get((s["side"], s["strat"]))
        s["best_exit"] = b["exit_name"] if b else None
        s["oos"] = {k: b["oos"].get(k) for k in ("n", "avg_R", "win", "ci90")} if b else None
        s["holds_up"] = bool(b and b["holds_up"])
    per = {}
    for sym, t in tr.groupby("sym"):
        stats = []
        for (side, strat, ex), g in t.groupby(["side", "strat", "exit"]):
            if len(g) >= MIN_SYM_N:
                st = S._stats(g)
                stats.append([side, strat, ex, st["n"], st["win"], st["avg_R"]])
        recent = t[[(a, b, c) in held for a, b, c in zip(t["side"], t["strat"], t["exit"])]]
        recent = recent.sort_values("d_in").tail(SYM_TRADES)
        # every trade on this stock of each rule (with that rule's best exit across all stocks), for the boxes
        # on the stock page's Daily chart: [rule#, d_in, d_out, entry, exit_px, stop, ref, net %, R]
        rules = sorted({(a, b) for a, b in zip(t["side"], t["strat"]) if (a, b) in best})
        rix = {k: n for n, k in enumerate(rules)}
        mine = t[[(a, b) in rix and c == best[(a, b)]["exit"] for a, b, c in zip(t["side"], t["strat"], t["exit"])]]
        chart = {"rules": [[a, b, best[(a, b)]["exit"]] for a, b in rules],
                 "t": [[rix[(r.side, r.strat)], r.d_in, r.d_out, r.entry, r.exit_px, r.stop, r.ref, r.net, r.R]
                       for r in mine.sort_values("d_in").itertuples()]}
        per[fb_key(sym)] = {"sym": sym, "stats": stats, "chart": chart,
                            "trades": [[r.side, r.strat, r.exit, r.d_in, r.d_out, r.entry, r.exit_px, r.stop, r.net, r.R]
                                       for r in recent.itertuples()],
                            "today": [x for x in rd if x["sym"] == sym]}
    compact = dict(sm)
    compact["rules"] = [{k: r[k] for k in ("side", "strat", "exit", "exit_name", "all", "is", "oos", "status", "holds_up")}
                        for r in sm["rules"]]
    compact["built"] = int(time.time())
    compact["cost_pct"] = round(S.cost_frac() * 100, 4)
    compact["exits"] = S.EXIT_NAMES
    return _clean({"summary": compact, "radar": rd, "sym": per})


def research_nodes(cont):
    import research_note as N
    return {fb_key(s): _clean(n) for s, n in N.build_all(None, cont).items()}


def _db():
    import firebase_admin
    from firebase_admin import credentials, db as rtdb
    url = os.environ.get("FIREBASE_DB_URL", "").strip()
    if not url:
        raise RuntimeError("FIREBASE_DB_URL is not set -- put it in /home/ubuntu/.env")
    if not firebase_admin._apps:
        cred = os.environ.get("FIREBASE_CREDENTIALS", "/home/ubuntu/.firebase-service-account.json")
        firebase_admin.initialize_app(credentials.Certificate(cred), {"databaseURL": url})
    return rtdb


def publish(swing, research, per_write=25):
    db = _db()
    db.reference(SWING + "/summary").set(swing["summary"])
    db.reference(SWING + "/radar").set(swing["radar"] or [])
    for node, data in ((SWING + "/sym", swing["sym"]), (RESEARCH, research)):
        keys = sorted(data)
        for i in range(0, len(keys), per_write):
            db.reference(node).update({k: data[k] for k in keys[i:i + per_write]})


def size_kb(x):
    return len(json.dumps(x, separators=(",", ":"), ensure_ascii=False).encode()) / 1024


def main(argv):
    import fut_daily as FD
    t0 = time.time()
    dry, fetch = "--dry" in argv, "--no-fetch" not in argv
    if fetch:
        raw = FD.load_raw()
        since = (raw["date"].max().date() + timedelta(days=1)) if len(raw) else FD.START
        n, m = FD.update(since=since, today=date.today())
        print(f"lab: futures {n} days added ({m} without a file)", flush=True)
    cont = FD.continuous()
    print(f"lab: continuous series {cont['symbol'].nunique()} symbols, {time.time() - t0:.0f}s", flush=True)
    sw = swing_nodes(cont)
    print(f"lab: swing {sw['summary']['trades']} trades, {len(sw['radar'])} radar signals, "
          f"summary {size_kb(sw['summary']):.0f} KB, per stock {size_kb(sw['sym']) / max(len(sw['sym']), 1):.1f} KB avg, "
          f"{time.time() - t0:.0f}s", flush=True)
    daily = None
    try:                                                              # the Strategies page's daily stock rules; never stops the lab
        import strategies51_daily as SD
        daily = {**SD.table(cont), "built": int(time.time())}
        daily["table"] = [{"id": k.split()[0], "side": k.split()[1], **v} for k, v in daily["table"].items()]
        print(f"lab: {len(daily['table'])} daily strategy results, {time.time() - t0:.0f}s", flush=True)
    except Exception as e:  # noqa: BLE001
        print(f"lab: daily strategies failed: {type(e).__name__}: {e}", flush=True)
    if fetch:
        import hl52
        import research_fetch as RF
        d, b, k = RF.update(hl52.fo_symbols())
        print(f"lab: research fetched {d}, failed {b}, fresh {k}", flush=True)
    rs = research_nodes(cont)
    print(f"lab: research {len(rs)} notes, {size_kb(rs) / max(len(rs), 1):.1f} KB avg, {time.time() - t0:.0f}s", flush=True)
    if not dry:
        publish(sw, rs)
        if daily:
            _db().reference("/strategies/daily").set(_clean(daily))
        print(f"lab: published {SWING} and {RESEARCH}, {time.time() - t0:.0f}s", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
