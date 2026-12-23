"""Research note per F&O stock (Phase 3b): what the company does, its results, finances, valuation against
peers, the industry and economy around it, a SWOT and a score out of 100. Rules only; nothing is invented.

Ported from Market Lab (https://github.com/heysanjeevv/market-lab, lab/research.py `build`, MIT; see
THIRD_PARTY.md). Scores, weights, SWOT rules and summary sentences are Market Lab's. What changed:

  * Company figures come from Yahoo (pipeline/research_fetch.py), because NSE refuses our requests from
    both the server and the PC. Yahoo gives 4 quarters, not 8, so growth is Yahoo's latest quarter against
    the same quarter a year earlier (revenueGrowth / earningsGrowth), and debt/equity is Yahoo's.
  * Industry description and economic drivers: NSE's own basic-industry label (research/nse_classification.json)
    looked up in Market Lab's table (research/industries.py).
  * Sector P/E: the median P/E of the F&O stocks in the same NSE industry (NSE's sector P/E is not reachable).
  * Price, trend and sector strength: the continuous futures series (pipeline/fut_daily.py) and NIFTY futures.

    python research_note.py --sym TCS          # print one note
    python research_note.py --all --out DIR    # build every note to DIR/<SYM>.json
"""
import json
import os
import sys
import time

import numpy as np
import pandas as pd

import industries as I

HERE = os.path.dirname(os.path.abspath(__file__))
CLASS = os.path.join(HERE, "nse_classification.json")
SOURCES = ["Yahoo Finance (company profile, results, valuation)", "Wikipedia",
           "NSE F&O bhavcopy (prices)", "Yahoo (crude, dollar-rupee, copper, S&P 500)",
           "Scoring and SWOT rules: Market Lab (MIT)"]


def load_class(path=CLASS):
    with open(path) as f:
        return json.load(f)


def R(d, k):
    """Yahoo's {raw, fmt} value, or None."""
    v = (d or {}).get(k)
    if isinstance(v, dict):
        v = v.get("raw")
    return v if isinstance(v, (int, float)) and np.isfinite(v) else None


def clip(x, lo, hi):
    return max(lo, min(hi, x))


def lin(v, a, b):
    """Map v from [a, b] to [0, 10]."""
    if v is None:
        return None
    return round(clip((v - a) / (b - a) * 10, 0, 10), 1)


def mean_of(*xs):
    xs = [x for x in xs if x is not None]
    return round(float(np.mean(xs)), 1) if xs else None


def facts(raw):
    """The few numbers a note needs, from one research_fetch record (all money in Rs crore)."""
    y = (raw or {}).get("yahoo") or {}
    pr, sd, fd, ks = y.get("price") or {}, y.get("summaryDetail") or {}, y.get("financialData") or {}, y.get("defaultKeyStatistics") or {}
    ap = y.get("assetProfile") or {}
    qs = ((y.get("incomeStatementHistoryQuarterly") or {}).get("incomeStatementHistory")) or []
    res = []
    for q in qs:
        end = R(q, "endDate")
        if not end:
            continue
        d = pd.Timestamp(end, unit="s")
        inc, pat = R(q, "totalRevenue"), R(q, "netIncome")
        res.append({"date": str(d.date()), "label": d.strftime("%b %y"),
                    "income": round(inc / 1e7, 1) if inc else None, "profit": round(pat / 1e7, 1) if pat is not None else None})
    res.sort(key=lambda x: x["date"])
    de = R(fd, "debtToEquity")
    return {"name": pr.get("longName") or pr.get("shortName"), "mcap_cr": (R(pr, "marketCap") or R(sd, "marketCap") or 0) / 1e7,
            "ltp": R(pr, "regularMarketPrice"), "pe": R(sd, "trailingPE"), "pb": R(ks, "priceToBook"),
            "roe": R(fd, "returnOnEquity"), "de": de / 100 if de is not None else None,
            "g_inc": (R(fd, "revenueGrowth") * 100) if R(fd, "revenueGrowth") is not None else None,
            "g_pat": (R(fd, "earningsGrowth") * 100) if R(fd, "earningsGrowth") is not None else None,
            "margin": (R(fd, "profitMargins") * 100) if R(fd, "profitMargins") is not None else None,
            "div_yield": R(sd, "dividendYield"), "high52": R(sd, "fiftyTwoWeekHigh"), "low52": R(sd, "fiftyTwoWeekLow"),
            "employees": ap.get("fullTimeEmployees"), "website": ap.get("website"),
            "about": ap.get("longBusinessSummary"), "yahoo_industry": ap.get("industry"), "results": res}


