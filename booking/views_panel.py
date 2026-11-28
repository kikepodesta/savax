from datetime import datetime, time, timedelta
from functools import wraps
from zoneinfo import ZoneInfo

from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Count, Q
from django.http import Http404, HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from booking.forms import BaseRuleForm, ManualBookingForm, ScheduleExceptionForm, ServiceForm, SignupForm
from booking.models import Appointment, AppointmentStatus, BookingChannel, WaitlistEntry
from booking.services import BookingRequest, BookingService, PaymentService
from booking.services.exceptions import BookingError
from booking.utils import local_today, parse_date
from core.models import (
    BaseRule,
    Client,
    Company,
    CustomUser,
    PaymentProvider,
    Plan,
    PlanName,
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
            return HttpResponseForbidden("Tu usuario no está asociado a ningún negocio.")
        request.worker = worker
        request.company = worker.company
        timezone.activate(ZoneInfo(worker.company.timezone))
        return view(request, *args, **kwargs)

    return wrapper


def signup(request):
    form = SignupForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        with transaction.atomic():
            plan, _ = Plan.objects.get_or_create(name=PlanName.PROFESSIONAL)
            user = CustomUser.objects.create_user(email=d["email"], password=d["password"], first_name=d["owner_name"])
            company = Company.objects.create(
                business_name=d["business_name"], slug=d["slug"], vertical_type=d["vertical_type"], plan=plan
            )
            Worker.objects.create(company=company, user=user, name=d["owner_name"], role=WorkerRole.OWNER)
        login(request, user)
        messages.success(request, "Cuenta creada. Configura tus horarios y servicios.")
        return redirect("panel:schedule")
    return render(request, "panel/signup.html", {"form": form})


@company_required
def agenda(request):
    company = request.company
    tz = ZoneInfo(company.timezone)
    today = local_today(company.timezone)
    week_start = parse_date(request.GET.get("week"), today)
    week_start -= timedelta(days=week_start.weekday())
    start = datetime.combine(week_start, time.min, tzinfo=tz)
    end = start + timedelta(days=7)
    appts = (
        Appointment.objects.filter(company_id=company.id, start_at__gte=start, start_at__lt=end)
        .exclude(status__in=(AppointmentStatus.CANCELLED_COMPANY,), cancellation_reason__in=("HOLD_EXPIRED",))
        .select_related("client", "service", "worker")
    )
    days = []
    for i in range(7):
        d = week_start + timedelta(days=i)
        days.append({"date": d, "appointments": [a for a in appts if a.start_at.astimezone(tz).date() == d]})
    return render(
        request,
        "panel/agenda.html",
        {
            "days": days,
            "week_start": week_start,
            "prev_week": week_start - timedelta(days=7),
            "next_week": week_start + timedelta(days=7),
            "today": today,
        },
    )


@company_required
def appointment_new(request):
    company = request.company
    form = ManualBookingForm(request.POST or None, company=company)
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
            messages.success(request, "Cita creada.")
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
            "manage_path": reverse("public:manage", args=[appt.cancellation_token]),
        },
    )


@company_required
@require_POST
def appointment_action(request, pk, action):
    appt = get_object_or_404(Appointment, company_id=request.company.id, id=pk)
    svc = BookingService()
    handlers = {
        "complete": (svc.mark_completed, "Cita completada."),
        "no_show": (svc.mark_no_show, "Marcada como no-show."),
        "cancel": (lambda a: svc.cancel(a, by_client=False), "Cita cancelada y cliente notificado."),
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
        messages.success(request, "Servicio guardado.")
        return redirect("panel:services")
    return render(request, "panel/service_form.html", {"form": form, "instance": instance})


@company_required
@require_POST
def service_delete(request, pk):
    service = get_object_or_404(Service, company_id=request.company.id, id=pk)
    if service.appointments.exists():
        service.is_active = False
        service.save(update_fields=["is_active"])
        messages.info(request, "El servicio tiene citas: se ha desactivado en lugar de eliminarse.")
    else:
        service.delete()
        messages.success(request, "Servicio eliminado.")
    return redirect("panel:services")


@company_required
def schedule(request):
    form = BaseRuleForm(request.POST or None, company=request.company)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Horario añadido.")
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
        messages.success(request, "Excepción añadida.")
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
    provider = PaymentProvider.objects.filter(company_id=request.company.id).first()
    return render(request, "panel/payments.html", {"provider": provider})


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
def payments_refresh(request):
    try:
        PaymentService().refresh_account_status(request.company)
    except BookingError as exc:
        messages.error(request, str(exc))
    return redirect("panel:payments")
