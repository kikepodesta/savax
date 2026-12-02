from datetime import datetime, timedelta

from django.conf import settings
from django.contrib import messages
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone, translation
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from booking.branding import remember_return
from booking.forms import BookingForm, CheckoutForm, HoldConsentForm, WaitlistForm
from booking.models import Appointment, AppointmentStatus, BookingChannel, WaitlistEntry, WaitlistStatus
from booking.services import AvailabilityEngine, BookingRequest, BookingService, PaymentService, WaitlistService
from booking.services.exceptions import BookingError
from booking.services.legal import (
    current_documents,
    evidence_from_request,
    has_consents,
    record_consents_once,
    resolve_document,
)
from booking.services.mercadopago import MercadoPagoService
from booking.services.payments import get_active_provider
from booking.services.vertical_rules import SPIRITUAL_DISCLAIMER, amount_due, requires_disclaimer
from booking.utils import client_ip, date_strip, local_today, parse_date
from core.middleware import activate_company_language
from core.models import Company, LegalDocument, LegalDocumentKind, PaymentPolicy, ProviderType, Service, Worker


def home(request):
    return render(request, "public/home.html")


def _company(request, slug, entry=False):
    company = get_object_or_404(Company, slug=slug)
    activate_company_language(request, company)
    remember_return(request, company, entry=entry)
    return company


def _appointment(request, token):
    appt = get_object_or_404(
        Appointment.objects.select_related("company", "service", "client", "worker"), cancellation_token=token
    )
    activate_company_language(request, appt.company)
    return appt


def legal(request, kind):
    from core.countries import COUNTRIES

    kind = kind.upper()
    if kind not in LegalDocumentKind.values:
        raise Http404
    country = request.GET.get("country", "").upper()
    country = country if country in COUNTRIES else ""
    if country and not request.COOKIES.get(settings.LANGUAGE_COOKIE_NAME):
        translation.activate(COUNTRIES[country].language)
        request.LANGUAGE_CODE = translation.get_language()
    doc = resolve_document(kind, country, translation.get_language())
    if doc is None:
        raise Http404
    return render(request, "public/legal.html", {"doc": doc, "country": country})


def legal_document(request, pk):
    """Exact document by id (any version, also retired ones): what a consent record points to."""
    doc = get_object_or_404(LegalDocument, pk=pk)
    return render(request, "public/legal.html", {"doc": doc, "country": doc.country, "exact": True})


def company_home(request, slug):
    company = _company(request, slug, entry=True)
    services = Service.objects.filter(company_id=company.id, is_active=True)
    return render(request, "public/company.html", {"company": company, "services": services})


def service_slots(request, slug, service_id):
    company = _company(request, slug)
    service = get_object_or_404(Service, company_id=company.id, id=service_id, is_active=True)
    today = local_today(company.timezone)
    target = max(parse_date(request.GET.get("date"), today), today)
    workers = Worker.objects.filter(company_id=company.id, is_active=True)
    worker = workers.filter(id=request.GET.get("worker")).first() if request.GET.get("worker") else None
    slots = AvailabilityEngine(company).get_slots(service, target, worker=worker)
    return render(
        request,
        "public/slots.html",
        {
            "company": company,
            "service": service,
            "target": target,
            "days": date_strip(today),
            "slots": slots,
            "workers": workers,
            "worker": worker,
            "prev_day": target - timedelta(days=1) if target > today else None,
            "next_day": target + timedelta(days=1),
        },
    )


