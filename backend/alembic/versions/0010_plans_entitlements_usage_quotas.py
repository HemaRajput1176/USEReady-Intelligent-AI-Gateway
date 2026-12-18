"""Add Phase 14 plan entitlements, subscription history, usage periods, and idempotent usage ledger.

Revision ID: 0010_plans_entitlements_usage_quotas
Revises: 0009_tenant_byok_lifecycle
Create Date: 2026-12-17 11:35:00
"""

import json
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0010_plans_entitlements_usage_quotas"
down_revision: Union[str, Sequence[str], None] = "0009_tenant_byok_lifecycle"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


_PLAN_BACKFILL: dict[str, dict[str, object]] = {
    "free": {
        "description": "Evaluation tier strictly scoped to zero-paid local Ollama and eligible free hosted models.",
        "max_workspaces": 1,
        "max_concurrent_requests": 2,
        "feature_flags": {
            "streaming": True,
            "byok": True,
            "custom_routing": False,
            "failover": True,
            "analytics_export": False,
            "audit_logs": True,
            "team_rbac": False,
            "priority_support": False,
        },
    },
    "starter": {
        "description": "Small team tier with custom routing strategies, RBAC roles, and expanded monthly quotas.",
        "max_workspaces": 3,
        "max_concurrent_requests": 5,
        "feature_flags": {
            "streaming": True,
            "byok": True,
            "custom_routing": True,
            "failover": True,
            "analytics_export": False,
            "audit_logs": True,
            "team_rbac": True,
            "priority_support": False,
        },
    },
    "pro": {
        "description": "Production evaluation tier supporting cost-optimized routing, analytics exports, and high RPM/TPM.",
        "max_workspaces": 10,
        "max_concurrent_requests": 15,
        "feature_flags": {
            "streaming": True,
            "byok": True,
            "custom_routing": True,
            "failover": True,
            "analytics_export": True,
            "audit_logs": True,
            "team_rbac": True,
            "priority_support": False,
        },
    },
    "team": {
        "description": "Collaborative multi-team tier with high concurrency caps and dedicated sandbox metering.",
        "max_workspaces": 25,
        "max_concurrent_requests": 30,
        "feature_flags": {
            "streaming": True,
            "byok": True,
            "custom_routing": True,
            "failover": True,
            "analytics_export": True,
            "audit_logs": True,
            "team_rbac": True,
            "priority_support": True,
        },
    },
    "enterprise": {
        "description": "Dedicated enterprise gateway governance with high concurrency, 2-year retention, and configurable quotas.",
        "max_workspaces": None,
        "max_concurrent_requests": 60,
        "feature_flags": {
            "streaming": True,
            "byok": True,
            "custom_routing": True,
            "failover": True,
            "analytics_export": True,
            "audit_logs": True,
            "team_rbac": True,
            "priority_support": True,
        },
    },
}


