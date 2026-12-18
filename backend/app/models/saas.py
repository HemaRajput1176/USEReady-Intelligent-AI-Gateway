"""SQLAlchemy 2.0 ORM models for Commercial SaaS multi-tenancy, RBAC, BYOK, plans, and billing readiness."""

from datetime import datetime, timezone
from decimal import Decimal
import uuid

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    JSON,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _uuid_str() -> str:
    return str(uuid.uuid4())


SYSTEM_ORGANIZATION_ROLES: dict[str, dict[str, object]] = {
    "org_owner": {
        "display_name": "Organization Owner",
        "description": "Full administrative authority over organization settings, billing, team, keys, and providers.",
        "permissions": [
            "org:read",
            "org:write",
            "team:read",
            "team:manage",
            "keys:read",
            "keys:manage",
            "providers:read",
            "providers:manage",
            "routing:read",
            "routing:manage",
            "analytics:read",
            "billing:read",
            "billing:manage",
            "audit:read",
        ],
    },
    "org_admin": {
        "display_name": "Organization Admin",
        "description": "Manage team members, virtual API keys, tenant providers, and routing policies.",
        "permissions": [
            "org:read",
            "org:write",
            "team:read",
            "team:manage",
            "keys:read",
            "keys:manage",
            "providers:read",
            "providers:manage",
            "routing:read",
            "routing:manage",
            "analytics:read",
            "billing:read",
            "audit:read",
        ],
    },
    "developer": {
        "display_name": "Developer",
        "description": "Execute gateway requests, manage development API keys, inspect logs, and read routing.",
        "permissions": [
            "org:read",
            "team:read",
            "keys:read",
            "keys:manage",
            "providers:read",
            "routing:read",
            "analytics:read",
        ],
    },
    "billing_manager": {
        "display_name": "Billing Manager",
        "description": "View usage metering, manage plan subscriptions, and inspect sandbox billing history.",
        "permissions": [
            "org:read",
            "analytics:read",
            "billing:read",
            "billing:manage",
        ],
    },
    "analyst": {
        "display_name": "Read-only Analyst",
        "description": "Read-only visibility into gateway requests, failovers, usage, and cost analytics.",
        "permissions": [
            "org:read",
            "providers:read",
            "routing:read",
            "analytics:read",
            "audit:read",
        ],
    },
}

DEFAULT_SAAS_PLANS: tuple[dict[str, object], ...] = (
    {
        "slug": "free",
        "name": "Free",
        "description": "Evaluation tier strictly scoped to zero-paid local Ollama and eligible free hosted models.",
        "is_active": True,
        "plan_version": 1,
        "monthly_price_usd": 0.0,
        "monthly_request_quota": 1000,
        "monthly_token_quota": 250000,
        "rpm_limit": 30,
        "tpm_limit": 8000,
        "max_members": 3,
        "max_api_keys": 5,
        "max_provider_configs": 2,
        "max_workspaces": 1,
        "max_concurrent_requests": 2,
        "log_retention_days": 7,
        "analytics_retention_days": 30,
        "support_level": "community",
        "allowed_strategies": ["priority", "fallback"],
        "allowed_providers": [],
        "allowed_models": [],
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
        "is_public": True,
    },
    {
        "slug": "starter",
        "name": "Starter (Zero-Cost Configured)",
        "description": "Small team tier with custom routing strategies, RBAC roles, and expanded monthly quotas.",
        "is_active": True,
        "plan_version": 1,
        "monthly_price_usd": 0.0,
        "monthly_request_quota": 10000,
        "monthly_token_quota": 2000000,
        "rpm_limit": 60,
        "tpm_limit": 30000,
        "max_members": 10,
        "max_api_keys": 15,
        "max_provider_configs": 4,
        "max_workspaces": 3,
        "max_concurrent_requests": 5,
        "log_retention_days": 30,
        "analytics_retention_days": 90,
        "support_level": "email",
        "allowed_strategies": ["priority", "fallback", "lowest_latency"],
        "allowed_providers": [],
        "allowed_models": [],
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
        "is_public": True,
    },
    {
        "slug": "pro",
        "name": "Pro (Enterprise Evaluation)",
        "description": "Production evaluation tier supporting cost-optimized routing, analytics exports, and high RPM/TPM.",
        "is_active": True,
        "plan_version": 1,
        "monthly_price_usd": 0.0,
        "monthly_request_quota": 100000,
        "monthly_token_quota": 20000000,
        "rpm_limit": 300,
        "tpm_limit": 120000,
        "max_members": 25,
        "max_api_keys": 50,
        "max_provider_configs": 8,
        "max_workspaces": 10,
        "max_concurrent_requests": 15,
        "log_retention_days": 90,
        "analytics_retention_days": 365,
        "support_level": "priority",
        "allowed_strategies": ["priority", "fallback", "lowest_latency", "cost_optimized"],
        "allowed_providers": [],
        "allowed_models": [],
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
        "is_public": True,
    },
    {
        "slug": "team",
        "name": "Team (Sandbox Ready)",
        "description": "Collaborative multi-team tier with high concurrency caps and dedicated sandbox metering.",
        "is_active": True,
        "plan_version": 1,
        "monthly_price_usd": 0.0,
        "monthly_request_quota": 250000,
        "monthly_token_quota": 50000000,
        "rpm_limit": 600,
        "tpm_limit": 250000,
        "max_members": 100,
        "max_api_keys": 100,
        "max_provider_configs": 16,
        "max_workspaces": 25,
        "max_concurrent_requests": 30,
        "log_retention_days": 180,
        "analytics_retention_days": 365,
        "support_level": "dedicated",
        "allowed_strategies": ["priority", "fallback", "lowest_latency", "cost_optimized"],
        "allowed_providers": [],
        "allowed_models": [],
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
        "is_public": True,
    },
    {
        "slug": "enterprise",
        "name": "Enterprise",
        "description": "Dedicated enterprise gateway governance with high concurrency, 2-year retention, and configurable quotas.",
        "is_active": True,
        "plan_version": 1,
        "monthly_price_usd": 0.0,
        "monthly_request_quota": None,
        "monthly_token_quota": None,
        "rpm_limit": 1200,
        "tpm_limit": 500000,
        "max_members": None,
        "max_api_keys": None,
        "max_provider_configs": None,
        "max_workspaces": None,
        "max_concurrent_requests": 60,
        "log_retention_days": 365,
        "analytics_retention_days": 730,
        "support_level": "sla_24x7",
        "allowed_strategies": ["priority", "fallback", "lowest_latency", "cost_optimized"],
        "allowed_providers": [],
        "allowed_models": [],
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
        "is_public": True,
    },
)


