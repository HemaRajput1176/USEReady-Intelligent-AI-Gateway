"""Pydantic v2 response schemas for request logs, provider attempts, failovers, and usage."""

from datetime import datetime
from typing import Generic, TypeVar

from pydantic import BaseModel

T = TypeVar("T")


class ProviderAttemptSchema(BaseModel):
    """Chronological provider execution attempt record."""

    id: str
    request_id: str
    provider_id: str | None
    provider_slug: str
    model_id: str
    attempt_sequence: int
    attempted_at: datetime
    completed_at: datetime | None
    duration_ms: float | None
    status: str
    http_status_code: int | None
    failure_category: str | None
    sanitized_failure_reason: str | None
    fallback_triggered: bool
    succeeded: bool
    provider_request_id: str | None = None


class GatewayRequestSummarySchema(BaseModel):
    """Sanitized request summary row returned by GET /v1/requests."""

    id: str
    request_id: str
    correlation_id: str
    api_key_id: str | None
    requested_model: str
    selected_provider: str | None
    provider_request_id: str | None = None
    status: str
    http_status_code: int
    requested_at: datetime
    completed_at: datetime | None
    total_duration_ms: float | None
    input_tokens: int | None
    output_tokens: int | None
    total_tokens: int | None
    usage_reported: bool
    actual_cost_usd: float | None
    error_category: str | None
    sanitized_error_message: str | None
    retry_count: int
    fallback_triggered: bool
    fallback_from_provider: str | None
    is_streaming: bool


class GatewayRequestDetailSchema(GatewayRequestSummarySchema):
    """Complete sanitized request record with associated provider attempts."""

    attempts: list[ProviderAttemptSchema]


class PaginatedObservabilityResponse(BaseModel, Generic[T]):
    """Paginated response distinguishing DB connectivity from empty results."""

    database_connected: bool
    data_source: str  # persisted | unavailable
    detail: str | None = None
    total: int
    limit: int
    offset: int
    items: list[T]


class RequestDetailResponse(BaseModel):
    """Envelope for GET /v1/requests/{request_id}."""

    database_connected: bool
    data_source: str
    item: GatewayRequestDetailSchema


class ProviderAttemptsResponse(BaseModel):
    """Envelope for GET /v1/requests/{request_id}/attempts."""

    database_connected: bool
    data_source: str
    request_id: str
    items: list[ProviderAttemptSchema]


class UsageBreakdownItemSchema(BaseModel):
    """Aggregated usage slice by provider, model, day, or month."""

    key: str
    total_requests: int
    successful_requests: int
    failed_requests: int
    requests_with_reported_usage: int
    requests_without_reported_usage: int
    input_tokens: int | None
    output_tokens: int | None
    total_tokens: int | None
    reported_cost_usd: float | None
    avg_duration_ms: float | None = None


class UsageAggregationSchema(BaseModel):
    """Aggregated usage metrics distinguishing unavailable usage from genuine zero."""

    total_requests: int
    successful_requests: int
    failed_requests: int
    requests_with_reported_usage: int
    requests_without_reported_usage: int
    total_input_tokens: int | None
    total_output_tokens: int | None
    total_tokens: int | None
    total_reported_cost_usd: float | None
    avg_duration_ms: float | None = None
    by_provider: list[UsageBreakdownItemSchema]
    by_model: list[UsageBreakdownItemSchema]
    daily: list[UsageBreakdownItemSchema]
    monthly: list[UsageBreakdownItemSchema]


class UsageResponse(BaseModel):
    """Envelope for GET /v1/usage."""

    database_connected: bool
    data_source: str
    detail: str | None = None
    usage: UsageAggregationSchema
