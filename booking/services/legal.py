"""Legal documents (T&C, privacy) per country/language and the consent evidence stored with each booking."""

from dataclasses import dataclass, field
from datetime import datetime

from django.utils import timezone
from django.utils.html import strip_tags

from booking.models import ConsentRecord
from booking.services.messaging import candidate_scopes
from core.models import LegalDocument, LegalDocumentKind

CONSENT_KINDS = (LegalDocumentKind.TERMS, LegalDocumentKind.PRIVACY)


def resolve_document(kind: str, country: str = "", language: str = "", version: str = "") -> LegalDocument | None:
    """Current (or a given ``version``) active document, most specific scope first, falling back to the default."""
    now = timezone.now()
    for c, lang in candidate_scopes(country or "", language or ""):
        qs = LegalDocument.objects.filter(kind=kind, country=c, language=lang, is_active=True)
        qs = qs.filter(version=version) if version else qs.filter(effective_at__lte=now)
        doc = qs.order_by("-effective_at").first()
        if doc:
            return doc
    return None


def current_documents(country: str, language: str) -> dict[str, LegalDocument | None]:
    return {kind: resolve_document(kind, country, language) for kind in CONSENT_KINDS}


@dataclass
class ConsentEvidence:
    documents: dict[str, LegalDocument | None]
    consent_text: str = ""
    ip_address: str | None = None
    user_agent: str = ""
    language: str = ""
    accepted_at: datetime = field(default_factory=timezone.now)


def has_consents(appointment) -> bool:
    return ConsentRecord.objects.filter(company_id=appointment.company_id, appointment=appointment).exists()


def record_consents_once(appointment, evidence: ConsentEvidence) -> list[ConsentRecord]:
    """For HOLDs created without the booking form (waitlist rescue, manual bookings paid online)."""
    from django.db import transaction

    from booking.models import Appointment

    with transaction.atomic():
        Appointment.objects.select_for_update().filter(company_id=appointment.company_id, pk=appointment.pk).first()
        if has_consents(appointment):
            return []
        return record_consents(appointment, evidence)


def record_consents(appointment, evidence: ConsentEvidence) -> list[ConsentRecord]:
    company = appointment.company
    text = " ".join(strip_tags(str(evidence.consent_text)).split())
    return ConsentRecord.objects.bulk_create(
        [
            ConsentRecord(
                company=company,
                appointment=appointment,
                client=appointment.client,
                document=doc,
                kind=kind,
                version=doc.version if doc else "",
                content_hash=doc.content_hash if doc else "",
                consent_text=text,
                accepted_at=evidence.accepted_at,
                ip_address=evidence.ip_address or None,
                user_agent=(evidence.user_agent or "")[:512],
                language=evidence.language[:10],
                country=company.country,
                channel=appointment.booking_channel,
            )
            for kind, doc in evidence.documents.items()
        ]
    )


def evidence_from_request(request, documents, consent_text="") -> ConsentEvidence:
    from django.utils import translation

    from booking.utils import client_ip

    return ConsentEvidence(
        documents=documents,
        consent_text=consent_text,
        ip_address=client_ip(request),
        user_agent=request.META.get("HTTP_USER_AGENT", ""),
        language=translation.get_language() or "",
    )
