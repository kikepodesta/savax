from datetime import datetime, time, timedelta
from functools import wraps
from zoneinfo import ZoneInfo

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login, update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import PasswordChangeForm
from django.db import transaction
from django.db.models import Count, Max, Min, Q
from django.http import Http404, HttpResponseForbidden, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from booking.forms import (
    AccountForm,
    BaseRuleForm,
    CompanyProfileForm,
    ManualBookingForm,
    ScheduleExceptionForm,
    ServiceForm,
    SignupForm,
)
from booking.models import Appointment, AppointmentStatus, BookingChannel, ConsentRecord, WaitlistEntry
from booking.services import BookingRequest, BookingService, PaymentService
from booking.services.exceptions import BookingError
from booking.services.mercadopago import MercadoPagoService
from booking.utils import local_today
from core.middleware import activate_company_language
from core.models import (
    BaseRule,
    Client,
    Company,
    CustomUser,
    MessageKey,
    PaymentProvider,
    Plan,
    PlanName,
    ProviderType,
    ScheduleException,
    Service,
    Worker,
    WorkerRole,
)


def company_required(view):
    """Resolve the tenant from the logged-in user's Worker; every query below filters by it."""

    @login_required
    @wraps(view)
    def wrapper(request, *args, **kwargs):
        worker = Worker.objects.select_related("company").filter(user=request.user, is_active=True).first()
        if worker is None:
            return HttpResponseForbidden(_("Tu usuario no está asociado a ningún negocio."))
        request.worker = worker
        request.company = worker.company
        timezone.activate(ZoneInfo(worker.company.timezone))
        activate_company_language(request, worker.company)
        return view(request, *args, **kwargs)

    return wrapper


def send_account_email(key, user, company, path, to=None, **extra):
    from django.utils import translation

    from booking.services.messaging import queue_email

    transaction.on_commit(
        lambda: queue_email(
            key,
            to or user.email,
            country=company.country if company else "",
            language=translation.get_language() or "",
            context={
                "user_name": user.first_name or user.email,
                "business_name": company.business_name if company else "",
                "booking_url": settings.SITE_URL + reverse("public:company", args=[company.slug]) if company else "",
                "action_url": settings.SITE_URL + path,
                **extra,
            },
            company_id=company.id if company else None,
        )
    )


def signup(request):
    form = SignupForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        with transaction.atomic():
            plan, _created = Plan.objects.get_or_create(name=PlanName.PROFESSIONAL)
            user = CustomUser.objects.create_user(email=d["email"], password=d["password"], first_name=d["owner_name"])
            company = Company.objects.create(
                business_name=d["business_name"],
                slug=d["slug"],
                vertical_type=d["vertical_type"],
                country=d["country"],
                timezone=d["timezone"],
                plan=plan,
            )
            Worker.objects.create(company=company, user=user, name=d["owner_name"], role=WorkerRole.OWNER)
        login(request, user)
        send_account_email(MessageKey.WELCOME, user, company, reverse("panel:agenda"))
        messages.success(request, _("Cuenta creada. Configura tus horarios y servicios."))
        return redirect("panel:schedule")
    return render(request, "panel/signup.html", {"form": form})


@company_required
def agenda(request):
    company = request.company
    workers = list(Worker.objects.filter(company_id=company.id, is_active=True).order_by("name"))
    rules = BaseRule.objects.filter(company_id=company.id)
    bounds = rules.aggregate(first=Min("start_time"), last=Max("end_time"))
    slot_min = (bounds["first"] or time(8)).replace(minute=0)
    slot_max = bounds["last"] or time(21)
    if slot_max.minute:
        slot_max = time(min(slot_max.hour + 1, 23), 59) if slot_max.hour >= 23 else time(slot_max.hour + 1)
    calendar_config = {
        "eventsUrl": reverse("panel:agenda_events"),
        "newUrl": reverse("panel:appointment_new"),
        "timeZone": company.timezone,
        "slotMinTime": slot_min.strftime("%H:%M"),
        "slotMaxTime": "24:00" if slot_max == time(23, 59) else slot_max.strftime("%H:%M"),
        "resources": [{"id": str(w.id), "title": w.name} for w in workers],
    }
    return render(request, "panel/agenda.html", {"calendar_config": calendar_config})


