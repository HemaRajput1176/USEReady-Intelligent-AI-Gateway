"""Authenticated administrative API key lifecycle and audit-log endpoints."""

from datetime import datetime, timedelta, timezone
from typing import Annotated

from fastapi import APIRouter, Query, status

from app.api.dependencies.auth import AdminAuthContextDep
from app.api.dependencies.common import SettingsDep
from app.core.exceptions import DependencyUnavailableError, GatewayException
from app.core.logging import request_id_ctx
from app.core.security import generate_virtual_api_key, hash_api_key
from app.db.session import get_session_factory
from app.models.audit import AdminAuditLog
from app.repositories.api_key_repository import ApiKeyRepository
from app.schemas.errors import GatewayErrorResponseSchema
from app.schemas.security import (
    AdminAuditLogItemSchema,
    AdminAuditLogListResponseSchema,
    ApiKeyCreateRequestSchema,
    ApiKeyCreateResponseSchema,
    ApiKeyListResponseSchema,
    ApiKeyRevokeResponseSchema,
    ApiKeySummarySchema,
)

router = APIRouter(prefix="/admin", tags=["Security & API Keys"])


def _to_key_summary(rec) -> ApiKeySummarySchema:  # type: ignore[no-untyped-def]
    return ApiKeySummarySchema(
        key_id=rec.key_id,
        name=rec.name,
        key_prefix=rec.key_prefix,
        role=rec.role,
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


@router.post(
    "/api-keys",
    response_model=ApiKeyCreateResponseSchema,
    status_code=status.HTTP_201_CREATED,
    summary="Issue a new hashed virtual API key (plaintext shown once)",
    responses={
        401: {"model": GatewayErrorResponseSchema},
        403: {"model": GatewayErrorResponseSchema},
        503: {"model": GatewayErrorResponseSchema},
    },
)
async def create_virtual_api_key(
    payload: ApiKeyCreateRequestSchema,
    settings: SettingsDep,
    admin_auth: AdminAuthContextDep,
) -> ApiKeyCreateResponseSchema:
    session_factory = get_session_factory()
    if session_factory is None or not settings.database_url:
        raise DependencyUnavailableError(
            "PostgreSQL is required for virtual API key persistence."
        )

    raw_key, masked_prefix = generate_virtual_api_key()
    key_digest = hash_api_key(raw_key, pepper=settings.gateway_api_key_pepper)
    expires_at = (
        datetime.now(timezone.utc) + timedelta(days=payload.expires_in_days)
        if payload.expires_in_days is not None
        else None
    )

    async with session_factory() as session:
        async with session.begin():
            repo = ApiKeyRepository(session)
            rec = await repo.create_key(
                name=payload.name.strip(),
                key_hash=key_digest,
                key_prefix=masked_prefix,
                role=payload.role,
                created_by=(admin_auth.api_key_id or admin_auth.subject)[:64],
                created_by_user_id=admin_auth.user_id,
                rpm_limit=payload.rpm_limit,
                tpm_limit=payload.tpm_limit,
                expires_at=expires_at,
                organization_id=admin_auth.organization_id,
            )
            session.add(
                AdminAuditLog(
                    organization_id=admin_auth.organization_id,
                    action="create_api_key",
                    target_type="api_key",
                    target_id=rec.key_id,
                    actor_subject=admin_auth.subject[:64],
                    actor_user_id=admin_auth.user_id,
                    actor_key_id=admin_auth.api_key_id,
                    request_id=request_id_ctx.get(),
                    detail=f"Issued {rec.role} key prefix={masked_prefix}",
                )
            )
    return ApiKeyCreateResponseSchema(api_key=raw_key, item=_to_key_summary(rec))


@router.get(
    "/api-keys",
    response_model=ApiKeyListResponseSchema,
    summary="List masked virtual API keys",
    responses={
        401: {"model": GatewayErrorResponseSchema},
        403: {"model": GatewayErrorResponseSchema},
    },
)
async def list_virtual_api_keys(
    settings: SettingsDep,
    admin_auth: AdminAuthContextDep,
    include_revoked: Annotated[bool, Query()] = True,
) -> ApiKeyListResponseSchema:
    session_factory = get_session_factory()
    if session_factory is None or not settings.database_url:
        return ApiKeyListResponseSchema(database_connected=False, total=0, items=[])

    if admin_auth.auth_mode == "saas_user_session" and admin_auth.organization_id is None:
        return ApiKeyListResponseSchema(database_connected=True, total=0, items=[])

    async with session_factory() as session:
        repo = ApiKeyRepository(session)
        rows = await repo.list_keys(
            include_revoked=include_revoked,
            organization_id=admin_auth.organization_id,
        )
    return ApiKeyListResponseSchema(
        database_connected=True,
        total=len(rows),
        items=[_to_key_summary(r) for r in rows],
    )


@router.post(
    "/api-keys/{key_id}/revoke",
    response_model=ApiKeyRevokeResponseSchema,
    summary="Revoke a virtual API key immediately and write an audit log",
    responses={
        401: {"model": GatewayErrorResponseSchema},
        403: {"model": GatewayErrorResponseSchema},
        404: {"model": GatewayErrorResponseSchema},
        503: {"model": GatewayErrorResponseSchema},
    },
)
async def revoke_virtual_api_key(
    key_id: str,
    settings: SettingsDep,
    admin_auth: AdminAuthContextDep,
) -> ApiKeyRevokeResponseSchema:
    session_factory = get_session_factory()
    if session_factory is None or not settings.database_url:
        raise DependencyUnavailableError(
            "PostgreSQL is required for virtual API key revocation."
        )

    async with session_factory() as session:
        async with session.begin():
            repo = ApiKeyRepository(session)
            rec = await repo.revoke_key(
                key_id=key_id,
                revoked_by=(admin_auth.api_key_id or admin_auth.subject)[:64],
                organization_id=admin_auth.organization_id,
            )
            if rec is None:
                raise GatewayException(
                    message=f"Virtual API key '{key_id}' was not found.",
                    status_code=status.HTTP_404_NOT_FOUND,
                    error_code="api_key_not_found",
                )
            session.add(
                AdminAuditLog(
                    organization_id=admin_auth.organization_id,
                    action="revoke_api_key",
                    target_type="api_key",
                    target_id=rec.key_id,
                    actor_subject=admin_auth.subject[:64],
                    actor_user_id=admin_auth.user_id,
                    actor_key_id=admin_auth.api_key_id,
                    request_id=request_id_ctx.get(),
                    detail=f"Revoked key prefix={rec.key_prefix}",
                )
            )
    return ApiKeyRevokeResponseSchema(
        revoked=True,
        audit_persisted=True,
        item=_to_key_summary(rec),
    )


@router.get(
    "/audit-logs",
    response_model=AdminAuditLogListResponseSchema,
    summary="Inspect administrative security audit logs",
    responses={
        401: {"model": GatewayErrorResponseSchema},
        403: {"model": GatewayErrorResponseSchema},
    },
)
async def list_admin_audit_logs(
    settings: SettingsDep,
    admin_auth: AdminAuthContextDep,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> AdminAuditLogListResponseSchema:
    session_factory = get_session_factory()
    if session_factory is None or not settings.database_url:
        return AdminAuditLogListResponseSchema(
            database_connected=False,
            total=0,
            limit=limit,
            offset=offset,
            items=[],
        )

    if admin_auth.auth_mode == "saas_user_session" and admin_auth.organization_id is None:
        return AdminAuditLogListResponseSchema(
            database_connected=True,
            total=0,
            limit=limit,
            offset=offset,
            items=[],
        )

    async with session_factory() as session:
        repo = ApiKeyRepository(session)
        rows, total = await repo.list_audit_logs(
            limit=limit,
            offset=offset,
            organization_id=admin_auth.organization_id,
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
