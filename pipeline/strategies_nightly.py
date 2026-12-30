"""Scores every strategy on the day's recorded option quotes after the close, for the Strategies page. Paper research:
reads data/bars_1m, writes data/strategies and Firebase /strategies. It never touches the paper book or places an order.

    python strategies_nightly.py [--dry] [--rescore N]      # N = how many of the latest sessions to (re)write, default 8

data/strategies/ledger.json holds {rule: {date: net Rs per lot}}. The 67 sessions to 11 Dec 2026 were scored once, on the PC;
each evening this re-scores the last few sessions (an overnight trade is only known days later) and leaves older days alone.
Indicators are rebuilt from the last WINDOW sessions, which is longer than any rule looks back.
"""
import glob
import json
import os
import sys
import time

import numpy as np

import project_paths
import strategies51_options as O
import strategies_meta as M
import web_strategies as W

DIR = os.path.join(project_paths.ROOT, "data", "strategies")
LEDGER, NPZ = os.path.join(DIR, "ledger.json"), os.path.join(DIR, "npz")
BARS = os.path.join(project_paths.ROOT, "data", "bars_1m")
WINDOW, RESCORE, LIVE_FROM, TRADING, NEEDED = 25, 8, "2026-12-14", "OR", 20
EXTRA = {"W1": W.stop_to_cost, "W2": W.stacking, "W3": W.first5}


def score(days):
    """{rule: {date: net}} for every rule over these sessions, one lot."""
    res, _ = O.run_all(days)
    W.set_step_vix(days)
    for n, fn in EXTRA.items():
        res[n] = {}
        for d in days:
            B = O.Book()
            fn(d, B, 50)
            if B.fills:
                res[n][d.d] = B
    keep = {r[5]: r[0] for r in M.RULES}
    return {keep[n]: {d: round(B.net()[0], 1) for d, B in r.items() if B.ok and B.fills} for n, r in res.items() if n in keep}


def merge(ledger, fresh, dates):
    """Write the fresh results for `dates`; every other day stays as it was first recorded."""
    for r in ledger["rules"].values():
        for d in dates:
            r.pop(d, None)
    for n, r in fresh.items():
        ledger["rules"].setdefault(n, {}).update({d: v for d, v in r.items() if d in dates})
    ledger["sessions"] = sorted(set(ledger["sessions"]) | set(dates))
    return ledger


def stats(series, sessions):
    x = np.array([series.get(d, 0.0) for d in sessions])
    act = [v for d, v in series.items() if d in set(sessions)]
    if not act:
        return {"days": 0, "net": 0, "win": None, "dd": 0, "best3": 0}
    cum = np.r_[0, np.cumsum(x)]
    return {"days": len(act), "net": round(float(x.sum())), "win": round(100 * sum(v > 0 for v in act) / len(act)),
            "dd": round(float((np.maximum.accumulate(cum) - cum).max())), "best3": round(float(x.sum() - sum(sorted(act)[-3:])))}


def label(n, all_, new):
    """What the page calls the rule. Promotion is never automatic: "ready" only means worth a look."""
    if n == TRADING:
        return "trading"
    if all_["net"] <= 0:
        return "losing"
    if new["days"] >= NEEDED and new["net"] > 0 and all_["best3"] > 0:
        return "ready"
    return "watching"


def payload(ledger, now=None):
    ses = ledger["sessions"]
    new = [d for d in ses if d >= LIVE_FROM]
    half = ses[int(len(ses) * .6)] if ses else None
    rules = []
    for i, name, group, enter, leave, _ in M.RULES:
        s = ledger["rules"].get(i, {})
        a, b = stats(s, ses), stats(s, new)
        run, curve = 0.0, []
        for d in ses:
            run += s.get(d, 0.0)
            curve.append(round(run))
        rules.append({"id": i, "name": name, "group": group, "enter": enter, "exit": leave, "state": label(i, a, b), "all": a, "new": b,
                      "first": round(sum(v for d, v in s.items() if d < half)) if half else 0, "second": round(sum(v for d, v in s.items() if d >= half)) if half else 0,
                      "last5": [round(s[d]) if d in s else None for d in ses[-5:]], "curve": curve})
    rules.sort(key=lambda r: -r["all"]["net"])
    return {"built": int(now or time.time()), "sessions": len(ses), "first_day": ses[0], "last_day": ses[-1], "last5": ses[-5:], "new_sessions": len(new),
            "live_from": LIVE_FROM, "half": half, "needed": NEEDED, "lot": O.LOT, "rules": rules,
            "swing_rules": [{"id": a, "name": b, "enter": c} for a, b, c in M.SWING], "left_out": [{"id": a, "name": b, "why": c} for a, b, c in M.LEFT_OUT]}


def load_ledger():
    with open(LEDGER) as f:
        return json.load(f)


def save(path, obj):
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(obj, f)
    os.replace(tmp, path)


def main(argv):
    t0, n = time.time(), int(argv[argv.index("--rescore") + 1]) if "--rescore" in argv else RESCORE
    ledger = load_ledger()
    dates = sorted(os.path.basename(p)[5:] for p in glob.glob(os.path.join(BARS, "date=*")) if glob.glob(os.path.join(p, "underlying=NIFTY", "*.parquet")))[-WINDOW:]
    O.cache(BARS, NPZ, only=dates)
    for p in glob.glob(os.path.join(NPZ, "*.npz")):                           # a cache, not the record: the bars themselves are kept
        if os.path.basename(p)[:-4] < dates[0]:
            os.remove(p)
    days = [d for d in (O.Day(os.path.join(NPZ, d + ".npz")) for d in dates if os.path.exists(os.path.join(NPZ, d + ".npz"))) if d.cover >= .9]
    print(f"strategies: {len(days)} sessions loaded, {time.time() - t0:.0f}s", flush=True)
    last = [d.d for d in days[-n:]]
    merge(ledger, score(days), last)
    out = payload(ledger)
    print(f"strategies: {len(out['rules'])} rules over {out['sessions']} sessions to {out['last_day']}, {out['new_sessions']} new, "
          f"{len(json.dumps(out)) / 1024:.0f} KB, {time.time() - t0:.0f}s", flush=True)
    if "--dry" in argv:
        return 0
    save(LEDGER, ledger)
    import lab_nightly as L
    L._db().reference("/strategies/summary").set(out)
    print(f"strategies: published, {time.time() - t0:.0f}s", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