class UserRecord(Base):
    """SaaS user identity storing scrypt password hashes and verification metadata."""

    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    email: Mapped[str] = mapped_column(String(255), unique=True, nullable=False, index=True)
    full_name: Mapped[str] = mapped_column(String(120), nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False, index=True)
    is_email_verified: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_platform_admin: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    email_verification_token_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    password_reset_token_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    password_reset_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_login_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    email_verified_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    onboarding_completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False
    )

    memberships: Mapped[list["OrganizationMemberRecord"]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )
    sessions: Mapped[list["UserSessionRecord"]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )


class UserSessionRecord(Base):
    """Server-side revocable session record backing signed bearer session tokens."""

    __tablename__ = "user_sessions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    active_organization_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("organizations.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    token_jti: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    is_revoked: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False, index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )
    revoked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    user: Mapped["UserRecord"] = relationship(back_populates="sessions")


class OrganizationRecord(Base):
    """Multi-tenant customer organization owning keys, BYOK providers, policies, and usage."""

    __tablename__ = "organizations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    slug: Mapped[str] = mapped_column(String(80), unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="active", nullable=False, index=True)
    created_by_user_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False
    )

    members: Mapped[list["OrganizationMemberRecord"]] = relationship(
        back_populates="organization", cascade="all, delete-orphan"
    )
    settings: Mapped["TenantSettingsRecord | None"] = relationship(
        back_populates="organization", cascade="all, delete-orphan", uselist=False
    )
    subscription: Mapped["OrganizationSubscriptionRecord | None"] = relationship(
        back_populates="organization", cascade="all, delete-orphan", uselist=False
    )


class OrganizationRoleRecord(Base):
    """Catalog of organization RBAC roles and permission sets."""

    __tablename__ = "organization_roles"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    slug: Mapped[str] = mapped_column(String(48), unique=True, nullable=False, index=True)
    display_name: Mapped[str] = mapped_column(String(80), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    permissions: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    is_system: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )


class OrganizationMemberRecord(Base):
    """Membership linking a SaaS user to an organization with a specific role."""

    __tablename__ = "organization_members"
    __table_args__ = (
        UniqueConstraint("organization_id", "user_id", name="uq_org_members_org_user"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    organization_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    role_slug: Mapped[str] = mapped_column(
        String(48), default="developer", nullable=False, index=True
    )
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    joined_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )

    organization: Mapped["OrganizationRecord"] = relationship(back_populates="members")
    user: Mapped["UserRecord"] = relationship(back_populates="memberships")


class OrganizationInvitationRecord(Base):
    """Organization team invitation token record (delivery stays queued until SMTP provider verified)."""

    __tablename__ = "organization_invitations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    organization_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    email: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    role_slug: Mapped[str] = mapped_column(String(48), default="developer", nullable=False)
    invited_by_user_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(24), default="pending", nullable=False)
    delivery_status: Mapped[str] = mapped_column(
        String(48), default="pending_email_provider", nullable=False
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )
    accepted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    declined_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    revoked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    revoked_by_user_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    resend_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    last_sent_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    outbox_message_id: Mapped[str | None] = mapped_column(
        String(96), nullable=True
    )


