"""Add routing_policies table for persistent routing and fallback management.

Revision ID: 0007_routing_policies
Revises: 0006_api_keys_security_hardening
Create Date: 2026-12-13 22:11:00
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0007_routing_policies"
down_revision: Union[str, Sequence[str], None] = "0006_api_keys_security_hardening"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "routing_policies",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("model_pattern", sa.String(length=160), nullable=False),
        sa.Column("strategy", sa.String(length=24), nullable=False),
        sa.Column("provider_priority", sa.JSON(), nullable=False),
        sa.Column("fallback_models", sa.JSON(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("created_by", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("name"),
    )
    op.create_index("ix_routing_policies_name", "routing_policies", ["name"], unique=True)
    op.create_index(
        "ix_routing_policies_model_pattern",
        "routing_policies",
        ["model_pattern"],
        unique=False,
    )
    op.create_index(
        "ix_routing_policies_is_active", "routing_policies", ["is_active"], unique=False
    )


def downgrade() -> None:
    op.drop_index("ix_routing_policies_is_active", table_name="routing_policies")
    op.drop_index("ix_routing_policies_model_pattern", table_name="routing_policies")
    op.drop_index("ix_routing_policies_name", table_name="routing_policies")
    op.drop_table("routing_policies")
