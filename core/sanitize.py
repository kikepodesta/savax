"""HTML sanitising for admin-editable content (legal documents, email bodies). Backed by nh3 (ammonia)."""

from urllib.parse import urlsplit

import nh3

_TABLE_TAGS = {"table", "thead", "tbody", "tfoot", "tr", "td", "th", "caption", "colgroup", "col"}
_TEXT_TAGS = {"h1", "h2", "h3", "h4", "p", "br", "hr", "ul", "ol", "li", "strong", "b", "em", "i", "u", "small"}
_TEXT_TAGS |= {"a", "span", "div", "blockquote", "sup", "sub", "img", "center"}

LEGAL_TAGS = _TEXT_TAGS | _TABLE_TAGS
LEGAL_ATTRIBUTES = {"a": {"href", "title"}, "img": {"src", "alt", "width", "height"}, "*": {"class"}}

EMAIL_ATTRIBUTES = {
    "a": {"href", "title", "target"},
    "img": {"src", "alt", "width", "height"},
    "*": {
        "style",
        "class",
        "align",
        "valign",
        "width",
        "height",
        "role",
        "dir",
        "cellpadding",
        "cellspacing",
        "border",
    },
}
_URL_SCHEMES = {"http", "https", "mailto", "tel"}


def clean_legal_html(html: str) -> str:
    return nh3.clean(html or "", tags=LEGAL_TAGS, attributes=LEGAL_ATTRIBUTES, url_schemes=_URL_SCHEMES)


def _host(url: str) -> str:
    return (urlsplit(url).hostname or "").lower().removeprefix("www.")


def clean_email_html(html: str, allowed_hosts: set[str]) -> str:
    """Strip scripts/active content and any link, image or CSS url() pointing outside ``allowed_hosts``.

    Editors can place variables such as the password-reset link anywhere; restricting outbound references to our
    own hosts prevents a template from leaking that secret to a third-party server when the email is opened.
    """
    allowed = {h.lower().removeprefix("www.") for h in allowed_hosts if h}

    def attribute_filter(tag, attr, value):
        if attr in ("href", "src"):
            if value.startswith(("mailto:", "tel:")):
                return value if attr == "href" else None
            return value if _host(value) in allowed else None
        if attr == "style" and any(bad in value.lower() for bad in ("url(", "expression", "@import")):
            return None
        return value

    return nh3.clean(
        html or "",
        tags=_TEXT_TAGS | _TABLE_TAGS,
        attributes=EMAIL_ATTRIBUTES,
        attribute_filter=attribute_filter,
        url_schemes=_URL_SCHEMES,
        link_rel=None,
    )
