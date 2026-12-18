"""Pydantic schemas for gateway health and policy reporting."""

from typing import Literal

from pydantic import BaseModel


class DependencyStatusSchema(BaseModel):
    """Connectivity status for an infrastructure dependency."""

    configured: bool
    status: Literal["connected", "not_configured", "unreachable"]
    detail: str | None = None


class DependenciesSummarySchema(BaseModel):
    """Infrastructure dependencies tracked by the gateway."""

    postgresql: DependencyStatusSchema
    redis: DependencyStatusSchema


class PolicySummarySchema(BaseModel):
    """Zero-paid-API and provider configuration summary."""

    zero_paid_api_policy: bool
    allow_paid_providers: bool
    monthly_spend_cap_usd: float
    configured_providers: int
    total_supported_providers: int


class HealthResponseSchema(BaseModel):
    """Response payload for GET /health."""

    status: Literal["healthy", "degraded"]
    service: str
    version: str
    environment: str
    phase: str
    timestamp: str
    dependencies: DependenciesSummarySchema
    policy: PolicySummarySchema


class OperationsSummarySchema(BaseModel):
    """Non-secret operational subsystem flags surfaced on GET /ready."""

    require_auth: bool
    billing_mode: str
    live_payments_enabled: bool
    email_enabled: bool
    discovery_enabled: bool
    ollama_enabled: bool
    groq_enabled: bool
    gemini_enabled: bool


class ReadinessResponseSchema(BaseModel):
    """Response payload for GET /ready (returns HTTP 503 when not ready)."""

    ready: bool
    status: Literal["ready", "degraded"]
    service: str
    version: str
    environment: str
    timestamp: str
    dependencies: DependenciesSummarySchema
    policy: PolicySummarySchema
    operations: OperationsSummarySchema
