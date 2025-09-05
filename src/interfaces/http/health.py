from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from django.http import JsonResponse


def health_view(_request: Any):
    return JsonResponse(
        {
            "status": "ok",
            "version": "0.1.0",
            "time": datetime.now(timezone.utc).isoformat(),
        }
    )


