"""SQLAlchemy 2.0 ORM model for persisted zero-paid-compatible routing policies."""

from datetime import datetime, timezone
import uuid

from sqlalchemy import Boolean, DateTime, ForeignKey, JSON, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _uuid_str() -> str:
    return str(uuid.uuid4())


class RoutingPolicyRecord(Base):
    """Persisted intelligent routing and ordered cross-provider fallback rule."""

    __tablename__ = "routing_policies"
    __table_args__ = (
        UniqueConstraint("organization_id", "name", name="uq_routing_policies_org_name"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    organization_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    name: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    model_pattern: Mapped[str] = mapped_column(String(160), nullable=False, index=True)
    strategy: Mapped[str] = mapped_column(String(24), default="priority", nullable=False)
    provider_priority: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    fallback_models: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False, index=True)
    created_by: Mapped[str] = mapped_column(String(64), default="admin", nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False
    )
