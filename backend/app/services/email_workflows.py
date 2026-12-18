"""Phase 15 workflows: email verification, password recovery, developer onboarding, and admin email controls."""

from datetime import datetime, timedelta, timezone
import logging
import secrets

logger = logging.getLogger(__name__)

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.exceptions import AuthorizationError, GatewayException
from app.core.logging import request_id_ctx
from app.core.security import hash_api_key, hash_password
from app.models.api_key import ApiKeyRecord
from app.models.audit import AdminAuditLog
from app.models.observability import GatewayRequest
from app.models.saas import OrganizationUsageLedgerRecord, TenantProviderConfigRecord
from app.repositories.email_repository import EmailDeliveryRepository
from app.repositories.saas_repository import SaasRepository
from app.schemas.saas import (
    AdminEmailAttemptItemSchema,
    AdminEmailAttemptListResponseSchema,
    AdminEmailConfigStatusSchema,
    AdminEmailOutboxItemSchema,
    AdminEmailOutboxListResponseSchema,
    AdminEmailRetryResponseSchema,
    AdminEmailStatusResponseSchema,
    EmailVerifyResponse,
    OnboardingCompleteStepRequest,
    OnboardingStatusResponse,
    OnboardingStepSchema,
    PasswordResetConfirmResponse,
    ResendVerificationResponse,
)
from app.services.email_providers import EmailConfigurationService
from app.services.email_service import (
    EmailDeliveryWorker,
    EmailService,
    PublicEndpointRateLimiter,
)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _ensure_utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


async def _audit(
    session: AsyncSession,
    *,
    organization_id: str | None,
    action: str,
    target_type: str,
    target_id: str,
    actor_subject: str,
    actor_user_id: str | None,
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
            actor_key_id=None,
            request_id=request_id_ctx.get("-") or "-",
            detail=detail,
        )
    )


