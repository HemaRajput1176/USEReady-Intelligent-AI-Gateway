"""Tests for ProviderExecutor error mapping, paid rejection, redaction, and OpenAPI."""

import httpx
import pytest
from fastapi.testclient import TestClient

from app.api.v1.chat import get_chat_service
from app.core.config import Settings, get_settings
from app.core.exceptions import (
    BudgetRestrictionError,
    ProviderConfigurationError,
    ProviderTimeoutError,
    ProviderUnavailableError,
    QuotaExhaustedError,
    RateLimitExhaustedError,
)
from app.core.logging import redact_sensitive_text
from app.main import create_app
from app.providers.execution import (
    BaseExecutionAdapter,
    NormalizedCompletionResult,
    ProviderExecutionRequest,
    ProviderExecutor,
    ProviderMessageInput,
)
from app.reliability.health_monitor import ProviderHealthSnapshot
from app.routing.eligibility import ProviderCandidate
from app.services.chat_service import ChatCompletionService
from app.services.cost_quota import ProviderPricingRule, QuotaPolicy, UsageSnapshot
from app.services.gateway_service import GatewayService, ResolvedExecutionTarget


class _FailingAdapter(BaseExecutionAdapter):
    def __init__(self, exc: Exception) -> None:
        self.provider_slug = "test-adapter"
        self._exc = exc

    async def execute_chat(
        self, request: ProviderExecutionRequest
    ) -> NormalizedCompletionResult:
        raise self._exc


class _SuccessAdapter(BaseExecutionAdapter):
    def __init__(self) -> None:
        self.provider_slug = "ollama"

    async def execute_chat(
        self, request: ProviderExecutionRequest
    ) -> NormalizedCompletionResult:
        return NormalizedCompletionResult(
            provider="ollama",
            model=request.model_id,
            content="Normalized response from local adapter",
            finish_reason="stop",
            prompt_tokens=12,
            completion_tokens=8,
            total_tokens=20,
            latency_ms=14.5,
            usage_reported=True,
            actual_cost_usd=0.0,
        )


def _sample_exec_request() -> ProviderExecutionRequest:
    return ProviderExecutionRequest(
        provider_slug="test-adapter",
        model_id="llama3.2:3b",
        messages=(ProviderMessageInput(role="user", content="Hello"),),
        temperature=0.5,
        max_tokens=64,
        timeout_seconds=2.0,
        request_id="req-unit-1",
    )


async def test_provider_executor_maps_timeout_and_http_errors() -> None:
    """Verify timeout, 429, 401, and connection errors map to gateway exceptions."""
    req = _sample_exec_request()

    with pytest.raises(ProviderTimeoutError):
        await ProviderExecutor.execute(
            _FailingAdapter(httpx.ReadTimeout("timed out")), req
        )

    http_429 = httpx.HTTPStatusError(
        "rate limit",
        request=httpx.Request("POST", "https://example.test/chat"),
        response=httpx.Response(429),
    )
    with pytest.raises(RateLimitExhaustedError):
        await ProviderExecutor.execute(_FailingAdapter(http_429), req)

    http_401 = httpx.HTTPStatusError(
        "unauthorized",
        request=httpx.Request("POST", "https://example.test/chat"),
        response=httpx.Response(401),
    )
    with pytest.raises(ProviderConfigurationError):
        await ProviderExecutor.execute(_FailingAdapter(http_401), req)

    with pytest.raises(ProviderUnavailableError):
        await ProviderExecutor.execute(
            _FailingAdapter(httpx.ConnectError("connection refused")), req
        )


