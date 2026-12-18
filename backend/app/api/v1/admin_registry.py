"""Database-driven administrative registry and discovery endpoints."""

from typing import Annotated

from fastapi import APIRouter, Query, Request, status

from app.api.dependencies.auth import PlatformOrDevAdminDep
from app.api.dependencies.common import SettingsDep
from app.core.exceptions import GatewayException
from app.core.logging import request_id_ctx
from app.db.session import get_session_factory
from app.models.audit import AdminAuditLog
from app.repositories.registry_repository import RegistryRepository
from app.schemas.errors import GatewayErrorResponseSchema
from app.schemas.registry import (
    DiscoveryRefreshResponse,
    DiscoveryRunItemSchema,
    DiscoveryStatusResponse,
    ModelRegistryItemSchema,
    ProviderDiscoveryOutcomeSchema,
    ProviderRegistryItemSchema,
    QuotaGuardrailItemSchema,
    RegistryListResponse,
)
from app.services.discovery_worker import DiscoveryWorker

router = APIRouter(prefix="/admin", tags=["Registry & Discovery"])


def _get_worker(request: Request, settings: SettingsDep) -> DiscoveryWorker:
    worker = getattr(request.app.state, "discovery_worker", None)
    if worker is None:
        worker = DiscoveryWorker(settings=settings)
        request.app.state.discovery_worker = worker
    return worker


@router.get(
    "/providers",
    response_model=RegistryListResponse[ProviderRegistryItemSchema],
    summary="List database-registered providers",
    responses={401: {"model": GatewayErrorResponseSchema}},
)
async def list_registered_providers(
    settings: SettingsDep,
    _auth: PlatformOrDevAdminDep,
) -> RegistryListResponse[ProviderRegistryItemSchema]:
    """Return persisted providers from PostgreSQL without exposing credentials."""
    session_factory = get_session_factory()
    if session_factory is None or not settings.database_url:
        return RegistryListResponse(
            database_connected=False,
            data_source="unavailable",
            detail="PostgreSQL is not configured. Configure DATABASE_URL and run Alembic migrations.",
            total=0,
            items=[],
        )

    try:
        async with session_factory() as session:
            repo = RegistryRepository(session)
            records = await repo.list_providers()
    except Exception as exc:
        return RegistryListResponse(
            database_connected=False,
            data_source="unavailable",
            detail=f"Database query unavailable ({type(exc).__name__}).",
            total=0,
            items=[],
        )

    return RegistryListResponse(
        database_connected=True,
        data_source="persisted",
        total=len(records),
        items=[
            ProviderRegistryItemSchema(
                id=r.id,
                slug=r.slug,
                display_name=r.display_name,
                provider_type=r.provider_type,
                adapter_type=r.adapter_type,
                protocol=r.protocol,
                base_url=r.base_url,
                auth_required=r.auth_required,
                credential_env_var=r.credential_env_var,
                free_tier_eligible=r.free_tier_eligible,
                requires_billing=r.requires_billing,
                verified_quota_info=r.verified_quota_info,
                rpm_limit=r.rpm_limit,
                tpm_limit=r.tpm_limit,
                daily_request_limit=r.daily_request_limit,
                status=r.status,
                is_enabled=r.is_enabled,
                adapter_validated=r.adapter_validated,
                discovery_source_type=r.discovery_source_type,
                last_health_check_at=r.last_health_check_at,
                last_discovery_at=r.last_discovery_at,
                last_successful_sync_at=r.last_successful_sync_at,
                last_error=r.last_error,
            )
            for r in records
        ],
    )


