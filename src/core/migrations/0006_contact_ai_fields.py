from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ("ai", "0001_initial"),
        ("core", "0005_contact_provenance"),
    ]

    operations = [
        migrations.AddField(
            model_name="contact",
            name="enrichment_run",
            field=models.ForeignKey(
                related_name="contacts",
                null=True,
                blank=True,
                on_delete=django.db.models.deletion.SET_NULL,
                to="ai.enrichmentrun",
            ),
        ),
        migrations.AddField(
            model_name="contact",
            name="status",
            field=models.CharField(
                max_length=20,
                default="candidate",
                db_index=True,
                choices=[
                    ("candidate", "candidate"),
                    ("verified", "verified"),
                    ("rejected", "rejected"),
                ],
            ),
        ),
    ]


