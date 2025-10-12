from __future__ import annotations

import json
import os
import time
import re
import html
from typing import Optional, Any, Dict
from decimal import Decimal, ROUND_HALF_UP
from datetime import datetime
from pathlib import Path

from django.core.management.base import BaseCommand
from django.db.models import Exists, OuterRef, Q, Sum
from django.utils import timezone
from openai import OpenAI

from integrations.ai.models import EnrichmentRun, EnrichmentLog
from integrations.ai.agents.contact_enrichment.agent import ContactEnrichmentAgent
from integrations.ai.agents.contact_memory.agent import MemoryContactAgent
from core.models import Object, Contact, LegacyObject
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
        # Auto-create a run if not provided so it always shows up in /api/ai/runs
        if run is None:
            try:
                run = EnrichmentRun.objects.create(status="running")
                self.stdout.write(self.style.HTTP_INFO(f"Created EnrichmentRun {run.id}"))
            except Exception as ex:
                self.stdout.write(self.style.WARNING(f"Failed to create EnrichmentRun automatically: {ex}"))

        # Exclude objects that already have any contact (from any source) with phone or email
        contact_qs = (
            Contact.objects
            .filter(object_id=OuterRef("pk"))
            .filter(Q(phone__isnull=False) | Q(email__isnull=False))
        )
        qs = (
            Object.objects
            .annotate(has_contact=Exists(contact_qs))
            .filter(has_contact=False)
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

        # Email retry settings
        try:
            email_retry_enabled = int(os.getenv("AI_EMAIL_RETRY_ENABLED", "0")) == 1
        except Exception:
            email_retry_enabled = False
        try:
            email_retry_max_attempts = int(os.getenv("AI_EMAIL_RETRY_MAX_ATTEMPTS", "1"))
        except Exception:
            email_retry_max_attempts = 1
        try:
            email_retry_delay_sec = float(os.getenv("AI_EMAIL_RETRY_DELAY_S", "3"))
        except Exception:
            email_retry_delay_sec = 3.0

        # Initialize run tracking for logs and reports
        started_at = timezone.now()
        ephemeral_run_id = str(run.id) if run else f"adhoc_{started_at.strftime('%Y%m%dT%H%M%SZ')}"
        agent_name = None
        objects_total = 0
        objects_succeeded = 0
        objects_failed = 0
        objects_skipped = 0
        objects_retried = 0
        retry_success = 0
        retry_failed = 0
        contacts_saved_total = 0
        cost_total_usd: float = 0.0
        error_entries: list[Dict[str, Any]] = []
        items: list[Dict[str, Any]] = []

        # Daily budget guard (per env AI_DAILY_BUDGET_USD)
        budget_limit_usd: Optional[float] = None
        spent_today_usd: float = 0.0
        budget_exceeded: bool = False
        try:
            budget_env = (os.getenv("AI_DAILY_BUDGET_USD", "") or "").strip()
            if budget_env:
                from decimal import Decimal as _D
                budget_limit = _D(budget_env)
                if budget_limit > 0:
                    budget_limit_usd = float(budget_limit)
                    agg = EnrichmentRun.objects.filter(
                        started_at__date=started_at.date()
                    ).aggregate(total=Sum("cost_usd"))
                    spent_today_usd = float(agg.get("total") or 0.0)
        except Exception:
            pass

        # Helpers for Notes scan
        email_re = re.compile(r"\\b[\\w.-]+@[A-Za-z0-9.-]+\\.[A-Za-z]{2,}\\b")
        phone_re = re.compile(r"[+()\\d][\\d\\s()+-]{6,}")

        def to_text(s: str) -> str:
            s = re.sub(r"(?i)<br\\s*/?>", "\n", s or "")
            s = re.sub(r"<[^>]+>", " ", s)
            return html.unescape(s)

        count = 0
        for obj in qs.iterator(chunk_size=200):
            # Check budget before each object
            if budget_limit_usd and (spent_today_usd + cost_total_usd) >= budget_limit_usd:
                self.stdout.write(self.style.WARNING(
                    f"Daily AI budget reached/exceeded (limit={budget_limit_usd}, spent={spent_today_usd + cost_total_usd}). Stopping."
                ))
                budget_exceeded = True
                break
            count += 1
            objects_total += 1
            self.stdout.write("")
            self.stdout.write(self.style.HTTP_INFO(f"{count}. legacy_id={obj.legacy_id} name={obj.name}"))
            # Runtime guard: skip if legacy Notes already contain a phone or email
            try:
                lo = LegacyObject.objects.filter(legacy_id=obj.legacy_id).only("raw").first()
                notes = (lo.raw or {}).get("Notes") if lo and isinstance(lo.raw, dict) else None
                has_notes_contact = False
                if isinstance(notes, str) and notes.strip():
                    text = to_text(notes)
                    has_email = bool(email_re.search(text))
                    cand = phone_re.findall(text)
                    has_phone = False
                    for c in cand:
                        if sum(ch.isdigit() for ch in c) >= 7:
                            has_phone = True
                            break
                    has_notes_contact = has_email or has_phone
                if has_notes_contact:
                    objects_skipped += 1
                    items.append({
                        "legacy_id": obj.legacy_id,
                        "name": obj.name,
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
                # Non-fatal; proceed to agent
                pass
            result = agent.run(obj=obj, run=run)
            if result.success:
                data_dict = result.data if isinstance(result.data, dict) else {"preview": result.data}
                preview = data_dict.get("preview")
                # accumulate cost if present
                try:
                    meta_cost = data_dict.get("meta", {}).get("cost_usd")
                    if isinstance(meta_cost, (int, float)):
                        cost_total_usd += float(meta_cost)
                except Exception:
                    pass
                saved_count = 0
                if preview is not None:
                    self.stdout.write(json.dumps(preview, ensure_ascii=False, indent=2))
                    # Persist preview notes into Object.notes if present
                    try:
                        notes_val = preview.get("notes")
                        if isinstance(notes_val, str) and notes_val.strip():
                            obj.notes = notes_val.strip()
                            obj.save(update_fields=["notes", "updated_at"])
                    except Exception:
                        pass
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
                # Prepare item entry (may be updated by retry logic)
                item_entry = {
                    "legacy_id": obj.legacy_id,
                    "name": obj.name,
                    "saved_contacts": saved_count,
                    "preview": preview,
                    "error": None,
                    "skipped": None,
                    "retries_attempted": 0,
                    "email_found_after_retry": False,
                }

                # Determine if we have any email saved in DB after first pass
                try:
                    has_email_db = Contact.objects.filter(object=obj, email__isnull=False).exists()
                except Exception:
                    has_email_db = False

                # Optional email-focused retry using memory agent
                if (not has_email_db) and email_retry_enabled and email_retry_max_attempts > 0:
                    objects_retried += 1
                    attempts = 0
                    self.stdout.write(self.style.HTTP_INFO(
                        f"No email saved after first pass; retrying up to {email_retry_max_attempts} time(s) with MemoryContactAgent (email_focus)"
                    ))
                    while attempts < email_retry_max_attempts:
                        attempts += 1
                        self.stdout.write(self.style.HTTP_INFO(
                            f"Retry attempt {attempts}/{email_retry_max_attempts} for legacy_id={obj.legacy_id}"
                        ))
                        try:
                            retry_agent = MemoryContactAgent()
                            retry_res = retry_agent.run(obj=obj, run=run, mode="email_focus")
                            if retry_res.success:
                                retry_data = retry_res.data if isinstance(retry_res.data, dict) else {"preview": retry_res.data}
                                retry_preview = retry_data.get("preview") or {}
                                # accumulate retry cost if present
                                try:
                                    retry_cost = retry_data.get("meta", {}).get("cost_usd")
                                    if isinstance(retry_cost, (int, float)):
                                        cost_total_usd += float(retry_cost)
                                except Exception:
                                    pass
                                retry_contacts = retry_preview.get("contacts") or []
                                added = 0
                                for c in retry_contacts:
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
                                        added += 1
                                    except Exception:
                                        pass
                                if added:
                                    contacts_saved_total += added
                                    self.stdout.write(self.style.SUCCESS(
                                        f"Retry attempt {attempts}: saved {added} contact(s)"
                                    ))
                                # Check if email now exists
                                if Contact.objects.filter(object=obj, email__isnull=False).exists():
                                    retry_success += 1
                                    item_entry["retries_attempted"] = attempts
                                    item_entry["email_found_after_retry"] = True
                                    self.stdout.write(self.style.SUCCESS(
                                        f"Retry success after {attempts} attempt(s): email found"
                                    ))
                                    break
                            # If failure or no email, continue to next attempt
                        except Exception:
                            # Ignore retry errors and continue
                            pass
                        if email_retry_delay_sec:
                            time.sleep(email_retry_delay_sec)
                    else:
                        # Exhausted attempts without email
                        retry_failed += 1
                        item_entry["retries_attempted"] = attempts
                        self.stdout.write(self.style.WARNING(
                            f"Retries exhausted ({attempts} attempt(s)): no email found"
                        ))

                # Accumulate item for run-level JSON log
                items.append(item_entry)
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
                    "skipped": None,
                })

            if delay:
                time.sleep(delay)
            if max_objects and count >= max_objects:
                break

        finished_at = timezone.now()

        # Update EnrichmentRun counters if provided
        if run is not None:
            try:
                run.objects_total = objects_total
                run.objects_succeeded = objects_succeeded
                run.objects_failed = objects_failed
                run.contacts_created = (run.contacts_created or 0) + contacts_saved_total
                run.status = "completed"
                run.finished_at = finished_at
                # Persist aggregated cost if available
                try:
                    if cost_total_usd and cost_total_usd > 0:
                        # round to 2 decimals to match DB field scale
                        run.cost_usd = Decimal(cost_total_usd).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                except Exception:
                    pass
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
            "cost_usd": round(cost_total_usd, 6) if cost_total_usd else 0.0,
            "budget": {
                "limit_usd": budget_limit_usd,
                "spent_today_usd": round(spent_today_usd, 6) if spent_today_usd else 0.0,
                "stopped_due_to_budget": budget_exceeded,
            },
            "totals": {
                "objects_total": objects_total,
                "objects_succeeded": objects_succeeded,
                "objects_failed": objects_failed,
                "objects_skipped": objects_skipped,
                "objects_retried": objects_retried,
                "retry_success": retry_success,
                "retry_failed": retry_failed,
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
            lines.append(f"- Objects skipped: {objects_skipped}")
            lines.append(f"- Objects retried: {objects_retried}")
            lines.append(f"- Retry success: {retry_success}")
            lines.append(f"- Retry failed: {retry_failed}")
            lines.append(f"- Contacts saved: {contacts_saved_total}")
            lines.append("")
            if cost_total_usd:
                lines.append(f"- Cost (USD): {round(cost_total_usd, 6)}")
                lines.append("")
            if budget_limit_usd:
                lines.append("## Budget")
                lines.append("")
                lines.append(f"- Limit: {budget_limit_usd}")
                lines.append(f"- Spent today (before run): {round(spent_today_usd, 6)}")
                lines.append(f"- Stopped due to budget: {'yes' if budget_exceeded else 'no'}")
                lines.append("")
            lines.append("## Objects")
            lines.append("")
            for it in items:
                status = "ok" if not it.get("error") else "error"
                if it.get("skipped"):
                    status = f"skipped:{it.get('skipped')}"
                retry_note = ""
                if it.get("retries_attempted"):
                    retry_note = f" · retry={ 'success' if it.get('email_found_after_retry') else 'fail' }({it.get('retries_attempted')})"
                lines.append(f"- {it['legacy_id']} · {it['name']} · saved={it['saved_contacts']} · {status}{retry_note}")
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


