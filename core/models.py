import uuid

from django.conf import settings
from django.contrib.auth.models import AbstractUser, BaseUserManager
from django.contrib.postgres.fields import ArrayField
from django.core.validators import RegexValidator
from django.db import models
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from .fields import EncryptedJSONField


class VerticalType(models.TextChoices):
    WELLNESS = "WELLNESS", _("Bienestar")
    SPIRITUAL = "SPIRITUAL", _("Espiritual")
    BEAUTY = "BEAUTY", _("Belleza")
    PROFESSIONAL = "PROFESSIONAL", _("Servicios profesionales")


class Country(models.TextChoices):
    ES = "ES", _("España")
    MX = "MX", _("México")
    AR = "AR", _("Argentina")


class SubscriptionStatus(models.TextChoices):
    ACTIVE = "ACTIVE", "Active"
    PAST_DUE = "PAST_DUE", "Past due"
    CANCELLED = "CANCELLED", "Cancelled"


class PlanName(models.TextChoices):
    BASIC = "BASIC", "Basic"
    PROFESSIONAL = "PROFESSIONAL", "Professional"
    INTEGRAL = "INTEGRAL", "Integral"


class WorkerRole(models.TextChoices):
    OWNER = "OWNER", "Owner"
    STAFF = "STAFF", "Staff"


class ToolType(models.TextChoices):
    MATERIAL = "MATERIAL", "Material"
    MACHINE = "MACHINE", "Machine"


class PaymentPolicy(models.TextChoices):
    FREE = "FREE", _("Gratis")
    DEPOSIT = "DEPOSIT", _("Depósito")
    FULL_PREPAY = "FULL_PREPAY", _("Prepago completo")
    AUTH_CAPTURE = "AUTH_CAPTURE", _("SAVAX Secure (preautorización)")


class Modality(models.TextChoices):
    IN_PERSON = "IN_PERSON", _("Presencial")
    ONLINE = "ONLINE", _("Online")
    PHONE = "PHONE", _("Teléfono")


class PackageStatus(models.TextChoices):
    ACTIVE = "ACTIVE", "Active"
    EXHAUSTED = "EXHAUSTED", "Exhausted"
    EXPIRED = "EXPIRED", "Expired"


class ProviderType(models.TextChoices):
    STRIPE_CONNECT = "STRIPE_CONNECT", "Stripe Connect"
    MERCADO_PAGO = "MERCADO_PAGO", "Mercado Pago"
    OTHER = "OTHER", "Other"


class CustomUserManager(BaseUserManager):
    use_in_migrations = True

    def _create_user(self, email, password, **extra_fields):
        if not email:
            raise ValueError("Email is required")
        email = self.normalize_email(email)
        user = self.model(email=email, **extra_fields)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_user(self, email, password=None, **extra_fields):
        extra_fields.setdefault("is_staff", False)
        extra_fields.setdefault("is_superuser", False)
        return self._create_user(email, password, **extra_fields)

    def create_superuser(self, email, password=None, **extra_fields):
        extra_fields.setdefault("is_staff", True)
        extra_fields.setdefault("is_superuser", True)
        return self._create_user(email, password, **extra_fields)


class CustomUser(AbstractUser):
    username = None
    email = models.EmailField(unique=True)

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS: list[str] = []

    objects = CustomUserManager()

    class Meta:
        db_table = "custom_user"

    def __str__(self):
        return self.email


class Plan(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=20, choices=PlanName.choices, unique=True)
    setup = models.JSONField(default=dict, blank=True)
    data = models.JSONField(default=dict, blank=True)

    class Meta:
        db_table = "plan"

    def __str__(self):
        return self.name


HEX_COLOR_VALIDATOR = RegexValidator(r"^#[0-9a-fA-F]{6}$", _("Usa un color en formato #RRGGBB."))


def company_logo_path(instance, filename):
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else "png"
    return f"logos/{instance.id}/{uuid.uuid4().hex[:12]}.{ext}"


