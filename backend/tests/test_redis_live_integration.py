"""Live Redis 7 integration tests (executed only when LIVE_REDIS_URL is reachable).

Tests real authenticated Redis connections, atomic Lua RPM/TPM rate limiting,
window expiry/TTL, concurrency safety, Redis-backed circuit breaker transitions,
and dependency-failure handling without mocks or fakeredis.
"""

import asyncio
import os
import uuid

import pytest
from redis.asyncio import Redis

from app.core.config import Settings
from app.core.exceptions import DependencyUnavailableError, RateLimitExhaustedError
from app.db.redis import (
    close_redis_client,
    ensure_redis_ready,
    init_redis_client,
    probe_redis,
)
from app.reliability.base import CircuitState
from app.reliability.circuit_breaker import RedisCircuitBreaker
from app.reliability.rate_limiter import (
    DistributedRateLimiter,
    RateLimitScopeSpec,
    current_window_bucket,
)

LIVE_REDIS_URL = os.getenv("LIVE_REDIS_URL")


async def _connect_live_redis_or_skip() -> Redis:
    assert LIVE_REDIS_URL is not None
    client = Redis.from_url(LIVE_REDIS_URL, encoding="utf-8", decode_responses=True)
    try:
        await client.ping()
    except Exception as exc:
        await client.aclose()
        pytest.skip(f"Live Redis unreachable ({type(exc).__name__})")
    return client


async def _cleanup_prefix(client: Redis, pattern: str) -> None:
    keys = [key async for key in client.scan_iter(match=pattern)]
    if keys:
        await client.delete(*keys)


@pytest.mark.skipif(
    not LIVE_REDIS_URL,
    reason="LIVE_REDIS_URL not set; skipping live Redis integration tests.",
)
async def test_live_redis_pool_auth_info_and_error_handling() -> None:
    """Verify real authenticated Redis pool lifecycle, info, and unreachable handling."""
    assert LIVE_REDIS_URL is not None
    settings = Settings(redis_url=LIVE_REDIS_URL, redis_required=True)
    client = init_redis_client(settings)
    assert client is not None

    try:
        ready = await ensure_redis_ready(settings)
        assert ready is client
        assert await ready.ping() is True
        info = await ready.info("server")
        assert "redis_version" in info
        ok, err = await probe_redis(settings)
        assert ok is True
        assert err is None
    finally:
        await close_redis_client()

    # Verify unreachable Redis fails closed when redis_required=True
    unreachable = Settings(
        redis_url="redis://127.0.0.1:6399/0",
        redis_required=True,
        redis_socket_connect_timeout_seconds=0.5,
        redis_socket_timeout_seconds=0.5,
    )
    init_redis_client(unreachable)
    try:
        with pytest.raises(DependencyUnavailableError):
            await ensure_redis_ready(unreachable)
        ok_bad, err_bad = await probe_redis(unreachable)
        assert ok_bad is False
        assert err_bad is not None
    finally:
        await close_redis_client()


