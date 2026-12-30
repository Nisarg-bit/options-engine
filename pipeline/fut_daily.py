"""Daily history of the stock futures, and one continuous series per stock (Phase 3a, step 1).

From NSE's F&O bhavcopy (UDiFF, one ~1.2 MB zip a day on nsearchives), only the stock-future
rows are kept, every contract, in one Parquet file that is never trimmed:

    data/fut_daily/raw.parquet   date, symbol, expiry, open, high, low, close, settle, oi, volume, lot

continuous() then joins the contracts into one series per stock for the Swing Lab:

  * the FRONT month, until ROLL_DAYS sessions before its expiry, then the next month, so a
    backtest never holds a contract into its last, thin days;
  * at each roll, every earlier price is multiplied by close(new) / close(old) on the day
    before the roll (both contracts traded then), so the roll is not read as a move; the
    roll dates are kept in `roll`;
  * splits, bonuses and demergers come from the cash history (stock_daily.events): a futures
    price drops with the stock on the ex-date, in every contract at once, which rolling
    cannot see;
  * renames are joined the way stock_daily joins them (ZOMATO -> ETERNAL).

    python fut_daily.py --update                     # every missing day since 1 Jul 2024
    python fut_daily.py --update --since 2026-11-01
    python fut_daily.py --from-csv data/bhavcopy     # build from cached full bhavcopy CSVs (no download)

Read-only towards trading: downloads public files, writes one local Parquet file.
"""
import glob
import io
import json
import os
import sys
import time
import zipfile
from datetime import date, timedelta

import pandas as pd

import project_paths

DIR = os.path.join(project_paths.ROOT, "data", "fut_daily")
STORE = os.path.join(DIR, "raw.parquet")
ABSENT = os.path.join(DIR, "absent.json")
START = date(2024, 7, 1)
ROLL_DAYS = 2                   # leave the front month this many sessions before its expiry
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36")
COLS = ["date", "symbol", "expiry", "open", "high", "low", "close", "settle", "oi", "volume", "lot"]


def _url(d):
    return f"https://nsearchives.nseindia.com/content/fo/BhavCopy_NSE_FO_0_0_0_{d:%Y%m%d}_F_0000.csv.zip"


KINDS = ("STF", "IDF")           # stock futures, and index futures (NIFTY etc.: the Swing Lab's market reference)


def parse(df, d=None):
    """Stock-future and index-future rows of one F&O bhavcopy -> DataFrame(COLS)."""
    s = df[df["FinInstrmTp"].isin(KINDS)]
    out = pd.DataFrame({
        "date": pd.Timestamp(d) if d is not None else pd.to_datetime(s["TradDt"]),
        "symbol": s["TckrSymb"].astype(str), "expiry": pd.to_datetime(s["XpryDt"]),
        "open": s["OpnPric"].astype(float), "high": s["HghPric"].astype(float), "low": s["LwPric"].astype(float),
        "close": s["ClsPric"].astype(float), "settle": s["SttlmPric"].astype(float),
        "oi": s["OpnIntrst"].astype("int64"), "volume": s["TtlTradgVol"].astype("int64"),
        "lot": s["NewBrdLotQty"].astype("int64")})
    return out[COLS].reset_index(drop=True)


def fetch(d, session=None):
    """One day's stock-future rows, or None when NSE has no file (holiday, weekend)."""
    import requests
    s = session or requests.Session()
    s.headers.update({"User-Agent": UA, "Accept": "*/*", "Referer": "https://www.nseindia.com/all-reports-derivatives"})
    r = s.get(_url(d), timeout=40)
    if r.status_code != 200 or len(r.content) < 1000:
        return None
    z = zipfile.ZipFile(io.BytesIO(r.content))
    return parse(pd.read_csv(z.open(z.namelist()[0]), low_memory=False), d)


def load_raw(path=STORE):
    try:
        df = pd.read_parquet(path)
        df["date"] = pd.to_datetime(df["date"])
        df["expiry"] = pd.to_datetime(df["expiry"])
        return df
    except (OSError, ValueError):
        return pd.DataFrame(columns=COLS)


def _save(have, frames, path):
    out = pd.concat(([have] if len(have) else []) + frames, ignore_index=True)
    out["date"] = pd.to_datetime(out["date"])
    out = out.drop_duplicates(["date", "symbol", "expiry"], keep="last").sort_values(["date", "symbol", "expiry"])
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    out[COLS].reset_index(drop=True).to_parquet(tmp, index=False)
    os.replace(tmp, path)


