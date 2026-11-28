from datetime import date, timedelta
from zoneinfo import ZoneInfo

from django.utils import timezone


def client_ip(request) -> str | None:
    forwarded = request.META.get("HTTP_X_FORWARDED_FOR")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.META.get("REMOTE_ADDR")


def parse_date(value: str | None, default: date) -> date:
    try:
        return date.fromisoformat(value) if value else default
    except ValueError:
        return default


def local_today(tz_name: str) -> date:
    return timezone.now().astimezone(ZoneInfo(tz_name)).date()


def date_strip(start: date, days: int = 14) -> list[date]:
    return [start + timedelta(days=i) for i in range(days)]
