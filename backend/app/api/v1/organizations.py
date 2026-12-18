"""Multi-tenant organization, team RBAC, tenant API keys, BYOK providers, plans, and sandbox billing routes."""

from typing import Annotated

from fastapi import APIRouter, Query, Request, status

from app.api.dependencies.auth import AuthContext, OrgContextDep, PlatformAdminDep, SaaSUserDep
from app.api.dependencies.common import SettingsDep
from app.core.exceptions import DependencyUnavailableError
from app.db.session import get_session_factory
from app.repositories.saas_repository import SaasRepository
from app.schemas.errors import GatewayErrorResponseSchema
from app.schemas.saas import (
    AdminEmailAttemptListResponseSchema,
    AdminEmailOutboxListResponseSchema,
    AdminEmailRetryResponseSchema,
    AdminEmailStatusResponseSchema,
    AdminOrgPlanAssignRequest,
    AdminPlanCreateRequest,
    AdminPlanUpdateRequest,
    BillingInvoiceSchema,
    EntitlementStatusSchema,
    MemberRoleUpdateRequest,
    OnboardingCompleteStepRequest,
    OnboardingStatusResponse,
    OrganizationCreateRequest,
    OrganizationInviteAcceptRequest,
    OrganizationInviteActionResponse,
    OrganizationInviteCreateRequest,
    OrganizationInviteCreateResponse,
    OrganizationInviteSchema,
    OrganizationMemberSchema,
    OrganizationSummarySchema,
    OrganizationSwitchRequest,
    OrganizationUsageHistoryResponse,
    OrganizationUsageSummaryResponse,
    PlanAssignRequest,
    PlatformOverviewResponse,
    QuotaReconcileResponse,
    SaasPlanSchema,
    SandboxInvoiceCreateRequest,
    SubscriptionDetailResponse,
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
    UsagePeriodQuotaSchema,
)
from app.schemas.security import AdminAuditLogItemSchema, AdminAuditLogListResponseSchema
from app.services.email_workflows import EmailWorkflowService
from app.services.saas_service import SaasService

router = APIRouter(prefix="/saas", tags=["SaaS Multi-Tenancy & Organizations"])


def _require_db(settings: SettingsDep):  # type: ignore[no-untyped-def]
    session_factory = get_session_factory()
    if session_factory is None or not settings.database_url:
        raise DependencyUnavailableError("PostgreSQL is required for organization operations.")
    return session_factory


@router.get(
    "/plans",
    response_model=list[SaasPlanSchema],
    summary="List configurable commercial SaaS plans and entitlement limits",
)
async def list_saas_plans(settings: SettingsDep) -> list[SaasPlanSchema]:
    session_factory = _require_db(settings)
    async with session_factory() as session:
        async with session.begin():
            return await SaasService.list_plans(session)


@router.get(
    "/orgs",
    response_model=list[OrganizationSummarySchema],
    summary="List organizations the authenticated SaaS user belongs to",
)
async def list_user_organizations(
    settings: SettingsDep,
    auth: SaaSUserDep,
) -> list[OrganizationSummarySchema]:
    session_factory = _require_db(settings)
    async with session_factory() as session:
        me = await SaasService.get_me(
            session,
            user_id=str(auth.user_id),
            active_organization_id=auth.organization_id,
        )
        return me.organizations


@router.post(
    "/orgs",
    response_model=OrganizationSummarySchema,
    status_code=status.HTTP_201_CREATED,
    summary="Create a new customer organization and assign caller as org_owner",
)
async def create_organization(
    payload: OrganizationCreateRequest,
    settings: SettingsDep,
    auth: SaaSUserDep,
) -> OrganizationSummarySchema:
    session_factory = _require_db(settings)
    async with session_factory() as session:
        async with session.begin():
            return await SaasService.create_organization(
                session,
                user_id=str(auth.user_id),
                session_jti=auth.session_jti,
                payload=payload,
            )


@router.post(
    "/orgs/switch",
    response_model=OrganizationSummarySchema,
    summary="Switch the active organization on the caller's session",
)
async def switch_organization(
    payload: OrganizationSwitchRequest,
    settings: SettingsDep,
    auth: SaaSUserDep,
) -> OrganizationSummarySchema:
    session_factory = _require_db(settings)
    async with session_factory() as session:
        async with session.begin():
            return await SaasService.switch_organization(
                session,
                user_id=str(auth.user_id),
                session_jti=auth.session_jti,
                organization_id=payload.organization_id,
            )


@router.post(
    "/invitations/accept",
    response_model=OrganizationSummarySchema,
    summary="Accept an organization team invitation token",
)
@router.post(
    "/orgs/invitations/accept",
    response_model=OrganizationSummarySchema,
    summary="Accept an organization team invitation token (legacy path alias)",
)
async def accept_invitation(
    payload: OrganizationInviteAcceptRequest,
    settings: SettingsDep,
    auth: SaaSUserDep,
) -> OrganizationSummarySchema:
    session_factory = _require_db(settings)
    async with session_factory() as session:
        async with session.begin():
            return await SaasService.accept_invitation(
                session,
                settings=settings,
                user_id=str(auth.user_id),
                payload=payload,
            )


@router.post(
    "/invitations/decline",
    response_model=OrganizationInviteActionResponse,
    summary="Decline a pending organization invitation belonging to the caller",
)
async def decline_invitation(
    payload: OrganizationInviteAcceptRequest,
    settings: SettingsDep,
    auth: SaaSUserDep,
) -> OrganizationInviteActionResponse:
    session_factory = _require_db(settings)
    async with session_factory() as session:
        async with session.begin():
            return await SaasService.decline_invitation(
                session,
                settings=settings,
                user_id=str(auth.user_id),
                token=payload.token,
            )


