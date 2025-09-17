from __future__ import annotations

from django.apps import AppConfig


class SportsConfig(AppConfig):
    name = "domain.sports"
    label = "sports"
    verbose_name = "Sports API Endpoints"