@pytest.mark.skipif(
    not LIVE_REDIS_URL,
    reason="LIVE_REDIS_URL not set; skipping live Redis integration tests.",
)
async def test_live_redis_lua_rate_limiter_limits_ttl_expiry_and_concurrency() -> None:
    """Verify RPM/TPM enforcement, rollback, TTL expiry, and concurrency in live Redis."""
    client = await _connect_live_redis_or_skip()
    suffix = uuid.uuid4().hex[:10]
    scope_prefix = f"live_rl_{suffix}"
    limiter = DistributedRateLimiter(client=client)

    try:
        # 1. RPM + TPM enforcement, rollback on denial, and TTL check
        settings = Settings(redis_url=LIVE_REDIS_URL, rate_limit_window_seconds=60)
        global_scope = RateLimitScopeSpec(f"{scope_prefix}:global", rpm_limit=5, tpm_limit=100)
        key_scope = RateLimitScopeSpec(f"{scope_prefix}:key", rpm_limit=2, tpm_limit=60)

        res1 = await limiter.check_and_reserve(
            settings=settings,
            scopes=[global_scope, key_scope],
            estimated_tokens=25,
            estimate_source="prompt_plus_max_tokens",
        )
        assert res1.enforced is True
        assert res1.redis_available is True

        # Verify TTL is actually set on Redis keys
        rpm_ttl = await client.ttl(res1.reserved_scopes[0].rpm_key)
        tpm_ttl = await client.ttl(res1.reserved_scopes[0].tpm_key)
        assert 0 < rpm_ttl <= 60
        assert 0 < tpm_ttl <= 60

        # Request 2 stays within RPM (2) and TPM (50 <= 60)
        res2 = await limiter.check_and_reserve(
            settings=settings,
            scopes=[global_scope, key_scope],
            estimated_tokens=25,
            estimate_source="prompt_plus_max_tokens",
        )
        assert res2.enforced is True

        # Request 3 exceeds key_scope RPM=2; global_scope must roll back cleanly
        with pytest.raises(RateLimitExhaustedError) as exc_info:
            await limiter.check_and_reserve(
                settings=settings,
                scopes=[global_scope, key_scope],
                estimated_tokens=5,
                estimate_source="prompt_plus_max_tokens",
            )
        assert exc_info.value.retry_after_seconds is not None
        assert exc_info.value.retry_after_seconds >= 1

        global_snap = await limiter.get_scope_usage(settings=settings, spec=global_scope)
        assert global_snap is not None
        assert global_snap.rpm_used == 2
        assert global_snap.tpm_used == 50

        # 2. TPM denial + token reconciliation
        tpm_scope = RateLimitScopeSpec(f"{scope_prefix}:tpm", rpm_limit=10, tpm_limit=40)
        tpm_res = await limiter.check_and_reserve(
            settings=settings,
            scopes=[tpm_scope],
            estimated_tokens=30,
            estimate_source="prompt_plus_max_tokens",
        )
        with pytest.raises(RateLimitExhaustedError):
            await limiter.check_and_reserve(
                settings=settings,
                scopes=[tpm_scope],
                estimated_tokens=20,
                estimate_source="prompt_plus_max_tokens",
            )
        # Reconcile actual tokens (12 instead of 30) -> tpm_used becomes 12
        await limiter.reconcile_tokens(
            settings=settings,
            reservation=tpm_res,
            actual_total_tokens=12,
            usage_reported=True,
        )
        snap_after = await limiter.get_scope_usage(settings=settings, spec=tpm_scope)
        assert snap_after is not None
        assert snap_after.tpm_used == 12

        # 3. Concurrency safety: 20 simultaneous requests with RPM=5 -> strictly 5 succeed
        conc_scope = RateLimitScopeSpec(f"{scope_prefix}:conc", rpm_limit=5, tpm_limit=5000)

        async def _attempt() -> bool:
            try:
                await limiter.check_and_reserve(
                    settings=settings,
                    scopes=[conc_scope],
                    estimated_tokens=10,
                    estimate_source="prompt_estimate_no_max_tokens",
                )
                return True
            except RateLimitExhaustedError:
                return False

        outcomes = await asyncio.gather(*[_attempt() for _ in range(20)])
        assert outcomes.count(True) == 5
        assert outcomes.count(False) == 15

        # 4. Real Redis TTL expiration and window rollover (2s window)
        exp_settings = Settings(redis_url=LIVE_REDIS_URL, rate_limit_window_seconds=2)
        exp_scope = RateLimitScopeSpec(f"{scope_prefix}:expiry", rpm_limit=1, tpm_limit=100)
        # Align away from sub-second boundary edge if very close to rollover
        _, rem = current_window_bucket(2)
        exp_res = await limiter.check_and_reserve(
            settings=exp_settings,
            scopes=[exp_scope],
            estimated_tokens=5,
            estimate_source="prompt_estimate_no_max_tokens",
        )
        rpm_key = exp_res.reserved_scopes[0].rpm_key
        assert await client.exists(rpm_key) == 1

        with pytest.raises(RateLimitExhaustedError):
            await limiter.check_and_reserve(
                settings=exp_settings,
                scopes=[exp_scope],
                estimated_tokens=5,
                estimate_source="prompt_estimate_no_max_tokens",
            )

        await asyncio.sleep(rem + 1.2)
        assert await client.exists(rpm_key) == 0

        # Next window succeeds
        next_res = await limiter.check_and_reserve(
            settings=exp_settings,
            scopes=[exp_scope],
            estimated_tokens=5,
            estimate_source="prompt_estimate_no_max_tokens",
        )
        assert next_res.enforced is True
    finally:
        await _cleanup_prefix(client, f"gw:rl:{scope_prefix}*")
        await client.aclose()


@pytest.mark.skipif(
    not LIVE_REDIS_URL,
    reason="LIVE_REDIS_URL not set; skipping live Redis integration tests.",
)
async def test_live_redis_lua_rate_limiter_and_circuit_breaker() -> None:
    """Verify real Redis circuit-breaker state transitions, half-open concurrency, and reset."""
    client = await _connect_live_redis_or_skip()
    suffix = uuid.uuid4().hex[:10]
    provider_a = f"live_cb_a_{suffix}"
    provider_b = f"live_cb_b_{suffix}"

    settings = Settings(
        redis_url=LIVE_REDIS_URL,
        redis_required=True,
        circuit_breaker_failure_threshold=2,
        circuit_breaker_recovery_timeout_seconds=1,
        circuit_breaker_half_open_max_probes=1,
        circuit_breaker_success_threshold=1,
    )
    cb = RedisCircuitBreaker(settings=settings, client=client)

    try:
        # 1. Initial CLOSED state
        assert await cb.get_state(provider_a) == CircuitState.CLOSED
        allow0 = await cb.allow_request(provider_a, now_ts=1000.0)
        assert allow0.allowed is True
        assert allow0.state == CircuitState.CLOSED

        # 2. Failure below threshold remains CLOSED; reaching threshold opens circuit
        await cb.record_failure(provider_a, reason="timeout_1", now_ts=1001.0)
        assert await cb.get_state(provider_a) == CircuitState.CLOSED
        await cb.record_failure(provider_a, reason="timeout_2", now_ts=1002.0)
        assert await cb.get_state(provider_a) == CircuitState.OPEN

        # Provider B remains isolated and CLOSED
        assert await cb.get_state(provider_b) == CircuitState.CLOSED

        # 3. Rejected while OPEN during cooldown
        blocked = await cb.allow_request(provider_a, now_ts=1002.5)
        assert blocked.allowed is False
        assert blocked.state == CircuitState.OPEN
        assert blocked.retry_after_seconds >= 1

        # 4. Concurrency-safe OPEN -> HALF_OPEN probe gating after cooldown
        probes = await asyncio.gather(
            *[cb.allow_request(provider_a, now_ts=1003.5) for _ in range(10)]
        )
        assert sum(1 for p in probes if p.allowed and p.is_probe) == 1
        assert sum(1 for p in probes if not p.allowed) == 9
        assert await cb.get_state(provider_a) == CircuitState.HALF_OPEN

        # 5. Probe failure re-opens circuit
        await cb.record_failure(provider_a, reason="probe_failed", now_ts=1004.0)
        assert await cb.get_state(provider_a) == CircuitState.OPEN

        # 6. Wait for cooldown again -> probe succeeds -> transitions back to CLOSED
        probe_again = await cb.allow_request(provider_a, now_ts=1005.5)
        assert probe_again.allowed is True
        assert probe_again.state == CircuitState.HALF_OPEN
        assert probe_again.is_probe is True

        await cb.record_success(provider_a)
        assert await cb.get_state(provider_a) == CircuitState.CLOSED
        status = await cb.get_status(provider_a)
        assert status is not None
        assert status.failure_count == 0
        assert status.half_open_in_flight == 0

        # 7. Admin reset on tripped provider B
        await cb.record_failure(provider_b, reason="err_1", now_ts=1006.0)
        await cb.record_failure(provider_b, reason="err_2", now_ts=1006.1)
        assert await cb.get_state(provider_b) == CircuitState.OPEN
        reset_status = await cb.reset(provider_b, reset_by="live-test-admin")
        assert reset_status.state == CircuitState.CLOSED
        assert reset_status.last_reset_by == "live-test-admin"
    finally:
        await _cleanup_prefix(client, f"gw:cb:live_cb_*_{suffix}*")
        await client.aclose()


@pytest.mark.skipif(
    not LIVE_REDIS_URL,
    reason="LIVE_REDIS_URL not set; skipping live Redis integration tests.",
)
async def test_live_redis_circuit_breaker_handles_redis_failure() -> None:
    """Verify circuit breaker fails closed when redis_required=True and fails open otherwise."""
    bad_client = Redis.from_url(
        "redis://127.0.0.1:6399/0",
        socket_connect_timeout=0.3,
        socket_timeout=0.3,
        decode_responses=True,
    )
    try:
        req_cb = RedisCircuitBreaker(
            settings=Settings(redis_url="redis://127.0.0.1:6399/0", redis_required=True),
            client=bad_client,
        )
        with pytest.raises(DependencyUnavailableError):
            await req_cb.allow_request("ollama")

        opt_cb = RedisCircuitBreaker(
            settings=Settings(redis_url="redis://127.0.0.1:6399/0", redis_required=False),
            client=bad_client,
        )
        decision = await opt_cb.allow_request("ollama")
        assert decision.allowed is True
        assert decision.redis_available is False
        assert await opt_cb.get_status("ollama") is None
    finally:
        await bad_client.aclose()
