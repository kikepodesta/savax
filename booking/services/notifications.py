"""Outbound notifications. MVP channel: email. WhatsApp/SMS arrive in phase 2."""

import logging

from django.conf import settings
from django.core.mail import send_mail
from django.urls import reverse

from booking.models import Appointment, InteractionChannel, InteractionDirection, InteractionLog, InteractionStatus
from core.models import Client, Company

logger = logging.getLogger(__name__)


def manage_url(appointment: Appointment) -> str:
    return settings.SITE_URL + reverse("public:manage", args=[appointment.cancellation_token])


def pay_url(appointment: Appointment) -> str:
    return settings.SITE_URL + reverse("public:pay", args=[appointment.cancellation_token])


def notify(
    company: Company, client: Client, subject: str, body: str, appointment: Appointment | None = None
) -> InteractionLog | None:
    if not client.email:
        logger.info("Client %s has no email; skipping notification '%s'", client.id, subject)
        return None
    status = InteractionStatus.COMPLETED
    try:
        send_mail(f"{company.business_name} · {subject}", body, settings.DEFAULT_FROM_EMAIL, [client.email])
    except Exception:
        logger.exception("Email delivery failed")
        status = InteractionStatus.FAILED
    return InteractionLog.objects.create(
        company=company,
        client=client,
        appointment=appointment,
        channel=InteractionChannel.EMAIL,
        direction=InteractionDirection.OUTBOUND,
        transcript_summary=subject,
        status=status,
    )
