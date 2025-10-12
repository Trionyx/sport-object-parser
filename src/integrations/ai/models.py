from __future__ import annotations

import uuid
from django.db import models


class EnrichmentRun(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    started_at = models.DateTimeField(auto_now_add=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    status = models.CharField(max_length=20, default="pending", db_index=True)
    objects_total = models.IntegerField(default=0)
    objects_succeeded = models.IntegerField(default=0)
    objects_failed = models.IntegerField(default=0)
    contacts_created = models.IntegerField(default=0)
    contacts_updated = models.IntegerField(default=0)
    cost_usd = models.DecimalField(max_digits=8, decimal_places=2, null=True, blank=True)
    raw_report = models.JSONField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "ai_enrichment_run"

    def __str__(self) -> str:
        return f"Run {self.id} ({self.status})"


class EnrichmentLog(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    run = models.ForeignKey(EnrichmentRun, on_delete=models.CASCADE, related_name="logs", db_index=True)
    # Linkage: sport object (nullable) and accommodation (nullable), plus denormalized legacy_id
    object = models.ForeignKey(
        "core.Object",
        on_delete=models.CASCADE,
        related_name="ai_logs",
        db_index=True,
        null=True,
        blank=True,
    )
    accommodation = models.ForeignKey(
        "domain.accommodations.Accommodation",
        on_delete=models.CASCADE,
        related_name="ai_logs",
        db_index=True,
        null=True,
        blank=True,
    )
    legacy_id = models.IntegerField(db_index=True)
    input_prompt = models.TextField(null=True, blank=True)
    raw_response = models.JSONField(null=True, blank=True)
    error = models.TextField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "ai_enrichment_log"
        indexes = [
            models.Index(fields=["legacy_id"], name="idx_ai_log_legacy"),
        ]

    def __str__(self) -> str:
        return f"Log {self.id} for {self.legacy_id}"


