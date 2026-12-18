import uuid
"""Enterprise session administration, lifecycle cleanup, and audited account export routes."""

from datetime import datetime, timedelta, timezone
from typing import Annotated, Literal

from fastapi import APIRouter, Query
from pydantic import BaseModel
from sqlalchemy import and_, desc, delete, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies.auth import PlatformAdminDep, SaaSUserDep
from app.api.dependencies.common import SettingsDep
from app.core.exceptions import DependencyUnavailableError, GatewayException
from app.db.session import get_session_factory
from app.models.audit import AdminAuditLog
from app.models.saas import OrganizationMemberRecord, OrganizationRecord, UserRecord, UserSessionRecord
from app.services.saas_service import SaasService

router = APIRouter(tags=["SaaS Session Administration"])


def _require_db(settings: SettingsDep):  # type: ignore[no-untyped-def]
    session_factory = get_session_factory()
    if session_factory is None or not settings.database_url:
        raise DependencyUnavailableError("PostgreSQL is required for session administration.")
    return session_factory


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _session_status(row: UserSessionRecord, *, current_jti: str | None, now: datetime) -> str:
    if row.is_revoked:
        return "revoked"
    exp = row.expires_at if row.expires_at.tzinfo else row.expires_at.replace(tzinfo=timezone.utc)
    if exp <= now:
        return "expired"
    if current_jti and row.token_jti == current_jti:
        return "current"
    return "active"


class AdminSessionItem(BaseModel):
    id: str
    user_id: str
    user_email: str
    user_name: str
    organization_id: str | None = None
    organization_name: str | None = None
    status: str
    is_current: bool
    is_revoked: bool
    created_at: datetime
    expires_at: datetime


class AdminSessionListResponse(BaseModel):
    items: list[AdminSessionItem]
    total: int


class SessionCleanupResponse(BaseModel):
    deleted_count: int
    retention_days: int


def _status_filter_clause(status_filter: Literal["active", "expired", "revoked", "all"], now: datetime):
    if status_filter == "active":
        return and_(UserSessionRecord.is_revoked.is_(False), UserSessionRecord.expires_at > now)
    if status_filter == "expired":
        return and_(UserSessionRecord.is_revoked.is_(False), UserSessionRecord.expires_at <= now)
    if status_filter == "revoked":
        return UserSessionRecord.is_revoked.is_(True)
    return None


@router.get(
    "/saas/auth/export",
    summary="Export authenticated user's permitted account metadata (audited, zero secrets)",
)
async def export_saas_account_data(
    settings: SettingsDep,
    auth: SaaSUserDep,
) -> dict[str, object]:
    session_factory = _require_db(settings)
    async with session_factory() as session:
        async with session.begin():
            me = await SaasService.get_me(
                session,
                user_id=str(auth.user_id),
                active_organization_id=auth.organization_id,
            )
            session.add(
                AdminAuditLog(
                request_id=str(uuid.uuid4()),
                organization_id=auth.organization_id,
                    actor_subject=me.user.email,
                    actor_user_id=me.user.id,
                    action="saas.account.exported",
                    target_type="user",
                    target_id=me.user.id,
                    detail="User exported personal account metadata.",
                )
            )
            await session.flush()
            return {
                "exported_at": _utcnow().isoformat(),
                "user": me.user.model_dump(mode="json"),
                "active_organization": me.active_organization.model_dump(mode="json")
                if me.active_organization
                else None,
                "organizations": [o.model_dump(mode="json") for o in me.organizations],
            }