class TenantSettingsRecord(Base):
    """Per-organization routing, retention, and zero-paid enforcement settings."""

    __tablename__ = "tenant_settings"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    organization_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        unique=True,
        nullable=False,
        index=True,
    )
    default_fallback_model: Mapped[str | None] = mapped_column(
        String(160), default="qwen2.5:0.5b", nullable=True
    )
    enforce_zero_paid: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    log_retention_days: Mapped[int] = mapped_column(Integer, default=30, nullable=False)
    allowed_providers: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False
    )

    organization: Mapped["OrganizationRecord"] = relationship(back_populates="settings")


class TenantProviderConfigRecord(Base):
    """Tenant-owned BYOK provider configuration with SecretVault-encrypted credentials at rest."""

    __tablename__ = "tenant_provider_configs"
    __table_args__ = (
        UniqueConstraint(
            "organization_id", "provider_slug", name="uq_tenant_provider_org_slug"
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    organization_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    provider_slug: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    display_name: Mapped[str] = mapped_column(String(128), nullable=False)
    adapter_type: Mapped[str] = mapped_column(String(48), nullable=False)
    base_url: Mapped[str] = mapped_column(String(512), nullable=False)
    auth_required: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    # Encrypted at rest via SecretVault; NEVER returned via API responses
    encrypted_credential: Mapped[str | None] = mapped_column(Text, nullable=True)
    credential_hint: Mapped[str | None] = mapped_column(String(32), nullable=True)

    is_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    priority: Mapped[int] = mapped_column(Integer, default=100, nullable=False)
    free_tier_eligible: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    requires_billing: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    allowed_models: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    discovered_models: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    disabled_models: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    credential_version: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    encryption_key_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    credential_revoked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    validation_status: Mapped[str] = mapped_column(
        String(32), default="pending_validation", nullable=False
    )
    last_validated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_discovery_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_validation_error: Mapped[str | None] = mapped_column(String(256), nullable=True)
    config_version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    created_by_user_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False
    )


class SaasPlanRecord(Base):
    """Configurable subscription tier with quota and feature entitlements."""

    __tablename__ = "saas_plans"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    slug: Mapped[str] = mapped_column(String(48), unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False, index=True)
    plan_version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    monthly_price_usd: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    monthly_request_quota: Mapped[int | None] = mapped_column(Integer, nullable=True)
    monthly_token_quota: Mapped[int | None] = mapped_column(Integer, nullable=True)
    rpm_limit: Mapped[int] = mapped_column(Integer, default=30, nullable=False)
    tpm_limit: Mapped[int] = mapped_column(Integer, default=8000, nullable=False)
    max_members: Mapped[int | None] = mapped_column(Integer, nullable=True)
    max_api_keys: Mapped[int | None] = mapped_column(Integer, nullable=True)
    max_provider_configs: Mapped[int | None] = mapped_column(Integer, nullable=True)
    max_workspaces: Mapped[int | None] = mapped_column(Integer, nullable=True, default=1)
    max_concurrent_requests: Mapped[int] = mapped_column(Integer, default=2, nullable=False)
    log_retention_days: Mapped[int] = mapped_column(Integer, default=7, nullable=False)
    analytics_retention_days: Mapped[int] = mapped_column(Integer, default=30, nullable=False)
    support_level: Mapped[str] = mapped_column(String(32), default="community", nullable=False)
    allowed_strategies: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    allowed_providers: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    allowed_models: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    feature_flags: Mapped[dict[str, bool]] = mapped_column(JSON, default=dict, nullable=False)
    is_public: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False
    )


class OrganizationSubscriptionRecord(Base):
    """Organization subscription assignment and billing-period metadata."""

    __tablename__ = "organization_subscriptions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    organization_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        unique=True,
        nullable=False,
        index=True,
    )
    plan_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("saas_plans.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    # trialing | active | past_due | canceled | expired | suspended
    status: Mapped[str] = mapped_column(String(24), default="active", nullable=False)
    # Strictly zero_cost_sandbox while ZERO_PAID_API_POLICY=true
    billing_mode: Mapped[str] = mapped_column(
        String(32), default="zero_cost_sandbox", nullable=False
    )
    current_period_start: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )
    current_period_end: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    effective_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )
    grace_period_end: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    canceled_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    cancel_at_period_end: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False
    )

    organization: Mapped["OrganizationRecord"] = relationship(back_populates="subscription")
    plan: Mapped["SaasPlanRecord"] = relationship()