@router.get(
    "/orgs/{org_id}/settings",
    response_model=TenantSettingsSchema,
    responses={403: {"model": GatewayErrorResponseSchema}},
)
async def get_organization_settings(
    org_id: str,
    settings: SettingsDep,
    auth: SaaSUserDep,
) -> TenantSettingsSchema:
    session_factory = _require_db(settings)
    async with session_factory() as session:
        await SaasService.require_org_access(
            session,
            organization_id=org_id,
            user_id=auth.user_id,
            is_platform_admin=auth.is_platform_admin,
            permission="org:read",
        )
        return await SaasService.get_settings(session, organization_id=org_id)


@router.put(
    "/orgs/{org_id}/settings",
    response_model=TenantSettingsSchema,
    responses={403: {"model": GatewayErrorResponseSchema}},
)
async def update_organization_settings(
    org_id: str,
    payload: TenantSettingsUpdateRequest,
    settings: SettingsDep,
    auth: SaaSUserDep,
) -> TenantSettingsSchema:
    session_factory = _require_db(settings)
    async with session_factory() as session:
        async with session.begin():
            await SaasService.require_org_access(
                session,
                organization_id=org_id,
                user_id=auth.user_id,
                is_platform_admin=auth.is_platform_admin,
                permission="org:write",
            )
            return await SaasService.update_settings(
                session,
                settings=settings,
                organization_id=org_id,
                actor_user_id=auth.user_id,
                actor_subject=auth.subject,
                payload=payload,
            )


@router.get(
    "/orgs/{org_id}/members",
    summary="List organization team members and pending invitations",
)
async def list_organization_members(
    org_id: str,
    settings: SettingsDep,
    auth: SaaSUserDep,
) -> dict[str, object]:
    session_factory = _require_db(settings)
    async with session_factory() as session:
        await SaasService.require_org_access(
            session,
            organization_id=org_id,
            user_id=auth.user_id,
            is_platform_admin=auth.is_platform_admin,
            permission="team:read",
        )
        members, invitations = await SaasService.list_members_and_invitations(
            session, organization_id=org_id
        )
        return {"members": members, "invitations": invitations}


@router.get(
    "/orgs/{org_id}/invitations",
    response_model=list[OrganizationInviteSchema],
    summary="List organization invitations and delivery states",
)
async def list_organization_invitations(
    org_id: str,
    settings: SettingsDep,
    auth: SaaSUserDep,
) -> list[OrganizationInviteSchema]:
    session_factory = _require_db(settings)
    async with session_factory() as session:
        await SaasService.require_org_access(
            session,
            organization_id=org_id,
            user_id=auth.user_id,
            is_platform_admin=auth.is_platform_admin,
            permission="team:read",
        )
        _members, invitations = await SaasService.list_members_and_invitations(
            session, organization_id=org_id
        )
        return invitations


@router.post(
    "/orgs/{org_id}/invitations",
    response_model=OrganizationInviteCreateResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a team invitation and queue outbound delivery",
)
async def invite_organization_member(
    org_id: str,
    payload: OrganizationInviteCreateRequest,
    settings: SettingsDep,
    auth: SaaSUserDep,
) -> OrganizationInviteCreateResponse:
    session_factory = _require_db(settings)
    async with session_factory() as session:
        async with session.begin():
            await SaasService.require_org_access(
                session,
                organization_id=org_id,
                user_id=auth.user_id,
                is_platform_admin=auth.is_platform_admin,
                permission="team:manage",
            )
            return await SaasService.create_invitation(
                session,
                settings=settings,
                organization_id=org_id,
                invited_by_user_id=str(auth.user_id),
                actor_subject=auth.subject,
                payload=payload,
            )


@router.post(
    "/orgs/{org_id}/invitations/{invitation_id}/revoke",
    response_model=OrganizationInviteActionResponse,
    summary="Revoke a pending organization invitation",
)
async def revoke_organization_invitation(
    org_id: str,
    invitation_id: str,
    settings: SettingsDep,
    auth: SaaSUserDep,
) -> OrganizationInviteActionResponse:
    session_factory = _require_db(settings)
    async with session_factory() as session:
        async with session.begin():
            await SaasService.require_org_access(
                session,
                organization_id=org_id,
                user_id=auth.user_id,
                is_platform_admin=auth.is_platform_admin,
                permission="team:manage",
            )
            return await SaasService.revoke_invitation(
                session,
                settings=settings,
                organization_id=org_id,
                invitation_id=invitation_id,
                actor_user_id=str(auth.user_id),
                actor_subject=auth.subject,
            )


@router.post(
    "/orgs/{org_id}/invitations/{invitation_id}/resend",
    response_model=OrganizationInviteActionResponse,
    summary="Rotate token and re-queue an organization invitation email",
)
async def resend_organization_invitation(
    org_id: str,
    invitation_id: str,
    settings: SettingsDep,
    auth: SaaSUserDep,
) -> OrganizationInviteActionResponse:
    session_factory = _require_db(settings)
    async with session_factory() as session:
        async with session.begin():
            await SaasService.require_org_access(
                session,
                organization_id=org_id,
                user_id=auth.user_id,
                is_platform_admin=auth.is_platform_admin,
                permission="team:manage",
            )
            return await SaasService.resend_invitation(
                session,
                settings=settings,
                organization_id=org_id,
                invitation_id=invitation_id,
                actor_user_id=str(auth.user_id),
                actor_subject=auth.subject,
            )


