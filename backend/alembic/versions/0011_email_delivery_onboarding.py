"""Add Phase 15 transactional email outbox, delivery attempts, verification/reset tokens, invitation & onboarding lifecycle.

Revision ID: 0011_email_delivery_onboarding
Revises: 0010_plans_entitlements_usage_quotas
Create Date: 2026-12-17 12:25:00
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0011_email_delivery_onboarding"
down_revision: Union[str, Sequence[str], None] = "0010_plans_entitlements_usage_quotas"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("email_verified_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "users",
        sa.Column("onboarding_completed_at", sa.DateTime(timezone=True), nullable=True),
    )

    op.add_column(
        "organization_invitations",
        sa.Column("declined_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "organization_invitations",
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "organization_invitations",
        sa.Column(
            "revoked_by_user_id",
            sa.String(length=36),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.add_column(
        "organization_invitations",
        sa.Column("resend_count", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column(
        "organization_invitations",
        sa.Column("last_sent_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "organization_invitations",
        sa.Column("outbox_message_id", sa.String(length=96), nullable=True),
    )

    op.create_table(
        "email_verification_tokens",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column(
            "user_id",
            sa.String(length=36),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("email", sa.String(length=255), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False, unique=True),
        sa.Column("outbox_id", sa.String(length=36), nullable=True),
        sa.Column("request_metadata", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_email_verif_tokens_user_id", "email_verification_tokens", ["user_id"])
    op.create_index("ix_email_verif_tokens_email", "email_verification_tokens", ["email"])
    op.create_index("ix_email_verif_tokens_hash", "email_verification_tokens", ["token_hash"])

    op.create_table(
        "password_reset_tokens",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column(
            "user_id",
            sa.String(length=36),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("token_hash", sa.String(length=64), nullable=False, unique=True),
        sa.Column("outbox_id", sa.String(length=36), nullable=True),
        sa.Column("request_metadata", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_pwd_reset_tokens_user_id", "password_reset_tokens", ["user_id"])
    op.create_index("ix_pwd_reset_tokens_hash", "password_reset_tokens", ["token_hash"])

    op.create_table(
        "email_outbox",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("message_id", sa.String(length=96), nullable=False, unique=True),
        sa.Column(
            "recipient_user_id",
            sa.String(length=36),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "organization_id",
            sa.String(length=36),
            sa.ForeignKey("organizations.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("recipient_email", sa.String(length=255), nullable=False),
        sa.Column("email_type", sa.String(length=48), nullable=False),
        sa.Column("template_version", sa.String(length=24), nullable=False, server_default="v1"),
        sa.Column("subject", sa.String(length=240), nullable=False),
        sa.Column("metadata", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column("encrypted_payload", sa.Text(), nullable=True),
        sa.Column("provider_name", sa.String(length=48), nullable=False, server_default="unconfigured"),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="QUEUED"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("scheduled_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("locked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("locked_by", sa.String(length=64), nullable=True),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("failed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("max_attempts", sa.Integer(), nullable=False, server_default="4"),
        sa.Column("next_retry_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error_code", sa.String(length=64), nullable=True),
        sa.Column("last_error_summary", sa.String(length=240), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_email_outbox_message_id", "email_outbox", ["message_id"])
    op.create_index("ix_email_outbox_recipient_user_id", "email_outbox", ["recipient_user_id"])
    op.create_index("ix_email_outbox_organization_id", "email_outbox", ["organization_id"])
    op.create_index("ix_email_outbox_recipient_email", "email_outbox", ["recipient_email"])
    op.create_index("ix_email_outbox_email_type", "email_outbox", ["email_type"])
    op.create_index("ix_email_outbox_status", "email_outbox", ["status"])
    op.create_index("ix_email_outbox_scheduled_at", "email_outbox", ["scheduled_at"])
    op.create_index("ix_email_outbox_next_retry_at", "email_outbox", ["next_retry_at"])

    op.create_table(
        "email_delivery_attempts",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column(
            "outbox_id",
            sa.String(length=36),
            sa.ForeignKey("email_outbox.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("attempt_number", sa.Integer(), nullable=False),
        sa.Column("provider", sa.String(length=48), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("attempted_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("response_code", sa.Integer(), nullable=True),
        sa.Column("sanitized_error_code", sa.String(length=64), nullable=True),
        sa.Column("sanitized_error_detail", sa.String(length=240), nullable=True),
        sa.Column("duration_ms", sa.Integer(), nullable=True),
    )
    op.create_index("ix_email_attempts_outbox_id", "email_delivery_attempts", ["outbox_id"])
    op.create_index("ix_email_attempts_attempted_at", "email_delivery_attempts", ["attempted_at"])


def downgrade() -> None:
    op.drop_table("email_delivery_attempts")
    op.drop_table("email_outbox")
    op.drop_table("password_reset_tokens")
    op.drop_table("email_verification_tokens")

    op.drop_column("organization_invitations", "outbox_message_id")
    op.drop_column("organization_invitations", "last_sent_at")
    op.drop_column("organization_invitations", "resend_count")
    op.drop_column("organization_invitations", "revoked_by_user_id")
    op.drop_column("organization_invitations", "revoked_at")
    op.drop_column("organization_invitations", "declined_at")

    op.drop_column("users", "onboarding_completed_at")
    op.drop_column("users", "email_verified_at")