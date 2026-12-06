from django.contrib import admin

from .models import Appointment, ConsentRecord, InteractionLog, Transaction, WaitlistEntry, WebhookEvent

CONSENT_FIELDS = (
    "kind",
    "version",
    "document",
    "accepted_at",
    "ip_address",
    "user_agent",
    "language",
    "country",
    "channel",
    "content_hash",
    "consent_text",
)


class ConsentInline(admin.TabularInline):
    model = ConsentRecord
    extra = 0
    can_delete = False
    fields = ("kind", "version", "accepted_at", "ip_address", "language", "channel", "content_hash")
    readonly_fields = fields

    def has_add_permission(self, request, obj=None):
        return False


@admin.register(ConsentRecord)
class ConsentRecordAdmin(admin.ModelAdmin):
    list_display = ("accepted_at", "company", "client", "kind", "version", "ip_address", "channel")
    list_filter = ("kind", "country", "channel")
    search_fields = ("client__full_name", "client__phone_e164", "ip_address", "version")
    readonly_fields = ("company", "appointment", "client", *CONSENT_FIELDS)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Appointment)
class AppointmentAdmin(admin.ModelAdmin):
    list_display = ("start_at", "company", "service", "client", "worker", "status", "booking_channel")
    list_filter = ("status", "booking_channel", "company")
    exclude = ("cancellation_token",)
    inlines = [ConsentInline]


@admin.register(Transaction)
class TransactionAdmin(admin.ModelAdmin):
    list_display = ("created_at", "company", "payment_status", "gross_amount", "currency", "payment_provider_intent_id")
    list_filter = ("payment_status",)


@admin.register(WaitlistEntry)
class WaitlistEntryAdmin(admin.ModelAdmin):
    list_display = ("created_at", "company", "service", "client", "desired_date", "time_range", "status")
    list_filter = ("status",)


admin.site.register(InteractionLog)
admin.site.register(WebhookEvent)
