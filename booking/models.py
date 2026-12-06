import secrets
import uuid

from django.db import models
from django.utils.translation import gettext_lazy as _

from core.models import (
    Client,
    Company,
    LegalDocument,
    LegalDocumentKind,
    Modality,
    Package,
    PaymentPolicy,
    PaymentProvider,
    Service,
    Tool,
    Worker,
)


def generate_cancellation_token() -> str:
    return secrets.token_urlsafe(32)


class AppointmentStatus(models.TextChoices):
    HOLD = "HOLD", _("Reserva temporal")
    PENDING_PAYMENT = "PENDING_PAYMENT", _("Pago pendiente")
    CONFIRMED = "CONFIRMED", _("Confirmada")
    IN_PROGRESS = "IN_PROGRESS", _("En curso")
    COMPLETED = "COMPLETED", _("Completada")
    CANCELLED_CLIENT = "CANCELLED_CLIENT", _("Cancelada por cliente")
    CANCELLED_COMPANY = "CANCELLED_COMPANY", _("Cancelada por negocio")
    NO_SHOW = "NO_SHOW", _("No-show")


class BookingChannel(models.TextChoices):
    WEB_WIDGET = "WEB_WIDGET", _("Web widget")
    WHATSAPP_AI = "WHATSAPP_AI", _("WhatsApp AI")
    VOICE_AI = "VOICE_AI", _("Voice AI")
    APP_MANUAL = "APP_MANUAL", _("Manual")


class CancellationReason(models.TextChoices):
    HOLD_EXPIRED = "HOLD_EXPIRED", _("HOLD expirado")
    WAITLIST_HOLD_EXPIRED = "WAITLIST_HOLD_EXPIRED", _("Ventana de waitlist expirada")
    CLIENT_REQUEST = "CLIENT_REQUEST", _("Solicitud del cliente")
    COMPANY_REQUEST = "COMPANY_REQUEST", _("Solicitud del negocio")
    LATE_PAYMENT_REFUNDED = "LATE_PAYMENT_REFUNDED", _("Pago tardío reembolsado")


class TimeRange(models.TextChoices):
    MORNING = "MORNING", _("Mañana (< 14:00)")
    AFTERNOON = "AFTERNOON", _("Tarde (>= 14:00)")
    ANY = "ANY", _("Cualquiera")


class WaitlistStatus(models.TextChoices):
    WAITING = "WAITING", _("En espera")
    NOTIFIED = "NOTIFIED", _("Notificado")
    BOOKED = "BOOKED", _("Reservado")
    EXPIRED = "EXPIRED", _("Expirado")


class PaymentMethod(models.TextChoices):
    CARD = "CARD", _("Tarjeta")
    APPLE_GOOGLE_PAY = "APPLE_GOOGLE_PAY", _("Apple/Google Pay")
    BIZUM = "BIZUM", _("Bizum")
    TAP_TO_PAY = "TAP_TO_PAY", _("Tap to Pay")
    PACKAGE_CREDIT = "PACKAGE_CREDIT", _("Bono")
    CASH = "CASH", _("Efectivo")


class PaymentStatus(models.TextChoices):
    UNPAID = "UNPAID", _("Sin pagar")
    AUTHORIZED = "AUTHORIZED", _("Autorizado")
    CAPTURED = "CAPTURED", _("Cobrado")
    PARTIAL_DEPOSIT = "PARTIAL_DEPOSIT", _("Depósito")
    REFUNDED = "REFUNDED", _("Reembolsado")
    DISPUTED = "DISPUTED", _("Disputado")


class InteractionChannel(models.TextChoices):
    VOICE_AI = "VOICE_AI", _("Voice AI")
    WHATSAPP = "WHATSAPP", _("WhatsApp")
    SMS = "SMS", _("SMS")
    EMAIL = "EMAIL", _("Email")


class InteractionDirection(models.TextChoices):
    INBOUND = "INBOUND", _("Inbound")
    OUTBOUND = "OUTBOUND", _("Outbound")


