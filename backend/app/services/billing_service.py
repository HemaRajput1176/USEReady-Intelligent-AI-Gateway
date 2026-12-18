"""Service layer for Phase 16 subscription lifecycle, Decimal usage metering, PDF invoices, and sandbox checkout."""

from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import secrets

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.exceptions import (
    AuthenticationError,
    AuthorizationError,
    BudgetRestrictionError,
    GatewayException,
)
from app.core.logging import request_id_ctx
from app.db.redis import ensure_redis_ready
from app.models.audit import AdminAuditLog
from app.models.billing import (
    BillingAdjustmentRecord,
    BillingPricingVersionRecord,
    BillingWebhookEventRecord,
    PaymentTransactionRecord,
)
from app.models.saas import (
    BillingInvoiceRecord,
    OrganizationSubscriptionHistoryRecord,
    OrganizationUsageLedgerRecord,
)
from app.repositories.billing_repository import BillingRepository, PaymentTransactionRepository
from app.repositories.saas_repository import SaasRepository
from app.schemas.billing import (
    AdminBillingOverviewResponse,
    AdminSubscriptionLifecycleRequest,
    BillingAdjustmentCreateRequest,
    BillingAdjustmentSchema,
    BillingInvoiceDetailSchema,
    BillingInvoiceListResponse,
    BillingLineItemSchema,
    BillingOverviewResponse,
    BillingPaymentListResponse,
    InvoiceGenerateRequest,
    InvoiceStatusUpdateRequest,
    PaymentTransactionSchema,
    PricingVersionCreateRequest,
    PricingVersionSchema,
    SandboxCheckoutRequest,
    SandboxWebhookEventRequest,
    SandboxWebhookResponse,
    SubscriptionCancelRequest,
    SubscriptionChangeRequest,
    UsageBillingPreviewSchema,
)
from app.schemas.saas import EntitlementStatusSchema, SubscriptionDetailResponse
from app.services.email_service import EmailService
from app.services.entitlement_service import EntitlementEngine
from app.services.payment_provider import (
    PaymentInitiationRequest,
    resolve_payment_provider,
    verify_sandbox_webhook,
)
from app.services.pdf_invoice_service import InvoicePdfRenderer, PdfInvoiceData, fmt_money
from app.services.saas_service import SaasService
from app.services.usage_quota_service import utc_month_bounds

_DEC_0 = Decimal("0.0000")
_DEC_CENT = Decimal("0.01")
_DEC_FOUR = Decimal("0.0001")
_DEC_1000 = Decimal("1000")
_DEC_100 = Decimal("100")


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _q2(value: Decimal) -> Decimal:
    return value.quantize(_DEC_CENT, rounding=ROUND_HALF_UP)


def _q4(value: Decimal) -> Decimal:
    return value.quantize(_DEC_FOUR, rounding=ROUND_HALF_UP)


def _to_dec(raw: object, default: str = "0") -> Decimal:
    try:
        return Decimal(str(raw if raw is not None else default))
    except (InvalidOperation, ValueError):
        return Decimal(default)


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


async def _invalidate_entitlements(settings: Settings, organization_id: str) -> None:
    EntitlementEngine.invalidate(organization_id)
    try:
        client = await ensure_redis_ready(settings)
        await EntitlementEngine.bump_redis_invalidation(client, organization_id)
    except Exception:
        pass


async def _enqueue_org_billing_email(
    session: AsyncSession,
    *,
    settings: Settings,
    organization_id: str,
    email_type: str,
    metadata: dict[str, object],
    action_path: str,
) -> None:
    saas_repo = SaasRepository(session)
    org = await saas_repo.get_organization_by_id(organization_id)
    members = await saas_repo.list_org_members(organization_id)
    owner_user = next((u for m, u in members if m.role_slug == "org_owner" and m.is_active), None)
    if owner_user is None and members:
        owner_user = members[0][1]
    if owner_user is None:
        return
    await EmailService.enqueue_email(
        session,
        settings=settings,
        recipient_email=owner_user.email,
        email_type=email_type,
        recipient_user_id=owner_user.id,
        organization_id=organization_id,
        metadata={
            "recipient_name": owner_user.full_name,
            "org_name": org.name if org else organization_id,
            **metadata,
        },
        action_path=action_path,
    )


def _to_pricing_schema(rec: BillingPricingVersionRecord) -> PricingVersionSchema:
    return PricingVersionSchema(
        id=rec.id,
        version_tag=rec.version_tag,
        plan_slug=rec.plan_slug,
        currency=rec.currency,
        subscription_price=f"{_q2(Decimal(rec.subscription_price)):.2f}",
        included_requests=int(rec.included_requests),
        included_tokens=int(rec.included_tokens),
        price_per_1k_requests=str(Decimal(rec.price_per_1k_requests)),
        price_per_1k_input_tokens=str(Decimal(rec.price_per_1k_input_tokens)),
        price_per_1k_output_tokens=str(Decimal(rec.price_per_1k_output_tokens)),
        tax_rate_pct=f"{_q2(Decimal(rec.tax_rate_pct)):.2f}",
        provider_model_rates=dict(rec.provider_model_rates or {}),
        is_active=bool(rec.is_active),
        is_sandbox_catalog=bool(rec.is_sandbox_catalog),
        effective_from=rec.effective_from,
        effective_until=rec.effective_until,
        created_at=rec.created_at,
    )


def _to_tx_schema(tx: PaymentTransactionRecord) -> PaymentTransactionSchema:
    return PaymentTransactionSchema(
        id=tx.id,
        organization_id=tx.organization_id,
        invoice_id=tx.invoice_id,
        provider=tx.provider,
        payment_reference=tx.payment_reference,
        mode=tx.mode,
        currency=tx.currency,
        amount=f"{_q2(Decimal(tx.amount)):.2f}",
        status=tx.status,
        simulation_outcome=tx.simulation_outcome,
        failure_code=tx.failure_code,
        failure_reason=tx.failure_reason,
        created_at=tx.created_at,
        completed_at=tx.completed_at,
    )


def _to_adj_schema(adj: BillingAdjustmentRecord) -> BillingAdjustmentSchema:
    return BillingAdjustmentSchema(
        id=adj.id,
        invoice_id=adj.invoice_id,
        adjustment_type=adj.adjustment_type,
        amount=f"{_q2(Decimal(adj.amount)):.2f}",
        reason=adj.reason,
        actor_subject=adj.actor_subject,
        created_at=adj.created_at,
    )


