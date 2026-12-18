"""Pydantic v2 schemas for administrative rate-limit and circuit-breaker endpoints."""

from pydantic import BaseModel


class RateLimitScopeStatusSchema(BaseModel):
    """Configured limits vs. actual Redis usage for a rate-limit scope."""

    scope: str
    scope_type: str  # global | api_key | provider
    rpm_limit: int
    rpm_used: int | None
    rpm_remaining: int | None
    tpm_limit: int
    tpm_used: int | None
    tpm_remaining: int | None
    window_reset_seconds: int | None


class RateLimitsOverviewResponse(BaseModel):
    """Response for GET /admin/rate-limits."""

    redis_connected: bool
    rate_limit_enabled: bool
    window_seconds: int
    detail: str | None = None
    scopes: list[RateLimitScopeStatusSchema]


class CircuitBreakerItemSchema(BaseModel):
    """Observed Redis circuit-breaker state for a provider."""

    provider_id: str
    state: str
    failure_count: int | None
    success_count: int | None
    half_open_in_flight: int | None
    failure_threshold: int
    recovery_timeout_seconds: int
    opened_at: str | None = None
    recovery_at: str | None = None
    last_failure_at: str | None = None
    last_success_at: str | None = None
    last_failure_reason: str | None = None
    last_reset_at: str | None = None
    last_reset_by: str | None = None


class CircuitBreakersListResponse(BaseModel):
    """Response for GET /admin/circuit-breakers."""

    redis_connected: bool
    circuit_breaker_enabled: bool
    detail: str | None = None
    items: list[CircuitBreakerItemSchema]


class CircuitBreakerDetailResponse(BaseModel):
    """Response for GET /admin/circuit-breakers/{provider_id}."""

    redis_connected: bool
    circuit_breaker_enabled: bool
    item: CircuitBreakerItemSchema


class CircuitBreakerResetResponse(BaseModel):
    """Response for POST /admin/circuit-breakers/{provider_id}/reset."""

    reset: bool
    audit_persisted: bool
    audit_id: str | None = None
    item: CircuitBreakerItemSchema
