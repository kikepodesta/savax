from datetime import timedelta

import pytest
from django.utils import timezone

from booking.models import (
    Appointment,
    AppointmentStatus,
    CancellationReason,
    PaymentStatus,
    TimeRange,
    WaitlistStatus,
    WebhookEvent,
)
from booking.services import BookingRequest, BookingService, PaymentService, WaitlistService
from booking.services.exceptions import DisclaimerRequiredError, WaiverRequiredError
from booking.services.payments import SimulatedGateway
from booking.tasks import release_expired_holds
from core.models import PaymentPolicy, VerticalType, Worker

from .conftest import at, enable_payments, make_company, make_service


class RecordingGateway(SimulatedGateway):
    def __init__(self):
        self.calls = []

    def create_payment_intent(self, **kwargs):
        self.calls.append(("create", kwargs))
        return super().create_payment_intent(**kwargs)

    def refund(self, intent_id):
        self.calls.append(("refund", intent_id))

    def cancel(self, intent_id):
        self.calls.append(("cancel", intent_id))

    def capture(self, intent_id):
        self.calls.append(("capture", intent_id))


def hold_for(company, service, start, phone="+34611111111"):
    return (
        BookingService()
        .create(BookingRequest(company=company, service=service, start_at=start, client_name="C", client_phone=phone))
        .appointment
    )


def paid_event(intent_id, event_id="evt_1", amount=6000, event_type="payment_intent.succeeded"):
    return {"id": event_id, "type": event_type, "data": {"object": {"id": intent_id, "amount_received": amount}}}


@pytest.mark.django_db
def test_checkout_requires_waiver_and_records_ip_currency(company, worker, paid_service, provider, target_day):
    appt = hold_for(company, paid_service, at(target_day, 10))
    gw = RecordingGateway()
    with pytest.raises(WaiverRequiredError):
        PaymentService(gateway=gw).create_checkout(appt, waiver_accepted=False, ip_address="1.2.3.4")
    session = PaymentService(gateway=gw).create_checkout(appt, waiver_accepted=True, ip_address="1.2.3.4")
    tx = session.transaction
    assert tx.waiver_accepted_at is not None and str(tx.waiver_ip_address) == "1.2.3.4"
    assert tx.currency == "EUR" and tx.gross_amount == 6000
    assert tx.platform_fee + tx.net_company_amount == 6000
    kwargs = gw.calls[0][1]
    assert kwargs["manual_capture"] is False and kwargs["destination"] == "acct_test"


@pytest.mark.django_db
def test_auth_capture_uses_manual_capture(company, worker, provider, target_day):
    service = make_service(company, PaymentPolicy.AUTH_CAPTURE)
    appt = hold_for(company, service, at(target_day, 10))
    gw = RecordingGateway()
    session = PaymentService(gateway=gw).create_checkout(appt, waiver_accepted=True, ip_address="1.2.3.4")
    assert gw.calls[0][1]["manual_capture"] is True
    PaymentService(gateway=gw).process_event(
        paid_event(
            session.transaction.payment_provider_intent_id, event_type="payment_intent.amount_capturable_updated"
        )
    )
    appt.refresh_from_db()
    session.transaction.refresh_from_db()
    assert appt.status == AppointmentStatus.CONFIRMED
    assert session.transaction.payment_status == PaymentStatus.AUTHORIZED
    BookingService().mark_no_show(appt)
    session.transaction.refresh_from_db()
    assert session.transaction.payment_status == PaymentStatus.CAPTURED


@pytest.mark.django_db
def test_spiritual_requires_disclaimer(plan, target_day):
    company = make_company(plan, slug="tarot", vertical=VerticalType.SPIRITUAL)
    Worker.objects.create(company=company, name="M")
    enable_payments(company)
    appt = hold_for(company, make_service(company, PaymentPolicy.FULL_PREPAY), at(target_day, 10))
    with pytest.raises(DisclaimerRequiredError):
        PaymentService(gateway=RecordingGateway()).create_checkout(appt, True, "1.2.3.4", disclaimer_accepted=False)
    PaymentService(gateway=RecordingGateway()).create_checkout(appt, True, "1.2.3.4", disclaimer_accepted=True)


@pytest.mark.django_db
def test_webhook_is_idempotent(company, worker, paid_service, provider, target_day):
    appt = hold_for(company, paid_service, at(target_day, 10))
    svc = PaymentService(gateway=RecordingGateway())
    tx = svc.create_checkout(appt, True, "1.2.3.4").transaction
    event = paid_event(tx.payment_provider_intent_id)
    assert svc.process_event(event) == "confirmed"
    assert svc.process_event(event) == "duplicate"
    assert WebhookEvent.objects.filter(event_id="evt_1").count() == 1
    appt.refresh_from_db()
    tx.refresh_from_db()
    appt.client.refresh_from_db()
    assert appt.status == AppointmentStatus.CONFIRMED
    assert tx.payment_status == PaymentStatus.CAPTURED
    assert appt.client.total_spent == 6000
    # A distinct event for the same intent is also a no-op.
    assert svc.process_event(paid_event(tx.payment_provider_intent_id, event_id="evt_2")) == "noop"
    appt.client.refresh_from_db()
    assert appt.client.total_spent == 6000