def industry_pe(sym, cls, all_facts):
    """Median P/E of the F&O stocks in the same NSE industry (3 or more), else the same sector."""
    me = cls.get(sym) or {}
    for key in ("industry", "sector"):
        pes = [all_facts[s]["pe"] for s, c in cls.items() if c.get(key) == me.get(key) and s in all_facts
               and all_facts[s].get("pe") and 0 < all_facts[s]["pe"] < 300]
        if len(pes) >= 3:
            return round(float(np.median(pes)), 1)
    return None


def peers(sym, cls, all_facts):
    me = cls.get(sym) or {}
    same = [s for s, c in cls.items() if c.get("basic") == me.get("basic") and s != sym and s in all_facts]
    if len(same) < 3:
        same = [s for s, c in cls.items() if c.get("industry") == me.get("industry") and s != sym and s in all_facts]
    same.sort(key=lambda s: -(all_facts[s].get("mcap_cr") or 0))
    return [{"sym": s, "name": (all_facts[s].get("name") or s)[:28], "mcap_cr": round(all_facts[s].get("mcap_cr") or 0),
             "pe": round(all_facts[s]["pe"], 1) if all_facts[s].get("pe") else None} for s in same[:6]]


def ret(closes, days):
    if closes is None or len(closes) <= days:
        return None
    return round(float((closes[-1] / closes[-1 - days] - 1) * 100), 1)


def sector_strength(sym, cls, closes):
    me = cls.get(sym) or {}
    r = [x for x in (ret(closes.get(s), 63) for s, c in cls.items() if c.get("sector") == me.get("sector")) if x is not None]
    n = ret(closes.get("NIFTY"), 63)
    med = round(float(np.median(r)), 1) if r else None
    return {"sector": me.get("sector"), "sector_3m": med, "nifty_3m": n,
            "rel": round(med - n, 1) if med is not None and n is not None else None, "n": len(r)}


def tech_of(series, nifty_tab):
    """Trend facts from one stock's continuous futures frame (swing_lab.series_from format)."""
    try:
        import swing_lab as S
        if series is None or len(series) <= 260:
            return {}
        f = S.features(series[series["volume"] > 0], nifty_tab)
        i = f["n"] - 1
        c = f["c"]
        return {"uptrend": bool(f["uptrend"][i]), "rs63": round(float(f["rs63"][i]), 1) if np.isfinite(f["rs63"][i]) else None,
                "from_high": round(float((c[i] / f["hh252"][i] - 1) * 100), 1) if np.isfinite(f["hh252"][i]) else None,
                "atr_pct": round(float(f["atr"][i] / c[i] * 100), 2), "ret1y": ret(c, 250), "ret3m": ret(c, 63)}
    except Exception:  # noqa: BLE001 -- a note without the price section is still useful
        return {}


def economy(drivers, mac):
    econ, tail = [], 0.0
    for fac, eff, why in drivers:
        reading = mac.get(fac) if isinstance(mac.get(fac), dict) else None
        push = None
        if reading and reading.get("chg3m") is not None and eff != 0:
            ch = reading["chg3m"]
            if abs(ch) >= (1.5 if fac == "inr" else 3):
                push = eff * (1 if ch > 0 else -1)
                tail += push
        elif reading and reading.get("chg3m") is not None and abs(reading["chg3m"]) >= 10:
            push, tail = 0, tail - .5          # a two-way driver moving this much is a risk either way
        econ.append({"factor": fac, "name": I.FACTOR_NAMES.get(fac, fac), "effect": eff, "why": why, "reading": reading, "push": push})
    return econ, tail


W = {"Business": 15, "Growth": 20, "Profitability": 15, "Financial health": 15, "Valuation": 15, "Industry & economy": 10, "Momentum": 10}


