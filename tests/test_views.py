import pytest
from django.urls import reverse

from booking.models import Appointment, AppointmentStatus, Transaction
from core.models import CustomUser, PaymentPolicy, Service, Worker, WorkerRole

from .conftest import at, make_service

pytestmark = pytest.mark.django_db


def test_public_widget_booking_flow(client, company, worker, free_service, target_day):
    assert client.get(reverse("public:company", args=[company.slug])).status_code == 200
    r = client.get(reverse("public:slots", args=[company.slug, free_service.id]), {"date": target_day.isoformat()})
    assert r.status_code == 200 and b"10:00" in r.content
    url = reverse("public:book", args=[company.slug, free_service.id]) + f"?start={at(target_day, 10).isoformat()}"
    r = client.post(
        url.replace("+", "%2B"),
        {
            "client_name": "Lucía",
            "client_phone": "611111111",
            "modality": "IN_PERSON",
            "gdpr_consent": "on",
        },
    )
    appt = Appointment.objects.get()
    assert r.status_code == 302 and r["Location"] == reverse("public:manage", args=[appt.cancellation_token])
    assert appt.status == AppointmentStatus.CONFIRMED and appt.client.gdpr_consent_at
    assert client.get(r["Location"]).status_code == 200
    r = client.post(reverse("public:cancel", args=[appt.cancellation_token]))
    appt.refresh_from_db()
    assert appt.status == AppointmentStatus.CANCELLED_CLIENT


def test_public_paid_checkout_with_waiver(client, company, worker, provider, target_day):
    service = make_service(company, PaymentPolicy.FULL_PREPAY)
    url = reverse("public:book", args=[company.slug, service.id]) + f"?start={at(target_day, 10).isoformat()}"
    r = client.post(
        url.replace("+", "%2B"),
        {
            "client_name": "Lucía",
            "client_phone": "611111111",
            "modality": "IN_PERSON",
            "gdpr_consent": "on",
        },
    )
    appt = Appointment.objects.get()
    assert r["Location"] == reverse("public:pay", args=[appt.cancellation_token])
    pay = reverse("public:pay", args=[appt.cancellation_token])
    assert b"waiver" in client.post(pay, {}).content  # form re-rendered with error
    assert not Transaction.objects.exists()
    r = client.post(pay, {"waiver": "on"}, REMOTE_ADDR="9.9.9.9")
    assert r.status_code == 200 and b"Simular pago" in r.content
    tx = Transaction.objects.get()
    assert str(tx.waiver_ip_address) == "9.9.9.9"
    client.post(reverse("public:pay_simulate", args=[appt.cancellation_token]))
    appt.refresh_from_db()
    assert appt.status == AppointmentStatus.CONFIRMED


def test_panel_requires_login_and_is_tenant_scoped(client, plan, company, worker, free_service):
    from .conftest import make_company

    r = client.get(reverse("panel:agenda"))
    assert r.status_code == 302
    user = CustomUser.objects.create_user(email="o@x.es", password="pw-12345678")
    Worker.objects.filter(id=worker.id).update(user=user)
    other = make_company(plan, slug="otro")
    foreign = make_service(other)
    client.force_login(user)
    for name in ("agenda", "services", "schedule", "exceptions", "clients", "waitlist", "payments", "appointment_new"):
        assert client.get(reverse(f"panel:{name}")).status_code == 200, name
    assert client.get(reverse("panel:service_edit", args=[foreign.id])).status_code == 404
    r = client.post(
        reverse("panel:service_new"),
        {
            "name": "Reiki",
            "duration_mins": 50,
            "buffer_mins": 10,
            "price_amount": "45.50",
            "currency": "EUR",
            "payment_policy": "FREE",
            "deposit_amount": "0",
            "cancel_window_hrs": 24,
            "allowed_modalities": ["IN_PERSON"],
            "is_active": "on",
        },
    )
    assert r.status_code == 302
    assert Service.objects.get(name="Reiki", company=company).price_amount == 4550


def test_panel_stripe_onboarding_simulated(client, company, worker):
    user = CustomUser.objects.create_user(email="o@x.es", password="pw-12345678")
    Worker.objects.filter(id=worker.id).update(user=user, role=WorkerRole.OWNER)
    client.force_login(user)
    r = client.post(reverse("panel:payments_onboard"))
    assert r.status_code == 302
    client.get(reverse("panel:payments_refresh"))
    assert company.payment_providers.get().charges_enabled


def test_signup_creates_tenant(client):
    r = client.post(
        reverse("panel:signup"),
        {
            "business_name": "Estudio Uñas",
            "slug": "unas",
            "vertical_type": "BEAUTY",
            "country": "MX",
            "timezone": "America/Cancun",
            "owner_name": "Eva",
            "email": "eva@x.es",
            "password": "supersecret1",
        },
    )
    assert r.status_code == 302
    company = Worker.objects.get(user__email="eva@x.es").company
    assert (company.slug, company.country, company.timezone, company.currency) == (
        "unas",
        "MX",
        "America/Cancun",
        "MXN",
    )


def test_api_availability_and_booking(client, company, worker, free_service, target_day):
    r = client.get(f"/api/public/{company.slug}/availability", {"service_id": free_service.id, "date": target_day})
    assert r.status_code == 200 and r.json()
    payload = {
        "service_id": str(free_service.id),
        "start_at": at(target_day, 10).isoformat(),
        "client_name": "Ana",
        "client_phone": "+34611111111",
        "gdpr_consent": True,
    }
    r = client.post(f"/api/public/{company.slug}/bookings", payload, content_type="application/json")
    assert r.status_code == 201, r.content
    r = client.post(
        f"/api/public/{company.slug}/bookings",
        payload | {"client_phone": "+34622222222"},
        content_type="application/json",
    )
    assert r.status_code == 409


def test_stripe_webhook_rejects_bad_signature(client, settings):
    settings.STRIPE_WEBHOOK_SECRET = "whsec_test"
    r = client.post("/api/webhooks/stripe", b"{}", content_type="application/json", HTTP_STRIPE_SIGNATURE="t=1,v1=bad")
    assert r.status_code == 400


def test_public_booking_with_explicit_worker_query_param(client, company, worker, free_service, target_day):
    start = at(target_day, 10).isoformat().replace("+", "%2B")
    url = reverse("public:book", args=[company.slug, free_service.id]) + f"?start={start}&worker={worker.id}"
    r = client.post(
        url,
        {
            "client_name": "Lucía",
            "client_phone": "611111111",
            "modality": "IN_PERSON",
            "gdpr_consent": "on",
        },
    )
    assert r.status_code == 302
    assert Appointment.objects.get().worker_id == worker.id
    r = client.post(
        url.replace(str(worker.id), "not-a-uuid"),
        {
            "client_name": "Ana",
            "client_phone": "622222222",
            "modality": "IN_PERSON",
            "gdpr_consent": "on",
        },
    )
    assert r.status_code == 200 and Appointment.objects.count() == 1
