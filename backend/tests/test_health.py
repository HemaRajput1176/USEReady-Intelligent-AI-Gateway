"""Tests for the GET /health endpoint and request context middleware."""

from fastapi.testclient import TestClient


def test_health_endpoint_returns_healthy_status(client: TestClient) -> None:
    """Verify GET /health returns expected Phase 1 metadata and dependency states."""
    response = client.get("/health")
    assert response.status_code == 200

    payload = response.json()
    assert payload["status"] == "healthy"
    assert payload["service"] == "LLM Gateway"
    assert payload["phase"] == "Phase 1 Foundation"
    assert payload["environment"] == "test"
    assert "timestamp" in payload
    assert payload["dependencies"]["postgresql"]["status"] == "not_configured"
    assert payload["dependencies"]["redis"]["status"] == "not_configured"
    assert payload["policy"]["zero_paid_api_policy"] is True
    assert payload["policy"]["allow_paid_providers"] is False
    assert payload["policy"]["monthly_spend_cap_usd"] == 0.0
    assert payload["policy"]["total_supported_providers"] == 4


def test_health_attaches_request_id_header(client: TestClient) -> None:
    """Verify RequestContextMiddleware echoes or generates X-Request-ID."""
    response = client.get("/health", headers={"X-Request-ID": "req-phase1-check"})
    assert response.status_code == 200
    assert response.headers.get("X-Request-ID") == "req-phase1-check"

    generated = client.get("/health")
    assert generated.status_code == 200
    assert generated.headers.get("X-Request-ID")
