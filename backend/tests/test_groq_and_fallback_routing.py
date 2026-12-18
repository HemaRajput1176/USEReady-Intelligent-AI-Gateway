"""Unit, mocked integration, and opt-in local fallback tests for Groq Free Plan and cross-provider routing."""

from datetime import datetime, timedelta, timezone
import json
import os

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import Settings
from app.core.exceptions import (
    BudgetRestrictionError,
    ProviderConfigurationError,
    ProviderUnavailableError,
    QuotaExhaustedError,
    RateLimitExhaustedError,
)
from app.db import session as db_session_module
from app.db.base import Base
from app.models.observability import GatewayRequest, ProviderAttempt
from app.models.registry import ModelRecord, ProviderRecord, QuotaStateRecord
from app.providers.adapters import OpenAICompatibleFreeAdapter
from app.providers.execution import (
    BaseExecutionAdapter,
    NormalizedCompletionResult,
    OllamaExecutionAdapter,
    OpenAICompatibleExecutionAdapter,
    ProviderExecutionRequest,
    ProviderExecutor,
    ProviderMessageInput,
    parse_rate_limit_headers,
    parse_reset_duration_seconds,
)
from app.repositories.registry_repository import RegistryRepository
from app.routing.eligibility import NoEligibleFreeProviderError
from app.schemas.chat import ChatCompletionRequestSchema
from app.services.gateway_service import GatewayService, ResolvedExecutionTarget


async def _setup_sqlite_session_factory(monkeypatch):  # type: ignore[no-untyped-def]
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    monkeypatch.setattr(db_session_module, "_engine", engine)
    monkeypatch.setattr(db_session_module, "_session_factory", factory)
    return engine, factory


def _sample_messages() -> tuple[ProviderMessageInput, ...]:
    return (ProviderMessageInput(role="user", content="Reply with OK."),)


def test_parse_reset_duration_and_rate_limit_headers() -> None:
    """Verify Groq-style duration strings and x-ratelimit-* header extraction."""
    assert parse_reset_duration_seconds("2m59.56s") == 179.56
    assert parse_reset_duration_seconds("7.66s") == 7.66
    assert parse_reset_duration_seconds("450ms") == 0.45
    assert parse_reset_duration_seconds("15") == 15.0
    assert parse_reset_duration_seconds("") is None

    headers = httpx.Headers(
        {
            "x-ratelimit-limit-requests": "1000",
            "x-ratelimit-remaining-requests": "0",
            "x-ratelimit-reset-requests": "2m59.56s",
            "x-ratelimit-limit-tokens": "8000",
            "x-ratelimit-remaining-tokens": "7200",
            "x-ratelimit-reset-tokens": "7.66s",
            "retry-after": "180",
        }
    )
    parsed = parse_rate_limit_headers(headers)
    assert parsed is not None
    assert parsed.limit_requests == 1000
    assert parsed.remaining_requests == 0
    assert parsed.reset_requests_seconds == 179.56
    assert parsed.limit_tokens == 8000
    assert parsed.remaining_tokens == 7200
    assert parsed.reset_tokens_seconds == 7.66
    assert parsed.retry_after_seconds == 180
    assert parse_rate_limit_headers(httpx.Headers({})) is None


