from django.urls import path

from . import views_public as v

app_name = "public"

urlpatterns = [
    path("", v.home, name="home"),
    path("legal/d/<uuid:pk>/", v.legal_document, name="legal_document"),
    path("legal/<slug:kind>/", v.legal, name="legal"),
    path("b/<str:token>/", v.manage, name="manage"),
    path("b/<str:token>/cancel/", v.cancel, name="cancel"),
    path("b/<str:token>/reschedule/", v.reschedule, name="reschedule"),
    path("b/<str:token>/confirm/", v.confirm_hold, name="confirm_hold"),
    path("b/<str:token>/pay/", v.pay, name="pay"),
    path("b/<str:token>/pay/simulate/", v.pay_simulate, name="pay_simulate"),
    path("<slug:slug>/", v.company_home, name="company"),
    path("<slug:slug>/s/<uuid:service_id>/", v.service_slots, name="slots"),
    path("<slug:slug>/s/<uuid:service_id>/book/", v.book, name="book"),
    path("<slug:slug>/waitlist/", v.waitlist, name="waitlist"),
]
