"""Payment-policy resolution and vertical risk isolation (Spec 01 §3.4, Spec 02 §4)."""

from django.utils.translation import gettext_lazy as _

from core.models import Client, Company, PaymentPolicy, Service

SPIRITUAL_DISCLAIMER = _(
    "Servicio con fines exclusivamente de entretenimiento y desarrollo personal; no se garantizan resultados."
)

UPFRONT_POLICIES = (PaymentPolicy.DEPOSIT, PaymentPolicy.FULL_PREPAY)


def allowed_policies(company: Company) -> list[str]:
    if company.is_spiritual:
        return list(UPFRONT_POLICIES)
    if not company.country_config.stripe_supported:
        return [p for p in PaymentPolicy.values if p != PaymentPolicy.AUTH_CAPTURE]
    return list(PaymentPolicy.values)


def requires_disclaimer(company: Company) -> bool:
    return company.is_spiritual


def _upfront_policy_for(service: Service) -> str:
    return PaymentPolicy.DEPOSIT if service.deposit_amount > 0 else PaymentPolicy.FULL_PREPAY


def resolve_payment_policy(company: Company, service: Service, client: Client | None, payments_enabled: bool) -> str:
    policy = service.payment_policy
    if policy == PaymentPolicy.AUTH_CAPTURE and not company.country_config.stripe_supported:
        policy = PaymentPolicy.FULL_PREPAY
    if company.is_spiritual and policy not in UPFRONT_POLICIES:
        policy = _upfront_policy_for(service)
    if (
        payments_enabled
        and client is not None
        and client.no_show_count >= company.no_show_threshold
        and policy in (PaymentPolicy.FREE, PaymentPolicy.AUTH_CAPTURE)
    ):
        policy = _upfront_policy_for(service)
    if amount_due(policy, service.price_amount, service.deposit_amount) == 0:
        return PaymentPolicy.FREE
    return policy


def amount_due(policy: str, price_amount: int, deposit_amount: int) -> int:
    if policy == PaymentPolicy.FREE:
        return 0
    if policy == PaymentPolicy.DEPOSIT:
        return min(deposit_amount, price_amount) if deposit_amount > 0 else price_amount
    return price_amount
