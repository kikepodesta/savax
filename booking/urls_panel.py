from django.contrib.auth import views as auth_views
from django.urls import path

from . import views_panel as v

app_name = "panel"

urlpatterns = [
    path("login/", auth_views.LoginView.as_view(template_name="panel/login.html"), name="login"),
    path("logout/", auth_views.LogoutView.as_view(), name="logout"),
    path("signup/", v.signup, name="signup"),
    path("", v.agenda, name="agenda"),
    path("agenda/events/", v.agenda_events, name="agenda_events"),
    path("integrar/", v.integrate, name="integrate"),
    path("appointments/new/", v.appointment_new, name="appointment_new"),
    path("appointments/<uuid:pk>/", v.appointment_detail, name="appointment_detail"),
    path("appointments/<uuid:pk>/<str:action>/", v.appointment_action, name="appointment_action"),
    path("services/", v.services, name="services"),
    path("services/new/", v.service_edit, name="service_new"),
    path("services/<uuid:pk>/", v.service_edit, name="service_edit"),
    path("services/<uuid:pk>/delete/", v.service_delete, name="service_delete"),
    path("schedule/", v.schedule, name="schedule"),
    path("schedule/<uuid:pk>/delete/", v.base_rule_delete, name="base_rule_delete"),
    path("exceptions/", v.exceptions, name="exceptions"),
    path("exceptions/<uuid:pk>/delete/", v.exception_delete, name="exception_delete"),
    path("clients/", v.clients, name="clients"),
    path("clients/<uuid:pk>/", v.client_detail, name="client_detail"),
    path("waitlist/", v.waitlist, name="waitlist"),
    path("payments/", v.payments, name="payments"),
    path("payments/onboard/", v.payments_onboard, name="payments_onboard"),
    path("payments/refresh/", v.payments_refresh, name="payments_refresh"),
    path("payments/mercadopago/connect/", v.mercadopago_connect, name="mercadopago_connect"),
    path("payments/mercadopago/callback/", v.mercadopago_callback, name="mercadopago_callback"),
]
