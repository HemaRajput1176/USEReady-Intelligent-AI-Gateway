"""Comprehensive tests for request persistence, failover history, usage, and rollback."""

from datetime import datetime, timedelta, timezone
import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.api.v1.chat import get_chat_service
from app.core.config import Settings, get_settings
from app.core.security import hash_api_key
from app.db import session as db_session_module
from app.db.base import Base
from app.main import create_app
from app.models.observability import GatewayRequest, ProviderAttempt
from app.models.registry import ModelRecord, ProviderRecord
from app.providers.execution import (
    BaseExecutionAdapter,
    NormalizedCompletionResult,
    ProviderExecutionRequest,
)
from app.repositories.observability_repository import (
    AttemptInsertData,
    ObservabilityRepository,
)
from app.services.chat_service import ChatCompletionService
from app.services.gateway_service import GatewayService


async def _setup_sqlite_session_factory(monkeypatch):  # type: ignore[no-untyped-def]
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    factory = async_sessionmaker(
        bind=engine, class_=AsyncSession, expire_on_commit=False
    )
    monkeypatch.setattr(db_session_module, "_engine", engine)
    monkeypatch.setattr(db_session_module, "_session_factory", factory)
    return engine, factory


class _StubAdapter(BaseExecutionAdapter):
    def __init__(
        self,
        *,
        provider_slug: str,
        exc: Exception | None = None,
        usage_reported: bool = True,
        prompt_tokens: int | None = 15,
        completion_tokens: int | None = 10,
    ) -> None:
        self.provider_slug = provider_slug
        self._exc = exc
        self._usage_reported = usage_reported
        self._prompt_tokens = prompt_tokens
        self._completion_tokens = completion_tokens

    async def execute_chat(
        self, request: ProviderExecutionRequest
    ) -> NormalizedCompletionResult:
        if self._exc is not None:
            raise self._exc
        total = (
            (self._prompt_tokens or 0) + (self._completion_tokens or 0)
            if self._usage_reported
            else None
        )
        return NormalizedCompletionResult(
            provider=self.provider_slug,
            model=request.model_id,
            content=f"Reply from {self.provider_slug}",
            finish_reason="stop",
            prompt_tokens=self._prompt_tokens if self._usage_reported else None,
            completion_tokens=self._completion_tokens if self._usage_reported else None,
            total_tokens=total,
            latency_ms=12.5,
            usage_reported=self._usage_reported,
            actual_cost_usd=0.0 if self._usage_reported else None,
        )


async def _seed_two_free_providers(
    factory: async_sessionmaker[AsyncSession], model_id: str = "llama3.2:3b"
) -> None:
    async with factory() as session:
        async with session.begin():
            p1 = ProviderRecord(
                slug="alpha-free",
                display_name="Alpha Free",
                provider_type="hosted",
                adapter_type="openai_compatible",
                protocol="openai_chat",
                base_url="https://alpha.free.local/v1",
                auth_required=False,
                free_tier_eligible=True,
                requires_billing=False,
                status="available",
                is_enabled=True,
                adapter_validated=True,
            )
            p2 = ProviderRecord(
                slug="ollama",
                display_name="Ollama Local",
                provider_type="local",
                adapter_type="ollama",
                protocol="ollama_rest",
                base_url="http://localhost:11434",
                auth_required=False,
                free_tier_eligible=True,
                requires_billing=False,
                status="available",
                is_enabled=True,
                adapter_validated=True,
            )
            session.add_all([p1, p2])
            await session.flush()
            session.add_all(
                [
                    ModelRecord(
                        provider_id=p1.id,
                        model_id=model_id,
                        is_available=True,
                        is_deprecated=False,
                    ),
                    ModelRecord(
                        provider_id=p2.id,
                        model_id=model_id,
                        is_available=True,
                        is_deprecated=False,
                    ),
                ]
            )