def _to_invoice_detail(
    inv: BillingInvoiceRecord,
    *,
    adjustments: list[BillingAdjustmentRecord] | None = None,
    transactions: list[PaymentTransactionRecord] | None = None,
) -> BillingInvoiceDetailSchema:
    sub_amt = Decimal(getattr(inv, "subscription_amount", _DEC_0) or _DEC_0)
    use_amt = Decimal(getattr(inv, "usage_amount", _DEC_0) or _DEC_0)
    adj_amt = Decimal(getattr(inv, "adjustments_amount", _DEC_0) or _DEC_0)
    tax_rate = Decimal(getattr(inv, "tax_rate_pct", _DEC_0) or _DEC_0)
    tax_amt = Decimal(getattr(inv, "tax_amount", _DEC_0) or _DEC_0)
    tot_amt = Decimal(getattr(inv, "total_amount", _DEC_0) or _DEC_0)
    if tot_amt == _DEC_0 and float(inv.amount_usd) != 0.0:
        tot_amt = _to_dec(inv.amount_usd)

    raw_items = list(getattr(inv, "line_items", None) or [])
    items = [
        BillingLineItemSchema(
            key=str(it.get("key") or f"line-{idx}"),
            category=str(it.get("category") or "charge"),
            description=str(it.get("description") or ""),
            quantity=str(it.get("quantity") or "0"),
            unit_rate=str(it.get("unit_rate") or "0.00"),
            amount=str(it.get("amount") or "0.00"),
            provider=it.get("provider") if isinstance(it.get("provider"), str) else None,
            model=it.get("model") if isinstance(it.get("model"), str) else None,
        )
        for idx, it in enumerate(raw_items)
        if isinstance(it, dict)
    ]

    return BillingInvoiceDetailSchema(
        id=inv.id,
        organization_id=inv.organization_id,
        subscription_id=inv.subscription_id,
        pricing_version_id=getattr(inv, "pricing_version_id", None),
        invoice_number=inv.invoice_number,
        billing_period_key=getattr(inv, "billing_period_key", None),
        period_start=inv.period_start,
        period_end=inv.period_end,
        currency=str(getattr(inv, "currency", "USD") or "USD"),
        plan_slug=getattr(inv, "plan_slug", None),
        total_requests=int(inv.total_requests),
        total_tokens=int(inv.total_tokens),
        reported_input_tokens=int(getattr(inv, "reported_input_tokens", 0) or 0),
        reported_output_tokens=int(getattr(inv, "reported_output_tokens", 0) or 0),
        unavailable_token_requests=int(getattr(inv, "unavailable_token_requests", 0) or 0),
        billable_requests=int(getattr(inv, "billable_requests", 0) or 0),
        billable_tokens=int(getattr(inv, "billable_tokens", 0) or 0),
        subscription_amount=f"{_q2(sub_amt):.2f}",
        usage_amount=f"{_q2(use_amt):.2f}",
        adjustments_amount=f"{_q2(adj_amt):.2f}",
        tax_rate_pct=f"{_q2(tax_rate):.2f}",
        tax_amount=f"{_q2(tax_amt):.2f}",
        total_amount=f"{_q2(tot_amt):.2f}",
        amount_usd=float(_q2(tot_amt)),
        pricing_available=bool(getattr(inv, "pricing_available", False)),
        status=inv.status,
        is_sandbox=bool(inv.is_sandbox),
        due_date=getattr(inv, "due_date", None),
        issued_at=getattr(inv, "issued_at", None),
        paid_at=getattr(inv, "paid_at", None),
        voided_at=getattr(inv, "voided_at", None),
        created_at=inv.created_at,
        pricing_snapshot=dict(getattr(inv, "pricing_snapshot", None) or {}),
        line_items=items,
        adjustments=[_to_adj_schema(a) for a in (adjustments or [])],
        transactions=[_to_tx_schema(t) for t in (transactions or [])],
    )


