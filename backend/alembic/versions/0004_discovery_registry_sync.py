"""Extend providers and models tables for discovery sync and capability tracking.

Revision ID: 0004_discovery_registry_sync
Revises: 0003_admin_audit_logs
Create Date: 2026-12-13 14:15:00
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0004_discovery_registry_sync"
down_revision: Union[str, Sequence[str], None] = "0003_admin_audit_logs"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "providers",
        sa.Column(
            "last_successful_sync_at", sa.DateTime(timezone=True), nullable=True
        ),
    )

    op.add_column(
        "models",
        sa.Column(
            "verification_status",
            sa.String(length=32),
            nullable=False,
            server_default="not_verified",
        ),
    )
    op.add_column(
        "models",
        sa.Column(
            "source",
            sa.String(length=32),
            nullable=False,
            server_default="manual_catalog",
        ),
    )
    op.add_column(
        "models",
        sa.Column("supports_streaming", sa.Boolean(), nullable=True),
    )
    op.add_column(
        "models",
        sa.Column("supports_tools", sa.Boolean(), nullable=True),
    )
    op.add_column(
        "models",
        sa.Column("input_modalities", sa.JSON(), nullable=True),
    )
    op.add_column(
        "models",
        sa.Column("output_modalities", sa.JSON(), nullable=True),
    )
    op.create_index(
        op.f("ix_models_verification_status"),
        "models",
        ["verification_status"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_models_verification_status"), table_name="models")
    op.drop_column("models", "output_modalities")
    op.drop_column("models", "input_modalities")
    op.drop_column("models", "supports_tools")
    op.drop_column("models", "supports_streaming")
    op.drop_column("models", "source")
    op.drop_column("models", "verification_status")
    op.drop_column("providers", "last_successful_sync_at")
