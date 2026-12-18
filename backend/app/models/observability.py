"""SQLAlchemy 2.0 ORM models for persistent gateway requests and provider attempts."""

from datetime import datetime, timezone
import uuid

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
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


class GatewayRequest(Base):
    """Persistent audit record for an actual gateway API request."""

    __tablename__ = "gateway_requests"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    request_id: Mapped[str] = mapped_column(
        String(64), unique=True, nullable=False, index=True
    )
    correlation_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    organization_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("organizations.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    user_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    api_key_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)

    requested_model: Mapped[str] = mapped_column(String(160), nullable=False, index=True)
    selected_provider: Mapped[str | None] = mapped_column(
        String(64), nullable=True, index=True
    )
    provider_request_id: Mapped[str | None] = mapped_column(String(128), nullable=True)

    # succeeded | failed | rejected
    status: Mapped[str] = mapped_column(String(24), nullable=False, index=True)
    http_status_code: Mapped[int] = mapped_column(Integer, nullable=False)

    requested_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False, index=True
    )
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    total_duration_ms: Mapped[float | None] = mapped_column(Float, nullable=True)

    # Usage fields remain NULL when upstream provider does not report usage
    input_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    output_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    total_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    usage_reported: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    actual_cost_usd: Mapped[float | None] = mapped_column(Float, nullable=True)

    error_category: Mapped[str | None] = mapped_column(
        String(64), nullable=True, index=True
    )
    sanitized_error_message: Mapped[str | None] = mapped_column(Text, nullable=True)

    retry_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    fallback_triggered: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    fallback_from_provider: Mapped[str | None] = mapped_column(String(64), nullable=True)
    is_streaming: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    attempts: Mapped[list["ProviderAttempt"]] = relationship(
        back_populates="gateway_request",
        cascade="all, delete-orphan",
        order_by="ProviderAttempt.attempt_sequence",
    )


class ProviderAttempt(Base):
    """Persistent execution attempt record supporting multi-attempt failover history."""

    __tablename__ = "provider_attempts"
    __table_args__ = (
        UniqueConstraint(
            "gateway_request_id",
            "attempt_sequence",
            name="uq_provider_attempts_request_sequence",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    gateway_request_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("gateway_requests.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    request_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    provider_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("providers.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    provider_slug: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    model_id: Mapped[str] = mapped_column(String(160), nullable=False, index=True)

    attempt_sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    attempted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False, index=True
    )
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    duration_ms: Mapped[float | None] = mapped_column(Float, nullable=True)

    # succeeded | failed | timed_out | rate_limited
    status: Mapped[str] = mapped_column(String(24), nullable=False, index=True)
    http_status_code: Mapped[int | None] = mapped_column(Integer, nullable=True)
    failure_category: Mapped[str | None] = mapped_column(String(64), nullable=True)
    sanitized_failure_reason: Mapped[str | None] = mapped_column(Text, nullable=True)

    fallback_triggered: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    succeeded: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    provider_request_id: Mapped[str | None] = mapped_column(String(128), nullable=True)

    gateway_request: Mapped["GatewayRequest"] = relationship(back_populates="attempts")
