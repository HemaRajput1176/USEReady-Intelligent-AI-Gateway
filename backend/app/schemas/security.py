"""Pydantic schemas for virtual API key lifecycle and admin audit history."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class ApiKeyCreateRequestSchema(BaseModel):
    """Request payload for issuing a virtual gateway or admin API key."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(..., min_length=2, max_length=100)
    role: Literal["gateway", "admin"] = "gateway"
    rpm_limit: int | None = Field(default=None, ge=1, le=10000)
    tpm_limit: int | None = Field(default=None, ge=100, le=10_000_000)
    expires_in_days: int | None = Field(default=None, ge=1, le=365)


class ApiKeySummarySchema(BaseModel):
    """Masked representation of a persisted virtual API key (never contains secrets or hashes)."""

    key_id: str
    name: str
    key_prefix: str
    role: str
    is_active: bool
    rpm_limit: int | None = None
    tpm_limit: int | None = None
    created_by: str
    revoked_by: str | None = None
    created_at: datetime
    expires_at: datetime | None = None
    last_used_at: datetime | None = None
    revoked_at: datetime | None = None


class ApiKeyCreateResponseSchema(BaseModel):
    """Returned once upon key creation; plaintext key is never stored or returned again."""

    api_key: str
    item: ApiKeySummarySchema


class ApiKeyListResponseSchema(BaseModel):
    """List response for virtual API keys."""

    database_connected: bool
    total: int
    items: list[ApiKeySummarySchema]


class ApiKeyRevokeResponseSchema(BaseModel):
    """Confirmation of virtual API key revocation."""

    revoked: bool
    audit_persisted: bool
    item: ApiKeySummarySchema


class AdminAuditLogItemSchema(BaseModel):
    """Sanitized administrative audit log entry."""

    id: str
    action: str
    target_type: str
    target_id: str
    actor_subject: str
    actor_key_id: str | None = None
    request_id: str
    detail: str | None = None
    created_at: datetime


class AdminAuditLogListResponseSchema(BaseModel):
    """Paginated administrative audit log response."""

    database_connected: bool
    total: int
    limit: int
    offset: int
    items: list[AdminAuditLogItemSchema]
