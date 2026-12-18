"""Service layer for Phase 12 multi-tenant SaaS accounts, organizations, RBAC, BYOK vault, and entitlements."""

from datetime import datetime, timedelta, timezone
import re
import secrets

from urllib.parse import urlparse

import httpx
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.exceptions import (
    AuthenticationError,
    AuthorizationError,
    BudgetRestrictionError,
    GatewayException,
    ProviderUnavailableError,
)
from app.core.logging import redact_sensitive_text, request_id_ctx
from app.core.security import (
    SecretVault,
    generate_virtual_api_key,
    hash_api_key,
    hash_password,
    issue_session_token,
    validate_outbound_url,
    verify_password,
)
from app.db.redis import ensure_redis_ready
from app.db.session import get_session_factory
from app.providers.adapters import OpenAICompatibleFreeAdapter
from app.providers.ollama import DiscoveryFetchError, OllamaProvider
from app.models.audit import AdminAuditLog
from app.models.observability import GatewayRequest
from app.models.saas import (
    SYSTEM_ORGANIZATION_ROLES,
    BillingInvoiceRecord,
    OrganizationInvitationRecord,
    OrganizationMemberRecord,
    OrganizationRecord,
    OrganizationRoleRecord,
    OrganizationSubscriptionHistoryRecord,
    SaasPlanRecord,
    TenantProviderConfigRecord,
    TenantSettingsRecord,
    UserRecord,
    UserSessionRecord,
)
from app.repositories.api_key_repository import ApiKeyRepository
from app.repositories.email_repository import EmailDeliveryRepository
from app.repositories.saas_repository import SaasRepository
from app.services.email_providers import EmailConfigurationService
from app.services.email_service import EmailService, PublicEndpointRateLimiter
from app.services.entitlement_service import EntitlementEngine
from app.services.usage_quota_service import UsageQuotaService, utc_month_bounds
from app.schemas.saas import (
    AdminOrgPlanAssignRequest,
    AdminPlanCreateRequest,
    AdminPlanUpdateRequest,
    BillingInvoiceSchema,
    EntitlementStatusSchema,
    MemberRoleUpdateRequest,
    OrganizationCreateRequest,
    OrganizationInviteAcceptRequest,
    OrganizationInviteActionResponse,
    OrganizationInviteCreateRequest,
    OrganizationInviteCreateResponse,
    OrganizationInviteSchema,
    OrganizationMemberSchema,
    OrganizationSummarySchema,
    OrganizationUsageBreakdownItemSchema,
    OrganizationUsageHistoryResponse,
    OrganizationUsageSummaryResponse,
    PasswordResetRequestResponseSchema,
    PlanAssignRequest,
    PlatformOverviewResponse,
    QuotaReconcileResponse,
    SaasAuthResponse,
    SaasLoginRequest,
    SaasMeResponse,
    SaasPlanSchema,
    SaasRegisterRequest,
    SaasUserProfileSchema,
    SandboxInvoiceCreateRequest,
    SubscriptionDetailResponse,
    SubscriptionHistoryItemSchema,
    TenantApiKeyCreateRequest,
    TenantApiKeyCreateResponse,
    TenantApiKeySummarySchema,
    TenantProviderDiscoveryResponse,
    TenantProviderModelsUpdateRequest,
    TenantProviderRotateCredentialRequest,
    TenantProviderSummarySchema,
    TenantProviderUpdateRequest,
    TenantProviderUpsertRequest,
    TenantProviderValidationResponse,
    TenantSettingsSchema,
    TenantSettingsUpdateRequest,
    UsageLedgerItemSchema,
    UsagePeriodQuotaSchema,
)

_PAID_ONLY_HOSTNAMES = frozenset(
    {
        "api.openai.com",
        "api.anthropic.com",
        "api.cohere.ai",
        "api.cohere.com",
        "api.perplexity.ai",
    }
)


def _byok_aad(organization_id: str, provider_slug: str) -> str:
    return f"{organization_id}:{provider_slug}"


def _enforce_zero_paid_byok_policy(
    *,
    settings: Settings,
    adapter_type: str,
    base_url: str,
    free_tier_eligible: bool,
    requires_billing: bool,
) -> None:
    if settings.zero_paid_api_policy or not settings.allow_paid_providers:
        if requires_billing or not free_tier_eligible:
            raise BudgetRestrictionError(
                "Paid or billing-enabled providers are blocked by ZERO_PAID_API_POLICY=true."
            )
        hostname = (urlparse(base_url.strip()).hostname or "").lower().rstrip(".")
        if hostname in _PAID_ONLY_HOSTNAMES or hostname.endswith(".openai.azure.com"):
            raise BudgetRestrictionError(
                f"Host '{hostname}' requires paid billing and is blocked by ZERO_PAID_API_POLICY=true."
            )
    _ = adapter_type


async def _record_security_denial_audit(
    *,
    organization_id: str,
    action: str,
    target_id: str,
    actor_subject: str,
    actor_user_id: str | None,
    detail: str,
) -> None:
    factory = get_session_factory()
    if factory is None:
        return
    try:
        async with factory() as audit_sess:
            async with audit_sess.begin():
                audit_sess.add(
                    AdminAuditLog(
                        organization_id=organization_id,
                        action=action,
                        target_type="tenant_provider_config",
                        target_id=target_id,
                        actor_subject=actor_subject[:64],
                        actor_user_id=actor_user_id,
                        actor_key_id=None,
                        request_id=request_id_ctx.get("-") or "-",
                        detail=redact_sensitive_text(detail),
                    )
                )
    except Exception:
        pass

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _to_user_profile(user: UserRecord) -> SaasUserProfileSchema:
    return SaasUserProfileSchema(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        is_active=user.is_active,
        is_email_verified=user.is_email_verified,
        is_platform_admin=user.is_platform_admin,
        last_login_at=user.last_login_at,
        created_at=user.created_at,
    )


async def _resolve_role_permissions(
    session: AsyncSession, role_slug: str
) -> list[str]:
    row = (
        await session.execute(
            select(OrganizationRoleRecord).where(OrganizationRoleRecord.slug == role_slug)
        )
    ).scalar_one_or_none()
    if row is not None and isinstance(row.permissions, list):
        return [str(p) for p in row.permissions]
    meta = SYSTEM_ORGANIZATION_ROLES.get(role_slug, {})
    return list(meta.get("permissions", []))  # type: ignore[arg-type]


async def _build_org_summaries(
    session: AsyncSession, repo: SaasRepository, user_id: str
) -> list[OrganizationSummarySchema]:
    memberships = await repo.list_user_organizations(user_id)
    summaries: list[OrganizationSummarySchema] = []
    for org, member in memberships:
        perms = await _resolve_role_permissions(session, member.role_slug)
        summaries.append(
            OrganizationSummarySchema(
                id=org.id,
                slug=org.slug,
                name=org.name,
                status=org.status,
                role=member.role_slug,
                permissions=perms,
                created_at=org.created_at,
            )
        )
    return summaries


async def _record_audit(
    session: AsyncSession,
    *,
    organization_id: str | None,
    action: str,
    target_type: str,
    target_id: str,
    actor_subject: str,
    actor_user_id: str | None,
    actor_key_id: str | None,
    detail: str,
) -> None:
    session.add(
        AdminAuditLog(
            organization_id=organization_id,
            action=action,
            target_type=target_type,
            target_id=target_id,
            actor_subject=actor_subject[:64],
            actor_user_id=actor_user_id,
            actor_key_id=actor_key_id,
            request_id=request_id_ctx.get("-") or "-",
            detail=detail,
        )
    )


def _to_tenant_key_summary(rec) -> TenantApiKeySummarySchema:  # type: ignore[no-untyped-def]
    return TenantApiKeySummarySchema(
        key_id=rec.key_id,
        organization_id=str(rec.organization_id or ""),
        name=rec.name,
        description=rec.description,
        key_prefix=rec.key_prefix,
        role=rec.role,
        scopes=list(rec.scopes) if isinstance(rec.scopes, list) else ["chat:completions"],
        is_active=rec.is_active,
        rpm_limit=rec.rpm_limit,
        tpm_limit=rec.tpm_limit,
        created_by=rec.created_by,
        revoked_by=rec.revoked_by,
        created_at=rec.created_at,
        expires_at=rec.expires_at,
        last_used_at=rec.last_used_at,
        revoked_at=rec.revoked_at,
    )


def _to_provider_summary(rec: TenantProviderConfigRecord) -> TenantProviderSummarySchema:
    return TenantProviderSummarySchema(
        id=rec.id,
        organization_id=rec.organization_id,
        provider_slug=rec.provider_slug,
        display_name=rec.display_name,
        adapter_type=rec.adapter_type,
        base_url=rec.base_url,
        auth_required=rec.auth_required,
        has_credential=bool(rec.encrypted_credential),
        credential_hint=rec.credential_hint,
        credential_version=int(getattr(rec, "credential_version", 0) or 0),
        encryption_key_id=getattr(rec, "encryption_key_id", None),
        credential_revoked_at=getattr(rec, "credential_revoked_at", None),
        is_enabled=rec.is_enabled,
        priority=int(getattr(rec, "priority", 100) or 100),
        free_tier_eligible=rec.free_tier_eligible,
        requires_billing=rec.requires_billing,
        allowed_models=list(rec.allowed_models or []),
        discovered_models=list(getattr(rec, "discovered_models", []) or []),
        disabled_models=list(getattr(rec, "disabled_models", []) or []),
        validation_status=rec.validation_status,
        last_validated_at=rec.last_validated_at,
        last_discovery_at=getattr(rec, "last_discovery_at", None),
        last_validation_error=getattr(rec, "last_validation_error", None),
        config_version=int(getattr(rec, "config_version", 1) or 1),
        created_at=rec.created_at,
        updated_at=rec.updated_at,
    )


def _to_plan_schema(plan: SaasPlanRecord) -> SaasPlanSchema:
    return SaasPlanSchema(
        id=plan.id,
        slug=plan.slug,
        name=plan.name,
        description=str(getattr(plan, "description", "") or ""),
        is_active=bool(getattr(plan, "is_active", True)),
        plan_version=int(getattr(plan, "plan_version", 1) or 1),
        monthly_price_usd=float(plan.monthly_price_usd),
        monthly_request_quota=plan.monthly_request_quota,
        monthly_token_quota=plan.monthly_token_quota,
        rpm_limit=plan.rpm_limit,
        tpm_limit=plan.tpm_limit,
        max_members=plan.max_members,
        max_api_keys=plan.max_api_keys,
        max_provider_configs=plan.max_provider_configs,
        max_workspaces=getattr(plan, "max_workspaces", 1),
        max_concurrent_requests=int(getattr(plan, "max_concurrent_requests", 2) or 2),
        log_retention_days=plan.log_retention_days,
        analytics_retention_days=plan.analytics_retention_days,
        support_level=plan.support_level,
        allowed_strategies=list(plan.allowed_strategies or []),
        allowed_providers=list(getattr(plan, "allowed_providers", None) or []),
        allowed_models=list(getattr(plan, "allowed_models", None) or []),
        feature_flags={
            str(k): bool(v)
            for k, v in (getattr(plan, "feature_flags", None) or {}).items()
        },
        is_public=plan.is_public,
        updated_at=getattr(plan, "updated_at", None),
    )


def _to_invoice_schema(inv: BillingInvoiceRecord) -> BillingInvoiceSchema:
    return BillingInvoiceSchema(
        id=inv.id,
        organization_id=inv.organization_id,
        subscription_id=inv.subscription_id,
        invoice_number=inv.invoice_number,
        period_start=inv.period_start,
        period_end=inv.period_end,
        total_requests=inv.total_requests,
        total_tokens=inv.total_tokens,
        amount_usd=float(inv.amount_usd),
        status=inv.status,
        is_sandbox=inv.is_sandbox,
        created_at=inv.created_at,
    )