@router.patch(
    "/orgs/{org_id}/members/{member_id}",
    response_model=OrganizationMemberSchema,
    summary="Update a team member's RBAC role within the organization",
)
async def update_organization_member_role(
    org_id: str,
    member_id: str,
    payload: MemberRoleUpdateRequest,
    settings: SettingsDep,
    auth: SaaSUserDep,
) -> OrganizationMemberSchema:
    session_factory = _require_db(settings)
    async with session_factory() as session:
        async with session.begin():
            await SaasService.require_org_access(
                session,
                organization_id=org_id,
                user_id=auth.user_id,
                is_platform_admin=auth.is_platform_admin,
                permission="team:manage",
            )
            return await SaasService.update_member_role(
                session,
                organization_id=org_id,
                member_id=member_id,
                actor_user_id=str(auth.user_id),
                actor_subject=auth.subject,
                payload=payload,
            )


@router.get(
    "/orgs/{org_id}/api-keys",
    response_model=list[TenantApiKeySummarySchema],
    summary="List masked tenant API keys scoped strictly to the organization",
)
async def list_organization_api_keys(
    org_id: str,
    settings: SettingsDep,
    auth: SaaSUserDep,
    include_revoked: Annotated[bool, Query()] = True,
) -> list[TenantApiKeySummarySchema]:
    session_factory = _require_db(settings)
    async with session_factory() as session:
        await SaasService.require_org_access(
            session,
            organization_id=org_id,
            user_id=auth.user_id,
            is_platform_admin=auth.is_platform_admin,
            permission="keys:read",
        )
        return await SaasService.list_tenant_api_keys(
            session, organization_id=org_id, include_revoked=include_revoked
        )


@router.post(
    "/orgs/{org_id}/api-keys",
    response_model=TenantApiKeyCreateResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a tenant-scoped API key (plaintext returned once)",
)
async def create_organization_api_key(
    org_id: str,
    payload: TenantApiKeyCreateRequest,
    settings: SettingsDep,
    auth: SaaSUserDep,
) -> TenantApiKeyCreateResponse:
    session_factory = _require_db(settings)
    async with session_factory() as session:
        async with session.begin():
            await SaasService.require_org_access(
                session,
                organization_id=org_id,
                user_id=auth.user_id,
                is_platform_admin=auth.is_platform_admin,
                permission="keys:manage",
            )
            return await SaasService.create_tenant_api_key(
                session,
                settings=settings,
                organization_id=org_id,
                actor_user_id=auth.user_id,
                actor_subject=auth.subject,
                payload=payload,
            )


@router.delete(
    "/orgs/{org_id}/api-keys/{key_id}",
    response_model=TenantApiKeySummarySchema,
    summary="Revoke a tenant-scoped API key immediately",
)
async def revoke_organization_api_key(
    org_id: str,
    key_id: str,
    settings: SettingsDep,
    auth: SaaSUserDep,
) -> TenantApiKeySummarySchema:
    session_factory = _require_db(settings)
    async with session_factory() as session:
        async with session.begin():
            await SaasService.require_org_access(
                session,
                organization_id=org_id,
                user_id=auth.user_id,
                is_platform_admin=auth.is_platform_admin,
                permission="keys:manage",
            )
            return await SaasService.revoke_tenant_api_key(
                session,
                organization_id=org_id,
                key_id=key_id,
                actor_user_id=auth.user_id,
                actor_subject=auth.subject,
            )


@router.get(
    "/orgs/{org_id}/providers",
    response_model=list[TenantProviderSummarySchema],
    summary="List organization BYOK provider configurations (never returns encrypted secrets)",
)
async def list_organization_providers(
    org_id: str,
    settings: SettingsDep,
    auth: SaaSUserDep,
) -> list[TenantProviderSummarySchema]:
    session_factory = _require_db(settings)
    async with session_factory() as session:
        await SaasService.require_org_access(
            session,
            organization_id=org_id,
            user_id=auth.user_id,
            is_platform_admin=auth.is_platform_admin,
            permission="providers:read",
        )
        return await SaasService.list_tenant_providers(session, organization_id=org_id)


