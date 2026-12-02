import re

import pytest
from django.core import mail
from django.urls import reverse

from booking.services.messaging import render_message, resolve_template
from core.models import Country, CustomUser, MessageChannel, MessageKey, MessageTemplate, Worker, WorkerRole


@pytest.fixture
def owner(company):
    user = CustomUser.objects.create_user(email="owner@zen.test", password="old-pass-123", first_name="Ana")
    Worker.objects.create(company=company, user=user, name="Ana", role=WorkerRole.OWNER)
    return user


@pytest.fixture
def logged(client, owner):
    client.force_login(owner)
    return client


def test_seeded_templates_and_country_fallback(company):
    ar = resolve_template(MessageKey.PASSWORD_RESET, MessageChannel.EMAIL, "AR", "es-ar")
    assert ar.country == "AR"
    mx = resolve_template(MessageKey.PASSWORD_RESET, MessageChannel.EMAIL, "MX", "es-mx")
    assert (mx.country, mx.language) == ("", "")
    en = resolve_template(MessageKey.PASSWORD_RESET, MessageChannel.EMAIL, "MX", "en")
    assert en.language == "en"


def test_country_override_and_db_deletion_falls_back_to_builtin(company):
    MessageTemplate.objects.create(
        key=MessageKey.PASSWORD_RESET,
        channel=MessageChannel.EMAIL,
        country="MX",
        subject="MX {{ user_name }}",
        body_text="hola",
    )
    msg = render_message(MessageKey.PASSWORD_RESET, MessageChannel.EMAIL, "MX", "es-mx", {"user_name": "Leo"})
    assert msg.subject == "MX Leo"
    MessageTemplate.objects.all().delete()
    msg = render_message(MessageKey.PASSWORD_RESET, MessageChannel.EMAIL, "ES", "es", {"user_name": "Leo"})
    assert "contraseña" in msg.subject.lower() and "<html" in msg.html


def test_html_body_escapes_context(company):
    msg = render_message(MessageKey.PASSWORD_RESET, MessageChannel.EMAIL, "", "", {"user_name": "<script>x</script>"})
    assert "<script>x" not in msg.html and "&lt;script&gt;" in msg.html


def test_password_reset_flow_sends_templated_email(client, owner, company, django_capture_on_commit_callbacks):
    company.country = Country.AR
    company.save()
    resp = client.post(reverse("panel:password_reset"), {"email": "owner@zen.test"})
    assert resp.status_code == 302 and resp.url == reverse("panel:password_reset_done")
    assert len(mail.outbox) == 1
    email = mail.outbox[0]
    assert email.subject == "Restablecé tu contraseña de SAVAX"
    assert email.alternatives and "savax_logo_email" in email.alternatives[0][0]
    link = re.search(r"http://\S+/gestion/password/reset/\S+/", email.body).group(0)
    path = link.split("8000", 1)[-1] if "8000" in link else "/" + link.split("/", 3)[3]
    resp = client.get(path, follow=True)
    with django_capture_on_commit_callbacks(execute=True):
        resp = client.post(
            resp.redirect_chain[-1][0], {"new_password1": "N3w-secure-pass", "new_password2": "N3w-secure-pass"}
        )
    assert resp.status_code == 302
    owner.refresh_from_db()
    assert owner.check_password("N3w-secure-pass")
    assert "Se cambió tu contraseña" in mail.outbox[-1].subject


def test_password_reset_unknown_email_does_not_leak(client, db):
    resp = client.post(reverse("panel:password_reset"), {"email": "nobody@x.test"})
    assert resp.status_code == 302 and len(mail.outbox) == 0


def test_password_reset_is_throttled(client, owner):
    from django.core.cache import cache

    cache.clear()
    for _i in range(7):
        client.post(reverse("panel:password_reset"), {"email": "owner@zen.test"})
    assert len(mail.outbox) == 5


def test_company_profile_update(logged, company):
    resp = logged.post(
        reverse("panel:company_profile"),
        {
            "business_name": "Zen Studio",
            "vertical_type": company.vertical_type,
            "timezone": "Europe/Madrid",
            "description": "Masajes",
            "contact_email": "hola@zen.test",
            "contact_phone": "612 345 678",
            "address": "Calle Mayor 1",
            "website": "https://zen.test",
            "instagram": "https://instagram.com/zenstudio/",
            "min_advance_booking_mins": 30,
            "no_show_threshold": 2,
            "brand_color": "#0f5ca1",
            "brand_accent": "#2a8fbe",
        },
    )
    assert resp.status_code == 302
    company.refresh_from_db()
    assert (company.business_name, company.contact_phone, company.instagram) == (
        "Zen Studio",
        "+34612345678",
        "zenstudio",
    )
    assert b"Calle Mayor 1" in logged.get(f"/{company.slug}/").content


def test_account_password_change_keeps_session_and_notifies(logged, owner, django_capture_on_commit_callbacks):
    with django_capture_on_commit_callbacks(execute=True):
        resp = logged.post(
            reverse("panel:account"),
            {
                "action": "password",
                "old_password": "old-pass-123",
                "new_password1": "Br4nd-new-pass",
                "new_password2": "Br4nd-new-pass",
            },
        )
    assert resp.status_code == 302
    owner.refresh_from_db()
    assert owner.check_password("Br4nd-new-pass")
    assert logged.get(reverse("panel:agenda")).status_code == 200
    assert len(mail.outbox) == 1


def test_account_wrong_old_password(logged, owner):
    resp = logged.post(
        reverse("panel:account"),
        {
            "action": "password",
            "old_password": "nope",
            "new_password1": "Br4nd-new-pass",
            "new_password2": "Br4nd-new-pass",
        },
    )
    assert resp.status_code == 200
    owner.refresh_from_db()
    assert owner.check_password("old-pass-123")


def test_login_page_has_reset_link_and_no_site_menu(client, db):
    html = client.get(reverse("panel:login")).content.decode()
    assert reverse("panel:password_reset") in html
    assert "/#planes" not in html and "auth-bg" in html


def test_signup_sends_welcome_email(client, plan, django_capture_on_commit_callbacks):
    with django_capture_on_commit_callbacks(execute=True):
        client.post(
            reverse("panel:signup"),
            {
                "business_name": "Nuevo",
                "slug": "nuevo",
                "vertical_type": "BEAUTY",
                "country": "ES",
                "timezone": "Europe/Madrid",
                "owner_name": "Eva",
                "email": "eva@x.test",
                "password": "Secret-123",
            },
        )
    assert any("Bienvenido" in m.subject for m in mail.outbox)


def test_admin_preview_renders(client, db):
    from booking.services.message_defaults import DEFAULTS

    admin = CustomUser.objects.create_superuser(email="root@x.test", password="x-pass-123")
    client.force_login(admin)
    key, channel, country, language = next(iter(DEFAULTS))
    tpl, _created = MessageTemplate.objects.get_or_create(
        key=key,
        channel=channel,
        country=country,
        language=language,
        defaults=DEFAULTS[(key, channel, country, language)],
    )
    resp = client.get(reverse("admin:core_messagetemplate_preview", args=[tpl.pk]))
    assert resp.status_code == 200 and b"<html" in resp.content
    assert client.get(reverse("admin:core_messagetemplate_change", args=[tpl.pk])).status_code == 200
