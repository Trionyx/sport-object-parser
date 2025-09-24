from __future__ import annotations

from typing import Any

from rest_framework import serializers

from core.models import Object, Contact
from domain.accommodations.models import Accommodation


class SportObjectListSerializer(serializers.ModelSerializer):
    country = serializers.SerializerMethodField()
    city = serializers.SerializerMethodField()
    contacts_by_source = serializers.SerializerMethodField()
    address_line1 = serializers.SerializerMethodField()
    infrastructure = serializers.SerializerMethodField()
    sports = serializers.SerializerMethodField()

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


class AccommodationListSerializer(serializers.ModelSerializer):
    legacy_id = serializers.CharField(source="customer_id")
    contacts_by_source = serializers.SerializerMethodField()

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
            "created_at",
            "updated_at",
        ]

    def get_contacts_by_source(self, obj: Accommodation) -> dict[str, list[dict[str, Any]]]:
        # For Step 1, accommodations don't have linked Contact model.
        # We can later aggregate from related sport object if linked, or enrich directly per lodging.
        return {}


