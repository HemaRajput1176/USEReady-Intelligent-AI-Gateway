"""Add Phase 16 versioned billing pricing, itemized invoices, adjustments, sandbox payment transactions, and webhook deduplication.

Revision ID: 0012_commercial_billing_metering
Revises: 0011_email_delivery_onboarding
Create Date: 2026-12-17 12:48:00
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0012_commercial_billing_metering"
down_revision: Union[str, Sequence[str], None] = "0011_email_delivery_onboarding"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "billing_pricing_versions",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("version_tag", sa.String(length=48), nullable=False, unique=True),
        sa.Column("plan_slug", sa.String(length=48), nullable=True),
        sa.Column("currency", sa.String(length=8), nullable=False, server_default="USD"),
        sa.Column(
            "subscription_price",
            sa.Numeric(12, 4),
            nullable=False,
            server_default="0.0000",
        ),
        sa.Column("included_requests", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("included_tokens", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column(
            "price_per_1k_requests",
            sa.Numeric(12, 6),
            nullable=False,
            server_default="0.000000",
        ),
        sa.Column(
            "price_per_1k_input_tokens",
            sa.Numeric(12, 6),
            nullable=False,
            server_default="0.000000",
        ),
        sa.Column(
            "price_per_1k_output_tokens",
            sa.Numeric(12, 6),
            nullable=False,
            server_default="0.000000",
        ),
        sa.Column("tax_rate_pct", sa.Numeric(6, 4), nullable=False, server_default="0.0000"),
        sa.Column("provider_model_rates", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("is_sandbox_catalog", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("effective_from", sa.DateTime(timezone=True), nullable=False),
        sa.Column("effective_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by_user_id", sa.String(length=36), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_billing_pricing_version_tag", "billing_pricing_versions", ["version_tag"])
    op.create_index("ix_billing_pricing_plan_slug", "billing_pricing_versions", ["plan_slug"])
    op.create_index("ix_billing_pricing_is_active", "billing_pricing_versions", ["is_active"])

    conn = op.get_bind()
    if conn.dialect.name == "postgresql":
        conn.execute(
            sa.text(
                "ALTER TABLE billing_invoices DROP CONSTRAINT IF EXISTS billing_invoices_idempotency_key_key"
            )
        )

    op.add_column(
        "billing_invoices",
        sa.Column(
            "pricing_version_id",
            sa.String(length=36),
            sa.ForeignKey("billing_pricing_versions.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.add_column(
        "billing_invoices",
        sa.Column("billing_period_key", sa.String(length=7), nullable=True),
    )
    op.add_column(
        "billing_invoices",
        sa.Column("currency", sa.String(length=8), nullable=False, server_default="USD"),
    )
    op.add_column(
        "billing_invoices",
        sa.Column("plan_slug", sa.String(length=48), nullable=True),
    )
    op.add_column(
        "billing_invoices",
        sa.Column("reported_input_tokens", sa.BigInteger(), nullable=False, server_default="0"),
    )
    op.add_column(
        "billing_invoices",
        sa.Column("reported_output_tokens", sa.BigInteger(), nullable=False, server_default="0"),
    )
    op.add_column(
        "billing_invoices",
        sa.Column("unavailable_token_requests", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column(
        "billing_invoices",
        sa.Column("billable_requests", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column(
        "billing_invoices",
        sa.Column("billable_tokens", sa.BigInteger(), nullable=False, server_default="0"),
    )
    op.add_column(
        "billing_invoices",
        sa.Column(
            "subscription_amount", sa.Numeric(12, 4), nullable=False, server_default="0.0000"
        ),
    )
    op.add_column(
        "billing_invoices",
        sa.Column("usage_amount", sa.Numeric(12, 4), nullable=False, server_default="0.0000"),
    )
    op.add_column(
        "billing_invoices",
        sa.Column(
            "adjustments_amount", sa.Numeric(12, 4), nullable=False, server_default="0.0000"
        ),
    )
    op.add_column(
        "billing_invoices",
        sa.Column("tax_rate_pct", sa.Numeric(6, 4), nullable=False, server_default="0.0000"),
    )
    op.add_column(
        "billing_invoices",
        sa.Column("tax_amount", sa.Numeric(12, 4), nullable=False, server_default="0.0000"),
    )
    op.add_column(
        "billing_invoices",
        sa.Column("total_amount", sa.Numeric(12, 4), nullable=False, server_default="0.0000"),
    )
    op.add_column(
        "billing_invoices",
        sa.Column("pricing_available", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.add_column(
        "billing_invoices",
        sa.Column("pricing_snapshot", sa.JSON(), nullable=False, server_default="{}"),
    )
    op.add_column(
        "billing_invoices",
        sa.Column("line_items", sa.JSON(), nullable=False, server_default="[]"),
    )
    op.add_column(
        "billing_invoices",
        sa.Column("due_date", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "billing_invoices",
        sa.Column("issued_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "billing_invoices",
        sa.Column("paid_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "billing_invoices",
        sa.Column("voided_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_billing_invoices_pricing_ver", "billing_invoices", ["pricing_version_id"])
    op.create_index("ix_billing_invoices_period_key", "billing_invoices", ["billing_period_key"])
    op.create_index("ix_billing_invoices_status", "billing_invoices", ["status"])
    op.create_unique_constraint(
        "uq_billing_invoices_org_idemp",
        "billing_invoices",
        ["organization_id", "idempotency_key"],
    )

    op.create_table(
        "billing_adjustments",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column(
            "invoice_id",
            sa.String(length=36),
            sa.ForeignKey("billing_invoices.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "organization_id",
            sa.String(length=36),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("adjustment_type", sa.String(length=32), nullable=False, server_default="credit"),
        sa.Column("amount", sa.Numeric(12, 4), nullable=False),
        sa.Column("reason", sa.String(length=256), nullable=False),
        sa.Column("actor_subject", sa.String(length=120), nullable=False),
        sa.Column("actor_user_id", sa.String(length=36), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_billing_adj_invoice_id", "billing_adjustments", ["invoice_id"])
    op.create_index("ix_billing_adj_org_id", "billing_adjustments", ["organization_id"])

    op.create_table(
        "billing_transactions",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column(
            "organization_id",
            sa.String(length=36),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "invoice_id",
            sa.String(length=36),
            sa.ForeignKey("billing_invoices.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("provider", sa.String(length=32), nullable=False, server_default="sandbox"),
        sa.Column("payment_reference", sa.String(length=64), nullable=False, unique=True),
        sa.Column("idempotency_key", sa.String(length=80), nullable=True),
        sa.Column("mode", sa.String(length=16), nullable=False, server_default="SANDBOX"),
        sa.Column("currency", sa.String(length=8), nullable=False, server_default="USD"),
        sa.Column("amount", sa.Numeric(12, 4), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="INITIATED"),
        sa.Column("simulation_outcome", sa.String(length=32), nullable=True),
        sa.Column("failure_code", sa.String(length=64), nullable=True),
        sa.Column("failure_reason", sa.String(length=240), nullable=True),
        sa.Column("metadata", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column("created_by_user_id", sa.String(length=36), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("organization_id", "idempotency_key", name="uq_billing_tx_org_idemp"),
    )
    op.create_index("ix_billing_tx_org_id", "billing_transactions", ["organization_id"])
    op.create_index("ix_billing_tx_invoice_id", "billing_transactions", ["invoice_id"])
    op.create_index("ix_billing_tx_ref", "billing_transactions", ["payment_reference"])
    op.create_index("ix_billing_tx_status", "billing_transactions", ["status"])

    op.create_table(
        "billing_webhook_events",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("event_id", sa.String(length=96), nullable=False, unique=True),
        sa.Column("event_type", sa.String(length=48), nullable=False),
        sa.Column("provider", sa.String(length=32), nullable=False, server_default="sandbox"),
        sa.Column("signature_verified", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("transaction_id", sa.String(length=36), nullable=True),
        sa.Column("invoice_id", sa.String(length=36), nullable=True),
        sa.Column("payload_summary", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column("processed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_billing_wh_event_id", "billing_webhook_events", ["event_id"])
    op.create_index("ix_billing_wh_tx_id", "billing_webhook_events", ["transaction_id"])
    op.create_index("ix_billing_wh_invoice_id", "billing_webhook_events", ["invoice_id"])


def downgrade() -> None:
    op.drop_table("billing_webhook_events")
    op.drop_table("billing_transactions")
    op.drop_table("billing_adjustments")

    op.drop_constraint("uq_billing_invoices_org_idemp", "billing_invoices", type_="unique")
    op.drop_index("ix_billing_invoices_status", table_name="billing_invoices")
    op.drop_index("ix_billing_invoices_period_key", table_name="billing_invoices")
    op.drop_index("ix_billing_invoices_pricing_ver", table_name="billing_invoices")

    for col in (
        "voided_at",
        "paid_at",
        "issued_at",
        "due_date",
        "line_items",
        "pricing_snapshot",
        "pricing_available",
        "total_amount",
        "tax_amount",
        "tax_rate_pct",
        "adjustments_amount",
        "usage_amount",
        "subscription_amount",
        "billable_tokens",
        "billable_requests",
        "unavailable_token_requests",
        "reported_output_tokens",
        "reported_input_tokens",
        "plan_slug",
        "currency",
        "billing_period_key",
        "pricing_version_id",
    ):
        op.drop_column("billing_invoices", col)

    op.drop_table("billing_pricing_versions")
