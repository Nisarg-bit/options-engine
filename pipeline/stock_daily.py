"""Daily price history of the F&O stocks, from NSE's cash-market bhavcopy (Phase 2.1).

The same daily file hl52.py downloads (UDiFF CM, one ~200 KB zip per trading day), but kept in
full and never trimmed, so daily candles, sector-vs-NIFTY over weeks and months, and later the
Swing Lab all read one history:

    data/stock_daily/daily.parquet   date, symbol, isin, open, high, low, close, prev_close,
                                     volume, value, trades        (raw, as NSE published them)

    python stock_daily.py --update                    # fetch every missing day since 1 Jul 2024
    python stock_daily.py --update --since 2026-11-01 # a shorter backfill
    python stock_daily.py --events                    # splits / bonuses found, per stock

Cash prices, not futures: one continuous series per stock with no monthly rolls to stitch.
hl52.py is left exactly as it is (it keeps one trimmed year for the 52-week levels).

Splits and bonuses. NSE's prev_close is NOT adjusted (HDFCBANK's 1:1 bonus, 26 Aug 2025: prev
close 1,964.1, open 979.5). What gives them away is the size and shape of the gap: on the
ex-date the stock opens at a clean fraction of the day before (1/2 for HDFCBANK, 1/10 for
BAJFINANCE's split + bonus, 1/3 for BSE's 2:1 bonus), and a real sell-off almost never lands on
one. A day is a corporate action when open / close(t-1) is below 0.70 and within 4% of one of
RATIOS, and the close agrees within 10%. stock_daily_overrides.json (next to this file, in git)
adds or removes one by hand, e.g. demergers ({"add": [{symbol, date, factor}], "remove": [{symbol, date}]}). load()
multiplies every earlier price by the product of the later factors (and divides volume), so a
split is not read as a -50% day. Raw rows stay untouched on disk.

Weekends are fetched too: NSE holds special sessions on some (Budget day, Muhurat trading), and
they belong in a daily history.

Renames. A renamed company keeps its ISIN (ZOMATO -> ETERNAL), so rows are joined on ISIN and
labelled with the newest symbol. A split usually brings a NEW ISIN under the SAME symbol, which
the symbol join already covers.

Read-only towards trading: this downloads public files and writes one local Parquet file.
"""
import io
import json
import os
import sys
import time
import zipfile
from datetime import date, timedelta

import pandas as pd

import hl52
import project_paths

DIR = os.path.join(project_paths.ROOT, "data", "stock_daily")
STORE = os.path.join(DIR, "daily.parquet")
ABSENT = os.path.join(DIR, "absent.json")
OVERRIDE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "stock_daily_overrides.json")   # versioned
START = date(2024, 7, 1)          # UDiFF CM files begin in July 2024
# Price factors of the usual splits and bonuses: split 1:2 or bonus 1:1 = 1/2, bonus 1:2 = 2/3,
# bonus 2:1 = 1/3, 3:1 = 1/4, 4:1 or split 1:5 = 1/5, 3:2 = 2/5, split 1:10 = 1/10, 1:20 = 1/20.
RATIOS = (1 / 2, 2 / 3, 1 / 3, 1 / 4, 1 / 5, 2 / 5, 1 / 10, 1 / 20)
GAP_MAX = 0.70                    # only an open below 70% of the last close is considered
OPEN_TOL, CLOSE_TOL = 0.04, 0.10
COLS = ["date", "symbol", "isin", "open", "high", "low", "close", "prev_close", "volume", "value", "trades"]


