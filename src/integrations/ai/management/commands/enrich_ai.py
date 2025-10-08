from __future__ import annotations

import json
import os
import time
from typing import Optional, Any, Dict
from datetime import datetime
from pathlib import Path

from django.core.management.base import BaseCommand
from django.db.models import Exists, OuterRef
from openai import OpenAI

from integrations.ai.models import EnrichmentRun, EnrichmentLog
from integrations.ai.agents.contact_enrichment.agent import ContactEnrichmentAgent
from integrations.ai.agents.contact_memory.agent import MemoryContactAgent
from core.models import Object, Contact
from integrations.ai.services import upsert_ai_contact


class Command(BaseCommand):
    help = "AI enrichment: select objects lacking AI contacts, run the agent, save contacts and log raw responses"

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

        memory_mode = False
        try:
            memory_mode = int(os.getenv("AI_MEMORY_SEARCH", "0")) == 1
        except Exception:
            memory_mode = False
        agent = MemoryContactAgent() if memory_mode else ContactEnrichmentAgent()
        self.stdout.write(self.style.HTTP_INFO(
            f"Using agent: {agent.__class__.__name__} (AI_MEMORY_SEARCH={'1' if memory_mode else '0'})"
        ))

        # Initialize run tracking for logs and reports
        started_at = datetime.utcnow()
        ephemeral_run_id = f"adhoc_{started_at.strftime('%Y%m%dT%H%M%SZ')}" if not run else str(run.id)
        agent_name = None
        objects_total = 0
        objects_succeeded = 0
        objects_failed = 0
        contacts_saved_total = 0
        error_entries: list[Dict[str, Any]] = []
        items: list[Dict[str, Any]] = []

        count = 0
        for obj in qs.iterator(chunk_size=200):
            count += 1
            objects_total += 1
            self.stdout.write("")
            self.stdout.write(self.style.HTTP_INFO(f"{count}. legacy_id={obj.legacy_id} name={obj.name}"))
            result = agent.run(obj=obj, run=run)
            if result.success:
                data_dict = result.data if isinstance(result.data, dict) else {"preview": result.data}
                preview = data_dict.get("preview")
                saved_count = 0
                if preview is not None:
                    self.stdout.write(json.dumps(preview, ensure_ascii=False, indent=2))
                    # Persist contacts returned by the agent (normalized preview)
                    contacts = preview.get("contacts") or []
                    for c in contacts:
                        try:
                            name = (c.get("name") or str(obj.name)).strip()
                            phone = c.get("phone") or None
                            email = c.get("email") or None
                            title = c.get("title") or None
                            note = c.get("note") or None
                            source_url = c.get("source_url") or None
                            confidence = c.get("confidence")
                            upsert_ai_contact(
                                obj=obj,
                                name=name,
                                phone=phone,
                                email=email,
                                title=title,
                                note=note,
                                source_url=source_url,
                                confidence=confidence,
                                run=run,
                            )
                            saved_count += 1
                        except Exception as save_ex:
                            self.stdout.write(self.style.WARNING(f"Failed to save contact for legacy_id={obj.legacy_id}: {save_ex}"))
                    if saved_count:
                        self.stdout.write(self.style.SUCCESS(f"Saved {saved_count} AI contact(s) for legacy_id={obj.legacy_id}"))
                        contacts_saved_total += saved_count
                        objects_succeeded += 1
                    else:
                        # No contacts saved but call succeeded
                        objects_succeeded += 1
                raw_resp = data_dict.get("meta", {}).get("raw_response")
                if raw_resp is not None:
                    self.stdout.write("")
                    self.stdout.write(self.style.HTTP_INFO("Raw response:"))
                    try:
                        self.stdout.write(json.dumps(raw_resp, ensure_ascii=False, indent=2))
                    except Exception:
                        self.stdout.write(str(raw_resp))
                    # Persist raw response into EnrichmentLog if a run is provided
                    if run is not None:
                        try:
                            EnrichmentLog.objects.create(
                                run=run,
                                object=obj,
                                legacy_id=obj.legacy_id or 0,
                                input_prompt=None,
                                raw_response=raw_resp,
                            )
                            self.stdout.write(self.style.SUCCESS(f"Logged raw response for legacy_id={obj.legacy_id}"))
                        except Exception as log_ex:
                            self.stdout.write(self.style.WARNING(f"Failed to log raw response for legacy_id={obj.legacy_id}: {log_ex}"))
                # Accumulate item for run-level JSON log
                items.append({
                    "legacy_id": obj.legacy_id,
                    "name": obj.name,
                    "saved_contacts": saved_count,
                    "preview": preview,
                    "error": None,
                })
            else:
                self.stdout.write(self.style.WARNING(f"Agent error: {result.error}"))
                objects_failed += 1
                error_entries.append({
                    "legacy_id": obj.legacy_id,
                    "name": obj.name,
                    "error": result.error,
                })
                items.append({
                    "legacy_id": obj.legacy_id,
                    "name": obj.name,
                    "saved_contacts": 0,
                    "preview": None,
                    "error": result.error,
                })

            if delay:
                time.sleep(delay)
            if max_objects and count >= max_objects:
                break

        finished_at = datetime.utcnow()

        # Update EnrichmentRun counters if provided
        if run is not None:
            try:
                run.objects_total = objects_total
                run.objects_succeeded = objects_succeeded
                run.objects_failed = objects_failed
                run.contacts_created = (run.contacts_created or 0) + contacts_saved_total
                run.status = "completed"
                run.finished_at = finished_at
                run.save(update_fields=[
                    "objects_total",
                    "objects_succeeded",
                    "objects_failed",
                    "contacts_created",
                    "status",
                    "finished_at",
                    "updated_at",
                ])
            except Exception as ex:
                self.stdout.write(self.style.WARNING(f"Failed to update run counters: {ex}"))

        # Write JSON log
        logs_dir = Path("/home/app/logs")
        reports_dir_base = Path("/home/app/reports")
        try:
            logs_dir.mkdir(parents=True, exist_ok=True)
        except Exception:
            pass
        log_payload: Dict[str, Any] = {
            "run_id": ephemeral_run_id,
            "agent": agent.__class__.__name__,
            "started_at": started_at.isoformat() + "Z",
            "finished_at": finished_at.isoformat() + "Z",
            "totals": {
                "objects_total": objects_total,
                "objects_succeeded": objects_succeeded,
                "objects_failed": objects_failed,
                "contacts_saved": contacts_saved_total,
            },
            "errors": error_entries,
            "items": items,
        }
        try:
            log_path = logs_dir / f"run_{ephemeral_run_id}.json"
            with log_path.open("w", encoding="utf-8") as f:
                json.dump(log_payload, f, ensure_ascii=False, indent=2)
            self.stdout.write(self.style.SUCCESS(f"Wrote log: {str(log_path)}"))
        except Exception as ex:
            self.stdout.write(self.style.WARNING(f"Failed to write JSON log: {ex}"))

        # Write Markdown report
        try:
            report_dir = reports_dir_base / f"run_{ephemeral_run_id}"
            report_dir.mkdir(parents=True, exist_ok=True)
            report_path = report_dir / "report.md"
            lines: list[str] = []
            lines.append(f"# AI Enrichment Report - Run {ephemeral_run_id}")
            lines.append("")
            lines.append(f"Started: {started_at.isoformat()}Z")
            lines.append(f"Finished: {finished_at.isoformat()}Z")
            lines.append("")
            lines.append("## Totals")
            lines.append("")
            lines.append(f"- Objects total: {objects_total}")
            lines.append(f"- Objects succeeded: {objects_succeeded}")
            lines.append(f"- Objects failed: {objects_failed}")
            lines.append(f"- Contacts saved: {contacts_saved_total}")
            lines.append("")
            lines.append("## Objects")
            lines.append("")
            for it in items:
                status = "ok" if not it.get("error") else "error"
                lines.append(f"- {it['legacy_id']} · {it['name']} · saved={it['saved_contacts']} · {status}")
            if error_entries:
                lines.append("")
                lines.append("## Errors")
                lines.append("")
                for err in error_entries:
                    lines.append(f"- {err['legacy_id']} · {err['name']}: {err['error']}")
            with report_path.open("w", encoding="utf-8") as f:
                f.write("\n".join(lines) + "\n")
            self.stdout.write(self.style.SUCCESS(f"Wrote report: {str(report_path)}"))
        except Exception as ex:
            self.stdout.write(self.style.WARNING(f"Failed to write report: {ex}"))

        self.stdout.write(self.style.SUCCESS(f"Done. Processed {count} objects."))

    # No helpers here; the agent encapsulates prompt building and LLM calls


