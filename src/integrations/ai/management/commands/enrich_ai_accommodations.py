from __future__ import annotations

import json
import os
import time
import re
import html
from typing import Optional, Any, Dict
from decimal import Decimal, ROUND_HALF_UP

from django.core.management.base import BaseCommand
from django.db.models import Exists, OuterRef, Q, Sum
from django.utils import timezone

from integrations.ai.models import EnrichmentRun, EnrichmentLog
from integrations.ai.agents.contact_enrichment.agent import ContactEnrichmentAgent
from integrations.ai.agents.contact_memory.agent import MemoryContactAgent
from domain.accommodations.models import Accommodation, AccommodationContact
from core.models import LegacyObject
from integrations.ai.services import upsert_ai_accommodation_contact


class Command(BaseCommand):
    help = "AI enrichment for accommodations: select entries lacking AI contacts, run the agent, save contacts and log raw responses"

    def add_arguments(self, parser):
        parser.add_argument("--max-objects", type=int, default=50, help="Max accommodations to process")
        parser.add_argument("--delay", type=float, default=0.0, help="Delay seconds between items")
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
        if run is None:
            try:
                run = EnrichmentRun.objects.create(status="running")
                self.stdout.write(self.style.HTTP_INFO(f"Created EnrichmentRun {run.id}"))
            except Exception as ex:
                self.stdout.write(self.style.WARNING(f"Failed to create EnrichmentRun automatically: {ex}"))

        try:
            memory_mode = int(os.getenv("AI_MEMORY_SEARCH", "0")) == 1
        except Exception:
            memory_mode = False
        agent = MemoryContactAgent() if memory_mode else ContactEnrichmentAgent()
        self.stdout.write(self.style.HTTP_INFO(
            f"Using agent: {agent.__class__.__name__} (AI_MEMORY_SEARCH={'1' if memory_mode else '0'})"
        ))

        # Budget tracking
        started_at = timezone.now()
        try:
            budget_limit_env = (os.getenv("AI_DAILY_BUDGET_USD", "") or "").strip()
            budget_limit = float(budget_limit_env) if budget_limit_env else 0.0
        except Exception:
            budget_limit = 0.0
        spent_today = 0.0
        try:
            agg = EnrichmentRun.objects.filter(started_at__date=started_at.date()).aggregate(total=Sum("cost_usd"))
            spent_today = float(agg.get("total") or 0.0)
        except Exception:
            spent_today = 0.0
        cost_total_usd = 0.0
        budget_exceeded = False

        # Selection: accommodations with no AI contacts (phone/email)
        contact_qs = (
            AccommodationContact.objects
            .filter(accommodation_id=OuterRef("pk"))
            .filter(Q(phone__isnull=False) | Q(email__isnull=False))
        )
        qs = (
            Accommodation.objects
            .annotate(has_contact=Exists(contact_qs))
            .filter(has_contact=False)
            .order_by("customer_id")
        )

        # Helpers for Notes scan
        email_re = re.compile(r"\\b[\\w.-]+@[A-Za-z0-9.-]+\\.[A-Za-z]{2,}\\b")
        phone_re = re.compile(r"[+()\\d][\\d\\s()+-]{6,}")

        def to_text(s: str) -> str:
            s = re.sub(r"(?i)<br\\s*/?>", "\n", s or "")
            s = re.sub(r"<[^>]+>", " ", s)
            return html.unescape(s)

        count = 0
        objects_total = 0
        objects_succeeded = 0
        objects_failed = 0
        objects_skipped = 0
        contacts_saved_total = 0
        items: list[Dict[str, Any]] = []
        error_entries: list[Dict[str, Any]] = []

        for acc in qs.iterator(chunk_size=200):
            if budget_limit and (spent_today + cost_total_usd) >= budget_limit:
                self.stdout.write(self.style.WARNING(
                    f"Daily AI budget reached/exceeded (limit={budget_limit}, spent={spent_today + cost_total_usd}). Stopping."
                ))
                budget_exceeded = True
                break
            count += 1
            objects_total += 1
            self.stdout.write("")
            self.stdout.write(self.style.HTTP_INFO(f"{count}. legacy_id={acc.customer_id} name={acc.name}"))

            # Optional: skip if legacy notes contain contact
            try:
                lo = LegacyObject.objects.filter(legacy_id=int(acc.customer_id)).only("raw").first()
                notes = (lo.raw or {}).get("Notes") if lo and isinstance(lo.raw, dict) else None
                has_notes_contact = False
                if isinstance(notes, str) and notes.strip():
                    text = to_text(notes)
                    has_email = bool(email_re.search(text))
                    cand = phone_re.findall(text)
                    has_phone = any(sum(ch.isdigit() for ch in c) >= 7 for c in cand)
                    has_notes_contact = has_email or has_phone
                if has_notes_contact:
                    objects_skipped += 1
                    items.append({
                        "legacy_id": acc.customer_id,
                        "name": acc.name,
                        "saved_contacts": 0,
                        "preview": None,
                        "error": None,
                        "skipped": "notes_has_contact",
                    })
                    if delay:
                        time.sleep(delay)
                    if max_objects and count >= max_objects:
                        break
                    continue
            except Exception:
                pass

            # Build a lightweight adapter to satisfy agent expectations
            class _AdapterObj:
                def __init__(self, acc: Accommodation):
                    self.legacy_id = acc.customer_id
                    self.name = acc.name or ""
                    self.website_url = acc.website
                    self.lat = None
                    self.lng = None
                    # Intentionally omit 'addresses' attribute to avoid agents calling .all() on a list

            adapter = _AdapterObj(acc)
            result = agent.run(obj=adapter, run=run)
            if result.success:
                data_dict = result.data if isinstance(result.data, dict) else {"preview": result.data}
                preview = data_dict.get("preview")
                try:
                    meta_cost = data_dict.get("meta", {}).get("cost_usd")
                    if isinstance(meta_cost, (int, float)):
                        cost_total_usd += float(meta_cost)
                except Exception:
                    pass
                saved_count = 0
                if preview is not None:
                    self.stdout.write(json.dumps(preview, ensure_ascii=False, indent=2))
                    try:
                        notes_val = preview.get("notes")
                        if isinstance(notes_val, str) and notes_val.strip():
                            # Log notes in EnrichmentLog; surface via serializer later
                            pass
                    except Exception:
                        pass
                    contacts = preview.get("contacts") or []
                    for c in contacts:
                        try:
                            name = (c.get("name") or str(acc.name or "")).strip()
                            phone = c.get("phone") or None
                            email = c.get("email") or None
                            title = c.get("title") or None
                            note = c.get("note") or None
                            source_url = c.get("source_url") or None
                            confidence = c.get("confidence")
                            upsert_ai_accommodation_contact(
                                accommodation=acc,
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
                        except Exception:
                            pass
                    if saved_count:
                        self.stdout.write(self.style.SUCCESS(f"Saved {saved_count} AI contact(s) for legacy_id={acc.customer_id}"))
                        contacts_saved_total += saved_count
                        objects_succeeded += 1
                    else:
                        objects_succeeded += 1
                raw_resp = data_dict.get("meta", {}).get("raw_response")
                if raw_resp is not None:
                    self.stdout.write("")
                    self.stdout.write(self.style.HTTP_INFO("Raw response:"))
                    try:
                        self.stdout.write(json.dumps(raw_resp, ensure_ascii=False, indent=2))
                    except Exception:
                        self.stdout.write(str(raw_resp))
                    if run is not None:
                        try:
                            EnrichmentLog.objects.create(
                                run=run,
                                object=None,
                                accommodation=acc,
                                legacy_id=int(acc.customer_id) if str(acc.customer_id).isdigit() else 0,
                                input_prompt=None,
                                raw_response=raw_resp,
                            )
                            self.stdout.write(self.style.SUCCESS(f"Logged raw response for legacy_id={acc.customer_id}"))
                        except Exception as log_ex:
                            self.stdout.write(self.style.WARNING(f"Failed to log raw response for legacy_id={acc.customer_id}: {log_ex}"))
                items.append({
                    "legacy_id": acc.customer_id,
                    "name": acc.name,
                    "saved_contacts": saved_count,
                    "preview": preview,
                    "error": None,
                    "skipped": None,
                })
            else:
                self.stdout.write(self.style.WARNING(f"Agent error: {result.error}"))
                objects_failed += 1
                error_entries.append({
                    "legacy_id": acc.customer_id,
                    "name": acc.name,
                    "error": result.error,
                })
                items.append({
                    "legacy_id": acc.customer_id,
                    "name": acc.name,
                    "saved_contacts": 0,
                    "preview": None,
                    "error": result.error,
                    "skipped": None,
                })

            if delay:
                time.sleep(delay)
            if max_objects and count >= max_objects:
                break

        finished_at = timezone.now()
        if run is not None:
            try:
                run.objects_total = objects_total
                run.objects_succeeded = objects_succeeded
                run.objects_failed = objects_failed
                run.contacts_created = (run.contacts_created or 0) + contacts_saved_total
                run.status = "completed"
                run.finished_at = finished_at
                if cost_total_usd and cost_total_usd > 0:
                    run.cost_usd = Decimal(cost_total_usd).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                run.save(update_fields=[
                    "objects_total",
                    "objects_succeeded",
                    "objects_failed",
                    "contacts_created",
                    "cost_usd",
                    "status",
                    "finished_at",
                    "updated_at",
                ])
            except Exception as ex:
                self.stdout.write(self.style.WARNING(f"Failed to update run counters: {ex}"))

        # Logs and reports
        from pathlib import Path
        logs_dir = Path("/home/app/logs")
        reports_dir_base = Path("/home/app/reports")
        try:
            logs_dir.mkdir(parents=True, exist_ok=True)
        except Exception:
            pass
        log_payload: Dict[str, Any] = {
            "run_id": str(run.id) if run else None,
            "agent": agent.__class__.__name__,
            "started_at": started_at.isoformat() + "Z",
            "finished_at": finished_at.isoformat() + "Z",
            "cost_usd": round(cost_total_usd, 6) if cost_total_usd else 0.0,
            "budget": {
                "limit_usd": budget_limit or None,
                "spent_today_usd": round(spent_today, 6) if spent_today else 0.0,
                "stopped_due_to_budget": budget_exceeded,
            },
            "totals": {
                "objects_total": objects_total,
                "objects_succeeded": objects_succeeded,
                "objects_failed": objects_failed,
                "objects_skipped": objects_skipped,
                "contacts_saved": contacts_saved_total,
            },
            "errors": error_entries,
            "items": items,
        }
        try:
            log_path = logs_dir / f"run_{str(run.id) if run else 'adhoc'}.json"
            with log_path.open("w", encoding="utf-8") as f:
                json.dump(log_payload, f, ensure_ascii=False, indent=2)
            self.stdout.write(self.style.SUCCESS(f"Wrote log: {str(log_path)}"))
        except Exception as ex:
            self.stdout.write(self.style.WARNING(f"Failed to write JSON log: {ex}"))

        try:
            report_dir = reports_dir_base / f"run_{str(run.id) if run else 'adhoc'}"
            report_dir.mkdir(parents=True, exist_ok=True)
            report_path = report_dir / "report.md"
            lines: list[str] = []
            lines.append(f"# AI Enrichment Report - Run {str(run.id) if run else 'adhoc'}")
            lines.append("")
            lines.append(f"Started: {started_at.isoformat()}Z")
            lines.append(f"Finished: {finished_at.isoformat()}Z")
            lines.append("")
            lines.append("## Totals")
            lines.append("")
            lines.append(f"- Objects total: {objects_total}")
            lines.append(f"- Objects succeeded: {objects_succeeded}")
            lines.append(f"- Objects failed: {objects_failed}")
            lines.append(f"- Objects skipped: {objects_skipped}")
            lines.append(f"- Contacts saved: {contacts_saved_total}")
            lines.append("")
            if cost_total_usd:
                lines.append(f"- Cost (USD): {round(cost_total_usd, 6)}")
                lines.append("")
            lines.append("## Objects")
            lines.append("")
            for it in items:
                status = "ok" if not it.get("error") else "error"
                if it.get("skipped"):
                    status = f"skipped:{it.get('skipped')}"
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

        self.stdout.write(self.style.SUCCESS(f"Done. Processed {count} accommodations."))


