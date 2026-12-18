"""Distributed Redis rate limiter with atomic Lua RPM/TPM windows and reconciliation."""

from dataclasses import dataclass
import math
import time

from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.core.config import Settings
from app.core.exceptions import DependencyUnavailableError, RateLimitExhaustedError
from app.db.redis import ensure_redis_ready
from app.providers.execution import ProviderMessageInput

_RESERVE_LUA = """
local rpm_key = KEYS[1]
local tpm_key = KEYS[2]
local rpm_limit = tonumber(ARGV[1])
local tpm_limit = tonumber(ARGV[2])
local est_tokens = tonumber(ARGV[3])
local ttl = tonumber(ARGV[4])

local cur_rpm = tonumber(redis.call("GET", rpm_key) or "0")
local cur_tpm = tonumber(redis.call("GET", tpm_key) or "0")

if rpm_limit > 0 and (cur_rpm + 1) > rpm_limit then
  return {0, "rpm", cur_rpm, cur_tpm, ttl}
end

if tpm_limit > 0 and est_tokens > 0 and (cur_tpm + est_tokens) > tpm_limit then
  return {0, "tpm", cur_rpm, cur_tpm, ttl}
end

local new_rpm = redis.call("INCR", rpm_key)
if new_rpm == 1 then
  redis.call("EXPIRE", rpm_key, ttl)
end

local new_tpm = cur_tpm
if est_tokens > 0 then
  new_tpm = redis.call("INCRBY", tpm_key, est_tokens)
  if new_tpm == est_tokens then
    redis.call("EXPIRE", tpm_key, ttl)
  end
end

return {1, "ok", new_rpm, new_tpm, ttl}
"""

_RELEASE_LUA = """
local rpm_key = KEYS[1]
local tpm_key = KEYS[2]
local rpm_dec = tonumber(ARGV[1])
local tpm_dec = tonumber(ARGV[2])

if rpm_dec > 0 then
  local cur_rpm = tonumber(redis.call("GET", rpm_key) or "0")
  local next_rpm = math.max(0, cur_rpm - rpm_dec)
  if next_rpm == 0 then
    redis.call("DEL", rpm_key)
  else
    redis.call("SET", rpm_key, next_rpm, "KEEPTTL")
  end
end

if tpm_dec > 0 then
  local cur_tpm = tonumber(redis.call("GET", tpm_key) or "0")
  local next_tpm = math.max(0, cur_tpm - tpm_dec)
  if next_tpm == 0 then
    redis.call("DEL", tpm_key)
  else
    redis.call("SET", tpm_key, next_tpm, "KEEPTTL")
  end
end

return 1
"""

_RECONCILE_LUA = """
local tpm_key = KEYS[1]
local delta = tonumber(ARGV[1])
local ttl = tonumber(ARGV[2])

if delta == 0 then
  return tonumber(redis.call("GET", tpm_key) or "0")
end

local cur_tpm = tonumber(redis.call("GET", tpm_key) or "0")
local next_tpm = math.max(0, cur_tpm + delta)
if cur_tpm == 0 and next_tpm > 0 then
  redis.call("SET", tpm_key, next_tpm, "EX", ttl)
elseif next_tpm == 0 then
  redis.call("DEL", tpm_key)
else
  redis.call("SET", tpm_key, next_tpm, "KEEPTTL")
end
return next_tpm
"""


@dataclass(frozen=True)
class TokenEstimate:
    """Explicit pre-execution token reservation estimate."""

    estimated_tokens: int
    estimate_source: str  # prompt_plus_max_tokens | prompt_estimate_no_max_tokens


@dataclass(frozen=True)
class RateLimitScopeSpec:
    """Scope identifiers and configured RPM/TPM limits."""

    scope_name: str
    rpm_limit: int
    tpm_limit: int


@dataclass(frozen=True)
class ReservedScope:
    """Tracks a single Redis bucket reservation for rollback or reconciliation."""

    scope_name: str
    rpm_key: str
    tpm_key: str
    reserved_rpm: int
    reserved_tokens: int
    ttl_seconds: int


