"""Distributed Redis-backed circuit breaker with CLOSED/OPEN/HALF_OPEN state machine."""

from dataclasses import dataclass
from datetime import datetime, timezone
import math
import time

from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.core.config import Settings
from app.core.exceptions import (
    DependencyUnavailableError,
    ProviderConfigurationError,
    ProviderTimeoutError,
    ProviderUnavailableError,
    RateLimitExhaustedError,
)
from app.db.redis import ensure_redis_ready
from app.reliability.base import BaseCircuitBreaker, CircuitState

_ALLOW_LUA = """
local key = KEYS[1]
local now = tonumber(ARGV[1])
local max_probes = tonumber(ARGV[2])

local state = redis.call("HGET", key, "state") or "closed"
if state == "closed" then
  return {1, "closed", 0, 0}
end

if state == "open" then
  local recovery_at = tonumber(redis.call("HGET", key, "recovery_at") or "0")
  if now < recovery_at then
    return {0, "open", math.ceil(recovery_at - now), 0}
  end
  redis.call("HSET", key,
    "state", "half_open",
    "half_open_in_flight", "1",
    "success_count", "0"
  )
  return {1, "half_open", 0, 1}
end

if state == "half_open" then
  local in_flight = tonumber(redis.call("HGET", key, "half_open_in_flight") or "0")
  if in_flight < max_probes then
    redis.call("HINCRBY", key, "half_open_in_flight", 1)
    return {1, "half_open", 0, 1}
  end
  return {0, "half_open", 1, 0}
end

return {1, "closed", 0, 0}
"""

_SUCCESS_LUA = """
local key = KEYS[1]
local now_iso = ARGV[1]
local success_threshold = tonumber(ARGV[2])

local state = redis.call("HGET", key, "state") or "closed"
redis.call("HSET", key, "last_success_at", now_iso)

if state == "half_open" then
  local in_flight = tonumber(redis.call("HGET", key, "half_open_in_flight") or "0")
  if in_flight > 0 then
    redis.call("HSET", key, "half_open_in_flight", tostring(in_flight - 1))
  end
  local succ = redis.call("HINCRBY", key, "success_count", 1)
  if succ >= success_threshold then
    redis.call("HSET", key,
      "state", "closed",
      "failure_count", "0",
      "success_count", "0",
      "half_open_in_flight", "0",
      "recovery_at", "0"
    )
    return "closed"
  end
  return "half_open"
end

redis.call("HSET", key, "state", "closed", "failure_count", "0")
return "closed"
"""

_FAILURE_LUA = """
local key = KEYS[1]
local now = tonumber(ARGV[1])
local now_iso = ARGV[2]
local failure_threshold = tonumber(ARGV[3])
local recovery_timeout = tonumber(ARGV[4])
local reason = ARGV[5]

local state = redis.call("HGET", key, "state") or "closed"
redis.call("HSET", key, "last_failure_at", now_iso, "last_failure_reason", reason)

if state == "half_open" then
  local recovery_at = now + recovery_timeout
  redis.call("HSET", key,
    "state", "open",
    "half_open_in_flight", "0",
    "success_count", "0",
    "opened_at", now_iso,
    "recovery_at", tostring(recovery_at)
  )
  redis.call("HINCRBY", key, "failure_count", 1)
  return "open"
end

local failures = redis.call("HINCRBY", key, "failure_count", 1)
if state == "open" or failures >= failure_threshold then
  local recovery_at = now + recovery_timeout
  redis.call("HSET", key,
    "state", "open",
    "opened_at", now_iso,
    "recovery_at", tostring(recovery_at)
  )
  return "open"
end

redis.call("HSET", key, "state", "closed")
return "closed"
"""


@dataclass(frozen=True)
class CircuitAllowance:
    """Decision returned by circuit breaker before provider execution."""

    allowed: bool
    state: CircuitState
    retry_after_seconds: int
    is_probe: bool
    redis_available: bool


@dataclass(frozen=True)
class CircuitBreakerStatus:
    """Observed distributed circuit-breaker state for a provider."""

    provider_slug: str
    state: CircuitState
    failure_count: int
    success_count: int
    half_open_in_flight: int
    opened_at: str | None
    recovery_at: str | None
    last_failure_at: str | None
    last_success_at: str | None
    last_failure_reason: str | None
    last_reset_at: str | None
    last_reset_by: str | None


def is_circuit_tripping_error(exc: Exception) -> bool:
    """Classify failures: only provider-side / transient faults trip the circuit."""
    return isinstance(
        exc,
        (
            ProviderTimeoutError,
            ProviderUnavailableError,
            RateLimitExhaustedError,
            ProviderConfigurationError,
        ),
    )


