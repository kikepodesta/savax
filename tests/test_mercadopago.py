from datetime import timedelta
from unittest import mock

import pytest
from django.utils import timezone

from booking.models import AppointmentStatus, CancellationReason, PaymentStatus
from booking.services import BookingRequest, BookingService
from booking.services.exceptions import PaymentProviderError
from booking.services.mercadopago import MercadoPagoService, MercadoPagoSignatureError, SimulatedMercadoPagoGateway
from booking.services.vertical_rules import resolve_payment_policy
from booking.tasks import release_expired_holds
from core.models import Country, PaymentPolicy, ProviderType, Worker

from .conftest import at, make_company, make_service


@pytest.fixture
def ar_company(plan):
    company = make_company(plan, slug="baires")
    company.country = Country.AR
    company.timezone = "Europe/Madrid"
    company.save()
    return company


@pytest.fixture
def ar_worker(ar_company):
    return Worker.objects.create(company=ar_company, name="Sofi")


@pytest.fixture
def mp(settings):
    settings.MERCADOPAGO_DEV_SIMULATION = True
    SimulatedMercadoPagoGateway.payments = {}
    return MercadoPagoService(gateway=SimulatedMercadoPagoGateway())


@pytest.fixture
def connected(mp, ar_company):
    url = mp.authorization_url(ar_company)
    state = url.split("state=")[1]
    return mp.complete_onboarding(ar_company, "TG-1", state)


def _hold(company, service, day, hour=10):
    return (
        BookingService()
        .create(
            BookingRequest(
                company=company, service=service, start_at=at(day, hour), client_name="Ana", client_phone="11 2345 6789"
            )
        )
        .appointment
    )


def test_oauth_onboarding_stores_encrypted_credentials(connected, mp, ar_company):
    assert connected.provider_type == ProviderType.MERCADO_PAGO
    assert connected.charges_enabled and connected.credentials["access_token"].startswith("APP_USR-sim")
    with pytest.raises(PaymentProviderError):
        mp.complete_onboarding(ar_company, "TG-2", "tampered")


def test_checkout_and_approved_payment_confirms_hold(connected, mp, ar_company, ar_worker, target_day):
    service = make_service(ar_company, PaymentPolicy.FULL_PREPAY, price_amount=1500000, currency="ARS")
    appt = _hold(ar_company, service, target_day)
    assert appt.status == AppointmentStatus.HOLD
    checkout = mp.create_checkout(appt, connected, True, "1.2.3.4", False)
    assert checkout.transaction.currency == "ARS" and checkout.transaction.waiver_ip_address == "1.2.3.4"
    assert mp.simulate_success(checkout.transaction) == "confirmed"
    appt.refresh_from_db()
    checkout.transaction.refresh_from_db()
    assert appt.status == AppointmentStatus.CONFIRMED
    assert checkout.transaction.payment_status == PaymentStatus.CAPTURED


def test_webhook_signature_and_idempotency(connected, mp, ar_company, ar_worker, target_day):
    service = make_service(ar_company, PaymentPolicy.FULL_PREPAY, price_amount=100000, currency="ARS")
    checkout = mp.create_checkout(_hold(ar_company, service, target_day), connected, True, None, False)
    mp.gateway.payments["555"] = {"status": "approved", "external_reference": str(checkout.transaction.id)}
    assert mp.handle_webhook("payment", "555", "sig", "req-1") == "confirmed"
    assert mp.handle_webhook("payment", "555", "sig", "req-1") == "duplicate"
    assert mp.handle_webhook("payment", "555", "sig", "req-2") == "noop"
    with mock.patch.object(mp.gateway, "validate_signature", side_effect=MercadoPagoSignatureError("bad")):
        with pytest.raises(MercadoPagoSignatureError):
            mp.handle_webhook("payment", "555", "bad", "req-3")


def test_late_payment_after_hold_reoccupied_is_refunded(connected, mp, ar_company, ar_worker, target_day):
    service = make_service(ar_company, PaymentPolicy.FULL_PREPAY, price_amount=100000, currency="ARS")
    appt = _hold(ar_company, service, target_day)
    checkout = mp.create_checkout(appt, connected, True, None, False)
    type(appt).objects.filter(id=appt.id).update(hold_expires_at=timezone.now() - timedelta(minutes=1))
    release_expired_holds()
    free = make_service(ar_company)
    BookingService().create(
        BookingRequest(
            company=ar_company, service=free, start_at=at(target_day, 10), client_name="B", client_phone="1123456780"
        )
    )
    with mock.patch.object(mp.gateway, "refund") as refund:
        assert mp.simulate_success(checkout.transaction) == "refunded"
    refund.assert_called_once()
    appt.refresh_from_db()
    assert appt.cancellation_reason == CancellationReason.LATE_PAYMENT_REFUNDED


def test_auth_capture_not_offered_without_stripe(ar_company):
    service = make_service(ar_company, PaymentPolicy.AUTH_CAPTURE)
    assert resolve_payment_policy(ar_company, service, None, True) == PaymentPolicy.FULL_PREPAY
