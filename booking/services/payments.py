"""Stripe Connect Express payments, SAVAX Secure and webhook reconciliation (Spec 02)."""

import json
import logging
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta

import stripe
from django.conf import settings
from django.db import transaction
from django.db.models import F
from django.utils import timezone
from django.utils.translation import gettext as _

from booking.models import (
    Appointment,
    AppointmentStatus,
    CancellationReason,
    PaymentMethod,
    PaymentStatus,
    Transaction,
    WaitlistEntry,
    WaitlistStatus,
    WebhookEvent,
)
from core.models import Client, Company, PaymentPolicy, PaymentProvider, ProviderType, Worker

from .availability import AvailabilityEngine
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

HOLD_EXPIRY_REASONS = (CancellationReason.HOLD_EXPIRED, CancellationReason.WAITLIST_HOLD_EXPIRED)


class WebhookSignatureError(Exception):
    pass


def get_active_provider(company: Company) -> PaymentProvider | None:
    return (
        PaymentProvider.objects.filter(
            company_id=company.id,
            provider_type__in=company.country_config.payment_providers,
            extra_data__charges_enabled=True,
        )
        .order_by("provider_type")
        .first()
    )


# ----------------------------------------------------------------------
# Gateways
# ----------------------------------------------------------------------
class StripeGateway:
    def __init__(self):
        stripe.api_key = settings.STRIPE_SECRET_KEY

    def create_account(self, company: Company, email: str | None) -> dict:
        account = stripe.Account.create(
            type="express",
            country=company.country,
            email=email,
            capabilities={"card_payments": {"requested": True}, "transfers": {"requested": True}},
            business_profile={"name": company.business_name},
            metadata={"company_id": str(company.id)},
        )
        return dict(account)

    def create_account_link(self, account_id: str, refresh_url: str, return_url: str) -> str:
        link = stripe.AccountLink.create(
            account=account_id, refresh_url=refresh_url, return_url=return_url, type="account_onboarding"
        )
        return link.url

    def retrieve_account(self, account_id: str) -> dict:
        return dict(stripe.Account.retrieve(account_id))

    def create_payment_intent(
        self,
        *,
        amount: int,
        currency: str,
        manual_capture: bool,
        destination: str,
        application_fee: int,
        metadata: dict,
        idempotency_key: str,
    ) -> tuple[str, str]:
        intent = stripe.PaymentIntent.create(
            amount=amount,
            currency=currency.lower(),
            capture_method="manual" if manual_capture else "automatic",
            automatic_payment_methods={"enabled": True},
            application_fee_amount=application_fee,
            transfer_data={"destination": destination},
            metadata=metadata,
            idempotency_key=idempotency_key,
        )
        return intent.id, intent.client_secret

    def retrieve_client_secret(self, intent_id: str) -> str:
        return stripe.PaymentIntent.retrieve(intent_id).client_secret

    def capture(self, intent_id: str) -> None:
        stripe.PaymentIntent.capture(intent_id)

    def cancel(self, intent_id: str) -> None:
        stripe.PaymentIntent.cancel(intent_id)

    def refund(self, intent_id: str) -> None:
        stripe.Refund.create(payment_intent=intent_id, reverse_transfer=True, refund_application_fee=True)


class SimulatedGateway:
    """Dev-only gateway used when DEBUG is on and no Stripe keys are configured."""

    def create_account(self, company, email):
        return {"id": f"acct_sim_{uuid.uuid4().hex[:12]}", "charges_enabled": False, "payouts_enabled": False}

    def create_account_link(self, account_id, refresh_url, return_url):
        return return_url + ("&" if "?" in return_url else "?") + "simulated=1"

    def retrieve_account(self, account_id):
        return {"id": account_id, "charges_enabled": True, "payouts_enabled": True, "details_submitted": True}

    def create_payment_intent(self, **kwargs):
        intent_id = f"pi_sim_{uuid.uuid4().hex}"
        return intent_id, f"{intent_id}_secret_sim"

    def retrieve_client_secret(self, intent_id):
        return f"{intent_id}_secret_sim"

    def capture(self, intent_id):
        return None

    def cancel(self, intent_id):
        return None

    def refund(self, intent_id):
        return None


