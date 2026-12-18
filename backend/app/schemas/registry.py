"""Pydantic schemas for database-driven provider, model, discovery, and quota endpoints."""

from datetime import datetime
from typing import Generic, TypeVar

from pydantic import BaseModel

T = TypeVar("T")


class ProviderRegistryItemSchema(BaseModel):
    """Credential-free representation of a registered provider."""

    id: str
    slug: str
    display_name: str
    provider_type: str
    adapter_type: str
    protocol: str
    base_url: str | None
    auth_required: bool
    credential_env_var: str | None
    free_tier_eligible: bool
    requires_billing: bool
    verified_quota_info: str | None
    rpm_limit: int | None
    tpm_limit: int | None
    daily_request_limit: int | None
    status: str
    is_enabled: bool
    adapter_validated: bool
    discovery_source_type: str
    last_health_check_at: datetime | None
    last_discovery_at: datetime | None
    last_successful_sync_at: datetime | None = None
    last_error: str | None


class ModelRegistryItemSchema(BaseModel):
    """Dynamic model catalog entry returned by the registry."""

    id: str
    provider_slug: str
    model_id: str
    display_name: str | None
    capabilities: dict[str, object]
    context_window: int | None
    max_output_tokens: int | None
    is_available: bool
    is_deprecated: bool
    verification_status: str = "not_verified"
    source: str = "manual_catalog"
    supports_streaming: bool | None = None
    supports_tools: bool | None = None
    input_modalities: list[str] | None = None
    output_modalities: list[str] | None = None
    last_verified_at: datetime | None


class DiscoveryRunItemSchema(BaseModel):
    """Historical discovery execution record."""

    id: str
    provider_slug: str
    trigger_type: str
    status: str
    models_added: int
    models_updated: int
    models_removed: int
    models_deprecated: int
    error_message: str | None
    started_at: datetime
    completed_at: datetime | None


class QuotaGuardrailItemSchema(BaseModel):
    """Per-provider quota consumption and zero-paid-budget guardrail state."""

    provider_slug: str
    provider_name: str
    free_tier_eligible: bool
    requires_billing: bool
    monthly_budget_usd: float
    estimated_monthly_spend_usd: float
    requests_today: int
    prompt_tokens_total: int = 0
    completion_tokens_total: int = 0
    daily_request_limit: int | None
    rpm_limit: int | None
    tpm_limit: int | None
    free_quota_exhausted: bool
    updated_at: datetime


class RegistryListResponse(BaseModel, Generic[T]):
    """Envelope clearly distinguishing database connectivity from empty results."""

    database_connected: bool
    data_source: str  # persisted | unavailable
    detail: str | None = None
    total: int | None = None
    limit: int | None = None
    offset: int | None = None
    items: list[T]


class ProviderDiscoveryOutcomeSchema(BaseModel):
    """Per-provider result returned by manual or scheduled discovery cycle."""

    provider_slug: str
    status: str
    models_added: int
    models_updated: int
    models_deprecated: int
    error_message: str | None = None


class DiscoveryRefreshResponse(BaseModel):
    """Response returned by POST /admin/discovery/refresh."""

    status: str
    database_connected: bool
    discovery_interval_minutes: int
    audit_persisted: bool = False
    detail: str
    results: list[ProviderDiscoveryOutcomeSchema] = []


class DiscoveryStatusResponse(BaseModel):
    """Response returned by GET /admin/discovery/status."""

    enabled: bool
    running: bool
    in_progress: bool
    interval_minutes: int
    last_run_at: datetime | None
    next_scheduled_run_at: datetime | None
    redis_lock_available: bool
    database_connected: bool
