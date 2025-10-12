from __future__ import annotations

import uuid

from django.db import models
from django.core.validators import RegexValidator


class Accommodation(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    customer_id = models.CharField(max_length=255, unique=True, db_index=True)
    name = models.CharField(max_length=500, null=True, blank=True)
    country = models.CharField(max_length=100, null=True, blank=True)
    city = models.CharField(max_length=100, null=True, blank=True)
    website = models.URLField(max_length=500, null=True, blank=True)
    phone = models.CharField(max_length=50, null=True, blank=True)
    email = models.EmailField(null=True, blank=True)
    raw_json = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "accommodations"
        indexes = [
            models.Index(fields=["country"]),
            models.Index(fields=["city"]),
        ]

    def __str__(self) -> str:
        return f"{self.name or 'Unnamed'} ({self.customer_id})"


phone_validator = RegexValidator(
    regex=r"^[+()0-9 \-]{7,20}$",
    message="Enter a valid phone number.",
)


class AccommodationContact(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    accommodation = models.ForeignKey(
        Accommodation,
        on_delete=models.CASCADE,
        related_name="contacts",
        db_index=True,
    )
    name = models.CharField(max_length=255)
    title = models.CharField(max_length=255, null=True, blank=True)
    phone = models.CharField(max_length=50, null=True, blank=True, validators=[phone_validator])
    email = models.EmailField(null=True, blank=True)
    note = models.TextField(null=True, blank=True)
    active = models.BooleanField(default=True)
    source = models.CharField(max_length=50, default="ai", db_index=True)
    source_url = models.URLField(max_length=1000, null=True, blank=True)
    external_id = models.CharField(max_length=255, null=True, blank=True)
    fetched_at = models.DateTimeField(null=True, blank=True)
    raw_json = models.JSONField(default=dict, blank=True)
    confidence = models.FloatField(null=True, blank=True)
    enrichment_run = models.ForeignKey(
        "ai.EnrichmentRun", on_delete=models.SET_NULL, null=True, blank=True, related_name="accommodation_contacts"
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "accommodation_contact"
        indexes = [
            models.Index(fields=["accommodation"], name="idx_acc_contact_acc"),
            models.Index(fields=["email"], name="idx_acc_contact_email"),
            models.Index(fields=["phone"], name="idx_acc_contact_phone"),
        ]

    def __str__(self) -> str:
        return self.name
