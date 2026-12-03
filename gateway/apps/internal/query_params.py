"""Date and bounded-integer query parameters shared by staff API endpoints."""
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from django.conf import settings

from apps.common.errors import invalid


def local_zone() -> ZoneInfo:
    return ZoneInfo(settings.DASHBOARD_TIME_ZONE)


def parse_date(value: str, param: str):
    try:
        return datetime.strptime(value, "%Y-%m-%d").date()
    except ValueError:
        raise invalid("invalid_field", f"'{param}' must be a date like 2026-11-13.",
                      param=param) from None


def date_range(params) -> tuple[datetime | None, datetime | None]:
    """The optional 'from' and 'to' dates (inclusive, dashboard time zone) as the start of
    'from' and the start of the day after 'to'. UC-20: a 'from' after 'to' is refused with a
    message asking for a valid range, rather than searched and found empty."""
    zone = local_zone()
    start = parse_date(params["from"], "from") if params.get("from") else None
    end = parse_date(params["to"], "to") if params.get("to") else None
    if start and end and start > end:
        raise invalid("invalid_period",
                      "Choose a valid date range: 'from' must be on or before 'to'.",
                      param="from")
    return (datetime.combine(start, time.min, zone) if start else None,
            datetime.combine(end + timedelta(days=1), time.min, zone) if end else None)


def bounded_int(value, param, default, low, high):
    if value in (None, ""):
        return default
    try:
        number = int(value)
    except (TypeError, ValueError):
        raise invalid("invalid_field", f"'{param}' must be a whole number.", param=param) \
            from None
    return max(low, min(high, number))
