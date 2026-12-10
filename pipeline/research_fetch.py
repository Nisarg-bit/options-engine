"""Raw inputs for the per-stock research note (Phase 3b): Yahoo Finance company data, a Wikipedia
summary, and four economy prices. One JSON file per stock, refreshed when older than MAX_AGE_DAYS.

    data/research/raw/<SYMBOL>.json   {sym, fetched, yahoo: {...quoteSummary modules...}, wiki: {...}}
    data/research/macro.json          {oil, inr, metals, us: {now, chg3m}}  (refreshed every 6 hours)

Why not NSE: its quote and results API answers 403 Access Denied to the server (AWS) and to the
home connection alike (checked 10 Dec 2026), and so does BSE's. Yahoo's quoteSummary works from
the server with a session cookie and a crumb, which is what this file does. It is Yahoo's
unofficial endpoint, so it may change; each note says where its numbers come from.

    python research_fetch.py --update              # every F&O stock whose file is stale
    python research_fetch.py --update --sym TCS    # one stock, now
    python research_fetch.py --fill-wiki           # retry missing Wikipedia summaries only

Read-only: public pages only, polite (about one request a second), never logs in anywhere.
"""
import json
import os
import re
import sys
import time
import urllib.parse

import project_paths

DIR = os.path.join(project_paths.ROOT, "data", "research")
RAW = os.path.join(DIR, "raw")
MACRO = os.path.join(DIR, "macro.json")
MAX_AGE_DAYS = 7
PAUSE = 1.0
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
WIKI_UA = "options-engine research notes (personal, non-commercial)"
MODULES = "assetProfile,price,summaryDetail,defaultKeyStatistics,financialData,incomeStatementHistoryQuarterly,earningsHistory"
MACRO_SYMS = {"oil": "BZ=F", "inr": "USDINR=X", "metals": "HG=F", "us": "^GSPC"}


def yahoo_symbol(sym):
    """NSE symbol -> Yahoo's (M&M -> M%26M.NS when quoted; BAJAJ-AUTO stays)."""
    return f"{sym}.NS"


class Yahoo:
    """A cookie + crumb session for quoteSummary; re-made once if Yahoo answers 401."""

    def __init__(self, session=None):
        import requests
        self.s = session or requests.Session()
        self.s.headers.update({"User-Agent": UA, "Accept": "application/json,text/plain,*/*"})
        self.crumb = None

    def _crumb(self):
        self.s.get("https://fc.yahoo.com/", timeout=20)
        r = self.s.get("https://query2.finance.yahoo.com/v1/test/getcrumb", timeout=20)
        self.crumb = r.text.strip() if r.status_code == 200 and r.text and "<" not in r.text else None
        return self.crumb

    def summary(self, sym):
        for attempt in (1, 2):
            if not self.crumb and not self._crumb():
                raise RuntimeError("Yahoo gave no crumb")
            url = (f"https://query2.finance.yahoo.com/v10/finance/quoteSummary/{urllib.parse.quote(yahoo_symbol(sym))}"
                   f"?modules={MODULES}&crumb={urllib.parse.quote(self.crumb)}")
            r = self.s.get(url, timeout=25)
            if r.status_code == 401 and attempt == 1:
                self.crumb = None
                continue
            if r.status_code == 404:
                return None
            r.raise_for_status()
            res = (r.json().get("quoteSummary") or {}).get("result") or []
            return res[0] if res else None
        return None

    def chart(self, ysym, rng="6mo"):
        r = self.s.get(f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(ysym)}?interval=1d&range={rng}", timeout=20)
        r.raise_for_status()
        d = r.json()["chart"]["result"][0]
        return [x for x in d["indicators"]["quote"][0]["close"] if x]


def wiki(name, session=None):
    """Two or three sentences about the company from Wikipedia (Market Lab's matching rule)."""
    import requests
    if not name:
        return None
    s = session or requests.Session()
    h = {"User-Agent": WIKI_UA}
    short = re.sub(r"\b(limited|ltd\.?)$", "", name.strip(), flags=re.I).strip()
    words = [w for w in re.findall(r"[a-z0-9]+", short.lower()) if len(w) > 1 and w not in ("the", "and", "of", "india")]

    def matches(title):
        """Every main word of the company name in the page title: "HDFC Life" is not HDFC Bank, and
        "Mahindra Last Mile Mobility" is not Mahindra & Mahindra (Market Lab's any-one-word rule took both)."""
        t = re.findall(r"[a-z0-9]+", title.lower())
        return bool(words) and all(w in t for w in words)

    def get(url):
        """Wikipedia answers 429 when asked too fast (142 of 218 were refused on the first run): wait and retry."""
        for wait in (3, 8, 20, None):
            r = s.get(url, headers=h, timeout=15)
            if r.status_code != 429 or wait is None:
                return r
            time.sleep(wait)

    def summary(title):
        p = get("https://en.wikipedia.org/api/rest_v1/page/summary/" + urllib.parse.quote(title.replace(" ", "_")))
        if p.status_code == 429:
            raise RuntimeError("wikipedia rate limit")
        if p.status_code != 200:
            return None
        p = p.json()
        ext = p.get("extract") or ""
        if p.get("type") == "disambiguation" or not ext or not matches(p.get("title") or title):
            return None
        sent = re.split(r"(?<=[.!?])\s+", ext)
        return {"text": " ".join(sent[:3]), "url": (p.get("content_urls") or {}).get("desktop", {}).get("page"), "title": p.get("title") or title}

    try:
        hit = summary(short)                                      # the company's own name first (redirects followed)
        if hit:
            return hit
        q = get("https://en.wikipedia.org/w/api.php?action=query&list=search&format=json&srlimit=5&srsearch="
                + urllib.parse.quote(f"{short} company India")).json()
        for res in q.get("query", {}).get("search", []):
            if matches(res["title"]):
                hit = summary(res["title"])
                if hit:
                    return hit
    except RuntimeError:                                          # rate-limited: the caller decides
        raise
    except Exception:  # noqa: BLE001 -- no summary is fine; the note says so
        return None
    return None


