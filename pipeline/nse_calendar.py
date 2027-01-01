"""Is the NSE open on a given day? The one answer every module shares.

exchange_calendars supplies the past, but it only knows the holidays its
authors have typed in: 4.13.2 stops at 2026-12-31. Later years come from
HOLIDAYS below, copied from the NSE's yearly circular.

EACH DECEMBER: the NSE publishes next year's list ("Trading holidays for the
calendar year ..."). Add the weekday closures here. A year with no list counts
every weekday as open and says so once on stderr: collecting on a holiday
writes a few empty bars, while skipping a real session loses it for good.
"""
import sys
from datetime import date, datetime

# 2027: NSE/CMTR/78111 and NSE/FAOP/78112, 22 Dec 2026. Holidays that fall on a
# weekend are left out. The evening Muhurat session on 29 Oct is not a normal
# session, so that day is closed here.
HOLIDAYS = {
    2027: {
        date(2027, 1, 26): "Republic Day",
        date(2027, 3, 10): "Id-Ul-Fitr",
        date(2027, 3, 22): "Holi",
        date(2027, 3, 26): "Good Friday",
        date(2027, 4, 14): "Dr. Baba Saheb Ambedkar Jayanti",
        date(2027, 4, 15): "Ram Navami",
        date(2027, 4, 19): "Mahavir Jayanti",
        date(2027, 5, 17): "Bakri Id",
        date(2027, 6, 16): "Muharram",
        date(2027, 10, 29): "Diwali Laxmi Pujan",
    },
}

_warned = set()


def is_trading_day(d, cal=None):
    """d: datetime.date. cal: an exchange_calendars calendar, or None without one."""
    if isinstance(d, datetime):
        d = d.date()
    if cal is not None and cal.first_session.date() <= d <= cal.last_session.date():
        import pandas as pd
        return pd.Timestamp(d) in cal.sessions
    if d.weekday() >= 5:
        return False
    if d.year in HOLIDAYS:
        return d not in HOLIDAYS[d.year]
    if d.year not in _warned:
        _warned.add(d.year)
        print(f"WARNING no NSE holiday list for {d.year}: every weekday counts as a trading day. "
              "Add the year to nse_calendar.py.", file=sys.stderr)
    return True