def parse(csv_bytes, symbols=None, isins=None):
    """EQ rows of one CM bhavcopy -> DataFrame(COLS without date). Keeps a row when its symbol is
    in `symbols` or its ISIN is in `isins` (both None: keep every EQ row)."""
    use = ["TckrSymb", "SctySrs", "ISIN", "OpnPric", "HghPric", "LwPric", "ClsPric", "PrvsClsgPric",
           "TtlTradgVol", "TtlTrfVal", "TtlNbOfTxsExctd"]
    df = pd.read_csv(io.BytesIO(csv_bytes), usecols=use)
    df = df[df["SctySrs"] == "EQ"]
    if symbols is not None or isins is not None:
        keep = df["TckrSymb"].isin(symbols or ()) | df["ISIN"].isin(isins or ())
        df = df[keep]
    return pd.DataFrame({
        "symbol": df["TckrSymb"].astype(str), "isin": df["ISIN"].astype(str),
        "open": df["OpnPric"].astype(float), "high": df["HghPric"].astype(float),
        "low": df["LwPric"].astype(float), "close": df["ClsPric"].astype(float),
        "prev_close": df["PrvsClsgPric"].astype(float),
        "volume": df["TtlTradgVol"].astype("int64"), "value": df["TtlTrfVal"].astype(float),
        "trades": df["TtlNbOfTxsExctd"].astype("int64")})


def fetch(d, session=None, symbols=None, isins=None):
    """One day's rows, or None when NSE has no file for that day (holiday, weekend)."""
    import requests
    s = session or requests.Session()
    s.headers.update({"User-Agent": hl52.UA, "Accept": "*/*", "Referer": "https://www.nseindia.com/all-reports"})
    r = s.get(hl52._url(d), timeout=30)
    if r.status_code != 200 or len(r.content) < 1000:
        return None
    z = zipfile.ZipFile(io.BytesIO(r.content))
    out = parse(z.read(z.namelist()[0]), symbols, isins)
    out.insert(0, "date", pd.Timestamp(d))
    return out


def load_raw(path=STORE):
    try:
        return pd.read_parquet(path)
    except (OSError, ValueError):
        return pd.DataFrame(columns=COLS)


def _current_isins(symbols, fetcher, session, today, have):
    """ISINs of today's F&O stocks: from the stored history if it is recent, else from the newest
    file NSE has. Needed so a backfill keeps a renamed stock's older rows (old symbol, same ISIN)."""
    if len(have):
        last = have[have["date"] == have["date"].max()]
        got = set(last.loc[last["symbol"].isin(symbols), "isin"])
        if got:
            return got
    for back in range(0, 8):
        d = today - timedelta(days=back)
        if d.weekday() >= 5:
            continue
        try:
            rows = fetcher(d, session=session, symbols=symbols, isins=None)
        except Exception:  # noqa: BLE001
            rows = None
        if rows is not None and len(rows):
            return set(rows["isin"])
    return set()


def update(since=START, today=None, fetcher=fetch, symbols=None, pause=0.4, path=STORE, absent_path=ABSENT):
    """Fetch every missing weekday from `since` to `today`. Nothing is ever trimmed.
    Returns (added_days, missing_days)."""
    today = today or date.today()
    symbols = symbols if symbols is not None else hl52.fo_symbols()
    if not symbols:
        # An empty filter would keep no rows from any file; never run it (it would look like 600 holidays).
        raise RuntimeError("no F&O stock symbols (instrument master has no kind == 'stock' rows); nothing fetched")
    have = load_raw(path)
    if len(have):
        have["date"] = pd.to_datetime(have["date"])
    known = {d.date() for d in have["date"].unique()} if len(have) else set()
    try:
        absent = set(json.load(open(absent_path)))
    except (OSError, ValueError):
        absent = set()
    want = [since + timedelta(days=i) for i in range((today - since).days + 1)]
    want = [d for d in want if d not in known and str(d) not in absent]     # weekends too: special sessions
    session = None
    if want and fetcher is fetch:
        import requests
        session = requests.Session()
    isins = _current_isins(symbols, fetcher, session, today, have) if want else set()
    frames, added, missing = [], 0, 0
    for d in want:
        try:
            got = fetcher(d, session=session, symbols=symbols, isins=isins)
        except Exception as e:  # noqa: BLE001 -- one bad day must not stop the backfill
            print(f"  {d}: {type(e).__name__}: {e}", flush=True)
            got = None
        if got is None:                                    # NSE has no file: holiday or weekend
            missing += 1
            if (today - d).days > 3:
                absent.add(str(d))
        elif got.empty:                                    # a file, but none of our stocks: not a holiday
            missing += 1
            print(f"  {d}: file had none of the {len(symbols)} F&O stocks", flush=True)
        else:
            frames.append(got)
            added += 1
        if pause and fetcher is fetch:
            time.sleep(pause)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if frames:
        out = pd.concat(([have] if len(have) else []) + frames, ignore_index=True)
        out["date"] = pd.to_datetime(out["date"])
        out = out.drop_duplicates(["date", "symbol"], keep="last").sort_values(["date", "symbol"])
        tmp = path + ".tmp"
        out[COLS].reset_index(drop=True).to_parquet(tmp, index=False)
        os.replace(tmp, path)
    tmp = absent_path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(sorted(absent), f)
    os.replace(tmp, absent_path)
    return added, missing


