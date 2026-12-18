"""Initial dynamic provider, model, discovery, and quota registry tables.

Revision ID: 0001_initial_dynamic_registry
Revises:
Create Date: 2026-12-13 12:15:00
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0001_initial_dynamic_registry"
down_revision: Union[str, Sequence[str], None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "providers",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("slug", sa.String(length=64), nullable=False),
        sa.Column("display_name", sa.String(length=128), nullable=False),
        sa.Column("provider_type", sa.String(length=24), nullable=False),
        sa.Column("adapter_type", sa.String(length=48), nullable=False),
        sa.Column("protocol", sa.String(length=48), nullable=False),
        sa.Column("base_url", sa.String(length=512), nullable=True),
        sa.Column("auth_required", sa.Boolean(), nullable=False),
        sa.Column("credential_env_var", sa.String(length=128), nullable=True),
        sa.Column("free_tier_eligible", sa.Boolean(), nullable=False),
        sa.Column("requires_billing", sa.Boolean(), nullable=False),
        sa.Column("verified_quota_info", sa.Text(), nullable=True),
        sa.Column("pricing_input_per_1m_usd", sa.Float(), nullable=False),
        sa.Column("pricing_output_per_1m_usd", sa.Float(), nullable=False),
        sa.Column("rpm_limit", sa.Integer(), nullable=True),
        sa.Column("tpm_limit", sa.Integer(), nullable=True),
        sa.Column("daily_request_limit", sa.Integer(), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("is_enabled", sa.Boolean(), nullable=False),
        sa.Column("adapter_validated", sa.Boolean(), nullable=False),
        sa.Column("discovery_source_type", sa.String(length=24), nullable=False),
        sa.Column("discovery_url", sa.String(length=512), nullable=True),
        sa.Column("last_health_check_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_discovery_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_providers")),
        sa.UniqueConstraint("slug", name=op.f("uq_providers_slug")),
    )
    op.create_index(op.f("ix_providers_slug"), "providers", ["slug"], unique=True)

    op.create_table(
        "models",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("provider_id", sa.String(length=36), nullable=False),
        sa.Column("model_id", sa.String(length=160), nullable=False),
        sa.Column("display_name", sa.String(length=160), nullable=True),
        sa.Column("capabilities", sa.JSON(), nullable=False),
        sa.Column("context_window", sa.Integer(), nullable=True),
        sa.Column("max_output_tokens", sa.Integer(), nullable=True),
        sa.Column("is_available", sa.Boolean(), nullable=False),
        sa.Column("is_deprecated", sa.Boolean(), nullable=False),
        sa.Column("metadata_hash", sa.String(length=64), nullable=True),
        sa.Column("last_verified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["provider_id"],
            ["providers.id"],
            name=op.f("fk_models_provider_id_providers"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_models")),
        sa.UniqueConstraint("provider_id", "model_id", name="uq_models_provider_model"),
    )
    op.create_index(op.f("ix_models_model_id"), "models", ["model_id"], unique=False)
    op.create_index(op.f("ix_models_provider_id"), "models", ["provider_id"], unique=False)

    op.create_table(
        "discovery_runs",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("provider_id", sa.String(length=36), nullable=True),
        sa.Column("provider_slug", sa.String(length=64), nullable=False),
        sa.Column("trigger_type", sa.String(length=24), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("models_added", sa.Integer(), nullable=False),
        sa.Column("models_updated", sa.Integer(), nullable=False),
        sa.Column("models_removed", sa.Integer(), nullable=False),
        sa.Column("models_deprecated", sa.Integer(), nullable=False),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["provider_id"],
            ["providers.id"],
            name=op.f("fk_discovery_runs_provider_id_providers"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_discovery_runs")),
    )
    op.create_index(
        op.f("ix_discovery_runs_provider_id"), "discovery_runs", ["provider_id"], unique=False
    )
    op.create_index(
        op.f("ix_discovery_runs_provider_slug"), "discovery_runs", ["provider_slug"], unique=False
    )

    op.create_table(
        "quota_states",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("provider_id", sa.String(length=36), nullable=False),
        sa.Column("monthly_budget_usd", sa.Float(), nullable=False),
        sa.Column("estimated_monthly_spend_usd", sa.Float(), nullable=False),
        sa.Column("requests_today", sa.Integer(), nullable=False),
        sa.Column("prompt_tokens_total", sa.Integer(), nullable=False),
        sa.Column("completion_tokens_total", sa.Integer(), nullable=False),
        sa.Column("free_quota_exhausted", sa.Boolean(), nullable=False),
        sa.Column("quota_reset_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["provider_id"],
            ["providers.id"],
            name=op.f("fk_quota_states_provider_id_providers"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_quota_states")),
        sa.UniqueConstraint("provider_id", name=op.f("uq_quota_states_provider_id")),
    )
    op.create_index(
        op.f("ix_quota_states_provider_id"), "quota_states", ["provider_id"], unique=True
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_quota_states_provider_id"), table_name="quota_states")
    op.drop_table("quota_states")
    op.drop_index(op.f("ix_discovery_runs_provider_slug"), table_name="discovery_runs")
    op.drop_index(op.f("ix_discovery_runs_provider_id"), table_name="discovery_runs")
    op.drop_table("discovery_runs")
    op.drop_index(op.f("ix_models_provider_id"), table_name="models")
    op.drop_index(op.f("ix_models_model_id"), table_name="models")
    op.drop_table("models")
    op.drop_index(op.f("ix_providers_slug"), table_name="providers")
    op.drop_table("providers")