async def test_successful_and_failover_persistence_and_observability_apis(
    monkeypatch,
) -> None:
    """Verify request persistence, multi-attempt failover, usage, filtering, and pagination."""
    engine, factory = await _setup_sqlite_session_factory(monkeypatch)
    await _seed_two_free_providers(factory, model_id="llama3.2:3b")

    key_hash = hash_api_key("gw_persist_key_123", pepper="p")
    settings = Settings(
        _env_file=None,
        environment="test",
        database_url="sqlite+aiosqlite:///:memory:",
        require_gateway_api_key=True,
        gateway_api_key_hashes=[key_hash],
        gateway_api_key_pepper="p",
    )

    def adapter_factory(target, _settings):  # type: ignore[no-untyped-def]
        if target.candidate.slug == "alpha-free":
            # Simulate upstream 429 with an embedded secret to test redaction
            req = httpx.Request("POST", "https://alpha.free.local/v1/chat/completions")
            resp = httpx.Response(429, request=req)
            return _StubAdapter(
                provider_slug="alpha-free",
                exc=httpx.HTTPStatusError(
                    "429 Bearer gsk_should_be_redacted_12345", request=req, response=resp
                ),
            )
        return _StubAdapter(provider_slug="ollama", usage_reported=True)

    gateway = GatewayService(adapter_factory=adapter_factory)
    chat_svc = ChatCompletionService(gateway_service=gateway)

    app = create_app(settings)
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_chat_service] = lambda: chat_svc

    # Prevent lifespan from overwriting our monkeypatched sqlite engine/factory
    monkeypatch.setattr(
        "app.main.init_db_engine", lambda _s: engine
    )
    monkeypatch.setattr(
        "app.main.dispose_db_engine", lambda: _noop_async()
    )

    with TestClient(app) as client:
        # 1. Auth enforcement on observability endpoints
        unauth = client.get("/v1/requests")
        assert unauth.status_code == 401

        auth_headers = {
            "Authorization": "Bearer gw_persist_key_123",
            "X-Request-ID": "req-failover-1",
            "X-Correlation-ID": "corr-failover-1",
        }

        # 2. Execute chat completion triggering genuine failover (alpha-free 429 -> ollama 200)
        chat_resp = client.post(
            "/v1/chat/completions",
            headers=auth_headers,
            json={
                "model": "llama3.2:3b",
                "messages": [{"role": "user", "content": "Hello"}],
            },
        )
        assert chat_resp.status_code == 200
        assert chat_resp.json()["provider"] == "ollama"

        # 3. Execute a second request that fails before provider selection (no matching model)
        fail_resp = client.post(
            "/v1/chat/completions",
            headers={
                "Authorization": "Bearer gw_persist_key_123",
                "X-Request-ID": "req-missing-model-2",
            },
            json={
                "model": "nonexistent-model",
                "messages": [{"role": "user", "content": "Hello"}],
            },
        )
        assert fail_resp.status_code == 503

        # 4. Inspect GET /v1/requests with filtering & pagination
        list_resp = client.get("/v1/requests?limit=1&offset=0", headers=auth_headers)
        assert list_resp.status_code == 200
        list_body = list_resp.json()
        assert list_body["database_connected"] is True
        assert list_body["total"] == 2
        assert len(list_body["items"]) == 1

        filtered_resp = client.get(
            "/v1/requests?provider=ollama&status=succeeded", headers=auth_headers
        )
        assert filtered_resp.status_code == 200
        filtered_items = filtered_resp.json()["items"]
        assert len(filtered_items) == 1
        item = filtered_items[0]
        assert item["request_id"] == "req-failover-1"
        assert item["api_key_id"] is not None
        assert item["api_key_id"].startswith("key_")
        assert "gw_persist_key_123" not in str(item)
        assert item["retry_count"] == 1
        assert item["fallback_triggered"] is True
        assert item["fallback_from_provider"] == "alpha-free"

        # 5. Inspect GET /v1/requests/{id} and /attempts
        detail_resp = client.get("/v1/requests/req-failover-1", headers=auth_headers)
        assert detail_resp.status_code == 200
        attempts = detail_resp.json()["item"]["attempts"]
        assert len(attempts) == 2
        assert attempts[0]["provider_slug"] == "alpha-free"
        assert attempts[0]["status"] == "rate_limited"
        assert attempts[0]["http_status_code"] == 429
        assert attempts[0]["succeeded"] is False
        assert attempts[1]["provider_slug"] == "ollama"
        assert attempts[1]["succeeded"] is True
        assert attempts[1]["fallback_triggered"] is True

        attempts_resp = client.get(
            "/v1/requests/req-failover-1/attempts", headers=auth_headers
        )
        assert attempts_resp.status_code == 200
        assert len(attempts_resp.json()["items"]) == 2

        # 6. Inspect GET /v1/failovers
        failover_resp = client.get("/v1/failovers", headers=auth_headers)
        assert failover_resp.status_code == 200
        assert failover_resp.json()["total"] == 2

        # 7. Inspect GET /v1/usage
        usage_resp = client.get("/v1/usage", headers=auth_headers)
        assert usage_resp.status_code == 200
        usage = usage_resp.json()["usage"]
        assert usage["total_requests"] == 2
        assert usage["successful_requests"] == 1
        assert usage["failed_requests"] == 1
        assert usage["requests_with_reported_usage"] == 1
        assert usage["requests_without_reported_usage"] == 1
        assert usage["total_input_tokens"] == 15
        assert usage["total_output_tokens"] == 10
        assert usage["total_tokens"] == 25
        assert usage["total_reported_cost_usd"] == 0.0
        assert len(usage["by_provider"]) == 2
        assert len(usage["daily"]) == 1
        assert len(usage["monthly"]) == 1

        # 8. Validation and 404 checks
        assert client.get("/v1/requests?limit=999", headers=auth_headers).status_code == 422
        assert (
            client.get(
                "/v1/requests?date_from=2026-12-13T10:00:00Z&date_to=2026-12-12T10:00:00Z",
                headers=auth_headers,
            ).status_code
            == 422
        )
        assert client.get("/v1/requests/does-not-exist", headers=auth_headers).status_code == 404

    await engine.dispose()