class RedisCircuitBreaker(BaseCircuitBreaker):
    """Concurrency-safe distributed circuit breaker stored in Redis Hashes."""

    def __init__(
        self,
        settings: Settings,
        client: Redis | None = None,
    ) -> None:
        self._settings = settings
        self._client_override = client

    @staticmethod
    def _key(provider_name: str) -> str:
        return f"gw:cb:{provider_name}"

    async def _resolve_client(self) -> Redis | None:
        if self._client_override is not None:
            return self._client_override
        return await ensure_redis_ready(self._settings)

    async def allow_request(
        self, provider_name: str, now_ts: float | None = None
    ) -> CircuitAllowance:
        """Determine whether provider execution is permitted and manage HALF_OPEN probes."""
        if not self._settings.circuit_breaker_enabled:
            return CircuitAllowance(
                allowed=True,
                state=CircuitState.CLOSED,
                retry_after_seconds=0,
                is_probe=False,
                redis_available=False,
            )

        client = await self._resolve_client()
        if client is None:
            return CircuitAllowance(
                allowed=True,
                state=CircuitState.CLOSED,
                retry_after_seconds=0,
                is_probe=False,
                redis_available=False,
            )

        now = time.time() if now_ts is None else now_ts
        try:
            res = await client.eval(
                _ALLOW_LUA,
                1,
                self._key(provider_name),
                str(now),
                str(self._settings.circuit_breaker_half_open_max_probes),
            )
        except (RedisError, TimeoutError, OSError) as exc:
            if self._settings.redis_required:
                raise DependencyUnavailableError(
                    "Circuit breaker unavailable due to Redis error."
                ) from exc
            return CircuitAllowance(
                allowed=True,
                state=CircuitState.CLOSED,
                retry_after_seconds=0,
                is_probe=False,
                redis_available=False,
            )

        return CircuitAllowance(
            allowed=int(res[0]) == 1,
            state=CircuitState(str(res[1])),
            retry_after_seconds=int(res[2]),
            is_probe=int(res[3]) == 1,
            redis_available=True,
        )

    async def get_state(self, provider_name: str) -> CircuitState:
        """Retrieve current circuit state for a provider."""
        status = await self.get_status(provider_name)
        return status.state if status is not None else CircuitState.CLOSED

    async def get_status(self, provider_name: str) -> CircuitBreakerStatus | None:
        """Return full observed Redis circuit state, or None if Redis is unavailable."""
        client = await self._resolve_client()
        if client is None:
            return None

        try:
            raw = await client.hgetall(self._key(provider_name))
        except (RedisError, TimeoutError, OSError):
            return None

        state_str = raw.get("state") or CircuitState.CLOSED.value
        recovery_epoch_raw = raw.get("recovery_at")
        recovery_iso: str | None = None
        if recovery_epoch_raw:
            try:
                epoch_val = float(recovery_epoch_raw)
                if epoch_val > 0:
                    recovery_iso = datetime.fromtimestamp(
                        epoch_val, tz=timezone.utc
                    ).isoformat()
            except ValueError:
                recovery_iso = None

        return CircuitBreakerStatus(
            provider_slug=provider_name,
            state=CircuitState(state_str),
            failure_count=int(raw.get("failure_count") or 0),
            success_count=int(raw.get("success_count") or 0),
            half_open_in_flight=int(raw.get("half_open_in_flight") or 0),
            opened_at=raw.get("opened_at") or None,
            recovery_at=recovery_iso,
            last_failure_at=raw.get("last_failure_at") or None,
            last_success_at=raw.get("last_success_at") or None,
            last_failure_reason=raw.get("last_failure_reason") or None,
            last_reset_at=raw.get("last_reset_at") or None,
            last_reset_by=raw.get("last_reset_by") or None,
        )

    async def record_success(self, provider_name: str) -> None:
        """Record successful upstream invocation and close HALF_OPEN circuit if threshold met."""
        if not self._settings.circuit_breaker_enabled:
            return
        client = await self._resolve_client()
        if client is None:
            return

        now_iso = datetime.now(timezone.utc).isoformat()
        try:
            await client.eval(
                _SUCCESS_LUA,
                1,
                self._key(provider_name),
                now_iso,
                str(self._settings.circuit_breaker_success_threshold),
            )
        except (RedisError, TimeoutError, OSError):
            return

    async def record_failure(
        self,
        provider_name: str,
        reason: str = "provider_failure",
        now_ts: float | None = None,
    ) -> None:
        """Record provider failure and trip/reopen circuit when threshold is reached."""
        if not self._settings.circuit_breaker_enabled:
            return
        client = await self._resolve_client()
        if client is None:
            return

        now = time.time() if now_ts is None else now_ts
        now_iso = datetime.fromtimestamp(now, tz=timezone.utc).isoformat()
        try:
            await client.eval(
                _FAILURE_LUA,
                1,
                self._key(provider_name),
                str(now),
                now_iso,
                str(self._settings.circuit_breaker_failure_threshold),
                str(self._settings.circuit_breaker_recovery_timeout_seconds),
                reason[:64],
            )
        except (RedisError, TimeoutError, OSError):
            return

    async def reset(
        self, provider_name: str, reset_by: str = "admin"
    ) -> CircuitBreakerStatus:
        """Reset circuit breaker state to CLOSED with audit metadata."""
        client = await self._resolve_client()
        if client is None:
            raise DependencyUnavailableError(
                "Redis is unavailable; cannot reset distributed circuit breaker."
            )

        now_iso = datetime.now(timezone.utc).isoformat()
        try:
            await client.hset(
                self._key(provider_name),
                mapping={
                    "state": CircuitState.CLOSED.value,
                    "failure_count": "0",
                    "success_count": "0",
                    "half_open_in_flight": "0",
                    "recovery_at": "0",
                    "last_reset_at": now_iso,
                    "last_reset_by": reset_by,
                },
            )
        except (RedisError, TimeoutError, OSError) as exc:
            raise DependencyUnavailableError(
                f"Failed to reset circuit breaker in Redis ({type(exc).__name__})."
            ) from exc

        status = await self.get_status(provider_name)
        assert status is not None
        return status
