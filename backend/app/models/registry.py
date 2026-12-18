"""SQLAlchemy 2.0 ORM models for the dynamic zero-cost LLM Gateway registry."""

from datetime import datetime, timezone
import uuid

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _uuid_str() -> str:
    return str(uuid.uuid4())


class ProviderRecord(Base):
    """Database-driven provider registry entry (never stores raw API secrets)."""

    __tablename__ = "providers"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    slug: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    display_name: Mapped[str] = mapped_column(String(128), nullable=False)
    provider_type: Mapped[str] = mapped_column(String(24), nullable=False)  # local | hosted
    adapter_type: Mapped[str] = mapped_column(String(48), nullable=False)
    protocol: Mapped[str] = mapped_column(String(48), nullable=False)
    base_url: Mapped[str | None] = mapped_column(String(512), nullable=True)

    auth_required: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    credential_env_var: Mapped[str | None] = mapped_column(String(128), nullable=True)

    free_tier_eligible: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    requires_billing: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    verified_quota_info: Mapped[str | None] = mapped_column(Text, nullable=True)

    pricing_input_per_1m_usd: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    pricing_output_per_1m_usd: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    rpm_limit: Mapped[int | None] = mapped_column(Integer, nullable=True)
    tpm_limit: Mapped[int | None] = mapped_column(Integer, nullable=True)
    daily_request_limit: Mapped[int | None] = mapped_column(Integer, nullable=True)

    # Lifecycle: discovered | configured | verified | available | unavailable
    status: Mapped[str] = mapped_column(String(32), default="discovered", nullable=False)
    is_enabled: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    adapter_validated: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    discovery_source_type: Mapped[str] = mapped_column(
        String(24), default="manual", nullable=False
    )  # api | manual
    discovery_url: Mapped[str | None] = mapped_column(String(512), nullable=True)

    last_health_check_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_discovery_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_successful_sync_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False
    )

    models: Mapped[list["ModelRecord"]] = relationship(
        back_populates="provider", cascade="all, delete-orphan"
    )
    discovery_runs: Mapped[list["DiscoveryRunRecord"]] = relationship(
        back_populates="provider", cascade="all, delete-orphan"
    )
    quota_state: Mapped["QuotaStateRecord | None"] = relationship(
        back_populates="provider", cascade="all, delete-orphan", uselist=False
    )


class ModelRecord(Base):
    """Dynamic model catalog entry linked to a registered provider."""

    __tablename__ = "models"
    __table_args__ = (
        UniqueConstraint("provider_id", "model_id", name="uq_models_provider_model"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    provider_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("providers.id", ondelete="CASCADE"), nullable=False, index=True
    )
    model_id: Mapped[str] = mapped_column(String(160), nullable=False, index=True)
    display_name: Mapped[str | None] = mapped_column(String(160), nullable=True)
    capabilities: Mapped[dict[str, object]] = mapped_column(JSON, default=dict, nullable=False)
    context_window: Mapped[int | None] = mapped_column(Integer, nullable=True)
    max_output_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)

    is_available: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_deprecated: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    verification_status: Mapped[str] = mapped_column(
        String(32), default="not_verified", nullable=False, index=True
    )  # available | unavailable | deprecated | not_verified | discovery_failed
    source: Mapped[str] = mapped_column(
        String(32), default="manual_catalog", nullable=False
    )
    supports_streaming: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    supports_tools: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    input_modalities: Mapped[list[str] | None] = mapped_column(JSON, nullable=True)
    output_modalities: Mapped[list[str] | None] = mapped_column(JSON, nullable=True)
    metadata_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)

    last_verified_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False
    )

    provider: Mapped["ProviderRecord"] = relationship(back_populates="models")


class DiscoveryRunRecord(Base):
    """Audit log of scheduled or manual provider model discovery runs."""

    __tablename__ = "discovery_runs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    provider_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("providers.id", ondelete="SET NULL"), nullable=True, index=True
    )
    provider_slug: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    trigger_type: Mapped[str] = mapped_column(String(24), nullable=False)  # scheduled | manual
    status: Mapped[str] = mapped_column(String(24), nullable=False)  # completed | failed | skipped

    models_added: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    models_updated: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    models_removed: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    models_deprecated: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)

    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    provider: Mapped["ProviderRecord | None"] = relationship(back_populates="discovery_runs")


class QuotaStateRecord(Base):
    """Per-provider quota consumption and zero-paid-budget enforcement state."""

    __tablename__ = "quota_states"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    provider_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("providers.id", ondelete="CASCADE"),
        unique=True,
        nullable=False,
        index=True,
    )
    monthly_budget_usd: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    estimated_monthly_spend_usd: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    requests_today: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    prompt_tokens_total: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    completion_tokens_total: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    free_quota_exhausted: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    quota_reset_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False
    )

    provider: Mapped["ProviderRecord"] = relationship(back_populates="quota_state")
