from django.conf import settings
from django.contrib import admin
from django.db import connection
from django.http import HttpResponsePermanentRedirect, JsonResponse
from django.urls import include, path, re_path
from django.views.static import serve

from booking.api.api import api


def healthz(request):
    with connection.cursor() as cursor:
        cursor.execute("SELECT 1")
    return JsonResponse({"status": "ok"})


def legacy_panel_redirect(request, rest=""):
    query = request.META.get("QUERY_STRING")
    return HttpResponsePermanentRedirect(f"/gestion/{rest}" + (f"?{query}" if query else ""))


urlpatterns = [
    path("healthz", healthz),
    path("admin/", admin.site.urls),
    path("api/", api.urls),
    path("i18n/", include("django.conf.urls.i18n")),
    path("gestion/", include("booking.urls_panel", namespace="panel")),
    path("panel/", legacy_panel_redirect),
    path("panel/<path:rest>", legacy_panel_redirect),
]
if settings.SERVE_MEDIA:
    urlpatterns.append(re_path(r"^media/(?P<path>.*)$", serve, {"document_root": settings.MEDIA_ROOT}))
urlpatterns.append(path("", include("booking.urls_public", namespace="public")))
