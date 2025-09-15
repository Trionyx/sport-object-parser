from __future__ import annotations

from django.db import migrations, models
import django.db.models.deletion
import uuid
from django.core.validators import RegexValidator


class Migration(migrations.Migration):
    initial = True

    dependencies = []

    operations = [
        migrations.CreateModel(
            name="Object",
            fields=[
                ("id", models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False, serialize=False)),
                ("legacy_id", models.IntegerField(null=True, db_index=True)),
                ("name", models.CharField(max_length=500)),
                ("slug", models.SlugField(max_length=255, unique=True)),
                ("is_published", models.BooleanField(default=True)),
                ("description_html", models.TextField(null=True, blank=True)),
                ("description_text", models.TextField(null=True, blank=True)),
                ("website_url", models.URLField(max_length=500, null=True, blank=True)),
                ("geo_url", models.URLField(max_length=500, null=True, blank=True)),
                ("lat", models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)),
                ("lng", models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("notes", models.TextField(null=True, blank=True)),
            ],
        ),
        migrations.CreateModel(
            name="LegacyObject",
            fields=[
                ("legacy_id", models.IntegerField(primary_key=True, serialize=False)),
                ("legacy_uri", models.CharField(max_length=1000, null=True, blank=True)),
                ("raw", models.JSONField()),
                ("processing_step", models.IntegerField(default=0)),
            ],
        ),
        migrations.CreateModel(
            name="Address",
            fields=[
                ("id", models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False, serialize=False)),
                ("country", models.CharField(max_length=100, default="", blank=True)),
                ("city", models.CharField(max_length=100, default="", blank=True)),
                ("line1", models.CharField(max_length=255, null=True, blank=True)),
                ("postal_code", models.CharField(max_length=50, null=True, blank=True)),
                ("is_incomplete", models.BooleanField(default=False)),
                ("object", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="addresses", to="core.object")),
            ],
        ),
        migrations.CreateModel(
            name="Sport",
            fields=[
                ("id", models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False, serialize=False)),
                ("name", models.CharField(max_length=255, unique=True)),
                ("federation", models.CharField(max_length=255, null=True, blank=True)),
            ],
        ),
        migrations.CreateModel(
            name="ObjectSport",
            fields=[
                ("id", models.BigAutoField(primary_key=True, auto_created=True, serialize=False, verbose_name="ID")),
                ("category", models.CharField(max_length=20, choices=[("olympic", "olympic"), ("non_olympic", "non_olympic"), ("paralympic", "paralympic")])),
                ("object", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="object_sports", to="core.object")),
                ("sport", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="sport_objects", to="core.sport")),
            ],
        ),
        migrations.CreateModel(
            name="SportTotal",
            fields=[
                ("id", models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False, serialize=False)),
                ("sport_label", models.CharField(max_length=255)),
                ("score", models.IntegerField(default=0)),
                ("active", models.BooleanField(default=True)),
                ("object", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="sport_totals", to="core.object")),
            ],
        ),
        migrations.CreateModel(
            name="Contact",
            fields=[
                ("id", models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False, serialize=False)),
                ("name", models.CharField(max_length=255)),
                ("title", models.CharField(max_length=255, null=True, blank=True)),
                ("phone", models.CharField(max_length=50, null=True, blank=True, validators=[RegexValidator(message='Enter a valid phone number.', regex='^[+()0-9 \\-]{7,20}$')])),
                ("email", models.EmailField(max_length=254, null=True, blank=True)),
                ("note", models.TextField(null=True, blank=True)),
                ("active", models.BooleanField(default=True)),
                ("object", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="contacts", to="core.object")),
            ],
        ),
        migrations.CreateModel(
            name="InfraDetail",
            fields=[
                ("id", models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False, serialize=False)),
                ("key", models.CharField(max_length=255)),
                ("value", models.CharField(max_length=1000)),
                ("object", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="infra_details", to="core.object")),
            ],
        ),
        migrations.CreateModel(
            name="LodgingLink",
            fields=[
                ("id", models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False, serialize=False)),
                ("source", models.CharField(max_length=255, default="activeplanet")),
                ("external_id", models.CharField(max_length=255, null=True, blank=True)),
                ("url", models.URLField(max_length=1000, null=True, blank=True)),
                ("object", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="lodging_links", to="core.object")),
            ],
        ),
        migrations.AddConstraint(
            model_name="objectsport",
            constraint=models.UniqueConstraint(fields=["object", "sport", "category"], name="uq_object_sport_category"),
        ),
        migrations.AddIndex(
            model_name="object",
            index=models.Index(fields=["lat"], name="idx_object_lat"),
        ),
        migrations.AddIndex(
            model_name="object",
            index=models.Index(fields=["lng"], name="idx_object_lng"),
        ),
    ]