class SaasService:
    """Cohesive SaaS business logic enforcing tenant isolation, RBAC, BYOK encryption, and zero-paid constraints."""

    @staticmethod
    async def register_user(
        session: AsyncSession,
        *,
        settings: Settings,
        payload: SaasRegisterRequest,
    ) -> SaasAuthResponse:
        if not settings.saas_registration_enabled:
            raise AuthorizationError("Self-service SaaS registration is currently disabled.")

        normalized_email = payload.email.strip().lower()
        if not _EMAIL_RE.match(normalized_email):
            raise GatewayException(
                "Invalid email address format.",
                status_code=422,
                error_code="validation_error",
            )

        await PublicEndpointRateLimiter.check_and_consume(
            settings, action="register", identity_key=normalized_email
        )

        if not payload.password.strip() or payload.password.strip().lower() == normalized_email:
            raise GatewayException(
                "Password cannot be blank or identical to your email address.",
                status_code=422,
                error_code="validation_error",
            )

        repo = SaasRepository(session)
        await repo.ensure_system_seeds()

        existing = await repo.get_user_by_email(normalized_email)
        if existing is not None:
            raise GatewayException(
                "An account with this email address already exists.",
                status_code=409,
                error_code="conflict",
            )

        try:
            pwd_hash = hash_password(payload.password)
        except ValueError as exc:
            raise GatewayException(
                str(exc), status_code=422, error_code="validation_error"
            ) from exc

        verif_token = f"uver_{secrets.token_urlsafe(32)}"
        verif_hash = hash_api_key(verif_token, pepper=settings.gateway_api_key_pepper)

        user = await repo.create_user(
            email=normalized_email,
            full_name=payload.full_name,
            password_hash=pwd_hash,
            is_platform_admin=False,
            email_verification_token_hash=verif_hash,
        )
        user.last_login_at = _utcnow()

        org_name = (
            payload.organization_name.strip()
            if payload.organization_name and payload.organization_name.strip()
            else f"{payload.full_name.strip()}'s Workspace"
        )
        org, _member = await repo.create_organization_with_owner(
            name=org_name, slug=None, owner_user=user
        )

        email_repo = EmailDeliveryRepository(session)
        verif_expires = _utcnow() + timedelta(
            minutes=max(5, int(settings.email_verification_ttl_minutes))
        )
        verif_enqueued = await EmailService.enqueue_email(
            session,
            settings=settings,
            recipient_email=user.email,
            email_type="verify_email",
            recipient_user_id=user.id,
            organization_id=org.id,
            metadata={
                "recipient_name": user.full_name,
                "org_name": org.name,
                "expires_minutes": settings.email_verification_ttl_minutes,
            },
            action_path="/verify-email",
            raw_token=verif_token,
        )
        await email_repo.create_verification_token(
            user_id=user.id,
            email=user.email,
            token_hash=verif_hash,
            expires_at=verif_expires,
            outbox_id=verif_enqueued.outbox.id,
        )
        await EmailService.enqueue_email(
            session,
            settings=settings,
            recipient_email=user.email,
            email_type="welcome",
            recipient_user_id=user.id,
            organization_id=org.id,
            metadata={"recipient_name": user.full_name, "org_name": org.name},
            action_path="/onboarding",
        )

        token, jti, expires_at = issue_session_token(
            user_id=user.id,
            email=user.email,
            is_platform_admin=user.is_platform_admin,
            active_org_id=org.id,
            secret=settings.effective_saas_session_secret,
            ttl_minutes=settings.saas_session_ttl_minutes,
        )
        await repo.create_session(
            user_id=user.id,
            active_organization_id=org.id,
            token_jti=jti,
            expires_at=expires_at,
        )
        await _record_audit(
            session,
            organization_id=org.id,
            action="saas.user.registered",
            target_type="user",
            target_id=user.id,
            actor_subject=user.email,
            actor_user_id=user.id,
            actor_key_id=None,
            detail=f"Registered SaaS account and workspace '{org.slug}' (verification={verif_enqueued.delivery_status}).",
        )
        orgs = await _build_org_summaries(session, repo, user.id)
        active = next((o for o in orgs if o.id == org.id), None)
        return SaasAuthResponse(
            access_token=token,
            expires_at=expires_at,
            user=_to_user_profile(user),
            active_organization=active,
            organizations=orgs,
            email_verification_status=verif_enqueued.delivery_status,
        )

    @staticmethod
    async def login_user(
        session: AsyncSession,
        *,
        settings: Settings,
        payload: SaasLoginRequest,
    ) -> SaasAuthResponse:
        await PublicEndpointRateLimiter.check_and_consume(
            settings,
            action="login",
            identity_key=payload.email.strip().lower() or "anon",
            limit=max(10, settings.email_auth_rate_limit_rpm * 2),
        )
        repo = SaasRepository(session)
        await repo.ensure_system_seeds()

        user = await repo.get_user_by_email(payload.email)
        if user is None or not verify_password(payload.password, user.password_hash):
            raise AuthenticationError("Invalid email address or password.")
        if not user.is_active:
            raise AuthorizationError("This account has been deactivated.")

        orgs = await _build_org_summaries(session, repo, user.id)
        active_org_id: str | None = None
        if payload.organization_id:
            matched = next((o for o in orgs if o.id == payload.organization_id), None)
            if matched is None:
                raise AuthorizationError(
                    "You are not a member of the requested organization."
                )
            active_org_id = matched.id
        elif orgs:
            active_org_id = orgs[0].id

        user.last_login_at = _utcnow()
        token, jti, expires_at = issue_session_token(
            user_id=user.id,
            email=user.email,
            is_platform_admin=user.is_platform_admin,
            active_org_id=active_org_id,
            secret=settings.effective_saas_session_secret,
            ttl_minutes=settings.saas_session_ttl_minutes,
        )
        await repo.create_session(
            user_id=user.id,
            active_organization_id=active_org_id,
            token_jti=jti,
            expires_at=expires_at,
        )
        active = next((o for o in orgs if o.id == active_org_id), None)
        cfg = EmailConfigurationService.inspect(settings)
        return SaasAuthResponse(
            access_token=token,
            expires_at=expires_at,
            user=_to_user_profile(user),
            active_organization=active,
            organizations=orgs,
            email_verification_status="verified"
            if user.is_email_verified
            else ("queued" if cfg.configured else "pending_email_provider"),
        )

    @staticmethod
    async def logout_session(session: AsyncSession, *, session_jti: str | None) -> bool:
        if not session_jti:
            return False
        repo = SaasRepository(session)
        return await repo.revoke_session_by_jti(session_jti)

    @staticmethod
    async def get_me(
        session: AsyncSession, *, user_id: str, active_organization_id: str | None
    ) -> SaasMeResponse:
        repo = SaasRepository(session)
        user = await repo.get_user_by_id(user_id)
        if user is None:
            raise AuthenticationError("User account no longer exists.")
        orgs = await _build_org_summaries(session, repo, user.id)
        active = next((o for o in orgs if o.id == active_organization_id), None)
        return SaasMeResponse(
            user=_to_user_profile(user),
            active_organization=active,
            organizations=orgs,
        )

    @staticmethod
    async def request_password_reset(
        session: AsyncSession, *, settings: Settings, email: str
    ) -> PasswordResetRequestResponseSchema:
        normalized_email = email.strip().lower()
        await PublicEndpointRateLimiter.check_and_consume(
            settings,
            action="forgot_password",
            identity_key=normalized_email or "anonymous",
            limit=max(3, min(5, settings.email_auth_rate_limit_rpm)),
        )
        cfg = EmailConfigurationService.inspect(settings)
        delivery_status = "queued" if cfg.configured else "pending_email_provider"

        repo = SaasRepository(session)
        user = await repo.get_user_by_email(normalized_email)
        if user is not None and user.is_active:
            email_repo = EmailDeliveryRepository(session)
            await email_repo.revoke_active_password_reset_tokens(user.id)

            raw_reset = f"urst_{secrets.token_urlsafe(32)}"
            reset_hash = hash_api_key(raw_reset, pepper=settings.gateway_api_key_pepper)
            expires_at = _utcnow() + timedelta(
                minutes=max(5, int(settings.password_reset_ttl_minutes))
            )
            user.password_reset_token_hash = reset_hash
            user.password_reset_expires_at = expires_at

            orgs = await repo.list_user_organizations(user.id)
            primary_org = orgs[0][0] if orgs else None
            enqueued = await EmailService.enqueue_email(
                session,
                settings=settings,
                recipient_email=user.email,
                email_type="password_reset",
                recipient_user_id=user.id,
                organization_id=primary_org.id if primary_org else None,
                metadata={
                    "recipient_name": user.full_name,
                    "expires_minutes": settings.password_reset_ttl_minutes,
                },
                action_path="/reset-password",
                raw_token=raw_reset,
            )
            await email_repo.create_password_reset_token(
                user_id=user.id,
                token_hash=reset_hash,
                expires_at=expires_at,
                outbox_id=enqueued.outbox.id,
            )
            await _record_audit(
                session,
                organization_id=primary_org.id if primary_org else None,
                action="saas.password.reset_requested",
                target_type="user",
                target_id=user.id,
                actor_subject=user.email,
                actor_user_id=user.id,
                actor_key_id=None,
                detail=f"Password reset token issued (delivery={enqueued.delivery_status}).",
            )
            await session.flush()

        return PasswordResetRequestResponseSchema(
            accepted=True,
            delivery_status=delivery_status,
            detail=(
                "If an account exists for that email address, password reset instructions "
                "have been queued for delivery."
                if cfg.configured
                else (
                    "Password reset request queued with pending_email_provider status. "
                    "No email was sent because an outbound SMTP/email provider is not configured."
                )
            ),
            reset_token_preview=None,
        )

    @staticmethod
    async def create_organization(
        session: AsyncSession,
        *,
        user_id: str,
        session_jti: str | None,
        payload: OrganizationCreateRequest,
    ) -> OrganizationSummarySchema:
        repo = SaasRepository(session)
        user = await repo.get_user_by_id(user_id)
        if user is None or not user.is_active:
            raise AuthenticationError("Active user account is required.")
        org, member = await repo.create_organization_with_owner(
            name=payload.name,
            slug=payload.slug,
            owner_user=user,
        )
        if session_jti:
            sess = (
                await session.execute(
                    select(UserSessionRecord).where(
                        UserSessionRecord.token_jti == session_jti
                    )
                )
            ).scalar_one_or_none()
            if sess is not None:
                sess.active_organization_id = org.id
        await _record_audit(
            session,
            organization_id=org.id,
            action="saas.org.created",
            target_type="organization",
            target_id=org.id,
            actor_subject=user.email,
            actor_user_id=user.id,
            actor_key_id=None,
            detail=f"Created organization '{org.name}' ({org.slug}).",
        )
        perms = await _resolve_role_permissions(session, member.role_slug)
        return OrganizationSummarySchema(
            id=org.id,
            slug=org.slug,
            name=org.name,
            status=org.status,
            role=member.role_slug,
            permissions=perms,
            created_at=org.created_at,
        )

    @staticmethod
    async def switch_organization(
        session: AsyncSession,
        *,
        user_id: str,
        session_jti: str | None,
        organization_id: str,
    ) -> OrganizationSummarySchema:
        repo = SaasRepository(session)
        org = await repo.get_organization_by_id(organization_id)
        member = await repo.get_membership(organization_id, user_id)
        if org is None or org.status != "active" or member is None:
            raise AuthorizationError(
                "Cannot switch to an organization you do not belong to."
            )
        if session_jti:
            sess = (
                await session.execute(
                    select(UserSessionRecord).where(
                        UserSessionRecord.token_jti == session_jti
                    )
                )
            ).scalar_one_or_none()
            if sess is not None:
                sess.active_organization_id = org.id
        perms = await _resolve_role_permissions(session, member.role_slug)
        return OrganizationSummarySchema(
            id=org.id,
            slug=org.slug,
            name=org.name,
            status=org.status,
            role=member.role_slug,
            permissions=perms,
            created_at=org.created_at,
        )

    @staticmethod
    async def require_org_access(
        session: AsyncSession,
        *,
        organization_id: str,
        user_id: str | None,
        is_platform_admin: bool,
        permission: str,
    ) -> tuple[OrganizationRecord, list[str]]:
        repo = SaasRepository(session)
        org = await repo.get_organization_by_id(organization_id)
        if org is None or org.status != "active":
            raise AuthorizationError("Organization is unavailable or access is denied.")
        if is_platform_admin:
            return org, list(SYSTEM_ORGANIZATION_ROLES["org_owner"]["permissions"])  # type: ignore[arg-type]
        if not user_id:
            if permission.startswith("providers:"):
                await _record_security_denial_audit(
                    organization_id=organization_id,
                    action="saas.byok_provider.access_denied",
                    target_id=organization_id,
                    actor_subject="anonymous",
                    actor_user_id=None,
                    detail=f"Denied anonymous access for '{permission}'.",
                )
            raise AuthorizationError("Organization membership is required.")
        member = await repo.get_membership(organization_id, user_id)
        if member is None:
            if permission.startswith("providers:"):
                await _record_security_denial_audit(
                    organization_id=organization_id,
                    action="saas.byok_provider.access_denied",
                    target_id=organization_id,
                    actor_subject=user_id,
                    actor_user_id=user_id,
                    detail=f"Cross-tenant denial for '{permission}' (non-member).",
                )
            raise AuthorizationError(
                "Cross-tenant access denied: caller is not a member of this organization."
            )
        perms = await _resolve_role_permissions(session, member.role_slug)
        if permission not in perms:
            if permission.startswith("providers:"):
                await _record_security_denial_audit(
                    organization_id=organization_id,
                    action="saas.byok_provider.access_denied",
                    target_id=organization_id,
                    actor_subject=user_id,
                    actor_user_id=user_id,
                    detail=f"Role '{member.role_slug}' denied for '{permission}'.",
                )
            raise AuthorizationError(
                f"Role '{member.role_slug}' lacks required permission '{permission}'."
            )
        return org, perms

    @staticmethod
    async def list_members_and_invitations(
        session: AsyncSession, *, organization_id: str
    ) -> tuple[list[OrganizationMemberSchema], list[OrganizationInviteSchema]]:
        repo = SaasRepository(session)
        rows = await repo.list_org_members(organization_id)
        invites = await repo.list_invitations(organization_id)
        return (
            [
                OrganizationMemberSchema(
                    id=m.id,
                    user_id=u.id,
                    email=u.email,
                    full_name=u.full_name,
                    role_slug=m.role_slug,
                    is_active=m.is_active,
                    joined_at=m.joined_at,
                )
                for m, u in rows
            ],
            [
                OrganizationInviteSchema(
                    id=i.id,
                    organization_id=i.organization_id,
                    email=i.email,
                    role_slug=i.role_slug,
                    status=i.status,
                    delivery_status=i.delivery_status,
                    expires_at=i.expires_at,
                    created_at=i.created_at,
                    accepted_at=i.accepted_at,
                    declined_at=getattr(i, "declined_at", None),
                    revoked_at=getattr(i, "revoked_at", None),
                    resend_count=int(getattr(i, "resend_count", 0) or 0),
                    last_sent_at=getattr(i, "last_sent_at", None),
                )
                for i in invites
            ],
        )

    @staticmethod
    def _to_invite_schema(inv: OrganizationInvitationRecord) -> OrganizationInviteSchema:
        return OrganizationInviteSchema(
            id=inv.id,
            organization_id=inv.organization_id,
            email=inv.email,
            role_slug=inv.role_slug,
            status=inv.status,
            delivery_status=inv.delivery_status,
            expires_at=inv.expires_at,
            created_at=inv.created_at,
            accepted_at=inv.accepted_at,
            declined_at=getattr(inv, "declined_at", None),
            revoked_at=getattr(inv, "revoked_at", None),
            resend_count=int(getattr(inv, "resend_count", 0) or 0),
            last_sent_at=getattr(inv, "last_sent_at", None),
        )

    @staticmethod
    async def create_invitation(
        session: AsyncSession,
        *,
        settings: Settings,
        organization_id: str,
        invited_by_user_id: str,
        actor_subject: str,
        payload: OrganizationInviteCreateRequest,
    ) -> OrganizationInviteCreateResponse:
        normalized_email = payload.email.strip().lower()
        if not _EMAIL_RE.match(normalized_email):
            raise GatewayException(
                "Invalid invitee email address.", status_code=422, error_code="validation_error"
            )

        await PublicEndpointRateLimiter.check_and_consume(
            settings,
            action="invite_member",
            identity_key=f"{organization_id}:{actor_subject}",
        )

        role_slug = payload.role_slug.strip()
        if role_slug in ("org_owner", "platform_admin"):
            raise AuthorizationError(
                "Organization owner and platform-admin privileges cannot be granted via invitation."
            )
        if role_slug not in {"org_admin", "developer", "billing_manager", "analyst"}:
            raise GatewayException(
                f"Invalid organization role '{role_slug}'.",
                status_code=422,
                error_code="validation_error",
            )

        repo = SaasRepository(session)
        org = await repo.get_organization_by_id(organization_id)
        if org is None:
            raise GatewayException("Organization not found.", status_code=404, error_code="not_found")

        await EntitlementEngine.resolve_effective_entitlements(
            session, organization_id, use_cache=False
        )
        sub = await repo.get_org_subscription(organization_id)
        if sub is not None:
            sub_rec, plan = sub
            counts = await repo.count_org_resources(organization_id, sub_rec.current_period_start)
            if (
                plan.max_members is not None
                and int(counts["members_count"] or 0) >= plan.max_members
            ):
                raise GatewayException(
                    f"Plan '{plan.name}' allows at most {plan.max_members} organization members.",
                    status_code=403,
                    error_code="entitlement_limit_reached",
                )

        existing_user = await repo.get_user_by_email(normalized_email)
        if existing_user is not None:
            existing_member = await repo.get_membership(organization_id, existing_user.id)
            if existing_member is not None:
                raise GatewayException(
                    "User is already an active member of this organization.",
                    status_code=409,
                    error_code="conflict",
                )

        pending_dup = await repo.get_pending_invitation_for_org_email(
            organization_id, normalized_email
        )
        if pending_dup is not None:
            raise GatewayException(
                "An active pending invitation already exists for this email address; resend or revoke it instead.",
                status_code=409,
                error_code="conflict",
            )

        raw_token = f"uinv_{secrets.token_urlsafe(32)}"
        token_hash = hash_api_key(raw_token, pepper=settings.gateway_api_key_pepper)
        invite = await repo.create_invitation(
            organization_id=organization_id,
            email=normalized_email,
            role_slug=role_slug,
            invited_by_user_id=invited_by_user_id,
            token_hash=token_hash,
            ttl_days=settings.invitation_ttl_days,
        )
        enqueued = await EmailService.enqueue_email(
            session,
            settings=settings,
            recipient_email=normalized_email,
            email_type="org_invitation",
            organization_id=organization_id,
            metadata={
                "org_name": org.name,
                "role_slug": role_slug,
                "inviter_name": actor_subject,
                "expires_days": settings.invitation_ttl_days,
                "invitation_id": invite.id,
            },
            action_path="/accept-invitation",
            raw_token=raw_token,
        )
        invite.delivery_status = enqueued.delivery_status
        invite.outbox_message_id = enqueued.outbox.message_id
        await session.flush()

        await _record_audit(
            session,
            organization_id=organization_id,
            action="saas.invitation.created",
            target_type="organization_invitation",
            target_id=invite.id,
            actor_subject=actor_subject,
            actor_user_id=invited_by_user_id,
            actor_key_id=None,
            detail=f"Created team invitation for '{normalized_email}' with role '{role_slug}' ({enqueued.delivery_status}).",
        )
        return OrganizationInviteCreateResponse(
            invitation=SaasService._to_invite_schema(invite),
            invitation_token_once=None if enqueued.smtp_configured else raw_token,
            notice=(
                f"Invitation queued for delivery to {normalized_email}."
                if enqueued.smtp_configured
                else (
                    "Invitation recorded with delivery_status='pending_email_provider'. "
                    "No email was sent; share the one-time token directly with the invitee."
                )
            ),
        )

    @staticmethod
    async def accept_invitation(
        session: AsyncSession,
        *,
        settings: Settings,
        user_id: str,
        payload: OrganizationInviteAcceptRequest,
    ) -> OrganizationSummarySchema:
        await PublicEndpointRateLimiter.check_and_consume(
            settings, action="accept_invitation", identity_key=user_id
        )
        repo = SaasRepository(session)
        user = await repo.get_user_by_id(user_id)
        if user is None or not user.is_active:
            raise AuthenticationError("Active authenticated user is required.")

        token_hash = hash_api_key(payload.token.strip(), pepper=settings.gateway_api_key_pepper)
        invite = await repo.get_pending_invitation_by_hash(token_hash)
        if invite is None:
            raise GatewayException(
                "Invitation token is invalid or expired.",
                status_code=404,
                error_code="not_found",
            )
        if invite.email != user.email.lower():
            raise AuthorizationError(
                "This invitation token belongs to a different email address."
            )

        org = await repo.get_organization_by_id(invite.organization_id)
        if org is None or org.status != "active":
            raise AuthorizationError("Target organization is unavailable.")

        await EntitlementEngine.resolve_effective_entitlements(
            session, org.id, use_cache=False
        )
        existing = await repo.get_membership(invite.organization_id, user.id)
        if existing is None:
            sub = await repo.get_org_subscription(org.id)
            if sub is not None:
                sub_rec, plan = sub
                counts = await repo.count_org_resources(org.id, sub_rec.current_period_start)
                if (
                    plan.max_members is not None
                    and int(counts["members_count"] or 0) >= plan.max_members
                ):
                    raise GatewayException(
                        f"Plan '{plan.name}' allows at most {plan.max_members} organization members.",
                        status_code=403,
                        error_code="entitlement_limit_reached",
                    )

        consumed = await repo.consume_invitation_atomically(invite.id)
        if not consumed:
            raise GatewayException(
                "Invitation token has already been used or expired.",
                status_code=409,
                error_code="conflict",
            )

        if existing is None:
            member = OrganizationMemberRecord(
                organization_id=invite.organization_id,
                user_id=user.id,
                role_slug=invite.role_slug,
                is_active=True,
            )
            session.add(member)
        else:
            existing.role_slug = invite.role_slug
            existing.is_active = True
            member = existing

        await session.flush()

        # Notify inviter (if present) that teammate accepted
        if invite.invited_by_user_id:
            inviter = await repo.get_user_by_id(invite.invited_by_user_id)
            if inviter is not None:
                await EmailService.enqueue_email(
                    session,
                    settings=settings,
                    recipient_email=inviter.email,
                    email_type="invitation_accepted",
                    recipient_user_id=inviter.id,
                    organization_id=org.id,
                    metadata={
                        "recipient_name": inviter.full_name,
                        "invitee_email": user.email,
                        "org_name": org.name,
                        "role_slug": member.role_slug,
                    },
                )

        await _record_audit(
            session,
            organization_id=org.id,
            action="saas.invitation.accepted",
            target_type="organization_member",
            target_id=member.id,
            actor_subject=user.email,
            actor_user_id=user.id,
            actor_key_id=None,
            detail=f"Accepted invitation into organization '{org.slug}' as '{member.role_slug}'.",
        )
        perms = await _resolve_role_permissions(session, member.role_slug)
        return OrganizationSummarySchema(
            id=org.id,
            slug=org.slug,
            name=org.name,
            status=org.status,
            role=member.role_slug,
            permissions=perms,
            created_at=org.created_at,
        )

    @staticmethod
    async def decline_invitation(
        session: AsyncSession,
        *,
        settings: Settings,
        user_id: str,
        token: str,
    ) -> OrganizationInviteActionResponse:
        repo = SaasRepository(session)
        user = await repo.get_user_by_id(user_id)
        if user is None or not user.is_active:
            raise AuthenticationError("Active authenticated user is required.")
        token_hash = hash_api_key(token.strip(), pepper=settings.gateway_api_key_pepper)
        invite = await repo.get_pending_invitation_by_hash(token_hash)
        if invite is None:
            raise GatewayException(
                "Invitation token is invalid or expired.", status_code=404, error_code="not_found"
            )
        if invite.email != user.email.lower():
            raise AuthorizationError("This invitation belongs to a different email address.")
        invite.status = "declined"
        invite.declined_at = _utcnow()
        await session.flush()
        await _record_audit(
            session,
            organization_id=invite.organization_id,
            action="saas.invitation.declined",
            target_type="organization_invitation",
            target_id=invite.id,
            actor_subject=user.email,
            actor_user_id=user.id,
            actor_key_id=None,
            detail=f"Invitee '{user.email}' declined organization invitation.",
        )
        return OrganizationInviteActionResponse(
            invitation=SaasService._to_invite_schema(invite),
            delivery_status=invite.delivery_status,
            detail="Invitation declined.",
        )

    @staticmethod
    async def revoke_invitation(
        session: AsyncSession,
        *,
        settings: Settings,
        organization_id: str,
        invitation_id: str,
        actor_user_id: str,
        actor_subject: str,
    ) -> OrganizationInviteActionResponse:
        repo = SaasRepository(session)
        invite = await repo.get_invitation_by_id(organization_id, invitation_id)
        if invite is None:
            raise GatewayException("Invitation not found.", status_code=404, error_code="not_found")
        if invite.status != "pending":
            raise GatewayException(
                f"Cannot revoke an invitation with status '{invite.status}'.",
                status_code=409,
                error_code="conflict",
            )
        org = await repo.get_organization_by_id(organization_id)
        invite.status = "revoked"
        invite.revoked_at = _utcnow()
        invite.revoked_by_user_id = actor_user_id
        await session.flush()

        await EmailService.enqueue_email(
            session,
            settings=settings,
            recipient_email=invite.email,
            email_type="invitation_revoked",
            organization_id=organization_id,
            metadata={"org_name": org.name if org else organization_id},
        )
        await _record_audit(
            session,
            organization_id=organization_id,
            action="saas.invitation.revoked",
            target_type="organization_invitation",
            target_id=invite.id,
            actor_subject=actor_subject,
            actor_user_id=actor_user_id,
            actor_key_id=None,
            detail=f"Revoked invitation for '{invite.email}'.",
        )
        return OrganizationInviteActionResponse(
            invitation=SaasService._to_invite_schema(invite),
            delivery_status=invite.delivery_status,
            detail="Invitation revoked.",
        )

    @staticmethod
    async def resend_invitation(
        session: AsyncSession,
        *,
        settings: Settings,
        organization_id: str,
        invitation_id: str,
        actor_user_id: str,
        actor_subject: str,
    ) -> OrganizationInviteActionResponse:
        await PublicEndpointRateLimiter.check_and_consume(
            settings,
            action="resend_invitation",
            identity_key=f"{organization_id}:{invitation_id}",
            limit=max(3, min(5, settings.email_auth_rate_limit_rpm)),
        )
        repo = SaasRepository(session)
        invite = await repo.get_invitation_by_id(organization_id, invitation_id)
        if invite is None:
            raise GatewayException("Invitation not found.", status_code=404, error_code="not_found")
        if invite.status in {"accepted", "revoked", "declined"}:
            raise GatewayException(
                f"Cannot resend an invitation with status '{invite.status}'.",
                status_code=409,
                error_code="conflict",
            )
        org = await repo.get_organization_by_id(organization_id)
        raw_token = f"uinv_{secrets.token_urlsafe(32)}"
        invite.token_hash = hash_api_key(raw_token, pepper=settings.gateway_api_key_pepper)
        invite.status = "pending"
        invite.expires_at = _utcnow() + timedelta(days=max(1, settings.invitation_ttl_days))
        invite.resend_count = int(getattr(invite, "resend_count", 0) or 0) + 1

        enqueued = await EmailService.enqueue_email(
            session,
            settings=settings,
            recipient_email=invite.email,
            email_type="org_invitation",
            organization_id=organization_id,
            metadata={
                "org_name": org.name if org else organization_id,
                "role_slug": invite.role_slug,
                "inviter_name": actor_subject,
                "expires_days": settings.invitation_ttl_days,
                "invitation_id": invite.id,
            },
            action_path="/accept-invitation",
            raw_token=raw_token,
        )
        invite.delivery_status = enqueued.delivery_status
        invite.outbox_message_id = enqueued.outbox.message_id
        await session.flush()

        await _record_audit(
            session,
            organization_id=organization_id,
            action="saas.invitation.resent",
            target_type="organization_invitation",
            target_id=invite.id,
            actor_subject=actor_subject,
            actor_user_id=actor_user_id,
            actor_key_id=None,
            detail=f"Resent invitation #{invite.resend_count} for '{invite.email}' ({enqueued.delivery_status}).",
        )
        return OrganizationInviteActionResponse(
            invitation=SaasService._to_invite_schema(invite),
            delivery_status=enqueued.delivery_status,
            detail=f"Invitation re-queued (delivery_status={enqueued.delivery_status}).",
        )

    @staticmethod
    async def update_member_role(
        session: AsyncSession,
        *,
        organization_id: str,
        member_id: str,
        actor_user_id: str,
        actor_subject: str,
        payload: MemberRoleUpdateRequest,
    ) -> OrganizationMemberSchema:
        stmt = (
            select(OrganizationMemberRecord, UserRecord)
            .join(UserRecord, UserRecord.id == OrganizationMemberRecord.user_id)
            .where(
                OrganizationMemberRecord.id == member_id,
                OrganizationMemberRecord.organization_id == organization_id,
            )
        )
        row = (await session.execute(stmt)).first()
        if row is None:
            raise GatewayException("Organization member not found.", status_code=404, error_code="not_found")
        member, user = row[0], row[1]
        if member.role_slug == "org_owner" and payload.role_slug != "org_owner":
            owners_count = int(
                (
                    await session.execute(
                        select(func.count(OrganizationMemberRecord.id)).where(
                            OrganizationMemberRecord.organization_id == organization_id,
                            OrganizationMemberRecord.role_slug == "org_owner",
                            OrganizationMemberRecord.is_active.is_(True),
                        )
                    )
                ).scalar_one()
            )
            if owners_count <= 1:
                raise GatewayException(
                    "Cannot demote the last active Organization Owner.",
                    status_code=409,
                    error_code="conflict",
                )

        member.role_slug = payload.role_slug
        await session.flush()
        await _record_audit(
            session,
            organization_id=organization_id,
            action="saas.member.role_updated",
            target_type="organization_member",
            target_id=member.id,
            actor_subject=actor_subject,
            actor_user_id=actor_user_id,
            actor_key_id=None,
            detail=f"Updated role for '{user.email}' to '{payload.role_slug}'.",
        )
        return OrganizationMemberSchema(
            id=member.id,
            user_id=user.id,
            email=user.email,
            full_name=user.full_name,
            role_slug=member.role_slug,
            is_active=member.is_active,
            joined_at=member.joined_at,
        )

    @staticmethod
    async def get_settings(
        session: AsyncSession, *, organization_id: str
    ) -> TenantSettingsSchema:
        repo = SaasRepository(session)
        rec = await repo.get_tenant_settings(organization_id)
        if rec is None:
            rec = TenantSettingsRecord(organization_id=organization_id)
            session.add(rec)
            await session.flush()
        return TenantSettingsSchema(
            organization_id=rec.organization_id,
            default_fallback_model=rec.default_fallback_model,
            enforce_zero_paid=rec.enforce_zero_paid,
            log_retention_days=rec.log_retention_days,
            allowed_providers=list(rec.allowed_providers or []),
            updated_at=rec.updated_at,
        )

    @staticmethod
    async def update_settings(
        session: AsyncSession,
        *,
        settings: Settings,
        organization_id: str,
        actor_user_id: str | None,
        actor_subject: str,
        payload: TenantSettingsUpdateRequest,
    ) -> TenantSettingsSchema:
        repo = SaasRepository(session)
        rec = await repo.get_tenant_settings(organization_id)
        if rec is None:
            rec = TenantSettingsRecord(organization_id=organization_id)
            session.add(rec)
        rec.default_fallback_model = payload.default_fallback_model
        rec.log_retention_days = payload.log_retention_days
        rec.allowed_providers = list(payload.allowed_providers)
        if settings.zero_paid_api_policy:
            rec.enforce_zero_paid = True
        await session.flush()
        await _record_audit(
            session,
            organization_id=organization_id,
            action="saas.org.settings_updated",
            target_type="tenant_settings",
            target_id=rec.id,
            actor_subject=actor_subject,
            actor_user_id=actor_user_id,
            actor_key_id=None,
            detail="Updated organization gateway settings.",
        )
        return TenantSettingsSchema(
            organization_id=rec.organization_id,
            default_fallback_model=rec.default_fallback_model,
            enforce_zero_paid=rec.enforce_zero_paid,
            log_retention_days=rec.log_retention_days,
            allowed_providers=list(rec.allowed_providers or []),
            updated_at=rec.updated_at,
        )

    @staticmethod
    async def create_tenant_api_key(
        session: AsyncSession,
        *,
        settings: Settings,
        organization_id: str,
        actor_user_id: str | None,
        actor_subject: str,
        payload: TenantApiKeyCreateRequest,
    ) -> TenantApiKeyCreateResponse:
        saas_repo = SaasRepository(session)
        await EntitlementEngine.resolve_effective_entitlements(
            session, organization_id, use_cache=False
        )
        sub = await saas_repo.get_org_subscription(organization_id)
        if sub is not None:
            sub_rec, plan = sub
            counts = await saas_repo.count_org_resources(
                organization_id, sub_rec.current_period_start
            )
            if (
                plan.max_api_keys is not None
                and int(counts["api_keys_count"] or 0) >= plan.max_api_keys
            ):
                raise GatewayException(
                    f"Plan '{plan.name}' allows at most {plan.max_api_keys} active API keys.",
                    status_code=403,
                    error_code="entitlement_limit_reached",
                )

        raw_key, masked_prefix = generate_virtual_api_key()
        key_digest = hash_api_key(raw_key, pepper=settings.gateway_api_key_pepper)
        expires_at = (
            _utcnow() + timedelta(days=payload.expires_in_days)
            if payload.expires_in_days is not None
            else None
        )
        repo = ApiKeyRepository(session)
        rec = await repo.create_key(
            name=payload.name.strip(),
            description=payload.description.strip() if payload.description else None,
            key_hash=key_digest,
            key_prefix=masked_prefix,
            role=payload.role,
            scopes=list(payload.scopes),
            created_by=actor_subject[:64],
            created_by_user_id=actor_user_id,
            rpm_limit=payload.rpm_limit,
            tpm_limit=payload.tpm_limit,
            expires_at=expires_at,
            organization_id=organization_id,
        )
        await _record_audit(
            session,
            organization_id=organization_id,
            action="saas.api_key.created",
            target_type="api_key",
            target_id=rec.key_id,
            actor_subject=actor_subject,
            actor_user_id=actor_user_id,
            actor_key_id=None,
            detail=f"Issued tenant API key '{rec.name}' ({rec.key_prefix}, role={rec.role}).",
        )
        return TenantApiKeyCreateResponse(
            api_key=raw_key,
            item=_to_tenant_key_summary(rec),
        )

    @staticmethod
    async def list_tenant_api_keys(
        session: AsyncSession, *, organization_id: str, include_revoked: bool = True
    ) -> list[TenantApiKeySummarySchema]:
        repo = ApiKeyRepository(session)
        rows = await repo.list_keys(
            include_revoked=include_revoked, organization_id=organization_id
        )
        return [_to_tenant_key_summary(r) for r in rows]

    @staticmethod
    async def revoke_tenant_api_key(
        session: AsyncSession,
        *,
        organization_id: str,
        key_id: str,
        actor_user_id: str | None,
        actor_subject: str,
    ) -> TenantApiKeySummarySchema:
        repo = ApiKeyRepository(session)
        rec = await repo.revoke_key(
            key_id=key_id,
            revoked_by=actor_subject[:64],
            organization_id=organization_id,
        )
        if rec is None:
            raise GatewayException(
                "API key not found in this organization.",
                status_code=404,
                error_code="not_found",
            )
        await _record_audit(
            session,
            organization_id=organization_id,
            action="saas.api_key.revoked",
            target_type="api_key",
            target_id=rec.key_id,
            actor_subject=actor_subject,
            actor_user_id=actor_user_id,
            actor_key_id=None,
            detail=f"Revoked tenant API key '{rec.name}' ({rec.key_prefix}).",
        )
        return _to_tenant_key_summary(rec)

    @staticmethod
    async def upsert_tenant_provider(
        session: AsyncSession,
        *,
        settings: Settings,
        organization_id: str,
        actor_user_id: str | None,
        actor_subject: str,
        payload: TenantProviderUpsertRequest,
    ) -> TenantProviderSummarySchema:
        _enforce_zero_paid_byok_policy(
            settings=settings,
            adapter_type=payload.adapter_type,
            base_url=payload.base_url,
            free_tier_eligible=payload.free_tier_eligible,
            requires_billing=payload.requires_billing,
        )

        allow_local = payload.adapter_type == "ollama"
        is_valid_url, err_msg = validate_outbound_url(
            payload.base_url, allow_local=allow_local, resolve_dns=(not allow_local)
        )
        if not is_valid_url:
            raise GatewayException(
                err_msg or "Provider base URL failed SSRF validation.",
                status_code=422,
                error_code="ssrf_blocked",
            )

        repo = SaasRepository(session)
        slug = payload.provider_slug.strip().lower()
        existing = await repo.get_tenant_provider_by_slug(organization_id, slug)
        if existing is None:
            ent = await EntitlementEngine.resolve_effective_entitlements(
                session, organization_id, use_cache=False
            )
            EntitlementEngine.assert_feature_enabled(ent, "byok")
            sub = await repo.get_org_subscription(organization_id)
            if sub is not None:
                sub_rec, plan = sub
                counts = await saas_repo_counts(repo, organization_id, sub_rec.current_period_start)
                if (
                    plan.max_provider_configs is not None
                    and int(counts["provider_configs_count"] or 0) >= plan.max_provider_configs
                ):
                    raise GatewayException(
                        f"Plan '{plan.name}' allows at most {plan.max_provider_configs} BYOK providers.",
                        status_code=403,
                        error_code="entitlement_limit_reached",
                    )
        elif (
            payload.expected_version is not None
            and existing.config_version != payload.expected_version
        ):
            raise GatewayException(
                "Concurrent modification detected on provider configuration; refresh and retry.",
                status_code=409,
                error_code="conflict",
            )

        vault = SecretVault.from_settings(settings)
        aad = _byok_aad(organization_id, slug)
        encrypted_cred: str | None = existing.encrypted_credential if existing else None
        cred_hint: str | None = existing.credential_hint if existing else None
        cred_version: int = existing.credential_version if existing else 0
        key_id: str | None = existing.encryption_key_id if existing else None
        revoked_at: datetime | None = existing.credential_revoked_at if existing else None

        credential_updated = False
        if payload.credential and payload.credential.strip():
            raw_cred = payload.credential.strip()
            encrypted_cred = vault.encrypt(raw_cred, aad=aad)
            cred_hint = f"...{raw_cred[-4:]}" if len(raw_cred) >= 4 else "***"
            cred_version = (cred_version or 0) + 1
            key_id = vault.active_key_id
            revoked_at = None
            credential_updated = True

        # Saving never fakes real connectivity; only live validation marks 'connected'
        if payload.auth_required and not encrypted_cred:
            next_status = "revoked" if revoked_at else "missing_credential"
        elif credential_updated or existing is None or existing.base_url != payload.base_url.strip():
            next_status = "pending_validation"
        else:
            next_status = existing.validation_status

        if existing is None:
            rec = TenantProviderConfigRecord(
                organization_id=organization_id,
                provider_slug=slug,
                display_name=payload.display_name.strip(),
                adapter_type=payload.adapter_type,
                base_url=payload.base_url.strip(),
                auth_required=payload.auth_required,
                encrypted_credential=encrypted_cred,
                credential_hint=cred_hint,
                credential_version=cred_version,
                encryption_key_id=key_id,
                credential_revoked_at=revoked_at,
                is_enabled=payload.is_enabled,
                priority=payload.priority,
                free_tier_eligible=payload.free_tier_eligible,
                requires_billing=False,
                allowed_models=list(payload.allowed_models),
                disabled_models=list(payload.disabled_models),
                validation_status=next_status,
                last_validated_at=None,
                last_validation_error=None,
                config_version=1,
                created_by_user_id=actor_user_id,
            )
            session.add(rec)
        else:
            rec = existing
            rec.display_name = payload.display_name.strip()
            rec.adapter_type = payload.adapter_type
            rec.base_url = payload.base_url.strip()
            rec.auth_required = payload.auth_required
            rec.encrypted_credential = encrypted_cred
            rec.credential_hint = cred_hint
            rec.credential_version = cred_version
            rec.encryption_key_id = key_id
            rec.credential_revoked_at = revoked_at
            rec.is_enabled = payload.is_enabled
            rec.priority = payload.priority
            rec.free_tier_eligible = payload.free_tier_eligible
            rec.requires_billing = False
            rec.allowed_models = list(payload.allowed_models)
            rec.disabled_models = list(payload.disabled_models)
            rec.validation_status = next_status
            if credential_updated:
                rec.last_validation_error = None
            rec.config_version = (rec.config_version or 1) + 1

        await session.flush()
        action_name = (
            "saas.byok_provider.created"
            if existing is None
            else (
                "saas.byok_provider.credential_replaced"
                if credential_updated
                else "saas.byok_provider.updated"
            )
        )
        await _record_audit(
            session,
            organization_id=organization_id,
            action=action_name,
            target_type="tenant_provider_config",
            target_id=rec.id,
            actor_subject=actor_subject,
            actor_user_id=actor_user_id,
            actor_key_id=None,
            detail=(
                f"Provider '{rec.provider_slug}' saved (adapter={rec.adapter_type}, "
                f"status={rec.validation_status}, key_id={rec.encryption_key_id}, ver={rec.credential_version})."
            ),
        )
        return _to_provider_summary(rec)

    @staticmethod
    async def update_tenant_provider(
        session: AsyncSession,
        *,
        settings: Settings,
        organization_id: str,
        config_id: str,
        actor_user_id: str | None,
        actor_subject: str,
        payload: TenantProviderUpdateRequest,
    ) -> TenantProviderSummarySchema:
        repo = SaasRepository(session)
        rec = await repo.get_tenant_provider_by_id(organization_id, config_id)
        if rec is None:
            raise GatewayException(
                "Tenant provider configuration not found in this organization.",
                status_code=404,
                error_code="not_found",
            )
        if (
            payload.expected_version is not None
            and rec.config_version != payload.expected_version
        ):
            raise GatewayException(
                "Concurrent modification detected on provider configuration; refresh and retry.",
                status_code=409,
                error_code="conflict",
            )

        _ = settings
        allow_local = rec.adapter_type == "ollama"
        if payload.base_url is not None and payload.base_url.strip() != rec.base_url:
            _enforce_zero_paid_byok_policy(
                settings=settings,
                adapter_type=rec.adapter_type,
                base_url=payload.base_url,
                free_tier_eligible=rec.free_tier_eligible,
                requires_billing=rec.requires_billing,
            )
            ok, err_msg = validate_outbound_url(
                payload.base_url, allow_local=allow_local, resolve_dns=(not allow_local)
            )
            if not ok:
                raise GatewayException(
                    err_msg or "Provider base URL failed SSRF validation.",
                    status_code=422,
                    error_code="ssrf_blocked",
                )
            rec.base_url = payload.base_url.strip()
            rec.validation_status = "pending_validation"

        if payload.display_name is not None:
            rec.display_name = payload.display_name.strip()
        if payload.auth_required is not None:
            rec.auth_required = payload.auth_required
        if payload.priority is not None:
            rec.priority = payload.priority
        if payload.allowed_models is not None:
            rec.allowed_models = list(payload.allowed_models)
        if payload.disabled_models is not None:
            rec.disabled_models = list(payload.disabled_models)

        enable_changed = False
        if payload.is_enabled is not None and payload.is_enabled != rec.is_enabled:
            if payload.is_enabled and rec.credential_revoked_at is not None and rec.auth_required:
                raise GatewayException(
                    "Cannot re-enable provider with a revoked credential; rotate credential first.",
                    status_code=409,
                    error_code="credential_revoked",
                )
            rec.is_enabled = payload.is_enabled
            enable_changed = True

        rec.config_version = (rec.config_version or 1) + 1
        await session.flush()

        action = (
            ("saas.byok_provider.enabled" if rec.is_enabled else "saas.byok_provider.disabled")
            if enable_changed
            else "saas.byok_provider.updated"
        )
        await _record_audit(
            session,
            organization_id=organization_id,
            action=action,
            target_type="tenant_provider_config",
            target_id=rec.id,
            actor_subject=actor_subject,
            actor_user_id=actor_user_id,
            actor_key_id=None,
            detail=f"Updated provider '{rec.provider_slug}' (enabled={rec.is_enabled}, priority={rec.priority}).",
        )
        return _to_provider_summary(rec)

    @staticmethod
    async def rotate_tenant_provider_credential(
        session: AsyncSession,
        *,
        settings: Settings,
        organization_id: str,
        config_id: str,
        actor_user_id: str | None,
        actor_subject: str,
        payload: TenantProviderRotateCredentialRequest,
    ) -> TenantProviderSummarySchema:
        repo = SaasRepository(session)
        rec = await repo.get_tenant_provider_by_id(organization_id, config_id)
        if rec is None:
            raise GatewayException(
                "Tenant provider configuration not found in this organization.",
                status_code=404,
                error_code="not_found",
            )
        if (
            payload.expected_version is not None
            and rec.config_version != payload.expected_version
        ):
            raise GatewayException(
                "Concurrent modification detected on credential; refresh and retry.",
                status_code=409,
                error_code="conflict",
            )

        vault = SecretVault.from_settings(settings)
        aad = _byok_aad(organization_id, rec.provider_slug)

        if payload.reencrypt_only:
            if not rec.encrypted_credential:
                raise GatewayException(
                    "No encrypted credential present to re-wrap.",
                    status_code=409,
                    error_code="missing_credential",
                )
            try:
                rec.encrypted_credential = vault.rotate_envelope(
                    rec.encrypted_credential, aad=aad
                )
            except ValueError as exc:
                await _record_audit(
                    session,
                    organization_id=organization_id,
                    action="saas.byok_provider.decrypt_failed",
                    target_type="tenant_provider_config",
                    target_id=rec.id,
                    actor_subject=actor_subject,
                    actor_user_id=actor_user_id,
                    actor_key_id=None,
                    detail=f"Credential key-rotation decryption failed for '{rec.provider_slug}'.",
                )
                raise GatewayException(
                    "Stored credential failed integrity check during key rotation.",
                    status_code=409,
                    error_code="decrypt_failed",
                ) from exc
            rec.encryption_key_id = vault.active_key_id
            rec.config_version = (rec.config_version or 1) + 1
            await session.flush()
            await _record_audit(
                session,
                organization_id=organization_id,
                action="saas.byok_provider.key_rotated",
                target_type="tenant_provider_config",
                target_id=rec.id,
                actor_subject=actor_subject,
                actor_user_id=actor_user_id,
                actor_key_id=None,
                detail=f"Re-encrypted credential for '{rec.provider_slug}' under key_id={vault.active_key_id}.",
            )
            return _to_provider_summary(rec)

        if not payload.new_credential or not payload.new_credential.strip():
            raise GatewayException(
                "new_credential is required unless reencrypt_only=true.",
                status_code=422,
                error_code="validation_error",
            )
        new_raw = payload.new_credential.strip()
        rec.encrypted_credential = vault.encrypt(new_raw, aad=aad)
        rec.credential_hint = f"...{new_raw[-4:]}" if len(new_raw) >= 4 else "***"
        rec.credential_version = (rec.credential_version or 0) + 1
        rec.encryption_key_id = vault.active_key_id
        rec.credential_revoked_at = None
        rec.validation_status = "pending_validation"
        rec.last_validation_error = None
        rec.config_version = (rec.config_version or 1) + 1
        await session.flush()
        await _record_audit(
            session,
            organization_id=organization_id,
            action="saas.byok_provider.credential_replaced",
            target_type="tenant_provider_config",
            target_id=rec.id,
            actor_subject=actor_subject,
            actor_user_id=actor_user_id,
            actor_key_id=None,
            detail=f"Rotated credential for '{rec.provider_slug}' to v{rec.credential_version} (key_id={rec.encryption_key_id}).",
        )
        return _to_provider_summary(rec)

    @staticmethod
    async def revoke_tenant_provider_credential(
        session: AsyncSession,
        *,
        organization_id: str,
        config_id: str,
        actor_user_id: str | None,
        actor_subject: str,
    ) -> TenantProviderSummarySchema:
        repo = SaasRepository(session)
        rec = await repo.get_tenant_provider_by_id(organization_id, config_id)
        if rec is None:
            raise GatewayException(
                "Tenant provider configuration not found in this organization.",
                status_code=404,
                error_code="not_found",
            )
        rec.encrypted_credential = None
        rec.credential_hint = None
        rec.encryption_key_id = None
        rec.credential_revoked_at = _utcnow()
        rec.validation_status = "revoked"
        rec.is_enabled = False
        rec.last_validation_error = "Credential revoked by organization administrator."
        rec.config_version = (rec.config_version or 1) + 1
        await session.flush()
        await _record_audit(
            session,
            organization_id=organization_id,
            action="saas.byok_provider.credential_revoked",
            target_type="tenant_provider_config",
            target_id=rec.id,
            actor_subject=actor_subject,
            actor_user_id=actor_user_id,
            actor_key_id=None,
            detail=f"Revoked credential and disabled tenant provider '{rec.provider_slug}'.",
        )
        return _to_provider_summary(rec)

    @staticmethod
    async def validate_tenant_provider(
        session: AsyncSession,
        *,
        settings: Settings,
        organization_id: str,
        config_id: str,
        actor_user_id: str | None,
        actor_subject: str,
    ) -> TenantProviderValidationResponse:
        repo = SaasRepository(session)
        rec = await repo.get_tenant_provider_by_id(organization_id, config_id)
        if rec is None:
            raise GatewayException(
                "Tenant provider configuration not found in this organization.",
                status_code=404,
                error_code="not_found",
            )

        now = _utcnow()
        _enforce_zero_paid_byok_policy(
            settings=settings,
            adapter_type=rec.adapter_type,
            base_url=rec.base_url,
            free_tier_eligible=rec.free_tier_eligible,
            requires_billing=rec.requires_billing,
        )

        if rec.credential_revoked_at is not None:
            rec.validation_status = "revoked"
            rec.last_validated_at = now
            rec.last_validation_error = "Credential has been revoked; rotate before validating."
            rec.config_version = (rec.config_version or 1) + 1
            await session.flush()
            return TenantProviderValidationResponse(
                reachable=False,
                validation_status=rec.validation_status,
                error_category="credential_revoked",
                sanitized_error=rec.last_validation_error,
                provider=_to_provider_summary(rec),
            )

        if rec.adapter_type == "gemini_free" and not settings.gemini_enabled:
            rec.validation_status = "validation_failed"
            rec.last_validated_at = now
            rec.last_validation_error = (
                "Google Gemini free tier is disabled by policy (GEMINI_ENABLED=false)."
            )
            rec.config_version = (rec.config_version or 1) + 1
            await session.flush()
            await _record_audit(
                session,
                organization_id=organization_id,
                action="saas.byok_provider.validated",
                target_type="tenant_provider_config",
                target_id=rec.id,
                actor_subject=actor_subject,
                actor_user_id=actor_user_id,
                actor_key_id=None,
                detail=f"Validation blocked for '{rec.provider_slug}': gemini_enabled=false.",
            )
            return TenantProviderValidationResponse(
                reachable=False,
                validation_status=rec.validation_status,
                error_category="policy_restricted",
                sanitized_error=rec.last_validation_error,
                provider=_to_provider_summary(rec),
            )

        allow_local = rec.adapter_type == "ollama"
        ok_url, ssrf_err = validate_outbound_url(
            rec.base_url, allow_local=allow_local, resolve_dns=(not allow_local)
        )
        if not ok_url:
            rec.validation_status = "validation_failed"
            rec.last_validated_at = now
            rec.last_validation_error = ssrf_err or "Blocked by SSRF policy."
            rec.config_version = (rec.config_version or 1) + 1
            await session.flush()
            return TenantProviderValidationResponse(
                reachable=False,
                validation_status=rec.validation_status,
                error_category="ssrf_blocked",
                sanitized_error=rec.last_validation_error,
                provider=_to_provider_summary(rec),
            )

        decrypted_cred: str | None = None
        if rec.encrypted_credential:
            vault = SecretVault.from_settings(settings)
            try:
                decrypted_cred = vault.decrypt(
                    rec.encrypted_credential,
                    aad=_byok_aad(organization_id, rec.provider_slug),
                )
            except ValueError:
                rec.validation_status = "decrypt_failed"
                rec.last_validated_at = now
                rec.last_validation_error = (
                    "Stored credential could not be decrypted with the active keyring."
                )
                rec.config_version = (rec.config_version or 1) + 1
                await session.flush()
                await _record_audit(
                    session,
                    organization_id=organization_id,
                    action="saas.byok_provider.decrypt_failed",
                    target_type="tenant_provider_config",
                    target_id=rec.id,
                    actor_subject=actor_subject,
                    actor_user_id=actor_user_id,
                    actor_key_id=None,
                    detail=f"SecretVault decryption failed during validation of '{rec.provider_slug}'.",
                )
                return TenantProviderValidationResponse(
                    reachable=False,
                    validation_status=rec.validation_status,
                    error_category="decrypt_failed",
                    sanitized_error=rec.last_validation_error,
                    provider=_to_provider_summary(rec),
                )

        if rec.auth_required and not decrypted_cred:
            rec.validation_status = "missing_credential"
            rec.last_validated_at = now
            rec.last_validation_error = "Authentication credential is required for this provider."
            rec.config_version = (rec.config_version or 1) + 1
            await session.flush()
            return TenantProviderValidationResponse(
                reachable=False,
                validation_status=rec.validation_status,
                error_category="missing_credential",
                sanitized_error=rec.last_validation_error,
                provider=_to_provider_summary(rec),
            )

        discovered_ids: list[str] = []
        error_category: str | None = None
        sanitized_err: str | None = None

        try:
            if rec.adapter_type == "ollama":
                adapter = OllamaProvider(
                    base_url=rec.base_url,
                    timeout_seconds=settings.ollama_timeout_seconds,
                )
                models = await adapter.discover_catalog()
                discovered_ids = [m.model_id for m in models]
            else:
                adapter = OpenAICompatibleFreeAdapter(
                    name=rec.provider_slug,
                    display_name=rec.display_name,
                    base_url=rec.base_url,
                    api_key=decrypted_cred,
                    timeout_seconds=settings.discovery_timeout_seconds,
                )
                models = await adapter.discover_catalog()
                discovered_ids = [m.model_id for m in models]

            rec.validation_status = "connected"
            rec.discovered_models = discovered_ids
            rec.last_discovery_at = now
            rec.last_validated_at = now
            rec.last_validation_error = None
        except DiscoveryFetchError as exc:
            cause = exc.__cause__
            if isinstance(cause, httpx.HTTPStatusError):
                code = cause.response.status_code
                if code in (401, 403):
                    error_category = "auth_failed"
                    sanitized_err = f"Upstream authentication rejected credential (HTTP {code})."
                elif code == 429:
                    error_category = "rate_limited"
                    sanitized_err = "Upstream provider rate-limited probe request (HTTP 429)."
                else:
                    error_category = "http_error"
                    sanitized_err = f"Upstream provider returned HTTP {code}."
            elif isinstance(cause, httpx.TimeoutException) or "timed out" in str(exc).lower():
                error_category = "timeout"
                sanitized_err = "Provider validation request timed out."
            else:
                error_category = "network_error"
                sanitized_err = redact_sensitive_text(str(exc))[:250]

            rec.validation_status = "validation_failed"
            rec.last_validated_at = now
            rec.last_validation_error = sanitized_err

        rec.config_version = (rec.config_version or 1) + 1
        await session.flush()
        await _record_audit(
            session,
            organization_id=organization_id,
            action="saas.byok_provider.validated",
            target_type="tenant_provider_config",
            target_id=rec.id,
            actor_subject=actor_subject,
            actor_user_id=actor_user_id,
            actor_key_id=None,
            detail=(
                f"Validated '{rec.provider_slug}': status={rec.validation_status}, "
                f"discovered={len(discovered_ids)}, error={error_category or 'none'}."
            ),
        )
        return TenantProviderValidationResponse(
            reachable=(rec.validation_status == "connected"),
            validation_status=rec.validation_status,
            error_category=error_category,
            sanitized_error=sanitized_err,
            discovered_models=discovered_ids,
            provider=_to_provider_summary(rec),
        )

    @staticmethod
    async def discover_tenant_provider_models(
        session: AsyncSession,
        *,
        settings: Settings,
        organization_id: str,
        config_id: str,
        actor_user_id: str | None,
        actor_subject: str,
    ) -> TenantProviderDiscoveryResponse:
        res = await SaasService.validate_tenant_provider(
            session,
            settings=settings,
            organization_id=organization_id,
            config_id=config_id,
            actor_user_id=actor_user_id,
            actor_subject=actor_subject,
        )
        if not res.reachable:
            raise ProviderUnavailableError(
                res.sanitized_error or f"Provider validation failed ({res.validation_status})."
            )
        return TenantProviderDiscoveryResponse(
            provider_slug=res.provider.provider_slug,
            discovered_models=res.discovered_models,
            model_count=len(res.discovered_models),
            provider=res.provider,
        )

    @staticmethod
    async def update_tenant_provider_models(
        session: AsyncSession,
        *,
        organization_id: str,
        config_id: str,
        actor_user_id: str | None,
        actor_subject: str,
        payload: TenantProviderModelsUpdateRequest,
    ) -> TenantProviderSummarySchema:
        repo = SaasRepository(session)
        rec = await repo.get_tenant_provider_by_id(organization_id, config_id)
        if rec is None:
            raise GatewayException(
                "Tenant provider configuration not found in this organization.",
                status_code=404,
                error_code="not_found",
            )
        if (
            payload.expected_version is not None
            and rec.config_version != payload.expected_version
        ):
            raise GatewayException(
                "Concurrent modification detected on model selection; refresh and retry.",
                status_code=409,
                error_code="conflict",
            )

        discovered = set(rec.discovered_models or [])
        cleaned_allowed = [m.strip() for m in payload.allowed_models if m.strip()]
        cleaned_disabled = [m.strip() for m in payload.disabled_models if m.strip()]
        if discovered and cleaned_allowed:
            unknown = [m for m in cleaned_allowed if m not in discovered]
            if unknown:
                raise GatewayException(
                    f"Models not present in discovered catalog for '{rec.provider_slug}': {', '.join(unknown)}.",
                    status_code=422,
                    error_code="incompatible_model",
                )

        rec.allowed_models = cleaned_allowed
        rec.disabled_models = cleaned_disabled
        rec.config_version = (rec.config_version or 1) + 1
        await session.flush()
        await _record_audit(
            session,
            organization_id=organization_id,
            action="saas.byok_provider.models_updated",
            target_type="tenant_provider_config",
            target_id=rec.id,
            actor_subject=actor_subject,
            actor_user_id=actor_user_id,
            actor_key_id=None,
            detail=(
                f"Updated model selection for '{rec.provider_slug}' "
                f"(allowed={len(cleaned_allowed)}, disabled={len(cleaned_disabled)})."
            ),
        )
        return _to_provider_summary(rec)

    @staticmethod
    async def list_tenant_providers(
        session: AsyncSession, *, organization_id: str
    ) -> list[TenantProviderSummarySchema]:
        repo = SaasRepository(session)
        rows = await repo.list_tenant_providers(organization_id)
        return [_to_provider_summary(r) for r in rows]

    @staticmethod
    async def delete_tenant_provider(
        session: AsyncSession,
        *,
        organization_id: str,
        config_id: str,
        actor_user_id: str | None,
        actor_subject: str,
    ) -> None:
        repo = SaasRepository(session)
        rec = await repo.get_tenant_provider_by_id(organization_id, config_id)
        if rec is None:
            raise GatewayException(
                "Tenant provider configuration not found in this organization.",
                status_code=404,
                error_code="not_found",
            )
        slug = rec.provider_slug
        await session.delete(rec)
        await session.flush()
        await _record_audit(
            session,
            organization_id=organization_id,
            action="saas.byok_provider.deleted",
            target_type="tenant_provider_config",
            target_id=config_id,
            actor_subject=actor_subject,
            actor_user_id=actor_user_id,
            actor_key_id=None,
            detail=f"Deleted tenant provider '{slug}' (immutable audit logs preserved).",
        )

    @staticmethod
    async def list_plans(
        session: AsyncSession, *, include_inactive: bool = False
    ) -> list[SaasPlanSchema]:
        repo = SaasRepository(session)
        return [_to_plan_schema(p) for p in await repo.list_plans(include_inactive=include_inactive)]

    @staticmethod
    async def get_entitlements(
        session: AsyncSession, *, organization_id: str
    ) -> EntitlementStatusSchema:
        repo = SaasRepository(session)
        await repo.ensure_system_seeds()
        org = await repo.get_organization_by_id(organization_id)
        if org is None:
            raise GatewayException(
                "Organization not found.",
                status_code=404,
                error_code="organization_not_found",
            )
        sub = await repo.get_org_subscription(organization_id)
        if sub is None:
            raise GatewayException(
                "Organization subscription not found.",
                status_code=404,
                error_code="not_found",
            )
        sub_rec, plan = sub
        period_key, month_start, month_end = utc_month_bounds()
        period = await UsageQuotaService.ensure_usage_period(session, organization_id)
        counts = await repo.count_org_resources(organization_id, month_start)
        req_used = int(counts["requests_used_period"] or 0)
        tok_used = counts["tokens_used_period"]

        denial_reason: str | None = None
        try:
            await EntitlementEngine.resolve_effective_entitlements(
                session, organization_id, use_cache=False
            )
        except GatewayException as exc:
            denial_reason = exc.error_code

        rem_req = (
            max(0, plan.monthly_request_quota - req_used)
            if plan.monthly_request_quota is not None
            else None
        )
        rem_tok = (
            max(0, plan.monthly_token_quota - (tok_used or 0))
            if plan.monthly_token_quota is not None
            else None
        )
        quota_exceeded = bool(
            (plan.monthly_request_quota is not None and req_used >= plan.monthly_request_quota)
            or (
                plan.monthly_token_quota is not None
                and tok_used is not None
                and tok_used >= plan.monthly_token_quota
            )
        )
        return EntitlementStatusSchema(
            organization_id=organization_id,
            organization_status=org.status,
            plan_slug=plan.slug,
            plan_name=plan.name,
            plan_version=int(getattr(plan, "plan_version", 1) or 1),
            plan_is_active=bool(getattr(plan, "is_active", True)),
            subscription_status=sub_rec.status,
            billing_mode=sub_rec.billing_mode,
            current_period_start=month_start,
            current_period_end=month_end,
            period_key=period_key,
            reset_at=month_end,
            effective_at=getattr(sub_rec, "effective_at", sub_rec.created_at),
            grace_period_end=getattr(sub_rec, "grace_period_end", None),
            canceled_at=getattr(sub_rec, "canceled_at", None),
            requests_used_period=req_used,
            tokens_used_period=tok_used,
            monthly_request_quota=plan.monthly_request_quota,
            monthly_token_quota=plan.monthly_token_quota,
            remaining_requests=rem_req,
            remaining_tokens=rem_tok,
            rpm_limit=int(plan.rpm_limit),
            tpm_limit=int(plan.tpm_limit),
            max_concurrent_requests=int(getattr(plan, "max_concurrent_requests", 2) or 2),
            in_flight_requests=int(period.in_flight_requests),
            members_count=int(counts["members_count"] or 0),
            max_members=plan.max_members,
            api_keys_count=int(counts["api_keys_count"] or 0),
            max_api_keys=plan.max_api_keys,
            provider_configs_count=int(counts["provider_configs_count"] or 0),
            max_provider_configs=plan.max_provider_configs,
            max_workspaces=getattr(plan, "max_workspaces", 1),
            allowed_strategies=list(plan.allowed_strategies or []),
            allowed_providers=list(getattr(plan, "allowed_providers", None) or []),
            allowed_models=list(getattr(plan, "allowed_models", None) or []),
            feature_flags={
                str(k): bool(v)
                for k, v in (getattr(plan, "feature_flags", None) or {}).items()
            },
            quota_exceeded=quota_exceeded,
            denial_reason=denial_reason,
        )

    @staticmethod
    async def assign_plan(
        session: AsyncSession,
        *,
        settings: Settings,
        organization_id: str,
        actor_user_id: str | None,
        actor_subject: str,
        payload: PlanAssignRequest,
    ) -> EntitlementStatusSchema:
        repo = SaasRepository(session)
        org = await repo.get_organization_by_id(organization_id)
        if org is None or org.status != "active":
            raise GatewayException(
                "Organization is inactive or suspended; plan assignment blocked.",
                status_code=403,
                error_code="organization_suspended",
            )
        plan = await repo.get_plan_by_slug(payload.plan_slug.strip().lower(), active_only=True)
        if plan is None:
            raise GatewayException(
                f"Active plan '{payload.plan_slug}' not found.",
                status_code=404,
                error_code="not_found",
            )
        sub = await repo.get_org_subscription(organization_id)
        if sub is None:
            raise GatewayException(
                "Organization subscription not found.",
                status_code=404,
                error_code="not_found",
            )
        sub_rec, old_plan = sub
        prev_plan_id = old_plan.id
        prev_plan_slug = old_plan.slug
        prev_status = sub_rec.status
        now = _utcnow()
        _, month_start, month_end = utc_month_bounds(now)

        sub_rec.plan_id = plan.id
        sub_rec.status = "active"
        sub_rec.billing_mode = "zero_cost_sandbox"
        sub_rec.current_period_start = month_start
        sub_rec.current_period_end = month_end
        sub_rec.effective_at = now
        sub_rec.canceled_at = None
        sub_rec.cancel_at_period_end = False
        await session.flush()

        session.add(
            OrganizationSubscriptionHistoryRecord(
                organization_id=organization_id,
                subscription_id=sub_rec.id,
                previous_plan_id=prev_plan_id,
                previous_plan_slug=prev_plan_slug,
                new_plan_id=plan.id,
                new_plan_slug=plan.slug,
                previous_status=prev_status,
                new_status=sub_rec.status,
                changed_by_user_id=actor_user_id,
                actor_subject=actor_subject[:120],
                reason=f"Organization plan changed from '{prev_plan_slug}' to '{plan.slug}'.",
                effective_at=now,
            )
        )
        await _record_audit(
            session,
            organization_id=organization_id,
            action="saas.subscription.plan_assigned",
            target_type="organization_subscription",
            target_id=sub_rec.id,
            actor_subject=actor_subject,
            actor_user_id=actor_user_id,
            actor_key_id=None,
            detail=(
                f"Assigned plan '{plan.slug}' under zero_cost_sandbox mode "
                f"(zero_paid_api_policy={settings.zero_paid_api_policy})."
            ),
        )
        EntitlementEngine.invalidate(organization_id)
        try:
            redis_client = await ensure_redis_ready(settings)
            await EntitlementEngine.bump_redis_invalidation(redis_client, organization_id)
        except Exception:
            pass
        return await SaasService.get_entitlements(session, organization_id=organization_id)

    @staticmethod
    async def get_subscription_detail(
        session: AsyncSession, *, organization_id: str
    ) -> SubscriptionDetailResponse:
        repo = SaasRepository(session)
        await repo.ensure_system_seeds()
        org = await repo.get_organization_by_id(organization_id)
        if org is None:
            raise GatewayException(
                "Organization not found.", status_code=404, error_code="not_found"
            )
        sub = await repo.get_org_subscription(organization_id)
        if sub is None:
            raise GatewayException(
                "Organization subscription not found.",
                status_code=404,
                error_code="not_found",
            )
        sub_rec, plan = sub
        history = await repo.list_subscription_history(organization_id, limit=25)
        return SubscriptionDetailResponse(
            organization_id=org.id,
            organization_name=org.name,
            organization_status=org.status,
            subscription_id=sub_rec.id,
            plan=_to_plan_schema(plan),
            status=sub_rec.status,
            billing_mode=sub_rec.billing_mode,
            current_period_start=sub_rec.current_period_start,
            current_period_end=sub_rec.current_period_end,
            effective_at=getattr(sub_rec, "effective_at", sub_rec.created_at),
            grace_period_end=getattr(sub_rec, "grace_period_end", None),
            canceled_at=getattr(sub_rec, "canceled_at", None),
            cancel_at_period_end=sub_rec.cancel_at_period_end,
            history=[
                SubscriptionHistoryItemSchema(
                    id=h.id,
                    previous_plan_slug=h.previous_plan_slug,
                    new_plan_slug=h.new_plan_slug,
                    previous_status=h.previous_status,
                    new_status=h.new_status,
                    actor_subject=h.actor_subject,
                    reason=h.reason,
                    effective_at=h.effective_at,
                    created_at=h.created_at,
                )
                for h in history
            ],
        )

    @staticmethod
    async def get_quota_status(
        session: AsyncSession,
        *,
        settings: Settings,
        organization_id: str,
    ) -> UsagePeriodQuotaSchema:
        ent = await SaasService.get_entitlements(session, organization_id=organization_id)
        period = await UsageQuotaService.ensure_usage_period(session, organization_id)
        rpm_used, tpm_used = await UsageQuotaService.read_redis_window_usage(
            settings=settings, organization_id=organization_id
        )

        req_used = int(period.requests_used)
        req_limit = ent.monthly_request_quota
        rem_req = max(0, req_limit - req_used) if req_limit is not None else None
        req_pct = (
            round(min(100.0, (req_used / req_limit) * 100.0), 1)
            if req_limit and req_limit > 0
            else None
        )

        tok_used = int(period.total_tokens)
        tok_limit = ent.monthly_token_quota
        rem_tok = max(0, tok_limit - tok_used) if tok_limit is not None else None
        tok_pct = (
            round(min(100.0, (tok_used / tok_limit) * 100.0), 1)
            if tok_limit and tok_limit > 0
            else None
        )

        warnings: list[str] = []
        if ent.denial_reason:
            warnings.append(f"Entitlement restricted: {ent.denial_reason}")
        if req_limit is not None:
            if req_used >= req_limit:
                warnings.append("Monthly request quota exhausted (HTTP 429 active).")
            elif req_pct is not None and req_pct >= 80.0:
                warnings.append(f"Approaching monthly request quota ({req_pct}% used).")
        if tok_limit is not None:
            if tok_used >= tok_limit:
                warnings.append("Monthly token quota exhausted (HTTP 429 active).")
            elif tok_pct is not None and tok_pct >= 80.0:
                warnings.append(f"Approaching monthly token quota ({tok_pct}% used).")
        if int(period.unavailable_token_requests) > 0:
            warnings.append(
                f"{period.unavailable_token_requests} request(s) had unreported upstream token counts."
            )

        return UsagePeriodQuotaSchema(
            organization_id=organization_id,
            period_key=period.period_key,
            period_start=period.period_start,
            period_end=period.period_end,
            reset_at=period.period_end,
            requests_used=req_used,
            requests_reserved=int(period.requests_reserved),
            monthly_request_quota=req_limit,
            remaining_requests=rem_req,
            request_usage_pct=req_pct,
            input_tokens=int(period.input_tokens),
            output_tokens=int(period.output_tokens),
            total_tokens=tok_used,
            tokens_reserved=int(period.tokens_reserved),
            monthly_token_quota=tok_limit,
            remaining_tokens=rem_tok,
            token_usage_pct=tok_pct,
            unavailable_token_requests=int(period.unavailable_token_requests),
            in_flight_requests=int(period.in_flight_requests),
            max_concurrent_requests=ent.max_concurrent_requests,
            rpm_limit=ent.rpm_limit,
            tpm_limit=ent.tpm_limit,
            rpm_used_current_window=rpm_used,
            tpm_used_current_window=tpm_used,
            quota_exceeded=ent.quota_exceeded,
            warnings=warnings,
            last_reconciled_at=period.last_reconciled_at,
        )

    @staticmethod
    async def get_usage_summary(
        session: AsyncSession,
        *,
        settings: Settings,
        organization_id: str,
        period_key: str | None = None,
    ) -> OrganizationUsageSummaryResponse:
        repo = SaasRepository(session)
        sub = await repo.get_org_subscription(organization_id)
        if sub is None:
            raise GatewayException(
                "Organization subscription not found.", status_code=404, error_code="not_found"
            )
        _, plan = sub
        ent = await SaasService.get_entitlements(session, organization_id=organization_id)
        quota = await SaasService.get_quota_status(
            session, settings=settings, organization_id=organization_id
        )
        target_key = period_key or quota.period_key
        raw = await UsageQuotaService.aggregate_org_period_breakdowns(
            session, organization_id=organization_id, period_key=target_key
        )
        return OrganizationUsageSummaryResponse(
            organization_id=organization_id,
            period_key=target_key,
            period_start=quota.period_start,
            period_end=quota.period_end,
            plan=_to_plan_schema(plan),
            entitlements=ent,
            quota=quota,
            total_requests=int(raw["total_requests"]),  # type: ignore[arg-type]
            successful_requests=int(raw["successful_requests"]),  # type: ignore[arg-type]
            failed_requests=int(raw["failed_requests"]),  # type: ignore[arg-type]
            unavailable_token_requests=int(raw["unavailable_token_requests"]),  # type: ignore[arg-type]
            input_tokens=raw["input_tokens"],  # type: ignore[arg-type]
            output_tokens=raw["output_tokens"],  # type: ignore[arg-type]
            total_tokens=raw["total_tokens"],  # type: ignore[arg-type]
            daily=[
                OrganizationUsageBreakdownItemSchema(**item)  # type: ignore[arg-type]
                for item in raw["daily"]  # type: ignore[attr-defined]
            ],
            by_provider=[
                OrganizationUsageBreakdownItemSchema(**item)  # type: ignore[arg-type]
                for item in raw["by_provider"]  # type: ignore[attr-defined]
            ],
            by_model=[
                OrganizationUsageBreakdownItemSchema(**item)  # type: ignore[arg-type]
                for item in raw["by_model"]  # type: ignore[attr-defined]
            ],
            by_status=[
                OrganizationUsageBreakdownItemSchema(**item)  # type: ignore[arg-type]
                for item in raw["by_status"]  # type: ignore[attr-defined]
            ],
        )

    @staticmethod
    async def get_usage_history(
        session: AsyncSession,
        *,
        organization_id: str,
        period_key: str | None = None,
        limit: int = 25,
        offset: int = 0,
    ) -> OrganizationUsageHistoryResponse:
        rows, total = await UsageQuotaService.list_org_usage_history(
            session,
            organization_id=organization_id,
            period_key=period_key,
            limit=limit,
            offset=offset,
        )
        return OrganizationUsageHistoryResponse(
            organization_id=organization_id,
            period_key=period_key,
            total=total,
            limit=limit,
            offset=offset,
            items=[
                UsageLedgerItemSchema(
                    id=r.id,
                    request_id=r.request_id,
                    api_key_id=r.api_key_id,
                    user_id=r.user_id,
                    period_key=r.period_key,
                    provider=r.provider,
                    model=r.model,
                    request_status=r.request_status,
                    execution_outcome=r.execution_outcome,
                    input_tokens=r.input_tokens,
                    output_tokens=r.output_tokens,
                    total_tokens=r.total_tokens,
                    usage_reported=r.usage_reported,
                    counted_against_quota=r.counted_against_quota,
                    request_timestamp=r.request_timestamp,
                )
                for r in rows
            ],
        )

    @staticmethod
    async def reconcile_org_usage(
        session: AsyncSession,
        *,
        settings: Settings,
        organization_id: str,
        actor_user_id: str | None,
        actor_subject: str,
    ) -> QuotaReconcileResponse:
        res = await UsageQuotaService.reconcile_organization_usage(
            session, settings=settings, organization_id=organization_id
        )
        await _record_audit(
            session,
            organization_id=organization_id,
            action="saas.usage.reconciled",
            target_type="organization_usage_period",
            target_id=str(res["period_key"]),
            actor_subject=actor_subject,
            actor_user_id=actor_user_id,
            actor_key_id=None,
            detail=(
                f"Reconciled usage for period {res['period_key']}: "
                f"requests={res['requests_used']} tokens={res['total_tokens']} "
                f"cleared_reservations={res['cleared_stale_reservations']}."
            ),
        )
        return QuotaReconcileResponse(**res)  # type: ignore[arg-type]

    @staticmethod
    async def admin_create_plan(
        session: AsyncSession,
        *,
        settings: Settings,
        actor_user_id: str | None,
        actor_subject: str,
        payload: AdminPlanCreateRequest,
    ) -> SaasPlanSchema:
        if settings.zero_paid_api_policy and payload.monthly_price_usd > 0.0:
            raise BudgetRestrictionError(
                "Non-zero plan pricing is prohibited while ZERO_PAID_API_POLICY=true."
            )
        repo = SaasRepository(session)
        slug = payload.slug.strip().lower()
        if await repo.get_plan_by_slug(slug) is not None:
            raise GatewayException(
                f"Plan slug '{slug}' already exists.",
                status_code=409,
                error_code="conflict",
            )
        plan = SaasPlanRecord(
            slug=slug,
            name=payload.name.strip(),
            description=payload.description.strip(),
            monthly_price_usd=0.0 if settings.zero_paid_api_policy else payload.monthly_price_usd,
            monthly_request_quota=payload.monthly_request_quota,
            monthly_token_quota=payload.monthly_token_quota,
            rpm_limit=payload.rpm_limit,
            tpm_limit=payload.tpm_limit,
            max_members=payload.max_members,
            max_api_keys=payload.max_api_keys,
            max_provider_configs=payload.max_provider_configs,
            max_workspaces=payload.max_workspaces,
            max_concurrent_requests=payload.max_concurrent_requests,
            log_retention_days=payload.log_retention_days,
            analytics_retention_days=payload.analytics_retention_days,
            support_level=payload.support_level.strip(),
            allowed_strategies=list(payload.allowed_strategies),
            allowed_providers=[p.strip().lower() for p in payload.allowed_providers],
            allowed_models=[m.strip() for m in payload.allowed_models],
            feature_flags=dict(payload.feature_flags),
            is_public=payload.is_public,
            is_active=payload.is_active,
            plan_version=1,
        )
        session.add(plan)
        await session.flush()
        await _record_audit(
            session,
            organization_id=None,
            action="saas.plan.created",
            target_type="saas_plan",
            target_id=plan.id,
            actor_subject=actor_subject,
            actor_user_id=actor_user_id,
            actor_key_id=None,
            detail=f"Created SaaS plan '{plan.slug}' v1 (rpm={plan.rpm_limit}, tpm={plan.tpm_limit}).",
        )
        EntitlementEngine.invalidate_all()
        return _to_plan_schema(plan)

    @staticmethod
    async def admin_update_plan(
        session: AsyncSession,
        *,
        plan_id: str,
        actor_user_id: str | None,
        actor_subject: str,
        payload: AdminPlanUpdateRequest,
    ) -> SaasPlanSchema:
        repo = SaasRepository(session)
        plan = await repo.get_plan_by_id(plan_id)
        if plan is None:
            raise GatewayException(
                f"Plan '{plan_id}' not found.", status_code=404, error_code="not_found"
            )
        if payload.expected_version is not None and plan.plan_version != payload.expected_version:
            raise GatewayException(
                "Plan version conflict; refresh and retry.",
                status_code=409,
                error_code="conflict",
            )
        if payload.name is not None:
            plan.name = payload.name.strip()
        if payload.description is not None:
            plan.description = payload.description.strip()
        if payload.clear_monthly_request_quota:
            plan.monthly_request_quota = None
        elif payload.monthly_request_quota is not None:
            plan.monthly_request_quota = payload.monthly_request_quota
        if payload.clear_monthly_token_quota:
            plan.monthly_token_quota = None
        elif payload.monthly_token_quota is not None:
            plan.monthly_token_quota = payload.monthly_token_quota
        if payload.rpm_limit is not None:
            plan.rpm_limit = payload.rpm_limit
        if payload.tpm_limit is not None:
            plan.tpm_limit = payload.tpm_limit
        if payload.max_members is not None:
            plan.max_members = payload.max_members
        if payload.max_api_keys is not None:
            plan.max_api_keys = payload.max_api_keys
        if payload.max_provider_configs is not None:
            plan.max_provider_configs = payload.max_provider_configs
        if payload.max_workspaces is not None:
            plan.max_workspaces = payload.max_workspaces
        if payload.max_concurrent_requests is not None:
            plan.max_concurrent_requests = payload.max_concurrent_requests
        if payload.log_retention_days is not None:
            plan.log_retention_days = payload.log_retention_days
        if payload.analytics_retention_days is not None:
            plan.analytics_retention_days = payload.analytics_retention_days
        if payload.support_level is not None:
            plan.support_level = payload.support_level.strip()
        if payload.allowed_strategies is not None:
            plan.allowed_strategies = list(payload.allowed_strategies)
        if payload.allowed_providers is not None:
            plan.allowed_providers = [p.strip().lower() for p in payload.allowed_providers]
        if payload.allowed_models is not None:
            plan.allowed_models = [m.strip() for m in payload.allowed_models]
        if payload.feature_flags is not None:
            merged_flags = dict(plan.feature_flags or {})
            merged_flags.update({str(k): bool(v) for k, v in payload.feature_flags.items()})
            plan.feature_flags = merged_flags
        if payload.is_public is not None:
            plan.is_public = payload.is_public
        if payload.is_active is not None:
            plan.is_active = payload.is_active
        plan.plan_version = int(getattr(plan, "plan_version", 1) or 1) + 1
        await session.flush()

        await _record_audit(
            session,
            organization_id=None,
            action="saas.plan.updated",
            target_type="saas_plan",
            target_id=plan.id,
            actor_subject=actor_subject,
            actor_user_id=actor_user_id,
            actor_key_id=None,
            detail=f"Updated SaaS plan '{plan.slug}' to v{plan.plan_version} (active={plan.is_active}).",
        )
        EntitlementEngine.invalidate_all()
        return _to_plan_schema(plan)

    @staticmethod
    async def admin_assign_org_plan(
        session: AsyncSession,
        *,
        settings: Settings,
        organization_id: str,
        actor_user_id: str | None,
        actor_subject: str,
        payload: AdminOrgPlanAssignRequest,
    ) -> EntitlementStatusSchema:
        repo = SaasRepository(session)
        org = await repo.get_organization_by_id(organization_id)
        if org is None:
            raise GatewayException(
                "Organization not found.", status_code=404, error_code="not_found"
            )
        sub = await repo.get_org_subscription(organization_id)
        if sub is None:
            raise GatewayException(
                "Organization subscription not found.", status_code=404, error_code="not_found"
            )
        sub_rec, old_plan = sub
        prev_plan_id = old_plan.id
        prev_plan_slug = old_plan.slug
        prev_status = sub_rec.status
        now = _utcnow()

        target_plan = old_plan
        if payload.plan_slug:
            resolved = await repo.get_plan_by_slug(
                payload.plan_slug.strip().lower(), active_only=True
            )
            if resolved is None:
                raise GatewayException(
                    f"Active plan '{payload.plan_slug}' not found.",
                    status_code=404,
                    error_code="not_found",
                )
            target_plan = resolved
            sub_rec.plan_id = target_plan.id
            sub_rec.effective_at = now

        if payload.organization_status is not None:
            org.status = payload.organization_status

        if payload.status is not None:
            sub_rec.status = payload.status
            if payload.status == "canceled":
                sub_rec.canceled_at = now
            elif payload.status == "active":
                sub_rec.canceled_at = None

        if payload.cancel_at_period_end is not None:
            sub_rec.cancel_at_period_end = payload.cancel_at_period_end

        if payload.grace_period_days is not None:
            sub_rec.grace_period_end = (
                now + timedelta(days=payload.grace_period_days)
                if payload.grace_period_days > 0
                else None
            )

        if payload.reset_period:
            _, month_start, month_end = utc_month_bounds(now)
            sub_rec.current_period_start = month_start
            sub_rec.current_period_end = month_end

        sub_rec.billing_mode = "zero_cost_sandbox"
        await session.flush()

        session.add(
            OrganizationSubscriptionHistoryRecord(
                organization_id=organization_id,
                subscription_id=sub_rec.id,
                previous_plan_id=prev_plan_id,
                previous_plan_slug=prev_plan_slug,
                new_plan_id=target_plan.id,
                new_plan_slug=target_plan.slug,
                previous_status=prev_status,
                new_status=sub_rec.status,
                changed_by_user_id=actor_user_id,
                actor_subject=actor_subject[:120],
                reason=payload.reason or f"Platform admin update ({prev_plan_slug}->{target_plan.slug}, status={sub_rec.status}).",
                effective_at=now,
            )
        )
        await _record_audit(
            session,
            organization_id=organization_id,
            action="saas.subscription.admin_updated",
            target_type="organization_subscription",
            target_id=sub_rec.id,
            actor_subject=actor_subject,
            actor_user_id=actor_user_id,
            actor_key_id=None,
            detail=(
                f"Platform admin updated org subscription: plan={target_plan.slug}, "
                f"sub_status={sub_rec.status}, org_status={org.status} "
                f"(zero_paid_api_policy={settings.zero_paid_api_policy})."
            ),
        )
        EntitlementEngine.invalidate(organization_id)
        try:
            redis_client = await ensure_redis_ready(settings)
            await EntitlementEngine.bump_redis_invalidation(redis_client, organization_id)
        except Exception:
            pass
        return await SaasService.get_entitlements(session, organization_id=organization_id)

    @staticmethod
    async def create_sandbox_invoice(
        session: AsyncSession,
        *,
        organization_id: str,
        actor_user_id: str | None,
        actor_subject: str,
        payload: SandboxInvoiceCreateRequest,
    ) -> BillingInvoiceSchema:
        repo = SaasRepository(session)
        if payload.idempotency_key:
            existing = await repo.get_invoice_by_idempotency(
                organization_id, payload.idempotency_key.strip()
            )
            if existing is not None:
                return _to_invoice_schema(existing)

        sub = await repo.get_org_subscription(organization_id)
        if sub is None:
            raise GatewayException(
                "Organization subscription not found.",
                status_code=404,
                error_code="not_found",
            )
        sub_rec, _plan = sub
        counts = await repo.count_org_resources(
            organization_id, sub_rec.current_period_start
        )
        inv = BillingInvoiceRecord(
            organization_id=organization_id,
            subscription_id=sub_rec.id,
            invoice_number=f"SBX-{_utcnow().strftime('%Y%m%d')}-{secrets.token_hex(3).upper()}",
            period_start=sub_rec.current_period_start,
            period_end=sub_rec.current_period_end,
            total_requests=int(counts["requests_used_period"] or 0),
            total_tokens=int(counts["tokens_used_period"] or 0),
            amount_usd=0.0,
            status="sandbox_issued",
            idempotency_key=payload.idempotency_key.strip()
            if payload.idempotency_key
            else None,
            is_sandbox=True,
        )
        session.add(inv)
        await session.flush()
        await _record_audit(
            session,
            organization_id=organization_id,
            action="saas.billing.sandbox_invoice_issued",
            target_type="billing_invoice",
            target_id=inv.id,
            actor_subject=actor_subject,
            actor_user_id=actor_user_id,
            actor_key_id=None,
            detail=f"Issued zero-cost sandbox billing statement {inv.invoice_number} ($0.00).",
        )
        return _to_invoice_schema(inv)

    @staticmethod
    async def list_invoices(
        session: AsyncSession, *, organization_id: str
    ) -> list[BillingInvoiceSchema]:
        repo = SaasRepository(session)
        return [_to_invoice_schema(i) for i in await repo.list_invoices(organization_id)]

    @staticmethod
    async def get_platform_overview(
        session: AsyncSession, *, settings: Settings
    ) -> PlatformOverviewResponse:
        repo = SaasRepository(session)
        orgs = await repo.list_all_organizations()
        users_total = await repo.count_users()
        req_total = int(
            (await session.execute(select(func.count(GatewayRequest.id)))).scalar_one()
        )
        tok_total = (
            await session.execute(
                select(func.sum(GatewayRequest.total_tokens)).where(
                    GatewayRequest.usage_reported.is_(True)
                )
            )
        ).scalar_one()
        org_rows: list[dict[str, object]] = []
        for org in orgs:
            sub = await repo.get_org_subscription(org.id)
            plan_slug = sub[1].slug if sub else "unassigned"
            org_req_cnt = int(
                (
                    await session.execute(
                        select(func.count(GatewayRequest.id)).where(
                            GatewayRequest.organization_id == org.id
                        )
                    )
                ).scalar_one()
            )
            org_rows.append(
                {
                    "id": org.id,
                    "slug": org.slug,
                    "name": org.name,
                    "status": org.status,
                    "plan_slug": plan_slug,
                    "requests_total": org_req_cnt,
                    "created_at": org.created_at.isoformat(),
                }
            )
        return PlatformOverviewResponse(
            total_organizations=len(orgs),
            total_users=users_total,
            total_requests=req_total,
            total_reported_tokens=int(tok_total) if tok_total is not None else None,
            zero_paid_api_policy=settings.zero_paid_api_policy,
            organizations=org_rows,
        )


async def saas_repo_counts(
    repo: SaasRepository, organization_id: str, period_start: datetime
) -> dict[str, int | None]:
    return await repo.count_org_resources(organization_id, period_start)