class Company(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    business_name = models.CharField(max_length=200)
    slug = models.SlugField(max_length=80, unique=True)
    vertical_type = models.CharField(max_length=20, choices=VerticalType.choices)
    plan = models.ForeignKey(Plan, on_delete=models.PROTECT, related_name="companies")
    subscription_status = models.CharField(
        max_length=20, choices=SubscriptionStatus.choices, default=SubscriptionStatus.ACTIVE
    )
    ai_phone_number = models.CharField(max_length=20, null=True, blank=True)
    forward_fallback_phone = models.CharField(max_length=20, null=True, blank=True)
    whatsapp_business_id = models.CharField(max_length=64, null=True, blank=True)
    external_calendar_sync = models.JSONField(default=dict, blank=True)
    country = models.CharField(max_length=2, choices=Country.choices, default=Country.ES)
    timezone = models.CharField(max_length=64, default="Europe/Madrid")
    no_show_threshold = models.PositiveIntegerField(default=2)
    min_advance_booking_mins = models.PositiveIntegerField(default=60)
    description = models.TextField(_("Descripción"), blank=True)
    contact_email = models.EmailField(_("Email de contacto"), blank=True)
    contact_phone = models.CharField(_("Teléfono de contacto"), max_length=20, blank=True)
    address = models.CharField(_("Dirección"), max_length=255, blank=True)
    website = models.URLField(_("Web"), blank=True)
    instagram = models.CharField(_("Instagram"), max_length=60, blank=True)
    logo = models.ImageField(_("Logo"), upload_to=company_logo_path, blank=True)
    brand_color = models.CharField(
        _("Color principal"), max_length=7, default="#0f5ca1", validators=[HEX_COLOR_VALIDATOR]
    )
    brand_accent = models.CharField(
        _("Color secundario"), max_length=7, default="#2a8fbe", validators=[HEX_COLOR_VALIDATOR]
    )
    return_url = models.URLField(
        _("Volver a tu web"),
        blank=True,
        help_text=_("Página a la que vuelve el cliente después de reservar, p. ej. https://tuweb.com/#reservas."),
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "company"
        verbose_name_plural = "companies"

    def __str__(self):
        return self.business_name

    @property
    def is_spiritual(self) -> bool:
        return self.vertical_type == VerticalType.SPIRITUAL

    @property
    def country_config(self):
        from core.countries import get_country

        return get_country(self.country)

    @property
    def currency(self) -> str:
        return self.country_config.currency

    @property
    def language(self) -> str:
        return self.country_config.language


class Worker(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    company = models.ForeignKey(Company, on_delete=models.CASCADE, related_name="workers")
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="workers"
    )
    name = models.CharField(max_length=120)
    role = models.CharField(max_length=10, choices=WorkerRole.choices, default=WorkerRole.STAFF)
    is_active = models.BooleanField(default=True)

    class Meta:
        db_table = "worker"
        ordering = ["name"]

    def __str__(self):
        return self.name


class Tool(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    company = models.ForeignKey(Company, on_delete=models.CASCADE, related_name="tools")
    name = models.CharField(max_length=120)
    type = models.CharField(max_length=10, choices=ToolType.choices)
    is_active = models.BooleanField(default=True)

    class Meta:
        db_table = "tool"
        ordering = ["name"]

    def __str__(self):
        return self.name


def default_modalities():
    return [Modality.IN_PERSON]


class Service(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    company = models.ForeignKey(Company, on_delete=models.CASCADE, related_name="services")
    name = models.CharField(max_length=160)
    description = models.TextField(blank=True)
    duration_mins = models.PositiveIntegerField()
    buffer_mins = models.PositiveIntegerField(default=0)
    price_amount = models.PositiveIntegerField(help_text="Cents")
    currency = models.CharField(max_length=3, default="EUR")
    payment_policy = models.CharField(max_length=20, choices=PaymentPolicy.choices, default=PaymentPolicy.FREE)
    deposit_amount = models.PositiveIntegerField(default=0, help_text="Cents")
    cancel_window_hrs = models.PositiveIntegerField(default=24)
    is_package_eligible = models.BooleanField(default=False)
    allowed_modalities = ArrayField(
        models.CharField(max_length=20, choices=Modality.choices), default=default_modalities
    )
    required_tool = models.ForeignKey(Tool, on_delete=models.SET_NULL, null=True, blank=True, related_name="services")
    is_active = models.BooleanField(default=True)

    class Meta:
        db_table = "service"
        ordering = ["name"]

    def __str__(self):
        return self.name

    @property
    def block_minutes(self) -> int:
        return self.duration_mins + self.buffer_mins


class BaseRule(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    company = models.ForeignKey(Company, on_delete=models.CASCADE, related_name="base_rules")
    worker = models.ForeignKey(Worker, on_delete=models.CASCADE, null=True, blank=True, related_name="base_rules")
    day_of_week = models.PositiveSmallIntegerField(
        choices=[
            (0, "Lunes"),
            (1, "Martes"),
            (2, "Miércoles"),
            (3, "Jueves"),
            (4, "Viernes"),
            (5, "Sábado"),
            (6, "Domingo"),
        ]
    )
    start_time = models.TimeField()
    end_time = models.TimeField()

    class Meta:
        db_table = "base_rule"
        ordering = ["day_of_week", "start_time"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(start_time__lt=models.F("end_time")), name="base_rule_start_before_end"
            ),
            models.CheckConstraint(condition=models.Q(day_of_week__lte=6), name="base_rule_valid_day"),
        ]


class ScheduleException(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    company = models.ForeignKey(Company, on_delete=models.CASCADE, related_name="schedule_exceptions")
    worker = models.ForeignKey(
        Worker, on_delete=models.CASCADE, null=True, blank=True, related_name="schedule_exceptions"
    )
    date = models.DateField()
    is_blocked = models.BooleanField(default=True)
    custom_start = models.TimeField(null=True, blank=True)
    custom_end = models.TimeField(null=True, blank=True)

    class Meta:
        db_table = "schedule_exception"
        ordering = ["date"]


class Client(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    company = models.ForeignKey(Company, on_delete=models.CASCADE, related_name="clients")
    full_name = models.CharField(max_length=160)
    phone_e164 = models.CharField(max_length=20, db_index=True)
    email = models.EmailField(null=True, blank=True)
    no_show_count = models.PositiveIntegerField(default=0)
    total_spent = models.PositiveIntegerField(default=0, help_text="Cents")
    gdpr_consent_at = models.DateTimeField(null=True, blank=True)
    notes = models.TextField(blank=True)

    class Meta:
        db_table = "client"
        ordering = ["full_name"]
        constraints = [
            models.UniqueConstraint(fields=["company", "phone_e164"], name="client_unique_phone_per_company"),
        ]

    def __str__(self):
        return f"{self.full_name} ({self.phone_e164})"


class Package(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    company = models.ForeignKey(Company, on_delete=models.CASCADE, related_name="packages")
    client = models.ForeignKey(Client, on_delete=models.CASCADE, related_name="packages")
    service = models.ForeignKey(Service, on_delete=models.CASCADE, related_name="packages")
    total_sessions = models.PositiveIntegerField()
    remaining_sessions = models.PositiveIntegerField()
    expires_at = models.DateTimeField(null=True, blank=True)
    status = models.CharField(max_length=10, choices=PackageStatus.choices, default=PackageStatus.ACTIVE)

    class Meta:
        db_table = "package"

    def is_redeemable(self, at=None) -> bool:
        at = at or timezone.now()
        return (
            self.status == PackageStatus.ACTIVE
            and self.remaining_sessions > 0
            and (self.expires_at is None or self.expires_at > at)
        )


class PaymentProvider(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    company = models.ForeignKey(Company, on_delete=models.CASCADE, related_name="payment_providers")
    provider_type = models.CharField(max_length=20, choices=ProviderType.choices, default=ProviderType.STRIPE_CONNECT)
    credentials = EncryptedJSONField(null=True, blank=True)
    extra_data = models.JSONField(default=dict, blank=True)

    class Meta:
        db_table = "payment_provider"

    @property
    def stripe_account_id(self) -> str | None:
        return self.extra_data.get("stripe_account_id")

    @property
    def charges_enabled(self) -> bool:
        return bool(self.extra_data.get("charges_enabled"))


class MessageChannel(models.TextChoices):
    EMAIL = "EMAIL", "Email"
    WHATSAPP = "WHATSAPP", "WhatsApp"


class MessageKey(models.TextChoices):
    PASSWORD_RESET = "PASSWORD_RESET", _("Recuperar contraseña")
    PASSWORD_CHANGED = "PASSWORD_CHANGED", _("Contraseña cambiada")
    WELCOME = "WELCOME", _("Bienvenida al registrarse")
    EMAIL_CHANGED = "EMAIL_CHANGED", _("Email de acceso cambiado")


class MessageTemplate(models.Model):
    TEMPLATE_FIELDS = ("subject", "preheader", "body_html", "body_text")

    """Admin-editable message copy. Resolution: country+language -> country -> language -> default (blank)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    key = models.CharField(_("Mensaje"), max_length=40, choices=MessageKey.choices)
    channel = models.CharField(_("Canal"), max_length=10, choices=MessageChannel.choices, default=MessageChannel.EMAIL)
    country = models.CharField(
        _("País"), max_length=2, choices=Country.choices, blank=True, help_text=_("Vacío = plantilla por defecto.")
    )
    language = models.CharField(
        _("Idioma"), max_length=10, choices=settings.LANGUAGES, blank=True, help_text=_("Vacío = cualquier idioma.")
    )
    subject = models.CharField(_("Asunto"), max_length=200, blank=True)
    preheader = models.CharField(
        _("Preencabezado"),
        max_length=200,
        blank=True,
        help_text=_("Texto corto que ven los clientes de correo junto al asunto."),
    )
    body_html = models.TextField(_("Cuerpo HTML"), blank=True)
    body_text = models.TextField(_("Cuerpo texto"), help_text=_("Versión texto plano (email) o mensaje de WhatsApp."))
    whatsapp_template_name = models.CharField(
        _("Plantilla de WhatsApp (Meta)"),
        max_length=120,
        blank=True,
        help_text=_("Nombre de la plantilla aprobada en Meta."),
    )
    is_active = models.BooleanField(_("Activa"), default=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "message_template"
        ordering = ("key", "channel", "country", "language")
        constraints = [
            models.UniqueConstraint(
                fields=["key", "channel", "country", "language"], name="uniq_message_template_scope"
            )
        ]
        verbose_name = _("plantilla de mensaje")
        verbose_name_plural = _("plantillas de mensajes")

    def clean(self):
        from django.core.exceptions import ValidationError
        from django.template import TemplateSyntaxError

        from booking.services.messaging import validate_template_source

        errors = {}
        for name in self.TEMPLATE_FIELDS:
            try:
                validate_template_source(getattr(self, name))
            except TemplateSyntaxError as exc:
                errors[name] = _("Plantilla no válida: %(error)s") % {"error": exc}
        if errors:
            raise ValidationError(errors)

    def __str__(self):
        return f"{self.get_key_display()} · {self.channel} · {self.country or 'default'} · {self.language or '*'}"


class LegalDocumentKind(models.TextChoices):
    TERMS = "TERMS", _("Términos y condiciones")
    PRIVACY = "PRIVACY", _("Política de privacidad")


class LegalDocument(models.Model):
    """Versioned SAVAX legal text shown to end clients. Resolution like MessageTemplate: country+language -> default."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    kind = models.CharField(_("Documento"), max_length=10, choices=LegalDocumentKind.choices)
    country = models.CharField(
        _("País"), max_length=2, choices=Country.choices, blank=True, help_text=_("Vacío = documento por defecto.")
    )
    language = models.CharField(
        _("Idioma"), max_length=10, choices=settings.LANGUAGES, blank=True, help_text=_("Vacío = cualquier idioma.")
    )
    version = models.CharField(_("Versión"), max_length=20, help_text=_("Ej.: 1.0, 2026-12."))
    title = models.CharField(_("Título"), max_length=200)
    body = models.TextField(_("Contenido (HTML)"))
    effective_at = models.DateTimeField(
        _("Vigente desde"), default=timezone.now, help_text=_("Se usa la versión vigente más reciente.")
    )
    is_active = models.BooleanField(_("Activo"), default=True)
    content_hash = models.CharField(_("Huella SHA-256"), max_length=64, editable=False)
    published_at = models.DateTimeField(_("Publicado"), null=True, blank=True, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "legal_document"
        ordering = ["kind", "country", "language", "-effective_at"]
        constraints = [
            models.UniqueConstraint(fields=["kind", "country", "language", "version"], name="legal_doc_version_uniq")
        ]
        verbose_name = _("documento legal")
        verbose_name_plural = _("documentos legales")

    def __str__(self):
        return f"{self.get_kind_display()} v{self.version} · {self.country or '*'} · {self.language or '*'}"

    def compute_hash(self) -> str:
        import hashlib

        return hashlib.sha256(f"{self.title}\n{self.body}".encode()).hexdigest()

    LOCKED_FIELDS = ("kind", "country", "language", "version", "title", "body")

    @property
    def is_locked(self) -> bool:
        """Once shown to clients (published or accepted) the text is evidence and can't change in place."""
        if not self.pk:
            return False
        return bool(
            self.published_at or (self.is_active and self.effective_at <= timezone.now()) or self.acceptances.exists()
        )

    def save(self, *args, **kwargs):
        from django.core.exceptions import ValidationError

        from core.sanitize import clean_legal_html

        self.body = clean_legal_html(self.body)
        old = LegalDocument.objects.filter(pk=self.pk).first() if self.pk else None
        if old is not None and old.is_locked:
            if any(getattr(old, f) != getattr(self, f) for f in self.LOCKED_FIELDS):
                raise ValidationError(_("Documento publicado: crea una versión nueva en lugar de editarlo."))
        self.content_hash = self.compute_hash()
        if not self.published_at and self.is_active and self.effective_at <= timezone.now():
            self.published_at = timezone.now()
        super().save(*args, **kwargs)
