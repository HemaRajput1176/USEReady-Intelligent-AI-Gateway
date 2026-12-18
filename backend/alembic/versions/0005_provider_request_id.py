"""Add provider_request_id to gateway_requests and provider_attempts.

Revision ID: 0005_provider_request_id
Revises: 0004_discovery_registry_sync
Create Date: 2026-12-13 14:25:00
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0005_provider_request_id"
down_revision: Union[str, Sequence[str], None] = "0004_discovery_registry_sync"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "gateway_requests",
        sa.Column("provider_request_id", sa.String(length=128), nullable=True),
    )
    op.add_column(
        "provider_attempts",
        sa.Column("provider_request_id", sa.String(length=128), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("provider_attempts", "provider_request_id")
    op.drop_column("gateway_requests", "provider_request_id")
