from __future__ import annotations

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0004_merge_conflict_core"),
    ]

    operations = [
        migrations.AddField(
            model_name="contact",
            name="source",
            field=models.CharField(
                max_length=50,
                choices=[
                    ("legacy_db", "legacy_db"),
                    ("business_data_api", "business_data_api"),
                    ("ai", "ai"),
                ],
                default="legacy_db",
                db_index=True,
            ),
        ),
        migrations.AddField(
            model_name="contact",
            name="source_url",
            field=models.URLField(max_length=1000, null=True, blank=True),
        ),
        migrations.AddField(
            model_name="contact",
            name="external_id",
            field=models.CharField(max_length=255, null=True, blank=True),
        ),
        migrations.AddField(
            model_name="contact",
            name="fetched_at",
            field=models.DateTimeField(null=True, blank=True),
        ),
        migrations.AddField(
            model_name="contact",
            name="raw_json",
            field=models.JSONField(default=dict, blank=True),
        ),
        migrations.AddField(
            model_name="contact",
            name="confidence",
            field=models.FloatField(null=True, blank=True),
        ),
    ]