class OrganizationSubscriptionHistoryRecord(Base):
    """Immutable audit trail of subscription plan assignments and status transitions."""

    __tablename__ = "organization_subscription_history"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    organization_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    subscription_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("organization_subscriptions.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    previous_plan_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    previous_plan_slug: Mapped[str | None] = mapped_column(String(48), nullable=True)
    new_plan_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    new_plan_slug: Mapped[str | None] = mapped_column(String(48), nullable=True)
    previous_status: Mapped[str | None] = mapped_column(String(24), nullable=True)
    new_status: Mapped[str] = mapped_column(String(24), nullable=False)
    changed_by_user_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    actor_subject: Mapped[str] = mapped_column(String(120), nullable=False)
    reason: Mapped[str | None] = mapped_column(String(256), nullable=True)
    effective_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )


class OrganizationUsagePeriodRecord(Base):
    """Authoritative PostgreSQL monthly quota ledger keyed by UTC YYYY-MM per organization."""

    __tablename__ = "organization_usage_periods"
    __table_args__ = (
        UniqueConstraint("organization_id", "period_key", name="uq_org_usage_period"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    organization_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    period_key: Mapped[str] = mapped_column(String(7), nullable=False, index=True)
    period_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    period_end: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    requests_used: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    requests_reserved: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    input_tokens: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    output_tokens: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    total_tokens: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    tokens_reserved: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    unavailable_token_requests: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    in_flight_requests: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    last_reconciled_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False
    )


class OrganizationUsageLedgerRecord(Base):
    """Idempotent per-logical-request usage accounting row preventing retry/failover double counts."""

    __tablename__ = "organization_usage_ledger"
    __table_args__ = (
        UniqueConstraint("request_id", name="uq_org_usage_ledger_request_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    organization_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    api_key_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    user_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    request_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    period_key: Mapped[str] = mapped_column(String(7), nullable=False, index=True)
    provider: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    model: Mapped[str] = mapped_column(String(160), nullable=False, index=True)
    request_status: Mapped[str] = mapped_column(String(24), nullable=False)
    execution_outcome: Mapped[str] = mapped_column(String(32), nullable=False)
    input_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    output_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    total_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    usage_reported: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    counted_against_quota: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    request_timestamp: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False, index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )


class BillingInvoiceRecord(Base):
    """Commercial billing readiness & sandbox invoice ledger (Decimal accounting, immutable when issued)."""

    __tablename__ = "billing_invoices"
    __table_args__ = (
        UniqueConstraint("organization_id", "idempotency_key", name="uq_billing_invoices_org_idemp"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    organization_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    subscription_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("organization_subscriptions.id", ondelete="SET NULL"),
        nullable=True,
    )
    pricing_version_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("billing_pricing_versions.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    invoice_number: Mapped[str] = mapped_column(String(48), unique=True, nullable=False)
    billing_period_key: Mapped[str | None] = mapped_column(String(7), nullable=True, index=True)
    period_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    period_end: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    currency: Mapped[str] = mapped_column(String(8), default="USD", nullable=False)
    plan_slug: Mapped[str | None] = mapped_column(String(48), nullable=True)

    total_requests: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    total_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    reported_input_tokens: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    reported_output_tokens: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    unavailable_token_requests: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    billable_requests: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    billable_tokens: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)

    subscription_amount: Mapped[Decimal] = mapped_column(
        Numeric(12, 4), default=Decimal("0.0000"), nullable=False
    )
    usage_amount: Mapped[Decimal] = mapped_column(
        Numeric(12, 4), default=Decimal("0.0000"), nullable=False
    )
    adjustments_amount: Mapped[Decimal] = mapped_column(
        Numeric(12, 4), default=Decimal("0.0000"), nullable=False
    )
    tax_rate_pct: Mapped[Decimal] = mapped_column(
        Numeric(6, 4), default=Decimal("0.0000"), nullable=False
    )
    tax_amount: Mapped[Decimal] = mapped_column(
        Numeric(12, 4), default=Decimal("0.0000"), nullable=False
    )
    total_amount: Mapped[Decimal] = mapped_column(
        Numeric(12, 4), default=Decimal("0.0000"), nullable=False
    )
    amount_usd: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)

    pricing_available: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    pricing_snapshot: Mapped[dict[str, object]] = mapped_column(JSON, default=dict, nullable=False)
    line_items: Mapped[list[dict[str, object]]] = mapped_column(JSON, default=list, nullable=False)

    # DRAFT | ISSUED | PAYMENT_PENDING | PAID | FAILED | VOID | OVERDUE | sandbox_issued
    status: Mapped[str] = mapped_column(String(24), default="ISSUED", nullable=False, index=True)
    idempotency_key: Mapped[str | None] = mapped_column(String(80), nullable=True)
    is_sandbox: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    due_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    issued_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    paid_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    voided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )