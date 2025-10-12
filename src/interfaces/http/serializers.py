from __future__ import annotations

from typing import Any

from rest_framework import serializers

from core.models import Object, Contact
from integrations.ai.models import EnrichmentRun, EnrichmentLog
from domain.accommodations.models import Accommodation, AccommodationContact


class SportObjectListSerializer(serializers.ModelSerializer):
    country = serializers.SerializerMethodField()
    city = serializers.SerializerMethodField()
    contacts_by_source = serializers.SerializerMethodField()
    address_line1 = serializers.SerializerMethodField()
    infrastructure = serializers.SerializerMethodField()
    sports = serializers.SerializerMethodField()
    ai_notes = serializers.SerializerMethodField()

    class Meta:
        model = Object
        fields = [
            "id",
            "legacy_id",
            "name",
            "slug",
            "is_published",
            "website_url",
            "description_text",
            "country",
            "city",
            "address_line1",
            "infrastructure",
            "sports",
            "created_at",
            "updated_at",
            "contacts_by_source",
            "ai_notes",
        ]

    def get_country(self, obj: Object) -> str | None:
        addr = next(iter(getattr(obj, "addresses", []).all()), None) if hasattr(obj, "addresses") else None
        return addr.country if addr else None

    def get_city(self, obj: Object) -> str | None:
        addr = next(iter(getattr(obj, "addresses", []).all()), None) if hasattr(obj, "addresses") else None
        return addr.city if addr else None

    def get_contacts_by_source(self, obj: Object) -> dict[str, list[dict[str, Any]]]:
        by_source: dict[str, list[dict[str, Any]]] = {
            "legacy_db": [],
            "business_data_api": [],
            "ai": [],
        }
        contacts = getattr(obj, "contacts", []).all() if hasattr(obj, "contacts") else []
        for c in contacts:
            kind = "email" if c.email else "phone" if c.phone else "other"
            value = c.email or c.phone or c.name
            entry: dict[str, Any] = {
                "name": c.name,
                "title": c.title,
                "kind": kind,
                "value": value,
                "label": c.title or None,
                "note": c.note,
                "confidence": c.confidence,
                "source_url": c.source_url,
                "fetched_at": c.fetched_at,
            }
            by_source.get(c.source or "legacy_db", []).append(entry)
        # Sort each list by confidence desc (None last)
        for key in by_source.keys():
            by_source[key] = sorted(
                by_source[key], key=lambda x: (x.get("confidence") is None, -(x.get("confidence") or 0)),
            )
        # Drop empty sources for compactness
        return {k: v for k, v in by_source.items() if v}

    def get_address_line1(self, obj: Object) -> str | None:
        addr = next(iter(getattr(obj, "addresses", []).all()), None) if hasattr(obj, "addresses") else None
        return addr.line1 if addr else None

    def get_infrastructure(self, obj: Object) -> list[str]:
        details = getattr(obj, "infra_details", []).all() if hasattr(obj, "infra_details") else []
        out: list[str] = []
        for d in details:
            try:
                if getattr(d, "key", None) == "infrastructure" and d.value:
                    out.append(d.value)
            except Exception:
                continue
        return out

    def get_sports(self, obj: Object) -> list[dict[str, Any]]:
        rels = getattr(obj, "object_sports", []).all() if hasattr(obj, "object_sports") else []
        result: list[dict[str, Any]] = []
        for rel in rels:
            try:
                sport = rel.sport
                result.append({
                    "name": getattr(sport, "name", None),
                    "federation": getattr(sport, "federation", None),
                    "category": getattr(rel, "category", None),
                })
            except Exception:
                continue
        return result

    def get_ai_notes(self, obj: Object) -> str | None:
        # Extract notes from the latest EnrichmentLog raw_response if present.
        try:
            log = (
                EnrichmentLog.objects
                .filter(object_id=getattr(obj, "id", None))
                .order_by("-created_at")
                .only("raw_response", "created_at")
                .first()
            )
            if not log or not isinstance(log.raw_response, dict):
                return None
            raw = log.raw_response
            # Try to locate tool/function call arguments with a JSON containing 'notes'
            output = raw.get("output")
            if isinstance(output, list):
                for item in output:
                    try:
                        t = (item or {}).get("type")
                        name = (item or {}).get("name") or ((item or {}).get("function") or {}).get("name")
                        if t in ("tool_call", "function_call") and name == "contact_enrichment_output":
                            args = (item or {}).get("arguments") or ((item or {}).get("function") or {}).get("arguments")
                            if isinstance(args, str) and args.strip():
                                import json as _json
                                try:
                                    parsed = _json.loads(args)
                                    notes = parsed.get("notes") if isinstance(parsed, dict) else None
                                    if isinstance(notes, str) and notes.strip():
                                        return notes.strip()
                                except Exception:
                                    pass
                        # Memory agent (no tools): nested message -> content -> output_text.text JSON
                        if t == "message":
                            content_list = (item or {}).get("content")
                            if isinstance(content_list, list):
                                for c in content_list:
                                    try:
                                        if (c or {}).get("type") == "output_text":
                                            txt = (c or {}).get("text")
                                            if isinstance(txt, str) and txt.strip():
                                                import json as _json
                                                try:
                                                    parsed = _json.loads(txt)
                                                    if isinstance(parsed, dict):
                                                        notes = parsed.get("notes")
                                                        if isinstance(notes, str) and notes.strip():
                                                            return notes.strip()
                                                except Exception:
                                                    pass
                                    except Exception:
                                        continue
                    except Exception:
                        continue
            # Fallback: if output_text-like field present and JSON, parse notes
            text = raw.get("output_text") or raw.get("content")
            if isinstance(text, str) and text.strip():
                import json as _json
                try:
                    parsed = _json.loads(text)
                    if isinstance(parsed, dict):
                        notes = parsed.get("notes")
                        if isinstance(notes, str) and notes.strip():
                            return notes.strip()
                except Exception:
                    pass
            return None
        except Exception:
            return None


