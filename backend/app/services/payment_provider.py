"""Provider-independent billing payment abstraction with SandboxPaymentProvider and HMAC webhook verification."""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from decimal import Decimal
import hashlib
import hmac
import secrets

from app.core.config import Settings
from app.core.exceptions import BudgetRestrictionError


@dataclass(frozen=True)
class PaymentInitiationRequest:
    organization_id: str
    invoice_id: str
    amount: Decimal
    currency: str
    outcome: str  # success | failure | canceled | pending
    failure_code: str | None = None


@dataclass(frozen=True)
class PaymentProviderOutcome:
    provider: str
    mode: str
    payment_reference: str
    status: str  # INITIATED | PENDING | SUCCEEDED | FAILED | CANCELED
    simulation_outcome: str
    failure_code: str | None = None
    failure_reason: str | None = None


class PaymentProviderInterface(ABC):
    """Abstract payment provider boundary keeping external billing adapters swappable and isolated."""

    @abstractmethod
    async def process_payment(self, request: PaymentInitiationRequest) -> PaymentProviderOutcome:
        """Process or simulate payment authorization and capture without trusting client state."""


class SandboxPaymentProvider(PaymentProviderInterface):
    """Local SANDBOX-ONLY payment simulator; never contacts live payment processors."""

    async def process_payment(self, request: PaymentInitiationRequest) -> PaymentProviderOutcome:
        ref = f"sbxpay_{secrets.token_hex(12)}"
        outcome = request.outcome.strip().lower()
        if outcome == "success":
            return PaymentProviderOutcome(
                provider="sandbox",
                mode="SANDBOX",
                payment_reference=ref,
                status="SUCCEEDED",
                simulation_outcome="success",
            )
        if outcome == "failure":
            return PaymentProviderOutcome(
                provider="sandbox",
                mode="SANDBOX",
                payment_reference=ref,
                status="FAILED",
                simulation_outcome="failure",
                failure_code=request.failure_code or "sandbox_card_declined",
                failure_reason="Simulated sandbox payment decline (no real charge attempted).",
            )
        if outcome == "canceled":
            return PaymentProviderOutcome(
                provider="sandbox",
                mode="SANDBOX",
                payment_reference=ref,
                status="CANCELED",
                simulation_outcome="canceled",
                failure_code="sandbox_payment_canceled",
                failure_reason="Sandbox payment simulation canceled before settlement.",
            )
        return PaymentProviderOutcome(
            provider="sandbox",
            mode="SANDBOX",
            payment_reference=ref,
            status="PENDING",
            simulation_outcome="pending",
        )


class DisabledLivePaymentProvider(PaymentProviderInterface):
    """Guarded placeholder guaranteeing live payment gateways cannot run under zero-paid policy."""

    async def process_payment(self, request: PaymentInitiationRequest) -> PaymentProviderOutcome:
        _ = request
        raise BudgetRestrictionError(
            "Live payment gateways are disabled by ZERO_PAID_API_POLICY=true and BILLING_LIVE_PAYMENTS_ENABLED=false."
        )


def resolve_payment_provider(settings: Settings) -> PaymentProviderInterface:
    if (
        settings.zero_paid_api_policy
        or not settings.allow_paid_providers
        or not settings.billing_live_payments_enabled
        or settings.billing_mode.strip().lower() != "live"
    ):
        return SandboxPaymentProvider()
    return DisabledLivePaymentProvider()


def sign_sandbox_webhook(raw_payload: str, *, secret: str) -> str:
    """Compute HMAC-SHA256 signature for simulated sandbox webhook events."""
    digest = hmac.new(
        secret.encode("utf-8"), raw_payload.encode("utf-8"), hashlib.sha256
    ).hexdigest()
    return f"t=sandbox,v1={digest}"


def verify_sandbox_webhook(raw_payload: str, signature_header: str | None, *, secret: str) -> bool:
    """Verify HMAC-SHA256 sandbox webhook signature in constant time."""
    if not signature_header:
        return False
    expected = hmac.new(
        secret.encode("utf-8"), raw_payload.encode("utf-8"), hashlib.sha256
    ).hexdigest()
    candidate = signature_header.strip()
    if "v1=" in candidate:
        for chunk in candidate.split(","):
            chunk = chunk.strip()
            if chunk.startswith("v1="):
                candidate = chunk[3:]
                break
    return hmac.compare_digest(expected, candidate)
