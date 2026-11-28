"""URL configuration for the CricMind backend."""
from django.conf import settings
from django.contrib import admin
from django.urls import include, path

from cricket.health import health, ready

urlpatterns = [
    path(settings.ADMIN_URL, admin.site.urls),
    # Operational endpoints (no auth, no throttling): use these for platform health checks.
    path("health/", health, name="health"),
    path("ready/", ready, name="ready"),
    path("api/v1/cricket/", include("cricket.urls")),
]

if settings.ENABLE_API_DOCS:
    from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView

    urlpatterns += [
        path("api/schema/", SpectacularAPIView.as_view(), name="schema"),
        path("api/docs/", SpectacularSwaggerView.as_view(url_name="schema"), name="docs"),
    ]