class InteractionStatus(models.TextChoices):
    COMPLETED = "COMPLETED", _("Completed")
    TRANSFERRED_HUMAN = "TRANSFERRED_HUMAN", _("Transferred to human")
    FAILED = "FAILED", _("Failed")


BLOCKING_STATUSES = (
    AppointmentStatus.CONFIRMED,
    AppointmentStatus.PENDING_PAYMENT,
    AppointmentStatus.IN_PROGRESS,
)


class Appointment(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    company = models.ForeignKey(Company, on_delete=models.CASCADE, related_name="appointments")
    worker = models.ForeignKey(Worker, on_delete=models.SET_NULL, null=True, blank=True, related_name="appointments")
    tool = models.ForeignKey(Tool, on_delete=models.SET_NULL, null=True, blank=True, related_name="appointments")
    client = models.ForeignKey(Client, on_delete=models.PROTECT, related_name="appointments")
    service = models.ForeignKey(Service, on_delete=models.PROTECT, related_name="appointments")
    package = models.ForeignKey(Package, on_delete=models.SET_NULL, null=True, blank=True, related_name="appointments")
    start_at = models.DateTimeField()
    end_at = models.DateTimeField()
    buffer_after_mins = models.PositiveIntegerField(default=0)
    status = models.CharField(max_length=20, choices=AppointmentStatus.choices)
    hold_expires_at = models.DateTimeField(null=True, blank=True)
    booking_channel = models.CharField(max_length=20, choices=BookingChannel.choices)
    modality = models.CharField(max_length=20, choices=Modality.choices, default=Modality.IN_PERSON)
    external_cal_id = models.CharField(max_length=255, null=True, blank=True)
    cancellation_token = models.CharField(max_length=64, unique=True, default=generate_cancellation_token)
    client_notes = models.TextField(blank=True)
    private_notes = models.TextField(blank=True)
    price_snapshot = models.PositiveIntegerField(default=0, help_text="Cents, Service.price_amount at booking time")
    payment_policy = models.CharField(
        max_length=20,
        choices=PaymentPolicy.choices,
        default=PaymentPolicy.FREE,
        help_text="Effective policy at booking time",
    )
    cancellation_reason = models.CharField(max_length=30, choices=CancellationReason.choices, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "appointment"
        ordering = ["start_at"]
        indexes = [
            models.Index(fields=["company", "start_at"], name="appt_company_start_idx"),
            models.Index(fields=["worker", "start_at"], name="appt_worker_start_idx"),
            models.Index(fields=["status", "hold_expires_at"], name="appt_status_hold_idx"),
        ]
        constraints = [
            models.CheckConstraint(condition=models.Q(start_at__lt=models.F("end_at")), name="appt_start_before_end"),
        ]

    def __str__(self):
        return f"{self.service} @ {self.start_at:%Y-%m-%d %H:%M} ({self.status})"

    @property
    def is_cancelled(self) -> bool:
        return self.status in (AppointmentStatus.CANCELLED_CLIENT, AppointmentStatus.CANCELLED_COMPANY)


class WaitlistEntry(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    company = models.ForeignKey(Company, on_delete=models.CASCADE, related_name="waitlist_entries")
    service = models.ForeignKey(Service, on_delete=models.CASCADE, related_name="waitlist_entries")
    worker = models.ForeignKey(
        Worker, on_delete=models.SET_NULL, null=True, blank=True, related_name="waitlist_entries"
    )
    client = models.ForeignKey(Client, on_delete=models.CASCADE, related_name="waitlist_entries")
    desired_date = models.DateField()
    time_range = models.CharField(max_length=10, choices=TimeRange.choices, default=TimeRange.ANY)
    status = models.CharField(max_length=10, choices=WaitlistStatus.choices, default=WaitlistStatus.WAITING)
    notified_at = models.DateTimeField(null=True, blank=True)
    hold_appointment = models.ForeignKey(
        Appointment, on_delete=models.SET_NULL, null=True, blank=True, related_name="waitlist_entries"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "waitlist_entry"
        ordering = ["created_at"]
        indexes = [models.Index(fields=["company", "service", "desired_date", "status"], name="waitlist_match_idx")]


class Transaction(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    company = models.ForeignKey(Company, on_delete=models.CASCADE, related_name="transactions")
    appointment = models.ForeignKey(
        Appointment, on_delete=models.SET_NULL, null=True, blank=True, related_name="transactions"
    )
    package = models.ForeignKey(Package, on_delete=models.SET_NULL, null=True, blank=True, related_name="transactions")
    payment_provider = models.ForeignKey(
        PaymentProvider, on_delete=models.PROTECT, null=True, blank=True, related_name="transactions"
    )
    payment_provider_intent_id = models.CharField(max_length=255, null=True, blank=True, unique=True)
    payment_method = models.CharField(max_length=20, choices=PaymentMethod.choices, default=PaymentMethod.CARD)
    payment_status = models.CharField(max_length=20, choices=PaymentStatus.choices, default=PaymentStatus.UNPAID)
    gross_amount = models.PositiveIntegerField(default=0, help_text="Cents")
    platform_fee = models.PositiveIntegerField(default=0, help_text="Cents")
    net_company_amount = models.PositiveIntegerField(default=0, help_text="Cents")
    currency = models.CharField(max_length=3, default="EUR")
    waiver_accepted_at = models.DateTimeField(null=True, blank=True)
    waiver_ip_address = models.GenericIPAddressField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "transaction"
        ordering = ["-created_at"]


class InteractionLog(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    company = models.ForeignKey(Company, on_delete=models.CASCADE, related_name="interaction_logs")
    client = models.ForeignKey(
        Client, on_delete=models.SET_NULL, null=True, blank=True, related_name="interaction_logs"
    )
    appointment = models.ForeignKey(
        Appointment, on_delete=models.SET_NULL, null=True, blank=True, related_name="interaction_logs"
    )
    channel = models.CharField(max_length=20, choices=InteractionChannel.choices)
    direction = models.CharField(max_length=10, choices=InteractionDirection.choices)
    external_sid = models.CharField(max_length=128, null=True, blank=True)
    duration_seconds = models.PositiveIntegerField(default=0)
    transcript_summary = models.TextField(blank=True)
    recording_url = models.CharField(max_length=500, null=True, blank=True)
    status = models.CharField(max_length=20, choices=InteractionStatus.choices, default=InteractionStatus.COMPLETED)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "interaction_log"
        ordering = ["-created_at"]


class WebhookEvent(models.Model):
    """Ledger of processed provider webhook events (idempotency)."""

    event_id = models.CharField(max_length=255, primary_key=True)
    event_type = models.CharField(max_length=100)
    processed_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "webhook_event"


class ConsentRecord(models.Model):
    """Evidence of a client accepting a legal document when booking (what, which version, when, from where)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    company = models.ForeignKey(Company, on_delete=models.CASCADE, related_name="consent_records")
    appointment = models.ForeignKey(
        Appointment, on_delete=models.SET_NULL, null=True, blank=True, related_name="consents"
    )
    client = models.ForeignKey(Client, on_delete=models.SET_NULL, null=True, blank=True, related_name="consents")
    document = models.ForeignKey(
        LegalDocument, on_delete=models.PROTECT, null=True, blank=True, related_name="acceptances"
    )
    kind = models.CharField(max_length=10, choices=LegalDocumentKind.choices)
    version = models.CharField(max_length=20, blank=True)
    content_hash = models.CharField(max_length=64, blank=True)
    consent_text = models.TextField(blank=True, help_text="Checkbox label exactly as shown to the client")
    accepted_at = models.DateTimeField()
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.CharField(max_length=512, blank=True)
    language = models.CharField(max_length=10, blank=True)
    country = models.CharField(max_length=2, blank=True)
    channel = models.CharField(max_length=20, choices=BookingChannel.choices)

    class Meta:
        db_table = "consent_record"
        ordering = ["-accepted_at"]
        indexes = [models.Index(fields=["company", "accepted_at"], name="consent_company_at_idx")]

    def __str__(self):
        return f"{self.get_kind_display()} v{self.version} @ {self.accepted_at:%Y-%m-%d %H:%M}"
