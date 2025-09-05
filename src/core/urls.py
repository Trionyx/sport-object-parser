from __future__ import annotations

from django.urls import path
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView
from interfaces.http.health import health_view
from interfaces.http.ping import ping_view


urlpatterns = [
    path("health", health_view, name="health"),
    path("schema", SpectacularAPIView.as_view(), name="schema"),
    path("docs", SpectacularSwaggerView.as_view(url_name="schema"), name="docs"),
    path("api/ping", ping_view, name="ping"),
]


