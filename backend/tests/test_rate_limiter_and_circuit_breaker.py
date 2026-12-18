"""Unit and API tests for distributed rate limiter, circuit breaker, auth, and fallback."""

import asyncio
import math
import time

from fastapi.testclient import TestClient
import httpx
import pytest
from redis.exceptions import ConnectionError as RedisConnectionError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.api.v1.chat import get_chat_service
from app.core.config import Settings, get_settings
from app.core.exceptions import (
    AuthenticationError,
    BudgetRestrictionError,
    DependencyUnavailableError,
    ProviderTimeoutError,
    RateLimitExhaustedError,
)
from app.core.security import hash_api_key
from app.db import session as db_session_module
from app.db.base import Base
from app.models.audit import AdminAuditLog
from app.models.registry import ModelRecord, ProviderRecord
from app.main import create_app
from app.providers.execution import (
    BaseExecutionAdapter,
    NormalizedCompletionResult,
    ProviderExecutionRequest,
)
from app.reliability.base import CircuitState
from app.reliability.circuit_breaker import (
    RedisCircuitBreaker,
    is_circuit_tripping_error,
)
from app.reliability.rate_limiter import (
    DistributedRateLimiter,
    RateLimitScopeSpec,
    _RECONCILE_LUA,
    _RELEASE_LUA,
    _RESERVE_LUA,
)
from app.services.chat_service import ChatCompletionService
from app.services.gateway_service import GatewayService


class _FakeAsyncRedis:
    """Concurrency-safe in-memory test double mimicking exact Redis Lua contracts."""

    def __init__(self) -> None:
        self._lock = asyncio.Lock()
        self._kv: dict[str, str] = {}
        self._hashes: dict[str, dict[str, str]] = {}

    async def ping(self) -> bool:
        return True

    async def mget(self, *keys: str) -> list[str | None]:
        async with self._lock:
            return [self._kv.get(k) for k in keys]

    async def hgetall(self, key: str) -> dict[str, str]:
        async with self._lock:
            return dict(self._hashes.get(key, {}))

    async def hset(self, key: str, mapping: dict[str, str]) -> int:
        async with self._lock:
            bucket = self._hashes.setdefault(key, {})
            bucket.update({k: str(v) for k, v in mapping.items()})
            return len(mapping)

    async def eval(self, script: str, numkeys: int, *args: str):  # type: ignore[no-untyped-def]
        keys = args[:numkeys]
        argv = args[numkeys:]

        async with self._lock:
            if script == _RESERVE_LUA:
                rpm_key, tpm_key = keys
                rpm_limit = int(argv[0])
                tpm_limit = int(argv[1])
                est_tokens = int(argv[2])
                ttl = int(argv[3])
                cur_rpm = int(self._kv.get(rpm_key, "0"))
                cur_tpm = int(self._kv.get(tpm_key, "0"))
                if rpm_limit > 0 and (cur_rpm + 1) > rpm_limit:
                    return [0, "rpm", cur_rpm, cur_tpm, ttl]
                if tpm_limit > 0 and est_tokens > 0 and (cur_tpm + est_tokens) > tpm_limit:
                    return [0, "tpm", cur_rpm, cur_tpm, ttl]
                new_rpm = cur_rpm + 1
                self._kv[rpm_key] = str(new_rpm)
                new_tpm = cur_tpm
                if est_tokens > 0:
                    new_tpm = cur_tpm + est_tokens
                    self._kv[tpm_key] = str(new_tpm)
                return [1, "ok", new_rpm, new_tpm, ttl]

            if script == _RELEASE_LUA:
                rpm_key, tpm_key = keys
                rpm_dec = int(argv[0])
                tpm_dec = int(argv[1])
                if rpm_dec > 0:
                    nxt = max(0, int(self._kv.get(rpm_key, "0")) - rpm_dec)
                    if nxt == 0:
                        self._kv.pop(rpm_key, None)
                    else:
                        self._kv[rpm_key] = str(nxt)
                if tpm_dec > 0:
                    nxt = max(0, int(self._kv.get(tpm_key, "0")) - tpm_dec)
                    if nxt == 0:
                        self._kv.pop(tpm_key, None)
                    else:
                        self._kv[tpm_key] = str(nxt)
                return 1

            if script == _RECONCILE_LUA:
                tpm_key = keys[0]
                delta = int(argv[0])
                cur = int(self._kv.get(tpm_key, "0"))
                nxt = max(0, cur + delta)
                if nxt == 0:
                    self._kv.pop(tpm_key, None)
                else:
                    self._kv[tpm_key] = str(nxt)
                return nxt

            # Circuit breaker scripts
            cb_key = keys[0]
            h = self._hashes.setdefault(cb_key, {})

            if "math.ceil(recovery_at - now)" in script:
                now = float(argv[0])
                max_probes = int(argv[1])
                state = h.get("state", "closed")
                if state == "closed":
                    return [1, "closed", 0, 0]
                if state == "open":
                    recovery_at = float(h.get("recovery_at", "0"))
                    if now < recovery_at:
                        return [0, "open", math.ceil(recovery_at - now), 0]
                    h["state"] = "half_open"
                    h["half_open_in_flight"] = "1"
                    h["success_count"] = "0"
                    return [1, "half_open", 0, 1]
                if state == "half_open":
                    in_flight = int(h.get("half_open_in_flight", "0"))
                    if in_flight < max_probes:
                        h["half_open_in_flight"] = str(in_flight + 1)
                        return [1, "half_open", 0, 1]
                    return [0, "half_open", 1, 0]
                return [1, "closed", 0, 0]

            if "success_threshold" in script:
                now_iso = argv[0]
                threshold = int(argv[1])
                state = h.get("state", "closed")
                h["last_success_at"] = now_iso
                if state == "half_open":
                    in_flight = max(0, int(h.get("half_open_in_flight", "0")) - 1)
                    h["half_open_in_flight"] = str(in_flight)
                    succ = int(h.get("success_count", "0")) + 1
                    h["success_count"] = str(succ)
                    if succ >= threshold:
                        h["state"] = "closed"
                        h["failure_count"] = "0"
                        h["success_count"] = "0"
                        h["half_open_in_flight"] = "0"
                        h["recovery_at"] = "0"
                        return "closed"
                    return "half_open"
                h["state"] = "closed"
                h["failure_count"] = "0"
                return "closed"

            if "failure_threshold" in script:
                now = float(argv[0])
                now_iso = argv[1]
                failure_threshold = int(argv[2])
                recovery_timeout = float(argv[3])
                reason = argv[4]
                state = h.get("state", "closed")
                h["last_failure_at"] = now_iso
                h["last_failure_reason"] = reason
                if state == "half_open":
                    h["state"] = "open"
                    h["half_open_in_flight"] = "0"
                    h["success_count"] = "0"
                    h["opened_at"] = now_iso
                    h["recovery_at"] = str(now + recovery_timeout)
                    h["failure_count"] = str(int(h.get("failure_count", "0")) + 1)
                    return "open"
                failures = int(h.get("failure_count", "0")) + 1
                h["failure_count"] = str(failures)
                if state == "open" or failures >= failure_threshold:
                    h["state"] = "open"
                    h["opened_at"] = now_iso
                    h["recovery_at"] = str(now + recovery_timeout)
                    return "open"
                h["state"] = "closed"
                return "closed"

            raise AssertionError("Unknown Lua script")


async def test_rpm_tpm_enforcement_per_key_isolation_and_reconciliation() -> None:
    """Verify RPM/TPM enforcement, per-key isolation, rollback on denial, and token reconciliation."""
    fake_redis = _FakeAsyncRedis()
    limiter = DistributedRateLimiter(client=fake_redis)  # type: ignore[arg-type]
    settings = Settings(_env_file=None, rate_limit_window_seconds=60)

    # 1. Per-key isolation + RPM limit
    for _ in range(2):
        await limiter.check_and_reserve(
            settings=settings,
            scopes=[
                RateLimitScopeSpec("global", rpm_limit=10, tpm_limit=1000),
                RateLimitScopeSpec("key:key_a", rpm_limit=2, tpm_limit=1000),
            ],
            estimated_tokens=50,
            estimate_source="prompt_plus_max_tokens",
            now_ts=1200.0,
        )

    with pytest.raises(RateLimitExhaustedError) as exc_info:
        await limiter.check_and_reserve(
            settings=settings,
            scopes=[
                RateLimitScopeSpec("global", rpm_limit=10, tpm_limit=1000),
                RateLimitScopeSpec("key:key_a", rpm_limit=2, tpm_limit=1000),
            ],
            estimated_tokens=50,
            estimate_source="prompt_plus_max_tokens",
            now_ts=1205.0,
        )
    assert exc_info.value.retry_after_seconds == 55

    # Global should still only have 2 (3rd rolled back when key_a rejected)
    global_snap = await limiter.get_scope_usage(
        settings=settings,
        spec=RateLimitScopeSpec("global", rpm_limit=10, tpm_limit=1000),
        now_ts=1205.0,
    )
    assert global_snap is not None
    assert global_snap.rpm_used == 2
    assert global_snap.tpm_used == 100

    # Key B remains completely isolated and unblocked
    res_b = await limiter.check_and_reserve(
        settings=settings,
        scopes=[RateLimitScopeSpec("key:key_b", rpm_limit=2, tpm_limit=60)],
        estimated_tokens=40,
        estimate_source="prompt_plus_max_tokens",
        now_ts=1205.0,
    )
    assert res_b.enforced is True

    # 2. TPM limit enforcement on Key B (40 + 30 > 60)
    with pytest.raises(RateLimitExhaustedError):
        await limiter.check_and_reserve(
            settings=settings,
            scopes=[RateLimitScopeSpec("key:key_b", rpm_limit=10, tpm_limit=60)],
            estimated_tokens=30,
            estimate_source="prompt_plus_max_tokens",
            now_ts=1205.0,
        )

    # 3. Token reconciliation updates TPM from estimated (40) to actual reported (15)
    await limiter.reconcile_tokens(
        settings=settings,
        reservation=res_b,
        actual_total_tokens=15,
        usage_reported=True,
    )
    snap_b = await limiter.get_scope_usage(
        settings=settings,
        spec=RateLimitScopeSpec("key:key_b", rpm_limit=10, tpm_limit=60),
        now_ts=1205.0,
    )
    assert snap_b is not None
    assert snap_b.tpm_used == 15


async def test_concurrent_rate_limit_reservations_cannot_bypass_limits() -> None:
    """Verify concurrent requests cannot exceed configured RPM limit."""
    fake_redis = _FakeAsyncRedis()
    limiter = DistributedRateLimiter(client=fake_redis)  # type: ignore[arg-type]
    settings = Settings(_env_file=None, rate_limit_window_seconds=60)

    async def try_one() -> bool:
        try:
            await limiter.check_and_reserve(
                settings=settings,
                scopes=[RateLimitScopeSpec("global", rpm_limit=5, tpm_limit=10_000)],
                estimated_tokens=10,
                estimate_source="prompt_estimate_no_max_tokens",
                now_ts=1800.0,
            )
            return True
        except RateLimitExhaustedError:
            return False

    results = await asyncio.gather(*[try_one() for _ in range(20)])
    assert sum(results) == 5


async def test_circuit_breaker_transitions_isolation_and_error_classification() -> None:
    """Verify CLOSED -> OPEN -> HALF_OPEN -> CLOSED/OPEN transitions and provider isolation."""
    fake_redis = _FakeAsyncRedis()
    settings = Settings(
        _env_file=None,
        circuit_breaker_failure_threshold=2,
        circuit_breaker_recovery_timeout_seconds=30,
        circuit_breaker_half_open_max_probes=1,
        circuit_breaker_success_threshold=1,
    )
    cb = RedisCircuitBreaker(settings=settings, client=fake_redis)  # type: ignore[arg-type]

    # Error classification check
    assert is_circuit_tripping_error(ProviderTimeoutError("timeout")) is True
    assert is_circuit_tripping_error(AuthenticationError("bad key")) is False
    assert is_circuit_tripping_error(BudgetRestrictionError("paid blocked")) is False

    # 1. Closed -> Open after 2 failures on provider-a
    await cb.record_failure("provider-a", reason="provider_timeout", now_ts=1000.0)
    assert await cb.get_state("provider-a") == CircuitState.CLOSED
    await cb.record_failure("provider-a", reason="provider_timeout", now_ts=1001.0)
    assert await cb.get_state("provider-a") == CircuitState.OPEN

    # Provider isolation: provider-b remains CLOSED
    assert await cb.get_state("provider-b") == CircuitState.CLOSED

    # Blocked while before recovery_at
    blocked = await cb.allow_request("provider-a", now_ts=1010.0)
    assert blocked.allowed is False
    assert blocked.state == CircuitState.OPEN
    assert blocked.retry_after_seconds == 21

    # 2. Transitions to HALF_OPEN after recovery timeout; allows 1 probe, blocks concurrent 2nd
    probe1 = await cb.allow_request("provider-a", now_ts=1032.0)
    assert probe1.allowed is True
    assert probe1.state == CircuitState.HALF_OPEN
    assert probe1.is_probe is True

    probe2 = await cb.allow_request("provider-a", now_ts=1032.0)
    assert probe2.allowed is False

    # 3. Probe failure reopens circuit immediately
    await cb.record_failure("provider-a", reason="provider_unavailable", now_ts=1033.0)
    assert await cb.get_state("provider-a") == CircuitState.OPEN

    # 4. After second recovery timeout, probe success closes circuit
    probe_retry = await cb.allow_request("provider-a", now_ts=1065.0)
    assert probe_retry.allowed is True
    await cb.record_success("provider-a")
    assert await cb.get_state("provider-a") == CircuitState.CLOSED


async def test_redis_disconnection_fails_closed_when_required() -> None:
    """Verify DependencyUnavailableError (503) is raised when redis_required=True and Redis fails."""

    class _DownRedis:
        async def ping(self) -> bool:
            raise RedisConnectionError("connection refused")

        async def eval(self, *args, **kwargs):  # type: ignore[no-untyped-def]
            raise RedisConnectionError("connection refused")

    settings = Settings(_env_file=None, redis_url="redis://127.0.0.1:6379/0", redis_required=True)
    limiter = DistributedRateLimiter(client=_DownRedis())  # type: ignore[arg-type]

    with pytest.raises(DependencyUnavailableError):
        await limiter.check_and_reserve(
            settings=settings,
            scopes=[RateLimitScopeSpec("global", rpm_limit=10, tpm_limit=100)],
            estimated_tokens=10,
            estimate_source="prompt_estimate_no_max_tokens",
        )


class _OllamaSuccessStub(BaseExecutionAdapter):
    def __init__(self) -> None:
        self.provider_slug = "ollama"

    async def execute_chat(
        self, request: ProviderExecutionRequest
    ) -> NormalizedCompletionResult:
        return NormalizedCompletionResult(
            provider="ollama",
            model=request.model_id,
            content="Served after skipping open circuit",
            finish_reason="stop",
            prompt_tokens=10,
            completion_tokens=5,
            total_tokens=15,
            latency_ms=8.0,
            usage_reported=True,
            actual_cost_usd=0.0,
        )


async def test_gateway_skips_open_circuit_returns_429_retry_after_and_admin_reset_audits(
    monkeypatch,
) -> None:
    """Verify full gateway integration: 429 Retry-After, open-circuit fallback, and admin reset audit."""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)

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
                    ModelRecord(provider_id=p1.id, model_id="llama3.2:3b", is_available=True),
                    ModelRecord(provider_id=p2.id, model_id="llama3.2:3b", is_available=True),
                ]
            )

    fake_redis = _FakeAsyncRedis()
    gw_hash = hash_api_key("gw_user_key", pepper="p")
    admin_hash = hash_api_key("gw_admin_key", pepper="p")
    settings = Settings(
        _env_file=None,
        environment="test",
        database_url="sqlite+aiosqlite:///:memory:",
        redis_url="redis://fake:6379/0",
        rate_limit_default_key_rpm=1,
        rate_limit_global_rpm=50,
        circuit_breaker_failure_threshold=2,
        require_gateway_api_key=True,
        gateway_api_key_hashes=[gw_hash],
        require_admin_api_key=True,
        admin_api_key_hashes=[admin_hash],
        gateway_api_key_pepper="p",
    )

    # Pin clock mid-minute so calendar-minute bucket never rolls over mid-test
    monkeypatch.setattr("app.reliability.rate_limiter.time.time", lambda: 1_700_000_010.0)

    # Pre-open alpha-free circuit in Redis
    cb = RedisCircuitBreaker(settings=settings, client=fake_redis)  # type: ignore[arg-type]
    await cb.record_failure("alpha-free", reason="provider_timeout")
    await cb.record_failure("alpha-free", reason="provider_timeout")
    assert await cb.get_state("alpha-free") == CircuitState.OPEN

    limiter = DistributedRateLimiter(client=fake_redis)  # type: ignore[arg-type]
    gateway = GatewayService(
        adapter_factory=lambda _t, _s: _OllamaSuccessStub(),
        rate_limiter=limiter,
        circuit_breaker_factory=lambda s: RedisCircuitBreaker(settings=s, client=fake_redis),  # type: ignore[arg-type]
    )
    chat_svc = ChatCompletionService(gateway_service=gateway)

    app = create_app(settings)
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_chat_service] = lambda: chat_svc

    monkeypatch.setattr("app.main.init_db_engine", lambda _s: engine)
    monkeypatch.setattr("app.main.dispose_db_engine", lambda: _noop_async())
    monkeypatch.setattr("app.main.init_redis_client", lambda _s: fake_redis)
    monkeypatch.setattr("app.main.close_redis_client", lambda: _noop_async())
    monkeypatch.setattr(db_session_module, "_engine", engine)
    monkeypatch.setattr(db_session_module, "_session_factory", factory)
    monkeypatch.setattr("app.db.redis._redis_client", fake_redis)
    monkeypatch.setattr("app.api.v1.admin_reliability.probe_redis", lambda _s: _true_probe())

    with TestClient(app) as client:
        # 1. Request succeeds by skipping alpha-free (OPEN) and using ollama (CLOSED)
        ok_resp = client.post(
            "/v1/chat/completions",
            headers={"Authorization": "Bearer gw_user_key"},
            json={
                "model": "llama3.2:3b",
                "messages": [{"role": "user", "content": "Hello"}],
            },
        )
        assert ok_resp.status_code == 200
        assert ok_resp.json()["provider"] == "ollama"

        # 2. Second request for same key hits RPM=1 -> HTTP 429 with Retry-After header
        rl_resp = client.post(
            "/v1/chat/completions",
            headers={"Authorization": "Bearer gw_user_key"},
            json={
                "model": "llama3.2:3b",
                "messages": [{"role": "user", "content": "Hello again"}],
            },
        )
        assert rl_resp.status_code == 429
        assert rl_resp.json()["error"]["code"] == "rate_limit_exhausted"
        assert int(rl_resp.headers["Retry-After"]) >= 1

        # 3. Non-admin key cannot reset circuit breaker (403 forbidden)
        forbidden = client.post(
            "/admin/circuit-breakers/alpha-free/reset",
            headers={"Authorization": "Bearer gw_user_key"},
        )
        assert forbidden.status_code == 403
        assert forbidden.json()["error"]["code"] == "forbidden"

        # 4. Admin key resets circuit breaker and persists AdminAuditLog
        reset_resp = client.post(
            "/admin/circuit-breakers/alpha-free/reset",
            headers={"Authorization": "Bearer gw_admin_key"},
        )
        assert reset_resp.status_code == 200
        reset_body = reset_resp.json()
        assert reset_body["reset"] is True
        assert reset_body["audit_persisted"] is True
        assert reset_body["item"]["state"] == "closed"

        # 5. Admin observability endpoints return live fake_redis state
        rl_admin = client.get(
            "/admin/rate-limits",
            headers={"Authorization": "Bearer gw_admin_key"},
        )
        assert rl_admin.status_code == 200
        assert rl_admin.json()["redis_connected"] is True

        cb_admin = client.get(
            "/admin/circuit-breakers/alpha-free",
            headers={"Authorization": "Bearer gw_admin_key"},
        )
        assert cb_admin.status_code == 200
        assert cb_admin.json()["item"]["state"] == "closed"

    async with factory() as verify_session:
        audits = (await verify_session.execute(select(AdminAuditLog))).scalars().all()
        assert len(audits) == 1
        assert audits[0].action == "circuit_breaker_reset"
        assert audits[0].target_id == "alpha-free"

    await engine.dispose()


def test_openapi_documents_reliability_admin_endpoints(client: TestClient) -> None:
    """Verify /admin/rate-limits and /admin/circuit-breakers appear in OpenAPI schema."""
    schema = client.get("/openapi.json").json()
    paths = schema["paths"]
    assert "/admin/rate-limits" in paths
    assert "/admin/circuit-breakers" in paths
    assert "/admin/circuit-breakers/{provider_id}" in paths
    assert "/admin/circuit-breakers/{provider_id}/reset" in paths


async def _noop_async() -> None:
    return None


async def _true_probe() -> tuple[bool, str | None]:
    return True, None
