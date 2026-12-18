import uuid
"""SaaS user registration, login, logout, profile, email verification, and password recovery routes."""

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Header, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import desc, or_, select, update

from app.api.dependencies.auth import AuthContext, SaaSUserDep, get_auth_context
from app.api.dependencies.common import SettingsDep
from app.core.exceptions import DependencyUnavailableError, GatewayException
from app.core.security import hash_password, verify_password
from app.db.session import get_session_factory
from app.models.audit import AdminAuditLog
from app.models.saas import UserRecord, UserSessionRecord
from app.schemas.errors import GatewayErrorResponseSchema
from app.schemas.saas import (
    EmailVerifyRequest,
    EmailVerifyResponse,
    PasswordResetConfirmRequest,
    PasswordResetConfirmResponse,
    PasswordResetRequestResponseSchema,
    PasswordResetRequestSchema,
    ResendVerificationRequest,
    ResendVerificationResponse,
    SaasAuthResponse,
    SaasLoginRequest,
    SaasMeResponse,
    SaasRegisterRequest,
)
from app.services.email_workflows import EmailWorkflowService
from app.services.saas_service import SaasService

router = APIRouter(prefix="/saas/auth", tags=["SaaS Authentication & Accounts"])


def _require_db(settings: SettingsDep):  # type: ignore[no-untyped-def]
    session_factory = get_session_factory()
    if session_factory is None or not settings.database_url:
        raise DependencyUnavailableError("PostgreSQL is required for SaaS authentication.")
    return session_factory


@router.post(
    "/register",
    response_model=SaasAuthResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Register a new developer/customer account, workspace, and verification email job",
    responses={
        403: {"model": GatewayErrorResponseSchema},
        409: {"model": GatewayErrorResponseSchema},
        422: {"model": GatewayErrorResponseSchema},
        429: {"model": GatewayErrorResponseSchema},
    },
)
async def register_saas_account(
    payload: SaasRegisterRequest,
    settings: SettingsDep,
) -> SaasAuthResponse:
    session_factory = _require_db(settings)
    async with session_factory() as session:
        async with session.begin():
            return await SaasService.register_user(
                session, settings=settings, payload=payload
            )


@router.post(
    "/login",
    response_model=SaasAuthResponse,
    summary="Sign in to a SaaS account and obtain a revocable session token",
    responses={
        401: {"model": GatewayErrorResponseSchema},
        403: {"model": GatewayErrorResponseSchema},
        429: {"model": GatewayErrorResponseSchema},
    },
)
async def login_saas_account(
    payload: SaasLoginRequest,
    settings: SettingsDep,
) -> SaasAuthResponse:
    session_factory = _require_db(settings)
    async with session_factory() as session:
        async with session.begin():
            return await SaasService.login_user(
                session, settings=settings, payload=payload
            )


@router.post(
    "/logout",
    summary="Revoke the active SaaS user session",
)
async def logout_saas_account(
    settings: SettingsDep,
    auth: SaaSUserDep,
) -> dict[str, object]:
    session_factory = _require_db(settings)
    async with session_factory() as session:
        async with session.begin():
            revoked = await SaasService.logout_session(
                session, session_jti=auth.session_jti
            )
    return {"revoked": revoked}


@router.get(
    "/me",
    response_model=SaasMeResponse,
    summary="Get authenticated user profile, active organization, and role permissions",
)
async def get_saas_profile(
    settings: SettingsDep,
    auth: SaaSUserDep,
) -> SaasMeResponse:
    session_factory = _require_db(settings)
    async with session_factory() as session:
        return await SaasService.get_me(
            session,
            user_id=str(auth.user_id),
            active_organization_id=auth.organization_id,
        )


