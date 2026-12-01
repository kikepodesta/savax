from datetime import timedelta

import pytest
from django.urls import reverse
from django.utils import timezone

from booking.services import BookingRequest, BookingService
from booking.services.exceptions import PaymentProviderError
from booking.services.payments import PaymentService
from core.countries import format_money
from core.models import Country, CustomUser, Worker, WorkerRole

from .conftest import at, make_company, make_service


@pytest.fixture
def owner_client(client, worker):
    user = CustomUser.objects.create_user(email="o@x.es", password="pw-12345678")
    Worker.objects.filter(id=worker.id).update(user=user, role=WorkerRole.OWNER)
    client.force_login(user)
    return client


def test_management_lives_under_gestion_and_panel_redirects(client):
    assert reverse("panel:agenda") == "/gestion/"
    r = client.get("/panel/services/?x=1")
    assert r.status_code == 301 and r["Location"] == "/gestion/services/?x=1"


def test_agenda_events_feed_is_tenant_scoped(owner_client, plan, company, worker, free_service, target_day):
    appt = (
        BookingService()
        .create(
            BookingRequest(
                company=company,
                service=free_service,
                start_at=at(target_day, 10),
                client_name="Ana",
                client_phone="600111222",
            )
        )
        .appointment
    )
    other = make_company(plan, slug="otro")
    other_worker = Worker.objects.create(company=other, name="X")
    BookingService().create(
        BookingRequest(
            company=other,
            service=make_service(other),
            start_at=at(target_day, 10),
            worker_id=other_worker.id,
            client_name="Eve",
            client_phone="600999888",
        )
    )
    start = target_day.isoformat() + "T00:00:00"
    end = (target_day + timedelta(days=1)).isoformat() + "T00:00:00"
    r = owner_client.get(reverse("panel:agenda_events"), {"start": start, "end": end})
    assert r.status_code == 200
    events = [e for e in r.json() if "id" in e]
    assert [e["id"] for e in events] == [str(appt.id)]
    assert events[0]["resourceIds"] == [str(worker.id)]
    assert events[0]["extendedProps"]["url"] == reverse("panel:appointment_detail", args=[appt.id])
    assert owner_client.get(reverse("panel:agenda_events"), {"start": "x", "end": end}).status_code == 400


def test_agenda_and_new_appointment_prefill(owner_client, worker):
    assert owner_client.get(reverse("panel:agenda")).status_code == 200
    r = owner_client.get(reverse("panel:appointment_new"), {"start": "2030-01-02T10:30", "worker": str(worker.id)})
    assert 'value="2030-01-02T10:30"' in r.content.decode()


def test_integration_guide_shows_booking_link_and_snippets(owner_client, company, settings):
    settings.SITE_URL = "https://savax.app"
    body = owner_client.get(reverse("panel:integrate")).content.decode()
    assert f"https://savax.app/{company.slug}/" in body
    assert "https://savax.app/static/js/savax-widget.js" in body
    assert "Instagram" in body and "Facebook" in body


def test_landing_is_marketing_page(client):
    body = client.get("/").content.decode()
    assert "no-shows" in body and reverse("panel:signup") in body


def test_money_format_per_currency():
    assert format_money(123450, "EUR") == "1.234,50 €"
    assert format_money(123450, "MXN") == "$1,234.50 MXN"
    assert format_money(123450, "ARS") == "$ 1.234,50"


def test_mexican_company_uses_local_phone_currency_and_language(client, plan, target_day):
    company = make_company(plan, slug="cdmx")
    company.country = Country.MX
    company.timezone = "America/Mexico_City"
    company.save()
    Worker.objects.create(company=company, name="Lupita")
    service = make_service(company)
    appt = (
        BookingService()
        .create(
            BookingRequest(
                company=company,
                service=service,
                start_at=at(target_day, 19),
                client_name="Ana",
                client_phone="55 1234 5678",
            )
        )
        .appointment
    )
    assert appt.client.phone_e164 == "+525512345678"

    r = client.get(reverse("public:company", args=[company.slug]))
    assert r["Content-Language"] == "es-mx"
    client.cookies["django_language"] = "en"
    r = client.get(reverse("public:company", args=[company.slug]))
    assert r["Content-Language"] == "en"
    assert "Book your appointment" in r.content.decode()


def test_stripe_onboarding_blocked_in_argentina(plan):
    company = make_company(plan, slug="baires")
    company.country = Country.AR
    company.save()
    with pytest.raises(PaymentProviderError):
        PaymentService().start_onboarding(company, None, "https://x/r", "https://x/ok")


def test_landing_honours_language_cookie(client):
    client.cookies["django_language"] = "en"
    r = client.get("/")
    assert r["Content-Language"] == "en"
    assert timezone.now()
