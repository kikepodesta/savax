from django.contrib import admin
from django.db import connection
from django.http import JsonResponse
from django.urls import include, path

from booking.api.api import api


def healthz(request):
    with connection.cursor() as cursor:
        cursor.execute("SELECT 1")
    return JsonResponse({"status": "ok"})


urlpatterns = [
    path("healthz", healthz),
    path("admin/", admin.site.urls),
    path("api/", api.urls),
    path("panel/", include("booking.urls_panel", namespace="panel")),
    path("", include("booking.urls_public", namespace="public")),
]
