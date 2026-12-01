"""Template-driven outbound messages (email now, WhatsApp later) with per-country/language fallback."""

import logging
from dataclasses import dataclass

from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.template import Context, Template
from django.template.loader import render_to_string
from django.templatetags.static import static
from django.utils import timezone, translation

from core.models import MessageChannel, MessageTemplate

from .message_defaults import DEFAULTS

logger = logging.getLogger(__name__)


@dataclass
class RenderedMessage:
    subject: str
    text: str
    html: str
    template: MessageTemplate | None


def _base_language(language: str) -> str:
    return (language or "").split("-")[0]


def candidate_scopes(country: str, language: str) -> list[tuple[str, str]]:
    """Most specific first: (country, lang), (country, base lang), (country, *), ('', lang), ('', base), ('', *)."""
    langs = [language, _base_language(language), ""] if language else [""]
    langs = list(dict.fromkeys(langs))
    countries = [country, ""] if country else [""]
    return [(c, lang) for c in countries for lang in langs]


def resolve_template(key: str, channel: str, country: str, language: str) -> MessageTemplate:
    scopes = candidate_scopes(country, language)
    found = {
        (t.country, t.language): t for t in MessageTemplate.objects.filter(key=key, channel=channel, is_active=True)
    }
    for scope in scopes:
        if scope in found:
            return found[scope]
        default = DEFAULTS.get((key, channel, *scope))
        if (
            default is not None
            and not MessageTemplate.objects.filter(
                key=key, channel=channel, country=scope[0], language=scope[1]
            ).exists()
        ):
            return MessageTemplate(key=key, channel=channel, country=scope[0], language=scope[1], **default)
    raise LookupError(f"No message template for {key}/{channel}")


def _render(source: str, context: dict, autoescape: bool) -> str:
    return Template(source).render(Context(context, autoescape=autoescape))


def common_context() -> dict:
    return {
        "site_url": settings.SITE_URL,
        "support_email": settings.SUPPORT_EMAIL,
        "year": timezone.now().year,
        "logo_url": settings.SITE_URL + static("img/savax_logo_email.png"),
    }


def render_message(key: str, channel: str, country: str, language: str, context: dict) -> RenderedMessage:
    template = resolve_template(key, channel, country, language)
    ctx = {**common_context(), **context}
    subject = " ".join(_render(template.subject, ctx, autoescape=False).split())
    text = _render(template.body_text, ctx, autoescape=False).strip()
    html = ""
    if channel == MessageChannel.EMAIL and template.body_html:
        body = _render(template.body_html, ctx, autoescape=True)
        preheader = _render(template.preheader, ctx, autoescape=True)
        with translation.override(language or settings.LANGUAGE_CODE):
            html = render_to_string(
                "emails/layout.html", {**ctx, "body": body, "preheader": preheader, "subject": subject}
            )
    return RenderedMessage(subject, text, html, template if template.pk else None)


def send_email(key: str, to: str, *, country: str = "", language: str = "", context: dict, log_company=None) -> bool:
    msg = render_message(key, MessageChannel.EMAIL, country, language, context)
    email = EmailMultiAlternatives(msg.subject, msg.text, settings.DEFAULT_FROM_EMAIL, [to])
    if settings.SUPPORT_EMAIL:
        email.reply_to = [settings.SUPPORT_EMAIL]
    if msg.html:
        email.attach_alternative(msg.html, "text/html")
    ok = True
    try:
        email.send()
    except Exception:
        logger.exception("Email %s delivery failed", key)
        ok = False
    if log_company is not None:
        from booking.models import InteractionChannel, InteractionDirection, InteractionLog, InteractionStatus

        InteractionLog.objects.create(
            company=log_company,
            channel=InteractionChannel.EMAIL,
            direction=InteractionDirection.OUTBOUND,
            transcript_summary=f"{key}: {msg.subject}",
            status=InteractionStatus.COMPLETED if ok else InteractionStatus.FAILED,
        )
    return ok