def book(request, slug, service_id):
    company = _company(request, slug)
    service = get_object_or_404(Service, company_id=company.id, id=service_id, is_active=True)
    try:
        start_at = datetime.fromisoformat(request.GET.get("start", ""))
    except ValueError as exc:
        raise Http404 from exc
    if timezone.is_naive(start_at):
        raise Http404
    worker_id = request.GET.get("worker") or None
    documents = current_documents(company.country, translation.get_language())
    form = BookingForm(request.POST or None, service=service, documents=documents)
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        try:
            result = BookingService().create(
                BookingRequest(
                    company=company,
                    service=service,
                    start_at=start_at,
                    worker_id=worker_id,
                    client_name=data["client_name"],
                    client_phone=data["client_phone"],
                    client_email=data["client_email"] or None,
                    modality=data["modality"],
                    client_notes=data["client_notes"],
                    gdpr_consent=data["gdpr_consent"],
                    booking_channel=BookingChannel.WEB_WIDGET,
                    consent=evidence_from_request(request, documents, form.fields["gdpr_consent"].label),
                )
            )
        except BookingError as exc:
            form.add_error(None, str(exc))
        else:
            appt = result.appointment
            if result.payment_required:
                return redirect("public:pay", token=appt.cancellation_token)
            messages.success(request, _("¡Reserva confirmada!"))
            return redirect("public:manage", token=appt.cancellation_token)
    return render(
        request,
        "public/book.html",
        {"company": company, "service": service, "start_at": start_at, "form": form, "worker_id": worker_id},
    )


def waitlist(request, slug):
    company = _company(request, slug)
    service = get_object_or_404(Service, company_id=company.id, id=request.GET.get("service"), is_active=True)
    initial = {"desired_date": parse_date(request.GET.get("date"), local_today(company.timezone))}
    form = WaitlistForm(request.POST or None, initial=initial)
    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        try:
            WaitlistService().join(
                company,
                service,
                d["client_name"],
                d["client_phone"],
                d["desired_date"],
                d["time_range"],
                d["client_email"] or None,
            )
        except BookingError as exc:
            form.add_error(None, str(exc))
        else:
            return render(request, "public/waitlist_done.html", {"company": company, "service": service})
    return render(request, "public/waitlist.html", {"company": company, "service": service, "form": form})


def manage(request, token):
    appt = _appointment(request, token)
    svc = BookingService()
    active = appt.status in (AppointmentStatus.CONFIRMED, AppointmentStatus.HOLD)
    hold_alive = appt.status == AppointmentStatus.HOLD and appt.hold_expires_at > timezone.now()
    waitlist_entry = WaitlistEntry.objects.filter(hold_appointment=appt, status=WaitlistStatus.NOTIFIED).first()
    needs_payment = hold_alive and appt.payment_policy != PaymentPolicy.FREE
    consent_form = None
    if hold_alive and not needs_payment and not has_consents(appt):
        consent_form = _hold_consent_form(None, appt)
    return render(
        request,
        "public/manage.html",
        {
            "appt": appt,
            "company": appt.company,
            "hold_alive": hold_alive,
            "waitlist_entry": waitlist_entry,
            "can_cancel": active and appt.start_at > timezone.now(),
            "within_window": svc.is_within_cancel_window(appt),
            "can_reschedule": appt.status == AppointmentStatus.CONFIRMED and svc.is_within_cancel_window(appt),
            "needs_payment": needs_payment,
            "consent_form": consent_form,
            "transactions": appt.transactions.all(),
        },
    )


def cancel(request, token):
    appt = _appointment(request, token)
    within = BookingService().is_within_cancel_window(appt)
    if request.method == "POST":
        try:
            BookingService().cancel(appt, by_client=True)
        except BookingError as exc:
            messages.error(request, str(exc))
        else:
            messages.success(request, _("Tu cita ha sido cancelada."))
        return redirect("public:manage", token=token)
    return render(request, "public/cancel.html", {"appt": appt, "company": appt.company, "within_window": within})


def reschedule(request, token):
    appt = _appointment(request, token)
    company = appt.company
    if request.method == "POST":
        try:
            new_start = datetime.fromisoformat(request.POST.get("start", ""))
            BookingService().reschedule(appt, new_start, by_client=True)
        except (ValueError, BookingError) as exc:
            messages.error(request, str(exc) or _("Horario no válido"))
            return redirect("public:reschedule", token=token)
        messages.success(request, _("Tu cita se ha cambiado correctamente."))
        return redirect("public:manage", token=token)
    today = local_today(company.timezone)
    target = max(parse_date(request.GET.get("date"), today), today)
    slots = AvailabilityEngine(company).get_slots(appt.service, target, worker=appt.worker, policy=appt.payment_policy)
    return render(
        request,
        "public/reschedule.html",
        {"appt": appt, "company": company, "target": target, "days": date_strip(today), "slots": slots},
    )


