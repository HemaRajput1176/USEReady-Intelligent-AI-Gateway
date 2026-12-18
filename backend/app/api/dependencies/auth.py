"""Authentication and administrative/multi-tenant role-based authorization dependencies."""

from dataclasses import dataclass
from typing import Annotated, Callable

from fastapi import Depends, Header
from sqlalchemy import select

from app.api.dependencies.common import SettingsDep
from app.core.exceptions import AuthenticationError, AuthorizationError
from app.core.security import (
    extract_bearer_token,
    hash_api_key,
    verify_api_key_digest,
    verify_session_token,
)
from app.db.session import get_session_factory
from app.models.saas import OrganizationRoleRecord, SYSTEM_ORGANIZATION_ROLES
from app.repositories.api_key_repository import ApiKeyRepository
from app.repositories.saas_repository import SaasRepository


@dataclass(frozen=True)
class AuthContext:
    """Resolved caller identity and role context (never holds raw API keys or secrets)."""

    authenticated: bool
    subject: str
    auth_mode: str  # gateway_api_key | admin_api_key | virtual_api_key | saas_user_session | local_dev_open
    api_key_id: str | None = None
    is_admin: bool = False
    role: str = "anonymous"  # admin | gateway | anonymous | org_owner | org_admin | developer | billing_manager | analyst
    rpm_limit: int | None = None
    tpm_limit: int | None = None
    organization_id: str | None = None
    user_id: str | None = None
    user_email: str | None = None
    org_role: str | None = None
    org_permissions: tuple[str, ...] = ()
    is_platform_admin: bool = False
    session_jti: str | None = None

    def has_permission(self, permission: str) -> bool:
        """Check whether the resolved caller holds a specific tenant permission."""
        if self.is_platform_admin or self.auth_mode == "admin_api_key":
            return True
        if self.auth_mode == "virtual_api_key":
            return self.is_admin
        return permission in self.org_permissions


def _match_key_hashes(token: str, hashes: list[str], pepper: str) -> bool:
    return any(verify_api_key_digest(token, h, pepper=pepper) for h in hashes)


async def get_auth_context(
    settings: SettingsDep,
    authorization: Annotated[str | None, Header()] = None,
    x_organization_id: Annotated[str | None, Header(alias="X-Organization-ID")] = None,
) -> AuthContext:
    """Validate Bearer API keys or revocable SaaS user session tokens with tenant isolation."""
    token = extract_bearer_token(authorization)

    if token == "":
        raise AuthenticationError("Malformed Authorization header. Expected 'Bearer <token>'.")

    if token is None:
        if settings.require_gateway_api_key:
            raise AuthenticationError("Missing Authorization Bearer API key.")
        return AuthContext(
            authenticated=False,
            subject="local-dev-anonymous",
            auth_mode="local_dev_open",
            api_key_id=None,
            is_admin=False,
            role="anonymous",
        )

    # 1. Revocable SaaS User Session Token (`usess_...`)
    if token.startswith("usess_"):
        claims = verify_session_token(
            token, secret=settings.effective_saas_session_secret
        )
        if claims is None:
            raise AuthenticationError("Invalid or expired SaaS session token.")

        session_factory = get_session_factory()
        if session_factory is None or not settings.database_url:
            raise AuthenticationError(
                "SaaS session verification requires an active database connection."
            )

        async with session_factory() as db:
            saas_repo = SaasRepository(db)
            sess = await saas_repo.get_active_session_by_jti(claims["jti"])
            if sess is None:
                raise AuthenticationError("SaaS session has expired or been revoked.")
            user = await saas_repo.get_user_by_id(claims["sub"])
            if user is None or not user.is_active:
                raise AuthenticationError("User account is inactive or unavailable.")

            requested_org_id = x_organization_id.strip() if x_organization_id else None
            target_org_id = requested_org_id or sess.active_organization_id
            org_role: str | None = None
            org_permissions: tuple[str, ...] = ()

            if target_org_id:
                org = await saas_repo.get_organization_by_id(target_org_id)
                member = await saas_repo.get_membership(target_org_id, user.id)
                if org is None or org.status != "active" or (member is None and not user.is_platform_admin):
                    if requested_org_id is not None:
                        raise AuthorizationError(
                            "Access denied for the requested organization."
                        )
                    target_org_id = None
                elif member is None and user.is_platform_admin:
                    org_role = "platform_admin"
                    org_permissions = (
                        "org:read",
                        "team:read",
                        "keys:read",
                        "providers:read",
                        "routing:read",
                        "analytics:read",
                        "billing:read",
                        "audit:read",
                    )
                else:
                    org_role = member.role_slug
                    role_row = (
                        await db.execute(
                            select(OrganizationRoleRecord).where(
                                OrganizationRoleRecord.slug == org_role
                            )
                        )
                    ).scalar_one_or_none()
                    if role_row is not None and isinstance(role_row.permissions, list):
                        org_permissions = tuple(str(p) for p in role_row.permissions)
                    else:
                        meta = SYSTEM_ORGANIZATION_ROLES.get(org_role, {})
                        org_permissions = tuple(meta.get("permissions", []))  # type: ignore[arg-type]

            is_admin = bool(
                user.is_platform_admin or org_role in ("org_owner", "org_admin")
            )
            return AuthContext(
                authenticated=True,
                subject=user.email,
                auth_mode="saas_user_session",
                api_key_id=f"user_{user.id[:12]}",
                is_admin=is_admin,
                role=org_role or ("platform_admin" if user.is_platform_admin else "saas_user"),
                organization_id=target_org_id,
                user_id=user.id,
                user_email=user.email,
                org_role=org_role,
                org_permissions=org_permissions,
                is_platform_admin=user.is_platform_admin,
                session_jti=sess.token_jti,
            )

    # 2. Static environment-configured admin / gateway API keys
    is_admin = bool(
        settings.admin_api_key_hashes
        and _match_key_hashes(
            token, settings.admin_api_key_hashes, settings.gateway_api_key_pepper
        )
    )
    is_gateway = bool(
        settings.gateway_api_key_hashes
        and _match_key_hashes(
            token, settings.gateway_api_key_hashes, settings.gateway_api_key_pepper
        )
    )

    if is_admin or is_gateway:
        digest_prefix = hash_api_key(token, pepper=settings.gateway_api_key_pepper)[:12]
        return AuthContext(
            authenticated=True,
            subject="admin-api-key" if is_admin else "gateway-api-key",
            auth_mode="admin_api_key" if is_admin else "gateway_api_key",
            api_key_id=f"key_{digest_prefix}",
            is_admin=is_admin,
            role="admin" if is_admin else "gateway",
            is_platform_admin=is_admin,
        )

    # 3. Persisted hashed virtual API keys (optionally tenant-scoped)
    db_keys_configured = False
    matched_rec = None
    session_factory = get_session_factory()
    if session_factory is not None and settings.database_url:
        token_digest = hash_api_key(token, pepper=settings.gateway_api_key_pepper)
        try:
            async with session_factory() as session:
                async with session.begin():
                    repo = ApiKeyRepository(session)
                    matched_rec = await repo.find_active_by_hash(token_digest)
                    if matched_rec is None:
                        db_keys_configured = await repo.any_keys_exist()
        except Exception:
            db_keys_configured = False

    if matched_rec is not None:
        requested_org_id = x_organization_id.strip() if x_organization_id else None
        if (
            matched_rec.organization_id is not None
            and requested_org_id is not None
            and requested_org_id != matched_rec.organization_id
        ):
            raise AuthorizationError(
                "API key is not authorized for the requested organization."
            )
        is_rec_admin = matched_rec.role == "admin"
        return AuthContext(
            authenticated=True,
            subject=matched_rec.name,
            auth_mode="virtual_api_key",
            api_key_id=matched_rec.key_id,
            is_admin=is_rec_admin,
            role=matched_rec.role,
            rpm_limit=matched_rec.rpm_limit,
            tpm_limit=matched_rec.tpm_limit,
            organization_id=matched_rec.organization_id,
            user_id=matched_rec.created_by_user_id,
            is_platform_admin=bool(is_rec_admin and matched_rec.organization_id is None),
        )

    if (
        settings.require_gateway_api_key
        or settings.gateway_api_key_hashes
        or settings.admin_api_key_hashes
        or db_keys_configured
    ):
        raise AuthenticationError("Invalid, expired, or revoked gateway API key.")

    return AuthContext(
        authenticated=False,
        subject="unverified-bearer-dev",
        auth_mode="local_dev_open",
        api_key_id=None,
        is_admin=False,
        role="anonymous",
    )


async def get_admin_auth_context(
    settings: SettingsDep,
    auth: Annotated[AuthContext, Depends(get_auth_context)],
) -> AuthContext:
    """Enforce administrative RBAC on control-plane endpoints."""
    if auth.authenticated and not auth.is_admin:
        raise AuthorizationError(
            "Administrative role is required; gateway or non-admin roles cannot access admin endpoints."
        )

    has_db_admin = False
    if not (settings.require_admin_api_key or settings.admin_api_key_hashes):
        session_factory = get_session_factory()
        if session_factory is not None and settings.database_url:
            try:
                async with session_factory() as session:
                    repo = ApiKeyRepository(session)
                    has_db_admin = await repo.any_active_admin_keys_exist()
            except Exception:
                has_db_admin = False

    if settings.require_admin_api_key or settings.admin_api_key_hashes or has_db_admin:
        if not auth.authenticated or not auth.is_admin:
            raise AuthorizationError(
                "Administrative Bearer API key or organization admin session is required for this operation."
            )
    return auth


async def get_saas_user_context(
    auth: Annotated[AuthContext, Depends(get_auth_context)],
) -> AuthContext:
    """Require an authenticated SaaS user session."""
    if not auth.authenticated or auth.auth_mode != "saas_user_session" or not auth.user_id:
        raise AuthenticationError("SaaS user session authentication is required.")
    return auth


async def get_org_context(
    auth: Annotated[AuthContext, Depends(get_auth_context)],
) -> AuthContext:
    """Require an authenticated tenant-scoped caller with an active organization."""
    if not auth.authenticated or not auth.organization_id:
        raise AuthorizationError("An active organization context is required.")
    return auth


async def get_platform_admin_context(
    auth: Annotated[AuthContext, Depends(get_auth_context)],
) -> AuthContext:
    """Require platform-level administrative privileges (never granted to tenant-only admins)."""
    if not auth.authenticated or not (
        auth.is_platform_admin or auth.auth_mode == "admin_api_key"
    ):
        raise AuthorizationError(
            "Platform administrator privileges are required for this operation."
        )
    return auth


async def get_platform_or_dev_admin_context(
    settings: SettingsDep,
    auth: Annotated[AuthContext, Depends(get_auth_context)],
) -> AuthContext:
    """Require platform-level admin when authenticated, while preserving explicit local dev open mode."""
    admin_ctx = await get_admin_auth_context(settings=settings, auth=auth)
    if admin_ctx.authenticated and not (
        admin_ctx.is_platform_admin or admin_ctx.auth_mode == "admin_api_key"
    ):
        raise AuthorizationError(
            "Platform administrator privileges are required; organization admins cannot access global gateway controls."
        )
    return admin_ctx


def require_org_permission(permission: str) -> Callable[..., AuthContext]:
    """Build a FastAPI dependency enforcing a specific RBAC permission within the active org."""

    async def _dependency(
        auth: Annotated[AuthContext, Depends(get_org_context)],
    ) -> AuthContext:
        if not auth.has_permission(permission):
            raise AuthorizationError(
                f"Missing required organization permission: '{permission}'."
            )
        return auth

    return _dependency


AuthContextDep = Annotated[AuthContext, Depends(get_auth_context)]
AdminAuthContextDep = Annotated[AuthContext, Depends(get_admin_auth_context)]
PlatformOrDevAdminDep = Annotated[AuthContext, Depends(get_platform_or_dev_admin_context)]
SaaSUserDep = Annotated[AuthContext, Depends(get_saas_user_context)]
OrgContextDep = Annotated[AuthContext, Depends(get_org_context)]
PlatformAdminDep = Annotated[AuthContext, Depends(get_platform_admin_context)]
