"""Cost, free-tier quota, and zero-paid-API budget enforcement foundation."""

from dataclasses import dataclass
from enum import StrEnum


class PolicyDecisionReason(StrEnum):
    """Reason codes returned by BudgetGuard."""

    ALLOWED = "allowed"
    PAID_PROVIDER_BLOCKED = "paid_provider_blocked"
    FREE_QUOTA_EXHAUSTED = "free_quota_exhausted"
    RATE_LIMIT_REACHED = "rate_limit_reached"
    BUDGET_CAP_REACHED = "budget_cap_reached"


@dataclass(frozen=True)
class ProviderPricingRule:
    """Provider- and model-specific pricing and billing requirement metadata."""

    provider: str
    model_id: str
    input_cost_per_1m_usd: float = 0.0
    output_cost_per_1m_usd: float = 0.0
    is_free_tier: bool = True
    requires_billing: bool = False


@dataclass(frozen=True)
class QuotaPolicy:
    """Quota, rate-limit, and monthly spending limits."""

    rpm_limit: int | None = None
    tpm_limit: int | None = None
    daily_request_limit: int | None = None
    monthly_budget_usd: float = 0.0
    zero_paid_api_policy: bool = True
    allow_paid_providers: bool = False


@dataclass(frozen=True)
class UsageSnapshot:
    """Tracked usage and consumption counters for quota evaluation."""

    requests_today: int = 0
    requests_current_minute: int = 0
    tokens_current_minute: int = 0
    prompt_tokens_total: int = 0
    completion_tokens_total: int = 0
    estimated_monthly_spend_usd: float = 0.0
    free_quota_exhausted: bool = False


@dataclass(frozen=True)
class BudgetEvaluation:
    """Decision returned before dispatching to an upstream provider."""

    allowed: bool
    reason: PolicyDecisionReason
    detail: str


class BudgetGuard:
    """Evaluates whether a provider can be invoked under zero-paid-API rules."""

    @staticmethod
    def estimate_cost_usd(
        pricing: ProviderPricingRule,
        prompt_tokens: int,
        completion_tokens: int,
    ) -> float:
        """Calculate estimated USD spend from token counts and pricing rules."""
        input_cost = (max(0, prompt_tokens) / 1_000_000) * pricing.input_cost_per_1m_usd
        output_cost = (max(0, completion_tokens) / 1_000_000) * pricing.output_cost_per_1m_usd
        return round(input_cost + output_cost, 8)

    @staticmethod
    def evaluate_provider(
        pricing: ProviderPricingRule,
        policy: QuotaPolicy,
        usage: UsageSnapshot,
    ) -> BudgetEvaluation:
        """Block or skip providers that require payment or exhausted free quotas."""
        paid_disallowed = policy.zero_paid_api_policy or not policy.allow_paid_providers

        if paid_disallowed and (
            pricing.requires_billing
            or not pricing.is_free_tier
            or pricing.input_cost_per_1m_usd > 0.0
            or pricing.output_cost_per_1m_usd > 0.0
        ):
            return BudgetEvaluation(
                allowed=False,
                reason=PolicyDecisionReason.PAID_PROVIDER_BLOCKED,
                detail="Provider requires paid billing; blocked by zero-paid-API policy.",
            )

        if usage.free_quota_exhausted:
            return BudgetEvaluation(
                allowed=False,
                reason=PolicyDecisionReason.FREE_QUOTA_EXHAUSTED,
                detail="Provider free-tier quota is exhausted.",
            )

        if policy.rpm_limit is not None and usage.requests_current_minute >= policy.rpm_limit:
            return BudgetEvaluation(
                allowed=False,
                reason=PolicyDecisionReason.RATE_LIMIT_REACHED,
                detail="Requests-per-minute (RPM) limit reached.",
            )

        if policy.tpm_limit is not None and usage.tokens_current_minute >= policy.tpm_limit:
            return BudgetEvaluation(
                allowed=False,
                reason=PolicyDecisionReason.RATE_LIMIT_REACHED,
                detail="Tokens-per-minute (TPM) limit reached.",
            )

        if (
            policy.daily_request_limit is not None
            and usage.requests_today >= policy.daily_request_limit
        ):
            return BudgetEvaluation(
                allowed=False,
                reason=PolicyDecisionReason.FREE_QUOTA_EXHAUSTED,
                detail="Daily free-tier request limit reached.",
            )

        if paid_disallowed and usage.estimated_monthly_spend_usd > 0.0:
            return BudgetEvaluation(
                allowed=False,
                reason=PolicyDecisionReason.BUDGET_CAP_REACHED,
                detail="Paid spending is disallowed under zero-paid-API policy.",
            )

        if (
            not paid_disallowed
            and policy.monthly_budget_usd >= 0.0
            and usage.estimated_monthly_spend_usd >= policy.monthly_budget_usd
        ):
            return BudgetEvaluation(
                allowed=False,
                reason=PolicyDecisionReason.BUDGET_CAP_REACHED,
                detail="Configured monthly spend cap has been reached.",
            )

        return BudgetEvaluation(
            allowed=True,
            reason=PolicyDecisionReason.ALLOWED,
            detail="Eligible under active free/local policy.",
        )
