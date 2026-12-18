"""Authenticated administrative CRUD endpoints for intelligent routing & fallback policies."""

from fastapi import APIRouter, status
from sqlalchemy import desc, select

from app.api.dependencies.auth import AdminAuthContextDep
from app.api.dependencies.common import SettingsDep
from app.core.exceptions import (
    BudgetRestrictionError,
    DependencyUnavailableError,
    GatewayException,
)
from app.core.logging import request_id_ctx
from app.db.session import get_session_factory
from app.models.audit import AdminAuditLog
from app.repositories.registry_repository import RegistryRepository
from app.repositories.routing_policy_repository import RoutingPolicyRepository
from app.schemas.errors import GatewayErrorResponseSchema
from app.schemas.routing import (
    RoutingDiagnosticsResponseSchema,
    RoutingPolicyDeleteResponseSchema,
    RoutingPolicyItemSchema,
    RoutingPolicyListResponseSchema,
    RoutingPolicyWriteSchema,
    RoutingSimulateRequestSchema,
    RoutingSimulateResponseSchema,
)

router = APIRouter(prefix="/admin", tags=["Routing Policies"])


def _to_policy_item(rec) -> RoutingPolicyItemSchema:  # type: ignore[no-untyped-def]
    return RoutingPolicyItemSchema(
        id=rec.id,
        name=rec.name,
        model_pattern=rec.model_pattern,
        strategy=rec.strategy,
        provider_priority=list(rec.provider_priority or []),
        fallback_models=list(rec.fallback_models or []),
        is_active=rec.is_active,
        created_by=rec.created_by,
        created_at=rec.created_at,
        updated_at=rec.updated_at,
    )


async def _enforce_zero_paid_policy_on_priority(
    session,  # type: ignore[no-untyped-def]
    provider_priority: list[str],
    settings: SettingsDep,
) -> None:
    """Reject any paid, billing-required, or blocked provider in routing policies."""
    if not settings.zero_paid_api_policy:
        return
    if "huggingface" in provider_priority:
        raise BudgetRestrictionError(
            "Hugging Face cannot be added to routing policies under Zero-Paid-API Policy."
        )
    if "gemini" in provider_priority and not settings.gemini_enabled:
        raise BudgetRestrictionError(
            "Google Gemini is disabled by policy and cannot be enabled in routing policies."
        )
    reg_repo = RegistryRepository(session)
    registered = {p.slug: p for p in await reg_repo.list_providers()}
    for slug in provider_priority:
        rec = registered.get(slug)
        if rec is not None and (rec.requires_billing or not rec.free_tier_eligible):
            raise BudgetRestrictionError(
                f"Provider '{slug}' requires billing and is blocked by Zero-Paid-API Policy."
            )


@router.get(
    "/routing-policies",
    response_model=RoutingPolicyListResponseSchema,
    summary="List persisted routing policies",
    responses={
        401: {"model": GatewayErrorResponseSchema},
        403: {"model": GatewayErrorResponseSchema},
    },
)
async def list_routing_policies(
    settings: SettingsDep,
    admin_auth: AdminAuthContextDep,
) -> RoutingPolicyListResponseSchema:
    session_factory = get_session_factory()
    if session_factory is None or not settings.database_url:
        return RoutingPolicyListResponseSchema(
            database_connected=False,
            default_fallback_model=settings.default_fallback_model,
            items=[],
        )

    if admin_auth.auth_mode == "saas_user_session" and admin_auth.organization_id is None:
        return RoutingPolicyListResponseSchema(
            database_connected=True,
            default_fallback_model=settings.default_fallback_model,
            items=[],
        )

    async with session_factory() as session:
        repo = RoutingPolicyRepository(session)
        rows = await repo.list_policies(organization_id=admin_auth.organization_id)
    return RoutingPolicyListResponseSchema(
        database_connected=True,
        default_fallback_model=settings.default_fallback_model,
        items=[_to_policy_item(r) for r in rows],
    )


@router.post(
    "/routing-policies",
    response_model=RoutingPolicyItemSchema,
    status_code=status.HTTP_201_CREATED,
    summary="Create a zero-cost-compliant routing and fallback policy",
    responses={
        401: {"model": GatewayErrorResponseSchema},
        403: {"model": GatewayErrorResponseSchema},
        409: {"model": GatewayErrorResponseSchema},
        503: {"model": GatewayErrorResponseSchema},
    },
)
async def create_routing_policy(
    payload: RoutingPolicyWriteSchema,
    settings: SettingsDep,
    admin_auth: AdminAuthContextDep,
) -> RoutingPolicyItemSchema:
    session_factory = get_session_factory()
    if session_factory is None or not settings.database_url:
        raise DependencyUnavailableError(
            "PostgreSQL is required for routing policy persistence."
        )

    async with session_factory() as session:
        async with session.begin():
            await _enforce_zero_paid_policy_on_priority(
                session, payload.provider_priority, settings
            )
            repo = RoutingPolicyRepository(session)
            if (
                await repo.get_by_name(
                    payload.name.strip(), organization_id=admin_auth.organization_id
                )
                is not None
            ):
                raise GatewayException(
                    message=f"Routing policy named '{payload.name.strip()}' already exists.",
                    status_code=status.HTTP_409_CONFLICT,
                    error_code="duplicate_routing_policy",
                )
            rec = await repo.create_policy(
                name=payload.name.strip(),
                model_pattern=payload.model_pattern,
                strategy=payload.strategy,
                provider_priority=payload.provider_priority,
                fallback_models=payload.fallback_models,
                is_active=payload.is_active,
                created_by=(admin_auth.api_key_id or admin_auth.subject)[:64],
                organization_id=admin_auth.organization_id,
            )
            session.add(
                AdminAuditLog(
                    organization_id=admin_auth.organization_id,
                    action="create_routing_policy",
                    target_type="routing_policy",
                    target_id=rec.id,
                    actor_subject=admin_auth.subject[:64],
                    actor_user_id=admin_auth.user_id,
                    actor_key_id=admin_auth.api_key_id,
                    request_id=request_id_ctx.get(),
                    detail=f"Policy '{rec.name}' for '{rec.model_pattern}' priority={rec.provider_priority}",
                )
            )
    return _to_policy_item(rec)


@router.put(
    "/routing-policies/{policy_id}",
    response_model=RoutingPolicyItemSchema,
    summary="Update an existing routing policy",
    responses={
        401: {"model": GatewayErrorResponseSchema},
        403: {"model": GatewayErrorResponseSchema},
        404: {"model": GatewayErrorResponseSchema},
        503: {"model": GatewayErrorResponseSchema},
    },
)
async def update_routing_policy(
    policy_id: str,
    payload: RoutingPolicyWriteSchema,
    settings: SettingsDep,
    admin_auth: AdminAuthContextDep,
) -> RoutingPolicyItemSchema:
    session_factory = get_session_factory()
    if session_factory is None or not settings.database_url:
        raise DependencyUnavailableError(
            "PostgreSQL is required for routing policy updates."
        )

    async with session_factory() as session:
        async with session.begin():
            await _enforce_zero_paid_policy_on_priority(
                session, payload.provider_priority, settings
            )
            repo = RoutingPolicyRepository(session)
            rec = await repo.get_by_id(
                policy_id, organization_id=admin_auth.organization_id
            )
            if rec is None:
                raise GatewayException(
                    message=f"Routing policy '{policy_id}' was not found.",
                    status_code=status.HTTP_404_NOT_FOUND,
                    error_code="routing_policy_not_found",
                )
            rec.name = payload.name.strip()
            rec.model_pattern = payload.model_pattern
            rec.strategy = payload.strategy
            rec.provider_priority = payload.provider_priority
            rec.fallback_models = payload.fallback_models
            rec.is_active = payload.is_active
            await session.flush()
            session.add(
                AdminAuditLog(
                    organization_id=admin_auth.organization_id,
                    action="update_routing_policy",
                    target_type="routing_policy",
                    target_id=rec.id,
                    actor_subject=admin_auth.subject[:64],
                    actor_user_id=admin_auth.user_id,
                    actor_key_id=admin_auth.api_key_id,
                    request_id=request_id_ctx.get(),
                    detail=f"Updated policy '{rec.name}' active={rec.is_active}",
                )
            )
    return _to_policy_item(rec)


