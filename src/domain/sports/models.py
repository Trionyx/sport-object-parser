from __future__ import annotations

import uuid
from typing import Any

from django.db import models


class SportObject(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    customer_id = models.CharField(max_length=255, unique=True, db_index=True)
    name = models.CharField(max_length=500)
    country = models.CharField(max_length=100, null=True, blank=True)
    city = models.CharField(max_length=100, null=True, blank=True)
    type = models.CharField(max_length=100, null=True, blank=True)
    seasonality = models.CharField(max_length=100, null=True, blank=True)
    sports = models.JSONField(default=list)  # List of normalized sport names
    opening_hours = models.TextField(null=True, blank=True)
    website = models.URLField(max_length=500, null=True, blank=True)
    phone = models.CharField(max_length=50, null=True, blank=True)
    email = models.EmailField(null=True, blank=True)
    provenance = models.JSONField(default=list)  # List of {source, external_id?, source_url?, fetched_at}
    raw_json = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "sport_objects"
        indexes = [
            models.Index(fields=["country"]),
            models.Index(fields=["city"]),
            models.Index(fields=["type"]),
        ]

    def __str__(self) -> str:
        return f"{self.name} ({self.customer_id})"