@dataclass(frozen=True)
class RateLimitReservation:
    """Result of checking & reserving rate limits across scopes."""

    enforced: bool
    redis_available: bool
    reserved_scopes: tuple[ReservedScope, ...]
    estimated_tokens: int
    estimate_source: str


@dataclass(frozen=True)
class ScopeUsageSnapshot:
    """Live Redis window usage vs. configured RPM/TPM limits for a scope."""

    scope: str
    rpm_limit: int
    rpm_used: int
    rpm_remaining: int
    tpm_limit: int
    tpm_used: int
    tpm_remaining: int
    window_reset_seconds: int


def estimate_request_tokens(
    messages: tuple[ProviderMessageInput, ...],
    max_tokens: int | None,
) -> TokenEstimate:
    """Compute a conservative pre-execution token estimate without fabricating reported usage."""
    prompt_chars = sum(len(m.content) for m in messages)
    prompt_estimate = max(1, math.ceil(prompt_chars / 4))
    if max_tokens is not None and max_tokens > 0:
        return TokenEstimate(
            estimated_tokens=prompt_estimate + max_tokens,
            estimate_source="prompt_plus_max_tokens",
        )
    return TokenEstimate(
        estimated_tokens=prompt_estimate,
        estimate_source="prompt_estimate_no_max_tokens",
    )


