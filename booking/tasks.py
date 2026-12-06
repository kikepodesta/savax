import logging
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from celery import shared_task
from django.conf import settings
from django.db import transaction
from django.urls import reverse
from django.utils import timezone, translation
from django.utils.translation import gettext as _

from booking.models import (
    Appointment,
    AppointmentStatus,
    CancellationReason,
    PaymentStatus,
    Transaction,
    WaitlistEntry,
    WaitlistStatus,
)
from booking.services import BookingService, WaitlistService
from booking.services.exceptions import BookingError
from booking.services.external_calendar import get_calendar_provider
from booking.services.notifications import manage_url, notify, pay_url
from core.models import Company, Service

logger = logging.getLogger(__name__)


def _local(appointment: Appointment) -> str:
    return appointment.start_at.astimezone(ZoneInfo(appointment.company.timezone)).strftime("%d/%m/%Y %H:%M")


def _get(appointment_id: str) -> Appointment | None:
    return Appointment.objects.select_related("company", "client", "service").filter(id=appointment_id).first()


@shared_task
def send_booking_confirmation(appointment_id: str) -> None:
    appt = _get(appointment_id)
    if appt is None or appt.status != AppointmentStatus.CONFIRMED:
        return
    with translation.override(appt.company.language):
        body = _(
            "Hola %(name)s,\n\nTu cita de %(service)s está confirmada para el %(when)s.\n"
            "Gestiona tu reserva (cancelar o cambiar): %(url)s\n"
        ) % {"name": appt.client.full_name, "service": appt.service.name, "when": _local(appt), "url": manage_url(appt)}
        notify(appt.company, appt.client, _("Cita confirmada"), body, appt)


@shared_task
def send_payment_link(appointment_id: str) -> None:
    appt = _get(appointment_id)
    if appt is None or appt.status != AppointmentStatus.HOLD:
        return
    with translation.override(appt.company.language):
        body = _(
            "Hola %(name)s,\n\nHemos reservado temporalmente tu cita de %(service)s (%(when)s). "
            "Completa el pago antes de 15 minutos: %(url)s\n"
        ) % {"name": appt.client.full_name, "service": appt.service.name, "when": _local(appt), "url": pay_url(appt)}
        notify(appt.company, appt.client, _("Completa tu reserva"), body, appt)


@shared_task
def send_cancellation_notice(appointment_id: str) -> None:
    appt = _get(appointment_id)
    if appt is None:
        return
    with translation.override(appt.company.language):
        body = _("Tu cita del %(when)s ha sido cancelada.\n") % {"when": _local(appt)}
        notify(appt.company, appt.client, _("Cita cancelada"), body, appt)


@shared_task
def send_waitlist_offer(entry_id: str) -> None:
    entry = WaitlistEntry.objects.select_related("hold_appointment", "client", "company").filter(id=entry_id).first()
    if entry is None or entry.status != WaitlistStatus.NOTIFIED or entry.hold_appointment is None:
        return
    appt = entry.hold_appointment
    with translation.override(entry.company.language):
        body = _(
            "Hola %(name)s,\n\n¡Se ha liberado un hueco para %(service)s el %(when)s!\n"
            "Lo tienes reservado en prioridad durante %(minutes)s minutos: %(url)s\n"
        ) % {
            "name": entry.client.full_name,
            "service": appt.service.name,
            "when": _local(appt),
            "minutes": settings.WAITLIST_PRIORITY_MINUTES,
            "url": manage_url(appt),
        }
        notify(entry.company, entry.client, _("Hueco disponible en lista de espera"), body, appt)


@shared_task
def send_late_payment_refund_notice(appointment_id: str) -> None:
    appt = _get(appointment_id)
    if appt is None:
        return
    local_date = appt.start_at.astimezone(ZoneInfo(appt.company.timezone)).date()
    waitlist_url = (
        settings.SITE_URL
        + reverse("public:waitlist", args=[appt.company.slug])
        + f"?service={appt.service_id}&date={local_date.isoformat()}"
    )
    with translation.override(appt.company.language):
        body = _(
            "Hola %(name)s,\n\nTu pago llegó después de que expirara la reserva temporal y el hueco "
            "del %(when)s ya estaba ocupado. Hemos reembolsado el importe íntegro.\n"
            "Puedes apuntarte a la lista de espera de ese día aquí: %(url)s\n"
        ) % {"name": appt.client.full_name, "when": _local(appt), "url": waitlist_url}
        notify(appt.company, appt.client, _("Pago reembolsado"), body, appt)


