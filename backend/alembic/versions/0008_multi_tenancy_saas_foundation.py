"""Add Phase 12 commercial SaaS multi-tenancy tables and backward-compatible tenant ownership columns.

Revision ID: 0008_multi_tenancy_saas_foundation
Revises: 0007_routing_policies
Create Date: 2026-12-16 10:35:00
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0008_multi_tenancy_saas_foundation"
down_revision: Union[str, Sequence[str], None] = "0007_routing_policies"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "users",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("email", sa.String(length=255), nullable=False),
        sa.Column("full_name", sa.String(length=120), nullable=False),
        sa.Column("password_hash", sa.String(length=255), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("is_email_verified", sa.Boolean(), nullable=False),
        sa.Column("is_platform_admin", sa.Boolean(), nullable=False),
        sa.Column("email_verification_token_hash", sa.String(length=64), nullable=True),
        sa.Column("password_reset_token_hash", sa.String(length=64), nullable=True),
        sa.Column("password_reset_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_login_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("email"),
    )
    op.create_index("ix_users_email", "users", ["email"], unique=True)
    op.create_index("ix_users_is_active", "users", ["is_active"], unique=False)

    op.create_table(
        "organizations",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("slug", sa.String(length=80), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("created_by_user_id", sa.String(length=36), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["created_by_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("slug"),
    )
    op.create_index("ix_organizations_slug", "organizations", ["slug"], unique=True)
    op.create_index("ix_organizations_status", "organizations", ["status"], unique=False)

    op.create_table(
        "user_sessions",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("active_organization_id", sa.String(length=36), nullable=True),
        sa.Column("token_jti", sa.String(length=64), nullable=False),
        sa.Column("is_revoked", sa.Boolean(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["active_organization_id"], ["organizations.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("token_jti"),
    )
    op.create_index("ix_user_sessions_user_id", "user_sessions", ["user_id"], unique=False)
    op.create_index("ix_user_sessions_active_organization_id", "user_sessions", ["active_organization_id"], unique=False)
    op.create_index("ix_user_sessions_token_jti", "user_sessions", ["token_jti"], unique=True)
    op.create_index("ix_user_sessions_is_revoked", "user_sessions", ["is_revoked"], unique=False)

    op.create_table(
        "organization_roles",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("slug", sa.String(length=48), nullable=False),
        sa.Column("display_name", sa.String(length=80), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("permissions", sa.JSON(), nullable=False),
        sa.Column("is_system", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("slug"),
    )
    op.create_index("ix_organization_roles_slug", "organization_roles", ["slug"], unique=True)

    op.create_table(
        "organization_members",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("organization_id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("role_slug", sa.String(length=48), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("joined_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("organization_id", "user_id", name="uq_org_members_org_user"),
    )
    op.create_index("ix_organization_members_organization_id", "organization_members", ["organization_id"], unique=False)
    op.create_index("ix_organization_members_user_id", "organization_members", ["user_id"], unique=False)
    op.create_index("ix_organization_members_role_slug", "organization_members", ["role_slug"], unique=False)

    op.create_table(
        "organization_invitations",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("organization_id", sa.String(length=36), nullable=False),
        sa.Column("email", sa.String(length=255), nullable=False),
        sa.Column("role_slug", sa.String(length=48), nullable=False),
        sa.Column("invited_by_user_id", sa.String(length=36), nullable=True),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("delivery_status", sa.String(length=48), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("accepted_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["invited_by_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("token_hash"),
    )
    op.create_index("ix_organization_invitations_organization_id", "organization_invitations", ["organization_id"], unique=False)
    op.create_index("ix_organization_invitations_email", "organization_invitations", ["email"], unique=False)
    op.create_index("ix_organization_invitations_token_hash", "organization_invitations", ["token_hash"], unique=True)

    op.create_table(
        "tenant_settings",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("organization_id", sa.String(length=36), nullable=False),
        sa.Column("default_fallback_model", sa.String(length=160), nullable=True),
        sa.Column("enforce_zero_paid", sa.Boolean(), nullable=False),
        sa.Column("log_retention_days", sa.Integer(), nullable=False),
        sa.Column("allowed_providers", sa.JSON(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("organization_id"),
    )
    op.create_index("ix_tenant_settings_organization_id", "tenant_settings", ["organization_id"], unique=True)

    op.create_table(
        "tenant_provider_configs",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("organization_id", sa.String(length=36), nullable=False),
        sa.Column("provider_slug", sa.String(length=64), nullable=False),
        sa.Column("display_name", sa.String(length=128), nullable=False),
        sa.Column("adapter_type", sa.String(length=48), nullable=False),
        sa.Column("base_url", sa.String(length=512), nullable=False),
        sa.Column("auth_required", sa.Boolean(), nullable=False),
        sa.Column("encrypted_credential", sa.Text(), nullable=True),
        sa.Column("credential_hint", sa.String(length=32), nullable=True),
        sa.Column("is_enabled", sa.Boolean(), nullable=False),
        sa.Column("free_tier_eligible", sa.Boolean(), nullable=False),
        sa.Column("requires_billing", sa.Boolean(), nullable=False),
        sa.Column("allowed_models", sa.JSON(), nullable=False),
        sa.Column("validation_status", sa.String(length=32), nullable=False),
        sa.Column("last_validated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by_user_id", sa.String(length=36), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["created_by_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("organization_id", "provider_slug", name="uq_tenant_provider_org_slug"),
    )
    op.create_index("ix_tenant_provider_configs_organization_id", "tenant_provider_configs", ["organization_id"], unique=False)
    op.create_index("ix_tenant_provider_configs_provider_slug", "tenant_provider_configs", ["provider_slug"], unique=False)

    op.create_table(
        "saas_plans",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("slug", sa.String(length=48), nullable=False),
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("monthly_price_usd", sa.Float(), nullable=False),
        sa.Column("monthly_request_quota", sa.Integer(), nullable=True),
        sa.Column("monthly_token_quota", sa.Integer(), nullable=True),
        sa.Column("rpm_limit", sa.Integer(), nullable=False),
        sa.Column("tpm_limit", sa.Integer(), nullable=False),
        sa.Column("max_members", sa.Integer(), nullable=True),
        sa.Column("max_api_keys", sa.Integer(), nullable=True),
        sa.Column("max_provider_configs", sa.Integer(), nullable=True),
        sa.Column("log_retention_days", sa.Integer(), nullable=False),
        sa.Column("analytics_retention_days", sa.Integer(), nullable=False),
        sa.Column("support_level", sa.String(length=32), nullable=False),
        sa.Column("allowed_strategies", sa.JSON(), nullable=False),
        sa.Column("is_public", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("slug"),
    )
    op.create_index("ix_saas_plans_slug", "saas_plans", ["slug"], unique=True)

    op.create_table(
        "organization_subscriptions",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("organization_id", sa.String(length=36), nullable=False),
        sa.Column("plan_id", sa.String(length=36), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("billing_mode", sa.String(length=32), nullable=False),
        sa.Column("current_period_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("current_period_end", sa.DateTime(timezone=True), nullable=False),
        sa.Column("cancel_at_period_end", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["plan_id"], ["saas_plans.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("organization_id"),
    )
    op.create_index("ix_organization_subscriptions_organization_id", "organization_subscriptions", ["organization_id"], unique=True)
    op.create_index("ix_organization_subscriptions_plan_id", "organization_subscriptions", ["plan_id"], unique=False)

    op.create_table(
        "billing_invoices",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("organization_id", sa.String(length=36), nullable=False),
        sa.Column("subscription_id", sa.String(length=36), nullable=True),
        sa.Column("invoice_number", sa.String(length=48), nullable=False),
        sa.Column("period_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("period_end", sa.DateTime(timezone=True), nullable=False),
        sa.Column("total_requests", sa.Integer(), nullable=False),
        sa.Column("total_tokens", sa.Integer(), nullable=False),
        sa.Column("amount_usd", sa.Float(), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("idempotency_key", sa.String(length=80), nullable=True),
        sa.Column("is_sandbox", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["subscription_id"], ["organization_subscriptions.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("invoice_number"),
        sa.UniqueConstraint("idempotency_key"),
    )
    op.create_index("ix_billing_invoices_organization_id", "billing_invoices", ["organization_id"], unique=False)

    # Extend existing tables backward-compatibly (nullable organization_id preserves all existing data)
    op.add_column("api_keys", sa.Column("organization_id", sa.String(length=36), nullable=True))
    op.add_column("api_keys", sa.Column("description", sa.Text(), nullable=True))
    op.add_column("api_keys", sa.Column("scopes", sa.JSON(), nullable=True))
    op.add_column("api_keys", sa.Column("created_by_user_id", sa.String(length=36), nullable=True))
    op.create_index("ix_api_keys_organization_id", "api_keys", ["organization_id"], unique=False)
    op.create_foreign_key("fk_api_keys_organization_id", "api_keys", "organizations", ["organization_id"], ["id"], ondelete="CASCADE")

    op.add_column("gateway_requests", sa.Column("organization_id", sa.String(length=36), nullable=True))
    op.add_column("gateway_requests", sa.Column("user_id", sa.String(length=36), nullable=True))
    op.create_index("ix_gateway_requests_organization_id", "gateway_requests", ["organization_id"], unique=False)
    op.create_index("ix_gateway_requests_user_id", "gateway_requests", ["user_id"], unique=False)
    op.create_foreign_key("fk_gateway_requests_organization_id", "gateway_requests", "organizations", ["organization_id"], ["id"], ondelete="SET NULL")

    op.add_column("admin_audit_logs", sa.Column("organization_id", sa.String(length=36), nullable=True))
    op.add_column("admin_audit_logs", sa.Column("actor_user_id", sa.String(length=36), nullable=True))
    op.create_index("ix_admin_audit_logs_organization_id", "admin_audit_logs", ["organization_id"], unique=False)
    op.create_foreign_key("fk_admin_audit_logs_organization_id", "admin_audit_logs", "organizations", ["organization_id"], ["id"], ondelete="SET NULL")

    op.add_column("routing_policies", sa.Column("organization_id", sa.String(length=36), nullable=True))
    op.create_index("ix_routing_policies_organization_id", "routing_policies", ["organization_id"], unique=False)
    op.create_foreign_key("fk_routing_policies_organization_id", "routing_policies", "organizations", ["organization_id"], ["id"], ondelete="CASCADE")
    op.drop_index("ix_routing_policies_name", table_name="routing_policies")
    op.execute("ALTER TABLE routing_policies DROP CONSTRAINT IF EXISTS routing_policies_name_key;")
    op.create_index("ix_routing_policies_name", "routing_policies", ["name"], unique=False)
    op.create_unique_constraint("uq_routing_policies_org_name", "routing_policies", ["organization_id", "name"])


def downgrade() -> None:
    op.drop_constraint("uq_routing_policies_org_name", "routing_policies", type_="unique")
    op.drop_index("ix_routing_policies_name", table_name="routing_policies")
    op.create_unique_constraint("routing_policies_name_key", "routing_policies", ["name"])
    op.create_index("ix_routing_policies_name", "routing_policies", ["name"], unique=True)
    op.drop_constraint("fk_routing_policies_organization_id", "routing_policies", type_="foreignkey")
    op.drop_index("ix_routing_policies_organization_id", table_name="routing_policies")
    op.drop_column("routing_policies", "organization_id")

    op.drop_constraint("fk_admin_audit_logs_organization_id", "admin_audit_logs", type_="foreignkey")
    op.drop_index("ix_admin_audit_logs_organization_id", table_name="admin_audit_logs")
    op.drop_column("admin_audit_logs", "actor_user_id")
    op.drop_column("admin_audit_logs", "organization_id")

    op.drop_constraint("fk_gateway_requests_organization_id", "gateway_requests", type_="foreignkey")
    op.drop_index("ix_gateway_requests_user_id", table_name="gateway_requests")
    op.drop_index("ix_gateway_requests_organization_id", table_name="gateway_requests")
    op.drop_column("gateway_requests", "user_id")
    op.drop_column("gateway_requests", "organization_id")

    op.drop_constraint("fk_api_keys_organization_id", "api_keys", type_="foreignkey")
    op.drop_index("ix_api_keys_organization_id", table_name="api_keys")
    op.drop_column("api_keys", "created_by_user_id")
    op.drop_column("api_keys", "scopes")
    op.drop_column("api_keys", "description")
    op.drop_column("api_keys", "organization_id")

    op.drop_index("ix_billing_invoices_organization_id", table_name="billing_invoices")
    op.drop_table("billing_invoices")
    op.drop_index("ix_organization_subscriptions_plan_id", table_name="organization_subscriptions")
    op.drop_index("ix_organization_subscriptions_organization_id", table_name="organization_subscriptions")
    op.drop_table("organization_subscriptions")
    op.drop_index("ix_saas_plans_slug", table_name="saas_plans")
    op.drop_table("saas_plans")
    op.drop_index("ix_tenant_provider_configs_provider_slug", table_name="tenant_provider_configs")
    op.drop_index("ix_tenant_provider_configs_organization_id", table_name="tenant_provider_configs")
    op.drop_table("tenant_provider_configs")
    op.drop_index("ix_tenant_settings_organization_id", table_name="tenant_settings")
    op.drop_table("tenant_settings")
    op.drop_index("ix_organization_invitations_token_hash", table_name="organization_invitations")
    op.drop_index("ix_organization_invitations_email", table_name="organization_invitations")
    op.drop_index("ix_organization_invitations_organization_id", table_name="organization_invitations")
    op.drop_table("organization_invitations")
    op.drop_index("ix_organization_members_role_slug", table_name="organization_members")
    op.drop_index("ix_organization_members_user_id", table_name="organization_members")
    op.drop_index("ix_organization_members_organization_id", table_name="organization_members")
    op.drop_table("organization_members")
    op.drop_index("ix_organization_roles_slug", table_name="organization_roles")
    op.drop_table("organization_roles")
    op.drop_index("ix_user_sessions_is_revoked", table_name="user_sessions")
    op.drop_index("ix_user_sessions_token_jti", table_name="user_sessions")
    op.drop_index("ix_user_sessions_active_organization_id", table_name="user_sessions")
    op.drop_index("ix_user_sessions_user_id", table_name="user_sessions")
    op.drop_table("user_sessions")
    op.drop_index("ix_organizations_status", table_name="organizations")
    op.drop_index("ix_organizations_slug", table_name="organizations")
    op.drop_table("organizations")
    op.drop_index("ix_users_is_active", table_name="users")
    op.drop_index("ix_users_email", table_name="users")
    op.drop_table("users")