@router.post(
    "/verify-email",
    response_model=EmailVerifyResponse,
    summary="Verify account email using a single-use verification token",
    responses={
        400: {"model": GatewayErrorResponseSchema},
        429: {"model": GatewayErrorResponseSchema},
    },
)
async def verify_saas_email(
    payload: EmailVerifyRequest,
    settings: SettingsDep,
) -> EmailVerifyResponse:
    session_factory = _require_db(settings)
    async with session_factory() as session:
        async with session.begin():
            return await EmailWorkflowService.verify_email(
                session, settings=settings, token=payload.token
            )


@router.post(
    "/resend-verification",
    response_model=ResendVerificationResponse,
    summary="Queue a fresh verification email with anti-enumeration & rate limiting",
    responses={429: {"model": GatewayErrorResponseSchema}},
)
async def resend_saas_verification(
    payload: ResendVerificationRequest,
    settings: SettingsDep,
    authorization: str | None = Header(default=None),
    x_organization_id: str | None = Header(default=None, alias="X-Organization-ID"),
) -> ResendVerificationResponse:
    session_factory = _require_db(settings)
    auth_uid: str | None = None
    if authorization is not None:
        auth: AuthContext = await get_auth_context(
            settings=settings,
            authorization=authorization,
            x_organization_id=x_organization_id,
        )
        auth_uid = str(auth.user_id) if auth.authenticated and auth.user_id else None
    async with session_factory() as session:
        async with session.begin():
            return await EmailWorkflowService.resend_verification(
                session,
                settings=settings,
                email_input=payload.email,
                auth_user_id=auth_uid,
            )


@router.post(
    "/password/forgot",
    response_model=PasswordResetRequestResponseSchema,
    summary="Queue a single-use password reset token with anti-enumeration protection",
    responses={429: {"model": GatewayErrorResponseSchema}},
)
@router.post(
    "/password-reset-request",
    response_model=PasswordResetRequestResponseSchema,
    summary="Legacy alias: queue a single-use password reset token",
)
async def request_saas_password_reset(
    payload: PasswordResetRequestSchema,
    settings: SettingsDep,
) -> PasswordResetRequestResponseSchema:
    session_factory = _require_db(settings)
    async with session_factory() as session:
        async with session.begin():
            return await SaasService.request_password_reset(
                session, settings=settings, email=payload.email
            )


@router.post(
    "/password/reset",
    response_model=PasswordResetConfirmResponse,
    summary="Consume single-use reset token, update password, and revoke all existing sessions",
    responses={
        400: {"model": GatewayErrorResponseSchema},
        422: {"model": GatewayErrorResponseSchema},
        429: {"model": GatewayErrorResponseSchema},
    },
)
async def confirm_saas_password_reset(
    payload: PasswordResetConfirmRequest,
    settings: SettingsDep,
) -> PasswordResetConfirmResponse:
    session_factory = _require_db(settings)
    async with session_factory() as session:
        async with session.begin():
            return await EmailWorkflowService.confirm_password_reset(
                session,
                settings=settings,
                token=payload.token,
                new_password=payload.new_password,
            )



class ProfileUpdateRequest(BaseModel):
    full_name: str = Field(min_length=2, max_length=120)


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=256)
    new_password: str = Field(min_length=8, max_length=256)
    revoke_other_sessions: bool = True


class ChangePasswordResponse(BaseModel):
    changed: bool
    sessions_revoked: int


class UserSessionItem(BaseModel):
    id: str
    is_current: bool
    is_revoked: bool
    created_at: datetime
    expires_at: datetime


class SecurityActivityItem(BaseModel):
    id: str
    action: str
    detail: str | None = None
    created_at: datetime


class SecurityActivityResponse(BaseModel):
    items: list[SecurityActivityItem]
    total: int


@router.patch(
    "/me",
    response_model=SaasMeResponse,
    summary="Update authenticated user's profile name",
)
async def update_saas_profile(
    payload: ProfileUpdateRequest,
    settings: SettingsDep,
    auth: SaaSUserDep,
) -> SaasMeResponse:
    session_factory = _require_db(settings)
    cleaned_name = payload.full_name.strip()
    if len(cleaned_name) < 2:
        raise GatewayException(
            "Full name must be at least 2 characters.",
            status_code=422,
            error_code="validation_error",
        )
    async with session_factory() as session:
        async with session.begin():
            user = (
                await session.execute(select(UserRecord).where(UserRecord.id == auth.user_id))
            ).scalar_one_or_none()
            if user is None:
                raise GatewayException("User not found.", status_code=404, error_code="not_found")
            user.full_name = cleaned_name
            session.add(
                AdminAuditLog(
                request_id=str(uuid.uuid4()),
                organization_id=auth.organization_id,
                    actor_subject=user.email,
                    actor_user_id=user.id,
                    action="saas.profile.updated",
                    target_type="user",
                    target_id=user.id,
                    detail="Updated account full name.",
                )
            )
            await session.flush()
    return await SaasService.get_me(
        _require_db(settings),
        user_id=str(auth.user_id),
        active_organization_id=auth.organization_id,
    ) if False else await _get_me_in_session(session_factory, auth)


async def _get_me_in_session(session_factory, auth: AuthContext) -> SaasMeResponse:  # type: ignore[no-untyped-def]
    async with session_factory() as session:
        return await SaasService.get_me(
            session,
            user_id=str(auth.user_id),
            active_organization_id=auth.organization_id,
        )


@router.post(
    "/password/change",
    response_model=ChangePasswordResponse,
    summary="Change authenticated user's password after verifying current password",
)
async def change_saas_password(
    payload: ChangePasswordRequest,
    settings: SettingsDep,
    auth: SaaSUserDep,
) -> ChangePasswordResponse:
    session_factory = _require_db(settings)
    if not payload.new_password.strip() or len(payload.new_password) < 8:
        raise GatewayException(
            "New password must be at least 8 non-whitespace characters.",
            status_code=422,
            error_code="validation_error",
        )
    async with session_factory() as session:
        async with session.begin():
            user = (
                await session.execute(select(UserRecord).where(UserRecord.id == auth.user_id))
            ).scalar_one_or_none()
            if user is None or not user.is_active:
                raise GatewayException("User not found.", status_code=404, error_code="not_found")
            if not verify_password(payload.current_password, user.password_hash):
                raise GatewayException(
                    "Current password is incorrect.",
                    status_code=401,
                    error_code="invalid_credentials",
                )
            if payload.new_password == payload.current_password:
                raise GatewayException(
                    "New password must differ from your current password.",
                    status_code=422,
                    error_code="validation_error",
                )
            user.password_hash = hash_password(payload.new_password)
            revoked_count = 0
            if payload.revoke_other_sessions:
                stmt = (
                    update(UserSessionRecord)
                    .where(
                        UserSessionRecord.user_id == user.id,
                        UserSessionRecord.is_revoked.is_(False),
                        UserSessionRecord.token_jti != (auth.session_jti or ""),
                    )
                    .values(is_revoked=True)
                    .execution_options(synchronize_session=False)
                )
                res = await session.execute(stmt)
                revoked_count = int(res.rowcount or 0)
            session.add(
                AdminAuditLog(
                request_id=str(uuid.uuid4()),
                organization_id=auth.organization_id,
                    actor_subject=user.email,
                    actor_user_id=user.id,
                    action="saas.password.changed",
                    target_type="user",
                    target_id=user.id,
                    detail=f"Password changed (other_sessions_revoked={revoked_count}).",
                )
            )
            await session.flush()
            return ChangePasswordResponse(changed=True, sessions_revoked=revoked_count)