EVENT_COLORS = {
    AppointmentStatus.CONFIRMED: "#0f5ca1",
    AppointmentStatus.IN_PROGRESS: "#2a8fbe",
    AppointmentStatus.HOLD: "#e0a100",
    AppointmentStatus.PENDING_PAYMENT: "#e0a100",
    AppointmentStatus.COMPLETED: "#0f7a4f",
    AppointmentStatus.NO_SHOW: "#c0362c",
}


def _parse_calendar_dt(value: str | None, tz: ZoneInfo) -> datetime | None:
    try:
        parsed = datetime.fromisoformat((value or "").replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=tz)


@company_required
def agenda_events(request):
    company = request.company
    tz = ZoneInfo(company.timezone)
    start = _parse_calendar_dt(request.GET.get("start"), tz)
    end = _parse_calendar_dt(request.GET.get("end"), tz)
    if start is None or end is None or end <= start or end - start > timedelta(days=62):
        return JsonResponse({"detail": _("Rango no válido")}, status=400)
    appts = (
        Appointment.objects.filter(company_id=company.id, start_at__lt=end, end_at__gt=start)
        .exclude(status__in=(AppointmentStatus.CANCELLED_CLIENT, AppointmentStatus.CANCELLED_COMPANY))
        .exclude(status=AppointmentStatus.HOLD, hold_expires_at__lte=timezone.now())
        .select_related("client", "service")
    )
    events = [
        {
            "id": str(a.id),
            "title": f"{a.client.full_name} · {a.service.name}",
            "start": a.start_at.isoformat(),
            "end": a.end_at.isoformat(),
            "resourceIds": [str(a.worker_id)] if a.worker_id else [],
            "color": EVENT_COLORS.get(a.status, "#0f5ca1"),
            "extendedProps": {
                "url": reverse("panel:appointment_detail", args=[a.id]),
                "status": a.get_status_display(),
            },
        }
        for a in appts
    ]
    blocked = ScheduleException.objects.filter(
        company_id=company.id,
        worker__isnull=True,
        is_blocked=True,
        date__gte=start.astimezone(tz).date(),
        date__lte=end.astimezone(tz).date(),
    )
    events += [
        {
            "start": e.date.isoformat(),
            "end": (e.date + timedelta(days=1)).isoformat(),
            "allDay": True,
            "display": "background",
            "color": "#fdecea",
            "title": "Cerrado",
        }
        for e in blocked
    ]
    return JsonResponse(events, safe=False)


@company_required
def integrate(request):
    company = request.company
    site = settings.SITE_URL.rstrip("/")
    return render(
        request,
        "panel/integrate.html",
        {
            "booking_url": site + reverse("public:company", args=[company.slug]),
            "widget_js_url": site + reverse("widget_js"),
            "company": company,
        },
    )


@company_required
def appointment_new(request):
    company = request.company
    initial = {"start_at": request.GET.get("start", "")[:16], "worker": request.GET.get("worker")}
    form = ManualBookingForm(request.POST or None, company=company, initial=initial)
    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        try:
            result = BookingService().create(
                BookingRequest(
                    company=company,
                    service=d["service"],
                    start_at=d["start_at"],
                    worker_id=d["worker"].id if d["worker"] else None,
                    client_name=d["client_name"],
                    client_phone=d["client_phone"],
                    client_email=d["client_email"] or None,
                    modality=d["service"].allowed_modalities[0],
                    booking_channel=BookingChannel.APP_MANUAL,
                    collect_payment_online=d["collect_payment_online"],
                )
            )
        except BookingError as exc:
            form.add_error(None, str(exc))
        else:
            messages.success(request, _("Cita creada."))
            return redirect("panel:appointment_detail", pk=result.appointment.id)
    return render(request, "panel/appointment_new.html", {"form": form})


