"""Consistent API error envelope: {"error": "<message>", ...extra}."""
import math

from rest_framework.exceptions import Throttled, ValidationError
from rest_framework.views import exception_handler as drf_exception_handler


def _first_message(data) -> str:
    if isinstance(data, dict):
        for key, value in data.items():
            message = _first_message(value)
            if message:
                return message if key in ("non_field_errors", "detail") else f"{key}: {message}"
        return ""
    if isinstance(data, (list, tuple)):
        for item in data:
            message = _first_message(item)
            if message:
                return message
        return ""
    return str(data)


def api_exception_handler(exc, context):
    response = drf_exception_handler(exc, context)
    if response is None:
        return None  # unhandled -> Django 500 (reported to Sentry/logs)

    data = response.data
    if isinstance(exc, ValidationError):
        response.data = {"error": _first_message(data) or "Invalid input.", "fields": data}
    elif isinstance(data, dict) and "detail" in data:
        detail = data["detail"]
        response.data = {
            "error": str(detail),
            "detail": str(detail),  # kept for clients that read DRF's default key
            "code": getattr(detail, "code", None),
        }
    if isinstance(exc, Throttled) and exc.wait:
        response.data["retry_after"] = int(math.ceil(exc.wait))
    return response