@router.get(
    "/saas/orgs/{org_id}/sessions",
    response_model=AdminSessionListResponse,
    summary="List sessions for members of the specified organization (org_owner/org_admin)",
)
async def list_org_member_sessions(
    org_id: str,
    settings: SettingsDep,
    auth: SaaSUserDep,
    status_filter: Annotated[Literal["active", "expired", "revoked", "all"], Query(alias="status")] = "active",
    search: Annotated[str | None, Query(max_length=120)] = None,
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> AdminSessionListResponse:
    session_factory = _require_db(settings)
    now = _utcnow()
    async with session_factory() as session:
        await SaasService.require_org_access(
            session,
            organization_id=org_id,
            user_id=auth.user_id,
            is_platform_admin=auth.is_platform_admin,
            permission="team:manage",
        )
        conds = [OrganizationMemberRecord.organization_id == org_id]
        sf = _status_filter_clause(status_filter, now)
        if sf is not None:
            conds.append(sf)
        if search and search.strip():
            term = f"%{search.strip().lower()}%"
            conds.append(
                or_(
                    func.lower(UserRecord.email).like(term),
                    func.lower(UserRecord.full_name).like(term),
                )
            )
        base_stmt = (
            select(UserSessionRecord, UserRecord)
            .join(UserRecord, UserRecord.id == UserSessionRecord.user_id)
            .join(OrganizationMemberRecord, OrganizationMemberRecord.user_id == UserRecord.id)
            .where(*conds)
        )
        total = int(
            (
                await session.execute(
                    select(func.count()).select_from(base_stmt.subquery())
                )
            ).scalar_one()
        )
        rows = (
            await session.execute(
                base_stmt.order_by(desc(UserSessionRecord.created_at)).offset(offset).limit(limit)
            )
        ).all()
        return AdminSessionListResponse(
            items=[
                AdminSessionItem(
                    id=sess.id,
                    user_id=usr.id,
                    user_email=usr.email,
                    user_name=usr.full_name,
                    organization_id=org_id,
                    status=_session_status(sess, current_jti=auth.session_jti, now=now),
                    is_current=(sess.token_jti == auth.session_jti),
                    is_revoked=sess.is_revoked,
                    created_at=sess.created_at,
                    expires_at=sess.expires_at,
                )
                for sess, usr in rows
            ],
            total=total,
        )


@router.delete(
    "/saas/orgs/{org_id}/sessions/{session_id}",
    summary="Revoke a specific session belonging to a member of this organization",
)
async def revoke_org_member_session(
    org_id: str,
    session_id: str,
    settings: SettingsDep,
    auth: SaaSUserDep,
) -> dict[str, bool]:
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
            row = (
                await session.execute(
                    select(UserSessionRecord, UserRecord)
                    .join(UserRecord, UserRecord.id == UserSessionRecord.user_id)
                    .join(OrganizationMemberRecord, OrganizationMemberRecord.user_id == UserRecord.id)
                    .where(
                        UserSessionRecord.id == session_id,
                        OrganizationMemberRecord.organization_id == org_id,
                    )
                )
            ).first()
            if row is None:
                raise GatewayException("Session not found in organization.", status_code=404, error_code="not_found")
            sess, usr = row
            sess.is_revoked = True
            session.add(
                AdminAuditLog(
                request_id=str(uuid.uuid4()),
                organization_id=org_id,
                    actor_subject=auth.subject,
                    actor_user_id=auth.user_id,
                    action="saas.admin.session.revoked",
                    target_type="user_session",
                    target_id=usr.id,
                    detail=f"Organization admin revoked session {sess.id} for {usr.email}.",
                )
            )
            await session.flush()
            return {"revoked": True}


@router.post(
    "/saas/orgs/{org_id}/users/{user_id}/sessions/revoke-all",
    summary="Revoke all active sessions for a member of this organization",
)
async def revoke_all_org_member_sessions(
    org_id: str,
    user_id: str,
    settings: SettingsDep,
    auth: SaaSUserDep,
) -> dict[str, int]:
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
            member = (
                await session.execute(
                    select(OrganizationMemberRecord).where(
                        OrganizationMemberRecord.organization_id == org_id,
                        OrganizationMemberRecord.user_id == user_id,
                    )
                )
            ).scalar_one_or_none()
            if member is None:
                raise GatewayException("User is not a member of this organization.", status_code=404, error_code="not_found")
            res = await session.execute(
                update(UserSessionRecord)
                .where(UserSessionRecord.user_id == user_id, UserSessionRecord.is_revoked.is_(False))
                .values(is_revoked=True)
                .execution_options(synchronize_session=False)
            )
            count = int(res.rowcount or 0)
            session.add(
                AdminAuditLog(
                request_id=str(uuid.uuid4()),
                organization_id=org_id,
                    actor_subject=auth.subject,
                    actor_user_id=auth.user_id,
                    action="saas.admin.user_sessions.revoked_all",
                    target_type="user",
                    target_id=user_id,
                    detail=f"Organization admin revoked {count} active session(s).",
                )
            )
            await session.flush()
            return {"revoked_count": count}


@router.get(
    "/saas/admin/sessions",
    response_model=AdminSessionListResponse,
    summary="Platform admin: list sessions across organizations",
)
async def platform_list_sessions(
    settings: SettingsDep,
    _admin: PlatformAdminDep,
    status_filter: Annotated[Literal["active", "expired", "revoked", "all"], Query(alias="status")] = "active",
    organization_id: Annotated[str | None, Query()] = None,
    search: Annotated[str | None, Query(max_length=120)] = None,
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> AdminSessionListResponse:
    session_factory = _require_db(settings)
    now = _utcnow()
    async with session_factory() as session:
        conds = []
        sf = _status_filter_clause(status_filter, now)
        if sf is not None:
            conds.append(sf)
        if organization_id:
            conds.append(OrganizationMemberRecord.organization_id == organization_id)
        if search and search.strip():
            term = f"%{search.strip().lower()}%"
            conds.append(
                or_(
                    func.lower(UserRecord.email).like(term),
                    func.lower(UserRecord.full_name).like(term),
                )
            )
        base_stmt = (
            select(UserSessionRecord, UserRecord)
            .join(UserRecord, UserRecord.id == UserSessionRecord.user_id)
            .outerjoin(OrganizationMemberRecord, OrganizationMemberRecord.user_id == UserRecord.id)
            .where(*conds)
            .distinct()
        )
        total = int(
            (await session.execute(select(func.count()).select_from(base_stmt.subquery()))).scalar_one()
        )
        rows = (
            await session.execute(
                base_stmt.order_by(desc(UserSessionRecord.created_at)).offset(offset).limit(limit)
            )
        ).all()
        return AdminSessionListResponse(
            items=[
                AdminSessionItem(
                    id=sess.id,
                    user_id=usr.id,
                    user_email=usr.email,
                    user_name=usr.full_name,
                    organization_id=organization_id,
                    status=_session_status(sess, current_jti=None, now=now),
                    is_current=False,
                    is_revoked=sess.is_revoked,
                    created_at=sess.created_at,
                    expires_at=sess.expires_at,
                )
                for sess, usr in rows
            ],
            total=total,
        )


@router.delete(
    "/saas/admin/sessions/{session_id}",
    summary="Platform admin: revoke any session by ID",
)
async def platform_revoke_session(
    session_id: str,
    settings: SettingsDep,
    admin: PlatformAdminDep,
) -> dict[str, bool]:
    session_factory = _require_db(settings)
    async with session_factory() as session:
        async with session.begin():
            rec = (
                await session.execute(select(UserSessionRecord).where(UserSessionRecord.id == session_id))
            ).scalar_one_or_none()
            if rec is None:
                raise GatewayException("Session not found.", status_code=404, error_code="not_found")
            rec.is_revoked = True
            session.add(
                AdminAuditLog(
                request_id=str(uuid.uuid4()),
                organization_id=None,
                    actor_subject=admin.subject,
                    actor_user_id=admin.user_id,
                    action="saas.platform.session.revoked",
                    target_type="user_session",
                    target_id=rec.user_id,
                    detail=f"Platform admin revoked session {rec.id}.",
                )
            )
            await session.flush()
            return {"revoked": True}


@router.post(
    "/saas/admin/sessions/cleanup",
    response_model=SessionCleanupResponse,
    summary="Platform admin: safely prune expired/revoked sessions older than retention_days (never active sessions)",
)
async def platform_cleanup_sessions(
    settings: SettingsDep,
    admin: PlatformAdminDep,
    retention_days: Annotated[int, Query(ge=1, le=365)] = 30,
) -> SessionCleanupResponse:
    session_factory = _require_db(settings)
    now = _utcnow()
    cutoff = now - timedelta(days=retention_days)
    async with session_factory() as session:
        async with session.begin():
            res = await session.execute(
                delete(UserSessionRecord).where(
                    or_(
                        and_(UserSessionRecord.is_revoked.is_(True), UserSessionRecord.created_at < cutoff),
                        and_(UserSessionRecord.expires_at <= now, UserSessionRecord.expires_at < cutoff),
                    )
                )
            )
            deleted_count = int(res.rowcount or 0)
            session.add(
                AdminAuditLog(
                request_id=str(uuid.uuid4()),
                organization_id=None,
                    actor_subject=admin.subject,
                    actor_user_id=admin.user_id,
                    action="saas.platform.sessions.cleanup",
                    target_type="user_session",
                    target_id="retention_cleanup",
                    detail=f"Pruned {deleted_count} expired/revoked session(s) older than {retention_days} days.",
                )
            )
            await session.flush()
            return SessionCleanupResponse(deleted_count=deleted_count, retention_days=retention_days)
