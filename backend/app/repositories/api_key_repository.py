"""Async repository for virtual API key lifecycle and admin audit history."""

from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.api_key import ApiKeyRecord
from app.models.audit import AdminAuditLog


class ApiKeyRepository:
    """Data-access layer for virtual API keys (never returns raw key digests in API schemas)."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create_key(
        self,
        *,
        name: str,
        key_hash: str,
        key_prefix: str,
        role: str,
        created_by: str,
        rpm_limit: int | None = None,
        tpm_limit: int | None = None,
        expires_at: datetime | None = None,
        organization_id: str | None = None,
        description: str | None = None,
        scopes: list[str] | None = None,
        created_by_user_id: str | None = None,
    ) -> ApiKeyRecord:
        record = ApiKeyRecord(
            key_id=f"key_{key_hash[:12]}",
            organization_id=organization_id,
            name=name,
            description=description,
            key_hash=key_hash,
            key_prefix=key_prefix,
            role=role,
            scopes=scopes,
            is_active=True,
            rpm_limit=rpm_limit,
            tpm_limit=tpm_limit,
            created_by=created_by,
            created_by_user_id=created_by_user_id,
            expires_at=expires_at,
        )
        self.session.add(record)
        await self.session.flush()
        return record

    async def find_active_by_hash(
        self, key_hash: str, *, now: datetime | None = None
    ) -> ApiKeyRecord | None:
        stmt = select(ApiKeyRecord).where(
            ApiKeyRecord.key_hash == key_hash,
            ApiKeyRecord.is_active.is_(True),
        )
        rec = (await self.session.execute(stmt)).scalar_one_or_none()
        if rec is None:
            return None
        current_time = now or datetime.now(timezone.utc)
        if rec.expires_at is not None:
            exp = (
                rec.expires_at.replace(tzinfo=timezone.utc)
                if rec.expires_at.tzinfo is None
                else rec.expires_at
            )
            if exp <= current_time:
                return None
        rec.last_used_at = current_time
        await self.session.flush()
        return rec

    async def any_keys_exist(self) -> bool:
        count = int(
            (await self.session.execute(select(func.count(ApiKeyRecord.id)))).scalar_one()
        )
        return count > 0

    async def any_active_admin_keys_exist(self, *, now: datetime | None = None) -> bool:
        """Return True if at least one non-revoked, non-expired admin virtual key exists."""
        current_time = now or datetime.now(timezone.utc)
        stmt = select(ApiKeyRecord.expires_at).where(
            ApiKeyRecord.role == "admin",
            ApiKeyRecord.is_active.is_(True),
        )
        rows = (await self.session.execute(stmt)).all()
        for (expires_at,) in rows:
            if expires_at is None:
                return True
            exp = (
                expires_at.replace(tzinfo=timezone.utc)
                if expires_at.tzinfo is None
                else expires_at
            )
            if exp > current_time:
                return True
        return False

    async def list_keys(
        self,
        *,
        include_revoked: bool = True,
        limit: int = 100,
        organization_id: str | None = None,
    ) -> list[ApiKeyRecord]:
        stmt = select(ApiKeyRecord).order_by(ApiKeyRecord.created_at.desc()).limit(limit)
        if not include_revoked:
            stmt = stmt.where(ApiKeyRecord.is_active.is_(True))
        if organization_id is not None:
            stmt = stmt.where(ApiKeyRecord.organization_id == organization_id)
        return list((await self.session.execute(stmt)).scalars().all())

    async def revoke_key(
        self,
        *,
        key_id: str,
        revoked_by: str,
        organization_id: str | None = None,
    ) -> ApiKeyRecord | None:
        stmt = select(ApiKeyRecord).where(ApiKeyRecord.key_id == key_id)
        if organization_id is not None:
            stmt = stmt.where(ApiKeyRecord.organization_id == organization_id)
        rec = (await self.session.execute(stmt)).scalar_one_or_none()
        if rec is None:
            return None
        if rec.is_active:
            rec.is_active = False
            rec.revoked_at = datetime.now(timezone.utc)
            rec.revoked_by = revoked_by
            await self.session.flush()
        return rec

    async def list_audit_logs(
        self,
        *,
        limit: int = 50,
        offset: int = 0,
        organization_id: str | None = None,
    ) -> tuple[list[AdminAuditLog], int]:
        count_stmt = select(func.count(AdminAuditLog.id))
        stmt = (
            select(AdminAuditLog)
            .order_by(AdminAuditLog.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
        if organization_id is not None:
            count_stmt = count_stmt.where(AdminAuditLog.organization_id == organization_id)
            stmt = stmt.where(AdminAuditLog.organization_id == organization_id)
        total = int((await self.session.execute(count_stmt)).scalar_one())
        rows = list((await self.session.execute(stmt)).scalars().all())
        return rows, total