async def test_groq_allowlist_blocks_unverified_model_and_discovery_marks_unavailable(
    monkeypatch,
) -> None:
    """Reject execution on non-allowlisted Groq models and mark unverified models unavailable in discovery."""
    adapter = OpenAICompatibleExecutionAdapter(
        provider_slug="groq",
        base_url="https://api.groq.com/openai/v1",
        api_key="test-key-not-sent",
        allowed_free_models=("openai/gpt-oss-20b", "qwen/qwen3.8-27b"),
        verified_free_tier=True,
    )
    req = ProviderExecutionRequest(
        provider_slug="groq",
        model_id="unverified-paid-model",
        messages=_sample_messages(),
        temperature=0.2,
        max_tokens=32,
        timeout_seconds=5.0,
        request_id="req-unit-1",
    )
    with pytest.raises(BudgetRestrictionError):
        await ProviderExecutor.execute(adapter, req)

    class _FakeResp:
        status_code = 200

        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict[str, object]:
            return {
                "data": [
                    {"id": "openai/gpt-oss-20b", "context_window": 131072, "active": True},
                    {"id": "some-other-tier-model", "context_window": 32768, "active": True},
                ]
            }

    class _FakeClient:
        def __init__(self, *args, **kwargs) -> None:  # type: ignore[no-untyped-def]
            pass

        async def __aenter__(self):  # type: ignore[no-untyped-def]
            return self

        async def __aexit__(self, *args) -> None:  # type: ignore[no-untyped-def]
            return None

        async def get(self, *args, **kwargs) -> _FakeResp:  # type: ignore[no-untyped-def]
            return _FakeResp()

    monkeypatch.setattr(httpx, "AsyncClient", _FakeClient)
    disc_adapter = OpenAICompatibleFreeAdapter(
        name="groq",
        display_name="Groq",
        base_url="https://api.groq.com/openai/v1",
        api_key="test-key-not-sent",
        allowed_models=("openai/gpt-oss-20b",),
    )
    models = await disc_adapter.discover_catalog()
    by_id = {m.model_id: m for m in models}
    assert by_id["openai/gpt-oss-20b"].available is True
    assert by_id["some-other-tier-model"].available is False


