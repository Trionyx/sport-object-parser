from __future__ import annotations

from typing import Any

from drf_spectacular.utils import extend_schema, OpenApiParameter, OpenApiExample  # type: ignore[import-not-found]
from rest_framework.generics import ListAPIView  # type: ignore[import-not-found]

from core.models import Object
from domain.accommodations.models import Accommodation
from .serializers import SportObjectListSerializer, AccommodationListSerializer
from .pagination import DefaultPagination
from .filters import apply_object_filters, apply_accommodation_filters


@extend_schema(
    tags=["sport-objects"],
    auth=[{"TokenAuth": []}],
    parameters=[
        OpenApiParameter(name="legacy_id", description="Filter by original legacy object ID", required=False, type=int),
        OpenApiParameter(name="country", description="Filter by country (case-insensitive)", required=False, type=str),
        OpenApiParameter(name="city", description="Filter by city (case-insensitive)", required=False, type=str),
        OpenApiParameter(name="name", description="Substring match on name", required=False, type=str),
        OpenApiParameter(name="page", description="Page number (1-based)", required=False, type=int),
        OpenApiParameter(name="page_size", description="Items per page (max 100)", required=False, type=int),
    ],
    examples=[
        OpenApiExample(
            "Sport object with contacts_by_source",
            value={
                "id": "f0e1d2c3-...",
                "legacy_id": 123,
                "name": "Olympic Pool",
                "slug": "olympic-pool",
                "is_published": True,
                "website_url": "https://example.com",
                "description_text": "Modern 50m pool with 10 lanes and spectator stands.",
                "country": "PL",
                "city": "Warsaw",
                "address_line1": "123 Main St, 00-001 Warsaw",
                "infrastructure": [
                    "Olympic-size pool",
                    "Gym facilities",
                    "Sauna"
                ],
                "sports": [
                    {"name": "Swimming", "federation": "FINA", "category": "olympic"},
                    {"name": "Water Polo", "category": "olympic"}
                ],
                "contacts_by_source": {
                    "legacy_db": [{
                        "name": "John Doe",
                        "title": "Manager",
                        "kind": "phone",
                        "value": "+48 22 555 0101",
                        "note": "Speaks English",
                    }],
                    "business_data_api": [{"kind": "email", "value": "info@example.com"}],
                    "ai": [
                        {
                            "name": "Jane Smith",
                            "title": "Assistant",
                            "kind": "phone",
                            "value": "+48 22 555 0109",
                            "confidence": 0.87,
                            "source_url": "https://example.com/contact"
                        }
                    ]
                },
                "created_at": "2025-09-24T10:00:00Z",
                "updated_at": "2025-09-24T10:00:00Z"
            },
        )
    ],
)
class SportObjectListView(ListAPIView):
    serializer_class = SportObjectListSerializer
    pagination_class = DefaultPagination

    def get_queryset(self):  # type: ignore[override]
        qs = Object.objects.all().order_by("-updated_at")
        return apply_object_filters(qs, self.request.query_params)


@extend_schema(
    tags=["accommodations"],
    auth=[{"TokenAuth": []}],
    parameters=[
        OpenApiParameter(name="legacy_id", description="Filter by original legacy accommodation ID (idhotel)", required=False, type=str),
        OpenApiParameter(name="country", description="Filter by country (case-insensitive)", required=False, type=str),
        OpenApiParameter(name="city", description="Filter by city (case-insensitive)", required=False, type=str),
        OpenApiParameter(name="name", description="Substring match on name", required=False, type=str),
        OpenApiParameter(name="page", description="Page number (1-based)", required=False, type=int),
        OpenApiParameter(name="page_size", description="Items per page (max 100)", required=False, type=int),
    ],
    examples=[
        OpenApiExample(
            "Accommodation basic",
            value={
                "id": "a1b2c3d4-...",
                "legacy_id": "2257",
                "name": "Hotel Example",
                "country": "PL",
                "city": "Warsaw",
                "website": "https://hotel.example.com",
                "phone": "+48 22 000 0000",
                "email": "contact@hotel.example.com",
                "contacts_by_source": {},
                "created_at": "2025-09-24T10:00:00Z",
                "updated_at": "2025-09-24T10:00:00Z"
            },
        )
    ],
)
class AccommodationListView(ListAPIView):
    serializer_class = AccommodationListSerializer
    pagination_class = DefaultPagination

    def get_queryset(self):  # type: ignore[override]
        qs = Accommodation.objects.all().order_by("-updated_at")
        return apply_accommodation_filters(qs, self.request.query_params)