def unify_names(df):
    """Label every row with the newest symbol its ISIN traded under (renames). A symbol whose ISIN
    changed (a split's new ISIN) keeps its symbol, so it is one series either way."""
    if df.empty:
        return df
    last = df.sort_values("date").groupby("isin")["symbol"].last()
    out = df.copy()
    out["symbol"] = out["isin"].map(last).fillna(out["symbol"])
    return out


def _override(path=OVERRIDE):
    try:
        with open(path) as f:
            o = json.load(f)
        return o.get("add", []), {(r["symbol"], r["date"]) for r in o.get("remove", [])}
    except (OSError, ValueError):
        return [], set()


def events(df, override_path=OVERRIDE):
    """Splits and bonuses: [{symbol, date, factor}], factor = new price / old price (e.g. 0.5).

    Found from the ex-date gap (see the module docstring): open / previous close below GAP_MAX,
    within OPEN_TOL of a standard ratio, with the close within CLOSE_TOL of it too. Hand-kept
    additions and removals in actions_override.json are applied last."""
    out = []
    if not df.empty:
        for sym, g in unify_names(df).sort_values("date").groupby("symbol"):
            dates, op, cl = g["date"].tolist(), g["open"].tolist(), g["close"].tolist()
            for i in range(1, len(g)):
                prev = cl[i - 1]
                if not prev or not op[i] or op[i] / prev >= GAP_MAX:
                    continue
                r_open, r_close = op[i] / prev, cl[i] / prev
                f = min(RATIOS, key=lambda x: abs(r_open / x - 1))
                if abs(r_open / f - 1) <= OPEN_TOL and abs(r_close / f - 1) <= CLOSE_TOL:
                    out.append({"symbol": sym, "date": pd.Timestamp(dates[i]).date().isoformat(), "factor": round(f, 6)})
    add, remove = _override(override_path)
    present = set(unify_names(df)["symbol"]) if not df.empty else set()
    out = [e for e in out if (e["symbol"], e["date"]) not in remove]
    have = {(e["symbol"], e["date"]) for e in out}
    out += [{"symbol": a["symbol"], "date": a["date"], "factor": float(a["factor"])} for a in add
            if a["symbol"] in present and (a["symbol"], a["date"]) not in have]
    return sorted(out, key=lambda e: (e["date"], e["symbol"]))


