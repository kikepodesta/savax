"""Smart Waitlist Rescue with HOLD-backed priority window (Spec 01 §6)."""

import logging
from datetime import date, datetime, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo

from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from django.utils.translation import gettext as _

from booking.models import Appointment, AppointmentStatus, BookingChannel, TimeRange, WaitlistEntry, WaitlistStatus
from core.models import Client, Company, PaymentPolicy, Service, Tool, Worker

from .availability import AvailabilityEngine
from .booking import lock_resources, payments_enabled
from .exceptions import InvalidBookingRequestError
from .phone import normalize_phone
from .vertical_rules import resolve_payment_policy

logger = logging.getLogger(__name__)

AFTERNOON_START_HOUR = 14


def period_for(local_dt: datetime) -> str:
    return TimeRange.MORNING if local_dt.hour < AFTERNOON_START_HOUR else TimeRange.AFTERNOON


class WaitlistService:
    def __init__(self, now: datetime | None = None):
        self._now = now

    @property
    def now(self) -> datetime:
        return self._now or timezone.now()

    def join(
        self,
        company: Company,
        service: Service,
        client_name: str,
        client_phone: str,
        desired_date: date,
        time_range: str = TimeRange.ANY,
        client_email: str | None = None,
        worker_id: UUID | None = None,
    ) -> WaitlistEntry:
        if service.company_id != company.id:
            raise InvalidBookingRequestError(_("Servicio no válido."))
        if desired_date < self.now.astimezone(ZoneInfo(company.timezone)).date():
            raise InvalidBookingRequestError(_("La fecha ya ha pasado."))
        phone = normalize_phone(client_phone, company.country_config.phone_region)
        client, _created = Client.objects.get_or_create(
            company_id=company.id,
            phone_e164=phone,
            defaults={"full_name": client_name.strip(), "email": client_email or None},
        )
        existing = WaitlistEntry.objects.filter(
            company_id=company.id,
            service_id=service.id,
            client_id=client.id,
            desired_date=desired_date,
            status__in=(WaitlistStatus.WAITING, WaitlistStatus.NOTIFIED),
        ).first()
        if existing:
            return existing
        return WaitlistEntry.objects.create(
            company=company,
            service=service,
            client=client,
            worker_id=worker_id,
            desired_date=desired_date,
            time_range=time_range,
        )

    def rescue_slot(
        self,
        company: Company,
        service: Service,
        worker_id: UUID | None,
        tool_id: UUID | None,
        start_at: datetime,
    ) -> WaitlistEntry | None:
        """Offer a freed slot to the first compatible WAITING entry, blocking it with a priority HOLD."""
        from booking import tasks

        now = self.now
        priority = timedelta(minutes=settings.WAITLIST_PRIORITY_MINUTES)
        if start_at <= now + priority:
            return None
        local = start_at.astimezone(ZoneInfo(company.timezone))
        if worker_id:
            candidate_ids = [worker_id]
        else:
            candidate_ids = list(
                Worker.objects.filter(company_id=company.id, is_active=True).values_list("id", flat=True)
            )
        tool = Tool.objects.filter(company_id=company.id, id=tool_id).first() if tool_id else service.required_tool

        with transaction.atomic():
            workers, locked_tool = lock_resources(company, candidate_ids, tool)
            if not workers:
                return None
            engine = AvailabilityEngine(company, now=now)
            enabled = payments_enabled(company)
            entries = (
                WaitlistEntry.objects.select_for_update(skip_locked=True)
                .select_related("client")
                .filter(
                    company_id=company.id,
                    service_id=service.id,
                    desired_date=local.date(),
                    status=WaitlistStatus.WAITING,
                    time_range__in=(TimeRange.ANY, period_for(local)),
                )
                .filter(Q(worker__isnull=True) | Q(worker_id__in=[w.id for w in workers]))
                .order_by("created_at")
            )
            for entry in entries:
                policy = resolve_payment_policy(company, service, entry.client, enabled)
                if policy != PaymentPolicy.FREE and not enabled:
                    continue
                eligible = [w for w in workers if entry.worker_id in (None, w.id)]
                worker = next(
                    (w for w in eligible if engine.is_bookable(service, w, start_at, tool=locked_tool, policy=policy)),
                    None,
                )
                if worker is None:
                    continue
                hold = Appointment.objects.create(
                    company=company,
                    worker=worker,
                    tool=locked_tool,
                    client=entry.client,
                    service=service,
                    start_at=start_at,
                    end_at=start_at + timedelta(minutes=service.duration_mins),
                    buffer_after_mins=service.buffer_mins,
                    status=AppointmentStatus.HOLD,
                    hold_expires_at=now + priority,
                    booking_channel=BookingChannel.WEB_WIDGET,
                    modality=service.allowed_modalities[0],
                    price_snapshot=service.price_amount,
                    payment_policy=policy,
                )
                entry.status = WaitlistStatus.NOTIFIED
                entry.notified_at = now
                entry.hold_appointment = hold
                entry.save(update_fields=["status", "notified_at", "hold_appointment"])
                entry_id = str(entry.id)
                transaction.on_commit(lambda entry_id=entry_id: tasks.send_waitlist_offer.delay(entry_id))
                logger.info("Waitlist entry %s notified for slot %s", entry.id, start_at.isoformat())
                return entry
        return None