class AccommodationListSerializer(serializers.ModelSerializer):
    legacy_id = serializers.CharField(source="customer_id")
    contacts_by_source = serializers.SerializerMethodField()
    ai_notes = serializers.SerializerMethodField()

    class Meta:
        model = Accommodation
        fields = [
            "id",
            "legacy_id",
            "name",
            "country",
            "city",
            "website",
            "phone",
            "email",
            "contacts_by_source",
            "ai_notes",
            "created_at",
            "updated_at",
        ]

    def get_contacts_by_source(self, obj: Accommodation) -> dict[str, list[dict[str, Any]]]:
        by_source: dict[str, list[dict[str, Any]]] = {
            "ai": [],
        }
        contacts = getattr(obj, "contacts", []).all() if hasattr(obj, "contacts") else []
        for c in contacts:
            kind = "email" if c.email else "phone" if c.phone else "other"
            value = c.email or c.phone or c.name
            entry: dict[str, Any] = {
                "name": c.name,
                "title": c.title,
                "kind": kind,
                "value": value,
                "label": c.title or None,
                "note": c.note,
                "confidence": c.confidence,
                "source_url": c.source_url,
                "fetched_at": c.fetched_at,
            }
            by_source.setdefault(c.source or "ai", []).append(entry)
        for key in list(by_source.keys()):
            by_source[key] = sorted(
                by_source[key], key=lambda x: (x.get("confidence") is None, -(x.get("confidence") or 0)),
            )
        return {k: v for k, v in by_source.items() if v}

    def get_ai_notes(self, obj: Accommodation) -> str | None:
        try:
            # Prefer FK linkage if present
            log = (
                EnrichmentLog.objects
                .filter(accommodation_id=getattr(obj, "id", None))
                .order_by("-created_at")
                .only("raw_response", "created_at")
                .first()
            )
            if not log:
                # Fallback by legacy_id
                log = (
                    EnrichmentLog.objects
                    .filter(accommodation__isnull=True, legacy_id=int(getattr(obj, "customer_id")))
                    .order_by("-created_at")
                    .only("raw_response", "created_at")
                    .first()
                )
            if not log or not isinstance(log.raw_response, dict):
                return None
            raw = log.raw_response
            output = raw.get("output")
            if isinstance(output, list):
                for item in output:
                    try:
                        t = (item or {}).get("type")
                        if t == "message":
                            content_list = (item or {}).get("content")
                            if isinstance(content_list, list):
                                for c in content_list:
                                    if (c or {}).get("type") == "output_text":
                                        txt = (c or {}).get("text")
                                        if isinstance(txt, str) and txt.strip():
                                            import json as _json
                                            try:
                                                parsed = _json.loads(txt)
                                                if isinstance(parsed, dict):
                                                    notes = parsed.get("notes")
                                                    if isinstance(notes, str) and notes.strip():
                                                        return notes.strip()
                                            except Exception:
                                                pass
                    except Exception:
                        continue
            text = raw.get("output_text") or raw.get("content")
            if isinstance(text, str) and text.strip():
                import json as _json
                try:
                    parsed = _json.loads(text)
                    if isinstance(parsed, dict):
                        notes = parsed.get("notes")
                        if isinstance(notes, str) and notes.strip():
                            return notes.strip()
                except Exception:
                    pass
            return None
        except Exception:
            return None



class EnrichmentRunSerializer(serializers.ModelSerializer):
    class Meta:
        model = EnrichmentRun
        fields = [
            "id",
            "started_at",
            "finished_at",
            "status",
            "objects_total",
            "objects_succeeded",
            "objects_failed",
            "contacts_created",
            "contacts_updated",
            "cost_usd",
            "created_at",
            "updated_at",
        ]


class EnrichmentLogSerializer(serializers.ModelSerializer):
    class Meta:
        model = EnrichmentLog
        fields = [
            "id",
            "run",
            "legacy_id",
            "object",
            "input_prompt",
            "raw_response",
            "error",
            "created_at",
        ]

