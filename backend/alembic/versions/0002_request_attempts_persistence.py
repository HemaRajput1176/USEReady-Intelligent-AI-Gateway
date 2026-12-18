"""Persistent gateway request and provider attempt tables.

Revision ID: 0002_request_attempts_persistence
Revises: 0001_initial_dynamic_registry
Create Date: 2026-12-13 13:45:00
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0002_request_attempts_persistence"
down_revision: Union[str, Sequence[str], None] = "0001_initial_dynamic_registry"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "gateway_requests",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("request_id", sa.String(length=64), nullable=False),
        sa.Column("correlation_id", sa.String(length=64), nullable=False),
        sa.Column("api_key_id", sa.String(length=64), nullable=True),
        sa.Column("requested_model", sa.String(length=160), nullable=False),
        sa.Column("selected_provider", sa.String(length=64), nullable=True),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("http_status_code", sa.Integer(), nullable=False),
        sa.Column("requested_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("total_duration_ms", sa.Float(), nullable=True),
        sa.Column("input_tokens", sa.Integer(), nullable=True),
        sa.Column("output_tokens", sa.Integer(), nullable=True),
        sa.Column("total_tokens", sa.Integer(), nullable=True),
        sa.Column("usage_reported", sa.Boolean(), nullable=False),
        sa.Column("actual_cost_usd", sa.Float(), nullable=True),
        sa.Column("error_category", sa.String(length=64), nullable=True),
        sa.Column("sanitized_error_message", sa.Text(), nullable=True),
        sa.Column("retry_count", sa.Integer(), nullable=False),
        sa.Column("fallback_triggered", sa.Boolean(), nullable=False),
        sa.Column("fallback_from_provider", sa.String(length=64), nullable=True),
        sa.Column("is_streaming", sa.Boolean(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_gateway_requests")),
        sa.UniqueConstraint("request_id", name=op.f("uq_gateway_requests_request_id")),
    )
    op.create_index(
        op.f("ix_gateway_requests_api_key_id"),
        "gateway_requests",
        ["api_key_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_gateway_requests_correlation_id"),
        "gateway_requests",
        ["correlation_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_gateway_requests_error_category"),
        "gateway_requests",
        ["error_category"],
        unique=False,
    )
    op.create_index(
        op.f("ix_gateway_requests_request_id"),
        "gateway_requests",
        ["request_id"],
        unique=True,
    )
    op.create_index(
        op.f("ix_gateway_requests_requested_at"),
        "gateway_requests",
        ["requested_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_gateway_requests_requested_model"),
        "gateway_requests",
        ["requested_model"],
        unique=False,
    )
    op.create_index(
        op.f("ix_gateway_requests_selected_provider"),
        "gateway_requests",
        ["selected_provider"],
        unique=False,
    )
    op.create_index(
        op.f("ix_gateway_requests_status"),
        "gateway_requests",
        ["status"],
        unique=False,
    )

    op.create_table(
        "provider_attempts",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("gateway_request_id", sa.String(length=36), nullable=False),
        sa.Column("request_id", sa.String(length=64), nullable=False),
        sa.Column("provider_id", sa.String(length=36), nullable=True),
        sa.Column("provider_slug", sa.String(length=64), nullable=False),
        sa.Column("model_id", sa.String(length=160), nullable=False),
        sa.Column("attempt_sequence", sa.Integer(), nullable=False),
        sa.Column("attempted_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("duration_ms", sa.Float(), nullable=True),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("http_status_code", sa.Integer(), nullable=True),
        sa.Column("failure_category", sa.String(length=64), nullable=True),
        sa.Column("sanitized_failure_reason", sa.Text(), nullable=True),
        sa.Column("fallback_triggered", sa.Boolean(), nullable=False),
        sa.Column("succeeded", sa.Boolean(), nullable=False),
        sa.ForeignKeyConstraint(
            ["gateway_request_id"],
            ["gateway_requests.id"],
            name=op.f("fk_provider_attempts_gateway_request_id_gateway_requests"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["provider_id"],
            ["providers.id"],
            name=op.f("fk_provider_attempts_provider_id_providers"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_provider_attempts")),
        sa.UniqueConstraint(
            "gateway_request_id",
            "attempt_sequence",
            name="uq_provider_attempts_request_sequence",
        ),
    )
    op.create_index(
        op.f("ix_provider_attempts_attempted_at"),
        "provider_attempts",
        ["attempted_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_provider_attempts_gateway_request_id"),
        "provider_attempts",
        ["gateway_request_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_provider_attempts_model_id"),
        "provider_attempts",
        ["model_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_provider_attempts_provider_id"),
        "provider_attempts",
        ["provider_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_provider_attempts_provider_slug"),
        "provider_attempts",
        ["provider_slug"],
        unique=False,
    )
    op.create_index(
        op.f("ix_provider_attempts_request_id"),
        "provider_attempts",
        ["request_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_provider_attempts_status"),
        "provider_attempts",
        ["status"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_provider_attempts_status"), table_name="provider_attempts")
    op.drop_index(op.f("ix_provider_attempts_request_id"), table_name="provider_attempts")
    op.drop_index(op.f("ix_provider_attempts_provider_slug"), table_name="provider_attempts")
    op.drop_index(op.f("ix_provider_attempts_provider_id"), table_name="provider_attempts")
    op.drop_index(op.f("ix_provider_attempts_model_id"), table_name="provider_attempts")
    op.drop_index(
        op.f("ix_provider_attempts_gateway_request_id"), table_name="provider_attempts"
    )
    op.drop_index(op.f("ix_provider_attempts_attempted_at"), table_name="provider_attempts")
    op.drop_table("provider_attempts")

    op.drop_index(op.f("ix_gateway_requests_status"), table_name="gateway_requests")
    op.drop_index(
        op.f("ix_gateway_requests_selected_provider"), table_name="gateway_requests"
    )
    op.drop_index(op.f("ix_gateway_requests_requested_model"), table_name="gateway_requests")
    op.drop_index(op.f("ix_gateway_requests_requested_at"), table_name="gateway_requests")
    op.drop_index(op.f("ix_gateway_requests_request_id"), table_name="gateway_requests")
    op.drop_index(op.f("ix_gateway_requests_error_category"), table_name="gateway_requests")
    op.drop_index(op.f("ix_gateway_requests_correlation_id"), table_name="gateway_requests")
    op.drop_index(op.f("ix_gateway_requests_api_key_id"), table_name="gateway_requests")
    op.drop_table("gateway_requests")
