"""tracking/opening_range.py and the paper book's switch to it (15 Dec 2026)."""
from datetime import date, datetime, timedelta

import opening_range as OR
import paper_book as PB
import pytest

T0 = datetime(2026, 12, 15, 9, 15, tzinfo=PB.IST)


class Market:
    """A NIFTY path (level per minute from 09:15) and one option whose price moves half a point per index point."""
    def __init__(self, path, base=120.0, spread=0.4):
        self.path, self.base, self.spread, self.i = path, base, spread, 0

    def level(self):
        return self.path[min(self.i, len(self.path) - 1)]

    def forward(self, now):
        v = self.level()
        return None if v is None else (v, "2026-12-15", 65)

    def quote(self, und, exp, k, kind):
        v = self.level()
        if v is None:
            return None
        m = max(1.0, self.base + (0.5 if kind == "CE" else -0.5) * (v - 26000))
        return m - self.spread / 2, m + self.spread / 2

    def price(self, *a):
        q = self.quote(*a)
        return sum(q) / 2 if q else None


def day(path, st=None, t0=T0, views=None, **kw):
    m, st, log = Market(path, **kw), st or PB.empty_state(), []
    for m.i in range(375):
        log += PB.step(st, t0 + timedelta(minutes=m.i), views or (lambda: {"indices": {}}), m.price, lambda d: True, quote=m.quote, forward=m.forward)
    return st, [t for t in st["trades"] if t["book"] == "intraday"], log


def flat(n=375, v=26000):
    return [v + (5 if i % 2 else -5) for i in range(n)]


def test_two_readings_above_the_range_buy_a_call_that_ends_at_three():
    p = flat()
    p[40:] = [26030 + i for i in range(335)]
    st, tr, _ = day(p)
    assert len(tr) == 1 and tr[0]["opened"][11:16] == "09:56"                # 09:55 is the first reading outside, 09:56 the second
    t = tr[0]
    assert t["legs"][0]["kind"] == "CE" and t["legs"][0]["strike"] == 26050 and t["view"] == "up"
    assert t["status"] == "closed" and t["exit_reason"] == "time (15:00)" and t["closed"][11:16] == "15:00" and t["pnl_rs"] > 0


def test_one_reading_outside_is_not_a_signal_and_mid_range_decides_at_1329():
    p = flat()
    p[40] = 26050
    p[254] = 25996
    _, tr, _ = day(p)
    assert len(tr) == 1 and tr[0]["opened"][11:16] == "13:29" and tr[0]["legs"][0]["kind"] == "PE"


def test_size_and_stop_keep_the_loss_near_half_a_percent():
    p = flat()
    p[40:] = [26030 - 2 * i for i in range(335)]                             # breaks up? no: falls straight through and reverses
    p[40:43] = [26040, 26045, 26045]
    _, tr, _ = day(p)
    t = tr[0]
    assert t["lots"] == int(PB.CAPITAL * OR.RISK // (OR.STOP * t["legs"][0]["entry"] * 65))
    assert t["exit_reason"] == "stop" and -14000 < t["pnl_rs"] < -9000


def test_a_thin_opening_range_means_no_trade_and_gaps_break_the_pair():
    p = flat()
    p[5:15] = [None] * 10
    st, tr, log = day(p)
    assert not tr and "only 15 of 25" in st["opening_range"]["done"] and any("no trade" in x for x in log)
    p = flat()
    p[40], p[41:44], p[44] = 26050, [None] * 3, 26050                        # two readings, but five minutes apart
    _, tr, _ = day(p)
    assert tr[0]["opened"][11:16] == "13:29"


def test_no_second_trade_and_a_restart_resumes(tmp_path):
    p = flat()
    p[40:] = [26030 + i for i in range(335)]
    m, st = Market(p), PB.empty_state()
    for m.i in range(375):
        PB.step(st, T0 + timedelta(minutes=m.i), lambda: {"indices": {}}, m.price, lambda d: True, quote=m.quote, forward=m.forward)
        PB.save(st, str(tmp_path / "b.json"))
        st = PB.load(str(tmp_path / "b.json"))
    assert len(st["trades"]) == 1


def card():
    return {"key": "bull_call_spread", "label": "Bull Call Spread", "max_profit_rs": 4000, "max_loss_rs": -2000, "costs_rs": 400, "sizing": {"lots": 5},
            "legs": [{"strike": 26000.0, "kind": "CE", "qty": 1, "premium": 120.0, "expiry": "2026-12-15"}, {"strike": 26100.0, "kind": "CE", "qty": -1, "premium": 120.0, "expiry": "2026-12-15"}]}


def views():
    iv = {"available": True, "call": "up", "lean": "up", "odds": {}, "vol": {"state": "normal"}, "lot": 65, "strategies": [card()]}
    return {"indices": {"NIFTY": iv, "BANKNIFTY": iv}}


def test_spreads_go_to_the_hold_book_only_with_measured_costs():
    st, tr, _ = day(flat(), views=views)
    assert {t["key"] for t in tr} == {"opening_range"} and {t["underlying"] for t in tr} == {"NIFTY"}
    h = [t for t in st["trades"] if t["book"] == "hold"]
    assert h and all(t["cost_model"] == "measured" for t in h)
    assert h[0]["costs_rs"] < 1000                                           # 2 legs x 5 lots: four orders, not twenty, and the real spread
    st, tr, _ = day(flat(), t0=T0 - timedelta(days=1), views=views)
    assert {t["key"] for t in tr} == {"bull_call_spread"} and tr[0]["costs_rs"] == 2000          # the day before: unchanged


def test_measured_costs_bill_brokerage_per_order():
    t = {"underlying": "NIFTY", "lots": 5, "lot_size": 65, "legs": [{"qty": 1}, {"qty": -1}]}
    q = [(100.0, 100.4), (60.0, 60.4)]
    one, five = PB.measured_costs(dict(t, lots=1), q), PB.measured_costs(t, q)
    assert five - 5 * one == pytest.approx(-4 * 4 * 20 * 1.18, abs=4)        # four orders' brokerage and GST are paid once, not five times
    assert PB.measured_costs(t, [None, q[0]]) is None


def test_status_tells_the_site_what_is_happening():
    st = PB.empty_state()
    assert OR.status(st, date(2026, 12, 15))["state"] == "waiting"
    st, _, _ = day(flat())
    assert OR.status(st, date(2026, 12, 15))["state"] == "traded" and PB.summary(st, T0)["intraday_rule"]["state"] == "traded"
