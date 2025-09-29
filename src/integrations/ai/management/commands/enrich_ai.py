from __future__ import annotations

import time
from typing import Optional

from django.core.management.base import BaseCommand
from django.db.models import Exists, OuterRef

from integrations.ai.models import EnrichmentRun
from core.models import Object, Contact


class Command(BaseCommand):
    help = "List objects that need AI enrichment (no AI contacts yet)"

    def add_arguments(self, parser):
        parser.add_argument("--max-objects", type=int, default=100, help="Max objects to process")
        parser.add_argument("--delay", type=float, default=0.0, help="Delay seconds between objects")
        parser.add_argument("--run-id", type=str, help="Existing EnrichmentRun UUID to associate (optional)")

    def handle(self, *args, **options):
        max_objects: int = options["max_objects"]
        delay: float = options["delay"]
        run_id: Optional[str] = options.get("run_id")

        run: Optional[EnrichmentRun] = None
        if run_id:
            run = EnrichmentRun.objects.filter(id=run_id).first()
            if not run:
                self.stdout.write(self.style.WARNING(f"Run {run_id} not found; continuing without linkage"))

        ai_contact_qs = Contact.objects.filter(object_id=OuterRef("pk"), source=Contact.SOURCE_AI)
        qs = (
            Object.objects
            .annotate(has_ai=Exists(ai_contact_qs))
            .filter(has_ai=False)
            .order_by("legacy_id")
        )

        count = 0
        for obj in qs.iterator(chunk_size=200):
            count += 1
            self.stdout.write(f"{count}. legacy_id={obj.legacy_id}")
            if delay:
                time.sleep(delay)
            if max_objects and count >= max_objects:
                break

        self.stdout.write(self.style.SUCCESS(f"Done. Listed {count} objects lacking AI contacts."))


