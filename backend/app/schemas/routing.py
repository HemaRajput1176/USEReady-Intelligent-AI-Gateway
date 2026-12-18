"""Pydantic v2 schemas for persistent routing and fallback policy CRUD."""

from datetime import datetime
from typing import Any, Literal
import re

from pydantic import BaseModel, ConfigDict, Field, field_validator

_SAFE_SLUG_RE = re.compile(r"^[a-z0-9_\-]{1,64}$")
_SAFE_MODEL_PATTERN_RE = re.compile(r"^(\*|[A-Za-z0-9._:/\-]{1,160})$")


class RoutingPolicyWriteSchema(BaseModel):
    """Create or update request payload for a gateway routing policy."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(..., min_length=2, max_length=100)
    model_pattern: str = Field(..., min_length=1, max_length=160)
    strategy: Literal["priority", "latency", "cost", "zero_cost_local"] = "priority"
    provider_priority: list[str] = Field(default_factory=list, max_length=10)
    fallback_models: list[str] = Field(default_factory=list, max_length=10)
    is_active: bool = True

    @field_validator("model_pattern")
    @classmethod
    def validate_model_pattern(cls, value: str) -> str:
        cleaned = value.strip()
        if not _SAFE_MODEL_PATTERN_RE.match(cleaned):
            raise ValueError("model_pattern must be '*' or a valid model identifier.")
        return cleaned

    @field_validator("provider_priority")
    @classmethod
    def validate_provider_priority(cls, values: list[str]) -> list[str]:
        cleaned: list[str] = []
        for item in values:
            slug = item.strip().lower()
            if not _SAFE_SLUG_RE.match(slug):
                raise ValueError(f"Invalid provider slug: {item!r}")
            if slug not in cleaned:
                cleaned.append(slug)
        return cleaned

    @field_validator("fallback_models")
    @classmethod
    def validate_fallback_models(cls, values: list[str]) -> list[str]:
        cleaned: list[str] = []
        for item in values:
            m = item.strip()
            if not m or m == "*" or not _SAFE_MODEL_PATTERN_RE.match(m):
                raise ValueError(f"Invalid fallback model identifier: {item!r}")
            if m not in cleaned:
                cleaned.append(m)
        return cleaned


class RoutingPolicyItemSchema(BaseModel):
    """Serialized database routing policy record."""

    id: str
    name: str
    model_pattern: str
    strategy: str
    provider_priority: list[str]
    fallback_models: list[str]
    is_active: bool
    created_by: str
    created_at: datetime
    updated_at: datetime


class RoutingPolicyListResponseSchema(BaseModel):
    """List response for routing policies and runtime fallback defaults."""

    database_connected: bool
    default_fallback_model: str | None = None
    items: list[RoutingPolicyItemSchema]


class RoutingPolicyDeleteResponseSchema(BaseModel):
    """Deletion confirmation for a routing policy."""

    deleted: bool
    audit_persisted: bool
    id: str


class RoutingSimulateRequestSchema(BaseModel):
    """Safe read-only routing evaluation request."""

    model: str = Field(..., min_length=1, max_length=160)
    policy_id: str | None = None
    simulate_unavailable_providers: list[str] = Field(default_factory=list, max_length=10)


class RoutingSimulateResponseSchema(BaseModel):
    """Deterministic routing evaluation trace without executing live provider calls."""

    requested_model: str
    matching_policy_id: str | None = None
    matching_policy_name: str | None = None
    policy_selection_reason: str
    selected_strategy: str
    primary_provider: str | None = None
    provider_checks: list[dict[str, Any]]
    fallback_chain: list[dict[str, Any]]
    final_route: dict[str, Any] | None = None
    environment_fallback_active: bool
    default_fallback_model: str | None = None
    zero_paid_enforced: bool


class RoutingDiagnosticsResponseSchema(BaseModel):
    """Real persisted routing audit events and request routing decisions."""

    database_connected: bool
    audit_events: list[dict[str, Any]]
    recent_decisions: list[dict[str, Any]]
