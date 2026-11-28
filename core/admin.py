from django.contrib import admin
from django.contrib.auth.admin import UserAdmin

from .models import (
    BaseRule,
    Client,
    Company,
    CustomUser,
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
    list_display = ("business_name", "slug", "vertical_type", "plan", "subscription_status")
    prepopulated_fields = {"slug": ("business_name",)}


@admin.register(PaymentProvider)
class PaymentProviderAdmin(admin.ModelAdmin):
    list_display = ("company", "provider_type")
    exclude = ("credentials",)


for model in (Plan, Worker, Tool, Service, BaseRule, ScheduleException, Client, Package):
    admin.site.register(model)
