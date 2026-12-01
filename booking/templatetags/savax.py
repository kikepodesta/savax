from django import template

from core.countries import format_money

register = template.Library()


@register.filter
def money(cents, currency="EUR"):
    return format_money(cents, currency)
