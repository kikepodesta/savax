from django.contrib import admin
from django.contrib.auth.admin import UserAdmin
from django.core.exceptions import PermissionDenied
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from django.urls import path, reverse
from django.utils.html import format_html
from django.utils.translation import gettext_lazy as _
from django.views.decorators.clickjacking import xframe_options_sameorigin

from .models import (
    BaseRule,
    Client,
    Company,
    CustomUser,
    LegalDocument,
    MessageTemplate,
    Package,
    PaymentProvider,
    Plan,
    ScheduleException,
    Service,
    Tool,
    Worker,
)


@admin.register(CustomUser)
class CustomUserAdmin(UserAdmin):
    ordering = ("email",)
    list_display = ("email", "first_name", "last_name", "is_staff")
    search_fields = ("email",)
    fieldsets = (
        (None, {"fields": ("email", "password")}),
        ("Personal", {"fields": ("first_name", "last_name")}),
        ("Permissions", {"fields": ("is_active", "is_staff", "is_superuser", "groups", "user_permissions")}),
    )
    add_fieldsets = ((None, {"classes": ("wide",), "fields": ("email", "password1", "password2")}),)


@admin.register(Company)
class CompanyAdmin(admin.ModelAdmin):
    list_display = ("business_name", "slug", "country", "vertical_type", "plan", "subscription_status")
    list_filter = ("country", "vertical_type", "subscription_status")
    search_fields = ("business_name", "slug", "contact_email")
    prepopulated_fields = {"slug": ("business_name",)}


@admin.register(PaymentProvider)
class PaymentProviderAdmin(admin.ModelAdmin):
    list_display = ("company", "provider_type")
    exclude = ("credentials",)


for model in (Plan, Worker, Tool, Service, BaseRule, ScheduleException, Client, Package):
    admin.site.register(model)


@admin.register(MessageTemplate)
class MessageTemplateAdmin(admin.ModelAdmin):
    list_display = ("key", "channel", "country_label", "language_label", "subject", "is_active", "updated_at")
    list_filter = ("channel", "key", "country", "language", "is_active")
    search_fields = ("subject", "body_text", "body_html")
    readonly_fields = ("variables_help", "preview")
    fieldsets = (
        (None, {"fields": ("key", "channel", "country", "language", "is_active")}),
        (_("Contenido"), {"fields": ("subject", "preheader", "body_html", "body_text", "variables_help")}),
        ("WhatsApp", {"fields": ("whatsapp_template_name",), "classes": ("collapse",)}),
        (_("Vista previa"), {"fields": ("preview",)}),
    )

    @admin.display(description=_("País"))
    def country_label(self, obj):
        return obj.get_country_display() or _("Por defecto")

    @admin.display(description=_("Idioma"))
    def language_label(self, obj):
        return obj.get_language_display() or _("Cualquiera")

    @admin.display(description=_("Variables disponibles"))
    def variables_help(self, obj):
        from booking.services.message_defaults import COMMON_VARIABLES, VARIABLES

        names = VARIABLES.get(obj.key, []) + COMMON_VARIABLES if obj and obj.key else COMMON_VARIABLES
        return format_html(
            "{}<br><small>{}</small>",
            ", ".join(f"{{{{ {n} }}}}" for n in names),
            _("Sintaxis de plantillas de Django. Si no hay plantilla para el país/idioma se usa la de por defecto."),
        )

    @admin.display(description=_("Vista previa (datos de ejemplo)"))
    def preview(self, obj):
        from booking.services.message_defaults import SAMPLE_CONTEXT
        from booking.services.messaging import render_message

        if not obj or not obj.pk:
            return _("Guarda la plantilla para ver la vista previa.")
        try:
            msg = render_message(obj.key, obj.channel, obj.country, obj.language, SAMPLE_CONTEXT)
        except Exception as exc:  # template syntax errors are shown to the editor
            return format_html('<span style="color:#c0362c">{}</span>', exc)
        if msg.html:
            url = reverse("admin:core_messagetemplate_preview", args=[obj.pk])
            return format_html(
                '<p><strong>{}</strong> · <a href="{}" target="_blank">{}</a></p>'
                '<iframe sandbox src="{}" style="width:100%;max-width:680px;height:620px;border:1px solid #ddd;'
                'border-radius:8px;background:#fff"></iframe>',
                msg.subject,
                url,
                _("Abrir en otra pestaña"),
                url,
            )
        return format_html('<pre style="white-space:pre-wrap">{}</pre>', msg.text)

    def get_urls(self):
        return [
            path(
                "<uuid:pk>/preview/",
                self.admin_site.admin_view(xframe_options_sameorigin(self.preview_view)),
                name="core_messagetemplate_preview",
            ),
            *super().get_urls(),
        ]

    def preview_view(self, request, pk):
        from booking.services.message_defaults import SAMPLE_CONTEXT
        from booking.services.messaging import render_message

        obj = get_object_or_404(MessageTemplate, pk=pk)
        if not self.has_view_permission(request, obj):
            raise PermissionDenied
        msg = render_message(obj.key, obj.channel, obj.country, obj.language, SAMPLE_CONTEXT)
        response = HttpResponse(msg.html or msg.text, content_type="text/html" if msg.html else "text/plain")
        # Opaque origin, no scripts: editor HTML can never act with the admin's session.
        response["Content-Security-Policy"] = "sandbox; default-src 'none'; img-src * data:; style-src 'unsafe-inline'"
        return response


@admin.register(LegalDocument)
class LegalDocumentAdmin(admin.ModelAdmin):
    list_display = ("kind", "version", "country_label", "language_label", "effective_at", "is_active", "accepted")
    list_filter = ("kind", "country", "language", "is_active")
    search_fields = ("title", "version", "body")
    readonly_fields = ("content_hash", "published_at", "created_at", "public_link")
    actions = ["duplicate_as_new_version"]

    @admin.display(description=_("País"))
    def country_label(self, obj):
        return obj.get_country_display() or _("Por defecto")

    @admin.display(description=_("Idioma"))
    def language_label(self, obj):
        return obj.get_language_display() or _("Cualquiera")

    @admin.display(description=_("Aceptaciones"))
    def accepted(self, obj):
        return obj.acceptances.count()

    @admin.display(description=_("Página pública"))
    def public_link(self, obj):
        if not obj.pk:
            return "—"
        url = reverse("public:legal_document", args=[obj.pk])
        return format_html('<a href="{}" target="_blank">{}</a>', url, url)

    def get_readonly_fields(self, request, obj=None):
        fields = list(super().get_readonly_fields(request, obj))
        if obj and obj.is_locked:
            # Published / accepted text is legal evidence: publish changes as a new version instead.
            fields += [*LegalDocument.LOCKED_FIELDS, "effective_at"]
        return fields

    def has_delete_permission(self, request, obj=None):
        if obj and obj.acceptances.exists():
            return False
        return super().has_delete_permission(request, obj)

    @admin.action(description=_("Duplicar como nueva versión (borrador inactivo)"), permissions=["add"])
    def duplicate_as_new_version(self, request, queryset):
        from django.utils import timezone

        for doc in queryset:
            LegalDocument.objects.create(
                kind=doc.kind,
                country=doc.country,
                language=doc.language,
                version=f"{doc.version}-{timezone.now():%Y%m%d%H%M}"[:20],
                title=doc.title,
                body=doc.body,
                is_active=False,
            )
        self.message_user(request, _("Copias creadas como inactivas: edita versión y texto y actívalas."))
