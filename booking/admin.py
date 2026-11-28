from django.contrib import admin

from .models import Appointment, InteractionLog, Transaction, WaitlistEntry, WebhookEvent


@admin.register(Appointment)
class AppointmentAdmin(admin.ModelAdmin):
    list_display = ("start_at", "company", "service", "client", "worker", "status", "booking_channel")
    list_filter = ("status", "booking_channel", "company")
    exclude = ("cancellation_token",)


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