async def test_missing_usage_metadata_stays_null_in_usage_aggregation(
    monkeypatch,
) -> None:
    """Verify missing provider usage is reported as NULL/None rather than 0."""
    engine, factory = await _setup_sqlite_session_factory(monkeypatch)
    await _seed_two_free_providers(factory, model_id="llama3.2:3b")

    settings = Settings(
        _env_file=None,
        environment="test",
        database_url="sqlite+aiosqlite:///:memory:",
    )

    gateway = GatewayService(
        adapter_factory=lambda t, _s: _StubAdapter(
            provider_slug=t.candidate.slug, usage_reported=False
        )
    )
    chat_svc = ChatCompletionService(gateway_service=gateway)
    app = create_app(settings)
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_chat_service] = lambda: chat_svc
    monkeypatch.setattr("app.main.init_db_engine", lambda _s: engine)
    monkeypatch.setattr("app.main.dispose_db_engine", lambda: _noop_async())

    with TestClient(app) as client:
        resp = client.post(
            "/v1/chat/completions",
            json={
                "model": "llama3.2:3b",
                "messages": [{"role": "user", "content": "Hi"}],
            },
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["usage"]["usage_reported"] is False
        assert body["usage"]["prompt_tokens"] is None
        assert body["usage"]["total_tokens"] is None

        usage_resp = client.get("/v1/usage")
        assert usage_resp.status_code == 200
        usage = usage_resp.json()["usage"]
        assert usage["total_requests"] == 1
        assert usage["requests_with_reported_usage"] == 0
        assert usage["requests_without_reported_usage"] == 1
        assert usage["total_input_tokens"] is None
        assert usage["total_output_tokens"] is None
        assert usage["total_tokens"] is None

    await engine.dispose()


async def test_database_transaction_rollback_leaves_zero_records() -> None:
    """Verify rolling back a session transaction leaves no orphaned request or attempt rows."""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    now = datetime.now(timezone.utc)

    async with factory() as session:
        repo = ObservabilityRepository(session)
        await repo.create_request_with_attempts(
            request_id="req-rollback-1",
            correlation_id="corr-rollback-1",
            api_key_id=None,
            requested_model="llama3.2:3b",
            selected_provider="ollama",
            status="succeeded",
            http_status_code=200,
            requested_at=now,
            completed_at=now + timedelta(milliseconds=10),
            total_duration_ms=10.0,
            input_tokens=5,
            output_tokens=5,
            total_tokens=10,
            usage_reported=True,
            actual_cost_usd=0.0,
            error_category=None,
            sanitized_error_message=None,
            retry_count=0,
            fallback_triggered=False,
            fallback_from_provider=None,
            is_streaming=False,
            attempts=[
                AttemptInsertData(
                    provider_id=None,
                    provider_slug="ollama",
                    model_id="llama3.2:3b",
                    attempt_sequence=1,
                    attempted_at=now,
                    completed_at=now,
                    duration_ms=10.0,
                    status="succeeded",
                    http_status_code=200,
                    failure_category=None,
                    sanitized_failure_reason=None,
                    fallback_triggered=False,
                    succeeded=True,
                )
            ],
        )
        await session.rollback()

    async with factory() as verify_session:
        req_count = len((await verify_session.execute(select(GatewayRequest))).scalars().all())
        att_count = len((await verify_session.execute(select(ProviderAttempt))).scalars().all())
        assert req_count == 0
        assert att_count == 0

    await engine.dispose()


def test_observability_endpoints_report_unconnected_db_honestly(
    client: TestClient,
) -> None:
    """Verify /v1/requests, /v1/failovers, /v1/usage report unavailable when DB absent."""
    req_resp = client.get("/v1/requests")
    assert req_resp.status_code == 200
    assert req_resp.json()["database_connected"] is False
    assert req_resp.json()["items"] == []

    fail_resp = client.get("/v1/failovers")
    assert fail_resp.status_code == 200
    assert fail_resp.json()["database_connected"] is False

    usage_resp = client.get("/v1/usage")
    assert usage_resp.status_code == 200
    assert usage_resp.json()["database_connected"] is False
    assert usage_resp.json()["usage"]["total_tokens"] is None

    assert client.get("/v1/requests/any-id").status_code == 503


async def _noop_async() -> None:
    return None
