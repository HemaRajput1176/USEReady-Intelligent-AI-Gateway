"""Pydantic v2 schemas for Phase 12 Commercial SaaS multi-tenancy, RBAC, BYOK, plans, and billing readiness."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


OrgRoleSlug = Literal["org_owner", "org_admin", "developer", "billing_manager", "analyst"]


class SaasRegisterRequest(BaseModel):
    email: str = Field(min_length=5, max_length=255)
    full_name: str = Field(min_length=2, max_length=120)
    password: str = Field(min_length=8, max_length=128)
    organization_name: str | None = Field(default=None, min_length=2, max_length=120)


class SaasLoginRequest(BaseModel):
    email: str = Field(min_length=5, max_length=255)
    password: str = Field(min_length=1, max_length=128)
    organization_id: str | None = None


class SaasUserProfileSchema(BaseModel):
    id: str
    email: str
    full_name: str
    is_active: bool
    is_email_verified: bool
    is_platform_admin: bool
    last_login_at: datetime | None
    created_at: datetime


class OrganizationSummarySchema(BaseModel):
    id: str
    slug: str
    name: str
    status: str
    role: str
    permissions: list[str]
    created_at: datetime


class SaasAuthResponse(BaseModel):
    access_token: str
    token_type: str = "Bearer"
    expires_at: datetime
    user: SaasUserProfileSchema
    active_organization: OrganizationSummarySchema | None
    organizations: list[OrganizationSummarySchema]
    email_verification_status: str = "pending_email_provider"


class SaasMeResponse(BaseModel):
    user: SaasUserProfileSchema
    active_organization: OrganizationSummarySchema | None
    organizations: list[OrganizationSummarySchema]


class PasswordResetRequestSchema(BaseModel):
    email: str = Field(min_length=5, max_length=255)


class PasswordResetRequestResponseSchema(BaseModel):
    accepted: bool
    delivery_status: str = "pending_email_provider"
    detail: str
    reset_token_preview: str | None = None


class OrganizationCreateRequest(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    slug: str | None = Field(default=None, min_length=2, max_length=80)


class OrganizationSwitchRequest(BaseModel):
    organization_id: str = Field(min_length=1, max_length=36)


class OrganizationMemberSchema(BaseModel):
    id: str
    user_id: str
    email: str
    full_name: str
    role_slug: str
    is_active: bool
    joined_at: datetime


class OrganizationInviteCreateRequest(BaseModel):
    email: str = Field(min_length=5, max_length=255)
    role_slug: str = Field(default="developer", min_length=2, max_length=48)


class OrganizationInviteSchema(BaseModel):
    id: str
    organization_id: str
    email: str
    role_slug: str
    status: str
    delivery_status: str
    expires_at: datetime
    created_at: datetime
    accepted_at: datetime | None = None
    declined_at: datetime | None = None
    revoked_at: datetime | None = None
    resend_count: int = 0
    last_sent_at: datetime | None = None


class OrganizationInviteCreateResponse(BaseModel):
    invitation: OrganizationInviteSchema
    invitation_token_once: str | None = None
    notice: str


class OrganizationInviteAcceptRequest(BaseModel):
    token: str = Field(min_length=10, max_length=256)


class OrganizationInviteActionResponse(BaseModel):
    invitation: OrganizationInviteSchema
    delivery_status: str
    detail: str


class MemberRoleUpdateRequest(BaseModel):
    role_slug: OrgRoleSlug


class TenantSettingsSchema(BaseModel):
    organization_id: str
    default_fallback_model: str | None
    enforce_zero_paid: bool
    log_retention_days: int
    allowed_providers: list[str]
    updated_at: datetime


class TenantSettingsUpdateRequest(BaseModel):
    default_fallback_model: str | None = Field(default="qwen2.5:0.5b", max_length=160)
    log_retention_days: int = Field(default=30, ge=1, le=730)
    allowed_providers: list[str] = Field(default_factory=list, max_length=20)


class TenantApiKeyCreateRequest(BaseModel):
    name: str = Field(min_length=2, max_length=100)
    description: str | None = Field(default=None, max_length=300)
    role: Literal["gateway", "admin"] = "gateway"
    scopes: list[str] = Field(default_factory=lambda: ["chat:completions", "usage:read"])
    rpm_limit: int | None = Field(default=None, ge=1, le=10000)
    tpm_limit: int | None = Field(default=None, ge=100, le=10000000)
    expires_in_days: int | None = Field(default=None, ge=1, le=3650)


class TenantApiKeySummarySchema(BaseModel):
    key_id: str
    organization_id: str
    name: str
    description: str | None
    key_prefix: str
    role: str
    scopes: list[str]
    is_active: bool
    rpm_limit: int | None
    tpm_limit: int | None
    created_by: str
    revoked_by: str | None
    created_at: datetime
    expires_at: datetime | None
    last_used_at: datetime | None
    revoked_at: datetime | None


class TenantApiKeyCreateResponse(BaseModel):
    api_key: str
    warning: str = "Store this key securely now. It is displayed only once."
    item: TenantApiKeySummarySchema


class TenantProviderUpsertRequest(BaseModel):
    provider_slug: str = Field(min_length=2, max_length=64)
    display_name: str = Field(min_length=2, max_length=128)
    adapter_type: Literal["ollama", "openai_compatible", "gemini_free"]
    base_url: str = Field(min_length=8, max_length=512)
    auth_required: bool = True
    credential: str | None = Field(default=None, max_length=512)
    is_enabled: bool = True
    priority: int = Field(default=100, ge=1, le=1000)
    free_tier_eligible: bool = True
    requires_billing: bool = False
    allowed_models: list[str] = Field(default_factory=list, max_length=100)
    disabled_models: list[str] = Field(default_factory=list, max_length=100)
    expected_version: int | None = Field(default=None, ge=1)


class TenantProviderUpdateRequest(BaseModel):
    display_name: str | None = Field(default=None, min_length=2, max_length=128)
    base_url: str | None = Field(default=None, min_length=8, max_length=512)
    auth_required: bool | None = None
    is_enabled: bool | None = None
    priority: int | None = Field(default=None, ge=1, le=1000)
    allowed_models: list[str] | None = Field(default=None, max_length=100)
    disabled_models: list[str] | None = Field(default=None, max_length=100)
    expected_version: int | None = Field(default=None, ge=1)


class TenantProviderRotateCredentialRequest(BaseModel):
    new_credential: str | None = Field(default=None, min_length=4, max_length=512)
    reencrypt_only: bool = False
    expected_version: int | None = Field(default=None, ge=1)


class TenantProviderModelsUpdateRequest(BaseModel):
    allowed_models: list[str] = Field(default_factory=list, max_length=100)
    disabled_models: list[str] = Field(default_factory=list, max_length=100)
    expected_version: int | None = Field(default=None, ge=1)


class TenantProviderSummarySchema(BaseModel):
    id: str
    organization_id: str
    provider_slug: str
    display_name: str
    adapter_type: str
    base_url: str
    auth_required: bool
    has_credential: bool
    credential_hint: str | None
    credential_version: int
    encryption_key_id: str | None
    credential_revoked_at: datetime | None
    is_enabled: bool
    priority: int
    free_tier_eligible: bool
    requires_billing: bool
    allowed_models: list[str]
    discovered_models: list[str]
    disabled_models: list[str]
    validation_status: str
    last_validated_at: datetime | None
    last_discovery_at: datetime | None
    last_validation_error: str | None
    config_version: int
    created_at: datetime
    updated_at: datetime


class TenantProviderValidationResponse(BaseModel):
    reachable: bool
    validation_status: str
    error_category: str | None = None
    sanitized_error: str | None = None
    discovered_models: list[str] = Field(default_factory=list)
    provider: TenantProviderSummarySchema


class TenantProviderDiscoveryResponse(BaseModel):
    provider_slug: str
    discovered_models: list[str]
    model_count: int
    provider: TenantProviderSummarySchema


class SaasPlanSchema(BaseModel):
    id: str
    slug: str
    name: str
    description: str = ""
    is_active: bool = True
    plan_version: int = 1
    monthly_price_usd: float
    monthly_request_quota: int | None
    monthly_token_quota: int | None
    rpm_limit: int
    tpm_limit: int
    max_members: int | None
    max_api_keys: int | None
    max_provider_configs: int | None
    max_workspaces: int | None = 1
    max_concurrent_requests: int = 2
    log_retention_days: int
    analytics_retention_days: int
    support_level: str
    allowed_strategies: list[str]
    allowed_providers: list[str] = Field(default_factory=list)
    allowed_models: list[str] = Field(default_factory=list)
    feature_flags: dict[str, bool] = Field(default_factory=dict)
    is_public: bool
    updated_at: datetime | None = None


class AdminPlanCreateRequest(BaseModel):
    slug: str = Field(min_length=2, max_length=48, pattern=r"^[a-z0-9][a-z0-9_-]*$")
    name: str = Field(min_length=2, max_length=80)
    description: str = Field(default="", max_length=500)
    monthly_price_usd: float = Field(default=0.0, ge=0.0)
    monthly_request_quota: int | None = Field(default=None, ge=1)
    monthly_token_quota: int | None = Field(default=None, ge=1)
    rpm_limit: int = Field(default=30, ge=1, le=100000)
    tpm_limit: int = Field(default=8000, ge=100, le=100000000)
    max_members: int | None = Field(default=3, ge=1)
    max_api_keys: int | None = Field(default=5, ge=1)
    max_provider_configs: int | None = Field(default=2, ge=1)
    max_workspaces: int | None = Field(default=1, ge=1)
    max_concurrent_requests: int = Field(default=2, ge=1, le=1000)
    log_retention_days: int = Field(default=7, ge=1, le=3650)
    analytics_retention_days: int = Field(default=30, ge=1, le=3650)
    support_level: str = Field(default="community", min_length=2, max_length=32)
    allowed_strategies: list[str] = Field(default_factory=lambda: ["priority", "fallback"])
    allowed_providers: list[str] = Field(default_factory=list)
    allowed_models: list[str] = Field(default_factory=list)
    feature_flags: dict[str, bool] = Field(default_factory=dict)
    is_public: bool = True
    is_active: bool = True


class AdminPlanUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=80)
    description: str | None = Field(default=None, max_length=500)
    monthly_request_quota: int | None = Field(default=None, ge=1)
    clear_monthly_request_quota: bool = False
    monthly_token_quota: int | None = Field(default=None, ge=1)
    clear_monthly_token_quota: bool = False
    rpm_limit: int | None = Field(default=None, ge=1, le=100000)
    tpm_limit: int | None = Field(default=None, ge=100, le=100000000)
    max_members: int | None = Field(default=None, ge=1)
    max_api_keys: int | None = Field(default=None, ge=1)
    max_provider_configs: int | None = Field(default=None, ge=1)
    max_workspaces: int | None = Field(default=None, ge=1)
    max_concurrent_requests: int | None = Field(default=None, ge=1, le=1000)
    log_retention_days: int | None = Field(default=None, ge=1, le=3650)
    analytics_retention_days: int | None = Field(default=None, ge=1, le=3650)
    support_level: str | None = Field(default=None, min_length=2, max_length=32)
    allowed_strategies: list[str] | None = None
    allowed_providers: list[str] | None = None
    allowed_models: list[str] | None = None
    feature_flags: dict[str, bool] | None = None
    is_public: bool | None = None
    is_active: bool | None = None
    expected_version: int | None = Field(default=None, ge=1)


SubscriptionStateType = Literal["active", "trialing", "past_due", "canceled", "expired", "suspended"]


class AdminOrgPlanAssignRequest(BaseModel):
    plan_slug: str | None = Field(default=None, min_length=2, max_length=48)
    status: SubscriptionStateType | None = None
    organization_status: Literal["active", "suspended"] | None = None
    reason: str | None = Field(default=None, max_length=256)
    grace_period_days: int | None = Field(default=None, ge=0, le=60)
    cancel_at_period_end: bool | None = None
    reset_period: bool = False


class EntitlementStatusSchema(BaseModel):
    organization_id: str
    organization_status: str = "active"
    plan_slug: str
    plan_name: str
    plan_version: int = 1
    plan_is_active: bool = True
    subscription_status: str
    billing_mode: str
    current_period_start: datetime
    current_period_end: datetime
    period_key: str = ""
    reset_at: datetime | None = None
    effective_at: datetime | None = None
    grace_period_end: datetime | None = None
    canceled_at: datetime | None = None
    requests_used_period: int
    tokens_used_period: int | None
    monthly_request_quota: int | None
    monthly_token_quota: int | None
    remaining_requests: int | None
    remaining_tokens: int | None
    rpm_limit: int = 30
    tpm_limit: int = 8000
    max_concurrent_requests: int = 2
    in_flight_requests: int = 0
    members_count: int
    max_members: int | None
    api_keys_count: int
    max_api_keys: int | None
    provider_configs_count: int
    max_provider_configs: int | None
    max_workspaces: int | None = 1
    allowed_strategies: list[str] = Field(default_factory=list)
    allowed_providers: list[str] = Field(default_factory=list)
    allowed_models: list[str] = Field(default_factory=list)
    feature_flags: dict[str, bool] = Field(default_factory=dict)
    quota_exceeded: bool
    denial_reason: str | None = None


class PlanAssignRequest(BaseModel):
    plan_slug: str = Field(min_length=2, max_length=48)


class SubscriptionHistoryItemSchema(BaseModel):
    id: str
    previous_plan_slug: str | None
    new_plan_slug: str | None
    previous_status: str | None
    new_status: str
    actor_subject: str
    reason: str | None
    effective_at: datetime
    created_at: datetime


class SubscriptionDetailResponse(BaseModel):
    organization_id: str
    organization_name: str
    organization_status: str
    subscription_id: str
    plan: SaasPlanSchema
    status: str
    billing_mode: str
    current_period_start: datetime
    current_period_end: datetime
    effective_at: datetime
    grace_period_end: datetime | None
    canceled_at: datetime | None
    cancel_at_period_end: bool
    history: list[SubscriptionHistoryItemSchema]


class UsagePeriodQuotaSchema(BaseModel):
    organization_id: str
    period_key: str
    period_start: datetime
    period_end: datetime
    reset_at: datetime
    requests_used: int
    requests_reserved: int
    monthly_request_quota: int | None
    remaining_requests: int | None
    request_usage_pct: float | None
    input_tokens: int
    output_tokens: int
    total_tokens: int
    tokens_reserved: int
    monthly_token_quota: int | None
    remaining_tokens: int | None
    token_usage_pct: float | None
    unavailable_token_requests: int
    in_flight_requests: int
    max_concurrent_requests: int
    rpm_limit: int
    tpm_limit: int
    rpm_used_current_window: int
    tpm_used_current_window: int
    quota_exceeded: bool
    warnings: list[str]
    last_reconciled_at: datetime | None


class UsageLedgerItemSchema(BaseModel):
    id: str
    request_id: str
    api_key_id: str | None
    user_id: str | None
    period_key: str
    provider: str | None
    model: str
    request_status: str
    execution_outcome: str
    input_tokens: int | None
    output_tokens: int | None
    total_tokens: int | None
    usage_reported: bool
    counted_against_quota: bool
    request_timestamp: datetime


class OrganizationUsageBreakdownItemSchema(BaseModel):
    key: str
    requests: int
    succeeded: int
    failed: int
    input_tokens: int
    output_tokens: int
    total_tokens: int
    unavailable_token_requests: int


class OrganizationUsageSummaryResponse(BaseModel):
    organization_id: str
    period_key: str
    period_start: datetime
    period_end: datetime
    plan: SaasPlanSchema
    entitlements: EntitlementStatusSchema
    quota: UsagePeriodQuotaSchema
    total_requests: int
    successful_requests: int
    failed_requests: int
    unavailable_token_requests: int
    input_tokens: int | None
    output_tokens: int | None
    total_tokens: int | None
    daily: list[OrganizationUsageBreakdownItemSchema]
    by_provider: list[OrganizationUsageBreakdownItemSchema]
    by_model: list[OrganizationUsageBreakdownItemSchema]
    by_status: list[OrganizationUsageBreakdownItemSchema]


class OrganizationUsageHistoryResponse(BaseModel):
    organization_id: str
    period_key: str | None = None
    total: int
    limit: int
    offset: int
    items: list[UsageLedgerItemSchema]


class QuotaReconcileResponse(BaseModel):
    organization_id: str
    period_key: str
    requests_used: int
    input_tokens: int
    output_tokens: int
    total_tokens: int
    unavailable_token_requests: int
    cleared_stale_reservations: int
    redis_synced: bool
    reconciled_at: datetime


class SandboxInvoiceCreateRequest(BaseModel):
    idempotency_key: str | None = Field(default=None, max_length=80)


class BillingInvoiceSchema(BaseModel):
    id: str
    organization_id: str
    subscription_id: str | None
    invoice_number: str
    period_start: datetime
    period_end: datetime
    total_requests: int
    total_tokens: int
    amount_usd: float
    status: str
    is_sandbox: bool
    created_at: datetime


class PlatformOverviewResponse(BaseModel):
    total_organizations: int
    total_users: int
    total_requests: int
    total_reported_tokens: int | None
    zero_paid_api_policy: bool
    organizations: list[dict[str, object]]


# ----------------------------------------------------------------------
# Phase 15: Verification, Password Recovery, Email Admin & Onboarding
# ----------------------------------------------------------------------


class EmailVerifyRequest(BaseModel):
    token: str = Field(min_length=10, max_length=256)


class EmailVerifyResponse(BaseModel):
    verified: bool
    already_verified: bool = False
    email: str
    detail: str


class ResendVerificationRequest(BaseModel):
    email: str | None = Field(default=None, min_length=5, max_length=255)


class ResendVerificationResponse(BaseModel):
    accepted: bool
    delivery_status: str
    detail: str


class PasswordResetConfirmRequest(BaseModel):
    token: str = Field(min_length=10, max_length=256)
    new_password: str = Field(min_length=8, max_length=128)


class PasswordResetConfirmResponse(BaseModel):
    reset: bool
    sessions_revoked: int
    detail: str


class OnboardingStepSchema(BaseModel):
    key: str
    title: str
    completed: bool
    detail: str


class OnboardingStatusResponse(BaseModel):
    user_id: str
    email: str
    email_verified: bool
    active_organization_id: str | None
    active_organization_name: str | None
    current_step: str
    completed_steps: int
    total_steps: int
    onboarding_completed: bool
    onboarding_completed_at: datetime | None
    ollama_ready: bool
    api_keys_count: int
    providers_count: int
    requests_count: int
    steps: list[OnboardingStepSchema]


class OnboardingCompleteStepRequest(BaseModel):
    step_key: Literal["review_usage", "complete_onboarding"]


class AdminEmailConfigStatusSchema(BaseModel):
    email_enabled: bool
    configured: bool
    provider: str
    status_code: str
    status_message: str
    smtp_host_configured: bool
    smtp_port: int
    smtp_use_tls: bool
    smtp_use_ssl: bool
    tls_cert_verification: bool
    from_email: str
    app_public_url: str


class AdminEmailOutboxItemSchema(BaseModel):
    id: str
    message_id: str
    recipient_email: str
    organization_id: str | None
    email_type: str
    template_version: str
    subject: str
    provider_name: str
    status: str
    attempts: int
    max_attempts: int
    last_error_code: str | None
    last_error_summary: str | None
    created_at: datetime
    scheduled_at: datetime
    sent_at: datetime | None
    failed_at: datetime | None
    next_retry_at: datetime | None


class AdminEmailOutboxListResponseSchema(BaseModel):
    total: int
    limit: int
    offset: int
    items: list[AdminEmailOutboxItemSchema]


class AdminEmailAttemptItemSchema(BaseModel):
    id: str
    outbox_id: str
    attempt_number: int
    provider: str
    status: str
    response_code: int | None
    sanitized_error_code: str | None
    sanitized_error_detail: str | None
    duration_ms: int | None
    attempted_at: datetime


class AdminEmailAttemptListResponseSchema(BaseModel):
    total: int
    limit: int
    offset: int
    items: list[AdminEmailAttemptItemSchema]


class AdminEmailStatusResponseSchema(BaseModel):
    config: AdminEmailConfigStatusSchema
    worker: dict[str, object]
    queue: dict[str, int]


class AdminEmailRetryResponseSchema(BaseModel):
    requeued: bool
    message_id: str
    status: str
    detail: str
