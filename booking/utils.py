from datetime import date, timedelta
from zoneinfo import ZoneInfo

from django.utils import timezone


def client_ip(request) -> str | None:
    """Client IP, trusting X-Forwarded-For only for the configured number of reverse proxies (NUM_PROXIES)."""
    import ipaddress

    from django.conf import settings

    ip = request.META.get("REMOTE_ADDR")
    proxies = settings.NUM_PROXIES
    forwarded = request.META.get("HTTP_X_FORWARDED_FOR")
    if proxies > 0 and forwarded:
        hops = [h.strip() for h in forwarded.split(",") if h.strip()]
        if len(hops) >= proxies:
            ip = hops[-proxies]
    try:
        return str(ipaddress.ip_address(ip)) if ip else None
    except ValueError:
        return None


def parse_date(value: str | None, default: date) -> date:
    try:
        return date.fromisoformat(value) if value else default
    except ValueError:
        return default


def local_today(tz_name: str) -> date:
    return timezone.now().astimezone(ZoneInfo(tz_name)).date()


def date_strip(start: date, days: int = 14) -> list[date]:
    return [start + timedelta(days=i) for i in range(days)]
