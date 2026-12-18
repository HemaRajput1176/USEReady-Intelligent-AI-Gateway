"""Pydantic v2 schemas for Phase 16 commercial billing (sandbox), Decimal metering, invoices, and transactions."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


InvoiceStatus = Literal[
    "DRAFT",
    "ISSUED",
    "PAYMENT_PENDING",
    "PAID",
    "FAILED",
    "VOID",
    "OVERDUE",
    "sandbox_issued",
]


class PricingVersionCreateRequest(BaseModel):
    version_tag: str = Field(min_length=2, max_length=48, pattern=r"^[a-zA-Z0-9._-]+$")
    plan_slug: str | None = Field(default=None, min_length=2, max_length=48)
    currency: str = Field(default="USD", min_length=3, max_length=8)
    subscription_price: str = Field(default="0.00", pattern=r"^\d+(\.\d{1,4})?$")
    included_requests: int = Field(default=0, ge=0)
    included_tokens: int = Field(default=0, ge=0)
    price_per_1k_requests: str = Field(default="0.000000", pattern=r"^\d+(\.\d{1,6})?$")
    price_per_1k_input_tokens: str = Field(default="0.000000", pattern=r"^\d+(\.\d{1,6})?$")
    price_per_1k_output_tokens: str = Field(default="0.000000", pattern=r"^\d+(\.\d{1,6})?$")
    tax_rate_pct: str = Field(default="0.00", pattern=r"^\d+(\.\d{1,4})?$")
    provider_model_rates: dict[str, dict[str, str]] = Field(default_factory=dict)
    is_active: bool = True


class PricingVersionSchema(BaseModel):
    id: str
    version_tag: str
    plan_slug: str | None
    currency: str
    subscription_price: str
    included_requests: int
    included_tokens: int
    price_per_1k_requests: str
    price_per_1k_input_tokens: str
    price_per_1k_output_tokens: str
    tax_rate_pct: str
    provider_model_rates: dict[str, object]
    is_active: bool
    is_sandbox_catalog: bool
    effective_from: datetime
    effective_until: datetime | None
    created_at: datetime


class BillingLineItemSchema(BaseModel):
    key: str
    category: str
    description: str
    quantity: str
    unit_rate: str
    amount: str
    provider: str | None = None
    model: str | None = None


class UsageBillingPreviewSchema(BaseModel):
    organization_id: str
    period_key: str
    period_start: datetime
    period_end: datetime
    plan_slug: str
    currency: str
    pricing_available: bool
    pricing_version_id: str | None = None
    pricing_version_tag: str | None = None
    charges_unavailable_reason: str | None = None
    total_requests: int
    included_requests: int
    billable_requests: int
    reported_input_tokens: int
    reported_output_tokens: int
    total_reported_tokens: int
    included_tokens: int
    billable_tokens: int
    unavailable_token_requests: int
    subscription_amount: str | None = None
    usage_amount: str | None = None
    tax_rate_pct: str = "0.00"
    tax_amount: str | None = None
    total_amount: str | None = None
    line_items: list[BillingLineItemSchema] = Field(default_factory=list)


class BillingAdjustmentSchema(BaseModel):
    id: str
    invoice_id: str
    adjustment_type: str
    amount: str
    reason: str
    actor_subject: str
    created_at: datetime


class BillingAdjustmentCreateRequest(BaseModel):
    adjustment_type: Literal["credit", "debit", "usage_correction"] = "credit"
    amount: str = Field(pattern=r"^-?\d+(\.\d{1,4})?$")
    reason: str = Field(min_length=3, max_length=256)


class PaymentTransactionSchema(BaseModel):
    id: str
    organization_id: str
    invoice_id: str
    provider: str
    payment_reference: str
    mode: str
    currency: str
    amount: str
    status: str
    simulation_outcome: str | None
    failure_code: str | None
    failure_reason: str | None
    created_at: datetime
    completed_at: datetime | None


class BillingInvoiceDetailSchema(BaseModel):
    id: str
    organization_id: str
    subscription_id: str | None
    pricing_version_id: str | None = None
    invoice_number: str
    billing_period_key: str | None = None
    period_start: datetime
    period_end: datetime
    currency: str
    plan_slug: str | None = None
    total_requests: int
    total_tokens: int
    reported_input_tokens: int
    reported_output_tokens: int
    unavailable_token_requests: int
    billable_requests: int
    billable_tokens: int
    subscription_amount: str
    usage_amount: str
    adjustments_amount: str
    tax_rate_pct: str
    tax_amount: str
    total_amount: str
    amount_usd: float
    pricing_available: bool
    status: str
    is_sandbox: bool
    due_date: datetime | None = None
    issued_at: datetime | None = None
    paid_at: datetime | None = None
    voided_at: datetime | None = None
    created_at: datetime
    pricing_snapshot: dict[str, object] = Field(default_factory=dict)
    line_items: list[BillingLineItemSchema] = Field(default_factory=list)
    adjustments: list[BillingAdjustmentSchema] = Field(default_factory=list)
    transactions: list[PaymentTransactionSchema] = Field(default_factory=list)


class BillingInvoiceListResponse(BaseModel):
    total: int
    limit: int
    offset: int
    items: list[BillingInvoiceDetailSchema]


class BillingPaymentListResponse(BaseModel):
    total: int
    limit: int
    offset: int
    items: list[PaymentTransactionSchema]


class InvoiceGenerateRequest(BaseModel):
    period_key: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}$")
    idempotency_key: str | None = Field(default=None, max_length=80)
    issue_immediately: bool = True
    pricing_version_id: str | None = None


class InvoiceStatusUpdateRequest(BaseModel):
    status: Literal["ISSUED", "VOID", "OVERDUE"]
    reason: str | None = Field(default=None, max_length=256)


class SubscriptionChangeRequest(BaseModel):
    plan_slug: str = Field(min_length=2, max_length=48)
    reason: str | None = Field(default=None, max_length=256)


class SubscriptionCancelRequest(BaseModel):
    cancel_immediately: bool = False
    reason: str | None = Field(default=None, max_length=256)


class AdminSubscriptionLifecycleRequest(BaseModel):
    action: Literal["renew", "past_due", "expire", "reactivate"]
    grace_period_days: int = Field(default=7, ge=1, le=60)
    reason: str | None = Field(default=None, max_length=256)


class SandboxCheckoutRequest(BaseModel):
    invoice_id: str = Field(min_length=1, max_length=36)
    outcome: Literal["success", "failure", "canceled", "pending"] = "success"
    idempotency_key: str | None = Field(default=None, max_length=80)
    expected_amount: str | None = Field(default=None, pattern=r"^\d+(\.\d{1,4})?$")
    failure_code: str | None = Field(default=None, max_length=64)


class SandboxWebhookEventRequest(BaseModel):
    event_id: str = Field(min_length=4, max_length=96)
    event_type: Literal["payment.succeeded", "payment.failed", "payment.canceled"]
    payment_reference: str = Field(min_length=6, max_length=64)
    invoice_id: str = Field(min_length=1, max_length=36)
    organization_id: str = Field(min_length=1, max_length=36)
    amount: str = Field(pattern=r"^\d+(\.\d{1,4})?$")


class SandboxWebhookResponse(BaseModel):
    accepted: bool
    duplicate: bool = False
    event_id: str
    invoice_status: str
    transaction_status: str


class BillingOverviewResponse(BaseModel):
    organization_id: str
    organization_name: str
    billing_mode: str
    sandbox_only: bool
    live_payments_enabled: bool
    zero_paid_api_policy: bool
    plan_slug: str
    plan_name: str
    subscription_status: str
    current_period_start: datetime
    current_period_end: datetime
    cancel_at_period_end: bool
    grace_period_end: datetime | None
    canceled_at: datetime | None
    outstanding_invoice_count: int
    outstanding_total: str
    currency: str
    usage_preview: UsageBillingPreviewSchema
    recent_invoices: list[BillingInvoiceDetailSchema]
    recent_payments: list[PaymentTransactionSchema]


class AdminBillingOverviewResponse(BaseModel):
    total_pricing_versions: int
    total_invoices: int
    total_transactions: int
    sandbox_only: bool
    zero_paid_api_policy: bool
    status_breakdown: dict[str, int]
