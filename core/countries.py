"""Per-country configuration: currency, language, phone region, time zones, legal texts and payment providers."""

from dataclasses import dataclass

from django.utils.translation import gettext_lazy as _


@dataclass(frozen=True)
class CountryConfig:
    code: str
    name: str
    currency: str
    language: str
    phone_region: str
    timezones: tuple[str, ...]
    payment_providers: tuple[str, ...]
    privacy_consent: str
    cancellation_waiver: str

    @property
    def default_timezone(self) -> str:
        return self.timezones[0]

    @property
    def stripe_supported(self) -> bool:
        return "STRIPE_CONNECT" in self.payment_providers


COUNTRIES: dict[str, CountryConfig] = {
    "ES": CountryConfig(
        code="ES",
        name=_("España"),
        currency="EUR",
        language="es",
        phone_region="ES",
        timezones=("Europe/Madrid", "Atlantic/Canary"),
        payment_providers=("STRIPE_CONNECT",),
        privacy_consent=_("Acepto el tratamiento de mis datos para gestionar la cita (RGPD)."),
        cancellation_waiver=_(
            "Acepto la política de cancelación y renuncio expresamente al derecho de desistimiento "
            "para un servicio con fecha determinada (art. 103 TRLGDCU)."
        ),
    ),
    "MX": CountryConfig(
        code="MX",
        name=_("México"),
        currency="MXN",
        language="es-mx",
        phone_region="MX",
        timezones=(
            "America/Mexico_City",
            "America/Cancun",
            "America/Chihuahua",
            "America/Hermosillo",
            "America/Mazatlan",
            "America/Tijuana",
        ),
        payment_providers=("STRIPE_CONNECT", "MERCADO_PAGO"),
        privacy_consent=_("Acepto el aviso de privacidad y el tratamiento de mis datos para gestionar la cita."),
        cancellation_waiver=_("Acepto la política de cancelación del servicio y las condiciones de reembolso."),
    ),
    "AR": CountryConfig(
        code="AR",
        name=_("Argentina"),
        currency="ARS",
        language="es-ar",
        phone_region="AR",
        timezones=("America/Argentina/Buenos_Aires",),
        payment_providers=("MERCADO_PAGO",),
        privacy_consent=_(
            "Acepto el tratamiento de mis datos para gestionar el turno (Ley 25.326 de Protección de Datos Personales)."
        ),
        cancellation_waiver=_("Acepto la política de cancelación del servicio y las condiciones de reembolso."),
    ),
}

DEFAULT_COUNTRY = "ES"

# (symbol template, thousands separator, decimal separator)
CURRENCY_FORMATS = {
    "EUR": ("{amount} €", ".", ","),
    "MXN": ("${amount} MXN", ",", "."),
    "ARS": ("$ {amount}", ".", ","),
}


def get_country(code: str | None) -> CountryConfig:
    return COUNTRIES.get((code or DEFAULT_COUNTRY).upper(), COUNTRIES[DEFAULT_COUNTRY])


def timezone_choices(country_code: str | None = None) -> list[tuple[str, str]]:
    countries = [get_country(country_code)] if country_code else COUNTRIES.values()
    return [(tz, tz.split("/")[-1].replace("_", " ")) for c in countries for tz in c.timezones]


def format_money(cents: int | None, currency: str = "EUR") -> str:
    if cents is None:
        return ""
    currency = (currency or "EUR").upper()
    template, thousands, decimal = CURRENCY_FORMATS.get(currency, ("{amount} " + currency, ".", ","))
    whole, frac = divmod(int(cents), 100)
    amount = f"{whole:,}".replace(",", thousands) + f"{decimal}{frac:02d}"
    return template.format(amount=amount)
