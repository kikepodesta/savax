"""Mercado Pago marketplace integration (OAuth seller onboarding + Checkout Pro), used where Stripe is unavailable."""

import logging
import uuid
from dataclasses import dataclass

from django.conf import settings
from django.core import signing
from django.db import transaction
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext as _

from booking.models import Appointment, AppointmentStatus, PaymentMethod, PaymentStatus, Transaction, WebhookEvent
from core.models import Company, PaymentPolicy, PaymentProvider, ProviderType

from .exceptions import (
    DisclaimerRequiredError,
    HoldExpiredError,
    InvalidBookingRequestError,
    PaymentProviderError,
    PaymentsNotEnabledError,
    WaiverRequiredError,
)
from .vertical_rules import amount_due, requires_disclaimer

logger = logging.getLogger(__name__)

STATE_SALT = "savax.mercadopago.oauth"


class MercadoPagoSignatureError(Exception):
    pass


def _sdk(access_token: str):
    import mercadopago

    return mercadopago.SDK(access_token)


def _ok(response: dict) -> dict:
    status = response.get("status", 500)
    if status >= 400:
        logger.error("Mercado Pago error %s: %s", status, response.get("response"))
        raise PaymentProviderError()
    return response["response"]


class MercadoPagoGateway:
    def authorization_url(self, state: str, redirect_uri: str) -> str:
        return (
            _sdk(settings.MERCADOPAGO_CLIENT_SECRET)
            .oauth()
            .get_authorization_url(settings.MERCADOPAGO_CLIENT_ID, redirect_uri, state)
        )

    def exchange_code(self, code: str, redirect_uri: str) -> dict:
        return _ok(
            _sdk(settings.MERCADOPAGO_CLIENT_SECRET)
            .oauth()
            .create(
                {
                    "client_id": settings.MERCADOPAGO_CLIENT_ID,
                    "client_secret": settings.MERCADOPAGO_CLIENT_SECRET,
                    "grant_type": "authorization_code",
                    "code": code,
                    "redirect_uri": redirect_uri,
                }
            )
        )

    def create_preference(self, access_token: str, data: dict, idempotency_key: str) -> dict:
        from mercadopago.config import RequestOptions

        options = RequestOptions(custom_headers={"x-idempotency-key": idempotency_key})
        return _ok(_sdk(access_token).preference().create(data, options))

    def get_payment(self, access_token: str, payment_id: str) -> dict:
        return _ok(_sdk(access_token).payment().get(payment_id))

    def refund(self, access_token: str, payment_id: str) -> None:
        _ok(_sdk(access_token).refund().create(payment_id))

    def validate_signature(self, x_signature: str, x_request_id: str, data_id: str) -> None:
        from mercadopago.webhook import InvalidWebhookSignatureError, WebhookSignatureValidator

        try:
            WebhookSignatureValidator.validate(x_signature, x_request_id, data_id, settings.MERCADOPAGO_WEBHOOK_SECRET)
        except InvalidWebhookSignatureError as exc:
            raise MercadoPagoSignatureError(str(exc)) from exc


class SimulatedMercadoPagoGateway:
    """Dev-only gateway used when DEBUG is on and no Mercado Pago app is configured."""

    payments: dict[str, dict] = {}

    def authorization_url(self, state, redirect_uri):
        return f"{redirect_uri}?code=TG-sim-{uuid.uuid4().hex[:8]}&state={state}"

    def exchange_code(self, code, redirect_uri):
        return {
            "access_token": f"APP_USR-sim-{code}",
            "refresh_token": "TG-sim",
            "public_key": "APP_USR-sim",
            "user_id": 1,
        }

    def create_preference(self, access_token, data, idempotency_key):
        pref_id = f"pref_sim_{uuid.uuid4().hex[:12]}"
        return {"id": pref_id, "init_point": data["back_urls"]["success"] + "&simulated=1"}

    def get_payment(self, access_token, payment_id):
        return self.payments[str(payment_id)]

    def refund(self, access_token, payment_id):
        return None

    def validate_signature(self, x_signature, x_request_id, data_id):
        return None


def get_mp_gateway():
    return SimulatedMercadoPagoGateway() if settings.MERCADOPAGO_DEV_SIMULATION else MercadoPagoGateway()