def current_window_bucket(
    window_seconds: int, now_ts: float | None = None
) -> tuple[int, int]:
    """Return aligned (bucket_id, seconds_remaining_in_window)."""
    now = time.time() if now_ts is None else now_ts
    bucket_id = int(now // window_seconds)
    remaining = max(1, int(((bucket_id + 1) * window_seconds) - now))
    return bucket_id, remaining


class DistributedRateLimiter:
    """Atomic Redis-backed distributed RPM/TPM rate limiter."""

    def __init__(self, client: Redis | None = None) -> None:
        self._client_override = client

    @staticmethod
    def _keys(scope_name: str, bucket_id: int) -> tuple[str, str]:
        return (
            f"gw:rl:{scope_name}:{bucket_id}:rpm",
            f"gw:rl:{scope_name}:{bucket_id}:tpm",
        )

    async def _resolve_client(self, settings: Settings) -> Redis | None:
        if self._client_override is not None:
            return self._client_override
        return await ensure_redis_ready(settings)

    async def check_and_reserve(
        self,
        *,
        settings: Settings,
        scopes: list[RateLimitScopeSpec],
        estimated_tokens: int,
        estimate_source: str,
        now_ts: float | None = None,
    ) -> RateLimitReservation:
        """Atomically check and reserve RPM + TPM across all scopes, rolling back on denial."""
        if not settings.rate_limit_enabled:
            return RateLimitReservation(
                enforced=False,
                redis_available=False,
                reserved_scopes=(),
                estimated_tokens=estimated_tokens,
                estimate_source=estimate_source,
            )

        client = await self._resolve_client(settings)
        if client is None:
            return RateLimitReservation(
                enforced=False,
                redis_available=False,
                reserved_scopes=(),
                estimated_tokens=estimated_tokens,
                estimate_source=estimate_source,
            )

        bucket_id, ttl = current_window_bucket(settings.rate_limit_window_seconds, now_ts)
        reserved: list[ReservedScope] = []

        try:
            for spec in scopes:
                rpm_key, tpm_key = self._keys(spec.scope_name, bucket_id)
                res = await client.eval(
                    _RESERVE_LUA,
                    2,
                    rpm_key,
                    tpm_key,
                    str(spec.rpm_limit),
                    str(spec.tpm_limit),
                    str(estimated_tokens),
                    str(ttl),
                )
                allowed = int(res[0]) == 1
                limit_kind = str(res[1])
                retry_after = max(1, int(res[4]))

                if not allowed:
                    # Roll back earlier scopes so rejected requests never count as usage
                    for prev in reserved:
                        await client.eval(
                            _RELEASE_LUA,
                            2,
                            prev.rpm_key,
                            prev.tpm_key,
                            str(prev.reserved_rpm),
                            str(prev.reserved_tokens),
                        )
                    metric_label = "RPM" if limit_kind == "rpm" else "TPM"
                    raise RateLimitExhaustedError(
                        f"{metric_label} rate limit exceeded for scope '{spec.scope_name}'.",
                        retry_after_seconds=retry_after,
                    )

                reserved.append(
                    ReservedScope(
                        scope_name=spec.scope_name,
                        rpm_key=rpm_key,
                        tpm_key=tpm_key,
                        reserved_rpm=1,
                        reserved_tokens=estimated_tokens,
                        ttl_seconds=ttl,
                    )
                )
        except RateLimitExhaustedError:
            raise
        except (RedisError, TimeoutError, OSError) as exc:
            if settings.redis_required:
                raise DependencyUnavailableError(
                    "Distributed rate limiter unavailable due to Redis error."
                ) from exc
            return RateLimitReservation(
                enforced=False,
                redis_available=False,
                reserved_scopes=(),
                estimated_tokens=estimated_tokens,
                estimate_source=estimate_source,
            )

        return RateLimitReservation(
            enforced=True,
            redis_available=True,
            reserved_scopes=tuple(reserved),
            estimated_tokens=estimated_tokens,
            estimate_source=estimate_source,
        )

    async def release_tokens_on_failure(
        self,
        *,
        settings: Settings,
        reservation: RateLimitReservation,
        release_rpm: bool = False,
    ) -> None:
        """Release reserved tokens when upstream provider fails before completing."""
        if not reservation.enforced or not reservation.reserved_scopes:
            return

        client = await self._resolve_client(settings)
        if client is None:
            return

        try:
            for scope in reservation.reserved_scopes:
                await client.eval(
                    _RELEASE_LUA,
                    2,
                    scope.rpm_key,
                    scope.tpm_key,
                    str(scope.reserved_rpm if release_rpm else 0),
                    str(scope.reserved_tokens),
                )
        except (RedisError, TimeoutError, OSError):
            return

    async def reconcile_tokens(
        self,
        *,
        settings: Settings,
        reservation: RateLimitReservation,
        actual_total_tokens: int | None,
        usage_reported: bool,
    ) -> None:
        """Reconcile pre-reserved estimated tokens with actual provider-reported tokens."""
        if (
            not reservation.enforced
            or not reservation.reserved_scopes
            or not usage_reported
            or actual_total_tokens is None
        ):
            return

        client = await self._resolve_client(settings)
        if client is None:
            return

        delta = actual_total_tokens - reservation.estimated_tokens
        if delta == 0:
            return

        try:
            for scope in reservation.reserved_scopes:
                await client.eval(
                    _RECONCILE_LUA,
                    1,
                    scope.tpm_key,
                    str(delta),
                    str(scope.ttl_seconds),
                )
        except (RedisError, TimeoutError, OSError):
            return

    async def get_scope_usage(
        self,
        *,
        settings: Settings,
        spec: RateLimitScopeSpec,
        now_ts: float | None = None,
    ) -> ScopeUsageSnapshot | None:
        """Read current Redis window counters for administrative observability."""
        client = await self._resolve_client(settings)
        if client is None:
            return None

        bucket_id, ttl = current_window_bucket(settings.rate_limit_window_seconds, now_ts)
        rpm_key, tpm_key = self._keys(spec.scope_name, bucket_id)

        try:
            raw_rpm, raw_tpm = await client.mget(rpm_key, tpm_key)
        except (RedisError, TimeoutError, OSError):
            return None

        rpm_used = int(raw_rpm or 0)
        tpm_used = int(raw_tpm or 0)
        return ScopeUsageSnapshot(
            scope=spec.scope_name,
            rpm_limit=spec.rpm_limit,
            rpm_used=rpm_used,
            rpm_remaining=max(0, spec.rpm_limit - rpm_used),
            tpm_limit=spec.tpm_limit,
            tpm_used=tpm_used,
            tpm_remaining=max(0, spec.tpm_limit - tpm_used),
            window_reset_seconds=ttl,
        )