async def test_groq_http_errors_retry_and_malformed_json_mapping(monkeypatch) -> None:
    """Verify mocked 401/403/429/5xx retry/malformed-JSON handling without any live calls."""
    call_count = 0

    class _SequenceClient:
        responses: list[httpx.Response] = []

        def __init__(self, *args, **kwargs) -> None:  # type: ignore[no-untyped-def]
            pass

        async def __aenter__(self):  # type: ignore[no-untyped-def]
            return self

        async def __aexit__(self, *args) -> None:  # type: ignore[no-untyped-def]
            return None

        async def post(self, url: str, **kwargs) -> httpx.Response:  # type: ignore[no-untyped-def]
            nonlocal call_count
            call_count += 1
            resp = self.responses.pop(0)
            resp._request = httpx.Request("POST", url)
            return resp

    monkeypatch.setattr(httpx, "AsyncClient", _SequenceClient)

    adapter = OpenAICompatibleExecutionAdapter(
        provider_slug="groq",
        base_url="https://api.groq.com/openai/v1",
        api_key="test-groq-mock-secret",
        allowed_free_models=("openai/gpt-oss-20b",),
        verified_free_tier=True,
    )
    req = ProviderExecutionRequest(
        provider_slug="groq",
        model_id="openai/gpt-oss-20b",
        messages=_sample_messages(),
        temperature=0.1,
        max_tokens=16,
        timeout_seconds=5.0,
        request_id="req-unit-2",
    )

    # 401 -> ProviderConfigurationError (never leaks key)
    _SequenceClient.responses = [httpx.Response(401, json={"error": {"message": "bad key"}})]
    with pytest.raises(ProviderConfigurationError):
        await ProviderExecutor.execute(adapter, req, max_retries=1)

    # 403 -> ProviderConfigurationError (upstream rejected credentials/permissions)
    _SequenceClient.responses = [httpx.Response(403, json={"error": {"message": "forbidden"}})]
    with pytest.raises(ProviderConfigurationError):
        await ProviderExecutor.execute(adapter, req, max_retries=1)

    # 429 with remaining-requests=0 -> QuotaExhaustedError with Retry-After
    _SequenceClient.responses = [
        httpx.Response(
            429,
            headers={
                "retry-after": "120",
                "x-ratelimit-remaining-requests": "0",
                "x-ratelimit-reset-requests": "2m0s",
            },
            json={"error": {"message": "RPD exhausted"}},
        )
    ]
    with pytest.raises(QuotaExhaustedError) as q_exc:
        await ProviderExecutor.execute(adapter, req, max_retries=1)
    assert q_exc.value.retry_after_seconds == 120

    # 429 transient without exhausted daily requests -> RateLimitExhaustedError (no retry)
    _SequenceClient.responses = [
        httpx.Response(
            429,
            headers={"retry-after": "5", "x-ratelimit-remaining-requests": "900"},
            json={"error": {"message": "TPM limit"}},
        )
    ]
    with pytest.raises(RateLimitExhaustedError) as rl_exc:
        await ProviderExecutor.execute(adapter, req, max_retries=1)
    assert rl_exc.value.retry_after_seconds == 5

    # Malformed payload -> ProviderUnavailableError
    _SequenceClient.responses = [httpx.Response(200, json={"unexpected": "shape"})]
    with pytest.raises(ProviderUnavailableError):
        await ProviderExecutor.execute(adapter, req, max_retries=0)

    # 503 transient failure -> retries once -> 200 OK with $0.0 verified free cost & parsed rate headers
    call_count = 0
    _SequenceClient.responses = [
        httpx.Response(503, json={"error": {"message": "temporarily busy"}}),
        httpx.Response(
            200,
            headers={
                "x-request-id": "groq-req-123",
                "x-ratelimit-limit-requests": "1000",
                "x-ratelimit-remaining-requests": "999",
            },
            json={
                "id": "chatcmpl-groq-1",
                "choices": [{"message": {"content": "OK"}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 9, "completion_tokens": 1, "total_tokens": 10},
            },
        ),
    ]
    res = await ProviderExecutor.execute(adapter, req, max_retries=1)
    assert call_count == 2
    assert res.provider == "groq"
    assert res.content == "OK"
    assert res.usage_reported is True
    assert res.total_tokens == 10
    assert res.actual_cost_usd == 0.0
    assert res.provider_request_id == "chatcmpl-groq-1"
    assert res.rate_limits is not None
    assert res.rate_limits.remaining_requests == 999


async def test_gemini_disabled_and_paid_fallback_blocked(monkeypatch) -> None:
    """Ensure Gemini stays disabled by default and fallback never selects paid providers."""
    default_settings = Settings(_env_file=None)
    assert default_settings.gemini_enabled is False
    assert default_settings.groq_enabled is False
    assert default_settings.zero_paid_api_policy is True
    assert default_settings.allow_paid_providers is False
    assert default_settings.max_monthly_spend_usd == 0.0

    engine, factory = await _setup_sqlite_session_factory(monkeypatch)
    try:
        async with factory() as session:
            async with session.begin():
                gemini = ProviderRecord(
                    slug="gemini",
                    display_name="Google Gemini",
                    provider_type="hosted",
                    adapter_type="gemini_free",
                    protocol="gemini_rest",
                    base_url="https://generativelanguage.googleapis.com/v1beta",
                    auth_required=True,
                    credential_env_var="GEMINI_API_KEY",
                    free_tier_eligible=True,
                    requires_billing=False,
                    status="configured",
                    is_enabled=False,
                    adapter_validated=True,
                )
                paid = ProviderRecord(
                    slug="paid-backup",
                    display_name="Paid Backup",
                    provider_type="hosted",
                    adapter_type="openai_compatible",
                    protocol="openai_chat",
                    base_url="https://paid.example.invalid/v1",
                    auth_required=True,
                    free_tier_eligible=False,
                    requires_billing=True,
                    pricing_input_per_1m_usd=1.0,
                    pricing_output_per_1m_usd=2.0,
                    status="available",
                    is_enabled=True,
                    adapter_validated=True,
                )
                session.add_all([gemini, paid])
                await session.flush()
                session.add_all(
                    [
                        ModelRecord(
                            provider_id=gemini.id,
                            model_id="gemini-2.5-flash",
                            is_available=True,
                            verification_status="available",
                        ),
                        ModelRecord(
                            provider_id=paid.id,
                            model_id="qwen2.5:0.5b",
                            is_available=True,
                            verification_status="available",
                        ),
                    ]
                )

        monkeypatch.setenv("GEMINI_API_KEY", "dummy-never-used")
        gateway = GatewayService()
        settings = Settings(
            _env_file=None,
            environment="test",
            database_url="sqlite+aiosqlite:///:memory:",
            gemini_enabled=False,
            fallback_enabled=True,
            default_fallback_model="qwen2.5:0.5b",
        )
        policy = gateway.enforce_system_budget_policy(settings)

        # Explicitly asking for disabled gemini or falling back onto paid provider must fail cleanly
        gemini_targets = await gateway.resolve_targets(
            "gemini-2.5-flash", settings, explicit_provider="gemini"
        )
        with pytest.raises(NoEligibleFreeProviderError):
            gateway.select_eligible_targets(gemini_targets, policy)

        # Fallback route that only resolves to a paid provider must raise BudgetRestrictionError
        fb_targets = await gateway.resolve_targets("gemini-2.5-flash", settings)
        with pytest.raises(BudgetRestrictionError):
            gateway.select_eligible_targets(fb_targets, policy)
    finally:
        await engine.dispose()
        monkeypatch.setattr(db_session_module, "_engine", None)
        monkeypatch.setattr(db_session_module, "_session_factory", None)


async def test_mocked_groq_to_second_free_provider_and_ollama_fallback_with_quota_persistence(
    monkeypatch,
) -> None:
    """Verify explicit provider pinning, Groq->free fallback, Groq->Ollama fallback, and QuotaStateRecord persistence."""
    # Schema validation accepts optional provider slug and forbids unknown extra fields
    schema_obj = ChatCompletionRequestSchema(
        model="openai/gpt-oss-20b",
        messages=[{"role": "user", "content": "Hi"}],
        provider="groq",
    )
    assert schema_obj.provider == "groq"

    engine, factory = await _setup_sqlite_session_factory(monkeypatch)
    try:
        async with factory() as session:
            async with session.begin():
                repo = RegistryRepository(session)
                groq_rec = await repo.ensure_provider_standby(
                    slug="groq",
                    display_name="Groq",
                    provider_type="hosted",
                    adapter_type="openai_compatible",
                    protocol="openai_chat",
                    base_url="https://api.groq.com/openai/v1",
                    auth_required=True,
                    credential_env_var="GROQ_API_KEY",
                    free_tier_eligible=True,
                    requires_billing=False,
                    verified_quota_info="Free Plan: 30 RPM, 8K TPM, 1K RPD",
                    rpm_limit=30,
                    tpm_limit=8000,
                    daily_request_limit=1000,
                    discovery_source_type="api",
                    discovery_url="https://api.groq.com/openai/v1/models",
                    default_models=["openai/gpt-oss-20b", "qwen/qwen3.8-27b"],
                    is_enabled=True,
                    status="available",
                )
                # Mark Groq test models available in test DB
                for m in await repo.get_models_for_provider(groq_rec.id):
                    m.is_available = True
                    m.verification_status = "available"

                alt_free = ProviderRecord(
                    slug="alt-free",
                    display_name="Alt Free Hosted",
                    provider_type="hosted",
                    adapter_type="openai_compatible",
                    protocol="openai_chat",
                    base_url="https://altfree.invalid/v1",
                    auth_required=False,
                    free_tier_eligible=True,
                    requires_billing=False,
                    status="available",
                    is_enabled=True,
                    adapter_validated=True,
                )
                ollama = ProviderRecord(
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
                session.add_all([alt_free, ollama])
                await session.flush()
                session.add_all(
                    [
                        ModelRecord(
                            provider_id=alt_free.id,
                            model_id="alt/free-chat",
                            is_available=True,
                            verification_status="available",
                        ),
                        ModelRecord(
                            provider_id=ollama.id,
                            model_id="qwen2.5:0.5b",
                            is_available=True,
                            verification_status="available",
                        ),
                    ]
                )

        monkeypatch.setenv("GROQ_API_KEY", "test-mock-groq-key")

        def _make_mock_adapter(
            *,
            groq_exc: Exception | None = None,
            alt_exc: Exception | None = None,
            ollama_content: str = "Local fallback OK",
        ):
            def _factory(
                target: ResolvedExecutionTarget, _settings: Settings
            ) -> BaseExecutionAdapter:
                slug = target.candidate.slug

                class _FakeExecAdapter(BaseExecutionAdapter):
                    provider_slug = slug
                    supports_streaming = True

                    async def execute_chat(
                        self, request: ProviderExecutionRequest
                    ) -> NormalizedCompletionResult:
                        if slug == "groq" and groq_exc is not None:
                            raise groq_exc
                        if slug == "alt-free":
                            if alt_exc is not None:
                                raise alt_exc
                            return NormalizedCompletionResult(
                                provider="alt-free",
                                model=request.model_id,
                                content="Second free hosted OK",
                                finish_reason="stop",
                                prompt_tokens=10,
                                completion_tokens=4,
                                total_tokens=14,
                                latency_ms=11.0,
                                usage_reported=True,
                                actual_cost_usd=0.0,
                            )
                        return NormalizedCompletionResult(
                            provider="ollama",
                            model=request.model_id,
                            content=ollama_content,
                            finish_reason="stop",
                            prompt_tokens=12,
                            completion_tokens=3,
                            total_tokens=15,
                            latency_ms=25.0,
                            usage_reported=True,
                            actual_cost_usd=0.0,
                        )

                return _FakeExecAdapter()

            return _factory

        settings = Settings(
            _env_file=None,
            environment="test",
            database_url="sqlite+aiosqlite:///:memory:",
            rate_limit_enabled=False,
            circuit_breaker_enabled=False,
            provider_transient_retries=0,
            fallback_enabled=True,
            default_fallback_model="qwen2.5:0.5b",
            fallback_routes={"openai/gpt-oss-20b": ["alt/free-chat", "qwen2.5:0.5b"]},
        )

        # 1) Explicit provider='groq' disables fallback even when Groq fails
        gw_pinned = GatewayService(
            adapter_factory=_make_mock_adapter(
                groq_exc=ProviderUnavailableError("Mock Groq 503", upstream_status_code=503)
            )
        )
        with pytest.raises(ProviderUnavailableError):
            await gw_pinned.execute_chat_completion(
                model="openai/gpt-oss-20b",
                messages=_sample_messages(),
                temperature=0.1,
                max_tokens=16,
                settings=settings,
                subject="test",
                explicit_provider="groq",
            )

        # 2) Groq -> second free hosted provider fallback
        gw_second_free = GatewayService(
            adapter_factory=_make_mock_adapter(
                groq_exc=RateLimitExhaustedError("Mock Groq RPM limit", retry_after_seconds=5)
            )
        )
        res_second = await gw_second_free.execute_chat_completion(
            model="openai/gpt-oss-20b",
            messages=_sample_messages(),
            temperature=0.1,
            max_tokens=16,
            settings=settings,
            subject="test",
        )
        assert res_second.provider == "alt-free"
        assert res_second.model == "alt/free-chat"
        assert res_second.actual_cost_usd == 0.0

        # 3) Groq (quota exhausted 429) & alt-free (503) -> Ollama qwen2.5:0.5b fallback
        gw_ollama_fb = GatewayService(
            adapter_factory=_make_mock_adapter(
                groq_exc=QuotaExhaustedError(
                    "Mock Groq daily quota exhausted",
                    upstream_status_code=429,
                    retry_after_seconds=60,
                ),
                alt_exc=ProviderUnavailableError("Alt free down", upstream_status_code=503),
            )
        )
        res_ollama = await gw_ollama_fb.execute_chat_completion(
            model="openai/gpt-oss-20b",
            messages=_sample_messages(),
            temperature=0.1,
            max_tokens=16,
            settings=settings,
            subject="test",
        )
        assert res_ollama.provider == "ollama"
        assert res_ollama.model == "qwen2.5:0.5b"
        assert res_ollama.content == "Local fallback OK"
        assert res_ollama.actual_cost_usd == 0.0

        # Check persisted GatewayRequest, ProviderAttempts, and QuotaStateRecord
        async with factory() as session:
            reqs = list(
                (
                    await session.execute(
                        select(GatewayRequest).order_by(GatewayRequest.requested_at.asc())
                    )
                )
                .scalars()
                .all()
            )
            assert reqs[-1].selected_provider == "ollama"
            assert reqs[-1].fallback_triggered is True
            assert reqs[-1].fallback_from_provider == "groq"
            assert reqs[-1].actual_cost_usd == 0.0

            attempts = list(
                (
                    await session.execute(
                        select(ProviderAttempt)
                        .where(ProviderAttempt.gateway_request_id == reqs[-1].id)
                        .order_by(ProviderAttempt.attempt_sequence.asc())
                    )
                )
                .scalars()
                .all()
            )
            assert [(a.provider_slug, a.model_id, a.succeeded) for a in attempts] == [
                ("groq", "openai/gpt-oss-20b", False),
                ("alt-free", "alt/free-chat", False),
                ("ollama", "qwen2.5:0.5b", True),
            ]

            q_groq = (
                await session.execute(
                    select(QuotaStateRecord).join(ProviderRecord).where(ProviderRecord.slug == "groq")
                )
            ).scalar_one()
            assert q_groq.free_quota_exhausted is True
            assert q_groq.quota_reset_at is not None

            q_ollama = (
                await session.execute(
                    select(QuotaStateRecord).join(ProviderRecord).where(ProviderRecord.slug == "ollama")
                )
            ).scalar_one()
            assert q_ollama.requests_today == 1
            assert q_ollama.prompt_tokens_total == 12
            assert q_ollama.completion_tokens_total == 3
            assert q_ollama.estimated_monthly_spend_usd == 0.0

        # 4) Subsequent request with exhausted Groq skips Groq automatically via BudgetGuard -> Ollama
        res_skipped = await gw_ollama_fb.execute_chat_completion(
            model="openai/gpt-oss-20b",
            messages=_sample_messages(),
            temperature=0.1,
            max_tokens=16,
            settings=settings,
            subject="test",
        )
        assert res_skipped.provider == "ollama"

        # 5) Simulate quota_reset_at expiry -> Groq becomes eligible again cleanly
        async with factory() as session:
            async with session.begin():
                q_groq = (
                    await session.execute(
                        select(QuotaStateRecord).join(ProviderRecord).where(ProviderRecord.slug == "groq")
                    )
                ).scalar_one()
                q_groq.quota_reset_at = datetime.now(timezone.utc) - timedelta(seconds=5)

        resolved_after_reset = await gw_ollama_fb.resolve_targets(
            "openai/gpt-oss-20b", settings
        )
        groq_target = next(t for t in resolved_after_reset if t.candidate.slug == "groq")
        assert groq_target.candidate.usage.free_quota_exhausted is False
    finally:
        await engine.dispose()
        monkeypatch.setattr(db_session_module, "_engine", None)
        monkeypatch.setattr(db_session_module, "_session_factory", None)


@pytest.mark.skipif(
    os.getenv("RUN_LIVE_OLLAMA_TESTS") != "1",
    reason="Opt-in local fallback test requires RUN_LIVE_OLLAMA_TESTS=1 with Ollama running",
)
async def test_mocked_groq_failure_falls_back_to_live_local_ollama(monkeypatch) -> None:
    """Mocked Groq failure genuinely falls back to live running Ollama qwen2.5:0.5b (never paid)."""
    engine, factory = await _setup_sqlite_session_factory(monkeypatch)
    ollama_url = os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434")
    try:
        async with factory() as session:
            async with session.begin():
                repo = RegistryRepository(session)
                groq_rec = await repo.ensure_provider_standby(
                    slug="groq",
                    display_name="Groq",
                    provider_type="hosted",
                    adapter_type="openai_compatible",
                    protocol="openai_chat",
                    base_url="https://api.groq.com/openai/v1",
                    auth_required=True,
                    credential_env_var="GROQ_API_KEY",
                    free_tier_eligible=True,
                    requires_billing=False,
                    verified_quota_info="Free Plan standby",
                    rpm_limit=30,
                    tpm_limit=8000,
                    daily_request_limit=1000,
                    discovery_source_type="api",
                    discovery_url="https://api.groq.com/openai/v1/models",
                    default_models=["openai/gpt-oss-20b"],
                    is_enabled=True,
                    status="available",
                )
                for m in await repo.get_models_for_provider(groq_rec.id):
                    m.is_available = True
                    m.verification_status = "available"

                ollama = ProviderRecord(
                    slug="ollama",
                    display_name="Ollama Local",
                    provider_type="local",
                    adapter_type="ollama",
                    protocol="ollama_rest",
                    base_url=ollama_url,
                    auth_required=False,
                    free_tier_eligible=True,
                    requires_billing=False,
                    status="available",
                    is_enabled=True,
                    adapter_validated=True,
                )
                session.add(ollama)
                await session.flush()
                session.add(
                    ModelRecord(
                        provider_id=ollama.id,
                        model_id="qwen2.5:0.5b",
                        is_available=True,
                        verification_status="available",
                    )
                )

        monkeypatch.setenv("GROQ_API_KEY", "test-mock-groq-key")

        def _groq_fail_real_ollama_factory(
            target: ResolvedExecutionTarget, settings: Settings
        ) -> BaseExecutionAdapter:
            if target.candidate.slug == "groq":
                class _MockGroq503(BaseExecutionAdapter):
                    provider_slug = "groq"

                    async def execute_chat(
                        self, request: ProviderExecutionRequest
                    ) -> NormalizedCompletionResult:
                        raise ProviderUnavailableError(
                            "Simulated Groq outage", upstream_status_code=503
                        )

                return _MockGroq503()
            return OllamaExecutionAdapter(
                base_url=target.base_url or ollama_url,
                timeout_seconds=settings.provider_execution_timeout_seconds,
            )

        gw = GatewayService(adapter_factory=_groq_fail_real_ollama_factory)
        settings = Settings(
            _env_file=None,
            environment="test",
            database_url="sqlite+aiosqlite:///:memory:",
            ollama_base_url=ollama_url,
            rate_limit_enabled=False,
            circuit_breaker_enabled=False,
            provider_transient_retries=0,
            fallback_enabled=True,
            default_fallback_model="qwen2.5:0.5b",
            provider_execution_timeout_seconds=60.0,
        )
        res = await gw.execute_chat_completion(
            model="openai/gpt-oss-20b",
            messages=(ProviderMessageInput(role="user", content="Reply with one word: hello"),),
            temperature=0.0,
            max_tokens=16,
            settings=settings,
            subject="live-fallback-test",
        )
        assert res.provider == "ollama"
        assert res.model == "qwen2.5:0.5b"
        assert res.content.strip() != ""
        assert res.actual_cost_usd == 0.0
    finally:
        await engine.dispose()
        monkeypatch.setattr(db_session_module, "_engine", None)
        monkeypatch.setattr(db_session_module, "_session_factory", None)
