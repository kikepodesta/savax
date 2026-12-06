import io

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from PIL import Image

from booking.branding import safe_return_url, text_on
from core.models import CustomUser, Worker, WorkerRole
from tests.conftest import make_service


def _png(size=(120, 40), color=(200, 30, 60)):
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, "PNG")
    return SimpleUploadedFile("logo.png", buf.getvalue(), content_type="image/png")


@pytest.fixture
def logged(client, company):
    user = CustomUser.objects.create_user(email="o@zen.test", password="x-pass-123")
    Worker.objects.create(company=company, user=user, name="O", role=WorkerRole.OWNER)
    client.force_login(user)
    return client


def _profile_data(company, **extra):
    data = {
        "business_name": company.business_name,
        "vertical_type": company.vertical_type,
        "timezone": "Europe/Madrid",
        "min_advance_booking_mins": 0,
        "no_show_threshold": 2,
        "brand_color": "#E91E63",
        "brand_accent": "#ffc107",
        "website": "https://zen.test",
        "return_url": "https://zen.test/#reservas",
    }
    data.update(extra)
    return data


def test_text_on_picks_readable_color():
    assert text_on("#0f5ca1") == "#ffffff"
    assert text_on("#ffe066") == "#0b1b33"
    assert text_on("bogus") == "#ffffff"


def test_safe_return_url_only_company_hosts(company):
    company.website = "https://www.zen.test"
    assert safe_return_url(company, "https://zen.test/servicios#reservar")
    assert safe_return_url(company, "http://www.zen.test/")
    assert not safe_return_url(company, "https://evil.test/zen.test")
    assert not safe_return_url(company, "javascript:alert(1)//zen.test")
    company.website = ""
    assert not safe_return_url(company, "https://zen.test/")


def test_profile_saves_logo_colors_and_replaces_old_file(logged, company, settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path
    resp = logged.post(reverse("panel:company_profile"), {**_profile_data(company), "logo": _png()})
    assert resp.status_code == 302, resp.context["form"].errors
    company.refresh_from_db()
    assert company.brand_color == "#e91e63" and company.logo.name.startswith(f"logos/{company.id}/")
    first = company.logo.name
    logged.post(reverse("panel:company_profile"), {**_profile_data(company), "logo": _png(color=(0, 0, 0))})
    company.refresh_from_db()
    assert company.logo.name != first and not (tmp_path / first).exists()
    logged.post(reverse("panel:company_profile"), {**_profile_data(company), "logo-clear": "on"})
    company.refresh_from_db()
    assert not company.logo


def test_profile_rejects_bad_color_and_non_image(logged, company, settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path
    fake = SimpleUploadedFile("x.png", b"<svg onload=alert(1)>", content_type="image/png")
    resp = logged.post(reverse("panel:company_profile"), {**_profile_data(company, brand_color="red"), "logo": fake})
    assert resp.status_code == 200
    errors = resp.context["form"].errors
    assert "brand_color" in errors and "logo" in errors


def test_public_page_uses_brand_and_back_link(client, company):
    company.website = "https://zen.test"
    company.brand_color = "#ffe066"
    company.save()
    service = make_service(company)
    html = client.get(f"/{company.slug}/?return=https://zen.test/precios%23reservar").content.decode()
    assert "--blue:#ffe066" in html and "--on-brand:#0b1b33" in html
    assert 'href="https://zen.test/precios#reservar"' in html
    html = client.get(reverse("public:slots", args=[company.slug, service.id])).content.decode()
    assert "https://zen.test/precios#reservar" in html


def test_foreign_return_is_ignored_and_default_used(client, company):
    company.website = "https://zen.test"
    company.return_url = "https://zen.test/#reservas"
    company.save()
    html = client.get(f"/{company.slug}/?return=https://evil.test/").content.decode()
    assert 'href="https://evil.test' not in html and 'href="https://zen.test/#reservas"' in html


def test_integration_snippets_use_brand_color(logged, company):
    company.brand_color = "#123456"
    company.save()
    html = logged.get(reverse("panel:integrate")).content.decode()
    assert 'data-color="#123456"' in html and "background:#123456" in html


@pytest.mark.parametrize(
    "url",
    [
        "https://evil.test\\@zen.test/",
        "https://zen.test@evil.test/",
        "https:/\\evil.test",
        "https://evil.test\\.zen.test",
    ],
)
def test_return_url_rejects_parser_tricks(company, url):
    company.website = "https://zen.test"
    assert not safe_return_url(company, url)


def test_new_visit_without_return_drops_previous_destination(client, company):
    company.website = "https://zen.test"
    company.return_url = "https://zen.test/#reservas"
    company.save()
    client.get(f"/{company.slug}/?return=https://zen.test/precios")
    html = client.get(f"/{company.slug}/").content.decode()
    assert 'href="https://zen.test/precios"' not in html and 'href="https://zen.test/#reservas"' in html


def test_return_url_with_port_on_company_host(company):
    company.website = "https://zen.test"
    assert safe_return_url(company, "https://zen.test:8443/reservas")
    assert not safe_return_url(company, "https://evil.test:8443/reservas")
    assert not safe_return_url(company, "https://zen.test:99999/")
    assert not safe_return_url(company, "https://zen.test:abc/")


def test_internal_back_to_services_keeps_return_destination(client, company):
    company.website = "https://zen.test"
    company.return_url = "https://zen.test/#reservas"
    company.save()
    client.get(f"/{company.slug}/?return=https://zen.test/precios")
    html = client.get(f"/{company.slug}/", HTTP_REFERER=f"http://testserver/{company.slug}/s/x/").content.decode()
    assert 'href="https://zen.test/precios"' in html
