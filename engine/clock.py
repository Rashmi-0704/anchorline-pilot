"""Time helpers. The market runs on New York time; Anchorline reads in India time."""
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

ET = ZoneInfo("America/New_York")
IST = ZoneInfo("Asia/Kolkata")

# NYSE full-day holidays near the pilot (fallback when the broker calendar is unavailable).
HOLIDAYS = {date(2026, 11, 26), date(2026, 12, 25), date(2027, 1, 1)}


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def parse_ts(value: str) -> datetime:
    value = value.replace("Z", "+00:00")
    dt = datetime.fromisoformat(value)
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def et(dt: datetime) -> datetime:
    return dt.astimezone(ET)


def is_trading_day(d: date, calendar: set[date] | None = None) -> bool:
    if calendar:
        return d in calendar
    return d.weekday() < 5 and d not in HOLIDAYS


def trading_days_between(start: date, end: date, calendar: set[date] | None = None) -> int:
    """Number of trading days from start to end, counting both ends (start=end -> 1)."""
    if end < start:
        return 0
    n, d = 0, start
    while d <= end:
        if is_trading_day(d, calendar):
            n += 1
        d += timedelta(days=1)
    return n


def add_trading_days(start: date, n: int, calendar: set[date] | None = None) -> date:
    """The trading day n trading days after start (n=0 -> start itself if it trades)."""
    d = start
    while not is_trading_day(d, calendar):
        d += timedelta(days=1)
    while n > 0:
        d += timedelta(days=1)
        if is_trading_day(d, calendar):
            n -= 1
    return d


def fmt_ist(dt: datetime) -> str:
    return dt.astimezone(IST).strftime("%d %b %Y, %I:%M %p IST")


def fmt_et(dt: datetime) -> str:
    return dt.astimezone(ET).strftime("%d %b, %I:%M %p ET")
