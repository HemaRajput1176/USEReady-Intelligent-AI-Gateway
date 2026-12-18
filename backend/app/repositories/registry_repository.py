"""Async SQLAlchemy 2.0 repository for dynamic providers, models, discovery, and quotas."""

from datetime import datetime, timedelta, timezone

from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.registry import (
    DiscoveryRunRecord,
    ModelRecord,
    ProviderRecord,
    QuotaStateRecord,
)


class RegistryRepository:
    """Data-access layer for the database-driven gateway registry."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def list_providers(self) -> list[ProviderRecord]:
        stmt = select(ProviderRecord).order_by(ProviderRecord.display_name.asc())
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def list_enabled_providers(self) -> list[ProviderRecord]:
        stmt = (
            select(ProviderRecord)
            .where(ProviderRecord.is_enabled.is_(True))
            .order_by(ProviderRecord.display_name.asc())
        )
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def get_models_for_provider(self, provider_id: str) -> list[ModelRecord]:
        stmt = (
            select(ModelRecord)
            .where(ModelRecord.provider_id == provider_id)
            .order_by(ModelRecord.model_id.asc())
        )
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def list_models(
        self,
        *,
        provider_slug: str | None = None,
        verification_status: str | None = None,
        include_deprecated: bool = True,
    ) -> list[tuple[ModelRecord, str]]:
        stmt = select(ModelRecord, ProviderRecord.slug).join(
            ProviderRecord, ModelRecord.provider_id == ProviderRecord.id
        )
        conditions: list[object] = []
        if provider_slug:
            conditions.append(ProviderRecord.slug == provider_slug)
        if verification_status:
            conditions.append(ModelRecord.verification_status == verification_status)
        if not include_deprecated:
            conditions.append(ModelRecord.is_deprecated.is_(False))
        if conditions:
            stmt = stmt.where(and_(*conditions))
        stmt = stmt.order_by(ProviderRecord.slug.asc(), ModelRecord.model_id.asc())
        result = await self.session.execute(stmt)
        return [(row[0], row[1]) for row in result.all()]

    async def list_discovery_runs(
        self,
        *,
        limit: int = 50,
        offset: int = 0,
        provider_slug: str | None = None,
        status: str | None = None,
    ) -> tuple[list[DiscoveryRunRecord], int]:
        conditions: list[object] = []
        if provider_slug:
            conditions.append(DiscoveryRunRecord.provider_slug == provider_slug)
        if status:
            conditions.append(DiscoveryRunRecord.status == status)

        count_stmt = select(func.count(DiscoveryRunRecord.id))
        data_stmt = (
            select(DiscoveryRunRecord)
            .order_by(DiscoveryRunRecord.started_at.desc())
            .limit(limit)
            .offset(offset)
        )
        if conditions:
            where_clause = and_(*conditions)
            count_stmt = count_stmt.where(where_clause)
            data_stmt = data_stmt.where(where_clause)

        total = int((await self.session.execute(count_stmt)).scalar_one())
        rows = list((await self.session.execute(data_stmt)).scalars().all())
        return rows, total

    async def list_quota_states(self) -> list[tuple[QuotaStateRecord, ProviderRecord]]:
        stmt = (
            select(QuotaStateRecord, ProviderRecord)
            .join(ProviderRecord, QuotaStateRecord.provider_id == ProviderRecord.id)
            .order_by(ProviderRecord.display_name.asc())
        )
        result = await self.session.execute(stmt)
        return [(row[0], row[1]) for row in result.all()]

    async def find_model_providers(
        self, model_id: str
    ) -> list[tuple[ProviderRecord, ModelRecord, QuotaStateRecord | None]]:
        """Resolve non-deprecated model records with their provider and quota state."""
        stmt = (
            select(ProviderRecord, ModelRecord, QuotaStateRecord)
            .join(ModelRecord, ModelRecord.provider_id == ProviderRecord.id)
            .outerjoin(QuotaStateRecord, QuotaStateRecord.provider_id == ProviderRecord.id)
            .where(ModelRecord.model_id == model_id, ModelRecord.is_deprecated.is_(False))
            .order_by(ProviderRecord.display_name.asc())
        )
        result = await self.session.execute(stmt)
        return [(row[0], row[1], row[2]) for row in result.all()]

    async def apply_discovery_sync(
        self,
        *,
        provider: ProviderRecord,
        trigger_type: str,
        status: str,
        started_at: datetime,
        completed_at: datetime,
        added_specs: list[dict[str, object]],
        updated_specs: list[dict[str, object]],
        deprecated_model_ids: list[str],
        error_message: str | None = None,
    ) -> DiscoveryRunRecord:
        """Persist non-destructive discovery updates and record a DiscoveryRunRecord."""
        now = completed_at or datetime.now(timezone.utc)
        existing_models = await self.get_models_for_provider(provider.id)
        by_model_id = {m.model_id: m for m in existing_models}

        provider.last_discovery_at = now

        if status == "completed":
            provider.last_successful_sync_at = now
            provider.last_error = None
            if provider.status in {"discovered", "configured", "unavailable"}:
                provider.status = "available"

            for spec in added_specs:
                model_id = str(spec["model_id"])
                if model_id in by_model_id:
                    continue
                is_avail = bool(spec.get("is_available", True))
                self.session.add(
                    ModelRecord(
                        provider_id=provider.id,
                        model_id=model_id,
                        display_name=spec.get("display_name"),  # type: ignore[arg-type]
                        capabilities=spec.get("capabilities") or {},  # type: ignore[arg-type]
                        context_window=spec.get("context_window"),  # type: ignore[arg-type]
                        max_output_tokens=spec.get("max_output_tokens"),  # type: ignore[arg-type]
                        is_available=is_avail,
                        is_deprecated=False,
                        verification_status="available" if is_avail else "unavailable",
                        source=str(spec.get("source") or "api_catalog"),
                        supports_streaming=spec.get("supports_streaming"),  # type: ignore[arg-type]
                        supports_tools=spec.get("supports_tools"),  # type: ignore[arg-type]
                        input_modalities=spec.get("input_modalities"),  # type: ignore[arg-type]
                        output_modalities=spec.get("output_modalities"),  # type: ignore[arg-type]
                        metadata_hash=spec.get("metadata_hash"),  # type: ignore[arg-type]
                        last_verified_at=now,
                    )
                )

            for spec in updated_specs:
                model_id = str(spec["model_id"])
                rec = by_model_id.get(model_id)
                if rec is None:
                    continue
                is_avail = bool(spec.get("is_available", True))
                rec.display_name = spec.get("display_name")  # type: ignore[assignment]
                rec.capabilities = spec.get("capabilities") or {}  # type: ignore[assignment]
                rec.context_window = spec.get("context_window")  # type: ignore[assignment]
                rec.max_output_tokens = spec.get("max_output_tokens")  # type: ignore[assignment]
                rec.is_available = is_avail
                rec.is_deprecated = False
                rec.verification_status = "available" if is_avail else "unavailable"
                rec.source = str(spec.get("source") or rec.source)
                rec.supports_streaming = spec.get("supports_streaming")  # type: ignore[assignment]
                rec.supports_tools = spec.get("supports_tools")  # type: ignore[assignment]
                rec.input_modalities = spec.get("input_modalities")  # type: ignore[assignment]
                rec.output_modalities = spec.get("output_modalities")  # type: ignore[assignment]
                rec.metadata_hash = spec.get("metadata_hash")  # type: ignore[assignment]
                rec.last_verified_at = now

            for dep_id in deprecated_model_ids:
                rec = by_model_id.get(dep_id)
                if rec is None:
                    continue
                rec.is_deprecated = True
                rec.is_available = False
                rec.verification_status = "deprecated"
                rec.last_verified_at = now
        elif status == "failed":
            provider.last_error = error_message
            # Non-destructive: preserve existing models; mark verification_status as discovery_failed
            for rec in existing_models:
                if not rec.is_deprecated:
                    rec.verification_status = "discovery_failed"

        run = DiscoveryRunRecord(
            provider_id=provider.id,
            provider_slug=provider.slug,
            trigger_type=trigger_type,
            status=status,
            models_added=len(added_specs),
            models_updated=len(updated_specs),
            models_removed=0,
            models_deprecated=len(deprecated_model_ids),
            error_message=error_message,
            started_at=started_at,
            completed_at=now,
        )
        self.session.add(run)
        await self.session.flush()
        return run

    async def record_provider_usage(
        self,
        *,
        provider_slug: str,
        provider_id: str | None = None,
        increment_request: bool = True,
        prompt_tokens: int | None = None,
        completion_tokens: int | None = None,
        actual_cost_usd: float | None = None,
        mark_exhausted: bool = False,
        reset_after_seconds: float | None = None,
        now: datetime | None = None,
    ) -> QuotaStateRecord | None:
        """Persist real provider request/token/quota state into QuotaStateRecord."""
        current_time = now or datetime.now(timezone.utc)
        stmt = select(ProviderRecord).where(ProviderRecord.slug == provider_slug)
        if provider_id:
            stmt = select(ProviderRecord).where(ProviderRecord.id == provider_id)
        provider = (await self.session.execute(stmt)).scalar_one_or_none()
        if provider is None:
            return None

        quota_stmt = select(QuotaStateRecord).where(
            QuotaStateRecord.provider_id == provider.id
        )
        quota = (await self.session.execute(quota_stmt)).scalar_one_or_none()
        if quota is None:
            quota = QuotaStateRecord(
                provider_id=provider.id,
                monthly_budget_usd=0.0,
                estimated_monthly_spend_usd=0.0,
                requests_today=0,
                prompt_tokens_total=0,
                completion_tokens_total=0,
                free_quota_exhausted=False,
            )
            self.session.add(quota)

        if quota.quota_reset_at is not None:
            reset_at = (
                quota.quota_reset_at.replace(tzinfo=timezone.utc)
                if quota.quota_reset_at.tzinfo is None
                else quota.quota_reset_at
            )
            if reset_at <= current_time:
                quota.free_quota_exhausted = False
                quota.requests_today = 0
                quota.quota_reset_at = None

        if increment_request:
            quota.requests_today += 1
        if prompt_tokens is not None and prompt_tokens > 0:
            quota.prompt_tokens_total += prompt_tokens
        if completion_tokens is not None and completion_tokens > 0:
            quota.completion_tokens_total += completion_tokens
        if actual_cost_usd is not None and actual_cost_usd > 0:
            quota.estimated_monthly_spend_usd += actual_cost_usd

        if mark_exhausted:
            quota.free_quota_exhausted = True
            if reset_after_seconds is not None and reset_after_seconds > 0:
                quota.quota_reset_at = current_time + timedelta(
                    seconds=reset_after_seconds
                )
            elif quota.quota_reset_at is None:
                quota.quota_reset_at = (
                    current_time + timedelta(days=1)
                ).replace(hour=0, minute=0, second=0, microsecond=0)
        elif (
            provider.daily_request_limit is not None
            and provider.daily_request_limit > 0
            and quota.requests_today >= provider.daily_request_limit
        ):
            quota.free_quota_exhausted = True
            if quota.quota_reset_at is None:
                quota.quota_reset_at = (
                    current_time + timedelta(days=1)
                ).replace(hour=0, minute=0, second=0, microsecond=0)

        await self.session.flush()
        return quota

    async def ensure_provider_standby(
        self,
        *,
        slug: str,
        display_name: str,
        provider_type: str,
        adapter_type: str,
        protocol: str,
        base_url: str,
        auth_required: bool,
        credential_env_var: str | None,
        free_tier_eligible: bool,
        requires_billing: bool,
        verified_quota_info: str,
        rpm_limit: int | None,
        tpm_limit: int | None,
        daily_request_limit: int | None,
        discovery_source_type: str,
        discovery_url: str | None,
        default_models: list[str],
        is_enabled: bool = False,
        status: str = "configured",
    ) -> ProviderRecord:
        """Idempotently register a standby provider, QuotaStateRecord, and catalog entries."""
        stmt = select(ProviderRecord).where(ProviderRecord.slug == slug)
        provider = (await self.session.execute(stmt)).scalar_one_or_none()
        if provider is None:
            provider = ProviderRecord(
                slug=slug,
                display_name=display_name,
                provider_type=provider_type,
                adapter_type=adapter_type,
                protocol=protocol,
                base_url=base_url,
                auth_required=auth_required,
                credential_env_var=credential_env_var,
                free_tier_eligible=free_tier_eligible,
                requires_billing=requires_billing,
                verified_quota_info=verified_quota_info,
                pricing_input_per_1m_usd=0.0,
                pricing_output_per_1m_usd=0.0,
                rpm_limit=rpm_limit,
                tpm_limit=tpm_limit,
                daily_request_limit=daily_request_limit,
                status=status,
                is_enabled=is_enabled,
                adapter_validated=True,
                discovery_source_type=discovery_source_type,
                discovery_url=discovery_url,
            )
            self.session.add(provider)
            await self.session.flush()
        else:
            provider.base_url = base_url
            provider.verified_quota_info = verified_quota_info
            provider.rpm_limit = rpm_limit
            provider.tpm_limit = tpm_limit
            provider.daily_request_limit = daily_request_limit
            provider.discovery_url = discovery_url

        quota_stmt = select(QuotaStateRecord).where(
            QuotaStateRecord.provider_id == provider.id
        )
        if (await self.session.execute(quota_stmt)).scalar_one_or_none() is None:
            self.session.add(
                QuotaStateRecord(
                    provider_id=provider.id,
                    monthly_budget_usd=0.0,
                    estimated_monthly_spend_usd=0.0,
                    requests_today=0,
                    prompt_tokens_total=0,
                    completion_tokens_total=0,
                    free_quota_exhausted=False,
                )
            )

        existing_models = {
            m.model_id for m in await self.get_models_for_provider(provider.id)
        }
        for model_id in default_models:
            if model_id in existing_models:
                continue
            self.session.add(
                ModelRecord(
                    provider_id=provider.id,
                    model_id=model_id,
                    display_name=model_id,
                    capabilities={"chat": True},
                    is_available=False,
                    is_deprecated=False,
                    verification_status="not_verified",
                    source="manual_catalog",
                    supports_streaming=True,
                )
            )
        await self.session.flush()
        return provider
