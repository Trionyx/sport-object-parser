from __future__ import annotations

from django.test import Client


def test_health_ok():
    client = Client()
    resp = client.get("/health")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "ok"
    assert "version" in data
    assert "time" in data


