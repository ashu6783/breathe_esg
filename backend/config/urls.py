from django.contrib import admin
from django.urls import path, include, re_path
from django.conf import settings
from django.http import HttpResponse, HttpResponseNotFound
from rest_framework.routers import DefaultRouter
from rest_framework.authtoken.views import obtain_auth_token

from core.views import (
    ActivityRecordViewSet, IngestionBatchViewSet, summary, my_orgs,
)
from ingestion.views import upload

router = DefaultRouter()
router.register("records", ActivityRecordViewSet, basename="records")
router.register("batches", IngestionBatchViewSet, basename="batches")


def spa_index(request):
    """Serve the built React index.html for any non-API client route.

    Asset files (/assets/*) are served by WhiteNoise before reaching here;
    this only catches client-router paths like / and /upload so a hard refresh
    or deep link still loads the app.
    """
    index = settings.FRONTEND_DIST / "index.html" if hasattr(settings, "FRONTEND_DIST") else None
    if index and index.exists():
        return HttpResponse(index.read_text(encoding="utf-8"))
    return HttpResponseNotFound("Frontend build not found. Run the frontend build, or use the API at /api/.")


urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/auth/token/", obtain_auth_token),
    path("api/me/orgs/", my_orgs),
    path("api/summary/", summary),
    path("api/ingest/upload/", upload),
    path("api/", include(router.urls)),
    # Catch-all SPA fallback. Excludes api/, admin/, static/ so those resolve normally.
    re_path(r"^(?!api/|admin/|static/).*$", spa_index),
]
