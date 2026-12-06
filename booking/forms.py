from decimal import Decimal, InvalidOperation

from django import forms
from django.contrib.auth.forms import AuthenticationForm, PasswordResetForm
from django.utils.translation import gettext_lazy as _

from booking.models import TimeRange
from booking.services.vertical_rules import allowed_policies
from core.models import BaseRule, Company, CustomUser, Modality, PaymentPolicy, ScheduleException, Service, Worker

RESERVED_SLUGS = {"b", "panel", "gestion", "api", "admin", "static", "media", "legal", "i18n", "healthz"}
PROHIBITED_KEYWORDS = ("sexual", "erótico", "erotico", "escort", "adult", "cura garantizada", "garantizado 100%")


CONSENT_FIELDS = (("TERMS", "terms_doc"), ("PRIVACY", "privacy_doc"))


def _doc_token(doc) -> str:
    return f"{doc.id}:{doc.content_hash}" if doc else ""


class LegalConsentMixin:
    """Consent checkbox linking the SAVAX legal documents in force, pinned to their id + content hash."""

    def setup_consent(self, company, documents):
        self.documents = documents or {}
        self.fields["gdpr_consent"] = forms.BooleanField(required=True, label=consent_label(company, self.documents))
        for kind, name in CONSENT_FIELDS:
            self.fields[name] = forms.CharField(
                required=False, widget=forms.HiddenInput, initial=_doc_token(self.documents.get(kind))
            )

    def check_consent_versions(self, cleaned):
        stale = [
            name
            for kind, name in CONSENT_FIELDS
            if cleaned.get(name) and cleaned[name] != _doc_token(self.documents.get(kind))
        ]
        if stale:
            data = self.data.copy()
            for kind, name in CONSENT_FIELDS:
                data[name] = _doc_token(self.documents.get(kind))
            data.pop("gdpr_consent", None)
            self.data = data
            raise forms.ValidationError(
                _("Hemos actualizado los términos legales mientras reservabas. Revísalos y vuelve a aceptarlos.")
            )


class HoldConsentForm(LegalConsentMixin, forms.Form):
    def __init__(self, *args, company, documents, **kwargs):
        super().__init__(*args, **kwargs)
        self.setup_consent(company, documents)

    def clean(self):
        cleaned = super().clean()
        self.check_consent_versions(cleaned)
        return cleaned


