from datetime import timedelta

import pytest
from django.utils import timezone

from booking.models import Appointment, AppointmentStatus, BookingChannel
from booking.services import AvailabilityEngine
from core.models import Client, PaymentPolicy, ScheduleException

from .conftest import MADRID, at, make_service

pytestmark = pytest.mark.django_db


def _appt(company, worker, service, start, status=AppointmentStatus.CONFIRMED, hold_expires_at=None):
    client, _ = Client.objects.get_or_create(company=company, phone_e164="+34600000099", defaults={"full_name": "X"})
    return Appointment.objects.create(
        company=company,
        worker=worker,
        client=client,
        service=service,
        start_at=start,
        end_at=start + timedelta(minutes=service.duration_mins),
        buffer_after_mins=service.buffer_mins,
        status=status,
        hold_expires_at=hold_expires_at,
        booking_channel=BookingChannel.WEB_WIDGET,
        price_snapshot=service.price_amount,
    )


def starts(slots):
    return [s.start_at.astimezone(MADRID).strftime("%H:%M") for s in slots]


def test_segments_by_duration_plus_buffer(company, worker, free_service, target_day):
    slots = AvailabilityEngine(company).get_slots(free_service, target_day)
    times = starts(slots)
    assert times[0] == "09:00"
    assert times[-1] == "16:45"  # 60 min + 15 buffer must fit before 18:00
    assert all(s.start_at.tzinfo is not None for s in slots)


def test_confirmed_appointment_and_buffer_block_slots(company, worker, free_service, target_day):
    _appt(company, worker, free_service, at(target_day, 10))
    times = starts(AvailabilityEngine(company).get_slots(free_service, target_day))
    assert "10:00" not in times
    assert "09:00" not in times  # 09:00 + 75 min overlaps 10:00
    assert "11:00" not in times  # previous appointment buffer runs until 11:15
    assert "11:15" in times


def test_active_hold_blocks_but_expired_hold_does_not(company, worker, free_service, target_day):
    now = timezone.now()
    _appt(company, worker, free_service, at(target_day, 10), AppointmentStatus.HOLD, now + timedelta(minutes=5))
    _appt(company, worker, free_service, at(target_day, 14), AppointmentStatus.HOLD, now - timedelta(minutes=1))
    times = starts(AvailabilityEngine(company).get_slots(free_service, target_day))
    assert "10:00" not in times
    assert "14:00" in times


def test_schedule_exceptions(company, worker, free_service, target_day):
    ScheduleException.objects.create(
        company=company,
        worker=worker,
        date=target_day,
        is_blocked=False,
        custom_start=at(target_day, 12).time(),
        custom_end=at(target_day, 14).time(),
    )
    assert starts(AvailabilityEngine(company).get_slots(free_service, target_day)) == [
        "12:00",
        "12:15",
        "12:30",
        "12:45",
    ]
    ScheduleException.objects.create(company=company, date=target_day, is_blocked=True)
    assert AvailabilityEngine(company).get_slots(free_service, target_day) == []


def test_auth_capture_limited_to_five_days(company, worker):
    service = make_service(company, PaymentPolicy.AUTH_CAPTURE)
    today = timezone.now().astimezone(MADRID).date()
    engine = AvailabilityEngine(company)
    assert engine.get_slots(service, today + timedelta(days=3))
    assert engine.get_slots(service, today + timedelta(days=7)) == []
    assert engine.get_slots(service, today + timedelta(days=7), policy=PaymentPolicy.FULL_PREPAY)


def test_min_advance_booking(company, worker, free_service):
    now = timezone.now()
    for slot in AvailabilityEngine(company, now=now).get_slots(free_service, now.astimezone(MADRID).date()):
        assert slot.start_at >= now + timedelta(minutes=company.min_advance_booking_mins)


def test_external_calendar_stub_is_consulted(company, worker, free_service, target_day, monkeypatch):
    from booking.services.external_calendar import NullCalendarProvider

    monkeypatch.setattr(
        NullCalendarProvider, "get_busy_intervals", lambda self, c, w, s, e: [(at(target_day, 9), at(target_day, 17))]
    )
    assert starts(AvailabilityEngine(company).get_slots(free_service, target_day)) == []