def get_gateway():
    return SimulatedGateway() if settings.STRIPE_DEV_SIMULATION else StripeGateway()


def verify_webhook(payload: bytes, sig_header: str) -> dict:
    secrets = [s for s in (settings.STRIPE_WEBHOOK_SECRET, settings.STRIPE_CONNECT_WEBHOOK_SECRET) if s]
    if not secrets:
        raise WebhookSignatureError("No webhook secret configured")
    text = payload.decode("utf-8")
    for secret in secrets:
        try:
            stripe.WebhookSignature.verify_header(text, sig_header or "", secret, stripe.Webhook.DEFAULT_TOLERANCE)
            return json.loads(text)
        except stripe.SignatureVerificationError:
            continue
    raise WebhookSignatureError("Invalid Stripe signature")


@dataclass
class CheckoutSession:
    transaction: Transaction
    client_secret: str
    amount: int
    currency: str
    simulated: bool


class PaymentService:
    def __init__(self, gateway=None, now: datetime | None = None):
        self.gateway = gateway or get_gateway()
        self._now = now

    @property
    def now(self) -> datetime:
        return self._now or timezone.now()

    def _call(self, fn, *args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except stripe.StripeError as exc:
            logger.exception("Stripe call failed")
            raise PaymentProviderError(str(exc.user_message or exc)) from exc

    # --- Onboarding ----------------------------------------------------
    def start_onboarding(self, company: Company, email: str | None, refresh_url: str, return_url: str) -> str:
        if not company.country_config.stripe_supported:
            raise PaymentProviderError(_("Stripe no está disponible para negocios en este país."))
        with transaction.atomic():
            Company.objects.select_for_update().get(id=company.id)
            provider = PaymentProvider.objects.filter(
                company_id=company.id, provider_type=ProviderType.STRIPE_CONNECT
            ).first()
            if provider is None:
                provider = PaymentProvider(company=company, provider_type=ProviderType.STRIPE_CONNECT, extra_data={})
            if not provider.stripe_account_id:
                account = self._call(self.gateway.create_account, company, email)
                provider.extra_data = {
                    **provider.extra_data,
                    "stripe_account_id": account["id"],
                    "charges_enabled": bool(account.get("charges_enabled")),
                    "payouts_enabled": bool(account.get("payouts_enabled")),
                }
                provider.save()
        return self._call(self.gateway.create_account_link, provider.stripe_account_id, refresh_url, return_url)

    def refresh_account_status(self, company: Company) -> PaymentProvider | None:
        provider = PaymentProvider.objects.filter(
            company_id=company.id, provider_type=ProviderType.STRIPE_CONNECT
        ).first()
        if provider and provider.stripe_account_id:
            self.sync_account(self._call(self.gateway.retrieve_account, provider.stripe_account_id))
            provider.refresh_from_db()
        return provider

    @transaction.atomic
    def sync_account(self, account: dict) -> None:
        for provider in PaymentProvider.objects.select_for_update().filter(
            provider_type=ProviderType.STRIPE_CONNECT, extra_data__stripe_account_id=account["id"]
        ):
            provider.extra_data = {
                **provider.extra_data,
                "charges_enabled": bool(account.get("charges_enabled")),
                "payouts_enabled": bool(account.get("payouts_enabled")),
                "details_submitted": bool(account.get("details_submitted")),
            }
            provider.save(update_fields=["extra_data"])

    # --- Checkout ------------------------------------------------------
    def platform_fee_for(self, company: Company, amount: int) -> int:
        bps = int((company.plan.data or {}).get("platform_fee_bps", settings.PLATFORM_FEE_BPS))
        return amount * bps // 10000

    def create_checkout(
        self, appointment: Appointment, waiver_accepted: bool, ip_address: str | None, disclaimer_accepted: bool = False
    ) -> CheckoutSession:
        if not waiver_accepted:
            raise WaiverRequiredError()
        company = appointment.company
        if requires_disclaimer(company) and not disclaimer_accepted:
            raise DisclaimerRequiredError()
        provider = get_active_provider(company)
        if provider is None:
            raise PaymentsNotEnabledError()

        with transaction.atomic():
            appt = (
                Appointment.objects.select_for_update()
                .select_related("service")
                .get(id=appointment.id, company_id=company.id)
            )
            if appt.status != AppointmentStatus.HOLD:
                raise InvalidBookingRequestError(_("Esta cita no tiene un pago pendiente."))
            if appt.hold_expires_at <= self.now:
                raise HoldExpiredError()
            amount = amount_due(appt.payment_policy, appt.price_snapshot, appt.service.deposit_amount)
            if amount <= 0:
                raise InvalidBookingRequestError(_("Esta reserva no requiere pago."))

            tx = appt.transactions.filter(
                payment_status=PaymentStatus.UNPAID, payment_provider_intent_id__isnull=False
            ).first()
            if tx is not None:
                tx.waiver_accepted_at = self.now
                tx.waiver_ip_address = ip_address
                tx.save(update_fields=["waiver_accepted_at", "waiver_ip_address", "updated_at"])
                client_secret = self._call(self.gateway.retrieve_client_secret, tx.payment_provider_intent_id)
            else:
                fee = self.platform_fee_for(company, amount)
                tx = Transaction(
                    id=uuid.uuid4(),
                    company=company,
                    appointment=appt,
                    payment_provider=provider,
                    payment_method=PaymentMethod.CARD,
                    payment_status=PaymentStatus.UNPAID,
                    gross_amount=amount,
                    platform_fee=fee,
                    net_company_amount=amount - fee,
                    currency=appt.service.currency,
                    waiver_accepted_at=self.now,
                    waiver_ip_address=ip_address,
                )
                intent_id, client_secret = self._call(
                    self.gateway.create_payment_intent,
                    amount=amount,
                    currency=tx.currency,
                    manual_capture=appt.payment_policy == PaymentPolicy.AUTH_CAPTURE,
                    destination=provider.stripe_account_id,
                    application_fee=fee,
                    metadata={
                        "appointment_id": str(appt.id),
                        "company_id": str(company.id),
                        "transaction_id": str(tx.id),
                    },
                    idempotency_key=f"checkout-{appt.id}",
                )
                tx.payment_provider_intent_id = intent_id
                tx.save()
        return CheckoutSession(
            transaction=tx,
            client_secret=client_secret,
            amount=tx.gross_amount,
            currency=tx.currency,
            simulated=isinstance(self.gateway, SimulatedGateway),
        )

    def simulate_success(self, appointment: Appointment) -> str:
        if not settings.STRIPE_DEV_SIMULATION:
            raise PaymentProviderError("Simulation disabled")
        tx = appointment.transactions.filter(payment_status=PaymentStatus.UNPAID).first()
        if tx is None:
            return "no_transaction"
        manual = appointment.payment_policy == PaymentPolicy.AUTH_CAPTURE
        event = {
            "id": f"evt_sim_{uuid.uuid4().hex}",
            "type": "payment_intent.amount_capturable_updated" if manual else "payment_intent.succeeded",
            "data": {
                "object": {"id": tx.payment_provider_intent_id, "amount_received": 0 if manual else tx.gross_amount}
            },
        }
        return self.process_event(event)

    # --- Webhooks ------------------------------------------------------
    def handle_webhook(self, payload: bytes, sig_header: str) -> str:
        return self.process_event(verify_webhook(payload, sig_header))

    def process_event(self, event: dict) -> str:
        event_type = event.get("type", "")
        obj = event.get("data", {}).get("object", {})
        with transaction.atomic():
            _, created = WebhookEvent.objects.get_or_create(event_id=event["id"], defaults={"event_type": event_type})
            if not created:
                return "duplicate"
            if event_type == "payment_intent.succeeded":
                return self._on_intent_paid(obj["id"], captured=True, amount_received=obj.get("amount_received"))
            if event_type == "payment_intent.amount_capturable_updated":
                return self._on_intent_paid(obj["id"], captured=False)
            if event_type == "payment_intent.payment_failed":
                logger.info("Payment failed for intent %s", obj.get("id"))
                return "payment_failed"
            if event_type == "charge.refunded":
                if obj.get("refunded"):
                    return self._set_status(obj.get("payment_intent"), PaymentStatus.REFUNDED)
                return "partial_refund_ignored"
            if event_type == "charge.dispute.created":
                return self._set_status(obj.get("payment_intent"), PaymentStatus.DISPUTED)
            if event_type == "account.updated":
                self.sync_account(obj)
                return "account_synced"
        return "ignored"

    def _set_status(self, intent_id: str | None, status: str) -> str:
        tx = Transaction.objects.select_for_update().filter(payment_provider_intent_id=intent_id).first()
        if tx is None:
            return "unknown_intent"
        if tx.payment_status == status:
            return "noop"
        tx.payment_status = status
        tx.save(update_fields=["payment_status", "updated_at"])
        return status.lower()

    def _on_intent_paid(self, intent_id: str, captured: bool, amount_received: int | None = None) -> str:
        from booking import tasks

        tx = Transaction.objects.select_for_update().filter(payment_provider_intent_id=intent_id).first()
        if tx is None or tx.appointment_id is None:
            logger.warning("Webhook for unknown intent %s", intent_id)
            return "unknown_intent"
        if tx.payment_status == PaymentStatus.AUTHORIZED and captured:
            tx.payment_status = PaymentStatus.CAPTURED
            tx.save(update_fields=["payment_status", "updated_at"])
            Client.objects.filter(id=tx.appointment.client_id).update(total_spent=F("total_spent") + tx.gross_amount)
            return "captured"
        if tx.payment_status != PaymentStatus.UNPAID:
            return "noop"

        appt = Appointment.objects.select_for_update().select_related("service", "company").get(id=tx.appointment_id)
        now = self.now
        hold_alive = appt.status == AppointmentStatus.HOLD and appt.hold_expires_at and appt.hold_expires_at > now
        late = (appt.status == AppointmentStatus.HOLD and not hold_alive) or (
            appt.status == AppointmentStatus.CANCELLED_COMPANY and appt.cancellation_reason in HOLD_EXPIRY_REASONS
        )

        if hold_alive or (late and self._slot_still_free(appt)):
            self._confirm(appt, tx, captured, amount_received)
            return "reconfirmed" if late else "confirmed"
        if appt.status in (AppointmentStatus.CONFIRMED, AppointmentStatus.IN_PROGRESS):
            self._record_payment(appt, tx, captured, amount_received)
            return "recorded"

        self._call(self.gateway.cancel if not captured else self.gateway.refund, intent_id)
        tx.payment_status = PaymentStatus.REFUNDED
        tx.save(update_fields=["payment_status", "updated_at"])
        if appt.status == AppointmentStatus.HOLD or late:
            appt.status = AppointmentStatus.CANCELLED_COMPANY
            appt.cancellation_reason = CancellationReason.LATE_PAYMENT_REFUNDED
            appt.hold_expires_at = None
            appt.save(update_fields=["status", "cancellation_reason", "hold_expires_at", "updated_at"])
            appointment_id = str(appt.id)
            transaction.on_commit(lambda: tasks.send_late_payment_refund_notice.delay(appointment_id))
        return "refunded"

    def _slot_still_free(self, appt: Appointment) -> bool:
        worker_ids = [appt.worker_id] if appt.worker_id else []
        workers = list(Worker.objects.select_for_update().filter(id__in=worker_ids).order_by("id"))
        tool = None
        if appt.tool_id:
            from core.models import Tool

            tool = Tool.objects.select_for_update().get(id=appt.tool_id)
        engine = AvailabilityEngine(appt.company, now=self.now)
        block_end = appt.end_at + timedelta(minutes=appt.buffer_after_mins)
        return engine.is_slot_free(workers[0] if workers else None, tool, appt.start_at, block_end, appt.id)

    def _record_payment(self, appt: Appointment, tx: Transaction, captured: bool, amount_received: int | None):
        if not captured:
            tx.payment_status = PaymentStatus.AUTHORIZED
        elif appt.payment_policy == PaymentPolicy.DEPOSIT:
            tx.payment_status = PaymentStatus.PARTIAL_DEPOSIT
        else:
            tx.payment_status = PaymentStatus.CAPTURED
        tx.save(update_fields=["payment_status", "updated_at"])
        if captured:
            amount = amount_received if amount_received else tx.gross_amount
            Client.objects.filter(id=appt.client_id).update(total_spent=F("total_spent") + amount)

    def _confirm(self, appt: Appointment, tx: Transaction, captured: bool, amount_received: int | None):
        from booking import tasks

        appt.status = AppointmentStatus.CONFIRMED
        appt.hold_expires_at = None
        appt.cancellation_reason = None
        appt.save(update_fields=["status", "hold_expires_at", "cancellation_reason", "updated_at"])
        self._record_payment(appt, tx, captured, amount_received)
        WaitlistEntry.objects.filter(
            hold_appointment=appt, status__in=(WaitlistStatus.NOTIFIED, WaitlistStatus.EXPIRED)
        ).update(status=WaitlistStatus.BOOKED)
        appointment_id = str(appt.id)
        transaction.on_commit(lambda: tasks.send_booking_confirmation.delay(appointment_id))
        transaction.on_commit(lambda: tasks.sync_external_calendar.delay(appointment_id, "push"))

    # --- Capture / refund ----------------------------------------------
    def capture_if_authorized(self, appt: Appointment) -> bool:
        tx = (
            Transaction.objects.select_for_update()
            .filter(appointment_id=appt.id, payment_status=PaymentStatus.AUTHORIZED)
            .first()
        )
        if tx is None:
            return False
        self._call(self.gateway.capture, tx.payment_provider_intent_id)
        tx.payment_status = PaymentStatus.CAPTURED
        tx.save(update_fields=["payment_status", "updated_at"])
        Client.objects.filter(id=appt.client_id).update(total_spent=F("total_spent") + tx.gross_amount)
        return True

    def settle_cancellation(self, appt: Appointment, refund: bool) -> None:
        txs = (
            Transaction.objects.select_for_update()
            .filter(appointment_id=appt.id)
            .exclude(payment_method=PaymentMethod.PACKAGE_CREDIT)
        )
        for tx in txs:
            intent = tx.payment_provider_intent_id
            if tx.payment_status == PaymentStatus.UNPAID and intent:
                try:
                    self.gateway.cancel(intent)
                except stripe.StripeError:
                    logger.warning("Could not cancel unpaid intent %s", intent, exc_info=True)
            elif tx.payment_status == PaymentStatus.AUTHORIZED:
                if refund:
                    self._call(self.gateway.cancel, intent)
                    tx.payment_status = PaymentStatus.REFUNDED
                    tx.save(update_fields=["payment_status", "updated_at"])
                else:
                    self.capture_if_authorized(appt)
            elif tx.payment_status in (PaymentStatus.CAPTURED, PaymentStatus.PARTIAL_DEPOSIT) and refund and intent:
                self._call(self.gateway.refund, intent)
                tx.payment_status = PaymentStatus.REFUNDED
                tx.save(update_fields=["payment_status", "updated_at"])
                client = Client.objects.select_for_update().get(id=appt.client_id)
                client.total_spent = max(0, client.total_spent - tx.gross_amount)
                client.save(update_fields=["total_spent"])
