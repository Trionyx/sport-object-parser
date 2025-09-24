from __future__ import annotations

from typing import Any


def apply_object_filters(queryset, params: dict[str, Any]):
    legacy_id = params.get("legacy_id")
    country = params.get("country")
    city = params.get("city")
    name = params.get("name")

    if legacy_id:
        try:
            queryset = queryset.filter(legacy_id=int(legacy_id))
        except ValueError:
            queryset = queryset.none()

    if country:
        queryset = queryset.filter(addresses__country__iexact=country)
    if city:
        queryset = queryset.filter(addresses__city__iexact=city)
    if name:
        queryset = queryset.filter(name__icontains=name)

    return queryset.distinct()


def apply_accommodation_filters(queryset, params: dict[str, Any]):
    legacy_id = params.get("legacy_id")
    country = params.get("country")
    city = params.get("city")
    name = params.get("name")

    if legacy_id:
        queryset = queryset.filter(customer_id=str(legacy_id))
    if country:
        queryset = queryset.filter(country__iexact=country)
    if city:
        queryset = queryset.filter(city__iexact=city)
    if name:
        queryset = queryset.filter(name__icontains=name)

    return queryset


