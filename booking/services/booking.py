"""Atomic booking lifecycle: create, cancel, reschedule (Spec 01 §3, §5)."""

import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from uuid import UUID

from django.conf import settings
from django.db import transaction
from django.utils import timezone
from django.utils.translation import gettext as _

from booking.models import (
    Appointment,
    AppointmentStatus,
    BookingChannel,
    CancellationReason,
    PaymentMethod,
    PaymentStatus,
    Transaction,
    WaitlistEntry,
    WaitlistStatus,
)
from booking.services.legal import ConsentEvidence, record_consents
from core.models import Client, Company, Modality, Package, PackageStatus, PaymentPolicy, Service, Tool, Worker

from .availability import AvailabilityEngine
from .exceptions import (
    CancellationNotAllowedError,
    HoldExpiredError,
    InvalidBookingRequestError,
    PackageNotRedeemableError,
    PaymentsNotEnabledError,
    SlotUnavailableError,
)
from .phone import normalize_phone
from .vertical_rules import amount_due, resolve_payment_policy

logger = logging.getLogger(__name__)

ACTIVE_STATUSES = (AppointmentStatus.HOLD, AppointmentStatus.PENDING_PAYMENT, AppointmentStatus.CONFIRMED)


@dataclass
class BookingRequest:
    company: Company
    service: Service
    start_at: datetime
    client_name: str
    client_phone: str
    booking_channel: str = BookingChannel.WEB_WIDGET
    client_email: str | None = None
    worker_id: UUID | None = None
    modality: str = Modality.IN_PERSON
    package_id: UUID | None = None
    client_notes: str = ""
    gdpr_consent: bool = False
    collect_payment_online: bool = True
    consent: "ConsentEvidence | None" = None


@dataclass
class BookingResult:
    appointment: Appointment
    payment_policy: str
    amount_due: int
    side_effects: list[str] = field(default_factory=list)

    @property
    def payment_required(self) -> bool:
        return self.appointment.status == AppointmentStatus.HOLD


def lock_resources(company: Company, worker_ids: list[UUID], tool: Tool | None) -> tuple[list[Worker], Tool | None]:
    """Row-lock candidate workers (ordered by id to avoid deadlocks) and the tool."""
    workers = list(
        Worker.objects.select_for_update()
        .filter(company_id=company.id, id__in=worker_ids, is_active=True)
        .order_by("id")
    )
    locked_tool = None
    if tool is not None:
        locked_tool = Tool.objects.select_for_update().filter(company_id=company.id, id=tool.id, is_active=True).first()
        if locked_tool is None:
            raise SlotUnavailableError(_("El recurso necesario no está disponible."))
    return workers, locked_tool


def payments_enabled(company: Company) -> bool:
    from .payments import get_active_provider

    return get_active_provider(company) is not None