class BookingForm(LegalConsentMixin, forms.Form):
    client_name = forms.CharField(label=_("Nombre completo"), max_length=160)
    client_phone = forms.CharField(label=_("Teléfono"), max_length=30)
    client_email = forms.EmailField(label=_("Email"), required=False)
    modality = forms.ChoiceField(label=_("Modalidad"), choices=Modality.choices)
    client_notes = forms.CharField(label=_("Notas"), required=False, widget=forms.Textarea(attrs={"rows": 2}))

    def __init__(self, *args, service: Service, documents=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["modality"].choices = [c for c in Modality.choices if c[0] in service.allowed_modalities]
        self.setup_consent(service.company, documents)

    def clean(self):
        cleaned = super().clean()
        self.check_consent_versions(cleaned)
        return cleaned


def legal_url(kind: str, company, doc=None) -> str:
    from urllib.parse import urlencode

    from django.urls import reverse

    if doc:
        return reverse("public:legal_document", args=[doc.id])
    return reverse("public:legal", args=[kind.lower()]) + "?" + urlencode({"country": company.country})


def consent_label(company, documents):
    """Country privacy statement + links (new tab) to the SAVAX T&C and privacy policy in force."""
    from django.utils.html import conditional_escape, format_html
    from django.utils.safestring import mark_safe

    def link(kind, text):
        return format_html(
            '<a href="{}" target="_blank" rel="noopener">{}</a>', legal_url(kind, company, documents.get(kind)), text
        )

    sentence = conditional_escape(_("He leído y acepto los %(terms)s y la %(privacy)s de SAVAX.")) % {
        "terms": link("TERMS", _("Términos y condiciones")),
        "privacy": link("PRIVACY", _("Política de privacidad")),
    }
    return format_html("{} {}", company.country_config.privacy_consent, mark_safe(sentence))


class CheckoutForm(LegalConsentMixin, forms.Form):
    waiver = forms.BooleanField(
        required=True,
        label=_("Acepto la política de cancelación del servicio."),
    )

    def __init__(
        self,
        *args,
        require_disclaimer: bool = False,
        disclaimer_text: str = "",
        waiver_text=None,
        consent_company=None,
        consent_documents=None,
        **kwargs,
    ):
        super().__init__(*args, **kwargs)
        if waiver_text:
            self.fields["waiver"].label = waiver_text
        if require_disclaimer:
            self.fields["disclaimer"] = forms.BooleanField(required=True, label=disclaimer_text)
        self.needs_consent = consent_company is not None
        if self.needs_consent:
            self.setup_consent(consent_company, consent_documents)

    def clean(self):
        cleaned = super().clean()
        if self.needs_consent:
            self.check_consent_versions(cleaned)
        return cleaned


class WaitlistForm(forms.Form):
    client_name = forms.CharField(label=_("Nombre completo"), max_length=160)
    client_phone = forms.CharField(label=_("Teléfono"), max_length=30)
    client_email = forms.EmailField(label=_("Email"), required=False)
    desired_date = forms.DateField(label=_("Fecha deseada"), widget=forms.DateInput(attrs={"type": "date"}))
    time_range = forms.ChoiceField(label=_("Franja"), choices=TimeRange.choices)


class CentsField(forms.DecimalField):
    def __init__(self, **kwargs):
        kwargs.setdefault("max_digits", 9)
        kwargs.setdefault("decimal_places", 2)
        kwargs.setdefault("min_value", Decimal("0"))
        super().__init__(**kwargs)

    def prepare_value(self, value):
        if isinstance(value, int):
            return Decimal(value) / 100
        return value

    def clean(self, value):
        amount = super().clean(value)
        try:
            return int((amount or Decimal("0")) * 100)
        except InvalidOperation as exc:
            raise forms.ValidationError(_("Importe no válido")) from exc


class ServiceForm(forms.ModelForm):
    price_amount = CentsField(label=_("Precio (€)"))
    deposit_amount = CentsField(label=_("Depósito (€)"), required=False)
    allowed_modalities = forms.MultipleChoiceField(
        label=_("Modalidades"), choices=Modality.choices, widget=forms.CheckboxSelectMultiple
    )

    class Meta:
        model = Service
        fields = [
            "name",
            "description",
            "duration_mins",
            "buffer_mins",
            "price_amount",
            "payment_policy",
            "deposit_amount",
            "cancel_window_hrs",
            "is_package_eligible",
            "allowed_modalities",
            "is_active",
        ]
        labels = {
            "name": _("Nombre"),
            "description": _("Descripción"),
            "duration_mins": _("Duración (min)"),
            "buffer_mins": _("Margen tras la cita (min)"),
            "currency": _("Moneda"),
            "payment_policy": _("Política de pago"),
            "cancel_window_hrs": _("Plazo de cancelación (h)"),
            "is_package_eligible": _("Admite bonos"),
            "is_active": _("Activo"),
        }

    def __init__(self, *args, company, **kwargs):
        super().__init__(*args, **kwargs)
        self.company = company
        self.fields["price_amount"].label = _("Precio (%(currency)s)") % {"currency": company.currency}
        self.fields["deposit_amount"].label = _("Depósito (%(currency)s)") % {"currency": company.currency}
        allowed = allowed_policies(company)
        self.fields["payment_policy"].choices = [c for c in PaymentPolicy.choices if c[0] in allowed]

    def clean(self):
        data = super().clean()
        text = f"{data.get('name', '')} {data.get('description', '')}".lower()
        if any(k in text for k in PROHIBITED_KEYWORDS):
            raise forms.ValidationError(_("El servicio contiene términos prohibidos por los Términos de SAVAX."))
        if data.get("payment_policy") == PaymentPolicy.DEPOSIT and not data.get("deposit_amount"):
            self.add_error("deposit_amount", _("Indica el importe del depósito."))
        if (data.get("deposit_amount") or 0) > (data.get("price_amount") or 0):
            self.add_error("deposit_amount", _("El depósito no puede superar el precio."))
        return data

    def save(self, commit=True):
        self.instance.company = self.company
        self.instance.currency = self.company.currency
        return super().save(commit)


class CompanyScopedWorkerMixin:
    def _limit_worker(self, company):
        self.fields["worker"].queryset = Worker.objects.filter(company_id=company.id, is_active=True)
        self.fields["worker"].required = False
        self.fields["worker"].empty_label = _("Todo el negocio")


class BaseRuleForm(CompanyScopedWorkerMixin, forms.ModelForm):
    class Meta:
        model = BaseRule
        fields = ["worker", "day_of_week", "start_time", "end_time"]
        labels = {"worker": _("Profesional"), "day_of_week": _("Día"), "start_time": _("Desde"), "end_time": _("Hasta")}
        widgets = {
            "start_time": forms.TimeInput(attrs={"type": "time"}),
            "end_time": forms.TimeInput(attrs={"type": "time"}),
        }

    def __init__(self, *args, company, **kwargs):
        super().__init__(*args, **kwargs)
        self.company = company
        self._limit_worker(company)

    def clean(self):
        data = super().clean()
        if data.get("start_time") and data.get("end_time") and data["start_time"] >= data["end_time"]:
            raise forms.ValidationError(_("La hora de inicio debe ser anterior a la de fin."))
        return data

    def save(self, commit=True):
        self.instance.company = self.company
        return super().save(commit)


class ScheduleExceptionForm(CompanyScopedWorkerMixin, forms.ModelForm):
    class Meta:
        model = ScheduleException
        fields = ["worker", "date", "is_blocked", "custom_start", "custom_end"]
        labels = {
            "worker": _("Profesional"),
            "date": _("Fecha"),
            "is_blocked": _("Día bloqueado"),
            "custom_start": _("Horario especial desde"),
            "custom_end": _("Horario especial hasta"),
        }
        widgets = {
            "date": forms.DateInput(attrs={"type": "date"}),
            "custom_start": forms.TimeInput(attrs={"type": "time"}),
            "custom_end": forms.TimeInput(attrs={"type": "time"}),
        }

    def __init__(self, *args, company, **kwargs):
        super().__init__(*args, **kwargs)
        self.company = company
        self._limit_worker(company)

    def clean(self):
        data = super().clean()
        if not data.get("is_blocked"):
            start, end = data.get("custom_start"), data.get("custom_end")
            if not (start and end) or start >= end:
                raise forms.ValidationError(_("Indica un horario especial válido o marca el día como bloqueado."))
        return data

    def save(self, commit=True):
        self.instance.company = self.company
        return super().save(commit)


class ManualBookingForm(forms.Form):
    service = forms.ModelChoiceField(label=_("Servicio"), queryset=Service.objects.none())
    worker = forms.ModelChoiceField(label=_("Profesional"), queryset=Worker.objects.none(), required=False)
    start_at = forms.DateTimeField(label=_("Inicio"), widget=forms.DateTimeInput(attrs={"type": "datetime-local"}))
    client_name = forms.CharField(label=_("Cliente"), max_length=160)
    client_phone = forms.CharField(label=_("Teléfono"), max_length=30)
    client_email = forms.EmailField(label=_("Email"), required=False)
    collect_payment_online = forms.BooleanField(
        label=_("Enviar enlace de pago online (si el servicio lo requiere)"), required=False
    )

    def __init__(self, *args, company, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["service"].queryset = Service.objects.filter(company_id=company.id, is_active=True)
        self.fields["worker"].queryset = Worker.objects.filter(company_id=company.id, is_active=True)


class SignupForm(forms.Form):
    business_name = forms.CharField(label=_("Nombre del negocio"), max_length=200)
    slug = forms.SlugField(label=_("URL pública (slug)"), max_length=80)
    vertical_type = forms.ChoiceField(label=_("Sector"), choices=[])
    country = forms.ChoiceField(label=_("País"), choices=[])
    timezone = forms.ChoiceField(label=_("Zona horaria"), choices=[])
    owner_name = forms.CharField(label=_("Tu nombre"), max_length=120)
    email = forms.EmailField(label=_("Email"))
    password = forms.CharField(label=_("Contraseña"), widget=forms.PasswordInput, min_length=8)

    def __init__(self, *args, **kwargs):
        from core.countries import timezone_choices
        from core.models import Country, VerticalType

        super().__init__(*args, **kwargs)
        self.fields["vertical_type"].choices = VerticalType.choices
        self.fields["country"].choices = Country.choices
        self.fields["timezone"].choices = timezone_choices()

    def clean(self):
        from core.countries import get_country

        data = super().clean()
        country, tz = data.get("country"), data.get("timezone")
        if country and tz and tz not in get_country(country).timezones:
            data["timezone"] = get_country(country).default_timezone
        return data

    def clean_slug(self):
        from core.models import Company

        slug = self.cleaned_data["slug"]
        if (
            slug in {"b", "panel", "gestion", "api", "admin", "static", "i18n", "healthz"}
            or Company.objects.filter(slug=slug).exists()
        ):
            raise forms.ValidationError(_("Esta URL no está disponible."))
        return slug

    def clean_email(self):
        from core.models import CustomUser

        email = self.cleaned_data["email"].lower()
        if CustomUser.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError(_("Ya existe una cuenta con este email."))
        return email


class CompanyProfileForm(forms.ModelForm):
    class Meta:
        model = Company
        fields = [
            "business_name",
            "vertical_type",
            "timezone",
            "description",
            "contact_email",
            "contact_phone",
            "address",
            "website",
            "instagram",
            "logo",
            "brand_color",
            "brand_accent",
            "return_url",
            "min_advance_booking_mins",
            "no_show_threshold",
        ]
        labels = {
            "business_name": _("Nombre del negocio"),
            "vertical_type": _("Sector"),
            "timezone": _("Zona horaria"),
            "min_advance_booking_mins": _("Antelación mínima para reservar (min)"),
            "no_show_threshold": _("Ausencias para exigir pago por adelantado"),
        }
        help_texts = {
            "description": _("Se muestra en tu página de reservas."),
            "instagram": _("Tu usuario, sin @."),
        }
        widgets = {
            "description": forms.Textarea(attrs={"rows": 3}),
            "logo": forms.ClearableFileInput(attrs={"accept": "image/png,image/jpeg,image/webp"}),
            "brand_color": forms.TextInput(attrs={"type": "color"}),
            "brand_accent": forms.TextInput(attrs={"type": "color"}),
            "return_url": forms.URLInput(attrs={"placeholder": "https://tuweb.com/#reservas"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        country = self.instance.country_config
        self.fields["timezone"] = forms.ChoiceField(
            label=_("Zona horaria"), choices=[(tz, tz.replace("_", " ")) for tz in country.timezones]
        )
        self._old_logo = self.instance.logo.name if self.instance.logo else ""
        self.fields["logo"].help_text = _("PNG, JPG o WebP de hasta 2 MB. Mejor horizontal y con fondo transparente.")
        # Replace (not tweak) the fields so the server-side validators match the browser minimums.
        self.fields["min_advance_booking_mins"] = forms.IntegerField(
            label=_("Antelación mínima para reservar (min)"), min_value=0
        )
        self.fields["no_show_threshold"] = forms.IntegerField(
            label=_("Ausencias para exigir pago por adelantado"), min_value=1
        )
        self._old_vertical = self.instance.vertical_type

    def clean_contact_phone(self):
        from booking.services.exceptions import InvalidPhoneError
        from booking.services.phone import normalize_phone

        raw = self.cleaned_data.get("contact_phone", "").strip()
        if not raw:
            return ""
        try:
            return normalize_phone(raw, self.instance.country_config.phone_region)
        except InvalidPhoneError as exc:
            raise forms.ValidationError(_("Teléfono no válido.")) from exc

    def clean_logo(self):
        from django.conf import settings

        logo = self.cleaned_data.get("logo")
        if logo and hasattr(logo, "image"):
            if logo.size > settings.LOGO_MAX_BYTES:
                raise forms.ValidationError(_("El logo no puede superar los 2 MB."))
            if (logo.image.format or "").upper() not in ("PNG", "JPEG", "WEBP"):
                raise forms.ValidationError(_("Formato no admitido. Usa PNG, JPG o WebP."))
        return logo

    def clean_brand_color(self):
        return self.cleaned_data["brand_color"].lower()

    def clean_brand_accent(self):
        return self.cleaned_data["brand_accent"].lower()

    def clean_vertical_type(self):
        from booking.services.booking import payments_enabled
        from core.models import VerticalType

        vertical = self.cleaned_data["vertical_type"]
        company = self.instance
        if vertical == VerticalType.SPIRITUAL and self._old_vertical != VerticalType.SPIRITUAL:
            priced = Service.objects.filter(company_id=company.id, is_active=True, price_amount__gt=0)
            if priced.exists() and not payments_enabled(company):
                names = ", ".join(priced.values_list("name", flat=True)[:5])
                raise forms.ValidationError(
                    _(
                        "El sector espiritual exige cobro por adelantado. Activa los pagos online en «Pagos» "
                        "o despublica estos servicios antes de cambiar: %(names)s."
                    )
                    % {"names": names}
                )
        return vertical

    def clean_return_url(self):
        from urllib.parse import urlsplit

        url = self.cleaned_data.get("return_url", "")
        if url and urlsplit(url).scheme not in ("http", "https"):
            raise forms.ValidationError(_("Debe ser una página de tu web (http o https)."))
        return url

    def save(self, commit=True):
        company = super().save(commit)
        if commit and self._old_logo and "logo" in self.changed_data and company.logo.name != self._old_logo:
            company.logo.storage.delete(self._old_logo)
        return company

    def clean_instagram(self):
        value = self.cleaned_data.get("instagram", "").strip()
        for prefix in ("https://", "http://", "www.", "instagram.com/", "@"):
            value = value.removeprefix(prefix)
        return value.strip("/")


class AccountForm(forms.ModelForm):
    current_password = forms.CharField(
        label=_("Contraseña actual"),
        required=False,
        strip=False,
        widget=forms.PasswordInput(attrs={"autocomplete": "current-password"}),
        help_text=_("Solo es necesaria si cambias el email de acceso."),
    )

    class Meta:
        model = CustomUser
        fields = ["first_name", "last_name", "email"]
        labels = {"first_name": _("Nombre"), "last_name": _("Apellidos"), "email": _("Email de acceso")}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.old_email = self.instance.email

    @property
    def email_changed(self) -> bool:
        return (self.cleaned_data.get("email") or "").lower() != (self.old_email or "").lower()

    def clean_email(self):
        email = self.cleaned_data["email"].lower()
        if CustomUser.objects.filter(email__iexact=email).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError(_("Ya existe una cuenta con este email."))
        return email

    def clean(self):
        cleaned = super().clean()
        if "email" in cleaned and self.email_changed:
            password = cleaned.get("current_password") or ""
            if not self.instance.check_password(password):
                self.add_error("current_password", _("Introduce tu contraseña actual para cambiar el email."))
        return cleaned


class EmailAuthenticationForm(AuthenticationForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["username"].label = _("Email")
        self.fields["username"].widget.attrs.update({"autocomplete": "email", "placeholder": _("tu@negocio.com")})
        self.fields["password"].widget.attrs.update({"placeholder": "••••••••"})


class TemplatedPasswordResetForm(PasswordResetForm):
    """Sends the reset link through the admin-editable MessageTemplate (per country/language)."""

    def send_mail(self, subject_template_name, email_template_name, context, from_email, to_email, **kwargs):
        from django.conf import settings
        from django.urls import reverse
        from django.utils import translation

        from booking.services.messaging import queue_email
        from core.models import MessageKey, Worker

        user = context["user"]
        worker = Worker.objects.select_related("company").filter(user=user, is_active=True).first()
        company = worker.company if worker else None
        url = settings.SITE_URL + reverse(
            "panel:password_reset_confirm", kwargs={"uidb64": context["uid"], "token": context["token"]}
        )
        queue_email(
            MessageKey.PASSWORD_RESET,
            to_email,
            country=company.country if company else "",
            language=translation.get_language() or "",
            context={
                "user_name": user.first_name or user.email,
                "business_name": company.business_name if company else "",
                "action_url": url,
                "valid_hours": max(1, settings.PASSWORD_RESET_TIMEOUT // 3600),
            },
            company_id=company.id if company else None,
        )