def test_gateway_service_rejects_paid_provider_and_exhausted_quota() -> None:
    """Verify paid-only targets raise BudgetRestrictionError and exhausted free raises 429."""
    service = GatewayService()
    policy = QuotaPolicy(zero_paid_api_policy=True, allow_paid_providers=False)

    paid_target = ResolvedExecutionTarget(
        candidate=ProviderCandidate(
            slug="paid-provider",
            status="verified",
            is_enabled=True,
            adapter_validated=True,
            health=ProviderHealthSnapshot(
                provider_slug="paid-provider", is_available=True, available_model_count=1
            ),
            pricing=ProviderPricingRule(
                provider="paid-provider",
                model_id="paid-model",
                input_cost_per_1m_usd=1.0,
                is_free_tier=False,
                requires_billing=True,
            ),
            usage=UsageSnapshot(),
        ),
        adapter_type="openai_compatible",
        protocol="openai_chat",
        base_url="https://api.example.com/v1",
        auth_required=True,
        credential="dummy",
    )

    with pytest.raises(BudgetRestrictionError):
        service.select_eligible_target([paid_target], policy)

    exhausted_target = ResolvedExecutionTarget(
        candidate=ProviderCandidate(
            slug="free-provider",
            status="available",
            is_enabled=True,
            adapter_validated=True,
            health=ProviderHealthSnapshot(
                provider_slug="free-provider", is_available=True, available_model_count=1
            ),
            pricing=ProviderPricingRule(provider="free-provider", model_id="free-model"),
            usage=UsageSnapshot(free_quota_exhausted=True),
        ),
        adapter_type="ollama",
        protocol="ollama_rest",
        base_url="http://localhost:11434",
        auth_required=False,
        credential=None,
    )

    with pytest.raises(QuotaExhaustedError):
        service.select_eligible_target([exhausted_target], policy)


def test_chat_completion_pipeline_with_stubbed_free_adapter() -> None:
    """Verify full normalized response lifecycle using an injected local adapter stub."""
    settings = Settings(_env_file=None, environment="test")

    class _InjectedGatewayService(GatewayService):
        async def resolve_targets(
            self, model_id: str, settings: Settings
        ) -> list[ResolvedExecutionTarget]:
            return [
                ResolvedExecutionTarget(
                    candidate=ProviderCandidate(
                        slug="ollama",
                        status="available",
                        is_enabled=True,
                        adapter_validated=True,
                        health=ProviderHealthSnapshot(
                            provider_slug="ollama",
                            is_available=True,
                            available_model_count=1,
                        ),
                        pricing=ProviderPricingRule(
                            provider="ollama", model_id=model_id
                        ),
                        usage=UsageSnapshot(),
                    ),
                    adapter_type="ollama",
                    protocol="ollama_rest",
                    base_url="http://localhost:11434",
                    auth_required=False,
                    credential=None,
                )
            ]

    gateway = _InjectedGatewayService(adapter_factory=lambda _t, _s: _SuccessAdapter())
    chat_svc = ChatCompletionService(gateway_service=gateway)

    app = create_app(settings)
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_chat_service] = lambda: chat_svc

    with TestClient(app) as test_client:
        resp = test_client.post(
            "/v1/chat/completions",
            headers={"X-Request-ID": "req-norm-1", "X-Correlation-ID": "corr-norm-1"},
            json={
                "model": "llama3.2:3b",
                "messages": [{"role": "user", "content": "Explain routing"}],
            },
        )
        assert resp.status_code == 200
        assert resp.headers["X-Request-ID"] == "req-norm-1"
        assert resp.headers["X-Correlation-ID"] == "corr-norm-1"
        data = resp.json()
        assert data["object"] == "chat.completion"
        assert data["provider"] == "ollama"
        assert data["model"] == "llama3.2:3b"
        assert data["choices"][0]["message"]["content"] == "Normalized response from local adapter"
        assert data["usage"]["total_tokens"] == 20
        assert data["usage"]["estimated_cost_usd"] == 0.0
        assert data["request_id"] == "req-norm-1"
        assert data["correlation_id"] == "corr-norm-1"


def test_log_redaction_masks_tokens_and_db_passwords() -> None:
    """Verify sensitive bearer tokens, API keys, and DB credentials are redacted."""
    raw = "Authorization: Bearer gsk_secret_token_12345 url=postgresql+asyncpg://user:supersecret@localhost/db"
    redacted = redact_sensitive_text(raw)
    assert "gsk_secret_token_12345" not in redacted
    assert "supersecret" not in redacted


def test_openapi_schema_documents_unified_gateway_endpoints(client: TestClient) -> None:
    """Verify OpenAPI schema includes /v1/chat/completions, /health, and error models."""
    resp = client.get("/openapi.json")
    assert resp.status_code == 200
    schema = resp.json()
    paths = schema["paths"]
    assert "/health" in paths
    assert "/v1/chat/completions" in paths
    assert "/admin/providers" in paths

    chat_post = paths["/v1/chat/completions"]["post"]
    assert "503" in chat_post["responses"]
    assert "400" in chat_post["responses"]
    assert "422" in chat_post["responses"]
    assert "ChatCompletionRequestSchema" in schema["components"]["schemas"]
    assert "GatewayErrorResponseSchema" in schema["components"]["schemas"]
