"""Async repository layer for Phase 16 pricing versions, invoices, adjustments, sandbox transactions, and webhooks."""

from datetime import datetime, timezone

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.billing import (
    BillingAdjustmentRecord,
    BillingPricingVersionRecord,
    BillingWebhookEventRecord,
    PaymentTransactionRecord,
)
from app.models.saas import BillingInvoiceRecord


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class BillingRepository:
    """Tenant-scoped persistence for invoices, pricing versions, and adjustments."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def list_pricing_versions(
        self, *, include_inactive: bool = False
    ) -> list[BillingPricingVersionRecord]:
        stmt = select(BillingPricingVersionRecord)
        if not include_inactive:
            stmt = stmt.where(BillingPricingVersionRecord.is_active.is_(True))
        stmt = stmt.order_by(
            BillingPricingVersionRecord.effective_from.desc(),
            BillingPricingVersionRecord.created_at.desc(),
        )
        return list((await self.session.execute(stmt)).scalars().all())

    async def get_pricing_version_by_id(
        self, version_id: str
    ) -> BillingPricingVersionRecord | None:
        return (
            await self.session.execute(
                select(BillingPricingVersionRecord).where(
                    BillingPricingVersionRecord.id == version_id
                )
            )
        ).scalar_one_or_none()

    async def get_pricing_version_by_tag(
        self, version_tag: str
    ) -> BillingPricingVersionRecord | None:
        return (
            await self.session.execute(
                select(BillingPricingVersionRecord).where(
                    BillingPricingVersionRecord.version_tag == version_tag
                )
            )
        ).scalar_one_or_none()

    async def resolve_effective_pricing(
        self, *, plan_slug: str, as_of: datetime | None = None
    ) -> BillingPricingVersionRecord | None:
        """Select the latest active pricing version matching plan_slug (or default plan_slug IS NULL)."""
        ref_time = as_of or _utcnow()
        stmt = (
            select(BillingPricingVersionRecord)
            .where(
                BillingPricingVersionRecord.is_active.is_(True),
                or_(
                    BillingPricingVersionRecord.plan_slug == plan_slug,
                    BillingPricingVersionRecord.plan_slug.is_(None),
                ),
                BillingPricingVersionRecord.effective_from <= ref_time,
                or_(
                    BillingPricingVersionRecord.effective_until.is_(None),
                    BillingPricingVersionRecord.effective_until > ref_time,
                ),
            )
            .order_by(
                # Exact plan match precedes generic fallback
                BillingPricingVersionRecord.plan_slug.is_(None).asc(),
                BillingPricingVersionRecord.effective_from.desc(),
                BillingPricingVersionRecord.created_at.desc(),
            )
            .limit(1)
        )
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def get_invoice_by_id(
        self, organization_id: str, invoice_id: str, *, lock_row: bool = False
    ) -> BillingInvoiceRecord | None:
        stmt = select(BillingInvoiceRecord).where(
            BillingInvoiceRecord.id == invoice_id,
            BillingInvoiceRecord.organization_id == organization_id,
        )
        if lock_row:
            stmt = stmt.with_for_update()
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def get_invoice_any_org(
        self, invoice_id: str, *, lock_row: bool = False
    ) -> BillingInvoiceRecord | None:
        stmt = select(BillingInvoiceRecord).where(BillingInvoiceRecord.id == invoice_id)
        if lock_row:
            stmt = stmt.with_for_update()
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def get_invoice_by_idempotency(
        self, organization_id: str, idempotency_key: str
    ) -> BillingInvoiceRecord | None:
        stmt = select(BillingInvoiceRecord).where(
            BillingInvoiceRecord.organization_id == organization_id,
            BillingInvoiceRecord.idempotency_key == idempotency_key,
        )
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def get_active_invoice_for_period(
        self, organization_id: str, period_key: str
    ) -> BillingInvoiceRecord | None:
        stmt = (
            select(BillingInvoiceRecord)
            .where(
                BillingInvoiceRecord.organization_id == organization_id,
                BillingInvoiceRecord.billing_period_key == period_key,
                BillingInvoiceRecord.status != "VOID",
            )
            .order_by(BillingInvoiceRecord.created_at.desc())
            .limit(1)
        )
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def list_invoices(
        self,
        organization_id: str,
        *,
        status_filter: str | None = None,
        limit: int = 25,
        offset: int = 0,
    ) -> tuple[list[BillingInvoiceRecord], int]:
        cond = BillingInvoiceRecord.organization_id == organization_id
        if status_filter:
            cond = cond & (BillingInvoiceRecord.status == status_filter)
        total = int(
            (await self.session.execute(select(func.count(BillingInvoiceRecord.id)).where(cond))).scalar_one()
        )
        rows = list(
            (
                await self.session.execute(
                    select(BillingInvoiceRecord)
                    .where(cond)
                    .order_by(BillingInvoiceRecord.created_at.desc())
                    .limit(limit)
                    .offset(offset)
                )
            )
            .scalars()
            .all()
        )
        return rows, total

    async def list_adjustments(self, invoice_id: str) -> list[BillingAdjustmentRecord]:
        stmt = (
            select(BillingAdjustmentRecord)
            .where(BillingAdjustmentRecord.invoice_id == invoice_id)
            .order_by(BillingAdjustmentRecord.created_at.asc())
        )
        return list((await self.session.execute(stmt)).scalars().all())


class PaymentTransactionRepository:
    """Tenant-scoped persistence for sandbox payment transactions and webhooks."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_by_idempotency(
        self, organization_id: str, idempotency_key: str
    ) -> PaymentTransactionRecord | None:
        stmt = select(PaymentTransactionRecord).where(
            PaymentTransactionRecord.organization_id == organization_id,
            PaymentTransactionRecord.idempotency_key == idempotency_key,
        )
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def get_by_reference(
        self, payment_reference: str
    ) -> PaymentTransactionRecord | None:
        stmt = select(PaymentTransactionRecord).where(
            PaymentTransactionRecord.payment_reference == payment_reference
        )
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def list_by_invoice(self, invoice_id: str) -> list[PaymentTransactionRecord]:
        stmt = (
            select(PaymentTransactionRecord)
            .where(PaymentTransactionRecord.invoice_id == invoice_id)
            .order_by(PaymentTransactionRecord.created_at.desc())
        )
        return list((await self.session.execute(stmt)).scalars().all())

    async def list_by_org(
        self,
        organization_id: str,
        *,
        limit: int = 25,
        offset: int = 0,
    ) -> tuple[list[PaymentTransactionRecord], int]:
        cond = PaymentTransactionRecord.organization_id == organization_id
        total = int(
            (await self.session.execute(select(func.count(PaymentTransactionRecord.id)).where(cond))).scalar_one()
        )
        rows = list(
            (
                await self.session.execute(
                    select(PaymentTransactionRecord)
                    .where(cond)
                    .order_by(PaymentTransactionRecord.created_at.desc())
                    .limit(limit)
                    .offset(offset)
                )
            )
            .scalars()
            .all()
        )
        return rows, total

    async def get_webhook_by_event_id(
        self, event_id: str
    ) -> BillingWebhookEventRecord | None:
        return (
            await self.session.execute(
                select(BillingWebhookEventRecord).where(
                    BillingWebhookEventRecord.event_id == event_id
                )
            )
        ).scalar_one_or_none()
