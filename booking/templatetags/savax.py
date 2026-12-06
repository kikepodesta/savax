from django import template

from core.countries import format_money

register = template.Library()


@register.filter
def money(cents, currency="EUR"):
    return format_money(cents, currency)


@register.filter
def text_on(color):
    from booking.branding import text_on as _text_on

    return _text_on(color)


@register.simple_tag
def brand_style(company):
    """CSS variables overriding the SAVAX palette with the company's brand on public pages."""
    from django.utils.html import format_html

    from booking.branding import edge_on_white, ink_on_white
    from booking.branding import text_on as _text_on

    main, accent = company.brand_color, company.brand_accent
    return format_html(
        "<style>:root{{--blue:{0};--blue-2:{1};--on-brand:{2};--brand-ink:{3};--brand-edge:{4};"
        "--blue-soft:color-mix(in srgb,{0} 9%,#fff);--cyan-soft:color-mix(in srgb,{1} 10%,#fff);"
        "--grad:linear-gradient(135deg,{0} 0%,{1} 100%)}}"
        "a,a:hover{{color:var(--brand-ink)}}"
        ".btn,button,.btn:hover,button:hover{{color:var(--on-brand);border-color:var(--brand-edge)}}"
        ".btn:hover,button:hover{{background:var(--blue);filter:brightness(.96)}}"
        ".btn.secondary,button.secondary{{border-color:var(--line)}}"
        ".btn.secondary:hover,button.secondary:hover{{color:var(--brand-ink);border-color:var(--brand-edge);"
        "background:#fff;filter:none}}"
        ".days a.active{{color:var(--on-brand);border-color:var(--brand-edge)}}</style>",
        main,
        accent,
        _text_on(main),
        ink_on_white(main),
        edge_on_white(main),
    )


@register.simple_tag(takes_context=True)
def return_url(context, company):
    from booking.branding import return_url_for

    return return_url_for(context.get("request"), company)


@register.filter
def legal_html(value):
    from django.utils.safestring import mark_safe

    from core.sanitize import clean_legal_html

    return mark_safe(clean_legal_html(value))


@register.filter
def url_host(url):
    from urllib.parse import urlsplit

    return (urlsplit(url).hostname or "").removeprefix("www.")