@dataclass
class MercadoPagoCheckout:
    transaction: Transaction
    init_point: str
    simulated: bool


class MercadoPagoRefundAdapter:
    """Lets the shared PaymentService reconciliation refund/cancel Mercado Pago payments by id."""

    def __init__(self, gateway, access_token: str):
        self.gateway, self.access_token = gateway, access_token

    def refund(self, payment_id: str) -> None:
        self.gateway.refund(self.access_token, payment_id.removeprefix("mp_"))

    cancel = refund

    def capture(self, payment_id: str) -> None:
        raise PaymentProviderError(_("Mercado Pago no admite preautorización en SAVAX."))


class MercadoPagoService:
    def __init__(self, gateway=None):
        self.gateway = gateway or get_mp_gateway()

    @staticmethod
    def redirect_uri() -> str:
        return settings.SITE_URL.rstrip("/") + reverse("panel:mercadopago_callback")

    # --- Onboarding (OAuth) ------------------------------------------
    def authorization_url(self, company: Company) -> str:
        if "MERCADO_PAGO" not in company.country_config.payment_providers:
            raise PaymentProviderError(_("Mercado Pago no está disponible para negocios en este país."))
        state = signing.dumps({"company": str(company.id)}, salt=STATE_SALT)
        return self.gateway.authorization_url(state, self.redirect_uri())

    def complete_onboarding(self, company: Company, code: str, state: str) -> PaymentProvider:
        try:
            data = signing.loads(state, salt=STATE_SALT, max_age=3600)
        except signing.BadSignature as exc:
            raise PaymentProviderError(_("El enlace de autorización no es válido o ha caducado.")) from exc
        if data.get("company") != str(company.id):
            raise PaymentProviderError(_("El enlace de autorización no es válido o ha caducado."))
        token = self.gateway.exchange_code(code, self.redirect_uri())
        with transaction.atomic():
            provider, _created = PaymentProvider.objects.select_for_update().get_or_create(
                company=company, provider_type=ProviderType.MERCADO_PAGO, defaults={"extra_data": {}}
            )
            provider.credentials = {
                "access_token": token["access_token"],
                "refresh_token": token.get("refresh_token"),
                "public_key": token.get("public_key"),
            }
            provider.extra_data = {
                **provider.extra_data,
                "mp_user_id": token.get("user_id"),
                "charges_enabled": True,
                "connected_at": timezone.now().isoformat(),
            }
            provider.save()
        return provider

    # --- Checkout Pro ------------------------------------------------
    def create_checkout(
        self,
        appointment: Appointment,
        provider: PaymentProvider,
        waiver_accepted: bool,
        ip_address,
        disclaimer_accepted,
    ) -> MercadoPagoCheckout:
        from .payments import PaymentService

        if not waiver_accepted:
            raise WaiverRequiredError()
        company = appointment.company
        if requires_disclaimer(company) and not disclaimer_accepted:
            raise DisclaimerRequiredError()
        if not provider.charges_enabled:
            raise PaymentsNotEnabledError()
        now = timezone.now()
        with transaction.atomic():
            appt = (
                Appointment.objects.select_for_update()
                .select_related("service")
                .get(id=appointment.id, company_id=company.id)
            )
            if appt.status != AppointmentStatus.HOLD:
                raise InvalidBookingRequestError(_("Esta cita no tiene un pago pendiente."))
            if appt.hold_expires_at <= now:
                raise HoldExpiredError()
            amount = amount_due(appt.payment_policy, appt.price_snapshot, appt.service.deposit_amount)
            if amount <= 0:
                raise InvalidBookingRequestError(_("Esta reserva no requiere pago."))
            fee = PaymentService(gateway=object()).platform_fee_for(company, amount)
            tx = Transaction.objects.create(
                company=company,
                appointment=appt,
                payment_provider=provider,
                payment_method=PaymentMethod.CARD,
                payment_status=PaymentStatus.UNPAID,
                gross_amount=amount,
                platform_fee=fee,
                net_company_amount=amount - fee,
                currency=appt.service.currency,
                waiver_accepted_at=now,
                waiver_ip_address=ip_address,
            )
            manage = settings.SITE_URL.rstrip("/") + reverse("public:manage", args=[appt.cancellation_token])
            preference = self.gateway.create_preference(
                provider.credentials["access_token"],
                {
                    "items": [
                        {
                            "id": str(appt.service_id),
                            "title": appt.service.name,
                            "quantity": 1,
                            "currency_id": tx.currency,
                            "unit_price": amount / 100,
                        }
                    ],
                    "marketplace_fee": fee / 100,
                    "external_reference": str(tx.id),
                    "notification_url": settings.SITE_URL.rstrip("/") + "/api/webhooks/mercadopago",
                    "back_urls": {"success": manage + "?paid=1", "pending": manage, "failure": manage},
                    "auto_return": "approved",
                    "expiration_date_to": appt.hold_expires_at.isoformat(timespec="milliseconds"),
                    "expires": True,
                },
                idempotency_key=f"checkout-{tx.id}",
            )
            tx.payment_provider_intent_id = f"mp_pref_{preference['id']}"
            tx.save(update_fields=["payment_provider_intent_id", "updated_at"])
        return MercadoPagoCheckout(tx, preference["init_point"], isinstance(self.gateway, SimulatedMercadoPagoGateway))

    # --- Webhooks ----------------------------------------------------
    def handle_webhook(self, topic: str, data_id: str, x_signature: str, x_request_id: str) -> str:
        from .payments import PaymentService

        if not data_id:
            return "ignored"
        self.gateway.validate_signature(x_signature, x_request_id, data_id)
        if topic != "payment":
            return "ignored"
        with transaction.atomic():
            _event, created = WebhookEvent.objects.get_or_create(
                event_id=f"mp:{x_request_id or ''}:{data_id}", defaults={"event_type": f"mercadopago.{topic}"}
            )
            if not created:
                return "duplicate"
        return self.process_payment(data_id, PaymentService)

    def process_payment(self, payment_id: str, payment_service_cls=None) -> str:
        from .payments import PaymentService

        payment_service_cls = payment_service_cls or PaymentService
        providers = PaymentProvider.objects.filter(provider_type=ProviderType.MERCADO_PAGO)
        payment = None
        tx = None
        for provider in providers:
            try:
                payment = self.gateway.get_payment(provider.credentials["access_token"], payment_id)
            except (PaymentProviderError, KeyError):
                continue
            tx = (
                Transaction.objects.filter(
                    id=payment.get("external_reference"), payment_provider_id=provider.id
                ).first()
                if payment.get("external_reference")
                else None
            )
            if tx:
                break
        if payment is None or tx is None:
            return "unknown_payment"
        status = payment.get("status")
        intent_id = f"mp_{payment_id}"
        with transaction.atomic():
            tx = Transaction.objects.select_for_update().get(id=tx.id)
            if tx.payment_status != PaymentStatus.UNPAID:
                if status in ("refunded", "charged_back"):
                    target = PaymentStatus.REFUNDED if status == "refunded" else PaymentStatus.DISPUTED
                    if tx.payment_status != target:
                        tx.payment_status = target
                        tx.save(update_fields=["payment_status", "updated_at"])
                        return target.lower()
                return "noop"
            if status != "approved":
                return f"status_{status}"
            tx.payment_provider_intent_id = intent_id
            tx.save(update_fields=["payment_provider_intent_id", "updated_at"])
            adapter = MercadoPagoRefundAdapter(self.gateway, tx.payment_provider.credentials["access_token"])
            service = payment_service_cls(gateway=adapter)
            return service._on_intent_paid(
                intent_id,
                captured=True,
                amount_received=round(float(payment.get("transaction_amount") or tx.gross_amount / 100) * 100),
            )

    def simulate_success(self, tx: Transaction) -> str:
        if not isinstance(self.gateway, SimulatedMercadoPagoGateway):
            raise PaymentProviderError("Simulation disabled")
        payment_id = str(uuid.uuid4().int)[:12]
        self.gateway.payments[payment_id] = {
            "id": payment_id,
            "status": "approved",
            "external_reference": str(tx.id),
            "transaction_amount": tx.gross_amount / 100,
        }
        return self.process_payment(payment_id)


def mp_supports_policy(policy: str) -> bool:
    return policy != PaymentPolicy.AUTH_CAPTURE