@shared_task
def sync_external_calendar(appointment_id: str, action: str) -> None:
    appt = _get(appointment_id)
    if appt is None:
        return
    provider = get_calendar_provider(appt.company)
    if action == "delete":
        provider.delete_event(appt)
        return
    external_id = provider.push_event(appt)
    if external_id and external_id != appt.external_cal_id:
        Appointment.objects.filter(id=appt.id).update(external_cal_id=external_id)


@shared_task
def release_expired_holds(batch_size: int = 500) -> int:
    """Celery Beat (every minute): cancel expired HOLDs and trigger Waitlist Rescue."""
    now = timezone.now()
    ids = list(
        Appointment.objects.filter(status=AppointmentStatus.HOLD, hold_expires_at__lte=now).values_list(
            "id", flat=True
        )[:batch_size]
    )
    released = 0
    for appointment_id in ids:
        with transaction.atomic():
            appt = (
                Appointment.objects.select_for_update(skip_locked=True)
                .filter(id=appointment_id, status=AppointmentStatus.HOLD, hold_expires_at__lte=now)
                .first()
            )
            if appt is None:
                continue
            expired_entries = WaitlistEntry.objects.select_for_update().filter(
                hold_appointment_id=appt.id, status=WaitlistStatus.NOTIFIED
            )
            is_waitlist_hold = expired_entries.exists()
            appt.status = AppointmentStatus.CANCELLED_COMPANY
            appt.cancellation_reason = (
                CancellationReason.WAITLIST_HOLD_EXPIRED if is_waitlist_hold else CancellationReason.HOLD_EXPIRED
            )
            appt.save(update_fields=["status", "cancellation_reason", "updated_at"])
            expired_entries.update(status=WaitlistStatus.EXPIRED)
            released += 1
            freed_id = str(appt.id)
            transaction.on_commit(lambda freed_id=freed_id: rescue_freed_slot.delay(freed_id))
    if released:
        logger.info("Released %s expired HOLD(s)", released)
    return released


@shared_task
def rescue_freed_slot(appointment_id: str) -> str | None:
    appt = Appointment.objects.select_related("company", "service").filter(id=appointment_id).first()
    if appt is None:
        return None
    entry = WaitlistService().rescue_slot(appt.company, appt.service, appt.worker_id, appt.tool_id, appt.start_at)
    return str(entry.id) if entry else None


@shared_task
def rescue_slot(company_id: str, service_id: str, worker_id: str | None, tool_id: str | None, start_at: str):
    company = Company.objects.filter(id=company_id).first()
    service = Service.objects.filter(id=service_id, company_id=company_id).first()
    if company is None or service is None:
        return None
    entry = WaitlistService().rescue_slot(company, service, worker_id, tool_id, datetime.fromisoformat(start_at))
    return str(entry.id) if entry else None


@shared_task
def auto_capture_authorized_payments() -> int:
    """Safety net: capture SAVAX Secure authorizations once the session has ended."""
    cutoff = timezone.now() - timedelta(hours=settings.AUTO_CAPTURE_AFTER_HOURS)
    appt_ids = Transaction.objects.filter(
        payment_status=PaymentStatus.AUTHORIZED,
        appointment__status__in=(AppointmentStatus.CONFIRMED, AppointmentStatus.IN_PROGRESS),
        appointment__end_at__lte=cutoff,
    ).values_list("appointment_id", flat=True)
    count = 0
    service = BookingService()
    for appt in Appointment.objects.filter(id__in=list(appt_ids)):
        try:
            service.mark_completed(appt)
            count += 1
        except BookingError:
            logger.exception("Auto-capture failed for appointment %s", appt.id)
    return count


@shared_task
def send_templated_email(key, to, *, country="", language="", context=None, company_id=""):
    from booking.services.messaging import send_email

    company = Company.objects.filter(id=company_id).first() if company_id else None
    with translation.override(language or settings.LANGUAGE_CODE):
        send_email(key, to, country=country, language=language, context=context or {}, log_company=company)