class EmailWorkflowService:
    """Cohesive Phase 15 transactional workflows reusing SaasRepository and EmailService."""

    @staticmethod
    async def verify_email(
        session: AsyncSession,
        *,
        settings: Settings,
        token: str,
    ) -> EmailVerifyResponse:
        cleaned = token.strip()
        await PublicEndpointRateLimiter.check_and_consume(
            settings, action="verify_email", identity_key=cleaned[:20] or "anon"
        )
        token_hash = hash_api_key(cleaned, pepper=settings.gateway_api_key_pepper)
        email_repo = EmailDeliveryRepository(session)
        rec = await email_repo.get_verification_token_by_hash(token_hash)
        if rec is None:
            raise GatewayException(
                "Verification token is invalid, expired, or has already been used.",
                status_code=400,
                error_code="invalid_token",
            )
        if rec.revoked_at is not None or rec.consumed_at is not None:
            raise GatewayException(
                "Verification token is invalid, expired, or has already been used.",
                status_code=400,
                error_code="invalid_token",
            )
        if _ensure_utc(rec.expires_at) <= _utcnow():
            raise GatewayException(
                "Verification token has expired. Request a new verification email.",
                status_code=400,
                error_code="token_expired",
            )

        consumed = await email_repo.consume_verification_token_atomically(rec.id)
        if not consumed:
            raise GatewayException(
                "Verification token is invalid, expired, or has already been used.",
                status_code=400,
                error_code="invalid_token",
            )

        saas_repo = SaasRepository(session)
        user = await saas_repo.get_user_by_id(rec.user_id)
        if user is None or not user.is_active:
            raise GatewayException("User account is unavailable.", status_code=404, error_code="not_found")

        already_verified = bool(user.is_email_verified)
        now = _utcnow()
        user.is_email_verified = True
        if user.email_verified_at is None:
            user.email_verified_at = now
        user.email_verification_token_hash = None
        await session.flush()

        orgs = await saas_repo.list_user_organizations(user.id)
        primary_org = orgs[0][0] if orgs else None
        await _audit(
            session,
            organization_id=primary_org.id if primary_org else None,
            action="saas.email.verified",
            target_type="user",
            target_id=user.id,
            actor_subject=user.email,
            actor_user_id=user.id,
            detail="Verified email address via single-use verification token.",
        )

        # Queue developer onboarding guide after first verification
        if not already_verified:
            await EmailService.enqueue_email(
                session,
                settings=settings,
                recipient_email=user.email,
                email_type="onboarding_guide",
                recipient_user_id=user.id,
                organization_id=primary_org.id if primary_org else None,
                metadata={
                    "recipient_name": user.full_name,
                    "org_name": primary_org.name if primary_org else "your workspace",
                },
                action_path="/onboarding/developer",
            )

        return EmailVerifyResponse(
            verified=True,
            already_verified=already_verified,
            email=user.email,
            detail="Email address verified successfully.",
        )

    @staticmethod
    async def resend_verification(
        session: AsyncSession,
        *,
        settings: Settings,
        email_input: str | None,
        auth_user_id: str | None,
    ) -> ResendVerificationResponse:
        saas_repo = SaasRepository(session)
        user = None
        target_email = (email_input or "").strip().lower()
        if auth_user_id:
            user = await saas_repo.get_user_by_id(auth_user_id)
            if user is not None:
                target_email = user.email.lower()
        elif target_email:
            user = await saas_repo.get_user_by_email(target_email)

        if not target_email:
            raise GatewayException(
                "Email address is required.", status_code=422, error_code="validation_error"
            )

        await PublicEndpointRateLimiter.check_and_consume(
            settings,
            action="resend_verification",
            identity_key=target_email,
            limit=max(3, min(5, settings.email_auth_rate_limit_rpm)),
        )

        cfg = EmailConfigurationService.inspect(settings)
        generic_status = "queued" if cfg.configured else "pending_email_provider"

        if user is None or not user.is_active or user.is_email_verified:
            status_val = (
                "already_verified"
                if (auth_user_id is not None and user is not None and user.is_email_verified)
                else generic_status
            )
            return ResendVerificationResponse(
                accepted=True,
                delivery_status=status_val,
                detail=(
                    "If an eligible unverified account exists for this email, "
                    "a fresh verification message has been queued."
                ),
            )

        email_repo = EmailDeliveryRepository(session)
        await email_repo.revoke_active_verification_tokens(user.id)

        raw_token = f"uver_{secrets.token_urlsafe(32)}"
        token_hash = hash_api_key(raw_token, pepper=settings.gateway_api_key_pepper)
        expires_at = _utcnow() + timedelta(
            minutes=max(5, int(settings.email_verification_ttl_minutes))
        )

        orgs = await saas_repo.list_user_organizations(user.id)
        primary_org = orgs[0][0] if orgs else None
        enqueued = await EmailService.enqueue_email(
            session,
            settings=settings,
            recipient_email=user.email,
            email_type="verify_email",
            recipient_user_id=user.id,
            organization_id=primary_org.id if primary_org else None,
            metadata={
                "recipient_name": user.full_name,
                "org_name": primary_org.name if primary_org else "your workspace",
                "expires_minutes": settings.email_verification_ttl_minutes,
            },
            action_path="/verify-email",
            raw_token=raw_token,
        )
        await email_repo.create_verification_token(
            user_id=user.id,
            email=user.email,
            token_hash=token_hash,
            expires_at=expires_at,
            outbox_id=enqueued.outbox.id,
        )
        user.email_verification_token_hash = token_hash
        await session.flush()

        await _audit(
            session,
            organization_id=primary_org.id if primary_org else None,
            action="saas.email.verification_resent",
            target_type="user",
            target_id=user.id,
            actor_subject=user.email,
            actor_user_id=user.id,
            detail=f"Queued verification resend (delivery_status={enqueued.delivery_status}).",
        )
        return ResendVerificationResponse(
            accepted=True,
            delivery_status=enqueued.delivery_status,
            detail=(
                "If an eligible unverified account exists for this email, "
                "a fresh verification message has been queued."
            ),
        )

    @staticmethod
    async def confirm_password_reset(
        session: AsyncSession,
        *,
        settings: Settings,
        token: str,
        new_password: str,
    ) -> PasswordResetConfirmResponse:
        cleaned = token.strip()
        await PublicEndpointRateLimiter.check_and_consume(
            settings, action="reset_password", identity_key=cleaned[:20] or "anon"
        )
        if not new_password.strip() or len(new_password) < 8:
            raise GatewayException(
                "Password must be at least 8 non-whitespace characters long.",
                status_code=422,
                error_code="validation_error",
            )
        try:
            pwd_hash = hash_password(new_password)
        except ValueError as exc:
            raise GatewayException(str(exc), status_code=422, error_code="validation_error") from exc

        token_hash = hash_api_key(cleaned, pepper=settings.gateway_api_key_pepper)
        email_repo = EmailDeliveryRepository(session)
        rec = await email_repo.get_password_reset_token_by_hash(token_hash)
        if rec is None or rec.revoked_at is not None or rec.consumed_at is not None:
            reason = (
                "not_found"
                if rec is None
                else ("revoked" if rec.revoked_at is not None else "already_consumed")
            )
            logger.warning("Password reset token rejected reason=%s", reason)
            raise GatewayException(
                "Password reset token is invalid, expired, or has already been used.",
                status_code=400,
                error_code="invalid_token",
            )
        if _ensure_utc(rec.expires_at) <= _utcnow():
            logger.warning("Password reset token rejected reason=expired")
            raise GatewayException(
                "Password reset token has expired. Submit a new reset request.",
                status_code=400,
                error_code="token_expired",
            )

        consumed = await email_repo.consume_password_reset_token_atomically(rec.id)
        if not consumed:
            raise GatewayException(
                "Password reset token is invalid, expired, or has already been used.",
                status_code=400,
                error_code="invalid_token",
            )

        saas_repo = SaasRepository(session)
        user = await saas_repo.get_user_by_id(rec.user_id)
        if user is None or not user.is_active:
            raise GatewayException("User account is unavailable.", status_code=404, error_code="not_found")
        if new_password.strip().lower() == user.email.lower():
            raise GatewayException(
                "New password cannot match your account email address.",
                status_code=422,
                error_code="validation_error",
            )

        user.password_hash = pwd_hash
        user.password_reset_token_hash = None
        user.password_reset_expires_at = None
        sessions_revoked = await saas_repo.revoke_all_user_sessions(user.id)
        await session.flush()

        orgs = await saas_repo.list_user_organizations(user.id)
        primary_org = orgs[0][0] if orgs else None
        await EmailService.enqueue_email(
            session,
            settings=settings,
            recipient_email=user.email,
            email_type="security_notification",
            recipient_user_id=user.id,
            organization_id=primary_org.id if primary_org else None,
            metadata={
                "recipient_name": user.full_name,
                "security_event": (
                    f"Password updated; {sessions_revoked} active session(s) revoked."
                ),
            },
        )
        await _audit(
            session,
            organization_id=primary_org.id if primary_org else None,
            action="saas.password.reset_completed",
            target_type="user",
            target_id=user.id,
            actor_subject=user.email,
            actor_user_id=user.id,
            detail=f"Completed password reset and revoked {sessions_revoked} session(s).",
        )
        return PasswordResetConfirmResponse(
            reset=True,
            sessions_revoked=sessions_revoked,
            detail="Password reset succeeded and all existing sessions were revoked.",
        )

    @staticmethod
    async def get_onboarding_status(
        session: AsyncSession,
        *,
        settings: Settings,
        user_id: str,
        active_organization_id: str | None,
    ) -> OnboardingStatusResponse:
        saas_repo = SaasRepository(session)
        user = await saas_repo.get_user_by_id(user_id)
        if user is None:
            raise AuthorizationError("Authenticated user account not found.")
        orgs = await saas_repo.list_user_organizations(user.id)
        active_org = next((o for o, _ in orgs if o.id == active_organization_id), None)
        if active_org is None and orgs:
            active_org = orgs[0][0]

        org_id = active_org.id if active_org else None
        keys_cnt = 0
        providers_cnt = 0
        requests_cnt = 0
        if org_id is not None:
            keys_cnt = int(
                (
                    await session.execute(
                        select(func.count(ApiKeyRecord.id)).where(
                            ApiKeyRecord.organization_id == org_id,
                            ApiKeyRecord.is_active.is_(True),
                        )
                    )
                ).scalar_one()
            )
            providers_cnt = int(
                (
                    await session.execute(
                        select(func.count(TenantProviderConfigRecord.id)).where(
                            TenantProviderConfigRecord.organization_id == org_id
                        )
                    )
                ).scalar_one()
            )
            ledger_cnt = int(
                (
                    await session.execute(
                        select(func.count(OrganizationUsageLedgerRecord.id)).where(
                            OrganizationUsageLedgerRecord.organization_id == org_id
                        )
                    )
                ).scalar_one()
            )
            gw_cnt = int(
                (
                    await session.execute(
                        select(func.count(GatewayRequest.id)).where(
                            GatewayRequest.organization_id == org_id
                        )
                    )
                ).scalar_one()
            )
            requests_cnt = max(ledger_cnt, gw_cnt)

        ollama_ready = bool(settings.ollama_enabled) or providers_cnt > 0
        is_completed = user.onboarding_completed_at is not None

        steps = [
            OnboardingStepSchema(
                key="account",
                title="Register Developer Account",
                completed=True,
                detail=f"Signed in as {user.email}.",
            ),
            OnboardingStepSchema(
                key="verify_email",
                title="Verify Email Address",
                completed=bool(user.is_email_verified),
                detail=(
                    "Email verified."
                    if user.is_email_verified
                    else "Verify your email using the confirmation link."
                ),
            ),
            OnboardingStepSchema(
                key="organization",
                title="Select or Create Organization",
                completed=active_org is not None,
                detail=(
                    f"Active workspace: {active_org.name}."
                    if active_org
                    else "Create or accept an organization invitation."
                ),
            ),
            OnboardingStepSchema(
                key="api_key",
                title="Create Scoped Virtual API Key",
                completed=keys_cnt > 0,
                detail=f"{keys_cnt} active key(s) provisioned in organization.",
            ),
            OnboardingStepSchema(
                key="provider",
                title="Configure Free / Local Provider",
                completed=ollama_ready,
                detail=(
                    "Local Ollama or tenant BYOK provider available ($0.00 zero-paid policy)."
                    if ollama_ready
                    else "Enable local Ollama or configure a free BYOK provider."
                ),
            ),
            OnboardingStepSchema(
                key="first_request",
                title="Send First Gateway Request",
                completed=requests_cnt > 0,
                detail=(
                    f"{requests_cnt} persisted request(s) recorded."
                    if requests_cnt > 0
                    else "Run a completion via Playground or curl /v1/chat/completions."
                ),
            ),
            OnboardingStepSchema(
                key="complete",
                title="Confirm Onboarding Complete",
                completed=is_completed,
                detail=(
                    "Onboarding completed."
                    if is_completed
                    else "Review usage/quotas and mark developer onboarding complete."
                ),
            ),
        ]
        completed_steps = sum(1 for s in steps if s.completed)
        next_step = next((s.key for s in steps if not s.completed), "complete")
        return OnboardingStatusResponse(
            user_id=user.id,
            email=user.email,
            email_verified=bool(user.is_email_verified),
            active_organization_id=org_id,
            active_organization_name=active_org.name if active_org else None,
            current_step=next_step,
            completed_steps=completed_steps,
            total_steps=len(steps),
            onboarding_completed=is_completed,
            onboarding_completed_at=user.onboarding_completed_at,
            ollama_ready=ollama_ready,
            api_keys_count=keys_cnt,
            providers_count=providers_cnt,
            requests_count=requests_cnt,
            steps=steps,
        )

    @staticmethod
    async def complete_onboarding_step(
        session: AsyncSession,
        *,
        settings: Settings,
        user_id: str,
        active_organization_id: str | None,
        payload: OnboardingCompleteStepRequest,
    ) -> OnboardingStatusResponse:
        status_before = await EmailWorkflowService.get_onboarding_status(
            session,
            settings=settings,
            user_id=user_id,
            active_organization_id=active_organization_id,
        )
        saas_repo = SaasRepository(session)
        user = await saas_repo.get_user_by_id(user_id)
        if user is None:
            raise AuthorizationError("User not found.")

        if payload.step_key == "complete_onboarding":
            if not user.is_email_verified:
                raise GatewayException(
                    "Verify your email address before completing developer onboarding.",
                    status_code=400,
                    error_code="onboarding_prerequisite_missing",
                )
            if not status_before.active_organization_id:
                raise GatewayException(
                    "An active organization is required before completing onboarding.",
                    status_code=400,
                    error_code="onboarding_prerequisite_missing",
                )
            if status_before.api_keys_count < 1:
                raise GatewayException(
                    "Create at least one organization API key before completing onboarding.",
                    status_code=400,
                    error_code="onboarding_prerequisite_missing",
                )
            if status_before.requests_count < 1:
                raise GatewayException(
                    "Complete at least one gateway request before marking onboarding complete.",
                    status_code=400,
                    error_code="onboarding_prerequisite_missing",
                )
            user.onboarding_completed_at = _utcnow()
            await session.flush()
            await _audit(
                session,
                organization_id=status_before.active_organization_id,
                action="saas.onboarding.completed",
                target_type="user",
                target_id=user.id,
                actor_subject=user.email,
                actor_user_id=user.id,
                detail="Completed verified multi-step developer onboarding.",
            )

        return await EmailWorkflowService.get_onboarding_status(
            session,
            settings=settings,
            user_id=user_id,
            active_organization_id=active_organization_id,
        )

    @staticmethod
    async def get_admin_email_status(
        session: AsyncSession,
        *,
        settings: Settings,
        worker: EmailDeliveryWorker | None,
    ) -> AdminEmailStatusResponseSchema:
        cfg = EmailConfigurationService.inspect(settings)
        repo = EmailDeliveryRepository(session)
        queue_stats = await repo.get_queue_stats()
        worker_status = (
            worker.get_status()
            if worker is not None
            else {"enabled": False, "running": False, "worker_id": None}
        )
        return AdminEmailStatusResponseSchema(
            config=AdminEmailConfigStatusSchema(
                email_enabled=cfg.email_enabled,
                configured=cfg.configured,
                provider=cfg.provider,
                status_code=cfg.status_code,
                status_message=cfg.status_message,
                smtp_host_configured=cfg.smtp_host_configured,
                smtp_port=cfg.smtp_port,
                smtp_use_tls=cfg.smtp_use_tls,
                smtp_use_ssl=cfg.smtp_use_ssl,
                tls_cert_verification=cfg.tls_cert_verification,
                from_email=cfg.from_email,
                app_public_url=cfg.app_public_url,
            ),
            worker=worker_status,
            queue=queue_stats,
        )

    @staticmethod
    async def list_admin_outbox(
        session: AsyncSession,
        *,
        status_filter: str | None = None,
        email_type: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> AdminEmailOutboxListResponseSchema:
        repo = EmailDeliveryRepository(session)
        rows, total = await repo.list_outbox(
            status_filter=status_filter, email_type=email_type, limit=limit, offset=offset
        )
        return AdminEmailOutboxListResponseSchema(
            total=total,
            limit=limit,
            offset=offset,
            items=[
                AdminEmailOutboxItemSchema(
                    id=r.id,
                    message_id=r.message_id,
                    recipient_email=r.recipient_email,
                    organization_id=r.organization_id,
                    email_type=r.email_type,
                    template_version=r.template_version,
                    subject=r.subject,
                    provider_name=r.provider_name,
                    status=r.status,
                    attempts=r.attempts,
                    max_attempts=r.max_attempts,
                    last_error_code=r.last_error_code,
                    last_error_summary=r.last_error_summary,
                    created_at=r.created_at,
                    scheduled_at=r.scheduled_at,
                    sent_at=r.sent_at,
                    failed_at=r.failed_at,
                    next_retry_at=r.next_retry_at,
                )
                for r in rows
            ],
        )

    @staticmethod
    async def list_admin_delivery_attempts(
        session: AsyncSession,
        *,
        outbox_id: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> AdminEmailAttemptListResponseSchema:
        repo = EmailDeliveryRepository(session)
        rows, total = await repo.list_delivery_attempts(
            outbox_id=outbox_id, limit=limit, offset=offset
        )
        return AdminEmailAttemptListResponseSchema(
            total=total,
            limit=limit,
            offset=offset,
            items=[
                AdminEmailAttemptItemSchema(
                    id=r.id,
                    outbox_id=r.outbox_id,
                    attempt_number=r.attempt_number,
                    provider=r.provider,
                    status=r.status,
                    response_code=r.response_code,
                    sanitized_error_code=r.sanitized_error_code,
                    sanitized_error_detail=r.sanitized_error_detail,
                    duration_ms=r.duration_ms,
                    attempted_at=r.attempted_at,
                )
                for r in rows
            ],
        )

    @staticmethod
    async def retry_admin_outbox_message(
        session: AsyncSession,
        *,
        message_id: str,
        actor_subject: str,
        actor_user_id: str | None,
    ) -> AdminEmailRetryResponseSchema:
        repo = EmailDeliveryRepository(session)
        row = await repo.get_outbox_by_message_id(message_id)
        if row is None:
            row = await repo.get_outbox_by_id(message_id)
        if row is None:
            raise GatewayException(
                "Outbox message not found.", status_code=404, error_code="not_found"
            )
        if row.status in {"SUBMITTED", "DELIVERY_CONFIRMED"}:
            raise GatewayException(
                "Message has already been submitted and cannot be re-queued.",
                status_code=409,
                error_code="conflict",
            )
        row.status = "QUEUED"
        row.failed_at = None
        row.locked_at = None
        row.locked_by = None
        row.next_retry_at = _utcnow()
        row.last_error_code = None
        row.last_error_summary = "Manually re-queued by platform administrator."
        if row.attempts >= row.max_attempts:
            row.max_attempts = row.attempts + 1
        await session.flush()

        await _audit(
            session,
            organization_id=row.organization_id,
            action="saas.admin.email_requeued",
            target_type="email_outbox",
            target_id=row.id,
            actor_subject=actor_subject,
            actor_user_id=actor_user_id,
            detail=f"Manually re-queued outbox message '{row.message_id}' ({row.email_type}).",
        )
        return AdminEmailRetryResponseSchema(
            requeued=True,
            message_id=row.message_id,
            status=row.status,
            detail="Outbox message re-queued for next worker cycle.",
        )
