from __future__ import annotations

import csv
import json
import os
import re
import html
import time
from typing import Any, Dict, List, Optional, Tuple

from django.core.management.base import BaseCommand
from django.db.models import Exists, OuterRef, Q, Sum, Subquery, Count
from django.db.models.functions import Upper, Trim
from django.utils import timezone

from integrations.ai.models import EnrichmentRun, EnrichmentLog
from integrations.ai.agents.contact_enrichment.agent import ContactEnrichmentAgent
from integrations.ai.agents.contact_memory.agent import MemoryContactAgent
from integrations.ai.services import upsert_ai_contact
from core.models import Object, Contact, LegacyObject, Address


class Command(BaseCommand):
    help = (
        "AI enrichment sampling: process up to N sport objects per country, "
        "persist contacts/logs, and emit an easy-to-copy CSV with a per-country summary"
    )

    def add_arguments(self, parser):
        parser.add_argument("--per-country", type=int, default=10, help="Max objects to process per country")
        parser.add_argument("--delay", type=float, default=0.0, help="Delay seconds between objects")

    def handle(self, *args, **options):
        per_country: int = options["per_country"]
        delay: float = options["delay"]

        # Create an EnrichmentRun so results appear in /api/ai/runs
        run: Optional[EnrichmentRun]
        try:
            run = EnrichmentRun.objects.create(status="running")
            self.stdout.write(self.style.HTTP_INFO(f"Created EnrichmentRun {run.id}"))
        except Exception as ex:
            run = None
            self.stdout.write(self.style.WARNING(f"Failed to create EnrichmentRun automatically: {ex}"))

        # Determine agent by env switch
        try:
            memory_mode = int(os.getenv("AI_MEMORY_SEARCH", "0")) == 1
        except Exception:
            memory_mode = False
        agent = MemoryContactAgent() if memory_mode else ContactEnrichmentAgent()
        self.stdout.write(self.style.HTTP_INFO(
            f"Using agent: {agent.__class__.__name__} (AI_MEMORY_SEARCH={'1' if memory_mode else '0'})"
        ))

        # Daily budget guard
        started_at = timezone.now()
        try:
            budget_limit_env = (os.getenv("AI_DAILY_BUDGET_USD", "") or "").strip()
            budget_limit = float(budget_limit_env) if budget_limit_env else 0.0
        except Exception:
            budget_limit = 0.0
        try:
            agg = EnrichmentRun.objects.filter(started_at__date=started_at.date()).aggregate(total=Sum("cost_usd"))
            spent_today = float(agg.get("total") or 0.0)
        except Exception:
            spent_today = 0.0
        cost_total_usd: float = 0.0
        budget_exceeded = False

        # Compile regexes for legacy Notes scan (same as enrich_ai)
        email_re = re.compile(r"\b[\w.-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
        phone_re = re.compile(r"[+()\d][\d\s()+-]{6,}")

        def notes_has_contact(raw_notes: Optional[str]) -> bool:
            if not raw_notes or not isinstance(raw_notes, str) or not raw_notes.strip():
                return False
            text = re.sub(r"(?i)<br\s*/?>", "\n", raw_notes)
            text = re.sub(r"<[^>]+>", " ", text)
            text = html.unescape(text)
            has_email = bool(email_re.search(text))
            cand = phone_re.findall(text)
            has_phone = any(sum(ch.isdigit() for ch in c) >= 7 for c in cand)
            return has_email or has_phone

        # Base queryset: objects with no saved contacts (phone/email)
        contact_qs = (
            Contact.objects
            .filter(object_id=OuterRef("pk"))
            .filter(Q(phone__isnull=False) | Q(email__isnull=False))
        )

        # Annotate first country via subquery for grouping
        first_country_sq = Subquery(
            Address.objects.filter(object_id=OuterRef("pk")).order_by("id").values("country")[:1]
        )

        base_qs = (
            Object.objects
            .annotate(has_contact=Exists(contact_qs))
            .filter(has_contact=False)
            .annotate(country=first_country_sq)
            .order_by("country", "legacy_id")
        )

        # Determine eligible countries: normalized country with > 15 distinct objects
        placeholders = {"", "-", "N/A", "UNKNOWN", "NULL"}
        eligible_qs = (
            Address.objects
            .annotate(c=Upper(Trim("country")))
            .exclude(c__in=list(placeholders))
            .values("c")
            .annotate(n=Count("object_id", distinct=True))
            .filter(n__gt=15)
            .order_by("c")
        )
        eligible_countries = set(row["c"] for row in eligible_qs)
        # Log eligible countries and counts
        self.stdout.write(self.style.HTTP_INFO("Eligible countries (>15 objects):"))
        for row in eligible_qs:
            self.stdout.write(f"- {row['c']}: {row['n']}")
        if not eligible_countries:
            self.stdout.write(self.style.WARNING("No eligible countries found (>15 objects). Nothing to process."))

        # Iterate and pick up to N per country (skip on legacy Notes contact)
        per_country_count: Dict[str, int] = {}
        processed_ids: set[int] = set()

        # CSV accumulation
        csv_rows: List[List[str]] = []
        # For per-country success computation
        success_tracker: Dict[str, Tuple[int, int]] = {}  # country -> (total_sampled, with_contacts)

        total_seen = 0
        total_processed = 0
        total_succeeded = 0
        total_failed = 0

        # Log base candidate distribution (no contacts yet)
        try:
            base_dist = (
                base_qs.values("country")
                .annotate(n=Count("id"))
                .order_by("country")
            )
            self.stdout.write(self.style.HTTP_INFO("Base candidates without contacts (by country):"))
            for r in base_dist:
                self.stdout.write(f"- {(r['country'] or 'UNKNOWN')}: {r['n']}")
        except Exception:
            pass

        skipped_not_eligible = 0
        skipped_notes = 0

        for obj in base_qs.iterator(chunk_size=200):
            country_raw = (obj.country or "").strip() if hasattr(obj, "country") else ""
            country_norm = (country_raw or "").strip().upper() or "UNKNOWN"

            # Only process eligible countries (>15 objects)
            if country_norm not in eligible_countries:
                skipped_not_eligible += 1
                continue

            # Respect per-country cap based on actually processed objects
            taken = per_country_count.get(country_norm, 0)
            if taken >= per_country:
                continue

            # Skip if legacy Notes already have contacts
            try:
                lo = LegacyObject.objects.filter(legacy_id=obj.legacy_id).only("raw").first()
                notes = (lo.raw or {}).get("Notes") if lo and isinstance(lo.raw, dict) else None
                if notes_has_contact(notes):
                    # do not count toward per-country processed; just skip
                    skipped_notes += 1
                    continue
            except Exception:
                pass

            total_seen += 1
            self.stdout.write("")
            self.stdout.write(self.style.HTTP_INFO(
                f"{total_seen}. country={country_norm} legacy_id={obj.legacy_id} name={obj.name}"
            ))

            result = agent.run(obj=obj, run=run)
            saved_count = 0
            if result.success:
                data_dict = result.data if isinstance(result.data, dict) else {"preview": result.data}
                preview = data_dict.get("preview") or {}
                # accumulate cost
                try:
                    meta_cost = data_dict.get("meta", {}).get("cost_usd")
                    if isinstance(meta_cost, (int, float)):
                        cost_total_usd += float(meta_cost)
                except Exception:
                    pass
                # Persist notes into Object if present
                try:
                    notes_val = preview.get("notes")
                    if isinstance(notes_val, str) and notes_val.strip():
                        obj.notes = notes_val.strip()
                        obj.save(update_fields=["notes", "updated_at"])
                except Exception:
                    pass
                # Persist contacts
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
                        # CSV rows: one per phone and/or email value
                        if phone:
                            csv_rows.append([
                                country_norm,
                                str(obj.legacy_id or ""),
                                obj.name,
                                phone,
                                f"{confidence if confidence is not None else ''}",
                            ])
                        if email:
                            csv_rows.append([
                                country_norm,
                                str(obj.legacy_id or ""),
                                obj.name,
                                email,
                                f"{confidence if confidence is not None else ''}",
                            ])
                        saved_count += 1
                    except Exception:
                        # ignore per-contact save errors to continue the run
                        pass

                # Log raw response
                raw_resp = data_dict.get("meta", {}).get("raw_response")
                if raw_resp is not None and run is not None:
                    try:
                        EnrichmentLog.objects.create(
                            run=run,
                            object=obj,
                            legacy_id=obj.legacy_id or 0,
                            input_prompt=None,
                            raw_response=raw_resp,
                        )
                    except Exception:
                        pass

                total_processed += 1
                if saved_count > 0:
                    total_succeeded += 1
                else:
                    # Still include a row with blanks so managers can review failures
                    csv_rows.append([country_norm, str(obj.legacy_id or ""), obj.name, "", ""]) 
                # track per-country stats
                t, w = success_tracker.get(country_norm, (0, 0))
                success_tracker[country_norm] = (t + 1, w + (1 if saved_count > 0 else 0))
                per_country_count[country_norm] = per_country_count.get(country_norm, 0) + 1
            else:
                total_failed += 1
                # include failure row as blank contact
                csv_rows.append([country_norm, str(obj.legacy_id or ""), obj.name, "", ""]) 
                t, w = success_tracker.get(country_norm, (0, 0))
                success_tracker[country_norm] = (t + 1, w)
                per_country_count[country_norm] = per_country_count.get(country_norm, 0) + 1

            if delay:
                time.sleep(delay)

            # Fast exit if all currently encountered countries reached cap and queryset is ordered by country
            # We keep iterating through entire queryset for simplicity; command is one-off and bounded

        finished_at = timezone.now()

        # Update run totals
        if run is not None:
            try:
                run.objects_total = total_processed + total_failed
                run.objects_succeeded = total_succeeded
                run.objects_failed = total_failed
                run.contacts_created = 0  # not tracked precisely here
                run.status = "completed"
                run.finished_at = finished_at
                if cost_total_usd and cost_total_usd > 0:
                    from decimal import Decimal, ROUND_HALF_UP as _ROUND
                    run.cost_usd = Decimal(cost_total_usd).quantize(Decimal("0.01"), rounding=_ROUND)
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
            except Exception:
                pass

        # Per-country CSV writing (robust partial outputs)
        from pathlib import Path
        exports_dir = Path("/home/app/exports")
        try:
            exports_dir.mkdir(parents=True, exist_ok=True)
        except Exception:
            pass
        run_id_str = str(run.id) if run else f"adhoc_{started_at.strftime('%Y%m%dT%H%M%SZ')}"
        run_dir = exports_dir / f"sample_run_{run_id_str}"
        try:
            run_dir.mkdir(parents=True, exist_ok=True)
        except Exception:
            pass

        # Helper: write a single row to a country's CSV, creating header if new
        def _write_country_row(country_code: str, row: List[str]) -> None:
            safe = re.sub(r"[^A-Z0-9_-]+", "_", country_code.upper()) or "UNKNOWN"
            path = run_dir / f"{safe}.csv"
            try:
                is_new = not path.exists()
            except Exception:
                is_new = False
            try:
                with path.open("a", encoding="utf-8", newline="") as f:
                    w = csv.writer(f)
                    if is_new:
                        w.writerow(["country", "legacy_id", "name", "phone/email", "confidence"])
                    w.writerow(row)
            except Exception:
                pass

        # Emit accumulated per-object rows to respective country files
        for row in csv_rows:
            _write_country_row(row[0] or "UNKNOWN", row)

        # Append per-country summary at the end of each country's file
        finalized = set()
        for ctry, (total_ct, with_ct) in sorted(success_tracker.items()):
            safe = re.sub(r"[^A-Z0-9_-]+", "_", (ctry or "UNKNOWN").upper()) or "UNKNOWN"
            path = run_dir / f"{safe}.csv"
            pct = int(round((with_ct / total_ct) * 100)) if total_ct else 0
            try:
                with path.open("a", encoding="utf-8", newline="") as f:
                    w = csv.writer(f)
                    w.writerow([])
                    w.writerow(["country", "total_sampled", "objects_with_contacts", "success_pct"])
                    w.writerow([ctry, str(total_ct), str(with_ct), str(pct)])
                finalized.add(ctry)
            except Exception:
                pass

        self.stdout.write(self.style.SUCCESS(f"Per-country CSVs written under: {str(run_dir)}"))

        # Budget info output
        if budget_limit:
            self.stdout.write(self.style.HTTP_INFO(
                f"Budget: limit={budget_limit}, spent_today(before)={spent_today}, run_cost~={round(cost_total_usd, 6)}"
            ))

        # Print skip reasons summary
        self.stdout.write(self.style.HTTP_INFO(
            f"Skipped (not eligible country >15 objs): {skipped_not_eligible} | Skipped (legacy Notes has contact): {skipped_notes}"
        ))

        self.stdout.write(self.style.SUCCESS(
            f"Done. Processed per-country up to {per_country}. Objects processed={total_processed}, succeeded={total_succeeded}, failed={total_failed}."
        ))


