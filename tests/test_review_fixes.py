from datetime import timedelta

import pytest
from django.core import mail
from django.core.exceptions import ValidationError
from django.test import RequestFactory
from django.urls import reverse
from django.utils import timezone

from booking.models import Appointment, AppointmentStatus, BookingChannel, ConsentRecord
from booking.services.legal import resolve_document
from booking.services.messaging import render_message
from booking.utils import client_ip
from core.legal_seed import DOCUMENTS
from core.models import (
    CustomUser,
    LegalDocument,
    MessageChannel,
    MessageKey,
    MessageTemplate,
    PaymentPolicy,
    VerticalType,
    Worker,
    WorkerRole,
)
from tests.conftest import make_service


@pytest.fixture
def docs(db):
    LegalDocument.objects.all().delete()
    for kind, country, language, title, body in DOCUMENTS:
        LegalDocument.objects.create(
            kind=kind, country=country, language=language, version="1.0", title=title, body=body
        )


@pytest.fixture
def owner(company):
    user = CustomUser.objects.create_user(email="owner@zen.test", password="old-pass-123", first_name="Ana")
    Worker.objects.create(company=company, user=user, name="Ana", role=WorkerRole.OWNER)
    return user


@pytest.fixture
def logged(client, owner):
    client.force_login(owner)
    return client


def _profile(company, **extra):
    data = {
        "business_name": company.business_name,
        "vertical_type": company.vertical_type,
        "timezone": "Europe/Madrid",
        "min_advance_booking_mins": 0,
        "no_show_threshold": 2,
        "brand_color": "#0f5ca1",
        "brand_accent": "#2a8fbe",
    }
    data.update(extra)
    return data


def test_stable_widget_url_redirects_to_static(client, db):
    resp = client.get("/widget.js")
    assert resp.status_code == 302 and "/static/js/savax-widget" in resp["Location"]


def test_light_brand_keeps_links_readable(client, company):
    company.brand_color = "#ffffff"
    company.save()
    html = client.get(f"/{company.slug}/").content.decode()
    assert "--brand-ink:#0b1b33" in html and "--on-brand:#0b1b33" in html and ".days a.active" in html


def test_no_show_threshold_zero_rejected(logged, company):
    resp = logged.post(reverse("panel:company_profile"), _profile(company, no_show_threshold=0))
    assert resp.status_code == 200 and "no_show_threshold" in resp.context["form"].errors
    company.refresh_from_db()
    assert company.no_show_threshold == 2


def test_switch_to_spiritual_blocked_without_payments(logged, company):
    make_service(company, PaymentPolicy.FREE, price_amount=4000, name="Consulta")
    resp = logged.post(reverse("panel:company_profile"), _profile(company, vertical_type=VerticalType.SPIRITUAL))
    assert resp.status_code == 200 and "Consulta" in str(resp.context["form"].errors["vertical_type"])


def test_email_change_requires_password_and_notifies_old_address(logged, owner, django_capture_on_commit_callbacks):
    data = {"action": "profile", "first_name": "Ana", "last_name": "", "email": "new@zen.test"}
    assert logged.post(reverse("panel:account"), data).status_code == 200
    owner.refresh_from_db()
    assert owner.email == "owner@zen.test"
    with django_capture_on_commit_callbacks(execute=True):
        resp = logged.post(reverse("panel:account"), {**data, "current_password": "old-pass-123"})
    assert resp.status_code == 302
    owner.refresh_from_db()
    assert owner.email == "new@zen.test"
    assert mail.outbox[-1].to == ["owner@zen.test"] and "new@zen.test" in mail.outbox[-1].body


def test_email_templates_cannot_leak_links_or_run_scripts(db):
    MessageTemplate.objects.update_or_create(
        key=MessageKey.PASSWORD_RESET,
        channel=MessageChannel.EMAIL,
        country="",
        language="",
        defaults={
            "subject": "x",
            "body_text": "{{ action_url }}",
            "body_html": (
                '<p>Hi</p><img src="https://evil.test/p.gif?{{ action_url }}"><script>alert(1)</script>'
                '<a href="https://evil.test/?{% for c in action_url %}{{ c }}{% endfor %}">x</a>'
                '<a href="{{ action_url }}">ok</a><div style="background:url(https://evil.test/a)">y</div>'
                "{{ action_url|upper }}"
            ),
        },
    )
    broken = render_message(MessageKey.PASSWORD_RESET, "EMAIL", "", "", {"action_url": "http://localhost:8000/r/abc/"})
    assert broken.template is None and "contraseña" in broken.subject  # invalid DB template -> built-in default
    tpl = MessageTemplate.objects.get(key=MessageKey.PASSWORD_RESET, country="", language="")
    with pytest.raises(ValidationError) as exc:
        tpl.full_clean()
    assert "body_html" in exc.value.message_dict
    tpl.body_html = tpl.body_html.replace("{{ action_url|upper }}", "")
    tpl.save()
    html = render_message(
        MessageKey.PASSWORD_RESET, "EMAIL", "", "", {"action_url": "http://localhost:8000/r/abc/"}
    ).html
    assert "evil.test" not in html and "<script" not in html
    assert 'href="http://localhost:8000/r/abc/"' in html


