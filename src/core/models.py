from __future__ import annotations

import uuid
from django.core.validators import RegexValidator
from django.db import models


class Object(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    legacy_id = models.IntegerField(null=True, db_index=True)
    name = models.CharField(max_length=500)
    slug = models.SlugField(max_length=255, unique=True)
    is_published = models.BooleanField(default=True)
    description_html = models.TextField(null=True, blank=True)
    description_text = models.TextField(null=True, blank=True)
    website_url = models.URLField(max_length=500, null=True, blank=True)
    geo_url = models.URLField(max_length=500, null=True, blank=True)
    lat = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    lng = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    notes = models.TextField(null=True, blank=True)

    sports = models.ManyToManyField(
        "Sport", through="ObjectSport", related_name="objects_rel", blank=True
    )

    class Meta:
        indexes = [
            models.Index(fields=["lat"], name="idx_object_lat"),
            models.Index(fields=["lng"], name="idx_object_lng"),
        ]

    def __str__(self) -> str:
        return self.name


class LegacyObject(models.Model):
    legacy_id = models.IntegerField(primary_key=True)
    legacy_uri = models.CharField(max_length=1000, null=True, blank=True)
    raw = models.JSONField()
    processing_step = models.IntegerField(default=0)

    def __str__(self) -> str:
        return f"LegacyObject({self.legacy_id})"


class Address(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    object = models.ForeignKey(Object, on_delete=models.CASCADE, related_name="addresses", db_index=True)
    # Non-null but can be empty string
    country = models.CharField(max_length=100, default="", blank=True)
    city = models.CharField(max_length=100, default="", blank=True)
    line1 = models.CharField(max_length=255, null=True, blank=True)
    postal_code = models.CharField(max_length=50, null=True, blank=True)
    is_incomplete = models.BooleanField(default=False)

    def __str__(self) -> str:
        return f"{self.country} / {self.city}"


class Sport(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=255, unique=True)
    federation = models.CharField(max_length=255, null=True, blank=True)

    def __str__(self) -> str:
        return self.name


class ObjectSport(models.Model):
    CATEGORY_OLYMPIC = "olympic"
    CATEGORY_NON_OLYMPIC = "non_olympic"
    CATEGORY_PARALYMPIC = "paralympic"
    CATEGORY_CHOICES = [
        (CATEGORY_OLYMPIC, "olympic"),
        (CATEGORY_NON_OLYMPIC, "non_olympic"),
        (CATEGORY_PARALYMPIC, "paralympic"),
    ]

    object = models.ForeignKey(Object, on_delete=models.CASCADE, related_name="object_sports")
    sport = models.ForeignKey(Sport, on_delete=models.CASCADE, related_name="sport_objects")
    category = models.CharField(max_length=20, choices=CATEGORY_CHOICES)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["object", "sport", "category"], name="uq_object_sport_category"
            )
        ]


class SportTotal(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    object = models.ForeignKey(Object, on_delete=models.CASCADE, related_name="sport_totals", db_index=True)
    sport_label = models.CharField(max_length=255)
    score = models.IntegerField(default=0)
    active = models.BooleanField(default=True)

    def __str__(self) -> str:
        return f"{self.sport_label}: {self.score}"


phone_validator = RegexValidator(
    regex=r"^[+()0-9 \-]{7,20}$",
    message="Enter a valid phone number.",
)


class Contact(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    object = models.ForeignKey(Object, on_delete=models.CASCADE, related_name="contacts", db_index=True)
    name = models.CharField(max_length=255)
    title = models.CharField(max_length=255, null=True, blank=True)
    phone = models.CharField(max_length=50, null=True, blank=True, validators=[phone_validator])
    email = models.EmailField(null=True, blank=True)
    note = models.TextField(null=True, blank=True)
    active = models.BooleanField(default=True)
    # Provenance & enrichment
    SOURCE_LEGACY = "legacy_db"
    SOURCE_BUSINESS = "business_data_api"
    SOURCE_AI = "ai"
    SOURCE_CHOICES = [
        (SOURCE_LEGACY, "legacy_db"),
        (SOURCE_BUSINESS, "business_data_api"),
        (SOURCE_AI, "ai"),
    ]
    source = models.CharField(max_length=50, choices=SOURCE_CHOICES, default=SOURCE_LEGACY, db_index=True)
    source_url = models.URLField(max_length=1000, null=True, blank=True)
    external_id = models.CharField(max_length=255, null=True, blank=True)
    fetched_at = models.DateTimeField(null=True, blank=True)
    raw_json = models.JSONField(default=dict, blank=True)
    confidence = models.FloatField(null=True, blank=True)
    # AI enrichment linkage and review status
    enrichment_run = models.ForeignKey(
        "ai.EnrichmentRun", on_delete=models.SET_NULL, null=True, blank=True, related_name="contacts"
    )
    STATUS_CANDIDATE = "candidate"
    STATUS_VERIFIED = "verified"
    STATUS_REJECTED = "rejected"
    STATUS_CHOICES = [
        (STATUS_CANDIDATE, "candidate"),
        (STATUS_VERIFIED, "verified"),
        (STATUS_REJECTED, "rejected"),
    ]
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default=STATUS_CANDIDATE, db_index=True)

    def __str__(self) -> str:
        return self.name


class InfraDetail(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    object = models.ForeignKey(Object, on_delete=models.CASCADE, related_name="infra_details", db_index=True)
    key = models.CharField(max_length=255)
    value = models.TextField()

    def __str__(self) -> str:
        return f"{self.key}={self.value}"


class LodgingLink(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    object = models.ForeignKey(Object, on_delete=models.CASCADE, related_name="lodging_links", db_index=True)
    source = models.CharField(max_length=255, default="sportobjects")
    external_id = models.CharField(max_length=255, null=True, blank=True)
    url = models.URLField(max_length=1000, null=True, blank=True)

    def __str__(self) -> str:
        return self.source


