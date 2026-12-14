"""Re-price the costs of paper trades made before 15 Dec 2026 at recorded quotes (see paper_book.measured_costs).

The first figures stay on each trade as booked_costs_rs and booked_pnl_rs. Gross P&L is not touched. Run once:

    python restate_paper_costs.py compute OUT.json          # slow, reads the minute bars, changes nothing
    python restate_paper_costs.py apply OUT.json            # with the publisher stopped: writes both ledgers
"""
import glob
import json
import os
import sqlite3
import sys
from datetime import datetime

import pandas as pd

import oa_agents as OA
import paper_book as PB
import project_paths

BARS = os.path.join(project_paths.ROOT, "data", "bars_1m")
_day = {}


def bars(day, und):
    if (day, und) not in _day:
        if len(_day) > 3:
            _day.clear()
        fs = glob.glob(os.path.join(BARS, f"date={day}", f"underlying={und}", "*.parquet"))
        x = [pd.read_parquet(f, columns=["ts", "expiry", "strike", "opt_type", "bid", "ask"]) for f in fs]
        x = pd.concat(x, ignore_index=True) if x else pd.DataFrame(columns=["ts", "expiry", "strike", "opt_type", "bid", "ask"])
        x = x[(x.bid > 0) & (x.ask >= x.bid)].copy()
        x["ts"] = pd.to_datetime(x["ts"], utc=True)
        x["expiry"] = x["expiry"].astype(str).str[:10]
        _day[day, und] = x
    return _day[day, und]


def quotes(t, when):
    """Each leg's (bid, ask) from the last bar at or before `when`, no older than ten minutes."""
    at = pd.Timestamp(datetime.fromisoformat(when)).tz_convert("UTC")
    x, out = bars(when[:10], t["underlying"]), []
    for l in t["legs"]:
        y = x[(x.strike == float(l["strike"])) & (x.opt_type == l["kind"]) & (x.expiry == l["expiry"]) & (x.ts <= at)]
        y = y[y.ts >= at - pd.Timedelta(minutes=10)].sort_values("ts")
        out.append((float(y.bid.iloc[-1]), float(y.ask.iloc[-1])) if len(y) else None)
    return out


def restated(t):
    if t.get("cost_model") or t.get("booked_costs_rs") is not None:
        return None
    a = quotes(t, t["opened"])
    b = quotes(t, t["closed"]) if t["status"] == "closed" else None
    c = PB.measured_costs(t, a, b) if all(a) and (b is None or all(b)) else None
    return None if c is None else {"costs_rs": c, "entry_quotes": [list(q) for q in a]}


def both_ledgers():
    st = PB.load()
    con = sqlite3.connect(OA.db_path(), timeout=30)
    rows = [(i, json.loads(b)) for i, b in con.execute("SELECT trade_id, body FROM trades")]
    return st, con, rows


def compute(out):
    st, con, rows = both_ledgers()
    con.close()
    todo = [("pb", str(t["id"]), t) for t in st["trades"]] + [("oa", i, b["pb"]) for i, b in rows]
    res, missed = {}, []
    for led, i, t in sorted(todo, key=lambda x: (x[2]["date"], x[2]["underlying"])):
        r = restated(t)
        if r:
            res[f"{led}:{i}"] = r
        elif not t.get("cost_model"):
            missed.append(f"{led}:{i}")
    json.dump(res, open(out, "w"))
    print(f"priced {len(res)}, no quotes for {len(missed)}: {missed}")


def change(t, r):
    t["booked_costs_rs"], t["costs_rs"] = t["costs_rs"], r["costs_rs"]
    t["cost_model"] = "measured"
    if t["status"] == "closed":
        t["booked_pnl_rs"], t["pnl_rs"] = t["pnl_rs"], round(t["pnl_gross_rs"] - r["costs_rs"])
    else:
        t["entry_quotes"] = r["entry_quotes"]


def apply(src):
    res = json.load(open(src))
    st, con, rows = both_ledgers()
    n = 0
    for t in st["trades"]:
        r = res.get(f"pb:{t['id']}")
        if r and t.get("booked_costs_rs") is None:
            change(t, r)
            n += 1
    PB.save(st)
    with con:
        for i, b in rows:
            r = res.get(f"oa:{i}")
            if r and b["pb"].get("booked_costs_rs") is None:
                change(b["pb"], r)
                con.execute("UPDATE trades SET body=? WHERE trade_id=?", (json.dumps(b), i))
                n += 1
    con.close()
    print(f"restated {n} trades")
    for b in PB.BOOKS:
        x = [t for t in st["trades"] if t["book"] == b and t["status"] == "closed"]
        print(f"  {b}: {len(x)} trades, was {sum(t.get('booked_pnl_rs', t['pnl_rs']) for t in x):,}, now {sum(t['pnl_rs'] for t in x):,}")


if __name__ == "__main__":
    {"compute": compute, "apply": apply}[sys.argv[1]](sys.argv[2])
