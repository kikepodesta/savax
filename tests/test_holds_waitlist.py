from datetime import timedelta

import pytest
from django.utils import timezone

from booking.models import Appointment, AppointmentStatus, CancellationReason, TimeRange, WaitlistStatus
from booking.services import AvailabilityEngine, BookingRequest, BookingService, WaitlistService
from booking.tasks import release_expired_holds

from .conftest import MADRID, at

pytestmark = pytest.mark.django_db(transaction=True)


def book(company, service, start, phone):
    return (
        BookingService()
        .create(BookingRequest(company=company, service=service, start_at=start, client_name="C", client_phone=phone))
        .appointment
    )


def expire(appt):
    Appointment.objects.filter(id=appt.id).update(hold_expires_at=timezone.now() - timedelta(seconds=1))


def test_expired_hold_released_to_cancelled_company(company, worker, paid_service, provider, target_day):
    expired = book(company, paid_service, at(target_day, 10), "+34611111111")
    active = book(company, paid_service, at(target_day, 12), "+34622222222")
    expire(expired)

    assert release_expired_holds() == 1
    expired.refresh_from_db()
    active.refresh_from_db()
    assert expired.status == AppointmentStatus.CANCELLED_COMPANY
    assert expired.cancellation_reason == CancellationReason.HOLD_EXPIRED
    assert active.status == AppointmentStatus.HOLD
    times = [
        s.start_at.astimezone(MADRID).hour for s in AvailabilityEngine(company).get_slots(paid_service, target_day)
    ]
    assert 10 in times and 12 not in times


def test_waitlist_fifo_with_blocking_priority_hold(company, worker, free_service, target_day):
    original = book(company, free_service, at(target_day, 10), "+34600000000")
    wl = WaitlistService()
    first = wl.join(company, free_service, "Primera", "+34611111111", target_day, TimeRange.MORNING)
    second = wl.join(company, free_service, "Segunda", "+34622222222", target_day, TimeRange.ANY)
    wl.join(company, free_service, "Tarde", "+34633333333", target_day, TimeRange.AFTERNOON)

    BookingService().cancel(original)  # triggers rescue on commit (eager Celery)

    first.refresh_from_db()
    second.refresh_from_db()
    assert first.status == WaitlistStatus.NOTIFIED and second.status == WaitlistStatus.WAITING
    hold = first.hold_appointment
    assert hold.status == AppointmentStatus.HOLD
    assert hold.client_id == first.client_id and hold.start_at == at(target_day, 10)
    assert timedelta(minutes=14) < hold.hold_expires_at - timezone.now() <= timedelta(minutes=15)
    # The priority HOLD blocks the slot for everyone else.
    times = [
        s.start_at.astimezone(MADRID).hour for s in AvailabilityEngine(company).get_slots(free_service, target_day)
    ]
    assert 10 not in times

    # Window expires -> entry EXPIRED, next in FIFO gets its own HOLD.
    expire(hold)
    assert release_expired_holds() == 1
    first.refresh_from_db()
    second.refresh_from_db()
    hold.refresh_from_db()
    assert hold.cancellation_reason == CancellationReason.WAITLIST_HOLD_EXPIRED
    assert first.status == WaitlistStatus.EXPIRED
    assert second.status == WaitlistStatus.NOTIFIED
    assert second.hold_appointment.start_at == at(target_day, 10)

    # Second client confirms (FREE service) -> BOOKED.
    BookingService().confirm_free_hold(second.hold_appointment)
    second.refresh_from_db()
    assert second.status == WaitlistStatus.BOOKED
    assert second.hold_appointment.status == AppointmentStatus.CONFIRMED
