import threading
from datetime import timedelta

import pytest
from django.db import connection
from django.utils import timezone

from booking.models import Appointment, AppointmentStatus, PaymentMethod, Transaction
from booking.services import BookingRequest, BookingService
from booking.services.exceptions import (
    CancellationNotAllowedError,
    PackageNotRedeemableError,
    PaymentsNotEnabledError,
    SlotUnavailableError,
)
from core.models import Client, Package, PackageStatus, PaymentPolicy, VerticalType

from .conftest import at, enable_payments, make_company, make_service


def req(company, service, start, phone="+34611111111", **kw):
    return BookingRequest(
        company=company, service=service, start_at=start, client_name="Lucía", client_phone=phone, **kw
    )


@pytest.mark.django_db
def test_free_booking_confirmed_with_snapshot(
    company, worker, free_service, target_day, django_capture_on_commit_callbacks
):
    with django_capture_on_commit_callbacks(execute=False) as callbacks:
        result = BookingService().create(req(company, free_service, at(target_day, 10), phone="611 11 11 11"))
    appt = result.appointment
    assert appt.status == AppointmentStatus.CONFIRMED
    assert appt.hold_expires_at is None
    assert appt.price_snapshot == 6000
    assert appt.client.phone_e164 == "+34611111111"
    assert len(appt.cancellation_token) >= 40
    assert len(callbacks) == 2  # confirmation + calendar sync deferred until commit


@pytest.mark.django_db
def test_paid_booking_creates_15_min_hold(company, worker, paid_service, provider, target_day):
    before = timezone.now()
    appt = BookingService().create(req(company, paid_service, at(target_day, 10))).appointment
    assert appt.status == AppointmentStatus.HOLD
    assert timedelta(minutes=14) < appt.hold_expires_at - before <= timedelta(minutes=15, seconds=5)
    assert appt.payment_policy == PaymentPolicy.FULL_PREPAY


@pytest.mark.django_db
def test_paid_service_requires_connected_stripe(company, worker, paid_service, target_day):
    with pytest.raises(PaymentsNotEnabledError):
        BookingService().create(req(company, paid_service, at(target_day, 10)))


@pytest.mark.django_db
def test_client_resolved_by_company_and_phone(plan, company, worker, free_service, target_day):
    svc = BookingService()
    a1 = svc.create(req(company, free_service, at(target_day, 10))).appointment
    a2 = svc.create(req(company, free_service, at(target_day, 12))).appointment
    assert a1.client_id == a2.client_id
    other = make_company(plan, slug="other")
    from core.models import Worker

    Worker.objects.create(company=other, name="B")
    a3 = svc.create(req(other, make_service(other), at(target_day, 10))).appointment
    assert a3.client_id != a1.client_id
    assert Client.objects.filter(phone_e164="+34611111111").count() == 2


@pytest.mark.django_db
def test_no_show_rule_forces_upfront_payment(company, worker, free_service, provider, target_day):
    Client.objects.create(company=company, full_name="L", phone_e164="+34611111111", no_show_count=2)
    result = BookingService().create(req(company, free_service, at(target_day, 10)))
    assert result.payment_policy == PaymentPolicy.FULL_PREPAY
    assert result.appointment.status == AppointmentStatus.HOLD


@pytest.mark.django_db
def test_spiritual_vertical_forces_upfront(plan, target_day):
    company = make_company(plan, slug="tarot", vertical=VerticalType.SPIRITUAL)
    from core.models import Worker

    Worker.objects.create(company=company, name="M")
    enable_payments(company)
    service = make_service(company, PaymentPolicy.AUTH_CAPTURE)
    result = BookingService().create(req(company, service, at(target_day, 10)))
    assert result.payment_policy == PaymentPolicy.FULL_PREPAY


@pytest.mark.django_db
def test_package_redemption(company, worker, target_day):
    service = make_service(company, PaymentPolicy.FULL_PREPAY, is_package_eligible=True)
    client = Client.objects.create(company=company, full_name="L", phone_e164="+34611111111")
    package = Package.objects.create(
        company=company, client=client, service=service, total_sessions=1, remaining_sessions=1
    )
    result = BookingService().create(req(company, service, at(target_day, 10), package_id=package.id))
    package.refresh_from_db()
    assert result.appointment.status == AppointmentStatus.CONFIRMED
    assert package.remaining_sessions == 0 and package.status == PackageStatus.EXHAUSTED
    assert Transaction.objects.get(appointment=result.appointment).payment_method == PaymentMethod.PACKAGE_CREDIT
    with pytest.raises(PackageNotRedeemableError):
        BookingService().create(req(company, service, at(target_day, 12), package_id=package.id))


@pytest.mark.django_db
def test_occupied_slot_rejected(company, worker, free_service, target_day):
    BookingService().create(req(company, free_service, at(target_day, 10)))
    with pytest.raises(SlotUnavailableError):
        BookingService().create(req(company, free_service, at(target_day, 10, 30), phone="+34622222222"))


@pytest.mark.django_db
def test_cancel_window_and_reschedule(company, worker, free_service, target_day):
    svc = BookingService()
    appt = svc.create(req(company, free_service, at(target_day, 10))).appointment
    moved = svc.reschedule(appt, at(target_day, 15))
    assert moved.start_at == at(target_day, 15)
    late = BookingService(now=at(target_day, 14))
    with pytest.raises(CancellationNotAllowedError):
        late.reschedule(moved, at(target_day, 16))
    cancelled = late.cancel(moved)
    assert cancelled.status == AppointmentStatus.CANCELLED_CLIENT


@pytest.mark.django_db(transaction=True)
def test_concurrent_requests_same_slot_only_one_wins(company, worker, free_service, target_day):
    start = at(target_day, 10)
    barrier = threading.Barrier(2)
    results: list[str] = []

    def attempt(phone):
        try:
            barrier.wait()
            BookingService().create(req(company, free_service, start, phone=phone))
            results.append("ok")
        except SlotUnavailableError:
            results.append("conflict")
        finally:
            connection.close()

    threads = [threading.Thread(target=attempt, args=(p,)) for p in ("+34611111111", "+34622222222")]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(results) == ["conflict", "ok"]
    assert Appointment.objects.filter(start_at=start, status=AppointmentStatus.CONFIRMED).count() == 1