@company_required
def appointment_detail(request, pk):
    appt = get_object_or_404(
        Appointment.objects.select_related("client", "service", "worker"), company_id=request.company.id, id=pk
    )
    return render(
        request,
        "panel/appointment_detail.html",
        {
            "appt": appt,
            "transactions": appt.transactions.all(),
            "consents": ConsentRecord.objects.filter(company_id=request.company.id, appointment=appt).select_related(
                "document"
            ),
            "manage_path": reverse("public:manage", args=[appt.cancellation_token]),
        },
    )


@company_required
@require_POST
def appointment_action(request, pk, action):
    appt = get_object_or_404(Appointment, company_id=request.company.id, id=pk)
    svc = BookingService()
    handlers = {
        "complete": (svc.mark_completed, _("Cita completada.")),
        "no_show": (svc.mark_no_show, _("Marcada como no-show.")),
        "cancel": (lambda a: svc.cancel(a, by_client=False), _("Cita cancelada y cliente notificado.")),
    }
    if action not in handlers:
        raise Http404
    fn, msg = handlers[action]
    try:
        fn(appt)
        messages.success(request, msg)
    except BookingError as exc:
        messages.error(request, str(exc))
    return redirect("panel:appointment_detail", pk=pk)


@company_required
def services(request):
    items = Service.objects.filter(company_id=request.company.id)
    return render(request, "panel/services.html", {"services": items})


@company_required
def service_edit(request, pk=None):
    instance = get_object_or_404(Service, company_id=request.company.id, id=pk) if pk else None
    form = ServiceForm(request.POST or None, instance=instance, company=request.company)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, _("Servicio guardado."))
        return redirect("panel:services")
    return render(request, "panel/service_form.html", {"form": form, "instance": instance})


@company_required
@require_POST
def service_delete(request, pk):
    service = get_object_or_404(Service, company_id=request.company.id, id=pk)
    if service.appointments.exists():
        service.is_active = False
        service.save(update_fields=["is_active"])
        messages.info(request, _("El servicio tiene citas: se ha desactivado en lugar de eliminarse."))
    else:
        service.delete()
        messages.success(request, _("Servicio eliminado."))
    return redirect("panel:services")


@company_required
def schedule(request):
    form = BaseRuleForm(request.POST or None, company=request.company)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, _("Horario añadido."))
        return redirect("panel:schedule")
    rules = BaseRule.objects.filter(company_id=request.company.id).select_related("worker")
    return render(request, "panel/schedule.html", {"form": form, "rules": rules})


@company_required
@require_POST
def base_rule_delete(request, pk):
    get_object_or_404(BaseRule, company_id=request.company.id, id=pk).delete()
    return redirect("panel:schedule")


@company_required
def exceptions(request):
    form = ScheduleExceptionForm(request.POST or None, company=request.company)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, _("Excepción añadida."))
        return redirect("panel:exceptions")
    items = ScheduleException.objects.filter(
        company_id=request.company.id, date__gte=local_today(request.company.timezone)
    ).select_related("worker")
    return render(request, "panel/exceptions.html", {"form": form, "items": items})


@company_required
@require_POST
def exception_delete(request, pk):
    get_object_or_404(ScheduleException, company_id=request.company.id, id=pk).delete()
    return redirect("panel:exceptions")


@company_required
def clients(request):
    q = request.GET.get("q", "").strip()
    items = Client.objects.filter(company_id=request.company.id).annotate(n_appts=Count("appointments"))
    if q:
        items = items.filter(Q(full_name__icontains=q) | Q(phone_e164__icontains=q) | Q(email__icontains=q))
    return render(request, "panel/clients.html", {"clients": items[:200], "q": q})


