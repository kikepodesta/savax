from django import template

register = template.Library()


@register.filter
def money(cents, currency="EUR"):
    if cents is None:
        return ""
    symbol = "€" if (currency or "EUR").upper() == "EUR" else currency
    whole, frac = divmod(int(cents), 100)
    return f"{whole:,}".replace(",", ".") + f",{frac:02d} {symbol}"