def build(sym, raw, cls, all_facts, mac, closes=None, series=None, nifty_tab=None, now=None):
    q = all_facts.get(sym) or facts(raw)
    c = cls.get(sym) or {}
    macro_name, basic = c.get("macro") or "", c.get("basic") or ""
    what, drivers = I.lookup(basic, macro_name)
    fin = q["results"]
    mcap_cr = q["mcap_cr"] or 0
    fs = macro_name == "Financial Services"
    closes = closes or {}

    # ---------- results (Yahoo: 4 quarters)
    inc = [x["income"] for x in fin if x["income"] is not None]
    pat = [x["profit"] for x in fin if x["profit"] is not None]
    ttm_inc = round(sum(inc[-4:]), 1) if len(inc) >= 4 else None
    ttm_pat = round(sum(pat[-4:]), 1) if len(pat) >= 4 else None
    g_inc, g_pat = q["g_inc"], q["g_pat"]
    if fs:
        g_inc = None              # Yahoo's bank/NBFC "revenue" mixes interest lines (HDFC Bank showed +81%); profit decides
    g_inc = g_inc if g_inc is None or abs(g_inc) <= 150 else None
    g_pat = g_pat if g_pat is None or abs(g_pat) <= 300 else None
    margin = ttm_pat / ttm_inc * 100 if ttm_inc and ttm_pat is not None else q.get("margin")   # Yahoo's own when a quarter is blank
    norm = I.MARGIN_NORM.get(macro_name, 8)
    profit_q = sum(1 for p in pat if p > 0)
    pe, spe = q["pe"], industry_pe(sym, cls, all_facts)
    if (not pe or pe <= 0) and ttm_pat and ttm_pat > 0 and mcap_cr:
        pe = mcap_cr / ttm_pat
    de = q["de"]
    sec = sector_strength(sym, cls, closes)
    pr = peers(sym, cls, all_facts)
    tech = tech_of(series, nifty_tab) if nifty_tab is not None else {}
    econ, tail = economy(drivers, mac or {})

    # ---------- scores (0-10 each), Market Lab's rules
    sc = {}
    size = lin(np.log10(max(mcap_cr, 1)), 2.5, 5.3)              # ~Rs 300 cr .. Rs 2 lakh cr
    cons = profit_q / max(len(pat), 1) * 10 if pat else None
    sc["Business"] = mean_of(size, cons)
    sc["Growth"] = mean_of(lin(g_inc, -10, 25), lin(g_pat, -20, 40))
    sc["Profitability"] = lin(margin / norm if margin is not None else None, 0, 2)
    if fs:
        sc["Financial health"] = round(cons, 1) if cons is not None else None
    else:
        de_s = None if de is None else (10 if de < .3 else 8 if de < .6 else 6 if de < 1 else 3.5 if de < 2 else 1)
        sc["Financial health"] = mean_of(de_s, cons)
    if pe and pe > 0 and spe:
        r = pe / spe
        v = 9 if r <= .7 else 7.5 if r <= .9 else 6 if r <= 1.1 else 4.5 if r <= 1.4 else 3 if r <= 2 else 1.5
        if g_pat is not None and g_pat > 25 and r < 1.6:
            v = min(10, v + 1.5)
        sc["Valuation"] = v
    else:
        sc["Valuation"] = 2 if ttm_pat is not None and ttm_pat <= 0 else None
    ind = lin(sec.get("rel"), -10, 10)
    sc["Industry & economy"] = round(clip((ind if ind is not None else 5) + tail * 1.5, 0, 10), 1)
    if tech:
        m = (4 if tech.get("uptrend") else 0) + (lin(tech.get("from_high"), -30, 0) or 0) * .3 + (3 if (tech.get("rs63") or 0) > 0 else 0)
        sc["Momentum"] = round(clip(m, 0, 10), 1)
    have = {k: v for k, v in sc.items() if v is not None}
    total = round(sum(have[k] * W[k] for k in have) / sum(W[k] for k in have) * 10) if have else None
    grade = None if total is None else ("Strong" if total >= 75 else "Good" if total >= 62 else "Average" if total >= 48 else "Weak" if total >= 35 else "Poor")

    # ---------- SWOT
    s_, w_, o_, t_ = [], [], [], []
    if g_pat is not None and g_pat > 20: s_.append(f"Profit is growing fast: up {g_pat:.0f}% on the same quarter a year earlier.")
    if g_inc is not None and g_inc > 15: s_.append(f"Sales are growing: up {g_inc:.0f}% on a year earlier.")
    if margin is not None and margin >= norm: s_.append(f"Keeps a healthy share of sales as profit ({margin:.1f}%, typical for its kind is ~{norm}%).")
    if pat and profit_q == len(pat) and len(pat) >= 4: s_.append(f"Made a profit in every one of the last {len(pat)} quarters.")
    if not fs and de is not None and de < .3: s_.append("Very little debt.")
    if pr and mcap_cr and all(mcap_cr >= p["mcap_cr"] for p in pr): s_.append("The biggest company in its industry among F&O stocks.")
    if tech.get("rs63") and tech["rs63"] > 10: s_.append(f"The share has beaten Nifty by {tech['rs63']:.0f} points over 3 months.")
    if margin is not None and margin < norm / 2: w_.append(f"Thin profit margin ({margin:.1f}% of sales), so small cost changes hurt.")
    if g_pat is not None and g_pat < -10: w_.append(f"Profit fell {abs(g_pat):.0f}% against a year earlier.")
    if g_inc is not None and g_inc < -5: w_.append(f"Sales shrank {abs(g_inc):.0f}% against a year earlier.")
    if pat and profit_q < len(pat): w_.append(f"Made a loss in {len(pat) - profit_q} of the last {len(pat)} quarters.")
    if not fs and de is not None and de > 1.5: w_.append(f"Carries a lot of debt (debt {de:.1f}x its own capital).")
    if pe and spe and pe > 1.5 * spe: w_.append(f"Expensive: {pe:.0f}x its yearly profit against ~{spe:.0f}x for its industry.")
    if sec.get("rel") is not None and sec["rel"] > 3: o_.append(f"Its sector ({sec['sector']}) has beaten Nifty by {sec['rel']:.0f} points over 3 months: money is flowing in.")
    for e in econ:
        if e["push"] == 1: o_.append(f"{e['name']} is moving in its favour ({e['why']}).")
        if e["push"] == -1: t_.append(f"{e['name']} is moving against it ({e['why']}).")
        if e["push"] == 0: t_.append(f"{e['name']} moved {e['reading']['chg3m']:+.0f}% in 3 months; big swings hurt it ({e['why']}).")
    if pe and spe and pe < .85 * spe and (g_pat or 0) > 0: o_.append(f"Cheaper than its industry ({pe:.0f}x vs ~{spe:.0f}x profit) while profit is still growing.")
    if tech.get("uptrend") and tech.get("from_high") is not None and tech["from_high"] > -8: o_.append("Share is in an uptrend and close to its 52-week high.")
    if any(e["factor"] == "reg" for e in econ): t_.append("Depends on government or regulator decisions (" + next(e["why"] for e in econ if e["factor"] == "reg") + ").")
    if any(e["factor"] == "china" for e in econ): t_.append("Cheap Chinese imports can cut its selling prices.")
    if sec.get("rel") is not None and sec["rel"] < -3: t_.append(f"Its sector has lagged Nifty by {abs(sec['rel']):.0f} points over 3 months.")
    if tech.get("atr_pct") and tech["atr_pct"] > 3.5: t_.append(f"The share swings a lot (about {tech['atr_pct']:.1f}% on a normal day).")
    if tech.get("from_high") is not None and tech["from_high"] < -30: t_.append(f"The share is {abs(tech['from_high']):.0f}% below its 52-week high.")

    # ---------- plain-language summary
    size_word = "very large" if mcap_cr >= 100000 else "large" if mcap_cr >= 50000 else "mid-sized" if mcap_cr >= 15000 else "small" if mcap_cr >= 3000 else "very small"
    lines = [f"{q['name'] or sym}: {what}",
             f"It is a {size_word} company: the market values the whole business at about ₹{mcap_cr:,.0f} crore."]
    if ttm_inc:
        lines.append(f"In the last 12 months it brought in ₹{ttm_inc:,.0f} crore and kept ₹{ttm_pat:,.0f} crore as profit"
                     + (f", about ₹{margin:.1f} of profit on every ₹100 of sales." if margin is not None else "."))
    if g_inc is not None or g_pat is not None:
        lines.append("Compared with the same quarter a year earlier, " + ", ".join(x for x in (
            f"sales are {'up' if g_inc >= 0 else 'down'} {abs(g_inc):.0f}%" if g_inc is not None else None,
            f"profit is {'up' if g_pat >= 0 else 'down'} {abs(g_pat):.0f}%" if g_pat is not None else None) if x) + ".")
    if pe and pe > 0:
        cmp_ = "" if not spe else (" — cheaper than" if pe < .9 * spe else " — more expensive than" if pe > 1.1 * spe else " — about the same as") + f" its industry (~{spe:.0f}x)"
        lines.append(f"At today's price you pay about {pe:.0f}x one year's profit{cmp_}.")
    wk = (raw or {}).get("wiki")
    return {"sym": sym, "name": q["name"], "built": int(now or time.time()), "fetched": (raw or {}).get("fetched"),
            "macro": macro_name, "sector": c.get("sector"), "industry": c.get("industry"), "basic": basic, "what": what,
            "summary": lines, "wiki": wk, "website": q.get("website"),
            "mcap_cr": round(mcap_cr), "pe": round(pe, 1) if pe else None, "sector_pe": spe, "pb": round(q["pb"], 2) if q["pb"] else None,
            "roe": round(q["roe"] * 100, 1) if q["roe"] is not None else None, "de": round(de, 2) if de is not None else None,
            "div_yield": round(q["div_yield"] * 100, 2) if q["div_yield"] else None,
            "high52": q["high52"], "low52": q["low52"], "ltp": q["ltp"], "results": fin,
            "ttm": {"income": ttm_inc, "profit": ttm_pat, "margin": round(margin, 1) if margin is not None else None,
                    "g_inc": round(g_inc, 1) if g_inc is not None else None, "g_pat": round(g_pat, 1) if g_pat is not None else None,
                    "norm": norm, "profit_q": profit_q, "n_q": len(pat)},
            "financial": fs, "peers": pr, "sector_strength": sec, "economy": econ, "tech": tech,
            "scores": sc, "weights": W, "total": total, "grade": grade,
            "swot": {"Strengths": s_ or ["Nothing stands out."], "Weaknesses": w_ or ["No obvious weak spot in the numbers."],
                     "Opportunities": o_ or ["No clear tailwind right now."], "Threats": t_ or ["No clear headwind right now."]},
            "sources": SOURCES}