@router.get(
    "/orgs/{org_id}/providers/audit-logs",
    response_model=AdminAuditLogListResponseSchema,
    summary="List tenant-isolated BYOK & provider management audit logs",
)
async def list_organization_provider_audit_logs(
    org_id: str,
    settings: SettingsDep,
    auth: SaaSUserDep,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> AdminAuditLogListResponseSchema:
    session_factory = _require_db(settings)
    async with session_factory() as session:
        await SaasService.require_org_access(
            session,
            organization_id=org_id,
            user_id=auth.user_id,
            is_platform_admin=auth.is_platform_admin,
            permission="providers:read",
        )
        repo = SaasRepository(session)
        rows, total = await repo.list_provider_audit_logs(
            org_id, limit=limit, offset=offset
        )
        return AdminAuditLogListResponseSchema(
            database_connected=True,
            total=total,
            limit=limit,
            offset=offset,
            items=[
                AdminAuditLogItemSchema(
                    id=r.id,
                    action=r.action,
                    target_type=r.target_type,
                    target_id=r.target_id,
                    actor_subject=r.actor_subject,
                    actor_key_id=r.actor_key_id,
                    request_id=r.request_id,
                    detail=r.detail,
                    created_at=r.created_at,
                )
                for r in rows
            ],
        )


@router.post(
    "/orgs/{org_id}/providers",
    response_model=TenantProviderSummarySchema,
    summary="Create or update a tenant BYOK provider configuration with SecretVault AES-256-GCM encryption",
)
async def upsert_organization_provider(
    org_id: str,
    payload: TenantProviderUpsertRequest,
    settings: SettingsDep,
    auth: SaaSUserDep,
) -> TenantProviderSummarySchema:
    session_factory = _require_db(settings)
    async with session_factory() as session:
        async with session.begin():
            await SaasService.require_org_access(
                session,
                organization_id=org_id,
                user_id=auth.user_id,
                is_platform_admin=auth.is_platform_admin,
                permission="providers:manage",
            )
            return await SaasService.upsert_tenant_provider(
                session,
                settings=settings,
                organization_id=org_id,
                actor_user_id=auth.user_id,
                actor_subject=auth.subject,
                payload=payload,
            )


@router.patch(
    "/orgs/{org_id}/providers/{config_id}",
    response_model=TenantProviderSummarySchema,
    summary="Update provider settings, enable/disable status, or priority",
)
async def update_organization_provider(
    org_id: str,
    config_id: str,
    payload: TenantProviderUpdateRequest,
    settings: SettingsDep,
    auth: SaaSUserDep,
) -> TenantProviderSummarySchema:
    session_factory = _require_db(settings)
    async with session_factory() as session:
        async with session.begin():
            await SaasService.require_org_access(
                session,
                organization_id=org_id,
                user_id=auth.user_id,
                is_platform_admin=auth.is_platform_admin,
                permission="providers:manage",
            )
            return await SaasService.update_tenant_provider(
                session,
                settings=settings,
                organization_id=org_id,
                config_id=config_id,
                actor_user_id=auth.user_id,
                actor_subject=auth.subject,
                payload=payload,
            )


@router.post(
    "/orgs/{org_id}/providers/{config_id}/rotate-credential",
    response_model=TenantProviderSummarySchema,
    summary="Replace or key-rotate an encrypted BYOK credential safely",
)
async def rotate_organization_provider_credential(
    org_id: str,
    config_id: str,
    payload: TenantProviderRotateCredentialRequest,
    settings: SettingsDep,
    auth: SaaSUserDep,
) -> TenantProviderSummarySchema:
    session_factory = _require_db(settings)
    async with session_factory() as session:
        async with session.begin():
            await SaasService.require_org_access(
                session,
                organization_id=org_id,
                user_id=auth.user_id,
                is_platform_admin=auth.is_platform_admin,
                permission="providers:manage",
            )
            return await SaasService.rotate_tenant_provider_credential(
                session,
                settings=settings,
                organization_id=org_id,
                config_id=config_id,
                actor_user_id=auth.user_id,
                actor_subject=auth.subject,
                payload=payload,
            )


@router.post(
    "/orgs/{org_id}/providers/{config_id}/revoke-credential",
    response_model=TenantProviderSummarySchema,
    summary="Revoke stored BYOK credential and disable provider execution immediately",
)
async def revoke_organization_provider_credential(
    org_id: str,
    config_id: str,
    settings: SettingsDep,
    auth: SaaSUserDep,
) -> TenantProviderSummarySchema:
    session_factory = _require_db(settings)
    async with session_factory() as session:
        async with session.begin():
            await SaasService.require_org_access(
                session,
                organization_id=org_id,
                user_id=auth.user_id,
                is_platform_admin=auth.is_platform_admin,
                permission="providers:manage",
            )
            return await SaasService.revoke_tenant_provider_credential(
                session,
                organization_id=org_id,
                config_id=config_id,
                actor_user_id=auth.user_id,
                actor_subject=auth.subject,
            )


@router.post(
    "/orgs/{org_id}/providers/{config_id}/validate",
    response_model=TenantProviderValidationResponse,
    summary="Perform live upstream connection, authentication, and model availability validation",
)
async def validate_organization_provider(
    org_id: str,
    config_id: str,
    settings: SettingsDep,
    auth: SaaSUserDep,
) -> TenantProviderValidationResponse:
    session_factory = _require_db(settings)
    async with session_factory() as session:
        async with session.begin():
            await SaasService.require_org_access(
                session,
                organization_id=org_id,
                user_id=auth.user_id,
                is_platform_admin=auth.is_platform_admin,
                permission="providers:manage",
            )
            return await SaasService.validate_tenant_provider(
                session,
                settings=settings,
                organization_id=org_id,
                config_id=config_id,
                actor_user_id=auth.user_id,
                actor_subject=auth.subject,
            )


@router.post(
    "/orgs/{org_id}/providers/{config_id}/discover-models",
    response_model=TenantProviderDiscoveryResponse,
    summary="Discover actual available models for an organization's provider configuration",
)
async def discover_organization_provider_models(
    org_id: str,
    config_id: str,
    settings: SettingsDep,
    auth: SaaSUserDep,
) -> TenantProviderDiscoveryResponse:
    session_factory = _require_db(settings)
    async with session_factory() as session:
        async with session.begin():
            await SaasService.require_org_access(
                session,
                organization_id=org_id,
                user_id=auth.user_id,
                is_platform_admin=auth.is_platform_admin,
                permission="providers:manage",
            )
            return await SaasService.discover_tenant_provider_models(
                session,
                settings=settings,
                organization_id=org_id,
                config_id=config_id,
                actor_user_id=auth.user_id,
                actor_subject=auth.subject,
            )


@router.put(
    "/orgs/{org_id}/providers/{config_id}/models",
    response_model=TenantProviderSummarySchema,
    summary="Configure eligible/disabled models for a tenant provider",
)
async def update_organization_provider_models(
    org_id: str,
    config_id: str,
    payload: TenantProviderModelsUpdateRequest,
    settings: SettingsDep,
    auth: SaaSUserDep,
) -> TenantProviderSummarySchema:
    session_factory = _require_db(settings)
    async with session_factory() as session:
        async with session.begin():
            await SaasService.require_org_access(
                session,
                organization_id=org_id,
                user_id=auth.user_id,
                is_platform_admin=auth.is_platform_admin,
                permission="providers:manage",
            )
            return await SaasService.update_tenant_provider_models(
                session,
                organization_id=org_id,
                config_id=config_id,
                actor_user_id=auth.user_id,
                actor_subject=auth.subject,
                payload=payload,
            )


@router.delete(
    "/orgs/{org_id}/providers/{config_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a tenant BYOK provider configuration (audit history preserved)",
)
async def delete_organization_provider(
    org_id: str,
    config_id: str,
    settings: SettingsDep,
    auth: SaaSUserDep,
) -> None:
    session_factory = _require_db(settings)
    async with session_factory() as session:
        async with session.begin():
            await SaasService.require_org_access(
                session,
                organization_id=org_id,
                user_id=auth.user_id,
                is_platform_admin=auth.is_platform_admin,
                permission="providers:manage",
            )
            await SaasService.delete_tenant_provider(
                session,
                organization_id=org_id,
                config_id=config_id,
                actor_user_id=auth.user_id,
                actor_subject=auth.subject,
            )


@router.get(
    "/orgs/{org_id}/entitlements",
    response_model=EntitlementStatusSchema,
    summary="Inspect organization plan subscription, quota usage, and remaining entitlements",
)
async def get_organization_entitlements(
    org_id: str,
    settings: SettingsDep,
    auth: SaaSUserDep,
) -> EntitlementStatusSchema:
    session_factory = _require_db(settings)
    async with session_factory() as session:
        async with session.begin():
            await SaasService.require_org_access(
                session,
                organization_id=org_id,
                user_id=auth.user_id,
                is_platform_admin=auth.is_platform_admin,
                permission="org:read",
            )
            return await SaasService.get_entitlements(session, organization_id=org_id)


@router.get(
    "/entitlements",
    response_model=EntitlementStatusSchema,
    summary="Inspect active organization's entitlements and remaining limits",
)
async def get_active_entitlements(
    settings: SettingsDep,
    auth: OrgContextDep,
) -> EntitlementStatusSchema:
    session_factory = _require_db(settings)
    async with session_factory() as session:
        async with session.begin():
            return await SaasService.get_entitlements(
                session, organization_id=str(auth.organization_id)
            )


@router.get(
    "/orgs/{org_id}/subscription",
    response_model=SubscriptionDetailResponse,
    summary="Inspect active subscription status, period bounds, and plan change history",
)
async def get_organization_subscription(
    org_id: str,
    settings: SettingsDep,
    auth: SaaSUserDep,
) -> SubscriptionDetailResponse:
    session_factory = _require_db(settings)
    async with session_factory() as session:
        await SaasService.require_org_access(
            session,
            organization_id=org_id,
            user_id=auth.user_id,
            is_platform_admin=auth.is_platform_admin,
            permission="org:read",
        )
        return await SaasService.get_subscription_detail(session, organization_id=org_id)


@router.get(
    "/subscription",
    response_model=SubscriptionDetailResponse,
    summary="Inspect active organization's subscription and plan history",
)
async def get_active_subscription(
    settings: SettingsDep,
    auth: OrgContextDep,
) -> SubscriptionDetailResponse:
    session_factory = _require_db(settings)
    async with session_factory() as session:
        return await SaasService.get_subscription_detail(
            session, organization_id=str(auth.organization_id)
        )


@router.get(
    "/orgs/{org_id}/quotas/status",
    response_model=UsagePeriodQuotaSchema,
    summary="Inspect real-time monthly request/token/concurrency quota and Redis RPM/TPM usage",
)
async def get_organization_quota_status(
    org_id: str,
    settings: SettingsDep,
    auth: SaaSUserDep,
) -> UsagePeriodQuotaSchema:
    session_factory = _require_db(settings)
    async with session_factory() as session:
        async with session.begin():
            await SaasService.require_org_access(
                session,
                organization_id=org_id,
                user_id=auth.user_id,
                is_platform_admin=auth.is_platform_admin,
                permission="analytics:read",
            )
            return await SaasService.get_quota_status(
                session, settings=settings, organization_id=org_id
            )


@router.get(
    "/quotas",
    response_model=UsagePeriodQuotaSchema,
    summary="Alias for active organization quota status",
)
@router.get(
    "/quotas/status",
    response_model=UsagePeriodQuotaSchema,
    summary="Active organization quota status",
)
async def get_active_quota_status(
    settings: SettingsDep,
    auth: OrgContextDep,
) -> UsagePeriodQuotaSchema:
    session_factory = _require_db(settings)
    async with session_factory() as session:
        async with session.begin():
            return await SaasService.get_quota_status(
                session, settings=settings, organization_id=str(auth.organization_id)
            )


@router.get(
    "/orgs/{org_id}/usage/summary",
    response_model=OrganizationUsageSummaryResponse,
    summary="Inspect tenant-isolated authoritative usage summary and breakdowns",
)
async def get_organization_usage_summary(
    org_id: str,
    settings: SettingsDep,
    auth: SaaSUserDep,
    period_key: Annotated[str | None, Query(pattern=r"^\d{4}-\d{2}$")] = None,
) -> OrganizationUsageSummaryResponse:
    session_factory = _require_db(settings)
    async with session_factory() as session:
        async with session.begin():
            await SaasService.require_org_access(
                session,
                organization_id=org_id,
                user_id=auth.user_id,
                is_platform_admin=auth.is_platform_admin,
                permission="analytics:read",
            )
            return await SaasService.get_usage_summary(
                session, settings=settings, organization_id=org_id, period_key=period_key
            )


@router.get(
    "/usage",
    response_model=OrganizationUsageSummaryResponse,
    summary="Active organization authoritative usage summary",
)
@router.get(
    "/usage/summary",
    response_model=OrganizationUsageSummaryResponse,
    summary="Active organization usage summary and breakdowns",
)
async def get_active_usage_summary(
    settings: SettingsDep,
    auth: OrgContextDep,
    period_key: Annotated[str | None, Query(pattern=r"^\d{4}-\d{2}$")] = None,
) -> OrganizationUsageSummaryResponse:
    session_factory = _require_db(settings)
    async with session_factory() as session:
        async with session.begin():
            return await SaasService.get_usage_summary(
                session,
                settings=settings,
                organization_id=str(auth.organization_id),
                period_key=period_key,
            )


@router.get(
    "/orgs/{org_id}/usage/history",
    response_model=OrganizationUsageHistoryResponse,
    summary="Inspect paginated tenant-isolated usage ledger entries",
)
async def get_organization_usage_history(
    org_id: str,
    settings: SettingsDep,
    auth: SaaSUserDep,
    period_key: Annotated[str | None, Query(pattern=r"^\d{4}-\d{2}$")] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 25,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> OrganizationUsageHistoryResponse:
    session_factory = _require_db(settings)
    async with session_factory() as session:
        await SaasService.require_org_access(
            session,
            organization_id=org_id,
            user_id=auth.user_id,
            is_platform_admin=auth.is_platform_admin,
            permission="analytics:read",
        )
        return await SaasService.get_usage_history(
            session,
            organization_id=org_id,
            period_key=period_key,
            limit=limit,
            offset=offset,
        )


@router.get(
    "/usage/history",
    response_model=OrganizationUsageHistoryResponse,
    summary="Active organization paginated usage ledger history",
)
async def get_active_usage_history(
    settings: SettingsDep,
    auth: OrgContextDep,
    period_key: Annotated[str | None, Query(pattern=r"^\d{4}-\d{2}$")] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 25,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> OrganizationUsageHistoryResponse:
    session_factory = _require_db(settings)
    async with session_factory() as session:
        return await SaasService.get_usage_history(
            session,
            organization_id=str(auth.organization_id),
            period_key=period_key,
            limit=limit,
            offset=offset,
        )


@router.post(
    "/orgs/{org_id}/quotas/reconcile",
    response_model=QuotaReconcileResponse,
    summary="Reconcile PostgreSQL monthly ledger counters and Redis snapshot cache",
)
async def reconcile_organization_quotas(
    org_id: str,
    settings: SettingsDep,
    auth: SaaSUserDep,
) -> QuotaReconcileResponse:
    session_factory = _require_db(settings)
    async with session_factory() as session:
        async with session.begin():
            await SaasService.require_org_access(
                session,
                organization_id=org_id,
                user_id=auth.user_id,
                is_platform_admin=auth.is_platform_admin,
                permission="org:write",
            )
            return await SaasService.reconcile_org_usage(
                session,
                settings=settings,
                organization_id=org_id,
                actor_user_id=auth.user_id,
                actor_subject=auth.subject,
            )


# ----------------------------------------------------------------------
# Platform Admin Plan & Organization Quota Governance (Strictly Isolated)
# ----------------------------------------------------------------------


@router.get(
    "/admin/plans",
    response_model=list[SaasPlanSchema],
    summary="List all SaaS plans including inactive tiers (platform admins only)",
    responses={401: {"model": GatewayErrorResponseSchema}, 403: {"model": GatewayErrorResponseSchema}},
)
async def admin_list_plans(
    settings: SettingsDep,
    _platform_admin: PlatformAdminDep,
) -> list[SaasPlanSchema]:
    session_factory = _require_db(settings)
    async with session_factory() as session:
        async with session.begin():
            return await SaasService.list_plans(session, include_inactive=True)


@router.post(
    "/admin/plans",
    response_model=SaasPlanSchema,
    status_code=status.HTTP_201_CREATED,
    summary="Create a new SaaS plan configuration (platform admins only)",
    responses={401: {"model": GatewayErrorResponseSchema}, 403: {"model": GatewayErrorResponseSchema}},
)
async def admin_create_plan(
    payload: AdminPlanCreateRequest,
    settings: SettingsDep,
    platform_admin: PlatformAdminDep,
) -> SaasPlanSchema:
    session_factory = _require_db(settings)
    async with session_factory() as session:
        async with session.begin():
            return await SaasService.admin_create_plan(
                session,
                settings=settings,
                actor_user_id=platform_admin.user_id,
                actor_subject=platform_admin.subject,
                payload=payload,
            )


@router.patch(
    "/admin/plans/{plan_id}",
    response_model=SaasPlanSchema,
    summary="Update SaaS plan limits, quotas, and feature flags with version bump (platform admins only)",
    responses={401: {"model": GatewayErrorResponseSchema}, 403: {"model": GatewayErrorResponseSchema}},
)
async def admin_update_plan(
    plan_id: str,
    payload: AdminPlanUpdateRequest,
    settings: SettingsDep,
    platform_admin: PlatformAdminDep,
) -> SaasPlanSchema:
    session_factory = _require_db(settings)
    async with session_factory() as session:
        async with session.begin():
            return await SaasService.admin_update_plan(
                session,
                plan_id=plan_id,
                actor_user_id=platform_admin.user_id,
                actor_subject=platform_admin.subject,
                payload=payload,
            )


@router.patch(
    "/admin/organizations/{organization_id}/plan",
    response_model=EntitlementStatusSchema,
    summary="Assign plan or update subscription/org status for any organization (platform admins only)",
    responses={401: {"model": GatewayErrorResponseSchema}, 403: {"model": GatewayErrorResponseSchema}},
)
async def admin_assign_organization_plan(
    organization_id: str,
    payload: AdminOrgPlanAssignRequest,
    settings: SettingsDep,
    platform_admin: PlatformAdminDep,
) -> EntitlementStatusSchema:
    session_factory = _require_db(settings)
    async with session_factory() as session:
        async with session.begin():
            return await SaasService.admin_assign_org_plan(
                session,
                settings=settings,
                organization_id=organization_id,
                actor_user_id=platform_admin.user_id,
                actor_subject=platform_admin.subject,
                payload=payload,
            )


@router.post(
    "/admin/organizations/{organization_id}/reconcile",
    response_model=QuotaReconcileResponse,
    summary="Platform admin quota reconciliation for an organization",
)
async def admin_reconcile_organization(
    organization_id: str,
    settings: SettingsDep,
    platform_admin: PlatformAdminDep,
) -> QuotaReconcileResponse:
    session_factory = _require_db(settings)
    async with session_factory() as session:
        async with session.begin():
            return await SaasService.reconcile_org_usage(
                session,
                settings=settings,
                organization_id=organization_id,
                actor_user_id=platform_admin.user_id,
                actor_subject=platform_admin.subject,
            )


@router.get(
    "/admin/usage/overview",
    response_model=PlatformOverviewResponse,
    summary="Platform-wide multi-tenant usage overview (platform admins only)",
)
async def admin_platform_usage_overview(
    settings: SettingsDep,
    _platform_admin: PlatformAdminDep,
) -> PlatformOverviewResponse:
    session_factory = _require_db(settings)
    async with session_factory() as session:
        return await SaasService.get_platform_overview(session, settings=settings)


@router.post(
    "/orgs/{org_id}/plan",
    response_model=EntitlementStatusSchema,
    summary="Assign an organization subscription plan (strictly zero_cost_sandbox while zero-paid active)",
)
async def assign_organization_plan(
    org_id: str,
    payload: PlanAssignRequest,
    settings: SettingsDep,
    auth: SaaSUserDep,
) -> EntitlementStatusSchema:
    session_factory = _require_db(settings)
    async with session_factory() as session:
        async with session.begin():
            await SaasService.require_org_access(
                session,
                organization_id=org_id,
                user_id=auth.user_id,
                is_platform_admin=auth.is_platform_admin,
                permission="billing:manage",
            )
            return await SaasService.assign_plan(
                session,
                settings=settings,
                organization_id=org_id,
                actor_user_id=auth.user_id,
                actor_subject=auth.subject,
                payload=payload,
            )


@router.get(
    "/orgs/{org_id}/invoices",
    response_model=list[BillingInvoiceSchema],
    summary="List organization sandbox billing statements",
)
async def list_organization_invoices(
    org_id: str,
    settings: SettingsDep,
    auth: SaaSUserDep,
) -> list[BillingInvoiceSchema]:
    session_factory = _require_db(settings)
    async with session_factory() as session:
        await SaasService.require_org_access(
            session,
            organization_id=org_id,
            user_id=auth.user_id,
            is_platform_admin=auth.is_platform_admin,
            permission="billing:read",
        )
        return await SaasService.list_invoices(session, organization_id=org_id)


@router.post(
    "/orgs/{org_id}/invoices/sandbox",
    response_model=BillingInvoiceSchema,
    status_code=status.HTTP_201_CREATED,
    summary="Generate an idempotent $0.00 sandbox billing ledger summary for current usage",
)
async def generate_sandbox_invoice(
    org_id: str,
    payload: SandboxInvoiceCreateRequest,
    settings: SettingsDep,
    auth: SaaSUserDep,
) -> BillingInvoiceSchema:
    session_factory = _require_db(settings)
    async with session_factory() as session:
        async with session.begin():
            await SaasService.require_org_access(
                session,
                organization_id=org_id,
                user_id=auth.user_id,
                is_platform_admin=auth.is_platform_admin,
                permission="billing:manage",
            )
            return await SaasService.create_sandbox_invoice(
                session,
                organization_id=org_id,
                actor_user_id=auth.user_id,
                actor_subject=auth.subject,
                payload=payload,
            )


@router.get(
    "/orgs/{org_id}/audit-logs",
    response_model=AdminAuditLogListResponseSchema,
    summary="List tenant-isolated audit events for this organization",
)
async def list_organization_audit_logs(
    org_id: str,
    settings: SettingsDep,
    auth: SaaSUserDep,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> AdminAuditLogListResponseSchema:
    session_factory = _require_db(settings)
    async with session_factory() as session:
        await SaasService.require_org_access(
            session,
            organization_id=org_id,
            user_id=auth.user_id,
            is_platform_admin=auth.is_platform_admin,
            permission="audit:read",
        )
        repo = SaasRepository(session)
        rows, total = await repo.list_org_audit_logs(
            org_id, limit=limit, offset=offset
        )
        return AdminAuditLogListResponseSchema(
            database_connected=True,
            total=total,
            limit=limit,
            offset=offset,
            items=[
                AdminAuditLogItemSchema(
                    id=r.id,
                    action=r.action,
                    target_type=r.target_type,
                    target_id=r.target_id,
                    actor_subject=r.actor_subject,
                    actor_key_id=r.actor_key_id,
                    request_id=r.request_id,
                    detail=r.detail,
                    created_at=r.created_at,
                )
                for r in rows
            ],
        )


# ----------------------------------------------------------------------
# Phase 15: Developer Onboarding & Platform-Admin Email Observability
# ----------------------------------------------------------------------


@router.get(
    "/onboarding/status",
    response_model=OnboardingStatusResponse,
    summary="Derive real persisted developer onboarding progress for the caller",
)
async def get_onboarding_status(
    settings: SettingsDep,
    auth: SaaSUserDep,
) -> OnboardingStatusResponse:
    session_factory = _require_db(settings)
    async with session_factory() as session:
        return await EmailWorkflowService.get_onboarding_status(
            session,
            settings=settings,
            user_id=str(auth.user_id),
            active_organization_id=auth.organization_id,
        )


@router.post(
    "/onboarding/complete-step",
    response_model=OnboardingStatusResponse,
    summary="Complete verified developer onboarding step after prerequisite checks",
)
async def complete_onboarding_step(
    payload: OnboardingCompleteStepRequest,
    settings: SettingsDep,
    auth: SaaSUserDep,
) -> OnboardingStatusResponse:
    session_factory = _require_db(settings)
    async with session_factory() as session:
        async with session.begin():
            return await EmailWorkflowService.complete_onboarding_step(
                session,
                settings=settings,
                user_id=str(auth.user_id),
                active_organization_id=auth.organization_id,
                payload=payload,
            )


@router.get(
    "/admin/email/status",
    response_model=AdminEmailStatusResponseSchema,
    summary="Inspect transactional email config, worker health, and outbox queue metrics (platform admins only)",
    responses={401: {"model": GatewayErrorResponseSchema}, 403: {"model": GatewayErrorResponseSchema}},
)
async def admin_email_status(
    request: Request,
    settings: SettingsDep,
    _platform_admin: PlatformAdminDep,
) -> AdminEmailStatusResponseSchema:
    session_factory = _require_db(settings)
    worker = getattr(request.app.state, "email_worker", None)
    async with session_factory() as session:
        return await EmailWorkflowService.get_admin_email_status(
            session, settings=settings, worker=worker
        )


@router.get(
    "/admin/email/outbox",
    response_model=AdminEmailOutboxListResponseSchema,
    summary="List paginated email outbox entries without exposing tokens or bodies (platform admins only)",
    responses={401: {"model": GatewayErrorResponseSchema}, 403: {"model": GatewayErrorResponseSchema}},
)
async def admin_email_outbox(
    settings: SettingsDep,
    _platform_admin: PlatformAdminDep,
    status_filter: Annotated[str | None, Query(alias="status")] = None,
    email_type: Annotated[str | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> AdminEmailOutboxListResponseSchema:
    session_factory = _require_db(settings)
    async with session_factory() as session:
        return await EmailWorkflowService.list_admin_outbox(
            session,
            status_filter=status_filter,
            email_type=email_type,
            limit=limit,
            offset=offset,
        )


@router.get(
    "/admin/email/delivery-attempts",
    response_model=AdminEmailAttemptListResponseSchema,
    summary="List email delivery attempt telemetry (platform admins only)",
    responses={401: {"model": GatewayErrorResponseSchema}, 403: {"model": GatewayErrorResponseSchema}},
)
async def admin_email_attempts(
    settings: SettingsDep,
    _platform_admin: PlatformAdminDep,
    outbox_id: Annotated[str | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> AdminEmailAttemptListResponseSchema:
    session_factory = _require_db(settings)
    async with session_factory() as session:
        return await EmailWorkflowService.list_admin_delivery_attempts(
            session, outbox_id=outbox_id, limit=limit, offset=offset
        )


@router.post(
    "/admin/email/retry/{message_id}",
    response_model=AdminEmailRetryResponseSchema,
    summary="Re-queue a failed or dead-letter email outbox entry (platform admins only)",
    responses={401: {"model": GatewayErrorResponseSchema}, 403: {"model": GatewayErrorResponseSchema}},
)
async def admin_retry_email(
    message_id: str,
    settings: SettingsDep,
    platform_admin: PlatformAdminDep,
) -> AdminEmailRetryResponseSchema:
    session_factory = _require_db(settings)
    async with session_factory() as session:
        async with session.begin():
            return await EmailWorkflowService.retry_admin_outbox_message(
                session,
                message_id=message_id,
                actor_subject=platform_admin.subject,
                actor_user_id=platform_admin.user_id,
            )
