from django.db import migrations, models
import uuid


class Migration(migrations.Migration):
    initial = True

    dependencies = []

    operations = [
        migrations.CreateModel(
            name="EnrichmentRun",
            fields=[
                ("id", models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)),
                ("started_at", models.DateTimeField(auto_now_add=True)),
                ("finished_at", models.DateTimeField(null=True, blank=True)),
                ("status", models.CharField(max_length=20, default="pending", db_index=True)),
                ("objects_total", models.IntegerField(default=0)),
                ("objects_succeeded", models.IntegerField(default=0)),
                ("objects_failed", models.IntegerField(default=0)),
                ("contacts_created", models.IntegerField(default=0)),
                ("contacts_updated", models.IntegerField(default=0)),
                ("cost_usd", models.DecimalField(max_digits=8, decimal_places=2, null=True, blank=True)),
                ("raw_report", models.JSONField(null=True, blank=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
            ],
            options={"db_table": "ai_enrichment_run"},
        ),
        migrations.CreateModel(
            name="EnrichmentLog",
            fields=[
                ("id", models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)),
                ("legacy_id", models.IntegerField(db_index=True)),
                ("input_prompt", models.TextField(null=True, blank=True)),
                ("raw_response", models.JSONField(null=True, blank=True)),
                ("error", models.TextField(null=True, blank=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("object", models.ForeignKey(on_delete=models.deletion.CASCADE, related_name="ai_logs", to="core.object")),
                ("run", models.ForeignKey(on_delete=models.deletion.CASCADE, related_name="logs", to="ai.enrichmentrun")),
            ],
            options={"db_table": "ai_enrichment_log"},
        ),
        migrations.AddIndex(
            model_name="enrichmentlog",
            index=models.Index(fields=["legacy_id"], name="idx_ai_log_legacy"),
        ),
    ]


