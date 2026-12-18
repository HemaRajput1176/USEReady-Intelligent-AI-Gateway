"""SQLAlchemy 2.0 ORM models for Phase 16 versioned billing pricing, adjustments, sandbox transactions, and webhooks."""

from datetime import datetime, timezone
from decimal import Decimal
import uuid

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    JSON,
    Numeric,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _uuid_str() -> str:
    return str(uuid.uuid4())


class BillingPricingVersionRecord(Base):
    """Explicit versioned pricing schedule preserving historical invoice accuracy."""

    __tablename__ = "billing_pricing_versions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    version_tag: Mapped[str] = mapped_column(String(48), unique=True, nullable=False, index=True)
    plan_slug: Mapped[str | None] = mapped_column(String(48), nullable=True, index=True)
    currency: Mapped[str] = mapped_column(String(8), default="USD", nullable=False)
    subscription_price: Mapped[Decimal] = mapped_column(
        Numeric(12, 4), default=Decimal("0.0000"), nullable=False
    )
    included_requests: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    included_tokens: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    price_per_1k_requests: Mapped[Decimal] = mapped_column(
        Numeric(12, 6), default=Decimal("0.000000"), nullable=False
    )
    price_per_1k_input_tokens: Mapped[Decimal] = mapped_column(
        Numeric(12, 6), default=Decimal("0.000000"), nullable=False
    )
    price_per_1k_output_tokens: Mapped[Decimal] = mapped_column(
        Numeric(12, 6), default=Decimal("0.000000"), nullable=False
    )
    tax_rate_pct: Mapped[Decimal] = mapped_column(
        Numeric(6, 4), default=Decimal("0.0000"), nullable=False
    )
    provider_model_rates: Mapped[dict[str, object]] = mapped_column(
        JSON, default=dict, nullable=False
    )
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False, index=True)
    is_sandbox_catalog: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    effective_from: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )
    effective_until: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_by_user_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )


class BillingAdjustmentRecord(Base):
    """Auditable credit, debit, or usage-correction entry tied to an invoice."""

    __tablename__ = "billing_adjustments"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    invoice_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("billing_invoices.id", ondelete="CASCADE"), nullable=False, index=True
    )
    organization_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    adjustment_type: Mapped[str] = mapped_column(
        String(32), default="credit", nullable=False
    )  # credit | debit | usage_correction
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 4), nullable=False)
    reason: Mapped[str] = mapped_column(String(256), nullable=False)
    actor_subject: Mapped[str] = mapped_column(String(120), nullable=False)
    actor_user_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )


class PaymentTransactionRecord(Base):
    """Sandbox payment transaction ledger (never stores card numbers, CVVs, or live charges)."""

    __tablename__ = "billing_transactions"
    __table_args__ = (
        UniqueConstraint("organization_id", "idempotency_key", name="uq_billing_tx_org_idemp"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    organization_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    invoice_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("billing_invoices.id", ondelete="CASCADE"), nullable=False, index=True
    )
    provider: Mapped[str] = mapped_column(String(32), default="sandbox", nullable=False)
    payment_reference: Mapped[str] = mapped_column(
        String(64), unique=True, nullable=False, index=True
    )
    idempotency_key: Mapped[str | None] = mapped_column(String(80), nullable=True)
    mode: Mapped[str] = mapped_column(String(16), default="SANDBOX", nullable=False)
    currency: Mapped[str] = mapped_column(String(8), default="USD", nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 4), nullable=False)
    # INITIATED | PENDING | SUCCEEDED | FAILED | CANCELED
    status: Mapped[str] = mapped_column(String(24), default="INITIATED", nullable=False, index=True)
    simulation_outcome: Mapped[str | None] = mapped_column(String(32), nullable=True)
    failure_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    failure_reason: Mapped[str | None] = mapped_column(String(240), nullable=True)
    metadata_json: Mapped[dict[str, object]] = mapped_column(
        "metadata", JSON, default=dict, nullable=False
    )
    created_by_user_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class BillingWebhookEventRecord(Base):
    """Idempotent sandbox webhook event deduplication table."""

    __tablename__ = "billing_webhook_events"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    event_id: Mapped[str] = mapped_column(String(96), unique=True, nullable=False, index=True)
    event_type: Mapped[str] = mapped_column(String(48), nullable=False)
    provider: Mapped[str] = mapped_column(String(32), default="sandbox", nullable=False)
    signature_verified: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    transaction_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    invoice_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    payload_summary: Mapped[dict[str, object]] = mapped_column(JSON, default=dict, nullable=False)
    processed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )
