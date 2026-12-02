from datetime import timedelta
from urllib.parse import urlencode

import pytest
from django.urls import reverse
from django.utils import timezone

from booking.models import ConsentRecord
from booking.services.legal import resolve_document
from core.legal_seed import DOCUMENTS
from core.models import Country, LegalDocument, LegalDocumentKind
from tests.conftest import make_service


@pytest.fixture
def docs(db):
    LegalDocument.objects.all().delete()
    for kind, country, language, title, body in DOCUMENTS:
        LegalDocument.objects.create(
            kind=kind, country=country, language=language, version="1.0", title=title, body=body
        )


def _slot(client, company, service):
    from booking.services import AvailabilityEngine
    from booking.utils import local_today

    for days in range(1, 8):
        slots = AvailabilityEngine(company).get_slots(service, local_today(company.timezone) + timedelta(days=days))
        if slots:
            return slots[0]
    raise AssertionError("no slots")


def _book(client, company, service, **extra):
    slot = _slot(client, company, service)
    url = (
        reverse("public:book", args=[company.slug, service.id]) + "?" + urlencode({"start": slot.start_at.isoformat()})
    )
    form = client.get(url).context["form"]
    data = {
        "client_name": "Laura",
        "client_phone": "612345678" if company.country == "ES" else "11 2345 6789",
        "modality": service.allowed_modalities[0],
        "gdpr_consent": "on",
        "terms_doc": form["terms_doc"].value(),
        "privacy_doc": form["privacy_doc"].value(),
        **extra,
    }
    return client.post(url, data, HTTP_USER_AGENT="pytest-browser/1.0", REMOTE_ADDR="203.0.113.7"), url


def test_resolution_country_then_default(docs):
    assert resolve_document(LegalDocumentKind.PRIVACY, "MX", "es-mx").title == "Aviso de privacidad"
    assert resolve_document(LegalDocumentKind.PRIVACY, "ES", "es").country == ""
    assert resolve_document(LegalDocumentKind.TERMS, "AR", "es-ar").country == ""
    assert resolve_document(LegalDocumentKind.TERMS, "MX", "en").language == "en"


def test_future_version_not_used_until_effective(docs):
    LegalDocument.objects.create(
        kind="TERMS", version="2.0", title="T2", body="new", effective_at=timezone.now() + timedelta(days=3)
    )
    assert resolve_document("TERMS", "ES", "es").version == "1.0"
    assert resolve_document("TERMS", "ES", "es", version="2.0").title == "T2"


def test_booking_form_links_open_new_tab(client, company, docs, worker):
    service = make_service(company)
    slot = _slot(client, company, service)
    html = client.get(
        reverse("public:book", args=[company.slug, service.id]) + "?" + urlencode({"start": slot.start_at.isoformat()})
    ).content.decode()
    terms = resolve_document("TERMS", "ES", "es")
    privacy = resolve_document("PRIVACY", "ES", "es")
    assert f'href="/legal/d/{terms.id}/" target="_blank" rel="noopener"' in html
    assert f"/legal/d/{privacy.id}/" in html


def test_booking_stores_consent_evidence(client, company, docs, worker):
    service = make_service(company)
    resp, _url = _book(client, company, service)
    assert resp.status_code == 302
    records = ConsentRecord.objects.order_by("kind")
    assert {r.kind for r in records} == {"TERMS", "PRIVACY"}
    r = records.get(kind="TERMS")
    assert r.version == "1.0" and r.content_hash == r.document.content_hash and len(r.content_hash) == 64
    assert r.ip_address == "203.0.113.7" and r.user_agent == "pytest-browser/1.0"
    assert r.appointment.company_id == company.id and r.client == r.appointment.client
    assert r.country == "ES" and r.channel == "WEB_WIDGET" and "Términos y condiciones" in r.consent_text
    assert "<a" not in r.consent_text


def test_argentina_booking_uses_country_privacy(client, company, docs, worker):
    company.country = Country.AR
    company.timezone = "America/Argentina/Buenos_Aires"
    company.save()
    service = make_service(company, currency="ARS")
    resp, _url = _book(client, company, service)
    assert resp.status_code == 302
    assert ConsentRecord.objects.get(kind="PRIVACY").document.country == "AR"


def test_new_version_while_booking_requires_reaccept(client, company, docs, worker):
    service = make_service(company)
    old = resolve_document("TERMS", "ES", "es")
    old_terms = f"{old.id}:{old.content_hash}"
    LegalDocument.objects.create(kind="TERMS", version="1.1", title="T", body="updated")
    resp, _url = _book(client, company, service, terms_doc=old_terms)
    assert resp.status_code == 200 and not ConsentRecord.objects.exists()
    assert "actualizado los términos" in resp.content.decode()


def test_legal_page_and_version(client, docs):
    resp = client.get("/legal/privacy/?country=MX")
    assert resp.status_code == 200 and "Aviso de privacidad" in resp.content.decode()
    assert client.get("/legal/nope/").status_code == 404
    old = resolve_document("TERMS", "ES", "es")
    old.is_active = False
    old.save()
    resp = client.get(f"/legal/d/{old.id}/")
    assert resp.status_code == 200 and "Versión archivada" in resp.content.decode()


def test_accepted_document_is_locked_in_admin(client, company, docs, worker):
    from core.models import CustomUser

    service = make_service(company)
    _book(client, company, service)
    doc = ConsentRecord.objects.get(kind="TERMS").document
    admin = CustomUser.objects.create_superuser(email="root@x.test", password="x-pass-123")
    client.force_login(admin)
    html = client.get(reverse("admin:core_legaldocument_change", args=[doc.pk])).content.decode()
    assert 'name="body"' not in html
    draft = LegalDocument.objects.create(kind="PRIVACY", version="2.0", title="Draft", body="x", is_active=False)
    html = client.get(reverse("admin:core_legaldocument_change", args=[draft.pk])).content.decode()
    assert 'name="body"' in html
