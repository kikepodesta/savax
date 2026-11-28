from decimal import Decimal, InvalidOperation

from django import forms

from booking.models import TimeRange
from booking.services.vertical_rules import allowed_policies
from core.models import BaseRule, Modality, PaymentPolicy, ScheduleException, Service, Worker

PROHIBITED_KEYWORDS = ("sexual", "erótico", "erotico", "escort", "adult", "cura garantizada", "garantizado 100%")


class BookingForm(forms.Form):
    client_name = forms.CharField(label="Nombre completo", max_length=160)
    client_phone = forms.CharField(label="Teléfono", max_length=30)
    client_email = forms.EmailField(label="Email", required=False)
    modality = forms.ChoiceField(label="Modalidad", choices=Modality.choices)
    client_notes = forms.CharField(label="Notas", required=False, widget=forms.Textarea(attrs={"rows": 2}))
    gdpr_consent = forms.BooleanField(
        label="Acepto el tratamiento de mis datos para gestionar la cita (RGPD).", required=True
    )

    def __init__(self, *args, service: Service, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["modality"].choices = [c for c in Modality.choices if c[0] in service.allowed_modalities]


class CheckoutForm(forms.Form):
    waiver = forms.BooleanField(
        required=True,
        label=(
            "Acepto la política de cancelación y renuncio expresamente al derecho de desistimiento "
            "para un servicio con fecha determinada (art. 103 TRLGDCU)."
        ),
    )

    def __init__(self, *args, require_disclaimer: bool = False, disclaimer_text: str = "", **kwargs):
        super().__init__(*args, **kwargs)
        if require_disclaimer:
            self.fields["disclaimer"] = forms.BooleanField(required=True, label=disclaimer_text)


class WaitlistForm(forms.Form):
    client_name = forms.CharField(label="Nombre completo", max_length=160)
    client_phone = forms.CharField(label="Teléfono", max_length=30)
    client_email = forms.EmailField(label="Email", required=False)
    desired_date = forms.DateField(label="Fecha deseada", widget=forms.DateInput(attrs={"type": "date"}))
    time_range = forms.ChoiceField(label="Franja", choices=TimeRange.choices)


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
            raise forms.ValidationError("Importe no válido") from exc


class ServiceForm(forms.ModelForm):
    price_amount = CentsField(label="Precio (€)")
    deposit_amount = CentsField(label="Depósito (€)", required=False)
    allowed_modalities = forms.MultipleChoiceField(
        label="Modalidades", choices=Modality.choices, widget=forms.CheckboxSelectMultiple
    )

    class Meta:
        model = Service
        fields = [
            "name",
            "description",
            "duration_mins",
            "buffer_mins",
            "price_amount",
            "currency",
            "payment_policy",
            "deposit_amount",
            "cancel_window_hrs",
            "is_package_eligible",
            "allowed_modalities",
            "is_active",
        ]
        labels = {
            "name": "Nombre",
            "description": "Descripción",
            "duration_mins": "Duración (min)",
            "buffer_mins": "Margen tras la cita (min)",
            "currency": "Moneda",
            "payment_policy": "Política de pago",
            "cancel_window_hrs": "Plazo de cancelación (h)",
            "is_package_eligible": "Admite bonos",
            "is_active": "Activo",
        }

    def __init__(self, *args, company, **kwargs):
        super().__init__(*args, **kwargs)
        self.company = company
        allowed = allowed_policies(company)
        self.fields["payment_policy"].choices = [c for c in PaymentPolicy.choices if c[0] in allowed]

    def clean(self):
        data = super().clean()
        text = f"{data.get('name', '')} {data.get('description', '')}".lower()
        if any(k in text for k in PROHIBITED_KEYWORDS):
            raise forms.ValidationError("El servicio contiene términos prohibidos por los Términos de SAVAX.")
        if data.get("payment_policy") == PaymentPolicy.DEPOSIT and not data.get("deposit_amount"):
            self.add_error("deposit_amount", "Indica el importe del depósito.")
        if (data.get("deposit_amount") or 0) > (data.get("price_amount") or 0):
            self.add_error("deposit_amount", "El depósito no puede superar el precio.")
        return data

    def save(self, commit=True):
        self.instance.company = self.company
        return super().save(commit)


class CompanyScopedWorkerMixin:
    def _limit_worker(self, company):
        self.fields["worker"].queryset = Worker.objects.filter(company_id=company.id, is_active=True)
        self.fields["worker"].required = False
        self.fields["worker"].empty_label = "Todo el negocio"


class BaseRuleForm(CompanyScopedWorkerMixin, forms.ModelForm):
    class Meta:
        model = BaseRule
        fields = ["worker", "day_of_week", "start_time", "end_time"]
        labels = {"worker": "Profesional", "day_of_week": "Día", "start_time": "Desde", "end_time": "Hasta"}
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
            raise forms.ValidationError("La hora de inicio debe ser anterior a la de fin.")
        return data

    def save(self, commit=True):
        self.instance.company = self.company
        return super().save(commit)


class ScheduleExceptionForm(CompanyScopedWorkerMixin, forms.ModelForm):
    class Meta:
        model = ScheduleException
        fields = ["worker", "date", "is_blocked", "custom_start", "custom_end"]
        labels = {
            "worker": "Profesional",
            "date": "Fecha",
            "is_blocked": "Día bloqueado",
            "custom_start": "Horario especial desde",
            "custom_end": "Horario especial hasta",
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
                raise forms.ValidationError("Indica un horario especial válido o marca el día como bloqueado.")
        return data

    def save(self, commit=True):
        self.instance.company = self.company
        return super().save(commit)


class ManualBookingForm(forms.Form):
    service = forms.ModelChoiceField(label="Servicio", queryset=Service.objects.none())
    worker = forms.ModelChoiceField(label="Profesional", queryset=Worker.objects.none(), required=False)
    start_at = forms.DateTimeField(label="Inicio", widget=forms.DateTimeInput(attrs={"type": "datetime-local"}))
    client_name = forms.CharField(label="Cliente", max_length=160)
    client_phone = forms.CharField(label="Teléfono", max_length=30)
    client_email = forms.EmailField(label="Email", required=False)
    collect_payment_online = forms.BooleanField(
        label="Enviar enlace de pago online (si el servicio lo requiere)", required=False
    )

    def __init__(self, *args, company, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["service"].queryset = Service.objects.filter(company_id=company.id, is_active=True)
        self.fields["worker"].queryset = Worker.objects.filter(company_id=company.id, is_active=True)


class SignupForm(forms.Form):
    business_name = forms.CharField(label="Nombre del negocio", max_length=200)
    slug = forms.SlugField(label="URL pública (slug)", max_length=80)
    vertical_type = forms.ChoiceField(label="Sector", choices=[])
    owner_name = forms.CharField(label="Tu nombre", max_length=120)
    email = forms.EmailField(label="Email")
    password = forms.CharField(label="Contraseña", widget=forms.PasswordInput, min_length=8)

    def __init__(self, *args, **kwargs):
        from core.models import VerticalType

        super().__init__(*args, **kwargs)
        self.fields["vertical_type"].choices = VerticalType.choices

    def clean_slug(self):
        from core.models import Company

        slug = self.cleaned_data["slug"]
        if slug in {"b", "panel", "api", "admin", "static"} or Company.objects.filter(slug=slug).exists():
            raise forms.ValidationError("Esta URL no está disponible.")
        return slug

    def clean_email(self):
        from core.models import CustomUser

        email = self.cleaned_data["email"].lower()
        if CustomUser.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError("Ya existe una cuenta con este email.")
        return email