class BillingService:
    """Authoritative commercial billing service operating strictly in sandbox mode under zero-paid policy."""

    # ------------------------------------------------------------------
    # Versioned Pricing Catalog (Explicit Only — Never Fabricates Prices)
    # ------------------------------------------------------------------

    @staticmethod
    async def list_pricing_versions(
        session: AsyncSession, *, include_inactive: bool = False
    ) -> list[PricingVersionSchema]:
        repo = BillingRepository(session)
        rows = await repo.list_pricing_versions(include_inactive=include_inactive)
        return [_to_pricing_schema(r) for r in rows]

    @staticmethod
    async def create_pricing_version(
        session: AsyncSession,
        *,
        settings: Settings,
        actor_user_id: str | None,
        actor_subject: str,
        payload: PricingVersionCreateRequest,
    ) -> PricingVersionSchema:
        repo = BillingRepository(session)
        existing = await repo.get_pricing_version_by_tag(payload.version_tag.strip())
        if existing is not None:
            raise GatewayException(
                f"Pricing version '{payload.version_tag}' already exists; create a new immutable version tag.",
                status_code=409,
                error_code="conflict",
            )
        rec = BillingPricingVersionRecord(
            version_tag=payload.version_tag.strip(),
            plan_slug=payload.plan_slug.strip().lower() if payload.plan_slug else None,
            currency=payload.currency.strip().upper(),
            subscription_price=_to_dec(payload.subscription_price),
            included_requests=payload.included_requests,
            included_tokens=payload.included_tokens,
            price_per_1k_requests=_to_dec(payload.price_per_1k_requests),
            price_per_1k_input_tokens=_to_dec(payload.price_per_1k_input_tokens),
            price_per_1k_output_tokens=_to_dec(payload.price_per_1k_output_tokens),
            tax_rate_pct=_to_dec(payload.tax_rate_pct),
            provider_model_rates=dict(payload.provider_model_rates or {}),
            is_active=payload.is_active,
            is_sandbox_catalog=True,
            effective_from=_utcnow(),
            created_by_user_id=actor_user_id,
        )
        session.add(rec)
        await session.flush()
        await _audit(
            session,
            organization_id=None,
            action="saas.admin.billing_pricing_created",
            target_type="billing_pricing_version",
            target_id=rec.id,
            actor_subject=actor_subject,
            actor_user_id=actor_user_id,
            detail=(
                f"Created billing pricing version '{rec.version_tag}' "
                f"(plan={rec.plan_slug or 'default'}, zero_paid={settings.zero_paid_api_policy})."
            ),
        )
        return _to_pricing_schema(rec)

    # ------------------------------------------------------------------
    # Authoritative Usage Metering Calculation (Decimal Precision)
    # ------------------------------------------------------------------

    @staticmethod
    async def calculate_usage_billing(
        session: AsyncSession,
        *,
        settings: Settings,
        organization_id: str,
        period_key: str | None = None,
        pricing_version_id: str | None = None,
    ) -> tuple[UsageBillingPreviewSchema, BillingPricingVersionRecord | None]:
        saas_repo = SaasRepository(session)
        sub = await saas_repo.get_org_subscription(organization_id)
        if sub is None:
            raise GatewayException(
                "Organization subscription not found.", status_code=404, error_code="not_found"
            )
        _sub_rec, plan = sub

        target_dt = _utcnow()
        if period_key:
            yr, mo = (int(p) for p in period_key.split("-", 1))
            target_dt = datetime(yr, mo, 1, tzinfo=timezone.utc)
        resolved_key, p_start, p_end = utc_month_bounds(target_dt)

        # Query ONLY Phase 14 authoritative usage ledger (unique logical request_id rows)
        ledger_rows = list(
            (
                await session.execute(
                    select(OrganizationUsageLedgerRecord).where(
                        OrganizationUsageLedgerRecord.organization_id == organization_id,
                        OrganizationUsageLedgerRecord.period_key == resolved_key,
                        OrganizationUsageLedgerRecord.counted_against_quota.is_(True),
                    )
                )
            )
            .scalars()
            .all()
        )

        total_requests = len(ledger_rows)
        reported_in = 0
        reported_out = 0
        reported_total = 0
        unavailable_tok_reqs = 0
        by_pm: dict[tuple[str, str], dict[str, int]] = {}

        for row in ledger_rows:
            prov = row.provider or "unknown"
            mod = row.model or "unknown"
            bucket = by_pm.setdefault(
                (prov, mod),
                {"requests": 0, "input_tokens": 0, "output_tokens": 0, "total_tokens": 0, "unreported": 0},
            )
            bucket["requests"] += 1
            if row.usage_reported and row.total_tokens is not None:
                in_t = int(row.input_tokens or 0)
                out_t = int(row.output_tokens or 0)
                tot_t = int(row.total_tokens or (in_t + out_t))
                reported_in += in_t
                reported_out += out_t
                reported_total += tot_t
                bucket["input_tokens"] += in_t
                bucket["output_tokens"] += out_t
                bucket["total_tokens"] += tot_t
            else:
                unavailable_tok_reqs += 1
                bucket["unreported"] += 1

        bill_repo = BillingRepository(session)
        if pricing_version_id:
            pricing = await bill_repo.get_pricing_version_by_id(pricing_version_id)
            if pricing is None:
                raise GatewayException(
                    "Requested pricing version was not found.",
                    status_code=404,
                    error_code="not_found",
                )
        else:
            ref_as_of = min(_utcnow(), p_end)
            pricing = await bill_repo.resolve_effective_pricing(plan_slug=plan.slug, as_of=ref_as_of)

        if pricing is None:
            # Never invent monetary pricing when no active pricing schedule exists
            line_items = [
                BillingLineItemSchema(
                    key=f"usage-{prov}-{mod}",
                    category="metered_usage",
                    description=f"Logical usage for {prov} / {mod} (pricing unconfigured)",
                    quantity=f"{stats['requests']} req / {stats['total_tokens']} tok",
                    unit_rate="N/A",
                    amount="0.00",
                    provider=prov,
                    model=mod,
                )
                for (prov, mod), stats in sorted(by_pm.items())
            ]
            return (
                UsageBillingPreviewSchema(
                    organization_id=organization_id,
                    period_key=resolved_key,
                    period_start=p_start,
                    period_end=p_end,
                    plan_slug=plan.slug,
                    currency=settings.billing_default_currency,
                    pricing_available=False,
                    pricing_version_id=None,
                    pricing_version_tag=None,
                    charges_unavailable_reason=(
                        "Pricing not configured for this plan and billing period; charges withheld rather than estimated."
                    ),
                    total_requests=total_requests,
                    included_requests=int(plan.monthly_request_quota or 0),
                    billable_requests=max(0, total_requests - int(plan.monthly_request_quota or 0))
                    if plan.monthly_request_quota is not None
                    else 0,
                    reported_input_tokens=reported_in,
                    reported_output_tokens=reported_out,
                    total_reported_tokens=reported_total,
                    included_tokens=int(plan.monthly_token_quota or 0),
                    billable_tokens=max(0, reported_total - int(plan.monthly_token_quota or 0))
                    if plan.monthly_token_quota is not None
                    else 0,
                    unavailable_token_requests=unavailable_tok_reqs,
                    subscription_amount=None,
                    usage_amount=None,
                    tax_rate_pct=f"{_q2(_to_dec(settings.billing_default_tax_rate_pct)):.2f}",
                    tax_amount=None,
                    total_amount=None,
                    line_items=line_items,
                ),
                None,
            )

        inc_req = int(pricing.included_requests)
        inc_tok = int(pricing.included_tokens)
        billable_req = max(0, total_requests - inc_req)
        billable_tok = max(0, reported_total - inc_tok)

        sub_amt = _q4(Decimal(pricing.subscription_price))
        req_rate = Decimal(pricing.price_per_1k_requests)
        in_tok_rate = Decimal(pricing.price_per_1k_input_tokens)
        out_tok_rate = Decimal(pricing.price_per_1k_output_tokens)

        line_items: list[BillingLineItemSchema] = [
            BillingLineItemSchema(
                key="subscription-base",
                category="subscription",
                description=f"{plan.name} sandbox base subscription ({pricing.version_tag})",
                quantity="1 cycle",
                unit_rate=f"{_q2(sub_amt):.2f}",
                amount=fmt_money(sub_amt),
            )
        ]

        usage_subtotal = _DEC_0
        if billable_req > 0 and req_rate > _DEC_0:
            req_charge = _q4((Decimal(billable_req) / _DEC_1000) * req_rate)
            usage_subtotal += req_charge
            line_items.append(
                BillingLineItemSchema(
                    key="overage-requests",
                    category="usage_requests",
                    description=f"Billable requests above {inc_req} included",
                    quantity=str(billable_req),
                    unit_rate=f"{req_rate}/1k req",
                    amount=fmt_money(req_charge),
                )
            )

        # Calculate token overages ONLY on reported tokens beyond included_tokens (never unreported requests)
        pm_overrides = dict(pricing.provider_model_rates or {})
        if reported_total > inc_tok and reported_total > 0:
            overage_ratio = Decimal(billable_tok) / Decimal(reported_total)
            for (prov, mod), stats in sorted(by_pm.items()):
                if stats["total_tokens"] <= 0:
                    continue
                override = pm_overrides.get(f"{prov}:{mod}") or pm_overrides.get(mod)
                p_in = (
                    _to_dec(override.get("input_per_1k"), "0")
                    if isinstance(override, dict) and "input_per_1k" in override
                    else in_tok_rate
                )
                p_out = (
                    _to_dec(override.get("output_per_1k"), "0")
                    if isinstance(override, dict) and "output_per_1k" in override
                    else out_tok_rate
                )
                eff_in = Decimal(stats["input_tokens"]) * overage_ratio
                eff_out = Decimal(stats["output_tokens"]) * overage_ratio
                charge = _q4((eff_in / _DEC_1000) * p_in + (eff_out / _DEC_1000) * p_out)
                usage_subtotal += charge
                line_items.append(
                    BillingLineItemSchema(
                        key=f"usage-{prov}-{mod}",
                        category="usage_tokens",
                        description=f"Reported tokens ({prov} / {mod})",
                        quantity=f"{stats['input_tokens']}in/{stats['output_tokens']}out",
                        unit_rate=f"{p_in}/{p_out} per 1k",
                        amount=fmt_money(charge),
                        provider=prov,
                        model=mod,
                    )
                )

        # Tax is ONLY computed when configured rate > 0
        cfg_tax = Decimal(pricing.tax_rate_pct)
        if cfg_tax == _DEC_0:
            cfg_tax = _to_dec(settings.billing_default_tax_rate_pct)
        pre_tax = _q2(sub_amt) + _q2(usage_subtotal)
        tax_amt = _q2(pre_tax * (cfg_tax / _DEC_100)) if cfg_tax > _DEC_0 else Decimal("0.00")
        total_amt = _q2(pre_tax + tax_amt)

        return (
            UsageBillingPreviewSchema(
                organization_id=organization_id,
                period_key=resolved_key,
                period_start=p_start,
                period_end=p_end,
                plan_slug=plan.slug,
                currency=pricing.currency,
                pricing_available=True,
                pricing_version_id=pricing.id,
                pricing_version_tag=pricing.version_tag,
                charges_unavailable_reason=None,
                total_requests=total_requests,
                included_requests=inc_req,
                billable_requests=billable_req,
                reported_input_tokens=reported_in,
                reported_output_tokens=reported_out,
                total_reported_tokens=reported_total,
                included_tokens=inc_tok,
                billable_tokens=billable_tok,
                unavailable_token_requests=unavailable_tok_reqs,
                subscription_amount=fmt_money(sub_amt),
                usage_amount=fmt_money(usage_subtotal),
                tax_rate_pct=f"{_q2(cfg_tax):.2f}",
                tax_amount=fmt_money(tax_amt),
                total_amount=fmt_money(total_amt),
                line_items=line_items,
            ),
            pricing,
        )

    # ------------------------------------------------------------------
    # Subscription Lifecycle Management (Sandbox Enforced)
    # ------------------------------------------------------------------

    @staticmethod
    async def change_subscription_plan(
        session: AsyncSession,
        *,
        settings: Settings,
        organization_id: str,
        actor_user_id: str | None,
        actor_subject: str,
        payload: SubscriptionChangeRequest,
        direction: str,  # upgrade | downgrade
    ) -> EntitlementStatusSchema:
        repo = SaasRepository(session)
        org = await repo.get_organization_by_id(organization_id)
        if org is None or org.status != "active":
            raise GatewayException(
                "Organization is inactive or suspended.", status_code=403, error_code="organization_suspended"
            )
        target_plan = await repo.get_plan_by_slug(payload.plan_slug.strip().lower(), active_only=True)
        if target_plan is None:
            raise GatewayException(
                f"Active plan '{payload.plan_slug}' not found.", status_code=404, error_code="not_found"
            )
        sub = await repo.get_org_subscription(organization_id)
        if sub is None:
            raise GatewayException("Subscription not found.", status_code=404, error_code="not_found")
        sub_rec, current_plan = sub

        if current_plan.slug == target_plan.slug and sub_rec.status in {"active", "trialing"}:
            raise GatewayException(
                f"Organization is already subscribed to '{target_plan.slug}'.",
                status_code=409,
                error_code="conflict",
            )
        if direction == "upgrade" and target_plan.rpm_limit < current_plan.rpm_limit:
            raise GatewayException(
                f"Target plan '{target_plan.slug}' is lower tier than '{current_plan.slug}'; use downgrade instead.",
                status_code=400,
                error_code="invalid_subscription_transition",
            )
        if direction == "downgrade" and target_plan.rpm_limit > current_plan.rpm_limit:
            raise GatewayException(
                f"Target plan '{target_plan.slug}' is higher tier than '{current_plan.slug}'; use upgrade instead.",
                status_code=400,
                error_code="invalid_subscription_transition",
            )

        now = _utcnow()
        _, month_start, month_end = utc_month_bounds(now)
        prev_plan_id = current_plan.id
        prev_slug = current_plan.slug
        prev_status = sub_rec.status

        sub_rec.plan_id = target_plan.id
        sub_rec.status = "active"
        # Explicitly keep sandbox billing mode while ZERO_PAID_API_POLICY=true
        sub_rec.billing_mode = "zero_cost_sandbox"
        sub_rec.current_period_start = month_start
        sub_rec.current_period_end = month_end
        sub_rec.effective_at = now
        sub_rec.canceled_at = None
        sub_rec.grace_period_end = None
        sub_rec.cancel_at_period_end = False
        await session.flush()

        session.add(
            OrganizationSubscriptionHistoryRecord(
                organization_id=organization_id,
                subscription_id=sub_rec.id,
                previous_plan_id=prev_plan_id,
                previous_plan_slug=prev_slug,
                new_plan_id=target_plan.id,
                new_plan_slug=target_plan.slug,
                previous_status=prev_status,
                new_status=sub_rec.status,
                changed_by_user_id=actor_user_id,
                actor_subject=actor_subject[:120],
                reason=payload.reason or f"Sandbox subscription {direction}: {prev_slug} -> {target_plan.slug}.",
                effective_at=now,
            )
        )
        await _audit(
            session,
            organization_id=organization_id,
            action=f"saas.billing.subscription_{direction}",
            target_type="organization_subscription",
            target_id=sub_rec.id,
            actor_subject=actor_subject,
            actor_user_id=actor_user_id,
            detail=f"Subscription {direction} {prev_slug} -> {target_plan.slug} (zero_cost_sandbox).",
        )
        await _enqueue_org_billing_email(
            session,
            settings=settings,
            organization_id=organization_id,
            email_type="subscription_changed",
            metadata={"plan_name": target_plan.name, "plan_slug": target_plan.slug, "status": sub_rec.status},
            action_path="/billing",
        )
        await _invalidate_entitlements(settings, organization_id)
        return await SaasService.get_entitlements(session, organization_id=organization_id)

    @staticmethod
    async def cancel_subscription(
        session: AsyncSession,
        *,
        settings: Settings,
        organization_id: str,
        actor_user_id: str | None,
        actor_subject: str,
        payload: SubscriptionCancelRequest,
    ) -> SubscriptionDetailResponse:
        repo = SaasRepository(session)
        sub = await repo.get_org_subscription(organization_id)
        if sub is None:
            raise GatewayException("Subscription not found.", status_code=404, error_code="not_found")
        sub_rec, plan = sub
        if sub_rec.status == "canceled":
            raise GatewayException(
                "Subscription is already canceled.", status_code=409, error_code="conflict"
            )
        now = _utcnow()
        prev_status = sub_rec.status
        sub_rec.canceled_at = now
        if payload.cancel_immediately:
            sub_rec.status = "canceled"
            sub_rec.cancel_at_period_end = False
        else:
            sub_rec.cancel_at_period_end = True
        await session.flush()

        session.add(
            OrganizationSubscriptionHistoryRecord(
                organization_id=organization_id,
                subscription_id=sub_rec.id,
                previous_plan_id=plan.id,
                previous_plan_slug=plan.slug,
                new_plan_id=plan.id,
                new_plan_slug=plan.slug,
                previous_status=prev_status,
                new_status=sub_rec.status,
                changed_by_user_id=actor_user_id,
                actor_subject=actor_subject[:120],
                reason=payload.reason or (
                    "Immediate subscription cancellation."
                    if payload.cancel_immediately
                    else "Scheduled cancellation at period end."
                ),
                effective_at=now,
            )
        )
        await _audit(
            session,
            organization_id=organization_id,
            action="saas.billing.subscription_canceled",
            target_type="organization_subscription",
            target_id=sub_rec.id,
            actor_subject=actor_subject,
            actor_user_id=actor_user_id,
            detail=f"Subscription cancellation applied (status={sub_rec.status}, cancel_at_period_end={sub_rec.cancel_at_period_end}).",
        )
        await _enqueue_org_billing_email(
            session,
            settings=settings,
            organization_id=organization_id,
            email_type="subscription_canceled",
            metadata={"plan_name": plan.name, "plan_slug": plan.slug, "status": sub_rec.status},
            action_path="/billing",
        )
        await _invalidate_entitlements(settings, organization_id)
        return await SaasService.get_subscription_detail(session, organization_id=organization_id)

    @staticmethod
    async def admin_simulate_subscription_lifecycle(
        session: AsyncSession,
        *,
        settings: Settings,
        organization_id: str,
        actor_user_id: str | None,
        actor_subject: str,
        payload: AdminSubscriptionLifecycleRequest,
    ) -> SubscriptionDetailResponse:
        repo = SaasRepository(session)
        sub = await repo.get_org_subscription(organization_id)
        if sub is None:
            raise GatewayException("Subscription not found.", status_code=404, error_code="not_found")
        sub_rec, plan = sub
        now = _utcnow()
        prev_status = sub_rec.status

        if payload.action == "renew":
            if sub_rec.status in {"canceled", "suspended"}:
                raise GatewayException(
                    f"Cannot renew a subscription with status '{sub_rec.status}'.",
                    status_code=409,
                    error_code="invalid_subscription_transition",
                )
            cur_end = sub_rec.current_period_end
            if cur_end.tzinfo is None:
                cur_end = cur_end.replace(tzinfo=timezone.utc)
            _, next_start, next_end = utc_month_bounds(cur_end + timedelta(days=1))
            sub_rec.status = "active"
            sub_rec.current_period_start = next_start
            sub_rec.current_period_end = next_end
            sub_rec.grace_period_end = None
            sub_rec.cancel_at_period_end = False
        elif payload.action == "past_due":
            if sub_rec.status in {"canceled", "expired"}:
                raise GatewayException(
                    f"Cannot transition '{sub_rec.status}' subscription to past_due.",
                    status_code=409,
                    error_code="invalid_subscription_transition",
                )
            sub_rec.status = "past_due"
            sub_rec.grace_period_end = now + timedelta(days=payload.grace_period_days)
        elif payload.action == "expire":
            sub_rec.status = "expired"
            sub_rec.grace_period_end = None
        elif payload.action == "reactivate":
            _, ms, me = utc_month_bounds(now)
            sub_rec.status = "active"
            sub_rec.current_period_start = ms
            sub_rec.current_period_end = me
            sub_rec.grace_period_end = None
            sub_rec.canceled_at = None
            sub_rec.cancel_at_period_end = False

        await session.flush()
        session.add(
            OrganizationSubscriptionHistoryRecord(
                organization_id=organization_id,
                subscription_id=sub_rec.id,
                previous_plan_id=plan.id,
                previous_plan_slug=plan.slug,
                new_plan_id=plan.id,
                new_plan_slug=plan.slug,
                previous_status=prev_status,
                new_status=sub_rec.status,
                changed_by_user_id=actor_user_id,
                actor_subject=actor_subject[:120],
                reason=payload.reason or f"Admin lifecycle action: {payload.action}",
                effective_at=now,
            )
        )
        await _audit(
            session,
            organization_id=organization_id,
            action=f"saas.admin.subscription_{payload.action}",
            target_type="organization_subscription",
            target_id=sub_rec.id,
            actor_subject=actor_subject,
            actor_user_id=actor_user_id,
            detail=f"Lifecycle transition {prev_status} -> {sub_rec.status}.",
        )
        await _invalidate_entitlements(settings, organization_id)
        return await SaasService.get_subscription_detail(session, organization_id=organization_id)

    # ------------------------------------------------------------------
    # Invoice Generation, PDF Rendering, Adjustments & Lifecycle
    # ------------------------------------------------------------------

    @staticmethod
    async def generate_invoice(
        session: AsyncSession,
        *,
        settings: Settings,
        organization_id: str,
        actor_user_id: str | None,
        actor_subject: str,
        payload: InvoiceGenerateRequest,
    ) -> BillingInvoiceDetailSchema:
        bill_repo = BillingRepository(session)
        saas_repo = SaasRepository(session)
        idemp = payload.idempotency_key.strip() if payload.idempotency_key else None
        if idemp:
            existing = await bill_repo.get_invoice_by_idempotency(organization_id, idemp)
            if existing is not None:
                return await BillingService.get_invoice_detail(
                    session, organization_id=organization_id, invoice_id=existing.id
                )

        sub = await saas_repo.get_org_subscription(organization_id)
        if sub is None:
            raise GatewayException("Subscription not found.", status_code=404, error_code="not_found")
        sub_rec, plan = sub

        preview, pricing = await BillingService.calculate_usage_billing(
            session,
            settings=settings,
            organization_id=organization_id,
            period_key=payload.period_key,
            pricing_version_id=payload.pricing_version_id,
        )
        if pricing is None or not preview.pricing_available:
            raise GatewayException(
                preview.charges_unavailable_reason
                or "No active pricing version is configured for this plan; invoice generation refused rather than fabricating charges.",
                status_code=400,
                error_code="pricing_unavailable",
            )

        existing_period_inv = await bill_repo.get_active_invoice_for_period(
            organization_id, preview.period_key
        )
        if existing_period_inv is not None:
            raise GatewayException(
                f"A non-void invoice ({existing_period_inv.invoice_number}) already exists for period {preview.period_key}.",
                status_code=409,
                error_code="conflict",
            )

        now = _utcnow()
        sub_amt = _to_dec(preview.subscription_amount, "0.00")
        use_amt = _to_dec(preview.usage_amount, "0.00")
        tax_rate = _to_dec(preview.tax_rate_pct, "0.00")
        tax_amt = _to_dec(preview.tax_amount, "0.00")
        tot_amt = _to_dec(preview.total_amount, "0.00")

        status_val = "ISSUED" if payload.issue_immediately else "DRAFT"
        due_dt = now + timedelta(days=14)
        snapshot: dict[str, object] = {}
        if pricing is not None:
            snapshot = {
                "pricing_version_id": pricing.id,
                "version_tag": pricing.version_tag,
                "currency": pricing.currency,
                "subscription_price": str(pricing.subscription_price),
                "included_requests": pricing.included_requests,
                "included_tokens": pricing.included_tokens,
                "price_per_1k_requests": str(pricing.price_per_1k_requests),
                "price_per_1k_input_tokens": str(pricing.price_per_1k_input_tokens),
                "price_per_1k_output_tokens": str(pricing.price_per_1k_output_tokens),
                "tax_rate_pct": str(pricing.tax_rate_pct),
            }
        else:
            snapshot = {"pricing_available": False, "reason": preview.charges_unavailable_reason}

        inv = BillingInvoiceRecord(
            organization_id=organization_id,
            subscription_id=sub_rec.id,
            pricing_version_id=pricing.id if pricing else None,
            invoice_number=f"INV-SBX-{preview.period_key.replace('-', '')}-{secrets.token_hex(3).upper()}",
            billing_period_key=preview.period_key,
            period_start=preview.period_start,
            period_end=preview.period_end,
            currency=preview.currency,
            plan_slug=plan.slug,
            total_requests=preview.total_requests,
            total_tokens=preview.total_reported_tokens,
            reported_input_tokens=preview.reported_input_tokens,
            reported_output_tokens=preview.reported_output_tokens,
            unavailable_token_requests=preview.unavailable_token_requests,
            billable_requests=preview.billable_requests,
            billable_tokens=preview.billable_tokens,
            subscription_amount=_q4(sub_amt),
            usage_amount=_q4(use_amt),
            adjustments_amount=_DEC_0,
            tax_rate_pct=_q4(tax_rate),
            tax_amount=_q4(tax_amt),
            total_amount=_q4(tot_amt),
            amount_usd=float(_q2(tot_amt)),
            pricing_available=preview.pricing_available,
            pricing_snapshot=snapshot,
            line_items=[item.model_dump() for item in preview.line_items],
            status=status_val,
            idempotency_key=idemp,
            is_sandbox=True,
            due_date=due_dt,
            issued_at=now if payload.issue_immediately else None,
        )
        session.add(inv)
        await session.flush()

        await _audit(
            session,
            organization_id=organization_id,
            action="saas.billing.invoice_generated",
            target_type="billing_invoice",
            target_id=inv.id,
            actor_subject=actor_subject,
            actor_user_id=actor_user_id,
            detail=f"Generated {status_val} sandbox invoice {inv.invoice_number} ({inv.currency} {_q2(tot_amt):.2f}).",
        )
        if status_val == "ISSUED":
            await _enqueue_org_billing_email(
                session,
                settings=settings,
                organization_id=organization_id,
                email_type="invoice_issued",
                metadata={
                    "invoice_number": inv.invoice_number,
                    "total_amount": f"{_q2(tot_amt):.2f}",
                    "currency": inv.currency,
                    "period_key": preview.period_key,
                },
                action_path=f"/billing/invoices/{inv.id}",
            )
        return _to_invoice_detail(inv)

    @staticmethod
    async def list_invoices_paginated(
        session: AsyncSession,
        *,
        organization_id: str,
        status_filter: str | None = None,
        limit: int = 25,
        offset: int = 0,
    ) -> BillingInvoiceListResponse:
        repo = BillingRepository(session)
        rows, total = await repo.list_invoices(
            organization_id, status_filter=status_filter, limit=limit, offset=offset
        )
        return BillingInvoiceListResponse(
            total=total,
            limit=limit,
            offset=offset,
            items=[_to_invoice_detail(r) for r in rows],
        )

    @staticmethod
    async def get_invoice_detail(
        session: AsyncSession, *, organization_id: str, invoice_id: str
    ) -> BillingInvoiceDetailSchema:
        bill_repo = BillingRepository(session)
        tx_repo = PaymentTransactionRepository(session)
        inv = await bill_repo.get_invoice_by_id(organization_id, invoice_id)
        if inv is None:
            raise GatewayException(
                "Invoice not found in this organization.", status_code=404, error_code="not_found"
            )
        adjs = await bill_repo.list_adjustments(inv.id)
        txs = await tx_repo.list_by_invoice(inv.id)
        return _to_invoice_detail(inv, adjustments=adjs, transactions=txs)

    @staticmethod
    async def render_invoice_pdf(
        session: AsyncSession, *, organization_id: str, invoice_id: str
    ) -> tuple[bytes, str]:
        saas_repo = SaasRepository(session)
        org = await saas_repo.get_organization_by_id(organization_id)
        detail = await BillingService.get_invoice_detail(
            session, organization_id=organization_id, invoice_id=invoice_id
        )
        pdf_data = PdfInvoiceData(
            invoice_number=detail.invoice_number,
            status=detail.status,
            is_sandbox=detail.is_sandbox,
            organization_name=org.name if org else organization_id,
            organization_id=organization_id,
            billing_period_key=detail.billing_period_key or detail.period_start.strftime("%Y-%m"),
            period_start_iso=detail.period_start.isoformat(),
            period_end_iso=detail.period_end.isoformat(),
            currency=detail.currency,
            plan_slug=detail.plan_slug or "sandbox",
            pricing_available=detail.pricing_available,
            total_requests=detail.total_requests,
            reported_input_tokens=detail.reported_input_tokens,
            reported_output_tokens=detail.reported_output_tokens,
            total_reported_tokens=detail.total_tokens,
            unavailable_token_requests=detail.unavailable_token_requests,
            billable_requests=detail.billable_requests,
            billable_tokens=detail.billable_tokens,
            subscription_amount=detail.subscription_amount,
            usage_amount=detail.usage_amount,
            adjustments_amount=detail.adjustments_amount,
            tax_rate_pct=detail.tax_rate_pct,
            tax_amount=detail.tax_amount,
            total_amount=detail.total_amount,
            due_date_iso=(detail.due_date or detail.period_end).isoformat(),
            issued_at_iso=(detail.issued_at or detail.created_at).isoformat(),
            paid_at_iso=detail.paid_at.isoformat() if detail.paid_at else None,
            line_items=[item.model_dump() for item in detail.line_items],
            payment_references=[tx.payment_reference for tx in detail.transactions],
        )
        return InvoicePdfRenderer.render(pdf_data), f"{detail.invoice_number}.pdf"

    @staticmethod
    async def admin_add_adjustment(
        session: AsyncSession,
        *,
        invoice_id: str,
        actor_user_id: str | None,
        actor_subject: str,
        payload: BillingAdjustmentCreateRequest,
    ) -> BillingInvoiceDetailSchema:
        bill_repo = BillingRepository(session)
        inv = await bill_repo.get_invoice_any_org(invoice_id, lock_row=True)
        if inv is None:
            raise GatewayException("Invoice not found.", status_code=404, error_code="not_found")
        if inv.status in {"PAID", "VOID"}:
            raise GatewayException(
                f"Immutable invoice with status '{inv.status}' cannot be adjusted.",
                status_code=409,
                error_code="invoice_immutable",
            )

        raw_amt = _to_dec(payload.amount)
        signed_amt = -abs(raw_amt) if payload.adjustment_type == "credit" else raw_amt
        adj = BillingAdjustmentRecord(
            invoice_id=inv.id,
            organization_id=inv.organization_id,
            adjustment_type=payload.adjustment_type,
            amount=_q4(signed_amt),
            reason=payload.reason.strip(),
            actor_subject=actor_subject[:120],
            actor_user_id=actor_user_id,
        )
        session.add(adj)

        inv.adjustments_amount = _q4(Decimal(inv.adjustments_amount) + signed_amt)
        pre_tax = Decimal(inv.subscription_amount) + Decimal(inv.usage_amount) + Decimal(
            inv.adjustments_amount
        )
        pre_tax = max(Decimal("0.00"), _q2(pre_tax))
        tax_rate = Decimal(inv.tax_rate_pct)
        inv.tax_amount = _q2(pre_tax * (tax_rate / _DEC_100)) if tax_rate > _DEC_0 else Decimal("0.00")
        inv.total_amount = _q2(pre_tax + Decimal(inv.tax_amount))
        inv.amount_usd = float(_q2(Decimal(inv.total_amount)))
        await session.flush()

        await _audit(
            session,
            organization_id=inv.organization_id,
            action="saas.admin.billing_adjustment_added",
            target_type="billing_invoice",
            target_id=inv.id,
            actor_subject=actor_subject,
            actor_user_id=actor_user_id,
            detail=f"Added {payload.adjustment_type} adjustment ({_q2(signed_amt):.2f}): {payload.reason}",
        )
        return await BillingService.get_invoice_detail(
            session, organization_id=inv.organization_id, invoice_id=inv.id
        )

    @staticmethod
    async def admin_update_invoice_status(
        session: AsyncSession,
        *,
        invoice_id: str,
        actor_user_id: str | None,
        actor_subject: str,
        payload: InvoiceStatusUpdateRequest,
    ) -> BillingInvoiceDetailSchema:
        bill_repo = BillingRepository(session)
        inv = await bill_repo.get_invoice_any_org(invoice_id, lock_row=True)
        if inv is None:
            raise GatewayException("Invoice not found.", status_code=404, error_code="not_found")
        if inv.status == "PAID":
            raise GatewayException(
                "Paid invoices cannot be voided or mutated.", status_code=409, error_code="invoice_immutable"
            )
        if inv.status == "VOID":
            raise GatewayException(
                "Void invoices cannot be re-opened.", status_code=409, error_code="invoice_immutable"
            )
        now = _utcnow()
        prev = inv.status
        inv.status = payload.status
        if payload.status == "ISSUED" and inv.issued_at is None:
            inv.issued_at = now
        elif payload.status == "VOID":
            inv.voided_at = now
        await session.flush()
        await _audit(
            session,
            organization_id=inv.organization_id,
            action="saas.admin.billing_invoice_status_updated",
            target_type="billing_invoice",
            target_id=inv.id,
            actor_subject=actor_subject,
            actor_user_id=actor_user_id,
            detail=f"Invoice {inv.invoice_number} {prev} -> {inv.status}. {payload.reason or ''}".strip(),
        )
        return await BillingService.get_invoice_detail(
            session, organization_id=inv.organization_id, invoice_id=inv.id
        )

    # ------------------------------------------------------------------
    # Sandbox Payment Checkout & Signature-Verified Webhooks
    # ------------------------------------------------------------------

    @staticmethod
    async def checkout_sandbox(
        session: AsyncSession,
        *,
        settings: Settings,
        organization_id: str,
        actor_user_id: str | None,
        actor_subject: str,
        payload: SandboxCheckoutRequest,
    ) -> tuple[PaymentTransactionSchema, BillingInvoiceDetailSchema]:
        if settings.zero_paid_api_policy and (
            settings.billing_live_payments_enabled
            or settings.billing_mode.strip().lower() == "live"
        ):
            raise BudgetRestrictionError("Live payment mode is forbidden while ZERO_PAID_API_POLICY=true.")

        bill_repo = BillingRepository(session)
        tx_repo = PaymentTransactionRepository(session)
        idemp = payload.idempotency_key.strip() if payload.idempotency_key else None
        if idemp:
            existing_tx = await tx_repo.get_by_idempotency(organization_id, idemp)
            if existing_tx is not None:
                detail = await BillingService.get_invoice_detail(
                    session, organization_id=organization_id, invoice_id=existing_tx.invoice_id
                )
                return _to_tx_schema(existing_tx), detail

        inv = await bill_repo.get_invoice_by_id(
            organization_id, payload.invoice_id, lock_row=True
        )
        if inv is None:
            raise GatewayException(
                "Invoice not found in this organization.", status_code=404, error_code="not_found"
            )
        if inv.status in {"PAID", "VOID"}:
            raise GatewayException(
                f"Invoice with status '{inv.status}' cannot accept new checkout attempts.",
                status_code=409,
                error_code="conflict",
            )

        invoice_total = _q2(Decimal(inv.total_amount))
        if payload.expected_amount is not None:
            client_amt = _q2(_to_dec(payload.expected_amount))
            if client_amt != invoice_total:
                raise GatewayException(
                    "Submitted payment amount does not match authoritative invoice total.",
                    status_code=400,
                    error_code="amount_mismatch",
                )

        provider = resolve_payment_provider(settings)
        outcome = await provider.process_payment(
            PaymentInitiationRequest(
                organization_id=organization_id,
                invoice_id=inv.id,
                amount=invoice_total,
                currency=inv.currency,
                outcome=payload.outcome,
                failure_code=payload.failure_code,
            )
        )

        now = _utcnow()
        tx = PaymentTransactionRecord(
            organization_id=organization_id,
            invoice_id=inv.id,
            provider=outcome.provider,
            payment_reference=outcome.payment_reference,
            idempotency_key=idemp,
            mode=outcome.mode,
            currency=inv.currency,
            amount=invoice_total,
            status=outcome.status,
            simulation_outcome=outcome.simulation_outcome,
            failure_code=outcome.failure_code,
            failure_reason=outcome.failure_reason,
            metadata_json={"invoice_number": inv.invoice_number, "sandbox_notice": "ZERO_REAL_SETTLEMENT"},
            created_by_user_id=actor_user_id,
            completed_at=now if outcome.status in {"SUCCEEDED", "FAILED", "CANCELED"} else None,
        )
        session.add(tx)

        if outcome.status == "SUCCEEDED":
            inv.status = "PAID"
            inv.paid_at = now
            email_cat = "payment_succeeded"
        elif outcome.status == "FAILED":
            inv.status = "FAILED"
            email_cat = "payment_failed"
        elif outcome.status == "PENDING":
            inv.status = "PAYMENT_PENDING"
            email_cat = None
        else:
            inv.status = "ISSUED"
            email_cat = None

        await session.flush()
        await _audit(
            session,
            organization_id=organization_id,
            action="saas.billing.sandbox_payment_processed",
            target_type="billing_transaction",
            target_id=tx.id,
            actor_subject=actor_subject,
            actor_user_id=actor_user_id,
            detail=(
                f"SANDBOX payment {tx.payment_reference} status={tx.status} "
                f"for invoice {inv.invoice_number} ({inv.currency} {invoice_total:.2f})."
            ),
        )
        if email_cat:
            await _enqueue_org_billing_email(
                session,
                settings=settings,
                organization_id=organization_id,
                email_type=email_cat,
                metadata={
                    "invoice_number": inv.invoice_number,
                    "payment_reference": tx.payment_reference,
                    "total_amount": f"{invoice_total:.2f}",
                    "currency": inv.currency,
                },
                action_path=f"/billing/invoices/{inv.id}",
            )
        detail = await BillingService.get_invoice_detail(
            session, organization_id=organization_id, invoice_id=inv.id
        )
        return _to_tx_schema(tx), detail

    @staticmethod
    async def process_sandbox_webhook(
        session: AsyncSession,
        *,
        settings: Settings,
        raw_body: str,
        signature_header: str | None,
        payload: SandboxWebhookEventRequest,
    ) -> SandboxWebhookResponse:
        if not verify_sandbox_webhook(
            raw_body, signature_header, secret=settings.effective_billing_webhook_secret
        ):
            raise AuthenticationError("Invalid sandbox webhook HMAC signature.")

        tx_repo = PaymentTransactionRepository(session)
        existing_evt = await tx_repo.get_webhook_by_event_id(payload.event_id)
        if existing_evt is not None:
            return SandboxWebhookResponse(
                accepted=True,
                duplicate=True,
                event_id=payload.event_id,
                invoice_status=str(existing_evt.payload_summary.get("invoice_status") or "unchanged"),
                transaction_status=str(
                    existing_evt.payload_summary.get("transaction_status") or "unchanged"
                ),
            )

        tx = await tx_repo.get_by_reference(payload.payment_reference)
        if tx is None or tx.invoice_id != payload.invoice_id or tx.organization_id != payload.organization_id:
            raise GatewayException(
                "Webhook references unknown or mismatched payment/invoice/organization.",
                status_code=404,
                error_code="not_found",
            )
        bill_repo = BillingRepository(session)
        inv = await bill_repo.get_invoice_by_id(
            payload.organization_id, payload.invoice_id, lock_row=True
        )
        if inv is None:
            raise GatewayException("Invoice not found.", status_code=404, error_code="not_found")
        if _q2(_to_dec(payload.amount)) != _q2(Decimal(inv.total_amount)):
            raise GatewayException(
                "Webhook amount does not match invoice total.",
                status_code=400,
                error_code="amount_mismatch",
            )

        now = _utcnow()
        if payload.event_type == "payment.succeeded":
            if inv.status != "PAID":
                inv.status = "PAID"
                inv.paid_at = now
            tx.status = "SUCCEEDED"
            tx.completed_at = now
        elif payload.event_type == "payment.failed":
            if inv.status != "PAID":
                inv.status = "FAILED"
            tx.status = "FAILED"
            tx.completed_at = now
        elif payload.event_type == "payment.canceled":
            if inv.status not in {"PAID", "VOID"}:
                inv.status = "ISSUED"
            tx.status = "CANCELED"
            tx.completed_at = now

        evt = BillingWebhookEventRecord(
            event_id=payload.event_id,
            event_type=payload.event_type,
            provider="sandbox",
            signature_verified=True,
            transaction_id=tx.id,
            invoice_id=inv.id,
            payload_summary={
                "invoice_status": inv.status,
                "transaction_status": tx.status,
                "amount": str(_q2(Decimal(inv.total_amount))),
            },
        )
        session.add(evt)
        await _audit(
            session,
            organization_id=inv.organization_id,
            action="saas.billing.sandbox_webhook_processed",
            target_type="billing_transaction",
            target_id=tx.id,
            actor_subject="sandbox-webhook",
            actor_user_id=None,
            detail=f"Processed sandbox webhook {payload.event_id} ({payload.event_type}) -> invoice={inv.status}.",
        )
        await session.flush()
        return SandboxWebhookResponse(
            accepted=True,
            duplicate=False,
            event_id=payload.event_id,
            invoice_status=inv.status,
            transaction_status=tx.status,
        )

    @staticmethod
    async def list_payments(
        session: AsyncSession, *, organization_id: str, limit: int = 25, offset: int = 0
    ) -> BillingPaymentListResponse:
        tx_repo = PaymentTransactionRepository(session)
        rows, total = await tx_repo.list_by_org(organization_id, limit=limit, offset=offset)
        return BillingPaymentListResponse(
            total=total,
            limit=limit,
            offset=offset,
            items=[_to_tx_schema(r) for r in rows],
        )

    @staticmethod
    async def get_billing_overview(
        session: AsyncSession, *, settings: Settings, organization_id: str
    ) -> BillingOverviewResponse:
        saas_repo = SaasRepository(session)
        bill_repo = BillingRepository(session)
        tx_repo = PaymentTransactionRepository(session)

        org = await saas_repo.get_organization_by_id(organization_id)
        if org is None:
            raise GatewayException("Organization not found.", status_code=404, error_code="not_found")
        sub = await saas_repo.get_org_subscription(organization_id)
        if sub is None:
            raise GatewayException("Subscription not found.", status_code=404, error_code="not_found")
        sub_rec, plan = sub

        preview, _ = await BillingService.calculate_usage_billing(
            session, settings=settings, organization_id=organization_id
        )
        invs, _ = await bill_repo.list_invoices(organization_id, limit=10, offset=0)
        all_invs, _ = await bill_repo.list_invoices(organization_id, limit=200, offset=0)
        txs, _ = await tx_repo.list_by_org(organization_id, limit=10, offset=0)

        outstanding = [
            i for i in all_invs if i.status in {"ISSUED", "PAYMENT_PENDING", "FAILED", "OVERDUE"}
        ]
        out_sum = sum((_q2(Decimal(i.total_amount)) for i in outstanding), Decimal("0.00"))

        return BillingOverviewResponse(
            organization_id=org.id,
            organization_name=org.name,
            billing_mode=sub_rec.billing_mode,
            sandbox_only=True,
            live_payments_enabled=False,
            zero_paid_api_policy=settings.zero_paid_api_policy,
            plan_slug=plan.slug,
            plan_name=plan.name,
            subscription_status=sub_rec.status,
            current_period_start=sub_rec.current_period_start,
            current_period_end=sub_rec.current_period_end,
            cancel_at_period_end=bool(sub_rec.cancel_at_period_end),
            grace_period_end=getattr(sub_rec, "grace_period_end", None),
            canceled_at=getattr(sub_rec, "canceled_at", None),
            outstanding_invoice_count=len(outstanding),
            outstanding_total=f"{_q2(out_sum):.2f}",
            currency=preview.currency,
            usage_preview=preview,
            recent_invoices=[_to_invoice_detail(i) for i in invs],
            recent_payments=[_to_tx_schema(t) for t in txs],
        )

    @staticmethod
    async def admin_billing_overview(
        session: AsyncSession, *, settings: Settings
    ) -> AdminBillingOverviewResponse:
        pv_cnt = int(
            (await session.execute(select(func.count(BillingPricingVersionRecord.id)))).scalar_one()
        )
        inv_rows = (
            await session.execute(
                select(BillingInvoiceRecord.status, func.count(BillingInvoiceRecord.id)).group_by(
                    BillingInvoiceRecord.status
                )
            )
        ).all()
        tx_cnt = int(
            (await session.execute(select(func.count(PaymentTransactionRecord.id)))).scalar_one()
        )
        breakdown = {str(st): int(cnt) for st, cnt in inv_rows}
        return AdminBillingOverviewResponse(
            total_pricing_versions=pv_cnt,
            total_invoices=sum(breakdown.values()),
            total_transactions=tx_cnt,
            sandbox_only=(settings.zero_paid_api_policy or not settings.billing_live_payments_enabled),
            zero_paid_api_policy=settings.zero_paid_api_policy,
            status_breakdown=breakdown,
        )
