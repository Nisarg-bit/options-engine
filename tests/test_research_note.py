"""Phase 3b: research notes (research/research_note.py) and the nightly lab job's packing (pipeline/lab_nightly.py)."""
import numpy as np
import pandas as pd
import pytest

import lab_nightly as L
import research_note as N


def raw(name, mcap_cr, pe, quarters, g_inc=0.1, g_pat=0.15, de=20.0, margin=0.1):
    v = lambda x: {"raw": x, "fmt": str(x)}
    qs = [{"endDate": v(int(pd.Timestamp(d).timestamp())), "totalRevenue": v(i * 1e7), "netIncome": v(p * 1e7)} for d, i, p in quarters]
    return {"sym": name, "fetched": 1, "wiki": None, "yahoo": {
        "price": {"longName": name + " Limited", "marketCap": v(mcap_cr * 1e7), "regularMarketPrice": v(100.0)},
        "summaryDetail": {"trailingPE": v(pe)} if pe else {},
        "financialData": {"revenueGrowth": v(g_inc), "earningsGrowth": v(g_pat), "debtToEquity": v(de), "profitMargins": v(margin)},
        "defaultKeyStatistics": {}, "assetProfile": {"industry": "Information Technology Services"},
        "incomeStatementHistoryQuarterly": {"incomeStatementHistory": qs}}}


Q = [("2025-12-31", 1000, 150), ("2026-03-31", 1000, 150), ("2026-06-30", 1000, 150), ("2026-09-30", 1000, 150)]
CLS = {s: {"macro": "Information Technology", "sector": "Information Technology", "industry": "IT - Software",
           "basic": "Computers - Software & Consulting"} for s in ("AAA", "BBB", "CCC", "DDD")}


def notes(**kw):
    raws = {"AAA": raw("AAA", 100000, 15, Q, **kw), "BBB": raw("BBB", 50000, 30, Q), "CCC": raw("CCC", 20000, 25, Q), "DDD": raw("DDD", 9000, 20, Q)}
    allf = {s: N.facts(r) for s, r in raws.items()}
    return N.build("AAA", raws["AAA"], CLS, allf, {"us": {"now": 1, "chg3m": -5.0}, "inr": {"now": 90, "chg3m": 2.0}})


def test_facts_reads_yahoo_in_crore():
    f = N.facts(raw("AAA", 100000, 15, Q))
    assert f["mcap_cr"] == pytest.approx(100000) and f["results"][0]["income"] == 1000 and f["de"] == pytest.approx(0.2)


def test_note_scores_values_and_peers():
    n = notes()
    assert n["sector_pe"] == 22.5                                   # median P/E of the industry: 15, 20, 25, 30
    assert n["ttm"]["margin"] == 15.0 and n["ttm"]["income"] == 4000
    assert [p["sym"] for p in n["peers"]] == ["BBB", "CCC", "DDD"]
    assert n["scores"]["Valuation"] == 9                            # 15x vs ~22.5x = 0.67: Market Lab scores <= 0.7 as 9
    assert 0 <= n["total"] <= 100 and n["grade"] in ("Strong", "Good", "Average", "Weak", "Poor")
    assert any("biggest company" in s for s in n["swot"]["Strengths"])
    assert "Swing" not in " ".join(n["summary"])


def test_economy_drivers_push_the_right_way():
    n = notes()
    e = {x["factor"]: x["push"] for x in n["economy"]}
    assert e.get("us") == -1                                         # S&P down: hurts IT services
    assert e.get("inr") == 1                                         # rupee weaker (USDINR up 2%): helps exporters


def test_banks_ignore_yahoo_revenue_growth_and_wild_numbers_are_dropped():
    cls = {s: {**c, "macro": "Financial Services"} for s, c in CLS.items()}
    raws = {"AAA": raw("AAA", 100000, 15, Q, g_inc=0.81)}
    n = N.build("AAA", raws["AAA"], cls, {"AAA": N.facts(raws["AAA"])}, {})
    assert n["ttm"]["g_inc"] is None and n["financial"] is True
    raws = {"AAA": raw("AAA", 100000, 15, Q, g_pat=9.0)}             # +900%: a base effect, not growth
    assert N.build("AAA", raws["AAA"], CLS, {"AAA": N.facts(raws["AAA"])}, {})["ttm"]["g_pat"] is None


def test_margin_falls_back_to_yahoo_when_a_quarter_is_blank():
    q = Q[:3] + [("2026-09-30", None, 150)]
    r = raw("AAA", 100000, 15, [(d, i or 0, p) for d, i, p in q])
    r["yahoo"]["incomeStatementHistoryQuarterly"]["incomeStatementHistory"][-1]["totalRevenue"] = None
    n = N.build("AAA", r, CLS, {"AAA": N.facts(r)}, {})
    assert n["ttm"]["income"] is None and n["ttm"]["margin"] == 10.0


def test_lab_clean_makes_json_safe_values():
    x = L._clean({"a": np.float64(1.23456), "b": np.nan, "c": [np.int64(3), np.bool_(True)], "d": (1.0, float("inf"))})
    assert x == {"a": 1.2346, "b": None, "c": [3, True], "d": [1.0, None]}
    assert L.fb_key("M&M") == "M&M" and L.fb_key("A.B") == "A_B"
