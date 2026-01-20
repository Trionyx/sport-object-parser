from __future__ import annotations

import os
import time
from typing import Callable

import redis
from django.http import HttpRequest, HttpResponse

from .errors import error_response


def _redis_client() -> redis.Redis:
    url = os.getenv("REDIS_URL", "redis://localhost:6379/0")
    return redis.from_url(url)


class RateLimitMiddleware:
    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]):
        self.get_response = get_response
        self.client = _redis_client()
        self.requests_per_minute = int(os.getenv("REQUESTS_PER_MINUTE", "60"))
        self.fail_open = os.getenv("RATE_LIMIT_FAIL_OPEN", "true").lower() in {"1", "true", "yes"}
        self.app_env = os.getenv("APP_ENV", "dev")

    def __call__(self, request: HttpRequest) -> HttpResponse:
        # Basic token/IP key
        token = request.headers.get("Authorization", "")
        ip = request.META.get("REMOTE_ADDR", "unknown")
        key = f"ratelimit:{token or ip}:{time.strftime('%Y%m%d%H%M')}"
        try:
            count = self.client.incr(key)
            if count == 1:
                self.client.expire(key, 60)
            
            # Add rate limit headers
            response = self.get_response(request)
            response["X-RateLimit-Limit"] = str(self.requests_per_minute)
            response["X-RateLimit-Remaining"] = str(max(0, self.requests_per_minute - count))
            response["X-RateLimit-Reset"] = str(int(time.time()) + 60)
            
            if count > self.requests_per_minute:
                return error_response(
                    code="RateLimited",
                    message="Too many requests",
                    status=429,
                    request=request,
                )
            
            return response
        except Exception:
            # On Redis failure, fail open in dev unless explicitly disabled.
            if self.fail_open or self.app_env == "dev":
                return self.get_response(request)
            return error_response(
                code="RateLimitUnavailable",
                message="Rate limiting unavailable",
                status=503,
                request=request,
            )


