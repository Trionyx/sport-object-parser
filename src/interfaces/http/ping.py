from __future__ import annotations

from typing import Any

from django.http import JsonResponse


def ping_view(request: Any):
    return JsonResponse({"ok": True})


