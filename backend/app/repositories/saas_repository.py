"""Async SQLAlchemy 2.0 repository for Phase 12 multi-tenant organizations, RBAC, BYOK, plans, and billing readiness."""

from datetime import datetime, timedelta, timezone
import re

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.api_key import ApiKeyRecord
from app.models.audit import AdminAuditLog
from app.models.observability import GatewayRequest
from app.models.saas import (
    DEFAULT_SAAS_PLANS,
    SYSTEM_ORGANIZATION_ROLES,
    BillingInvoiceRecord,
    OrganizationInvitationRecord,
    OrganizationMemberRecord,
    OrganizationRecord,
    OrganizationRoleRecord,
    OrganizationSubscriptionHistoryRecord,
    OrganizationSubscriptionRecord,
    OrganizationUsageLedgerRecord,
    OrganizationUsagePeriodRecord,
    SaasPlanRecord,
    TenantProviderConfigRecord,
    TenantSettingsRecord,
    UserRecord,
    UserSessionRecord,
)
from app.services.usage_quota_service import utc_month_bounds


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def slugify_org_name(value: str) -> str:
    cleaned = re.sub(r"[^a-z0-9]+", "-", value.strip().lower()).strip("-")
    return cleaned[:64] or "org"


class SaasRepository:
    """Tenant-aware data-access layer enforcing organization isolation."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def ensure_system_seeds(self) -> None:
        """Idempotently seed system organization roles and configurable SaaS plans."""
        existing_roles = {
            r.slug: r
            for r in (await self.session.execute(select(OrganizationRoleRecord))).scalars().all()
        }
        for slug, meta in SYSTEM_ORGANIZATION_ROLES.items():
            if slug not in existing_roles:
                self.session.add(
                    OrganizationRoleRecord(
                        slug=slug,
                        display_name=str(meta["display_name"]),
                        description=str(meta["description"]),
                        permissions=list(meta["permissions"]),  # type: ignore[arg-type]
                        is_system=True,
                    )
                )

        existing_plans = {
            p.slug: p
            for p in (await self.session.execute(select(SaasPlanRecord))).scalars().all()
        }
        for spec in DEFAULT_SAAS_PLANS:
            slug = str(spec["slug"])
            if slug not in existing_plans:
                self.session.add(SaasPlanRecord(**spec))
            else:
                plan_rec = existing_plans[slug]
                if not getattr(plan_rec, "feature_flags", None):
                    plan_rec.feature_flags = dict(spec["feature_flags"])  # type: ignore[arg-type]
                if not getattr(plan_rec, "description", ""):
                    plan_rec.description = str(spec["description"])
                if getattr(plan_rec, "max_concurrent_requests", None) is None:
                    plan_rec.max_concurrent_requests = int(spec["max_concurrent_requests"])  # type: ignore[arg-type]

        await self.session.flush()

    # ------------------------------------------------------------------
    # Users & Revocable Sessions
    # ------------------------------------------------------------------

    async def get_user_by_email(self, email: str) -> UserRecord | None:
        stmt = select(UserRecord).where(UserRecord.email == email.strip().lower())
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def get_user_by_id(self, user_id: str) -> UserRecord | None:
        stmt = select(UserRecord).where(UserRecord.id == user_id)
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def count_users(self) -> int:
        return int((await self.session.execute(select(func.count(UserRecord.id)))).scalar_one())

    async def create_user(
        self,
        *,
        email: str,
        full_name: str,
        password_hash: str,
        is_platform_admin: bool = False,
        email_verification_token_hash: str | None = None,
    ) -> UserRecord:
        rec = UserRecord(
            email=email.strip().lower(),
            full_name=full_name.strip(),
            password_hash=password_hash,
            is_active=True,
            is_email_verified=False,
            is_platform_admin=is_platform_admin,
            email_verification_token_hash=email_verification_token_hash,
        )
        self.session.add(rec)
        await self.session.flush()
        return rec

    async def create_session(
        self,
        *,
        user_id: str,
        active_organization_id: str | None,
        token_jti: str,
        expires_at: datetime,
    ) -> UserSessionRecord:
        rec = UserSessionRecord(
            user_id=user_id,
            active_organization_id=active_organization_id,
            token_jti=token_jti,
            is_revoked=False,
            expires_at=expires_at,
        )
        self.session.add(rec)
        await self.session.flush()
        return rec

    async def get_active_session_by_jti(
        self, token_jti: str, *, now: datetime | None = None
    ) -> UserSessionRecord | None:
        stmt = select(UserSessionRecord).where(
            UserSessionRecord.token_jti == token_jti,
            UserSessionRecord.is_revoked.is_(False),
        )
        rec = (await self.session.execute(stmt)).scalar_one_or_none()
        if rec is None:
            return None
        current = now or _utcnow()
        exp = rec.expires_at.replace(tzinfo=timezone.utc) if rec.expires_at.tzinfo is None else rec.expires_at
        if exp <= current:
            return None
        return rec

    async def revoke_session_by_jti(self, token_jti: str) -> bool:
        stmt = select(UserSessionRecord).where(UserSessionRecord.token_jti == token_jti)
        rec = (await self.session.execute(stmt)).scalar_one_or_none()
        if rec is None:
            return False
        rec.is_revoked = True
        rec.revoked_at = _utcnow()
        await self.session.flush()
        return True

    async def revoke_all_user_sessions(self, user_id: str) -> int:
        now = _utcnow()
        res = await self.session.execute(
            update(UserSessionRecord)
            .where(
                UserSessionRecord.user_id == user_id,
                UserSessionRecord.is_revoked.is_(False),
            )
            .values(is_revoked=True, revoked_at=now)
        )
        return int(res.rowcount or 0)

    # ------------------------------------------------------------------
    # Organizations, Memberships, Roles & Invitations
    # ------------------------------------------------------------------

    async def get_organization_by_id(self, organization_id: str) -> OrganizationRecord | None:
        stmt = select(OrganizationRecord).where(OrganizationRecord.id == organization_id)
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def get_organization_by_slug(self, slug: str) -> OrganizationRecord | None:
        stmt = select(OrganizationRecord).where(OrganizationRecord.slug == slug)
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def create_organization_with_owner(
        self,
        *,
        name: str,
        slug: str | None,
        owner_user: UserRecord,
    ) -> tuple[OrganizationRecord, OrganizationMemberRecord]:
        await self.ensure_system_seeds()
        base_slug = slugify_org_name(slug or name)
        candidate = base_slug
        suffix = 1
        while await self.get_organization_by_slug(candidate) is not None:
            suffix += 1
            candidate = f"{base_slug[:58]}-{suffix}"

        org = OrganizationRecord(
            slug=candidate,
            name=name.strip(),
            status="active",
            created_by_user_id=owner_user.id,
        )
        self.session.add(org)
        await self.session.flush()

        member = OrganizationMemberRecord(
            organization_id=org.id,
            user_id=owner_user.id,
            role_slug="org_owner",
            is_active=True,
        )
        self.session.add(member)

        settings_rec = TenantSettingsRecord(
            organization_id=org.id,
            default_fallback_model="qwen2.5:0.5b",
            enforce_zero_paid=True,
            log_retention_days=30,
            allowed_providers=[],
        )
        self.session.add(settings_rec)

        free_plan = (
            await self.session.execute(
                select(SaasPlanRecord).where(SaasPlanRecord.slug == "free")
            )
        ).scalar_one()
        _, month_start, month_end = utc_month_bounds()
        sub = OrganizationSubscriptionRecord(
            organization_id=org.id,
            plan_id=free_plan.id,
            status="active",
            billing_mode="zero_cost_sandbox",
            current_period_start=month_start,
            current_period_end=month_end,
            effective_at=_utcnow(),
        )
        self.session.add(sub)
        await self.session.flush()
        return org, member

    async def get_membership(
        self, organization_id: str, user_id: str
    ) -> OrganizationMemberRecord | None:
        stmt = select(OrganizationMemberRecord).where(
            OrganizationMemberRecord.organization_id == organization_id,
            OrganizationMemberRecord.user_id == user_id,
            OrganizationMemberRecord.is_active.is_(True),
        )
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def list_user_organizations(
        self, user_id: str
    ) -> list[tuple[OrganizationRecord, OrganizationMemberRecord]]:
        stmt = (
            select(OrganizationRecord, OrganizationMemberRecord)
            .join(
                OrganizationMemberRecord,
                OrganizationMemberRecord.organization_id == OrganizationRecord.id,
            )
            .where(
                OrganizationMemberRecord.user_id == user_id,
                OrganizationMemberRecord.is_active.is_(True),
                OrganizationRecord.status == "active",
            )
            .order_by(OrganizationRecord.created_at.asc())
        )
        rows = (await self.session.execute(stmt)).all()
        return [(r[0], r[1]) for r in rows]

    async def list_org_members(
        self, organization_id: str
    ) -> list[tuple[OrganizationMemberRecord, UserRecord]]:
        stmt = (
            select(OrganizationMemberRecord, UserRecord)
            .join(UserRecord, UserRecord.id == OrganizationMemberRecord.user_id)
            .where(OrganizationMemberRecord.organization_id == organization_id)
            .order_by(OrganizationMemberRecord.joined_at.asc())
        )
        rows = (await self.session.execute(stmt)).all()
        return [(r[0], r[1]) for r in rows]

    async def create_invitation(
        self,
        *,
        organization_id: str,
        email: str,
        role_slug: str,
        invited_by_user_id: str,
        token_hash: str,
        delivery_status: str = "pending_email_provider",
        ttl_days: int = 7,
        outbox_message_id: str | None = None,
    ) -> OrganizationInvitationRecord:
        rec = OrganizationInvitationRecord(
            organization_id=organization_id,
            email=email.strip().lower(),
            role_slug=role_slug,
            invited_by_user_id=invited_by_user_id,
            token_hash=token_hash,
            status="pending",
            delivery_status=delivery_status,
            outbox_message_id=outbox_message_id,
            expires_at=_utcnow() + timedelta(days=max(1, ttl_days)),
        )
        self.session.add(rec)
        await self.session.flush()
        return rec

    async def get_invitation_by_id(
        self, organization_id: str, invitation_id: str
    ) -> OrganizationInvitationRecord | None:
        stmt = select(OrganizationInvitationRecord).where(
            OrganizationInvitationRecord.id == invitation_id,
            OrganizationInvitationRecord.organization_id == organization_id,
        )
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def get_pending_invitation_for_org_email(
        self, organization_id: str, email: str
    ) -> OrganizationInvitationRecord | None:
        stmt = select(OrganizationInvitationRecord).where(
            OrganizationInvitationRecord.organization_id == organization_id,
            OrganizationInvitationRecord.email == email.strip().lower(),
            OrganizationInvitationRecord.status == "pending",
        )
        rows = list((await self.session.execute(stmt)).scalars().all())
        now = _utcnow()
        for rec in rows:
            exp = (
                rec.expires_at.replace(tzinfo=timezone.utc)
                if rec.expires_at.tzinfo is None
                else rec.expires_at
            )
            if exp <= now:
                rec.status = "expired"
            else:
                return rec
        await self.session.flush()
        return None

    async def consume_invitation_atomically(self, invitation_id: str) -> bool:
        now = _utcnow()
        res = await self.session.execute(
            update(OrganizationInvitationRecord)
            .where(
                OrganizationInvitationRecord.id == invitation_id,
                OrganizationInvitationRecord.status == "pending",
                OrganizationInvitationRecord.expires_at > now,
            )
            .values(status="accepted", accepted_at=now)
            .execution_options(synchronize_session=False)
        )
        return int(res.rowcount or 0) == 1

    async def list_invitations(
        self, organization_id: str
    ) -> list[OrganizationInvitationRecord]:
        stmt = (
            select(OrganizationInvitationRecord)
            .where(OrganizationInvitationRecord.organization_id == organization_id)
            .order_by(OrganizationInvitationRecord.created_at.desc())
        )
        return list((await self.session.execute(stmt)).scalars().all())

    async def get_pending_invitation_by_hash(
        self, token_hash: str
    ) -> OrganizationInvitationRecord | None:
        stmt = select(OrganizationInvitationRecord).where(
            OrganizationInvitationRecord.token_hash == token_hash,
            OrganizationInvitationRecord.status == "pending",
        )
        rec = (await self.session.execute(stmt)).scalar_one_or_none()
        if rec is None:
            return None
        exp = rec.expires_at.replace(tzinfo=timezone.utc) if rec.expires_at.tzinfo is None else rec.expires_at
        if exp <= _utcnow():
            rec.status = "expired"
            await self.session.flush()
            return None
        return rec

    # ------------------------------------------------------------------
    # Tenant Settings & Tenant Provider BYOK Configs
    # ------------------------------------------------------------------

    async def get_tenant_settings(
        self, organization_id: str
    ) -> TenantSettingsRecord | None:
        stmt = select(TenantSettingsRecord).where(
            TenantSettingsRecord.organization_id == organization_id
        )
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def list_tenant_providers(
        self, organization_id: str
    ) -> list[TenantProviderConfigRecord]:
        stmt = (
            select(TenantProviderConfigRecord)
            .where(TenantProviderConfigRecord.organization_id == organization_id)
            .order_by(
                TenantProviderConfigRecord.priority.asc(),
                TenantProviderConfigRecord.provider_slug.asc(),
            )
        )
        return list((await self.session.execute(stmt)).scalars().all())

    async def get_tenant_provider_by_id(
        self, organization_id: str, config_id: str
    ) -> TenantProviderConfigRecord | None:
        stmt = select(TenantProviderConfigRecord).where(
            TenantProviderConfigRecord.id == config_id,
            TenantProviderConfigRecord.organization_id == organization_id,
        )
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def get_tenant_provider_by_slug(
        self, organization_id: str, provider_slug: str
    ) -> TenantProviderConfigRecord | None:
        stmt = select(TenantProviderConfigRecord).where(
            TenantProviderConfigRecord.provider_slug == provider_slug,
            TenantProviderConfigRecord.organization_id == organization_id,
        )
        return (await self.session.execute(stmt)).scalar_one_or_none()

    # ------------------------------------------------------------------
    # Plans, Subscriptions, Entitlements & Billing Readiness
    # ------------------------------------------------------------------

    async def list_plans(self, *, include_inactive: bool = False) -> list[SaasPlanRecord]:
        await self.ensure_system_seeds()
        stmt = select(SaasPlanRecord)
        if not include_inactive:
            stmt = stmt.where(
                SaasPlanRecord.is_active.is_(True),
                SaasPlanRecord.is_public.is_(True),
            )
        stmt = stmt.order_by(SaasPlanRecord.rpm_limit.asc())
        return list((await self.session.execute(stmt)).scalars().all())

    async def get_plan_by_id(self, plan_id: str) -> SaasPlanRecord | None:
        await self.ensure_system_seeds()
        stmt = select(SaasPlanRecord).where(SaasPlanRecord.id == plan_id)
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def get_plan_by_slug(
        self, slug: str, *, active_only: bool = False
    ) -> SaasPlanRecord | None:
        await self.ensure_system_seeds()
        stmt = select(SaasPlanRecord).where(SaasPlanRecord.slug == slug)
        if active_only:
            stmt = stmt.where(SaasPlanRecord.is_active.is_(True))
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def list_subscription_history(
        self, organization_id: str, *, limit: int = 25
    ) -> list[OrganizationSubscriptionHistoryRecord]:
        stmt = (
            select(OrganizationSubscriptionHistoryRecord)
            .where(OrganizationSubscriptionHistoryRecord.organization_id == organization_id)
            .order_by(OrganizationSubscriptionHistoryRecord.created_at.desc())
            .limit(limit)
        )
        return list((await self.session.execute(stmt)).scalars().all())

    async def get_org_subscription(
        self, organization_id: str
    ) -> tuple[OrganizationSubscriptionRecord, SaasPlanRecord] | None:
        stmt = (
            select(OrganizationSubscriptionRecord, SaasPlanRecord)
            .join(SaasPlanRecord, SaasPlanRecord.id == OrganizationSubscriptionRecord.plan_id)
            .where(OrganizationSubscriptionRecord.organization_id == organization_id)
        )
        row = (await self.session.execute(stmt)).first()
        if row is None:
            return None
        return row[0], row[1]

    async def count_org_resources(
        self, organization_id: str, period_start: datetime
    ) -> dict[str, int | None]:
        members_cnt = int(
            (
                await self.session.execute(
                    select(func.count(OrganizationMemberRecord.id)).where(
                        OrganizationMemberRecord.organization_id == organization_id,
                        OrganizationMemberRecord.is_active.is_(True),
                    )
                )
            ).scalar_one()
        )
        keys_cnt = int(
            (
                await self.session.execute(
                    select(func.count(ApiKeyRecord.id)).where(
                        ApiKeyRecord.organization_id == organization_id,
                        ApiKeyRecord.is_active.is_(True),
                    )
                )
            ).scalar_one()
        )
        providers_cnt = int(
            (
                await self.session.execute(
                    select(func.count(TenantProviderConfigRecord.id)).where(
                        TenantProviderConfigRecord.organization_id == organization_id
                    )
                )
            ).scalar_one()
        )
        period_key, month_start, _ = utc_month_bounds()
        norm_period_start = (
            period_start.replace(tzinfo=timezone.utc)
            if period_start.tzinfo is None
            else period_start.astimezone(timezone.utc)
        )
        effective_start = max(norm_period_start, month_start)
        period_rec = (
            await self.session.execute(
                select(OrganizationUsagePeriodRecord).where(
                    OrganizationUsagePeriodRecord.organization_id == organization_id,
                    OrganizationUsagePeriodRecord.period_key == period_key,
                )
            )
        ).scalar_one_or_none()
        if period_rec is not None:
            req_cnt = int(period_rec.requests_used)
            tok_sum: int | None = (
                int(period_rec.total_tokens)
                if int(period_rec.total_tokens) > 0
                or int(period_rec.requests_used) > int(period_rec.unavailable_token_requests)
                else None
            )
        else:
            req_cnt = int(
                (
                    await self.session.execute(
                        select(func.count(GatewayRequest.id)).where(
                            GatewayRequest.organization_id == organization_id,
                            GatewayRequest.requested_at >= effective_start,
                        )
                    )
                ).scalar_one()
            )
            tok_sum = (
                await self.session.execute(
                    select(func.sum(GatewayRequest.total_tokens)).where(
                        GatewayRequest.organization_id == organization_id,
                        GatewayRequest.requested_at >= effective_start,
                        GatewayRequest.usage_reported.is_(True),
                    )
                )
            ).scalar_one()
            if tok_sum is not None:
                tok_sum = int(tok_sum)
        return {
            "members_count": members_cnt,
            "api_keys_count": keys_cnt,
            "provider_configs_count": providers_cnt,
            "requests_used_period": req_cnt,
            "tokens_used_period": int(tok_sum) if tok_sum is not None else None,
        }

    async def list_invoices(self, organization_id: str) -> list[BillingInvoiceRecord]:
        stmt = (
            select(BillingInvoiceRecord)
            .where(BillingInvoiceRecord.organization_id == organization_id)
            .order_by(BillingInvoiceRecord.created_at.desc())
        )
        return list((await self.session.execute(stmt)).scalars().all())

    async def get_invoice_by_idempotency(
        self, organization_id: str, idempotency_key: str
    ) -> BillingInvoiceRecord | None:
        stmt = select(BillingInvoiceRecord).where(
            BillingInvoiceRecord.organization_id == organization_id,
            BillingInvoiceRecord.idempotency_key == idempotency_key,
        )
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def list_org_audit_logs(
        self, organization_id: str, *, limit: int = 50, offset: int = 0
    ) -> tuple[list[AdminAuditLog], int]:
        total = int(
            (
                await self.session.execute(
                    select(func.count(AdminAuditLog.id)).where(
                        AdminAuditLog.organization_id == organization_id
                    )
                )
            ).scalar_one()
        )
        stmt = (
            select(AdminAuditLog)
            .where(AdminAuditLog.organization_id == organization_id)
            .order_by(AdminAuditLog.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
        rows = list((await self.session.execute(stmt)).scalars().all())
        return rows, total

    async def list_provider_audit_logs(
        self, organization_id: str, *, limit: int = 50, offset: int = 0
    ) -> tuple[list[AdminAuditLog], int]:
        cond = (
            (AdminAuditLog.organization_id == organization_id)
            & (AdminAuditLog.action.like("saas.byok_provider.%"))
        )
        total = int((await self.session.execute(select(func.count(AdminAuditLog.id)).where(cond))).scalar_one())
        stmt = (
            select(AdminAuditLog)
            .where(cond)
            .order_by(AdminAuditLog.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
        rows = list((await self.session.execute(stmt)).scalars().all())
        return rows, total

    async def list_all_organizations(self) -> list[OrganizationRecord]:
        stmt = select(OrganizationRecord).order_by(OrganizationRecord.created_at.desc())
        return list((await self.session.execute(stmt)).scalars().all())