@router.get(
    "/sessions",
    response_model=list[UserSessionItem],
    summary="List active sessions owned by the authenticated user",
)
async def list_saas_sessions(
    settings: SettingsDep,
    auth: SaaSUserDep,
) -> list[UserSessionItem]:
    session_factory = _require_db(settings)
    async with session_factory() as session:
        rows = (
            await session.execute(
                select(UserSessionRecord)
                .where(
                    UserSessionRecord.user_id == auth.user_id,
                    UserSessionRecord.is_revoked.is_(False),
                )
                .order_by(desc(UserSessionRecord.created_at))
                .limit(25)
            )
        ).scalars().all()
        return [
            UserSessionItem(
                id=row.id,
                is_current=(row.token_jti == auth.session_jti),
                is_revoked=row.is_revoked,
                created_at=row.created_at,
                expires_at=row.expires_at,
            )
            for row in rows
        ]


@router.delete(
    "/sessions/{session_id}",
    summary="Revoke a specific session owned by the authenticated user",
)
async def revoke_saas_session_by_id(
    session_id: str,
    settings: SettingsDep,
    auth: SaaSUserDep,
) -> dict[str, bool]:
    session_factory = _require_db(settings)
    async with session_factory() as session:
        async with session.begin():
            rec = (
                await session.execute(
                    select(UserSessionRecord).where(
                        UserSessionRecord.id == session_id,
                        UserSessionRecord.user_id == auth.user_id,
                    )
                )
            ).scalar_one_or_none()
            if rec is None:
                raise GatewayException("Session not found.", status_code=404, error_code="not_found")
            rec.is_revoked = True
            session.add(
                AdminAuditLog(
                request_id=str(uuid.uuid4()),
                organization_id=auth.organization_id,
                    actor_subject=auth.subject,
                    actor_user_id=auth.user_id,
                    action="saas.session.revoked",
                    target_type="user_session",
                    target_id=rec.id,
                    detail="User revoked session.",
                )
            )
            await session.flush()
            return {"revoked": True}


@router.post(
    "/sessions/revoke-others",
    summary="Revoke all other active sessions for the authenticated user",
)
async def revoke_other_saas_sessions(
    settings: SettingsDep,
    auth: SaaSUserDep,
) -> dict[str, int]:
    session_factory = _require_db(settings)
    async with session_factory() as session:
        async with session.begin():
            res = await session.execute(
                update(UserSessionRecord)
                .where(
                    UserSessionRecord.user_id == auth.user_id,
                    UserSessionRecord.is_revoked.is_(False),
                    UserSessionRecord.token_jti != (auth.session_jti or ""),
                )
                .values(is_revoked=True)
                .execution_options(synchronize_session=False)
            )
            count = int(res.rowcount or 0)
            session.add(
                AdminAuditLog(
                request_id=str(uuid.uuid4()),
                organization_id=auth.organization_id,
                    actor_subject=auth.subject,
                    actor_user_id=auth.user_id,
                    action="saas.sessions.revoked_others",
                    target_type="user",
                    target_id=auth.user_id,
                    detail=f"Revoked {count} other active session(s).",
                )
            )
            await session.flush()
            return {"revoked_count": count}


@router.get(
    "/activity",
    response_model=SecurityActivityResponse,
    summary="List persisted security and account activity events for the authenticated user",
)
async def list_saas_security_activity(
    settings: SettingsDep,
    auth: SaaSUserDep,
    limit: Annotated[int, Query(ge=1, le=50)] = 10,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> SecurityActivityResponse:
    session_factory = _require_db(settings)
    async with session_factory() as session:
        cond = or_(
            AdminAuditLog.actor_user_id == auth.user_id,
            AdminAuditLog.target_id == auth.user_id,
        )
        rows = (
            await session.execute(
                select(AdminAuditLog)
                .where(cond)
                .order_by(desc(AdminAuditLog.created_at))
                .offset(offset)
                .limit(limit)
            )
        ).scalars().all()
        return SecurityActivityResponse(
            items=[
                SecurityActivityItem(
                    id=r.id,
                    action=r.action,
                    detail=r.detail,
                    created_at=r.created_at,
                )
                for r in rows
            ],
            total=len(rows),
        )
