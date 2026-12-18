"""Tests for /admin registry and discovery endpoints in standalone DB-unconnected mode."""

from fastapi.testclient import TestClient


def test_admin_registry_endpoints_report_unconnected_db_honestly(client: TestClient) -> None:
    """Verify /admin registry endpoints never fabricate items when DB is unconnected."""
    for path in (
        "/admin/providers",
        "/admin/models",
        "/admin/discovery-history",
        "/admin/quotas",
    ):
        resp = client.get(path)
        assert resp.status_code == 200
        body = resp.json()
        assert body["database_connected"] is False
        assert body["data_source"] == "unavailable"
        assert body["items"] == []


def test_admin_discovery_refresh_skips_cleanly_without_db(client: TestClient) -> None:
    """Verify manual discovery refresh returns structured skipped state when DB is absent."""
    resp = client.post("/admin/discovery/refresh")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "skipped"
    assert body["database_connected"] is False
    assert body["discovery_interval_minutes"] == 360
