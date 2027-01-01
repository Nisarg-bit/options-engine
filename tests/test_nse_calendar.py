"""Trading days past the end of the exchange_calendars package (2026-12-31)."""
from datetime import date, datetime, timedelta, timezone

import pytest

import market
import nse_calendar as NC
import sf_core
from sf_core import Calendar

CLOSED_2027 = [(1, 26), (3, 10), (3, 22), (3, 26), (4, 14), (4, 15), (4, 19), (5, 17), (6, 16), (10, 29)]


@pytest.mark.parametrize("is_open", [market.is_trading_day, Calendar(None).is_session])
def test_2027_is_weekdays_less_the_nse_list(is_open):
    days = [date(2027, 1, 1) + timedelta(days=i) for i in range(365)]
    closed = [(d.month, d.day) for d in days if d.weekday() < 5 and not is_open(d)]
    assert closed == CLOSED_2027
    assert not any(is_open(d) for d in days if d.weekday() >= 5)


def test_listed_holidays_are_weekdays_of_their_own_year():
    for year, days in NC.HOLIDAYS.items():
        assert all(d.year == year and d.weekday() < 5 for d in days)


def test_the_collector_runs_on_the_first_session_of_2027():
    assert market.in_session(datetime(2027, 1, 1, 5, 0, tzinfo=timezone.utc)) is True      # Fri 10:30 IST
    assert market.in_session(datetime(2027, 1, 26, 5, 0, tzinfo=timezone.utc)) is False    # Republic Day


def test_2026_still_comes_from_the_package():
    for is_open in (market.is_trading_day, Calendar(None).is_session):
        assert is_open(date(2026, 12, 25)) is False and is_open(date(2026, 12, 31)) is True


def test_sessions_are_counted_across_the_year_end_and_a_2027_holiday():
    cal = Calendar(None)
    assert cal.next_session(date(2026, 12, 31)) == date(2027, 1, 1)
    assert cal.prev_session(date(2027, 1, 26)) == date(2027, 1, 25)       # a Tuesday expiry on the holiday
    assert cal.sessions_between(date(2027, 1, 22), date(2027, 1, 27)) == 2


def test_configured_extra_holidays_still_apply():
    assert Calendar({"extra_holidays": ["2027-02-02"]}).is_session(date(2027, 2, 2)) is False


def test_without_the_package_the_nse_list_still_applies(monkeypatch):
    monkeypatch.setitem(sf_core._XCAL, "XBOM", None)
    assert Calendar(None).is_session(date(2027, 1, 26)) is False


def test_a_year_without_a_list_is_open_on_weekdays_and_warns_once(capsys, monkeypatch):
    monkeypatch.setattr(NC, "_warned", set())
    assert NC.is_trading_day(date(2031, 1, 1)) and NC.is_trading_day(date(2031, 1, 2))
    assert capsys.readouterr().err.count("no NSE holiday list for 2031") == 1


def test_a_date_with_a_time_attached_is_read_as_its_day():
    assert market.is_trading_day(datetime(2027, 1, 1, 11, 0)) is True
    assert market.is_trading_day(datetime(2027, 1, 26)) is False