def update(since=START, today=None, fetcher=fetch, pause=0.5, path=STORE, absent_path=ABSENT, save_every=60):
    """Fetch every missing day (weekends too: special sessions) from `since`. Never trims.
    Saves every `save_every` days so a long backfill is not lost to one failure."""
    today = today or date.today()
    have = load_raw(path)
    known = {d.date() for d in have["date"].unique()} if len(have) else set()
    try:
        absent = set(json.load(open(absent_path)))
    except (OSError, ValueError):
        absent = set()
    want = [since + timedelta(days=i) for i in range((today - since).days + 1)]
    want = [d for d in want if d not in known and str(d) not in absent]
    session = None
    if want and fetcher is fetch:
        import requests
        session = requests.Session()
    frames, added, missing = [], 0, 0
    for d in want:
        try:
            got = fetcher(d, session=session)
        except Exception as e:  # noqa: BLE001 -- one bad day must not stop the backfill
            print(f"  {d}: {type(e).__name__}: {e}", flush=True)
            got = None
        if got is None:
            missing += 1
            if (today - d).days > 3:
                absent.add(str(d))
        elif len(got):
            frames.append(got)
            added += 1
        if frames and len(frames) % save_every == 0:
            _save(have, frames, path)
            have, frames = load_raw(path), []
        if pause and fetcher is fetch:
            time.sleep(pause)
    if frames:
        _save(have, frames, path)
    os.makedirs(os.path.dirname(absent_path), exist_ok=True)
    tmp = absent_path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(sorted(absent), f)
    os.replace(tmp, absent_path)
    return added, missing


def from_csv_dir(folder, path=STORE, rebuild=False):
    """Build raw.parquet from cached full F&O bhavcopy CSVs named YYYY-MM-DD.csv (pipeline/bhavcopy.py's cache).
    rebuild=True re-reads every file (e.g. after KINDS changed) and replaces those days."""
    have = load_raw(path)
    if rebuild:
        have = have.iloc[0:0]
    known = {d.date() for d in have["date"].unique()} if len(have) else set()
    frames = []
    for f in sorted(glob.glob(os.path.join(folder, "*.csv"))):
        try:
            d = date.fromisoformat(os.path.basename(f)[:10])
        except ValueError:
            continue
        if d in known:
            continue
        df = pd.read_csv(f, low_memory=False)
        if "FinInstrmTp" in df.columns:
            frames.append(parse(df, d))
    if frames:
        _save(have, frames, path)
    return len(frames)


def renames():
    """{old symbol: newest symbol} from the cash history's ISINs (stock_daily), so futures renamed
    with the company join up (ZOMATO -> ETERNAL). Empty when the cash history is not there."""
    try:
        import stock_daily as SD
        raw = SD.load_raw()
        if raw.empty:
            return {}
        u = SD.unify_names(raw)
        return {a: b for a, b in zip(raw["symbol"], u["symbol"]) if a != b}
    except Exception:  # noqa: BLE001
        return {}


def corporate_actions():
    """{symbol: [(ex-date, factor)]} from the cash history's splits, bonuses and demergers."""
    try:
        import stock_daily as SD
        out = {}
        for e in SD.events(SD.load_raw()):
            out.setdefault(e["symbol"], []).append((pd.Timestamp(e["date"]), float(e["factor"])))
        return out
    except Exception:  # noqa: BLE001
        return {}


MAX_CARRY = 0.10                # a month's roll never moves the price 10%; a factor beyond that is a bad print


def gap_actions(s):
    """{ex-date: factor} for splits and bonuses seen in the futures themselves: an open at a clean ratio of the
    previous close (stock_daily's rule). Covers stocks that are no longer in F&O, which the cash history
    (current F&O list only) never fetched: IGL's bonus (Jan 2025), NUVAMA's split (Dec 2025)."""
    try:
        import stock_daily as SD
    except ImportError:
        return {}
    out = {}
    o, c, d = s["open"].values, s["close"].values, s["date"].values
    for i in range(1, len(s)):
        if not c[i - 1] or not o[i] or o[i] / c[i - 1] >= SD.GAP_MAX:
            continue
        r_open, r_close = o[i] / c[i - 1], c[i] / c[i - 1]
        f = min(SD.RATIOS, key=lambda x: abs(r_open / x - 1))
        if abs(r_open / f - 1) <= SD.OPEN_TOL and abs(r_close / f - 1) <= SD.CLOSE_TOL:
            out[pd.Timestamp(d[i])] = f
    return out


