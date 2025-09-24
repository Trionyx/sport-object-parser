from __future__ import annotations

import os
from typing import Callable

from django.http import HttpRequest, HttpResponse

from .errors import error_response


EXEMPT_PATHS = {
    "/health",
    "/docs",
    "/schema",
    "/static/",
}


class TokenAuthMiddleware:
    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]):
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        path = request.path
        if any(path == p or path.startswith(p) for p in EXEMPT_PATHS):
            return self.get_response(request)

        header = request.headers.get("Authorization", "").strip()
        if not header:
            return error_response(
                code="Unauthorized",
                message="Missing token",
                status=401,
                request=request,
            )

        lower_header = header.lower()
        if lower_header.startswith("token "):
            provided = header[6:].strip()
        elif lower_header.startswith("bearer "):
            provided = header[7:].strip()
        else:
            provided = header
        expected = os.getenv("API_TOKEN", "").strip()
        if not expected or provided != expected:
            return error_response(
                code="Unauthorized",
                message="Invalid token",
                status=401,
                request=request,
            )

        return self.get_response(request)


