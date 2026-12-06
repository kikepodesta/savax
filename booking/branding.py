"""Per-company look & feel for public pages and booking buttons, plus the safe "back to your site" link."""

from urllib.parse import urlsplit

DARK_TEXT = "#0b1b33"
WHITE = "#ffffff"


def _luminance(hex_color: str) -> float:
    rgb = [int(hex_color[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    lin = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in rgb]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def contrast(a: str, b: str) -> float:
    la, lb = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def ink_on_white(hex_color: str) -> str:
    """Brand color for text/links on white, or dark text when the brand is too light to read (< 3:1)."""
    try:
        return hex_color if contrast(hex_color, WHITE) >= 3 else DARK_TEXT
    except (ValueError, IndexError, TypeError):
        return DARK_TEXT


def edge_on_white(hex_color: str) -> str:
    try:
        return hex_color if contrast(hex_color, WHITE) >= 1.3 else "#cfd7e3"
    except (ValueError, IndexError, TypeError):
        return "#cfd7e3"


def text_on(hex_color: str) -> str:
    """White or dark text, whichever has the higher WCAG contrast on the given background."""
    try:
        lum = _luminance(hex_color)
    except (ValueError, IndexError, TypeError):
        return WHITE
    return WHITE if (1.05 / (lum + 0.05)) >= ((lum + 0.05) / (_luminance(DARK_TEXT) + 0.05)) else DARK_TEXT


def _host(url: str) -> str:
    host = (urlsplit(url).hostname or "").lower()
    return host.removeprefix("www.")


def allowed_return_hosts(company) -> set[str]:
    return {h for h in (_host(company.website), _host(company.return_url)) if h}


def safe_return_url(company, url: str | None) -> str:
    """Only http(s) URLs on the company's own site are accepted (prevents open redirects / phishing links)."""
    from django.utils.http import url_has_allowed_host_and_scheme

    if not url or len(url) > 500 or any(c in url for c in "\\\r\n\t ") or any(ord(c) < 32 for c in url):
        return ""
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or "@" in parts.netloc:
        return ""
    hosts = allowed_return_hosts(company)
    if _host(url) not in hosts:
        return ""
    candidates = {h for host in hosts for h in (host, f"www.{host}")}
    try:
        port = parts.port
    except ValueError:  # e.g. ":99999" or ":abc"
        return ""
    if port:
        candidates |= {f"{h}:{port}" for h in candidates}
    if not url_has_allowed_host_and_scheme(url, allowed_hosts=candidates):
        return ""
    return url


def _session_key(company) -> str:
    return f"savax_return:{company.id}"


def _is_internal_navigation(request) -> bool:
    referer = request.META.get("HTTP_REFERER", "")
    return bool(referer) and (urlsplit(referer).netloc or "").lower() == request.get_host().lower()


def remember_return(request, company, entry: bool = False) -> None:
    """Store ``?return=``. Arriving at the company page from outside SAVAX without it resets to the default;
    moving around inside the booking pages (e.g. "← Servicios") keeps the stored destination."""
    url = safe_return_url(company, request.GET.get("return"))
    if url:
        request.session[_session_key(company)] = url
    elif entry and not _is_internal_navigation(request):
        request.session.pop(_session_key(company), None)


def return_url_for(request, company) -> str:
    if request is not None and hasattr(request, "session"):
        url = request.session.get(_session_key(company))
        if url:
            return url
    return company.return_url or company.website
