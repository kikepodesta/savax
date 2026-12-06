from datetime import date, datetime
from uuid import UUID

from django.shortcuts import get_object_or_404
from django.utils import translation
from ninja import Router
from ninja_jwt.authentication import JWTAuth

from booking.models import Appointment, AppointmentStatus, BookingChannel
from booking.services import AvailabilityEngine, BookingRequest, BookingService, PaymentService, WaitlistService
from booking.services.exceptions import BookingError, SlotUnavailableError
from booking.services.legal import current_documents, evidence_from_request
from booking.services.mercadopago import MercadoPagoService, MercadoPagoSignatureError
from booking.services.notifications import manage_url, pay_url
from booking.services.payments import WebhookSignatureError
from core.models import Company, Service, Worker

from .schemas import (
    AppointmentOut,
    BookingIn,
    BookingOut,
    ErrorOut,
    LegalDocumentOut,
    ServiceOut,
    SlotOut,
    WaitlistIn,
    WaitlistOut,
)

public = Router(tags=["public"])
panel = Router(tags=["panel"], auth=JWTAuth())
webhooks = Router(tags=["webhooks"])


def _company(slug: str) -> Company:
    return get_object_or_404(Company, slug=slug)


@public.get("/{slug}/services", response=list[ServiceOut])
def list_services(request, slug: str):
    company = _company(slug)
    return Service.objects.filter(company_id=company.id, is_active=True)


@public.get("/{slug}/availability", response=list[SlotOut])
def availability(request, slug: str, service_id: UUID, date: date, worker_id: UUID | None = None):
    company = _company(slug)
    service = get_object_or_404(Service, company_id=company.id, id=service_id, is_active=True)
    worker = get_object_or_404(Worker, company_id=company.id, id=worker_id, is_active=True) if worker_id else None
    return AvailabilityEngine(company).get_slots(service, date, worker=worker)


@public.get("/{slug}/legal-documents", response=list[LegalDocumentOut])
def legal_documents(request, slug: str):
    """Documents the client must be shown and accept; send their ids back in ``accepted_documents``."""
    from django.urls import reverse

    company = _company(slug)
    docs = current_documents(company.country, translation.get_language())
    return [
        {
            "id": d.id,
            "kind": d.kind,
            "version": d.version,
            "title": d.title,
            "content_hash": d.content_hash,
            "url": request.build_absolute_uri(reverse("public:legal_document", args=[d.id])),
        }
        for d in docs.values()
        if d is not None
    ]


@public.post("/{slug}/bookings", response={201: BookingOut, 400: ErrorOut, 409: ErrorOut})
def create_booking(request, slug: str, payload: BookingIn):
    company = _company(slug)
    service = get_object_or_404(Service, company_id=company.id, id=payload.service_id, is_active=True)
    current = {k: d for k, d in current_documents(company.country, translation.get_language()).items() if d}
    by_id = {d.id: (k, d) for k, d in current.items()}
    if any(doc_id not in by_id for doc_id in payload.accepted_documents):
        return 400, {"detail": "accepted_documents contains a document that is not currently in force"}
    accepted = dict(by_id[doc_id] for doc_id in payload.accepted_documents)
    try:
        result = BookingService().create(
            BookingRequest(
                company=company,
                service=service,
                start_at=payload.start_at,
                client_name=payload.client_name,
                client_phone=payload.client_phone,
                client_email=payload.client_email,
                worker_id=payload.worker_id,
                modality=payload.modality,
                client_notes=payload.client_notes,
                gdpr_consent=payload.gdpr_consent,
                booking_channel=BookingChannel.WEB_WIDGET,
                consent=evidence_from_request(request, accepted, "API: accepted_documents") if accepted else None,
            )
        )
    except SlotUnavailableError as exc:
        return 409, {"detail": str(exc)}
    except BookingError as exc:
        return 400, {"detail": str(exc)}
    appt = result.appointment
    return 201, {
        "appointment_id": appt.id,
        "status": appt.status,
        "start_at": appt.start_at,
        "end_at": appt.end_at,
        "hold_expires_at": appt.hold_expires_at,
        "payment_policy": result.payment_policy,
        "amount_due": result.amount_due,
        "manage_url": manage_url(appt),
        "pay_url": pay_url(appt) if appt.status == AppointmentStatus.HOLD else None,
    }


@public.post("/{slug}/waitlist", response={201: WaitlistOut, 400: ErrorOut})
def join_waitlist(request, slug: str, payload: WaitlistIn):
    company = _company(slug)
    service = get_object_or_404(Service, company_id=company.id, id=payload.service_id, is_active=True)
    try:
        entry = WaitlistService().join(
            company,
            service,
            payload.client_name,
            payload.client_phone,
            payload.desired_date,
            payload.time_range,
            payload.client_email,
        )
    except BookingError as exc:
        return 400, {"detail": str(exc)}
    return 201, entry


@panel.get("/appointments", response=list[AppointmentOut])
def panel_appointments(request, start: datetime, end: datetime):
    worker = Worker.objects.filter(user=request.auth, is_active=True).select_related("company").first()
    if worker is None:
        return []
    return Appointment.objects.filter(company_id=worker.company_id, start_at__gte=start, start_at__lt=end)


@webhooks.post("/mercadopago", response={200: dict, 401: ErrorOut})
def mercadopago_webhook(request):
    data_id = request.GET.get("data.id") or request.GET.get("id") or ""
    topic = request.GET.get("type") or request.GET.get("topic") or ""
    try:
        result = MercadoPagoService().handle_webhook(
            topic, data_id, request.headers.get("x-signature", ""), request.headers.get("x-request-id", "")
        )
    except MercadoPagoSignatureError as exc:
        return 401, {"detail": str(exc)}
    return 200, {"result": result}


@webhooks.post("/stripe", response={200: dict, 400: ErrorOut})
def stripe_webhook(request):
    try:
        result = PaymentService().handle_webhook(request.body, request.headers.get("Stripe-Signature", ""))
    except WebhookSignatureError as exc:
        return 400, {"detail": str(exc)}
    return 200, {"result": result}
