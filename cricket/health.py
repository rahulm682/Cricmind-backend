from django.core.cache import cache
from django.db import connection
from django.http import JsonResponse
from django.views.decorators.http import require_safe


@require_safe
def health(request):
    """Liveness: the process is up. Never touches dependencies."""
    return JsonResponse({"status": "ok"})


@require_safe
def ready(request):
    """Readiness: the database answers. The cache is reported but is non-fatal."""
    checks = {}
    ok = True
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
        checks["database"] = "ok"
    except Exception:
        checks["database"] = "unavailable"
        ok = False
    try:
        cache.set("healthcheck", "1", 10)
        checks["cache"] = "ok" if cache.get("healthcheck") == "1" else "degraded"
    except Exception:
        checks["cache"] = "degraded"
    return JsonResponse({"status": "ok" if ok else "unavailable", "checks": checks}, status=200 if ok else 503)
