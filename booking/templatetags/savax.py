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

    from booking.branding import text_on as _text_on

    main, accent = company.brand_color, company.brand_accent
    return format_html(
        "<style>:root{{--blue:{0};--blue-2:{1};--on-brand:{2};--blue-soft:color-mix(in srgb,{0} 9%,#fff);"
        "--cyan-soft:color-mix(in srgb,{1} 10%,#fff);--grad:linear-gradient(135deg,{0} 0%,{1} 100%)}}"
        ".btn,button,.btn:hover,button:hover{{color:var(--on-brand)}}"
        ".btn:hover,button:hover{{filter:brightness(1.06)}}</style>",
        main,
        accent,
        _text_on(main),
    )


@register.simple_tag(takes_context=True)
def return_url(context, company):
    from booking.branding import return_url_for

    return return_url_for(context.get("request"), company)


@register.filter
def url_host(url):
    from urllib.parse import urlsplit

    return (urlsplit(url).hostname or "").removeprefix("www.")
