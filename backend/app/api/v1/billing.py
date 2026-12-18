"""Commercial billing (sandbox-only), usage metering, PDF invoices, and sandbox checkout routes."""

from typing import Annotated

from fastapi import APIRouter, Header, Query, Request, Response, status

from app.api.dependencies.auth import OrgContextDep, PlatformAdminDep, SaaSUserDep
from app.api.dependencies.common import SettingsDep
from app.core.exceptions import DependencyUnavailableError
from app.db.session import get_session_factory
from app.schemas.billing import (
    AdminBillingOverviewResponse,
    AdminSubscriptionLifecycleRequest,
    BillingAdjustmentCreateRequest,
    BillingInvoiceDetailSchema,
    BillingInvoiceListResponse,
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
from app.schemas.errors import GatewayErrorResponseSchema
from app.schemas.saas import EntitlementStatusSchema, SubscriptionDetailResponse
from app.services.billing_service import BillingService
from app.services.saas_service import SaasService

router = APIRouter(prefix="/saas", tags=["SaaS Billing & Invoicing (Sandbox)"])


def _require_db(settings: SettingsDep):  # type: ignore[no-untyped-def]
    session_factory = get_session_factory()
    if session_factory is None or not settings.database_url:
        raise DependencyUnavailableError("PostgreSQL is required for billing operations.")
    return session_factory


@router.get(
    "/billing/overview",
    response_model=BillingOverviewResponse,
    summary="Organization sandbox billing overview, usage charges, and recent invoices/payments",
    responses={403: {"model": GatewayErrorResponseSchema}},
)
async def get_billing_overview(
    settings: SettingsDep,
    auth: OrgContextDep,
    _: SaaSUserDep,
) -> BillingOverviewResponse:
    session_factory = _require_db(settings)
    org_id = str(auth.organization_id)
    async with session_factory() as session:
        await SaasService.require_org_access(
            session,
            organization_id=org_id,
            user_id=auth.user_id,
            is_platform_admin=auth.is_platform_admin,
            permission="billing:read",
        )
        return await BillingService.get_billing_overview(
            session, settings=settings, organization_id=org_id
        )


@router.get(
    "/billing/subscription",
    response_model=SubscriptionDetailResponse,
    summary="Get active organization's subscription and immutable transition history",
)
async def get_billing_subscription(
    settings: SettingsDep,
    auth: OrgContextDep,
    _: SaaSUserDep,
) -> SubscriptionDetailResponse:
    session_factory = _require_db(settings)
    org_id = str(auth.organization_id)
    async with session_factory() as session:
        await SaasService.require_org_access(
            session,
            organization_id=org_id,
            user_id=auth.user_id,
            is_platform_admin=auth.is_platform_admin,
            permission="billing:read",
        )
        return await SaasService.get_subscription_detail(session, organization_id=org_id)


@router.post(
    "/billing/subscription/upgrade",
    response_model=EntitlementStatusSchema,
    summary="Upgrade organization subscription in zero_cost_sandbox mode",
)
async def upgrade_subscription(
    payload: SubscriptionChangeRequest,
    settings: SettingsDep,
    auth: OrgContextDep,
    _: SaaSUserDep,
) -> EntitlementStatusSchema:
    session_factory = _require_db(settings)
    org_id = str(auth.organization_id)
    async with session_factory() as session:
        async with session.begin():
            await SaasService.require_org_access(
                session,
                organization_id=org_id,
                user_id=auth.user_id,
                is_platform_admin=auth.is_platform_admin,
                permission="billing:manage",
            )
            return await BillingService.change_subscription_plan(
                session,
                settings=settings,
                organization_id=org_id,
                actor_user_id=auth.user_id,
                actor_subject=auth.subject,
                payload=payload,
                direction="upgrade",
            )


@router.post(
    "/billing/subscription/downgrade",
    response_model=EntitlementStatusSchema,
    summary="Downgrade organization subscription in zero_cost_sandbox mode",
)
async def downgrade_subscription(
    payload: SubscriptionChangeRequest,
    settings: SettingsDep,
    auth: OrgContextDep,
    _: SaaSUserDep,
) -> EntitlementStatusSchema:
    session_factory = _require_db(settings)
    org_id = str(auth.organization_id)
    async with session_factory() as session:
        async with session.begin():
            await SaasService.require_org_access(
                session,
                organization_id=org_id,
                user_id=auth.user_id,
                is_platform_admin=auth.is_platform_admin,
                permission="billing:manage",
            )
            return await BillingService.change_subscription_plan(
                session,
                settings=settings,
                organization_id=org_id,
                actor_user_id=auth.user_id,
                actor_subject=auth.subject,
                payload=payload,
                direction="downgrade",
            )


@router.post(
    "/billing/subscription/cancel",
    response_model=SubscriptionDetailResponse,
    summary="Cancel organization subscription (immediate or period-end)",
)
async def cancel_subscription(
    payload: SubscriptionCancelRequest,
    settings: SettingsDep,
    auth: OrgContextDep,
    _: SaaSUserDep,
) -> SubscriptionDetailResponse:
    session_factory = _require_db(settings)
    org_id = str(auth.organization_id)
    async with session_factory() as session:
        async with session.begin():
            await SaasService.require_org_access(
                session,
                organization_id=org_id,
                user_id=auth.user_id,
                is_platform_admin=auth.is_platform_admin,
                permission="billing:manage",
            )
            return await BillingService.cancel_subscription(
                session,
                settings=settings,
                organization_id=org_id,
                actor_user_id=auth.user_id,
                actor_subject=auth.subject,
                payload=payload,
            )


@router.get(
    "/billing/usage-preview",
    response_model=UsageBillingPreviewSchema,
    summary="Calculate live Decimal usage charges strictly from Phase 14 usage ledger",
)
async def preview_usage_billing(
    settings: SettingsDep,
    auth: OrgContextDep,
    _: SaaSUserDep,
    period_key: Annotated[str | None, Query(pattern=r"^\d{4}-\d{2}$")] = None,
) -> UsageBillingPreviewSchema:
    session_factory = _require_db(settings)
    org_id = str(auth.organization_id)
    async with session_factory() as session:
        await SaasService.require_org_access(
            session,
            organization_id=org_id,
            user_id=auth.user_id,
            is_platform_admin=auth.is_platform_admin,
            permission="billing:read",
        )
        preview, _ = await BillingService.calculate_usage_billing(
            session, settings=settings, organization_id=org_id, period_key=period_key
        )
        return preview


@router.get(
    "/billing/invoices",
    response_model=BillingInvoiceListResponse,
    summary="List paginated organization invoices",
)
async def list_billing_invoices(
    settings: SettingsDep,
    auth: OrgContextDep,
    _: SaaSUserDep,
    status_filter: Annotated[str | None, Query(alias="status")] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 25,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> BillingInvoiceListResponse:
    session_factory = _require_db(settings)
    org_id = str(auth.organization_id)
    async with session_factory() as session:
        await SaasService.require_org_access(
            session,
            organization_id=org_id,
            user_id=auth.user_id,
            is_platform_admin=auth.is_platform_admin,
            permission="billing:read",
        )
        return await BillingService.list_invoices_paginated(
            session, organization_id=org_id, status_filter=status_filter, limit=limit, offset=offset
        )


@router.post(
    "/billing/invoices/generate",
    response_model=BillingInvoiceDetailSchema,
    status_code=status.HTTP_201_CREATED,
    summary="Idempotently generate a sandbox invoice from authoritative Phase 14 usage records",
)
async def generate_billing_invoice(
    payload: InvoiceGenerateRequest,
    settings: SettingsDep,
    auth: OrgContextDep,
    _: SaaSUserDep,
) -> BillingInvoiceDetailSchema:
    session_factory = _require_db(settings)
    org_id = str(auth.organization_id)
    async with session_factory() as session:
        async with session.begin():
            await SaasService.require_org_access(
                session,
                organization_id=org_id,
                user_id=auth.user_id,
                is_platform_admin=auth.is_platform_admin,
                permission="billing:manage",
            )
            return await BillingService.generate_invoice(
                session,
                settings=settings,
                organization_id=org_id,
                actor_user_id=auth.user_id,
                actor_subject=auth.subject,
                payload=payload,
            )


@router.get(
    "/billing/invoices/{invoice_id}",
    response_model=BillingInvoiceDetailSchema,
    summary="Inspect itemized invoice details, adjustments, and sandbox transactions",
)
async def get_billing_invoice(
    invoice_id: str,
    settings: SettingsDep,
    auth: OrgContextDep,
    _: SaaSUserDep,
) -> BillingInvoiceDetailSchema:
    session_factory = _require_db(settings)
    org_id = str(auth.organization_id)
    async with session_factory() as session:
        await SaasService.require_org_access(
            session,
            organization_id=org_id,
            user_id=auth.user_id,
            is_platform_admin=auth.is_platform_admin,
            permission="billing:read",
        )
        return await BillingService.get_invoice_detail(
            session, organization_id=org_id, invoice_id=invoice_id
        )


@router.get(
    "/billing/invoices/{invoice_id}/pdf",
    summary="Download standards-compliant PDF 1.4 invoice document",
    responses={200: {"content": {"application/pdf": {}}}},
)
async def download_billing_invoice_pdf(
    invoice_id: str,
    settings: SettingsDep,
    auth: OrgContextDep,
    _: SaaSUserDep,
) -> Response:
    session_factory = _require_db(settings)
    org_id = str(auth.organization_id)
    async with session_factory() as session:
        await SaasService.require_org_access(
            session,
            organization_id=org_id,
            user_id=auth.user_id,
            is_platform_admin=auth.is_platform_admin,
            permission="billing:read",
        )
        pdf_bytes, filename = await BillingService.render_invoice_pdf(
            session, organization_id=org_id, invoice_id=invoice_id
        )
        return Response(
            content=pdf_bytes,
            media_type="application/pdf",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )


@router.post(
    "/billing/sandbox/checkout",
    summary="Simulate sandbox payment checkout (SANDBOX ONLY — zero real charges)",
)
async def sandbox_checkout(
    payload: SandboxCheckoutRequest,
    settings: SettingsDep,
    auth: OrgContextDep,
    _: SaaSUserDep,
) -> dict[str, object]:
    session_factory = _require_db(settings)
    org_id = str(auth.organization_id)
    async with session_factory() as session:
        async with session.begin():
            await SaasService.require_org_access(
                session,
                organization_id=org_id,
                user_id=auth.user_id,
                is_platform_admin=auth.is_platform_admin,
                permission="billing:manage",
            )
            tx, inv = await BillingService.checkout_sandbox(
                session,
                settings=settings,
                organization_id=org_id,
                actor_user_id=auth.user_id,
                actor_subject=auth.subject,
                payload=payload,
            )
            return {"transaction": tx.model_dump(), "invoice": inv.model_dump()}


@router.get(
    "/billing/payments",
    response_model=BillingPaymentListResponse,
    summary="List paginated sandbox payment transaction history",
)
async def list_billing_payments(
    settings: SettingsDep,
    auth: OrgContextDep,
    _: SaaSUserDep,
    limit: Annotated[int, Query(ge=1, le=200)] = 25,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> BillingPaymentListResponse:
    session_factory = _require_db(settings)
    org_id = str(auth.organization_id)
    async with session_factory() as session:
        await SaasService.require_org_access(
            session,
            organization_id=org_id,
            user_id=auth.user_id,
            is_platform_admin=auth.is_platform_admin,
            permission="billing:read",
        )
        return await BillingService.list_payments(
            session, organization_id=org_id, limit=limit, offset=offset
        )


@router.post(
    "/billing/sandbox/webhook",
    response_model=SandboxWebhookResponse,
    summary="Process HMAC-signed sandbox webhook simulation with replay deduplication",
)
async def receive_sandbox_webhook(
    request: Request,
    payload: SandboxWebhookEventRequest,
    settings: SettingsDep,
    x_sandbox_signature: Annotated[str | None, Header(alias="X-Sandbox-Signature")] = None,
) -> SandboxWebhookResponse:
    session_factory = _require_db(settings)
    raw_body = (await request.body()).decode("utf-8", errors="replace")
    async with session_factory() as session:
        async with session.begin():
            return await BillingService.process_sandbox_webhook(
                session,
                settings=settings,
                raw_body=raw_body,
                signature_header=x_sandbox_signature,
                payload=payload,
            )


# ----------------------------------------------------------------------
# Platform Admin Billing Controls (Strictly PlatformAdminDep Only)
# ----------------------------------------------------------------------


@router.get(
    "/admin/billing/pricing-versions",
    response_model=list[PricingVersionSchema],
    summary="List all explicit billing pricing versions (platform admins only)",
)
async def admin_list_pricing_versions(
    settings: SettingsDep,
    _platform_admin: PlatformAdminDep,
    include_inactive: Annotated[bool, Query()] = True,
) -> list[PricingVersionSchema]:
    session_factory = _require_db(settings)
    async with session_factory() as session:
        return await BillingService.list_pricing_versions(
            session, include_inactive=include_inactive
        )


@router.post(
    "/admin/billing/pricing-versions",
    response_model=PricingVersionSchema,
    status_code=status.HTTP_201_CREATED,
    summary="Create an explicit immutable billing pricing version (platform admins only)",
)
async def admin_create_pricing_version(
    payload: PricingVersionCreateRequest,
    settings: SettingsDep,
    platform_admin: PlatformAdminDep,
) -> PricingVersionSchema:
    session_factory = _require_db(settings)
    async with session_factory() as session:
        async with session.begin():
            return await BillingService.create_pricing_version(
                session,
                settings=settings,
                actor_user_id=platform_admin.user_id,
                actor_subject=platform_admin.subject,
                payload=payload,
            )


@router.post(
    "/admin/billing/invoices/{invoice_id}/adjustments",
    response_model=BillingInvoiceDetailSchema,
    summary="Apply an auditable credit, debit, or usage correction adjustment (platform admins only)",
)
async def admin_add_invoice_adjustment(
    invoice_id: str,
    payload: BillingAdjustmentCreateRequest,
    settings: SettingsDep,
    platform_admin: PlatformAdminDep,
) -> BillingInvoiceDetailSchema:
    session_factory = _require_db(settings)
    async with session_factory() as session:
        async with session.begin():
            return await BillingService.admin_add_adjustment(
                session,
                invoice_id=invoice_id,
                actor_user_id=platform_admin.user_id,
                actor_subject=platform_admin.subject,
                payload=payload,
            )


@router.post(
    "/admin/billing/invoices/{invoice_id}/status",
    response_model=BillingInvoiceDetailSchema,
    summary="Transition unpaid invoice to ISSUED, VOID, or OVERDUE (platform admins only)",
)
async def admin_update_invoice_status(
    invoice_id: str,
    payload: InvoiceStatusUpdateRequest,
    settings: SettingsDep,
    platform_admin: PlatformAdminDep,
) -> BillingInvoiceDetailSchema:
    session_factory = _require_db(settings)
    async with session_factory() as session:
        async with session.begin():
            return await BillingService.admin_update_invoice_status(
                session,
                invoice_id=invoice_id,
                actor_user_id=platform_admin.user_id,
                actor_subject=platform_admin.subject,
                payload=payload,
            )


@router.post(
    "/admin/billing/subscriptions/{organization_id}/lifecycle",
    response_model=SubscriptionDetailResponse,
    summary="Simulate subscription renewal, past_due grace period, or expiration (platform admins only)",
)
async def admin_subscription_lifecycle(
    organization_id: str,
    payload: AdminSubscriptionLifecycleRequest,
    settings: SettingsDep,
    platform_admin: PlatformAdminDep,
) -> SubscriptionDetailResponse:
    session_factory = _require_db(settings)
    async with session_factory() as session:
        async with session.begin():
            return await BillingService.admin_simulate_subscription_lifecycle(
                session,
                settings=settings,
                organization_id=organization_id,
                actor_user_id=platform_admin.user_id,
                actor_subject=platform_admin.subject,
                payload=payload,
            )


@router.get(
    "/admin/billing/overview",
    response_model=AdminBillingOverviewResponse,
    summary="Platform-wide sandbox billing summary (platform admins only)",
)
async def admin_billing_overview(
    settings: SettingsDep,
    _platform_admin: PlatformAdminDep,
) -> AdminBillingOverviewResponse:
    session_factory = _require_db(settings)
    async with session_factory() as session:
        return await BillingService.admin_billing_overview(session, settings=settings)