@company_required
def client_detail(request, pk):
    client = get_object_or_404(Client, company_id=request.company.id, id=pk)
    appts = client.appointments.filter(company_id=request.company.id).select_related("service").order_by("-start_at")
    return render(request, "panel/client_detail.html", {"client": client, "appointments": appts})


@company_required
def waitlist(request):
    entries = WaitlistEntry.objects.filter(
        company_id=request.company.id, desired_date__gte=local_today(request.company.timezone)
    ).select_related("client", "service")
    return render(request, "panel/waitlist.html", {"entries": entries})


@company_required
def payments(request):
    providers = PaymentProvider.objects.filter(company_id=request.company.id)
    return render(
        request,
        "panel/payments.html",
        {
            "provider": providers.filter(provider_type=ProviderType.STRIPE_CONNECT).first(),
            "mp_provider": providers.filter(provider_type=ProviderType.MERCADO_PAGO).first(),
        },
    )


@company_required
@require_POST
def payments_onboard(request):
    try:
        url = PaymentService().start_onboarding(
            request.company,
            request.user.email,
            refresh_url=request.build_absolute_uri(reverse("panel:payments")),
            return_url=request.build_absolute_uri(reverse("panel:payments_refresh")),
        )
    except BookingError as exc:
        messages.error(request, str(exc))
        return redirect("panel:payments")
    return redirect(url)


@company_required
@require_POST
def mercadopago_connect(request):
    try:
        url = MercadoPagoService().authorization_url(request.company)
    except BookingError as exc:
        messages.error(request, str(exc))
        return redirect("panel:payments")
    return redirect(url)


@company_required
def mercadopago_callback(request):
    code, state = request.GET.get("code"), request.GET.get("state", "")
    if not code:
        messages.error(request, _("No se completó la autorización de Mercado Pago."))
        return redirect("panel:payments")
    try:
        MercadoPagoService().complete_onboarding(request.company, code, state)
    except BookingError as exc:
        messages.error(request, str(exc))
    else:
        messages.success(request, _("Cuenta de Mercado Pago conectada."))
    return redirect("panel:payments")


@company_required
def payments_refresh(request):
    try:
        PaymentService().refresh_account_status(request.company)
    except BookingError as exc:
        messages.error(request, str(exc))
    return redirect("panel:payments")


@company_required
def company_profile(request):
    form = CompanyProfileForm(request.POST or None, request.FILES or None, instance=request.company)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, _("Datos de la empresa guardados."))
        return redirect("panel:company_profile")
    return render(request, "panel/company_profile.html", {"form": form, "section": "company"})


@company_required
def account(request):
    action = request.POST.get("action") if request.method == "POST" else None
    profile_form = AccountForm(request.POST if action == "profile" else None, instance=request.user)
    password_form = PasswordChangeForm(request.user, request.POST if action == "password" else None)
    if action == "profile" and profile_form.is_valid():
        email_changed, old_email = profile_form.email_changed, profile_form.old_email
        user = profile_form.save()
        if email_changed:
            from django.utils.formats import date_format

            send_account_email(
                MessageKey.EMAIL_CHANGED,
                user,
                request.company,
                reverse("panel:account"),
                to=old_email,
                new_email=user.email,
                changed_at=date_format(timezone.localtime(), "DATETIME_FORMAT"),
            )
        messages.success(request, _("Tus datos se han actualizado."))
        return redirect("panel:account")
    if action == "password" and password_form.is_valid():
        user = password_form.save()
        update_session_auth_hash(request, user)
        notify_password_changed(user, request.company)
        messages.success(request, _("Contraseña actualizada."))
        return redirect("panel:account")
    return render(
        request,
        "panel/account.html",
        {"profile_form": profile_form, "password_form": password_form, "section": "account"},
    )


def notify_password_changed(user, company):
    from django.utils.formats import date_format

    changed_at = date_format(timezone.localtime(), "DATETIME_FORMAT")
    send_account_email(
        MessageKey.PASSWORD_CHANGED, user, company, reverse("panel:password_reset"), changed_at=changed_at
    )