@router.get(
    "/models",
    response_model=RegistryListResponse[ModelRegistryItemSchema],
    summary="List dynamically registered models",
    responses={401: {"model": GatewayErrorResponseSchema}},
)
async def list_registered_models(
    settings: SettingsDep,
    _auth: PlatformOrDevAdminDep,
    provider: Annotated[str | None, Query(max_length=64)] = None,
    verification_status: Annotated[str | None, Query(alias="status", max_length=32)] = None,
    include_deprecated: Annotated[bool, Query()] = True,
) -> RegistryListResponse[ModelRegistryItemSchema]:
    """Return persisted models from the dynamic model registry."""
    session_factory = get_session_factory()
    if session_factory is None or not settings.database_url:
        return RegistryListResponse(
            database_connected=False,
            data_source="unavailable",
            detail="PostgreSQL is not configured. Model registry requires database connectivity.",
            total=0,
            items=[],
        )

    try:
        async with session_factory() as session:
            repo = RegistryRepository(session)
            rows = await repo.list_models(
                provider_slug=provider,
                verification_status=verification_status,
                include_deprecated=include_deprecated,
            )
    except Exception as exc:
        return RegistryListResponse(
            database_connected=False,
            data_source="unavailable",
            detail=f"Database query unavailable ({type(exc).__name__}).",
            total=0,
            items=[],
        )

    return RegistryListResponse(
        database_connected=True,
        data_source="persisted",
        total=len(rows),
        items=[
            ModelRegistryItemSchema(
                id=model.id,
                provider_slug=provider_slug,
                model_id=model.model_id,
                display_name=model.display_name,
                capabilities=model.capabilities,
                context_window=model.context_window,
                max_output_tokens=model.max_output_tokens,
                is_available=model.is_available,
                is_deprecated=model.is_deprecated,
                verification_status=model.verification_status,
                source=model.source,
                supports_streaming=model.supports_streaming,
                supports_tools=model.supports_tools,
                input_modalities=model.input_modalities,
                output_modalities=model.output_modalities,
                last_verified_at=model.last_verified_at,
            )
            for model, provider_slug in rows
        ],
    )


async def _query_discovery_history(
    *,
    settings: SettingsDep,
    provider: str | None,
    run_status: str | None,
    limit: int,
    offset: int,
) -> RegistryListResponse[DiscoveryRunItemSchema]:
    session_factory = get_session_factory()
    if session_factory is None or not settings.database_url:
        return RegistryListResponse(
            database_connected=False,
            data_source="unavailable",
            detail="PostgreSQL is not configured. Discovery history is unavailable.",
            total=0,
            limit=limit,
            offset=offset,
            items=[],
        )

    try:
        async with session_factory() as session:
            repo = RegistryRepository(session)
            runs, total = await repo.list_discovery_runs(
                limit=limit,
                offset=offset,
                provider_slug=provider,
                status=run_status,
            )
    except Exception as exc:
        return RegistryListResponse(
            database_connected=False,
            data_source="unavailable",
            detail=f"Database query unavailable ({type(exc).__name__}).",
            total=0,
            limit=limit,
            offset=offset,
            items=[],
        )

    return RegistryListResponse(
        database_connected=True,
        data_source="persisted",
        total=total,
        limit=limit,
        offset=offset,
        items=[
            DiscoveryRunItemSchema(
                id=r.id,
                provider_slug=r.provider_slug,
                trigger_type=r.trigger_type,
                status=r.status,
                models_added=r.models_added,
                models_updated=r.models_updated,
                models_removed=r.models_removed,
                models_deprecated=r.models_deprecated,
                error_message=r.error_message,
                started_at=r.started_at,
                completed_at=r.completed_at,
            )
            for r in runs
        ],
    )


