from __future__ import annotations

from django.urls import path
from drf_spectacular.views import SpectacularJSONAPIView, SpectacularSwaggerView
from interfaces.http.health import health_view
from interfaces.http.ping import ping_view
from interfaces.http.views import SportObjectListView, AccommodationListView
from interfaces.http.views import EnrichmentRunListView, EnrichmentLogListView


urlpatterns = [
    path("health", health_view, name="health"),
    path("schema", SpectacularJSONAPIView.as_view(), name="schema"),
    path("docs", SpectacularSwaggerView.as_view(url_name="schema"), name="docs"),
    path("api/ping", ping_view, name="ping"),
    path("api/sport-objects", SportObjectListView.as_view(), name="sport-objects-list"),
    path("api/accommodations", AccommodationListView.as_view(), name="accommodations-list"),
    path("api/ai/runs", EnrichmentRunListView.as_view(), name="ai-runs-list"),
    path("api/ai/logs/<uuid:run_id>", EnrichmentLogListView.as_view(), name="ai-logs-by-run"),
]


