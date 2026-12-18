"""Async repository for persistent routing policies and active policy resolution."""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.routing_policy import RoutingPolicyRecord


class RoutingPolicyRepository:
    """Data-access layer for configurable provider priority and fallback policies."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def list_policies(
        self, *, organization_id: str | None = None
    ) -> list[RoutingPolicyRecord]:
        stmt = select(RoutingPolicyRecord).order_by(RoutingPolicyRecord.updated_at.desc())
        if organization_id is not None:
            stmt = stmt.where(RoutingPolicyRecord.organization_id == organization_id)
        return list((await self.session.execute(stmt)).scalars().all())

    async def get_by_id(
        self, policy_id: str, *, organization_id: str | None = None
    ) -> RoutingPolicyRecord | None:
        stmt = select(RoutingPolicyRecord).where(RoutingPolicyRecord.id == policy_id)
        if organization_id is not None:
            stmt = stmt.where(RoutingPolicyRecord.organization_id == organization_id)
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def get_by_name(
        self, name: str, *, organization_id: str | None = None
    ) -> RoutingPolicyRecord | None:
        stmt = select(RoutingPolicyRecord).where(RoutingPolicyRecord.name == name)
        if organization_id is not None:
            stmt = stmt.where(RoutingPolicyRecord.organization_id == organization_id)
        else:
            stmt = stmt.where(RoutingPolicyRecord.organization_id.is_(None))
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def resolve_active_for_model(
        self, model_id: str, *, organization_id: str | None = None
    ) -> RoutingPolicyRecord | None:
        """Return highest-specificity active policy within tenant (or global default)."""
        stmt = (
            select(RoutingPolicyRecord)
            .where(
                RoutingPolicyRecord.is_active.is_(True),
                RoutingPolicyRecord.model_pattern.in_([model_id, "*"]),
            )
            .order_by(RoutingPolicyRecord.updated_at.desc())
        )
        if organization_id is not None:
            stmt = stmt.where(RoutingPolicyRecord.organization_id == organization_id)
        else:
            stmt = stmt.where(RoutingPolicyRecord.organization_id.is_(None))
        rows = list((await self.session.execute(stmt)).scalars().all())
        for row in rows:
            if row.model_pattern == model_id:
                return row
        return rows[0] if rows else None

    async def create_policy(
        self,
        *,
        name: str,
        model_pattern: str,
        strategy: str,
        provider_priority: list[str],
        fallback_models: list[str],
        is_active: bool,
        created_by: str,
        organization_id: str | None = None,
    ) -> RoutingPolicyRecord:
        rec = RoutingPolicyRecord(
            organization_id=organization_id,
            name=name,
            model_pattern=model_pattern,
            strategy=strategy,
            provider_priority=provider_priority,
            fallback_models=fallback_models,
            is_active=is_active,
            created_by=created_by,
        )
        self.session.add(rec)
        await self.session.flush()
        return rec

    async def delete_policy(
        self, policy_id: str, *, organization_id: str | None = None
    ) -> RoutingPolicyRecord | None:
        rec = await self.get_by_id(policy_id, organization_id=organization_id)
        if rec is None:
            return None
        await self.session.delete(rec)
        await self.session.flush()
        return rec
