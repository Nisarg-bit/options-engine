"""Publisher memory (10 Dec 2026): compact by_minute quotes and a cache freed after each pass."""
import pytest

import chain_buildup as CB
import series_api as SA
import series_probe as SP


def test_quote_reads_like_the_dict_it_replaced():
    q = SP.Quote(101.5, 20.0, 2030.0, 5000.0)
    assert q["mid"] == 101.5 and q.get("oi") == 5000.0 and q.get("missing") is None and q.get("missing", 0) == 0
    assert "pv" in q and "strike" not in q and len(q) == 4 and list(q) == ["mid", "volume", "pv", "oi"]
    assert q == {"mid": 101.5, "volume": 20.0, "pv": 2030.0, "oi": 5000.0}
    assert {"mid": 101.5, "volume": 20.0, "pv": 2030.0, "oi": 5000.0} == q
    with pytest.raises(KeyError):
        q["bid"]
    assert q.to_dict()["volume"] == 20.0


def test_quote_has_no_per_object_dict():
    assert not hasattr(SP.Quote(1.0, 0.0, 0.0, 0.0), "__dict__")


def test_parity_forward_works_on_quotes_and_skips_one_sided_strikes():
    chain = {100.0: {"CE": SP.Quote(12.0, 0, 0, 0), "PE": SP.Quote(2.0, 0, 0, 0)},
             110.0: {"CE": SP.Quote(5.0, 0, 0, 0), "PE": SP.Quote(5.0, 0, 0, 0)},
             120.0: {"CE": SP.Quote(1.5, 0, 0, 0)}}                       # no PE: KeyError, skipped
    assert CB.parity_forward(chain) == pytest.approx(110.0)


def test_drop_minute_cache_empties_it():
    SA._bm_cache[("2026-12-09", "NIFTY", "2026-12-15")] = (("sig",), {"09:15": {}})
    assert SA.drop_minute_cache() >= 1 and SA._bm_cache == {}
