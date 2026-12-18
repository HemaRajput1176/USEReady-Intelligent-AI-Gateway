"""Add demo_system_settings, demo_student_profiles, and demo_batch_records tables.

Revision ID: 0013_demo_data_and_mode
Revises: 0012_commercial_billing_metering
Create Date: 2026-12-18 22:40:00.000000
"""

from alembic import op
import sqlalchemy as sa

revision = "0013_demo_data_and_mode"
down_revision = "0012_commercial_billing_metering"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "demo_system_settings",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("demo_mode_enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("active_batch_id", sa.String(length=64), nullable=True),
        sa.Column("last_generated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_by", sa.String(length=128), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )

    op.create_table(
        "demo_student_profiles",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("demo_batch_id", sa.String(length=64), nullable=False, index=True),
        sa.Column("is_demo", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column(
            "data_source",
            sa.String(length=32),
            nullable=False,
            server_default="demo_generator",
        ),
        sa.Column("full_name", sa.String(length=120), nullable=False),
        sa.Column("display_email", sa.String(length=180), nullable=False),
        sa.Column("college_name", sa.String(length=160), nullable=False),
        sa.Column("academic_branch", sa.String(length=120), nullable=False),
        sa.Column("academic_year", sa.String(length=32), nullable=False),
        sa.Column("organization_name", sa.String(length=120), nullable=False, index=True),
        sa.Column("assigned_role", sa.String(length=32), nullable=False),
        sa.Column("account_status", sa.String(length=32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("display_email", name="uq_demo_student_display_email"),
    )

    op.create_table(
        "demo_batch_records",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("demo_batch_id", sa.String(length=64), nullable=False, index=True),
        sa.Column("record_type", sa.String(length=64), nullable=False, index=True),
        sa.Column("record_id", sa.String(length=128), nullable=False),
        sa.Column("summary", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("demo_batch_records")
    op.drop_table("demo_student_profiles")
    op.drop_table("demo_system_settings")
