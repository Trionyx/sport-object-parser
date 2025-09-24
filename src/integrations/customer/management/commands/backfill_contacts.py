from __future__ import annotations

import json
import re
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from core.models import LegacyObject, Object, Contact


class Command(BaseCommand):
    help = "Backfill Contact records from LegacyObject.raw without calling the legacy API."

    def add_arguments(self, parser):
        parser.add_argument(
            "--legacy-ids",
            type=str,
            help="Limit to these legacy object IDs (comma/space/semicolon-separated). Default: all",
        )
        parser.add_argument(
            "--offset",
            type=int,
            default=0,
            help="Skip first N legacy objects (after filtering)",
        )
        parser.add_argument(
            "--limit",
            type=int,
            help="Process at most N legacy objects",
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Validate and print what would be done without writing to DB",
        )

    def handle(self, *args, **options):
        legacy_ids_arg: Optional[str] = options.get("legacy_ids")
        offset: int = options.get("offset", 0)
        limit: Optional[int] = options.get("limit")
        dry_run: bool = options.get("dry_run", False)

        ids_filter: Optional[Set[int]] = None
        if legacy_ids_arg:
            ids_filter = set(self._parse_ids_arg(legacy_ids_arg))

        qs = LegacyObject.objects.all().only("legacy_id", "raw")
        if ids_filter:
            qs = qs.filter(legacy_id__in=ids_filter)

        total = qs.count()
        self.stdout.write(f"Scanning {total} legacy objects for contacts (offset={offset}, limit={limit or '∞'})...")

        created = 0
        updated = 0
        skipped = 0
        processed = 0

        iterator = qs.order_by("legacy_id").iterator(chunk_size=500)
        # Apply offset/limit manually to keep memory low
        for lo in iterator:
            if processed < offset:
                processed += 1
                continue
            if limit is not None and (processed - offset) >= limit:
                break
            processed += 1

            obj = Object.objects.filter(legacy_id=lo.legacy_id).first()
            if not obj:
                skipped += 1
                continue

            contacts_payload = self._extract_contacts_payload(lo.raw)
            if not contacts_payload:
                skipped += 1
                continue

            for payload in contacts_payload:
                normalized = self._normalize_contact(payload)
                if not normalized:
                    continue
                name, title, phone, email, note, active = normalized
                if dry_run:
                    continue
                with transaction.atomic():
                    contact, created_flag = Contact.objects.get_or_create(
                        object=obj,
                        name=name,
                        phone=phone,
                        email=email,
                        defaults={
                            "title": title,
                            "note": note,
                            "active": active,
                            "source": Contact.SOURCE_LEGACY,
                            "confidence": 1.0,
                            "fetched_at": timezone.now(),
                            "raw_json": payload,
                        },
                    )
                    if created_flag:
                        created += 1
                    else:
                        changed = False
                        # Update soft fields if changed
                        if title and contact.title != title:
                            contact.title = title
                            changed = True
                        if note and contact.note != note:
                            contact.note = note
                            changed = True
                        if active is not None and contact.active != active:
                            contact.active = active
                            changed = True
                        # Always ensure provenance set
                        if contact.source != Contact.SOURCE_LEGACY:
                            contact.source = Contact.SOURCE_LEGACY
                            changed = True
                        if contact.confidence is None:
                            contact.confidence = 1.0
                            changed = True
                        if changed:
                            contact.fetched_at = timezone.now()
                            contact.save(update_fields=["title", "note", "active", "source", "confidence", "fetched_at"])  # type: ignore[arg-type]
                            updated += 1

        self.stdout.write("\n" + "=" * 50)
        self.stdout.write("CONTACT BACKFILL SUMMARY")
        self.stdout.write("=" * 50)
        self.stdout.write(f"  Processed legacy objects: {processed}")
        self.stdout.write(f"  Contacts created: {created}")
        self.stdout.write(f"  Contacts updated: {updated}")
        self.stdout.write(f"  Skipped (no object/no contacts): {skipped}")

    # -------------------- helpers --------------------
    def _parse_ids_arg(self, ids_arg: str) -> List[int]:
        parts = re.split(r"[\s,;]+", ids_arg.strip())
        out: List[int] = []
        for p in parts:
            if not p:
                continue
            try:
                out.append(int(p))
            except Exception:
                continue
        return out

    def _extract_contacts_payload(self, raw: Dict[str, Any]) -> List[Dict[str, Any]]:
        # Legacy UI often stores contacts in a MIGX JSON string field "Contact managers"
        contacts_json = raw.get("Contact managers")
        result: List[Dict[str, Any]] = []
        if isinstance(contacts_json, str) and contacts_json.strip():
            try:
                data = json.loads(contacts_json)
                if isinstance(data, list):
                    for item in data:
                        if isinstance(item, dict):
                            result.append(item)
            except Exception:
                pass
        # Future: also support alternative structures from mapper if present
        return result

    def _normalize_contact(self, payload: Dict[str, Any]) -> Optional[Tuple[str, Optional[str], Optional[str], Optional[str], Optional[str], bool]]:
        # Fields used historically in legacy raw
        name = (payload.get("fio") or payload.get("name") or "").strip()
        if not name:
            return None
        title = (payload.get("jobtitle") or payload.get("title") or None) or None
        phone = self._validate_phone(payload.get("tel") or payload.get("phone"))
        email = self._validate_email(payload.get("email"))
        note = payload.get("comment") or payload.get("note") or None
        active = (payload.get("active", "1") == "1") if payload.get("active") is not None else True
        return name, title, phone, email, note, active

    def _validate_phone(self, phone: Optional[str]) -> Optional[str]:
        if not phone:
            return None
        phone = phone.strip()
        return phone if re.match(r"^[+()0-9\s\-]{7,20}$", phone) else None

    def _validate_email(self, email: Optional[str]) -> Optional[str]:
        if not email:
            return None
        email = email.strip()
        # Basic validation; same approach as ETL
        from django.core.validators import validate_email
        try:
            validate_email(email)
            return email
        except Exception:
            return None