def upgrade() -> None:
    op.add_column(
        "saas_plans",
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
    )
    op.add_column(
        "saas_plans",
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
    )
    op.add_column(
        "saas_plans",
        sa.Column("plan_version", sa.Integer(), nullable=False, server_default="1"),
    )
    op.add_column(
        "saas_plans",
        sa.Column("max_workspaces", sa.Integer(), nullable=True, server_default="1"),
    )
    op.add_column(
        "saas_plans",
        sa.Column("max_concurrent_requests", sa.Integer(), nullable=False, server_default="2"),
    )
    op.add_column(
        "saas_plans",
        sa.Column("allowed_providers", sa.JSON(), nullable=False, server_default="[]"),
    )
    op.add_column(
        "saas_plans",
        sa.Column("allowed_models", sa.JSON(), nullable=False, server_default="[]"),
    )
    op.add_column(
        "saas_plans",
        sa.Column("feature_flags", sa.JSON(), nullable=False, server_default="{}"),
    )
    op.add_column(
        "saas_plans",
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
    )
    op.create_index("ix_saas_plans_is_active", "saas_plans", ["is_active"])

    conn = op.get_bind()
    for slug, meta in _PLAN_BACKFILL.items():
        conn.execute(
            sa.text(
                "UPDATE saas_plans "
                "SET description = :description, "
                "max_workspaces = :max_workspaces, "
                "max_concurrent_requests = :max_concurrent_requests, "
                "feature_flags = CAST(:feature_flags AS json) "
                "WHERE slug = :slug"
            ),
            {
                "slug": slug,
                "description": meta["description"],
                "max_workspaces": meta["max_workspaces"],
                "max_concurrent_requests": meta["max_concurrent_requests"],
                "feature_flags": json.dumps(meta["feature_flags"]),
            },
        )

    op.add_column(
        "organization_subscriptions",
        sa.Column(
            "effective_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
    )
    op.add_column(
        "organization_subscriptions",
        sa.Column("grace_period_end", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "organization_subscriptions",
        sa.Column("canceled_at", sa.DateTime(timezone=True), nullable=True),
    )

    op.create_table(
        "organization_subscription_history",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column(
            "organization_id",
            sa.String(length=36),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "subscription_id",
            sa.String(length=36),
            sa.ForeignKey("organization_subscriptions.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("previous_plan_id", sa.String(length=36), nullable=True),
        sa.Column("previous_plan_slug", sa.String(length=48), nullable=True),
        sa.Column("new_plan_id", sa.String(length=36), nullable=True),
        sa.Column("new_plan_slug", sa.String(length=48), nullable=True),
        sa.Column("previous_status", sa.String(length=24), nullable=True),
        sa.Column("new_status", sa.String(length=24), nullable=False),
        sa.Column("changed_by_user_id", sa.String(length=36), nullable=True),
        sa.Column("actor_subject", sa.String(length=120), nullable=False),
        sa.Column("reason", sa.String(length=256), nullable=True),
        sa.Column("effective_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_org_sub_history_org_id",
        "organization_subscription_history",
        ["organization_id"],
    )
    op.create_index(
        "ix_org_sub_history_sub_id",
        "organization_subscription_history",
        ["subscription_id"],
    )

    op.create_table(
        "organization_usage_periods",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column(
            "organization_id",
            sa.String(length=36),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("period_key", sa.String(length=7), nullable=False),
        sa.Column("period_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("period_end", sa.DateTime(timezone=True), nullable=False),
        sa.Column("requests_used", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("requests_reserved", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("input_tokens", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("output_tokens", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("total_tokens", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("tokens_reserved", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column(
            "unavailable_token_requests", sa.Integer(), nullable=False, server_default="0"
        ),
        sa.Column("in_flight_requests", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_reconciled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("organization_id", "period_key", name="uq_org_usage_period"),
    )
    op.create_index(
        "ix_org_usage_periods_org_id",
        "organization_usage_periods",
        ["organization_id"],
    )
    op.create_index(
        "ix_org_usage_periods_period_key",
        "organization_usage_periods",
        ["period_key"],
    )

    op.create_table(
        "organization_usage_ledger",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column(
            "organization_id",
            sa.String(length=36),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("api_key_id", sa.String(length=64), nullable=True),
        sa.Column("user_id", sa.String(length=36), nullable=True),
        sa.Column("request_id", sa.String(length=64), nullable=False),
        sa.Column("period_key", sa.String(length=7), nullable=False),
        sa.Column("provider", sa.String(length=64), nullable=True),
        sa.Column("model", sa.String(length=160), nullable=False),
        sa.Column("request_status", sa.String(length=24), nullable=False),
        sa.Column("execution_outcome", sa.String(length=32), nullable=False),
        sa.Column("input_tokens", sa.Integer(), nullable=True),
        sa.Column("output_tokens", sa.Integer(), nullable=True),
        sa.Column("total_tokens", sa.Integer(), nullable=True),
        sa.Column("usage_reported", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column(
            "counted_against_quota", sa.Boolean(), nullable=False, server_default=sa.true()
        ),
        sa.Column("request_timestamp", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("request_id", name="uq_org_usage_ledger_request_id"),
    )
    op.create_index(
        "ix_org_usage_ledger_org_id",
        "organization_usage_ledger",
        ["organization_id"],
    )
    op.create_index(
        "ix_org_usage_ledger_api_key_id",
        "organization_usage_ledger",
        ["api_key_id"],
    )
    op.create_index(
        "ix_org_usage_ledger_user_id",
        "organization_usage_ledger",
        ["user_id"],
    )
    op.create_index(
        "ix_org_usage_ledger_request_id",
        "organization_usage_ledger",
        ["request_id"],
    )
    op.create_index(
        "ix_org_usage_ledger_period_key",
        "organization_usage_ledger",
        ["period_key"],
    )
    op.create_index(
        "ix_org_usage_ledger_provider",
        "organization_usage_ledger",
        ["provider"],
    )
    op.create_index(
        "ix_org_usage_ledger_model",
        "organization_usage_ledger",
        ["model"],
    )
    op.create_index(
        "ix_org_usage_ledger_request_timestamp",
        "organization_usage_ledger",
        ["request_timestamp"],
    )


def downgrade() -> None:
    op.drop_table("organization_usage_ledger")
    op.drop_table("organization_usage_periods")
    op.drop_table("organization_subscription_history")

    op.drop_column("organization_subscriptions", "canceled_at")
    op.drop_column("organization_subscriptions", "grace_period_end")
    op.drop_column("organization_subscriptions", "effective_at")

    op.drop_index("ix_saas_plans_is_active", table_name="saas_plans")
    op.drop_column("saas_plans", "updated_at")
    op.drop_column("saas_plans", "feature_flags")
    op.drop_column("saas_plans", "allowed_models")
    op.drop_column("saas_plans", "allowed_providers")
    op.drop_column("saas_plans", "max_concurrent_requests")
    op.drop_column("saas_plans", "max_workspaces")
    op.drop_column("saas_plans", "plan_version")
    op.drop_column("saas_plans", "is_active")
    op.drop_column("saas_plans", "description")
