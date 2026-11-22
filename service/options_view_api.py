"""/api/options_view -- the Options page: today's view and fitting strategies,
for NIFTY and BANKNIFTY.

Gathers inputs that already exist elsewhere (index bars, the stock tier for
breadth and money flow, the option chain's OI, the scored catalogue) and hands
them to quant/regime.py. Each index is built in its own try, so one failing
leaves the other on the page with its reason.
"""
from datetime import date

import pandas as pd
from fastapi import APIRouter

import market_pulse as MP
import regime as RG

router = APIRouter()
INDICES = {"NIFTY": "NIFTY 50", "BANKNIFTY": "NIFTY BANK"}
CAPITAL, RISK_PCT = 2_000_000, 0.01      # the paper book: Rs 20 lakh, 1% per trade
OR_MINUTES = 15                           # opening range = the first 15 one-minute bars


def index_bars(day, sym):
    import api
    df = api.read_parts(day, "INDEX")
    if df is None or df.empty:
        return None
    g = df[df["tradingsymbol"] == sym].sort_values("ts")
    return g if not g.empty else None


def prev_index_close(day, sym):
    """Yesterday's close, without disturbing api.read_parts' cache of today (see pulse_api.closes_on)."""
    import api
    import pulse_api as PA
    days = [d for d in api.sessions() if d < day]
    return PA.closes_on(days[-1]).get(sym) if days else None


def market_breadth_flow(day):
    """F&O-wide breadth and money-flow ratios (-1..+1), or Nones before the stock layer runs."""
    import pulse_api as PA
    import sectors as SEC
    try:
        eq = PA.read_tier(day, "EQ")
        tbl = MP.stock_table(eq, PA.prev_closes(day), {k: v["sector"] for k, v in SEC.load().items()})
        b, f = MP.breadth(tbl), MP.money_flow(tbl)
        return b.get("ratio"), f.get("ratio")
    except Exception:  # noqa: BLE001 -- stock layer missing is not fatal here
        return None, None


# The index series each underlying's view reads. SENSEX (BSE) is here for the options
# agents (tracking/oa_agents.py); the Options page itself still lists INDICES only.
INDEX_SYMBOL = dict(INDICES, SENSEX="SENSEX")


def gather_inputs(und, day, breadth_ratio, flow_ratio, vix_pct, day_sigma_pct):
    """Every input one index's view uses, gathered once (the options agents' market-data step)."""
    import api
    st = api.api_structures(underlying=und)
    an = api.api_analytics(underlying=und)
    spot = st.get("spot")
    sym = INDEX_SYMBOL[und]
    bars = index_bars(day, sym)
    ret = or_hi = or_lo = hi = lo = last = pc = None
    if bars is not None:
        last = float(bars["close"].iloc[-1])
        pc = prev_index_close(day, sym)
        ret = (last / pc - 1) * 100 if pc else None
        first = bars.head(OR_MINUTES)
        if len(bars) > OR_MINUTES:
            or_hi, or_lo = float(first["high"].max()), float(first["low"].min())
        hi, lo = float(bars["high"].max()), float(bars["low"].min())
    lv = an.get("levels") or {}
    return {"underlying": und, "index_symbol": sym, "spot": spot, "last": last, "prev_close": pc, "ret_pct": ret,
            "or_high": or_hi, "or_low": or_lo, "day_high": hi, "day_low": lo,
            "support": lv.get("support"), "resistance": lv.get("resistance"),
            "pcr_oi": (an.get("pcr") or {}).get("pcr_oi"), "pcr_oi_change": (an.get("pcr") or {}).get("pcr_oi_change"),
            "max_pain": an.get("max_pain"), "breadth_ratio": breadth_ratio, "flow_ratio": flow_ratio,
            "vix_pct": vix_pct, "day_sigma_pct": day_sigma_pct, "rich_ratio": st.get("ratio"),
            "catalogue": st.get("catalogue"), "expiry": st.get("expiry"), "dte": st.get("dte"), "lot": st.get("lot"),
            "as_of": st.get("as_of")}


def parts_from(i):
    """The five direction inputs, exactly as the Options page scores them."""
    return {
        "trend": RG.trend_score(i["ret_pct"], i["day_sigma_pct"]),
        "opening_range": RG.opening_range_score(i["last"], i["or_high"], i["or_low"]),
        "breadth": None if i["breadth_ratio"] is None else max(-1.0, min(1.0, i["breadth_ratio"])),
        "flow": None if i["flow_ratio"] is None else max(-1.0, min(1.0, i["flow_ratio"])),
        "oi_flow": RG.oi_flow_score(i["pcr_oi_change"]),
    }


def walls_from(i):
    ref = i["last"] or i["spot"]
    sup, res = i["support"], i["resistance"]
    inside = (sup < ref < res) if (sup and res and ref) else None
    return inside, RG.range_used(i["day_high"], i["day_low"], ref, i["day_sigma_pct"])


def view_from_inputs(i):
    inside, used = walls_from(i)
    v = RG.view(parts_from(i), inside_walls=inside, used=used, vix_pct=i["vix_pct"], rich_ratio=i["rich_ratio"],
                catalogue=i["catalogue"], capital=CAPITAL, risk_pct=RISK_PCT)
    v.update({"spot": i["spot"], "last": i["last"], "chg_pct": None if i["ret_pct"] is None else round(i["ret_pct"], 2),
              "expiry": i["expiry"], "dte": i["dte"], "lot": i["lot"],
              "support": i["support"], "resistance": i["resistance"], "max_pain": i["max_pain"],
              "pcr_oi": i["pcr_oi"], "pcr_oi_change": i["pcr_oi_change"],
              "opening_range": None if i["or_high"] is None else [i["or_low"], i["or_high"]],
              "as_of": i["as_of"]})
    return v


def one_index(und, day, breadth_ratio, flow_ratio, vix_pct, day_sigma_pct):
    return view_from_inputs(gather_inputs(und, day, breadth_ratio, flow_ratio, vix_pct, day_sigma_pct))


def shared_inputs():
    """The market-wide inputs every index shares (session, VIX percentile, breadth, flow)."""
    import api
    import pulse_api as PA
    day = api.latest_session()
    vix = PA.vix_history()
    try:
        vb = index_bars(day, "INDIA VIX")
        vlast = float(vb["close"].iloc[-1]) if vb is not None else None
    except Exception:  # noqa: BLE001
        vlast = None
    if not vlast:
        vlast = vix[-1] if vix else None
    vpct = MP.vix_percentile(vix, vlast)
    b, f = market_breadth_flow(day)
    return {"day": day, "vix_last": vlast, "vix_pct": vpct, "day_sigma": vlast / (252 ** 0.5) if vlast else None,
            "breadth": b, "flow": f}


@router.get("/api/options_view")
def api_options_view():
    import api
    import pulse_api as PA
    day = api.latest_session()
    vix = PA.vix_history()
    try:
        vb = index_bars(day, "INDIA VIX")
        vlast = float(vb["close"].iloc[-1]) if vb is not None else None
    except Exception:  # noqa: BLE001
        vlast = None
    if not vlast:
        vlast = vix[-1] if vix else None
    vpct = MP.vix_percentile(vix, vlast)
    day_sigma = vlast / (252 ** 0.5) if vlast else None
    b, f = market_breadth_flow(day)
    out = {"session": str(day), "generated": pd.Timestamp.now(tz="Asia/Kolkata").isoformat(timespec="seconds"),
           "capital": CAPITAL, "risk_pct": RISK_PCT,
           "vix": {"last": vlast, "percentile": None if vpct is None else round(vpct * 100)},
           "notes": ["Rule-based view: the odds are scores turned into shares of 100, not calibrated probabilities.",
                     "Strategies are matched to the view from a fixed playbook and priced on the live chain. Paper trading only.",
                     f"Lots are sized so the max loss is at most {RISK_PCT:.0%} of the Rs {CAPITAL/1e5:.0f} lakh paper book, and margin at most 50%."],
           "indices": {}}
    for und in INDICES:
        try:
            out["indices"][und] = one_index(und, day, b, f, vpct, day_sigma)
        except Exception as e:  # noqa: BLE001 -- one index failing keeps the other
            out["indices"][und] = {"available": False, "reason": f"{type(e).__name__}: {e}"}
    return out