@router.delete(
    "/routing-policies/{policy_id}",
    response_model=RoutingPolicyDeleteResponseSchema,
    summary="Delete a persisted routing policy",
    responses={
        401: {"model": GatewayErrorResponseSchema},
        403: {"model": GatewayErrorResponseSchema},
        404: {"model": GatewayErrorResponseSchema},
        503: {"model": GatewayErrorResponseSchema},
    },
)
async def delete_routing_policy(
    policy_id: str,
    settings: SettingsDep,
    admin_auth: AdminAuthContextDep,
) -> RoutingPolicyDeleteResponseSchema:
    session_factory = get_session_factory()
    if session_factory is None or not settings.database_url:
        raise DependencyUnavailableError(
            "PostgreSQL is required for routing policy deletion."
        )

    async with session_factory() as session:
        async with session.begin():
            repo = RoutingPolicyRepository(session)
            deleted = await repo.delete_policy(
                policy_id, organization_id=admin_auth.organization_id
            )
            if deleted is None:
                raise GatewayException(
                    message=f"Routing policy '{policy_id}' was not found.",
                    status_code=status.HTTP_404_NOT_FOUND,
                    error_code="routing_policy_not_found",
                )
            session.add(
                AdminAuditLog(
                    organization_id=admin_auth.organization_id,
                    action="delete_routing_policy",
                    target_type="routing_policy",
                    target_id=policy_id,
                    actor_subject=admin_auth.subject[:64],
                    actor_user_id=admin_auth.user_id,
                    actor_key_id=admin_auth.api_key_id,
                    request_id=request_id_ctx.get(),
                    detail=f"Deleted policy '{deleted.name}'",
                )
            )
    return RoutingPolicyDeleteResponseSchema(
        deleted=True,
        audit_persisted=True,
        id=policy_id,
    )


