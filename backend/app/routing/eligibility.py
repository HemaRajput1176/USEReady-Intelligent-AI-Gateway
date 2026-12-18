"""Routing eligibility filter enforcing verification, health, and zero-paid-budget rules."""

from dataclasses import dataclass
from fastapi import status

from app.core.exceptions import GatewayException
from app.reliability.health_monitor import HealthMonitorEvaluator, ProviderHealthSnapshot
from app.services.cost_quota import (
    BudgetGuard,
    ProviderPricingRule,
    QuotaPolicy,
    UsageSnapshot,
)


class NoEligibleFreeProviderError(GatewayException):
    """Raised when no configured, verified, healthy, free/local provider is available."""

    def __init__(self, detail: str = "No eligible free or local provider is available.") -> None:
        super().__init__(
            message=detail,
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            error_code="NO_ELIGIBLE_PROVIDER",
        )


@dataclass(frozen=True)
class ProviderCandidate:
    """Combined registry, health, pricing, and usage state for routing evaluation."""

    slug: str
    status: str  # discovered | configured | verified | available | unavailable
    is_enabled: bool
    adapter_validated: bool
    health: ProviderHealthSnapshot
    pricing: ProviderPricingRule
    usage: UsageSnapshot


class RoutingEligibilityFilter:
    """Filters provider candidates strictly by verification, health, and zero-paid policy."""

    @staticmethod
    def select_eligible(
        candidates: list[ProviderCandidate],
        policy: QuotaPolicy,
    ) -> list[ProviderCandidate]:
        eligible: list[ProviderCandidate] = []
        for candidate in candidates:
            if not candidate.is_enabled or not candidate.adapter_validated:
                continue
            if candidate.status not in {"verified", "available"}:
                continue

            healthy, _ = HealthMonitorEvaluator.is_healthy_for_routing(candidate.health)
            if not healthy:
                continue

            budget = BudgetGuard.evaluate_provider(
                candidate.pricing,
                policy,
                candidate.usage,
            )
            if not budget.allowed:
                continue

            eligible.append(candidate)

        if not eligible:
            raise NoEligibleFreeProviderError(
                "No configured, verified, and within-quota free/local provider is available."
            )

        return eligible
