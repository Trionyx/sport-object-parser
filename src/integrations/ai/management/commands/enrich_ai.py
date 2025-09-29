from __future__ import annotations

import json
import os
import time
from typing import Optional

from django.core.management.base import BaseCommand
from django.db.models import Exists, OuterRef
from openai import OpenAI

from integrations.ai.models import EnrichmentRun
from integrations.ai.agents.contact_enrichment.agent import ContactEnrichmentAgent
from core.models import Object, Contact


class Command(BaseCommand):
    help = "Enrichment pre-flight: build prompts for objects lacking AI contacts and print structured AI output"

    def add_arguments(self, parser):
        parser.add_argument("--max-objects", type=int, default=50, help="Max objects to process")
        parser.add_argument("--delay", type=float, default=0.0, help="Delay seconds between objects")
        parser.add_argument("--run-id", type=str, help="Existing EnrichmentRun UUID to associate (optional)")
        # model is configured inside the agent; keep CLI minimal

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

        agent = ContactEnrichmentAgent()

        count = 0
        for obj in qs.iterator(chunk_size=200):
            count += 1
            self.stdout.write("")
            self.stdout.write(self.style.HTTP_INFO(f"{count}. legacy_id={obj.legacy_id} name={obj.name}"))
            result = agent.run(obj=obj, run=run)
            if result.success:
                data_dict = result.data if isinstance(result.data, dict) else {"preview": result.data}
                preview = data_dict.get("preview")
                if preview is not None:
                    self.stdout.write(json.dumps(preview, ensure_ascii=False, indent=2))
                raw_resp = data_dict.get("meta", {}).get("raw_response")
                if raw_resp is not None:
                    self.stdout.write("")
                    self.stdout.write(self.style.HTTP_INFO("Raw response:"))
                    try:
                        self.stdout.write(json.dumps(raw_resp, ensure_ascii=False, indent=2))
                    except Exception:
                        self.stdout.write(str(raw_resp))
            else:
                self.stdout.write(self.style.WARNING(f"Agent error: {result.error}"))

            if delay:
                time.sleep(delay)
            if max_objects and count >= max_objects:
                break

        self.stdout.write(self.style.SUCCESS(f"Done. Processed {count} objects."))

    # No helpers here; the agent encapsulates prompt building and LLM calls


