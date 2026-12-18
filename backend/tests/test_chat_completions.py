"""API integration tests for POST /v1/chat/completions lifecycle, validation, and errors."""

from fastapi.testclient import TestClient

from app.core.config import Settings, get_settings
from app.core.security import hash_api_key
from app.main import create_app


def test_chat_completions_returns_503_no_eligible_provider_by_default(
    client: TestClient,
) -> None:
    """Verify honest 503 NO_ELIGIBLE_PROVIDER when no free/local provider is configured."""
    response = client.post(
        "/v1/chat/completions",
        json={
            "model": "llama3.2:3b",
            "messages": [{"role": "user", "content": "Hello gateway"}],
        },
        headers={"X-Correlation-ID": "corr-test-503"},
    )
    assert response.status_code == 503
    assert response.headers.get("X-Request-ID")
    assert response.headers.get("X-Correlation-ID") == "corr-test-503"

    body = response.json()
    assert body["error"]["code"] == "NO_ELIGIBLE_PROVIDER"
    assert body["error"]["request_id"] == response.headers["X-Request-ID"]
    assert body["error"]["correlation_id"] == "corr-test-503"


def test_chat_completions_validation_for_invalid_model_and_messages(
    client: TestClient,
) -> None:
    """Verify Pydantic validation rejects invalid models, empty messages, and bad roles."""
    invalid_model = client.post(
        "/v1/chat/completions",
        json={"model": "   ", "messages": [{"role": "user", "content": "Hi"}]},
    )
    assert invalid_model.status_code == 422
    assert invalid_model.json()["error"]["code"] == "validation_error"

    empty_messages = client.post(
        "/v1/chat/completions",
        json={"model": "llama3.2:3b", "messages": []},
    )
    assert empty_messages.status_code == 422
    assert empty_messages.json()["error"]["code"] == "validation_error"

    invalid_role = client.post(
        "/v1/chat/completions",
        json={
            "model": "llama3.2:3b",
            "messages": [{"role": "superuser", "content": "SECRET_PROMPT_SHOULD_NOT_LEAK"}],
        },
    )
    assert invalid_role.status_code == 422
    assert "SECRET_PROMPT_SHOULD_NOT_LEAK" not in invalid_role.text

    invalid_temp = client.post(
        "/v1/chat/completions",
        json={
            "model": "llama3.2:3b",
            "messages": [{"role": "user", "content": "Hi"}],
            "temperature": 3.5,
        },
    )
    assert invalid_temp.status_code == 422

    invalid_max_tokens = client.post(
        "/v1/chat/completions",
        json={
            "model": "llama3.2:3b",
            "messages": [{"role": "user", "content": "Hi"}],
            "max_tokens": 0,
        },
    )
    assert invalid_max_tokens.status_code == 422


def test_chat_completions_streaming_returns_503_when_no_provider_configured(
    client: TestClient,
) -> None:
    """Verify stream=true obeys eligibility checks and returns 503 when unconfigured."""
    response = client.post(
        "/v1/chat/completions",
        json={
            "model": "llama3.2:3b",
            "messages": [{"role": "user", "content": "Hi"}],
            "stream": True,
        },
    )
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "NO_ELIGIBLE_PROVIDER"


def test_chat_completions_authentication_foundation() -> None:
    """Verify gateway API key auth rejects missing/invalid keys and accepts valid keys."""
    key_hash = hash_api_key("gw_valid_local_test_key", pepper="test-pepper")
    auth_settings = Settings(
        _env_file=None,
        environment="test",
        require_gateway_api_key=True,
        gateway_api_key_hashes=[key_hash],
        gateway_api_key_pepper="test-pepper",
    )
    app = create_app(auth_settings)
    app.dependency_overrides[get_settings] = lambda: auth_settings

    with TestClient(app) as auth_client:
        missing = auth_client.post(
            "/v1/chat/completions",
            json={"model": "llama3.2:3b", "messages": [{"role": "user", "content": "Hi"}]},
        )
        assert missing.status_code == 401
        assert missing.json()["error"]["code"] == "authentication_error"

        malformed = auth_client.post(
            "/v1/chat/completions",
            headers={"Authorization": "Basic abc123"},
            json={"model": "llama3.2:3b", "messages": [{"role": "user", "content": "Hi"}]},
        )
        assert malformed.status_code == 401

        valid = auth_client.post(
            "/v1/chat/completions",
            headers={"Authorization": "Bearer gw_valid_local_test_key"},
            json={"model": "llama3.2:3b", "messages": [{"role": "user", "content": "Hi"}]},
        )
        # Passes auth and reaches provider eligibility check (503 since no DB/provider active)
        assert valid.status_code == 503
        assert valid.json()["error"]["code"] == "NO_ELIGIBLE_PROVIDER"


def test_zero_paid_budget_policy_rejects_paid_config_overrides() -> None:
    """Verify attempts to enable paid spending or paid providers are rejected with 403."""
    bad_settings = Settings(
        _env_file=None,
        environment="test",
        allow_paid_providers=True,
        max_monthly_spend_usd=25.0,
    )
    app = create_app(bad_settings)
    app.dependency_overrides[get_settings] = lambda: bad_settings

    with TestClient(app) as restricted_client:
        resp = restricted_client.post(
            "/v1/chat/completions",
            json={"model": "llama3.2:3b", "messages": [{"role": "user", "content": "Hi"}]},
        )
        assert resp.status_code == 403
        assert resp.json()["error"]["code"] == "budget_restriction"