def build_all(symbols=None, cont=None):
    """{sym: note} for every stock with fetched data. cont: fut_daily.continuous() (optional, for price facts)."""
    import research_fetch as RF
    cls = load_class()
    raws = {s: RF.load_raw(s) for s in cls}                   # every stock: peers and industry P/E need them all
    raws = {s: r for s, r in raws.items() if r and r.get("yahoo")}
    allf = {s: facts(r) for s, r in raws.items()}
    try:
        with open(RF.MACRO) as f:
            mac = json.load(f)
    except (OSError, ValueError):
        mac = {}
    closes, ser, ntab = {}, {}, None
    if cont is not None and len(cont):
        import swing_lab as S
        ser = S.series_from(cont)
        closes = {s: d["close"].values for s, d in ser.items()}
        if "NIFTY" in ser:
            ntab = S.nifty_table(ser["NIFTY"])
    now = time.time()
    return {s: build(s, raws[s], cls, allf, mac, closes, ser.get(s), ntab, now) for s in (symbols or raws) if s in raws}


if __name__ == "__main__":
    a = sys.argv
    cont = None
    if "--cont" in a:
        cont = pd.read_parquet(a[a.index("--cont") + 1])
    if "--sym" in a:
        s = a[a.index("--sym") + 1]
        n = build_all([s], cont)[s]
        print(json.dumps({k: n[k] for k in ("name", "total", "grade", "scores", "summary", "swot", "peers", "sector_pe", "tech")},
                         indent=1, ensure_ascii=False))
    elif "--all" in a:
        out = a[a.index("--out") + 1]
        os.makedirs(out, exist_ok=True)
        notes = build_all(None, cont)
        for s, n in notes.items():
            with open(os.path.join(out, s + ".json"), "w", encoding="utf-8") as f:
                json.dump(n, f, ensure_ascii=False, default=float)
        print(len(notes), "notes ->", out)