class BookingService:
    def __init__(self, now: datetime | None = None):
        self._now = now

    @property
    def now(self) -> datetime:
        return self._now or timezone.now()

    # ------------------------------------------------------------------
    def create(self, req: BookingRequest) -> BookingResult:
        company, service = req.company, req.service
        if service.company_id != company.id or not service.is_active:
            raise InvalidBookingRequestError(_("Servicio no válido."))
        if req.modality not in service.allowed_modalities:
            raise InvalidBookingRequestError(_("Modalidad no disponible para este servicio."))
        if timezone.is_naive(req.start_at):
            raise InvalidBookingRequestError("start_at must be timezone-aware")
        if not req.client_name.strip():
            raise InvalidBookingRequestError(_("El nombre es obligatorio."))
        phone = normalize_phone(req.client_phone, company.country_config.phone_region)
        now = self.now
        start_at = req.start_at

        if req.worker_id:
            try:
                candidate_ids = [req.worker_id if isinstance(req.worker_id, UUID) else UUID(str(req.worker_id))]
            except ValueError as exc:
                raise InvalidBookingRequestError(_("Profesional no válido.")) from exc
        else:
            candidate_ids = list(
                Worker.objects.filter(company_id=company.id, is_active=True)
                .order_by("name")
                .values_list("id", flat=True)
            )

        with transaction.atomic():
            workers, tool = lock_resources(company, candidate_ids, service.required_tool)
            workers.sort(key=lambda w: candidate_ids.index(w.id))

            client = self._resolve_client(company, phone, req, now)
            enabled = payments_enabled(company)
            policy = resolve_payment_policy(company, service, client, enabled)

            package = None
            if req.package_id:
                package = self._redeem_package(company, client, service, req.package_id, now)
                policy = PaymentPolicy.FREE
            elif not req.collect_payment_online and req.booking_channel == BookingChannel.APP_MANUAL:
                policy = PaymentPolicy.FREE

            if policy != PaymentPolicy.FREE and not enabled:
                raise PaymentsNotEnabledError()

            engine = AvailabilityEngine(company, now=now)
            worker = next(
                (w for w in workers if engine.is_bookable(service, w, start_at, tool=tool, policy=policy)), None
            )
            if worker is None:
                raise SlotUnavailableError()

            needs_payment = policy != PaymentPolicy.FREE
            appointment = Appointment.objects.create(
                company=company,
                worker=worker,
                tool=tool,
                client=client,
                service=service,
                package=package,
                start_at=start_at,
                end_at=start_at + timedelta(minutes=service.duration_mins),
                buffer_after_mins=service.buffer_mins,
                status=AppointmentStatus.HOLD if needs_payment else AppointmentStatus.CONFIRMED,
                hold_expires_at=now + timedelta(minutes=settings.HOLD_MINUTES) if needs_payment else None,
                booking_channel=req.booking_channel,
                modality=req.modality,
                client_notes=req.client_notes,
                price_snapshot=service.price_amount,
                payment_policy=policy,
            )
            if package is not None:
                Transaction.objects.create(
                    company=company,
                    appointment=appointment,
                    package=package,
                    payment_method=PaymentMethod.PACKAGE_CREDIT,
                    payment_status=PaymentStatus.CAPTURED,
                    gross_amount=0,
                    currency=service.currency,
                )

            if req.gdpr_consent and req.consent is not None:
                record_consents(appointment, req.consent)

            side_effects = self._schedule_side_effects(appointment)

        return BookingResult(
            appointment=appointment,
            payment_policy=policy,
            amount_due=amount_due(policy, appointment.price_snapshot, service.deposit_amount),
            side_effects=side_effects,
        )

    def _resolve_client(self, company: Company, phone: str, req: BookingRequest, now: datetime) -> Client:
        client, created = Client.objects.get_or_create(
            company_id=company.id,
            phone_e164=phone,
            defaults={"full_name": req.client_name.strip(), "email": req.client_email or None},
        )
        changed = []
        if not created and req.client_email and not client.email:
            client.email = req.client_email
            changed.append("email")
        if req.gdpr_consent and client.gdpr_consent_at is None:
            client.gdpr_consent_at = now
            changed.append("gdpr_consent_at")
        if changed:
            client.save(update_fields=changed)
        return client

    def _redeem_package(self, company: Company, client: Client, service: Service, package_id: UUID, now) -> Package:
        if not service.is_package_eligible:
            raise PackageNotRedeemableError()
        package = (
            Package.objects.select_for_update()
            .filter(company_id=company.id, client_id=client.id, service_id=service.id, id=package_id)
            .first()
        )
        if package is None or not package.is_redeemable(now):
            raise PackageNotRedeemableError()
        package.remaining_sessions -= 1
        if package.remaining_sessions == 0:
            package.status = PackageStatus.EXHAUSTED
        package.save(update_fields=["remaining_sessions", "status"])
        return package

    def _schedule_side_effects(self, appointment: Appointment) -> list[str]:
        from booking import tasks

        appointment_id = str(appointment.id)
        if appointment.status == AppointmentStatus.CONFIRMED:
            transaction.on_commit(lambda: tasks.send_booking_confirmation.delay(appointment_id))
            transaction.on_commit(lambda: tasks.sync_external_calendar.delay(appointment_id, "push"))
            return ["confirmation", "calendar_sync"]
        if appointment.booking_channel in (BookingChannel.VOICE_AI, BookingChannel.WHATSAPP_AI):
            transaction.on_commit(lambda: tasks.send_payment_link.delay(appointment_id))
            return ["payment_link"]
        return []

    # ------------------------------------------------------------------
    def is_within_cancel_window(self, appointment: Appointment) -> bool:
        return self.now <= appointment.start_at - timedelta(hours=appointment.service.cancel_window_hrs)

    def cancel(self, appointment: Appointment, by_client: bool = True) -> Appointment:
        from booking import tasks

        from .payments import PaymentService

        with transaction.atomic():
            appt = (
                Appointment.objects.select_for_update()
                .select_related("service", "company", "client")
                .get(id=appointment.id, company_id=appointment.company_id)
            )
            if appt.status not in ACTIVE_STATUSES:
                raise CancellationNotAllowedError()
            if by_client and appt.start_at <= self.now:
                raise CancellationNotAllowedError()
            within_window = self.is_within_cancel_window(appt)
            was_blocking = appt.status != AppointmentStatus.HOLD or (
                appt.hold_expires_at and appt.hold_expires_at > self.now
            )

            appt.status = AppointmentStatus.CANCELLED_CLIENT if by_client else AppointmentStatus.CANCELLED_COMPANY
            appt.cancellation_reason = (
                CancellationReason.CLIENT_REQUEST if by_client else CancellationReason.COMPANY_REQUEST
            )
            appt.hold_expires_at = None
            appt.save(update_fields=["status", "cancellation_reason", "hold_expires_at", "updated_at"])

            full_refund = within_window or not by_client
            if appt.package_id and full_refund:
                self._restore_package_session(appt.package_id)
            PaymentService().settle_cancellation(appt, refund=full_refund)
            WaitlistEntry.objects.filter(hold_appointment=appt, status=WaitlistStatus.NOTIFIED).update(
                status=WaitlistStatus.EXPIRED
            )

            appointment_id = str(appt.id)
            transaction.on_commit(lambda: tasks.sync_external_calendar.delay(appointment_id, "delete"))
            transaction.on_commit(lambda: tasks.send_cancellation_notice.delay(appointment_id))
            if was_blocking:
                transaction.on_commit(lambda: tasks.rescue_freed_slot.delay(appointment_id))
        return appt

    def _restore_package_session(self, package_id: UUID) -> None:
        package = Package.objects.select_for_update().get(id=package_id)
        package.remaining_sessions = min(package.remaining_sessions + 1, package.total_sessions)
        if package.status == PackageStatus.EXHAUSTED:
            package.status = PackageStatus.ACTIVE
        package.save(update_fields=["remaining_sessions", "status"])

    def reschedule(self, appointment: Appointment, new_start_at: datetime, by_client: bool = True) -> Appointment:
        from booking import tasks

        if timezone.is_naive(new_start_at):
            raise InvalidBookingRequestError("start_at must be timezone-aware")
        company = appointment.company
        service = appointment.service
        if appointment.worker_id:
            candidate_ids = [appointment.worker_id]
        else:
            candidate_ids = list(
                Worker.objects.filter(company_id=company.id, is_active=True)
                .order_by("name")
                .values_list("id", flat=True)
            )
        tool = appointment.tool or service.required_tool

        with transaction.atomic():
            workers, locked_tool = lock_resources(company, candidate_ids, tool)
            appt = (
                Appointment.objects.select_for_update()
                .select_related("service")
                .get(id=appointment.id, company_id=company.id)
            )
            if appt.status not in (AppointmentStatus.CONFIRMED, AppointmentStatus.HOLD):
                raise CancellationNotAllowedError()
            if by_client and not self.is_within_cancel_window(appt):
                raise CancellationNotAllowedError(
                    _("Fuera del plazo de cancelación: ya no es posible cambiar la cita online.")
                )
            if appt.status == AppointmentStatus.HOLD and appt.hold_expires_at <= self.now:
                raise HoldExpiredError()

            engine = AvailabilityEngine(company, now=self.now)
            worker = next(
                (
                    w
                    for w in workers
                    if engine.is_bookable(
                        service,
                        w,
                        new_start_at,
                        tool=locked_tool,
                        policy=appt.payment_policy,
                        exclude_appointment_id=appt.id,
                    )
                ),
                None,
            )
            if worker is None:
                raise SlotUnavailableError()

            old_start, old_worker_id = appt.start_at, appt.worker_id
            appt.worker = worker
            appt.start_at = new_start_at
            appt.end_at = new_start_at + timedelta(minutes=service.duration_mins)
            appt.save(update_fields=["worker", "start_at", "end_at", "updated_at"])

            appointment_id = str(appt.id)
            transaction.on_commit(lambda: tasks.sync_external_calendar.delay(appointment_id, "push"))
            transaction.on_commit(lambda: tasks.send_booking_confirmation.delay(appointment_id))
            transaction.on_commit(
                lambda: tasks.rescue_slot.delay(
                    str(company.id),
                    str(service.id),
                    str(old_worker_id) if old_worker_id else None,
                    str(locked_tool.id) if locked_tool else None,
                    old_start.isoformat(),
                )
            )
        return appt

    # ------------------------------------------------------------------
    def confirm_free_hold(self, appointment: Appointment) -> Appointment:
        """Confirm a HOLD that needs no payment (e.g. waitlist priority HOLD on a FREE service)."""

        with transaction.atomic():
            appt = Appointment.objects.select_for_update().get(id=appointment.id, company_id=appointment.company_id)
            if appt.status != AppointmentStatus.HOLD:
                raise CancellationNotAllowedError()
            if appt.hold_expires_at <= self.now:
                raise HoldExpiredError()
            if appt.payment_policy != PaymentPolicy.FREE:
                raise InvalidBookingRequestError(_("Esta reserva requiere pago."))
            appt.status = AppointmentStatus.CONFIRMED
            appt.hold_expires_at = None
            appt.save(update_fields=["status", "hold_expires_at", "updated_at"])
            WaitlistEntry.objects.filter(hold_appointment=appt).update(status=WaitlistStatus.BOOKED)
            self._schedule_side_effects(appt)
        return appt

    def mark_completed(self, appointment: Appointment) -> Appointment:
        from .payments import PaymentService

        with transaction.atomic():
            appt = Appointment.objects.select_for_update().get(id=appointment.id, company_id=appointment.company_id)
            if appt.status not in (AppointmentStatus.CONFIRMED, AppointmentStatus.IN_PROGRESS):
                raise CancellationNotAllowedError()
            appt.status = AppointmentStatus.COMPLETED
            appt.save(update_fields=["status", "updated_at"])
            PaymentService().capture_if_authorized(appt)
        return appt

    def mark_no_show(self, appointment: Appointment) -> Appointment:
        from .payments import PaymentService

        with transaction.atomic():
            appt = Appointment.objects.select_for_update().get(id=appointment.id, company_id=appointment.company_id)
            if appt.status not in (AppointmentStatus.CONFIRMED, AppointmentStatus.IN_PROGRESS):
                raise CancellationNotAllowedError()
            appt.status = AppointmentStatus.NO_SHOW
            appt.save(update_fields=["status", "updated_at"])
            client = Client.objects.select_for_update().get(id=appt.client_id)
            client.no_show_count += 1
            client.save(update_fields=["no_show_count"])
            PaymentService().capture_if_authorized(appt)
        return appt