def raw_path(sym):
    return os.path.join(RAW, re.sub(r"[^A-Za-z0-9&_-]", "_", sym) + ".json")


def load_raw(sym):
    try:
        with open(raw_path(sym)) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def stale(sym, now=None, max_age_days=MAX_AGE_DAYS):
    r = load_raw(sym)
    return not r or (now or time.time()) - r.get("fetched", 0) > max_age_days * 86400


def _write(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(obj, f, separators=(",", ":"))
    os.replace(tmp, path)


def fetch_one(sym, yahoo, session=None):
    y = yahoo.summary(sym)
    name = ((y or {}).get("price") or {}).get("longName") or ((y or {}).get("price") or {}).get("shortName")
    try:
        w = wiki(name, session)
    except RuntimeError:                                          # Wikipedia busy: keep the summary we had
        w = (load_raw(sym) or {}).get("wiki")
    rec = {"sym": sym, "fetched": int(time.time()), "yahoo": y, "wiki": w}
    _write(raw_path(sym), rec)
    return rec


def fill_wiki(pause=2.0):
    """Retry the Wikipedia summary for stocks that have none, keeping their Yahoo data. Returns how many were found."""
    import glob
    import requests
    s, found = requests.Session(), 0
    for path in sorted(glob.glob(os.path.join(RAW, "*.json"))):
        with open(path) as f:
            rec = json.load(f)
        if rec.get("wiki") or rec.get("wiki_checked"):
            continue
        p = (rec.get("yahoo") or {}).get("price") or {}
        try:
            rec["wiki"] = wiki(p.get("longName") or p.get("shortName"), s)
        except RuntimeError:
            time.sleep(30)
            continue
        rec["wiki_checked"] = int(time.time())          # looked properly once; the weekly refresh tries again
        found += rec["wiki"] is not None
        _write(path, rec)
        time.sleep(pause)
    return found


def macro(yahoo, max_age_s=6 * 3600):
    try:
        with open(MACRO) as f:
            m = json.load(f)
        if time.time() - m.get("fetched", 0) < max_age_s:
            return m
    except (OSError, ValueError):
        pass
    out = {"fetched": int(time.time())}
    for k, ys in MACRO_SYMS.items():
        try:
            c = yahoo.chart(ys)
            out[k] = {"now": round(c[-1], 2), "chg3m": round((c[-1] / c[-64] - 1) * 100, 1) if len(c) > 64 else None}
        except Exception:  # noqa: BLE001
            pass
    _write(MACRO, out)
    return out


def update(symbols, force=False, pause=PAUSE, yahoo=None):
    """Refresh every stale stock (all of them with force). Returns (fetched, failed, skipped)."""
    import requests
    s = requests.Session()
    yahoo = yahoo or Yahoo(s)
    macro(yahoo)
    done = bad = skip = 0
    for sym in sorted(symbols):
        if not force and not stale(sym):
            skip += 1
            continue
        try:
            fetch_one(sym, yahoo, s)
            done += 1
        except Exception as e:  # noqa: BLE001 -- one stock must not stop the rest
            bad += 1
            print(f"  {sym}: {type(e).__name__}: {e}", flush=True)
        time.sleep(pause)
    return done, bad, skip


if __name__ == "__main__":
    a = sys.argv
    if "--fill-wiki" in a:
        print("wikipedia summaries found:", fill_wiki())
    if "--update" in a:
        if "--sym" in a:
            syms = [a[a.index("--sym") + 1]]
        else:
            import hl52
            syms = hl52.fo_symbols()
        t0 = time.time()
        n, b, k = update(syms, force="--sym" in a or "--force" in a)
        print(f"research_fetch: {n} fetched, {b} failed, {k} fresh, {time.time() - t0:.0f}s -> {RAW}", flush=True)
    elif "--fill-wiki" not in a:
        print(__doc__)