def test_admin_preview_is_sandboxed(client, db):
    admin = CustomUser.objects.create_superuser(email="root@x.test", password="x-pass-123")
    client.force_login(admin)
    tpl = MessageTemplate.objects.create(
        key=MessageKey.WELCOME, channel="EMAIL", country="MX", subject="s", body_text="t", body_html="<p>x</p>"
    )
    resp = client.get(reverse("admin:core_messagetemplate_preview", args=[tpl.pk]))
    assert resp["Content-Security-Policy"].startswith("sandbox")


def test_published_legal_document_is_immutable_and_sanitized(docs):
    doc = resolve_document("TERMS", "ES", "es")
    doc.body += "<p>changed</p>"
    with pytest.raises(ValidationError):
        doc.save()
    draft = LegalDocument.objects.create(
        kind="TERMS", version="9", title="t", body='<p onclick="x()">a</p><script>alert(1)</script>', is_active=False
    )
    assert draft.body == "<p>a</p>" and draft.published_at is None


def test_stale_version_unchecks_consent(client, company, worker, docs):
    from tests.test_legal_consent import _book

    old = resolve_document("TERMS", "ES", "es")
    LegalDocument.objects.create(kind="TERMS", version="1.1", title="T", body="updated")
    service = make_service(company)
    resp, url = _book(client, company, service, terms_doc=f"{old.id}:{old.content_hash}")
    form = resp.context["form"]
    assert form["gdpr_consent"].value() in (None, False)
    new = resolve_document("TERMS", "ES", "es")
    assert form["terms_doc"].value() == f"{new.id}:{new.content_hash}"


def test_api_records_only_declared_documents(client, company, worker, docs):
    from tests.test_legal_consent import _slot

    service = make_service(company)
    slot = _slot(client, company, service)
    docs_resp = client.get(f"/api/public/{company.slug}/legal-documents").json()
    terms = next(d for d in docs_resp if d["kind"] == "TERMS")
    payload = {
        "service_id": str(service.id),
        "start_at": slot.start_at.isoformat(),
        "client_name": "Leo",
        "client_phone": "611000111",
        "gdpr_consent": True,
        "accepted_documents": [terms["id"]],
    }
    resp = client.post(f"/api/public/{company.slug}/bookings", payload, content_type="application/json")
    assert resp.status_code == 201, resp.content
    assert list(ConsentRecord.objects.values_list("kind", flat=True)) == ["TERMS"]
    bad = {**payload, "accepted_documents": ["00000000-0000-0000-0000-000000000000"]}
    assert client.post(f"/api/public/{company.slug}/bookings", bad, content_type="application/json").status_code == 400


def _hold(company, worker, service):
    from booking.models import Client

    c = Client.objects.create(company=company, full_name="W", phone_e164="+34600000001")
    start = timezone.now() + timedelta(days=2)
    return Appointment.objects.create(
        company=company,
        worker=worker,
        client=c,
        service=service,
        start_at=start,
        end_at=start + timedelta(hours=1),
        status=AppointmentStatus.HOLD,
        hold_expires_at=timezone.now() + timedelta(minutes=15),
        booking_channel=BookingChannel.WEB_WIDGET,
        payment_policy=PaymentPolicy.FREE,
    )


def test_waitlist_hold_confirmation_requires_consent(client, company, worker, docs):
    appt = _hold(company, worker, make_service(company))
    page = client.get(reverse("public:manage", args=[appt.cancellation_token])).content.decode()
    assert 'name="gdpr_consent"' in page
    url = reverse("public:confirm_hold", args=[appt.cancellation_token])
    client.post(url, {})
    appt.refresh_from_db()
    assert appt.status == AppointmentStatus.HOLD and not ConsentRecord.objects.exists()
    client.post(url, {"gdpr_consent": "on"})
    appt.refresh_from_db()
    assert appt.status == AppointmentStatus.CONFIRMED
    assert ConsentRecord.objects.filter(appointment=appt).count() == 2


def test_client_ip_ignores_spoofed_forwarded_for(settings):
    rf = RequestFactory()
    req = rf.get("/", HTTP_X_FORWARDED_FOR="1.2.3.4", REMOTE_ADDR="10.0.0.5")
    settings.NUM_PROXIES = 0
    assert client_ip(req) == "10.0.0.5"
    settings.NUM_PROXIES = 1
    req = rf.get("/", HTTP_X_FORWARDED_FOR="6.6.6.6, 1.2.3.4", REMOTE_ADDR="10.0.0.5")
    assert client_ip(req) == "1.2.3.4"
