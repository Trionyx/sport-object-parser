from __future__ import annotations

from typing import Any

from django.http import JsonResponse
from rest_framework.views import exception_handler as drf_exception_handler


def error_response(code: str, message: str, status: int, details: Any | None = None, request: Any | None = None):
    payload: dict[str, Any] = {
        "code": code,
        "message": message,
    }
    if details is not None:
        payload["details"] = details
    if request is not None and getattr(request, "request_id", None):
        payload["correlation_id"] = getattr(request, "request_id")
    return JsonResponse(payload, status=status)


def drf_exception_handler_with_unified_error(exc: Exception, context: dict[str, Any]):
    response = drf_exception_handler(exc, context)
    request = context.get("request")
    if response is not None:
        # Map DRF error to unified schema
        data = response.data
        message = (
            data.get("detail") if isinstance(data, dict) else str(data)
        ) or exc.__class__.__name__
        return error_response(
            code=exc.__class__.__name__,
            message=str(message),
            status=response.status_code,
            details=data if isinstance(data, dict) else None,
            request=request,
        )
    # Non-DRF exception -> 500
    return error_response(
        code=exc.__class__.__name__,
        message=str(exc) or "Internal Server Error",
        status=500,
        request=request,
    )