@router.post(
    "/routing-policies/simulate",
    response_model=RoutingSimulateResponseSchema,
    summary="Safely evaluate routing policy selection and fallback chain without calling providers",
)
async def simulate_routing_policy(
    payload: RoutingSimulateRequestSchema,
    settings: SettingsDep,
    admin_auth: AdminAuthContextDep,
) -> RoutingSimulateResponseSchema:
    session_factory = get_session_factory()
    policies = []
    registered = {}
    if session_factory is not None and settings.database_url:
        async with session_factory() as session:
            repo = RoutingPolicyRepository(session)
            policies = await repo.list_policies(organization_id=admin_auth.organization_id)
            reg_repo = RegistryRepository(session)
            registered = {p.slug: p for p in await reg_repo.list_providers()}

    # Deterministic policy matching: explicit policy_id > exact active match > wildcard active match > env fallback
    matched = None
    reason = "No active custom policy matched; using environment fallback configuration."
    if payload.policy_id:
        for p in policies:
            if p.id == payload.policy_id:
                matched = p
                reason = f"Explicitly selected policy '{p.name}' ({p.model_pattern})."
                break
    if matched is None:
        exact = [p for p in policies if p.is_active and p.model_pattern == payload.model]
        if exact:
            matched = exact[0]
            reason = f"Exact active model_pattern match on '{matched.name}'."
        else:
            wild = [p for p in policies if p.is_active and p.model_pattern == "*"]
            if wild:
                matched = wild[0]
                reason = f"Wildcard (*) active policy match on '{matched.name}'."

    strategy = matched.strategy if matched else "priority"
    priority_list = list(matched.provider_priority or []) if matched else ["groq", "ollama"]
    fallback_models = list(matched.fallback_models or []) if matched else (
        [settings.default_fallback_model] if settings.default_fallback_model else []
    )
    if strategy == "zero_cost_local" and "ollama" in priority_list:
        priority_list = ["ollama"] + [p for p in priority_list if p != "ollama"]

    unavailable = {s.strip().lower() for s in payload.simulate_unavailable_providers}
    provider_checks = []
    eligible_providers = []
    for slug in priority_list:
        rec = registered.get(slug)
        if slug in unavailable:
            provider_checks.append(
                {
                    "provider": slug,
                    "eligible": False,
                    "simulated_unavailable": True,
                    "reason": "Simulated unavailable by operator.",
                }
            )
            continue
        if settings.zero_paid_api_policy and slug == "huggingface":
            provider_checks.append(
                {
                    "provider": slug,
                    "eligible": False,
                    "simulated_unavailable": False,
                    "reason": "Blocked by Zero-Paid-API Policy.",
                }
            )
            continue
        if rec is not None and settings.zero_paid_api_policy and (rec.requires_billing or not rec.free_tier_eligible):
            provider_checks.append(
                {
                    "provider": slug,
                    "eligible": False,
                    "simulated_unavailable": False,
                    "reason": "Requires billing; blocked by Zero-Paid-API Policy.",
                }
            )
            continue
        eligible_providers.append(slug)
        provider_checks.append(
            {
                "provider": slug,
                "eligible": True,
                "simulated_unavailable": False,
                "reason": "Eligible under zero-paid policy.",
            }
        )

    primary_provider = eligible_providers[0] if eligible_providers else None
    fallback_chain = []
    for idx, fb_model in enumerate(fallback_models):
        fb_provider = eligible_providers[min(idx + 1, len(eligible_providers) - 1)] if eligible_providers else "ollama"
        fallback_chain.append(
            {
                "step": idx + 1,
                "provider": fb_provider,
                "model": fb_model,
                "trigger": "Primary provider failure / timeout / rate limit",
            }
        )

    final_route = (
        {
            "provider": primary_provider,
            "model": payload.model,
            "status": "route_selected",
        }
        if primary_provider
        else {
            "provider": None,
            "model": settings.default_fallback_model,
            "status": "all_eligible_providers_unavailable",
        }
    )

    return RoutingSimulateResponseSchema(
        requested_model=payload.model,
        matching_policy_id=matched.id if matched else None,
        matching_policy_name=matched.name if matched else None,
        policy_selection_reason=reason,
        selected_strategy=strategy,
        primary_provider=primary_provider,
        provider_checks=provider_checks,
        fallback_chain=fallback_chain,
        final_route=final_route,
        environment_fallback_active=matched is None,
        default_fallback_model=settings.default_fallback_model,
        zero_paid_enforced=settings.zero_paid_api_policy,
    )


@router.get(
    "/routing-policies/diagnostics",
    response_model=RoutingDiagnosticsResponseSchema,
    summary="List real routing policy audit events and recent routing decisions",
)
async def get_routing_diagnostics(
    settings: SettingsDep,
    admin_auth: AdminAuthContextDep,
) -> RoutingDiagnosticsResponseSchema:
    session_factory = get_session_factory()
    if session_factory is None or not settings.database_url:
        return RoutingDiagnosticsResponseSchema(
            database_connected=False,
            audit_events=[],
            recent_decisions=[],
        )

    async with session_factory() as session:
        stmt = (
            select(AdminAuditLog)
            .where(AdminAuditLog.target_type == "routing_policy")
            .order_by(desc(AdminAuditLog.created_at))
            .limit(25)
        )
        if admin_auth.organization_id is not None:
            stmt = stmt.where(AdminAuditLog.organization_id == admin_auth.organization_id)
        rows = (await session.execute(stmt)).scalars().all()

    audit_events = [
        {
            "id": str(r.id),
            "action": r.action,
            "target_id": r.target_id,
            "actor": r.actor_subject,
            "detail": r.detail,
            "created_at": r.created_at.isoformat() if r.created_at else None,
        }
        for r in rows
    ]
    return RoutingDiagnosticsResponseSchema(
        database_connected=True,
        audit_events=audit_events,
        recent_decisions=[],
    )