@pytest.mark.django_db
def test_deposit_marks_partial_deposit(company, worker, provider, target_day):
    service = make_service(company, PaymentPolicy.DEPOSIT)
    appt = hold_for(company, service, at(target_day, 10))
    svc = PaymentService(gateway=RecordingGateway())
    tx = svc.create_checkout(appt, True, "1.2.3.4").transaction
    assert tx.gross_amount == 1500
    svc.process_event(paid_event(tx.payment_provider_intent_id, amount=1500))
    tx.refresh_from_db()
    assert tx.payment_status == PaymentStatus.PARTIAL_DEPOSIT


@pytest.mark.django_db(transaction=True)
def test_late_payment_reconfirms_when_slot_still_free(company, worker, paid_service, provider, target_day):
    appt = hold_for(company, paid_service, at(target_day, 10))
    gw = RecordingGateway()
    tx = PaymentService(gateway=gw).create_checkout(appt, True, "1.2.3.4").transaction
    Appointment.objects.filter(id=appt.id).update(hold_expires_at=timezone.now() - timedelta(seconds=1))
    release_expired_holds()
    appt.refresh_from_db()
    assert appt.status == AppointmentStatus.CANCELLED_COMPANY

    assert PaymentService(gateway=gw).process_event(paid_event(tx.payment_provider_intent_id)) == "reconfirmed"
    appt.refresh_from_db()
    tx.refresh_from_db()
    assert appt.status == AppointmentStatus.CONFIRMED and appt.cancellation_reason is None
    assert tx.payment_status == PaymentStatus.CAPTURED
    assert ("refund", tx.payment_provider_intent_id) not in gw.calls


@pytest.mark.django_db(transaction=True)
def test_late_payment_refunded_when_slot_reoccupied(company, worker, paid_service, provider, target_day, mailoutbox):
    appt = hold_for(company, paid_service, at(target_day, 10))
    appt.client.email = "late@example.com"
    appt.client.save()
    gw = RecordingGateway()
    tx = PaymentService(gateway=gw).create_checkout(appt, True, "1.2.3.4").transaction
    Appointment.objects.filter(id=appt.id).update(hold_expires_at=timezone.now() - timedelta(seconds=1))
    release_expired_holds()
    other = hold_for(company, paid_service, at(target_day, 10), phone="+34622222222")

    assert PaymentService(gateway=gw).process_event(paid_event(tx.payment_provider_intent_id)) == "refunded"
    appt.refresh_from_db()
    tx.refresh_from_db()
    other.refresh_from_db()
    assert ("refund", tx.payment_provider_intent_id) in gw.calls
    assert tx.payment_status == PaymentStatus.REFUNDED
    assert appt.status == AppointmentStatus.CANCELLED_COMPANY
    assert appt.cancellation_reason == CancellationReason.LATE_PAYMENT_REFUNDED
    assert other.status == AppointmentStatus.HOLD
    assert any("lista de espera" in m.body and "/zen/waitlist/" in m.body for m in mailoutbox)


@pytest.mark.django_db(transaction=True)
def test_late_payment_on_waitlist_hold_reoccupied_by_next_waiter(company, worker, provider, target_day):
    service = make_service(company, PaymentPolicy.FULL_PREPAY)
    original = hold_for(company, service, at(target_day, 10), phone="+34600000000")
    svc = PaymentService(gateway=RecordingGateway())
    svc.process_event(
        paid_event(svc.create_checkout(original, True, "1.1.1.1").transaction.payment_provider_intent_id, "e0")
    )
    wl = WaitlistService()
    first = wl.join(company, service, "A", "+34611111111", target_day, TimeRange.ANY)
    second = wl.join(company, service, "B", "+34622222222", target_day, TimeRange.ANY)
    BookingService().cancel(original)
    first.refresh_from_db()
    tx = svc.create_checkout(first.hold_appointment, True, "1.2.3.4").transaction
    Appointment.objects.filter(id=first.hold_appointment_id).update(
        hold_expires_at=timezone.now() - timedelta(seconds=1)
    )
    release_expired_holds()
    second.refresh_from_db()
    assert second.status == WaitlistStatus.NOTIFIED

    assert svc.process_event(paid_event(tx.payment_provider_intent_id, "e1")) == "refunded"
    first.refresh_from_db()
    assert first.status == WaitlistStatus.EXPIRED


@pytest.mark.django_db
def test_account_updated_webhook_syncs_onboarding(company, provider):
    provider.extra_data = {"stripe_account_id": "acct_test", "charges_enabled": False}
    provider.save()
    PaymentService(gateway=RecordingGateway()).process_event(
        {
            "id": "evt_acc",
            "type": "account.updated",
            "data": {
                "object": {
                    "id": "acct_test",
                    "charges_enabled": True,
                    "payouts_enabled": True,
                    "details_submitted": True,
                }
            },
        }
    )
    provider.refresh_from_db()
    assert provider.charges_enabled and provider.extra_data["details_submitted"] is True