def load(path=STORE, adjusted=True, symbols=None, override_path=OVERRIDE):
    """History for charts and studies: one row per (symbol, date), renames joined.

    adjusted=True: prices before a split/bonus are scaled by the later factors (and volume by
    their inverse), with the cumulative factor in column `adj`. adjusted=False: as NSE published."""
    df = load_raw(path)
    if df.empty:
        return df
    df["date"] = pd.to_datetime(df["date"])
    df = unify_names(df)
    if symbols is not None:
        df = df[df["symbol"].isin(symbols)]
    df = df.sort_values(["symbol", "date"]).reset_index(drop=True)
    df["adj"] = 1.0
    if adjusted:
        for ev in events(df, override_path=override_path):
            m = (df["symbol"] == ev["symbol"]) & (df["date"] < pd.Timestamp(ev["date"]))
            df.loc[m, "adj"] *= ev["factor"]
        for c in ("open", "high", "low", "close", "prev_close"):
            df[c] = df[c] * df["adj"]
        df["volume"] = (df["volume"] / df["adj"]).round().astype("int64")
    return df


NODE = "/daily"            # Firebase: /daily/<KEY> = one stock's adjusted daily candles (Phase 2.4)


def fb_key(sym):
    """Firebase keys cannot hold . $ # [ ] / (same rule as ml_tape.key)."""
    for ch in ".$#[]/":
        sym = sym.replace(ch, "_")
    return sym


def payloads(df=None):
    """{key: {sym, t: [dates], o, h, l, c, v, actions: [{date, factor}]}} from load(): adjusted
    candles, compact (parallel arrays), one node per stock so a chart downloads only its own."""
    df = load() if df is None else df
    if df.empty:
        return {}
    ev = {}
    for e in events(load_raw()):
        ev.setdefault(e["symbol"], []).append({"date": e["date"], "factor": e["factor"]})
    out = {}
    for sym, g in df.groupby("symbol"):
        r2 = lambda s: [round(float(x), 2) for x in s]
        out[fb_key(sym)] = {"sym": sym, "t": [d.date().isoformat() for d in g["date"]],
                            "o": r2(g["open"]), "h": r2(g["high"]), "l": r2(g["low"]), "c": r2(g["close"]),
                            "v": [int(x) for x in g["volume"]], "actions": ev.get(sym, [])}
    return out


def publish(dry=False, per_write=20):
    """Write every stock's candles to /daily (charts fetch one stock when its page opens).
    Writes are not what the Firebase plan bills; downloads are, and those happen per viewed stock."""
    data = payloads()
    size = len(json.dumps(data, separators=(",", ":")))
    if dry or not data:
        return len(data), size
    import firebase_admin
    from firebase_admin import credentials, db as rtdb
    url = os.environ.get("FIREBASE_DB_URL", "").strip()
    if not url:
        raise RuntimeError("FIREBASE_DB_URL is not set -- put it in /home/ubuntu/.env")
    if not firebase_admin._apps:
        cred = os.environ.get("FIREBASE_CREDENTIALS", "/home/ubuntu/.firebase-service-account.json")
        firebase_admin.initialize_app(credentials.Certificate(cred), {"databaseURL": url})
    keys = sorted(data)
    ref = rtdb.reference(NODE)
    for i in range(0, len(keys), per_write):
        ref.update({k: data[k] for k in keys[i:i + per_write]})
    return len(data), size


if __name__ == "__main__":
    if "--publish" in sys.argv and "--update" not in sys.argv:
        n, size = publish(dry="--dry" in sys.argv)
        print(f"stock_daily: {n} stocks, {size / 1e6:.1f} MB -> {NODE}", flush=True)
        sys.exit(0)
    if "--update" in sys.argv:
        a = sys.argv
        since = date.fromisoformat(a[a.index("--since") + 1]) if "--since" in a else START
        t0 = time.time()
        n, m = update(since=since)
        print(f"stock_daily: {n} days added, {m} without a file, {time.time() - t0:.0f}s -> {STORE}", flush=True)
        if "--publish" in a:
            k, size = publish(dry="--dry" in a)
            print(f"stock_daily: {k} stocks, {size / 1e6:.1f} MB -> {NODE}", flush=True)
    elif "--events" in sys.argv:
        for ev in events(load_raw()):
            print(f"{ev['date']}  {ev['symbol']:14s} factor {ev['factor']}")
    else:
        print(__doc__)