def continuous(raw=None, roll_days=ROLL_DAYS, actions=None, rename=None):
    """One adjusted front-month series per stock:
    date, symbol, open, high, low, close (adjusted), raw_close, expiry, oi, volume, lot, adj, roll.

    roll = True on the first day of a new contract. adj = the factor applied to that row's raw
    prices (rolls and corporate actions after it, multiplied together)."""
    raw = load_raw() if raw is None else raw.copy()
    if raw.empty:
        return raw
    rename = renames() if rename is None else rename
    actions = corporate_actions() if actions is None else actions
    raw["symbol"] = raw["symbol"].map(lambda s: rename.get(s, s))
    from bisect import bisect_right
    cal = [pd.Timestamp(d) for d in sorted(raw["date"].unique())]
    pos = {d: i for i, d in enumerate(cal)}
    out = []
    for sym, g in raw.groupby("symbol"):
        by_day = {d: x.sort_values("expiry") for d, x in g.groupby("date")}
        days = sorted(by_day)
        rows = []
        for d in days:
            x = by_day[d]
            live = x[x["expiry"] >= d]
            if live.empty:
                continue
            pick = live.iloc[0]
            # sessions left in the front month after today (expiry day counts as a session)
            left = bisect_right(cal, pd.Timestamp(pick["expiry"])) - (pos[pd.Timestamp(d)] + 1)
            if left < roll_days and len(live) > 1:
                pick = live.iloc[1]
            rows.append(pick)
        if not rows:
            continue
        s = pd.DataFrame(rows).reset_index(drop=True)
        s["raw_close"] = s["close"]
        s["roll"] = s["expiry"].ne(s["expiry"].shift()) & s.index.to_series().gt(0)
        s["bad_roll"] = False
        adj = pd.Series(1.0, index=s.index)
        for i in s.index[s["roll"]]:
            prev_day, new_exp = s.at[i - 1, "date"], s.at[i, "expiry"]
            both = by_day.get(prev_day)
            new_row = both[both["expiry"] == new_exp] if both is not None else None
            f = None
            if new_row is not None and len(new_row):
                # settlement prices first: NSE sets them for every contract, while a thin next month's close can be
                # a stale print (CUB, NAVINFLUOR in Oct 2026 rolled on a 48% and 126% "carry" from closes)
                for col in ("settle", "close"):
                    a, b = float(new_row[col].iloc[0]), float(s.at[i - 1, col])
                    if a > 0 and b > 0 and abs(a / b - 1) <= MAX_CARRY:
                        f = a / b
                        break
            if f is None:
                s.at[i, "bad_roll"] = True                 # left unadjusted rather than adjusted by a nonsense factor
            else:
                adj.loc[: i - 1] *= f
        acts = dict((pd.Timestamp(ex), f) for ex, f in actions.get(sym, []))
        for ex, f in gap_actions(s).items():               # splits / bonuses the cash history does not cover
            acts.setdefault(ex, f)
        for ex, f in acts.items():
            adj.loc[s["date"] < ex] *= f
        for c in ("open", "high", "low", "close"):
            s[c] = s[c] * adj
        s["adj"] = adj
        out.append(s[["date", "symbol", "open", "high", "low", "close", "raw_close", "expiry", "oi", "volume", "lot", "adj", "roll", "bad_roll"]])
    return pd.concat(out, ignore_index=True).sort_values(["symbol", "date"]).reset_index(drop=True) if out else pd.DataFrame()


if __name__ == "__main__":
    a = sys.argv
    if "--update" in a:
        since = date.fromisoformat(a[a.index("--since") + 1]) if "--since" in a else START
        t0 = time.time()
        n, m = update(since=since)
        print(f"fut_daily: {n} days added, {m} without a file, {time.time() - t0:.0f}s -> {STORE}", flush=True)
    elif "--from-csv" in a:
        print(f"fut_daily: {from_csv_dir(a[a.index('--from-csv') + 1], rebuild='--rebuild' in a)} days added from CSVs -> {STORE}")
    else:
        print(__doc__)
