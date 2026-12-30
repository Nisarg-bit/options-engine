"""pipeline/strategies_nightly.py: the ledger, the labels and what the Strategies page is given."""
import pytest

import strategies_meta as M
import strategies_nightly as N

DAYS = [f"2026-12-{d:02d}" for d in range(1, 12)]


def test_every_rule_has_words_and_a_unique_id():
    ids = [r[0] for r in M.RULES]
    assert len(ids) == len(set(ids)) == 40 and {r[2] for r in M.RULES} == {"day", "sell", "hold"}
    assert all(r[3].endswith(".") and r[4].endswith(".") for r in M.RULES)
    assert len(set(ids) | {r[0] for r in M.SWING}) == 50 and not (set(ids) | {r[0] for r in M.SWING}) & {x[0] for x in M.LEFT_OUT}


def test_old_days_are_never_rewritten_and_dropped_trades_disappear():
    led = {"sessions": DAYS[:3], "rules": {"OR": {DAYS[0]: 100.0, DAYS[2]: 50.0}}}
    N.merge(led, {"OR": {DAYS[0]: 999.0, DAYS[3]: -20.0}, "6.6": {DAYS[3]: 5.0}}, DAYS[2:4])
    assert led["rules"]["OR"] == {DAYS[0]: 100.0, DAYS[3]: -20.0}            # day 1 kept, day 3 no longer traded, day 4 added
    assert led["sessions"] == DAYS[:4] and led["rules"]["6.6"] == {DAYS[3]: 5.0}


def test_stats_count_the_fall_and_the_best_three_days():
    s = N.stats(dict(zip(DAYS, [100, -50, -30, 200, 10])), DAYS)
    assert s == {"days": 5, "net": 230, "win": 60, "dd": 80, "best3": -80}
    assert N.stats({}, DAYS)["days"] == 0


def test_a_rule_is_only_ready_after_enough_new_sessions_in_profit():
    good, new = {"net": 100, "best3": 10}, {"days": N.NEEDED, "net": 5}
    assert N.label("6.6", good, new) == "ready" and N.label("OR", good, new) == "trading"
    assert N.label("6.6", good, {"days": N.NEEDED - 1, "net": 5}) == "watching"
    assert N.label("6.6", good, {"days": N.NEEDED, "net": -5}) == "watching"
    assert N.label("6.6", {"net": 100, "best3": -1}, new) == "watching" and N.label("6.6", {"net": -1, "best3": 10}, new) == "losing"


def test_payload_is_ranked_and_complete():
    p = N.payload({"sessions": DAYS, "rules": {"OR": {DAYS[0]: 10.0}, "6.6": {DAYS[1]: 90.0}}}, now=1)
    assert [r["id"] for r in p["rules"][:2]] == ["6.6", "OR"] and len(p["rules"]) == 40
    assert p["rules"][0]["curve"][-1] == 90 and p["rules"][0]["last5"] == [None] * 5 and p["new_sessions"] == 0
    assert p["rules"][0]["first"] + p["rules"][0]["second"] == pytest.approx(90)