@router.get(
    "/discovery/history",
    response_model=RegistryListResponse[DiscoveryRunItemSchema],
    summary="List paginated provider discovery history runs",
    responses={401: {"model": GatewayErrorResponseSchema}},
)
async def list_discovery_history_v2(
    settings: SettingsDep,
    _auth: PlatformOrDevAdminDep,
    provider: Annotated[str | None, Query(max_length=64)] = None,
    run_status: Annotated[str | None, Query(alias="status", max_length=24)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> RegistryListResponse[DiscoveryRunItemSchema]:
    """Return paginated provider discovery execution history."""
    return await _query_discovery_history(
        settings=settings,
        provider=provider,
        run_status=run_status,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/discovery-history",
    response_model=RegistryListResponse[DiscoveryRunItemSchema],
    summary="List provider discovery history runs (legacy path)",
    include_in_schema=False,
)
async def list_discovery_history(
    settings: SettingsDep,
    _auth: PlatformOrDevAdminDep,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> RegistryListResponse[DiscoveryRunItemSchema]:
    """Legacy alias for /admin/discovery/history."""
    return await _query_discovery_history(
        settings=settings,
        provider=None,
        run_status=None,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/discovery/status",
    response_model=DiscoveryStatusResponse,
    summary="Inspect periodic discovery worker schedule and lock status",
    responses={401: {"model": GatewayErrorResponseSchema}},
)
async def get_discovery_status(
    request: Request,
    settings: SettingsDep,
    _auth: PlatformOrDevAdminDep,
) -> DiscoveryStatusResponse:
    """Return discovery worker state, schedule timestamps, and lock status."""
    worker = _get_worker(request, settings)
    st = worker.get_status()
    return DiscoveryStatusResponse(
        enabled=bool(st["enabled"]),
        running=bool(st["running"]),
        in_progress=bool(st["in_progress"]),
        interval_minutes=int(st["interval_minutes"]),  # type: ignore[arg-type]
        last_run_at=st["last_run_at"],  # type: ignore[arg-type]
        next_scheduled_run_at=st["next_scheduled_run_at"],  # type: ignore[arg-type]
        redis_lock_available=bool(st["redis_lock_available"]),
        database_connected=get_session_factory() is not None and bool(settings.database_url),
    )


@router.get(
    "/quotas",
    response_model=RegistryListResponse[QuotaGuardrailItemSchema],
    summary="List quota and zero-paid-budget guardrails",
    responses={401: {"model": GatewayErrorResponseSchema}},
)
async def list_quota_guardrails(
    settings: SettingsDep,
    _auth: PlatformOrDevAdminDep,
) -> RegistryListResponse[QuotaGuardrailItemSchema]:
    """Return persisted quota consumption and budget enforcement states."""
    session_factory = get_session_factory()
    if session_factory is None or not settings.database_url:
        return RegistryListResponse(
            database_connected=False,
            data_source="unavailable",
            detail="PostgreSQL is not configured. Quota state persistence is unavailable.",
            total=0,
            items=[],
        )

    try:
        async with session_factory() as session:
            repo = RegistryRepository(session)
            rows = await repo.list_quota_states()
    except Exception as exc:
        return RegistryListResponse(
            database_connected=False,
            data_source="unavailable",
            detail=f"Database query unavailable ({type(exc).__name__}).",
            total=0,
            items=[],
        )

    return RegistryListResponse(
        database_connected=True,
        data_source="persisted",
        total=len(rows),
        items=[
            QuotaGuardrailItemSchema(
                provider_slug=provider.slug,
                provider_name=provider.display_name,
                free_tier_eligible=provider.free_tier_eligible,
                requires_billing=provider.requires_billing,
                monthly_budget_usd=quota.monthly_budget_usd,
                estimated_monthly_spend_usd=quota.estimated_monthly_spend_usd,
                requests_today=quota.requests_today,
                prompt_tokens_total=quota.prompt_tokens_total,
                completion_tokens_total=quota.completion_tokens_total,
                daily_request_limit=provider.daily_request_limit,
                rpm_limit=provider.rpm_limit,
                tpm_limit=provider.tpm_limit,
                free_quota_exhausted=quota.free_quota_exhausted,
                updated_at=quota.updated_at,
            )
            for quota, provider in rows
        ],
    )


@router.post(
    "/discovery/refresh",
    response_model=DiscoveryRefreshResponse,
    summary="Trigger manual provider model discovery cycle",
    responses={
        401: {"model": GatewayErrorResponseSchema},
        403: {"model": GatewayErrorResponseSchema},
        409: {"model": GatewayErrorResponseSchema},
    },
)
async def trigger_manual_discovery(
    request: Request,
    settings: SettingsDep,
    admin_auth: PlatformOrDevAdminDep,
) -> DiscoveryRefreshResponse:
    """Run non-destructive provider model discovery across enabled free/local providers."""
    worker = _get_worker(request, settings)
    report = await worker.run_once(trigger_type="manual")

    if report.status in {"already_running", "lock_held"}:
        raise GatewayException(
            message=report.detail or "Discovery run already in progress.",
            status_code=status.HTTP_409_CONFLICT,
            error_code="discovery_in_progress",
        )

    audit_persisted = False
    session_factory = get_session_factory()
    if report.database_connected and session_factory is not None:
        try:
            async with session_factory() as session:
                async with session.begin():
                    session.add(
                        AdminAuditLog(
                            action="manual_discovery_refresh",
                            target_type="discovery_worker",
                            target_id="all_enabled_providers",
                            actor_subject=admin_auth.subject,
                            actor_key_id=admin_auth.api_key_id,
                            request_id=request_id_ctx.get(),
                            detail=report.detail,
                        )
                    )
                    audit_persisted = True
        except Exception:
            audit_persisted = False

    return DiscoveryRefreshResponse(
        status=report.status,
        database_connected=report.database_connected,
        discovery_interval_minutes=settings.discovery_interval_minutes,
        audit_persisted=audit_persisted,
        detail=report.detail or "Discovery cycle completed.",
        results=[
            ProviderDiscoveryOutcomeSchema(
                provider_slug=r.provider_slug,
                status=r.status,
                models_added=r.models_added,
                models_updated=r.models_updated,
                models_deprecated=r.models_deprecated,
                error_message=r.error_message,
            )
            for r in report.results
        ],
    )