def _hold_consent_form(data, appt):
    documents = current_documents(appt.company.country, translation.get_language())
    return HoldConsentForm(data, company=appt.company, documents=documents)


@require_POST
def confirm_hold(request, token):
    appt = _appointment(request, token)
    if appt.status == AppointmentStatus.HOLD and not has_consents(appt):
        form = _hold_consent_form(request.POST, appt)
        if not form.is_valid():
            messages.error(request, " ".join(form.non_field_errors()) or _("Debes aceptar las condiciones."))
            return redirect("public:manage", token=token)
        record_consents_once(appt, evidence_from_request(request, form.documents, form.fields["gdpr_consent"].label))
    try:
        BookingService().confirm_free_hold(appt)
    except BookingError as exc:
        messages.error(request, str(exc))
    else:
        messages.success(request, _("¡Reserva confirmada!"))
    return redirect("public:manage", token=token)


def pay(request, token):
    appt = _appointment(request, token)
    company = appt.company
    if appt.status != AppointmentStatus.HOLD or appt.hold_expires_at <= timezone.now():
        return redirect("public:manage", token=token)
    disclaimer = requires_disclaimer(company)
    needs_consent = not has_consents(appt)
    form = CheckoutForm(
        request.POST or None,
        require_disclaimer=disclaimer,
        disclaimer_text=SPIRITUAL_DISCLAIMER,
        waiver_text=company.country_config.cancellation_waiver,
        consent_company=company if needs_consent else None,
        consent_documents=current_documents(company.country, translation.get_language()) if needs_consent else None,
    )
    checkout = None
    provider = get_active_provider(company)
    if request.method == "POST" and form.is_valid():
        if needs_consent:
            record_consents_once(
                appt, evidence_from_request(request, form.documents, form.fields["gdpr_consent"].label)
            )
        try:
            if provider is not None and provider.provider_type == ProviderType.MERCADO_PAGO:
                mp_checkout = MercadoPagoService().create_checkout(
                    appt,
                    provider,
                    waiver_accepted=form.cleaned_data["waiver"],
                    ip_address=client_ip(request),
                    disclaimer_accepted=form.cleaned_data.get("disclaimer", False),
                )
                if not mp_checkout.simulated:
                    return redirect(mp_checkout.init_point)
                checkout = mp_checkout
            else:
                checkout = PaymentService().create_checkout(
                    appt,
                    waiver_accepted=form.cleaned_data["waiver"],
                    ip_address=client_ip(request),
                    disclaimer_accepted=form.cleaned_data.get("disclaimer", False),
                )
        except BookingError as exc:
            form.add_error(None, str(exc))
    return render(
        request,
        "public/pay.html",
        {
            "appt": appt,
            "company": company,
            "form": form,
            "checkout": checkout,
            "amount": amount_due(appt.payment_policy, appt.price_snapshot, appt.service.deposit_amount),
            "disclaimer": disclaimer,
            "disclaimer_text": SPIRITUAL_DISCLAIMER,
            "stripe_publishable_key": settings.STRIPE_PUBLISHABLE_KEY,
            "payments_enabled": provider is not None,
            "return_url": request.build_absolute_uri(f"/b/{token}/?paid=1"),
        },
    )


@require_POST
def pay_simulate(request, token):
    appt = _appointment(request, token)
    tx = appt.transactions.filter(payment_provider__provider_type=ProviderType.MERCADO_PAGO).first()
    if tx is not None and settings.MERCADOPAGO_DEV_SIMULATION:
        MercadoPagoService().simulate_success(tx)
    elif tx is None and settings.STRIPE_DEV_SIMULATION:
        PaymentService().simulate_success(appt)
    else:
        raise Http404
    return redirect("public:manage", token=token)
