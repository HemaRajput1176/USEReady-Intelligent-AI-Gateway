"""Add Phase 13 tenant BYOK lifecycle, priority, model discovery, and optimistic concurrency columns.

Revision ID: 0009_tenant_byok_lifecycle
Revises: 0008_multi_tenancy_saas_foundation
Create Date: 2026-12-16 12:15:00
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0009_tenant_byok_lifecycle"
down_revision: Union[str, Sequence[str], None] = "0008_multi_tenancy_saas_foundation"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "tenant_provider_configs",
        sa.Column("priority", sa.Integer(), nullable=False, server_default="100"),
    )
    op.add_column(
        "tenant_provider_configs",
        sa.Column("discovered_models", sa.JSON(), nullable=False, server_default="[]"),
    )
    op.add_column(
        "tenant_provider_configs",
        sa.Column("disabled_models", sa.JSON(), nullable=False, server_default="[]"),
    )
    op.add_column(
        "tenant_provider_configs",
        sa.Column("credential_version", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column(
        "tenant_provider_configs",
        sa.Column("encryption_key_id", sa.String(length=32), nullable=True),
    )
    op.add_column(
        "tenant_provider_configs",
        sa.Column("credential_revoked_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "tenant_provider_configs",
        sa.Column("last_discovery_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "tenant_provider_configs",
        sa.Column("last_validation_error", sa.String(length=256), nullable=True),
    )
    op.add_column(
        "tenant_provider_configs",
        sa.Column("config_version", sa.Integer(), nullable=False, server_default="1"),
    )


def downgrade() -> None:
    op.drop_column("tenant_provider_configs", "config_version")
    op.drop_column("tenant_provider_configs", "last_validation_error")
    op.drop_column("tenant_provider_configs", "last_discovery_at")
    op.drop_column("tenant_provider_configs", "credential_revoked_at")
    op.drop_column("tenant_provider_configs", "encryption_key_id")
    op.drop_column("tenant_provider_configs", "credential_version")
    op.drop_column("tenant_provider_configs", "disabled_models")
    op.drop_column("tenant_provider_configs", "discovered_models")
    op.drop_column("tenant_provider_configs", "priority")
