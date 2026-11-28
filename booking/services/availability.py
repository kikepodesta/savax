"""Four-layer availability engine (Spec 01 §2)."""

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo

from django.conf import settings
from django.db.models import Q
from django.utils import timezone

from booking.models import BLOCKING_STATUSES, Appointment, AppointmentStatus
from core.models import BaseRule, Company, PaymentPolicy, ScheduleException, Service, Tool, Worker

from .external_calendar import get_calendar_provider

Interval = tuple[datetime, datetime]


@dataclass(frozen=True, order=True)
class Slot:
    start_at: datetime
    end_at: datetime
    worker_id: UUID


def blocking_appointments_q(now: datetime) -> Q:
    return Q(status__in=BLOCKING_STATUSES) | Q(status=AppointmentStatus.HOLD, hold_expires_at__gt=now)


def _overlaps(a_start: datetime, a_end: datetime, b_start: datetime, b_end: datetime) -> bool:
    return a_start < b_end and b_start < a_end


class AvailabilityEngine:
    def __init__(self, company: Company, now: datetime | None = None):
        self.company = company
        self.now = now or timezone.now()
        self.tz = ZoneInfo(company.timezone)
        self.calendar = get_calendar_provider(company)

    # --- Layers 1 & 2 -------------------------------------------------
    def working_intervals(self, worker: Worker, target_date: date) -> list[Interval]:
        exceptions = list(
            ScheduleException.objects.filter(company_id=self.company.id, date=target_date).filter(
                Q(worker__isnull=True) | Q(worker_id=worker.id)
            )
        )
        if any(e.is_blocked for e in exceptions):
            return []

        custom = [e for e in exceptions if e.custom_start and e.custom_end]
        worker_custom = [e for e in custom if e.worker_id == worker.id]
        windows: list[tuple[time, time]]
        if worker_custom or custom:
            windows = [(e.custom_start, e.custom_end) for e in (worker_custom or custom)]
        else:
            rules = BaseRule.objects.filter(company_id=self.company.id)
            has_worker_rules = rules.filter(worker_id=worker.id).exists()
            rules = rules.filter(day_of_week=target_date.weekday())
            rules = rules.filter(worker_id=worker.id) if has_worker_rules else rules.filter(worker__isnull=True)
            windows = [(r.start_time, r.end_time) for r in rules]

        intervals = [
            (
                datetime.combine(target_date, start, tzinfo=self.tz),
                datetime.combine(target_date, end, tzinfo=self.tz),
            )
            for start, end in windows
            if start < end
        ]
        return sorted(intervals)

    def company_blocked(self, target_date: date) -> bool:
        return ScheduleException.objects.filter(
            company_id=self.company.id, date=target_date, worker__isnull=True, is_blocked=True
        ).exists()

    # --- Layer 3 ------------------------------------------------------
    def busy_intervals(
        self,
        worker: Worker | None,
        tool: Tool | None,
        window_start: datetime,
        window_end: datetime,
        exclude_appointment_id: UUID | None = None,
    ) -> list[Interval]:
        resource_q = Q()
        if worker is not None:
            resource_q |= Q(worker_id=worker.id)
        if tool is not None:
            resource_q |= Q(tool_id=tool.id)
        if not resource_q:
            return []
        qs = (
            Appointment.objects.filter(company_id=self.company.id)
            .filter(blocking_appointments_q(self.now))
            .filter(resource_q)
            .filter(start_at__lt=window_end, end_at__gt=window_start - timedelta(days=1))
        )
        if exclude_appointment_id:
            qs = qs.exclude(id=exclude_appointment_id)
        busy = [
            (a.start_at, a.end_at + timedelta(minutes=a.buffer_after_mins))
            for a in qs.only("start_at", "end_at", "buffer_after_mins")
        ]
        busy += self.calendar.get_busy_intervals(self.company, worker, window_start, window_end)
        return [(s, e) for s, e in busy if _overlaps(s, e, window_start, window_end)]

    # --- Layer 4 ------------------------------------------------------
    def timing_ok(self, service: Service, start_at: datetime, policy: str | None = None) -> bool:
        if start_at < self.now + timedelta(minutes=self.company.min_advance_booking_mins):
            return False
        if start_at > self.now + timedelta(days=settings.BOOKING_HORIZON_DAYS):
            return False
        policy = policy or service.payment_policy
        if policy == PaymentPolicy.AUTH_CAPTURE and start_at > self.now + timedelta(
            days=settings.AUTH_CAPTURE_MAX_ADVANCE_DAYS
        ):
            return False
        return True

    def get_slots(
        self,
        service: Service,
        target_date: date,
        worker: Worker | None = None,
        tool: Tool | None = None,
        policy: str | None = None,
    ) -> list[Slot]:
        if self.company_blocked(target_date):
            return []
        tool = tool or service.required_tool
        workers = [worker] if worker else list(Worker.objects.filter(company_id=self.company.id, is_active=True))
        step = timedelta(minutes=settings.SLOT_STEP_MINS)
        duration = timedelta(minutes=service.duration_mins)
        block = timedelta(minutes=service.block_minutes)

        slots: dict[datetime, Slot] = {}
        for w in workers:
            intervals = self.working_intervals(w, target_date)
            if not intervals:
                continue
            busy = self.busy_intervals(w, tool, intervals[0][0], intervals[-1][1])
            for start, end in intervals:
                cursor = start
                while cursor + block <= end:
                    if (
                        cursor not in slots
                        and self.timing_ok(service, cursor, policy)
                        and not any(_overlaps(cursor, cursor + block, b0, b1) for b0, b1 in busy)
                    ):
                        slots[cursor] = Slot(
                            cursor.astimezone(ZoneInfo("UTC")), (cursor + duration).astimezone(ZoneInfo("UTC")), w.id
                        )
                    cursor += step
        return sorted(slots.values())

    def is_bookable(
        self,
        service: Service,
        worker: Worker,
        start_at: datetime,
        tool: Tool | None = None,
        policy: str | None = None,
        exclude_appointment_id: UUID | None = None,
        check_timing: bool = True,
    ) -> bool:
        if check_timing and not self.timing_ok(service, start_at, policy):
            return False
        block_end = start_at + timedelta(minutes=service.block_minutes)
        local_date = start_at.astimezone(self.tz).date()
        if not any(s <= start_at and block_end <= e for s, e in self.working_intervals(worker, local_date)):
            return False
        return self.is_slot_free(worker, tool, start_at, block_end, exclude_appointment_id)

    def is_slot_free(
        self,
        worker: Worker | None,
        tool: Tool | None,
        start_at: datetime,
        block_end: datetime,
        exclude_appointment_id: UUID | None = None,
    ) -> bool:
        busy = self.busy_intervals(worker, tool, start_at, block_end, exclude_appointment_id)
        return not any(_overlaps(start_at, block_end, b0, b1) for b0, b1 in busy)
