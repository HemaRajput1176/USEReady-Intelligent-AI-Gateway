"""Provider health monitoring and telemetry evaluation foundation."""

from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class ProviderHealthSnapshot:
    """Observed health and reliability telemetry for a registered provider."""

    provider_slug: str
    is_available: bool
    avg_latency_ms: float | None = None
    error_rate: float = 0.0
    timeout_rate: float = 0.0
    rate_limit_hits: int = 0
    quota_exhausted: bool = False
    available_model_count: int = 0
    last_checked_at: datetime | None = None


@dataclass(frozen=True)
class HealthThresholds:
    """Thresholds determining whether a provider remains eligible for routing."""

    max_error_rate: float = 0.25
    max_timeout_rate: float = 0.20
    max_avg_latency_ms: float = 10_000.0


class HealthMonitorEvaluator:
    """Evaluates whether observed health telemetry passes reliability thresholds."""

    @staticmethod
    def is_healthy_for_routing(
        snapshot: ProviderHealthSnapshot,
        thresholds: HealthThresholds | None = None,
    ) -> tuple[bool, str]:
        limits = thresholds or HealthThresholds()

        if not snapshot.is_available:
            return False, "Provider marked unavailable"
        if snapshot.quota_exhausted:
            return False, "Free-tier quota exhausted"
        if snapshot.available_model_count <= 0:
            return False, "No verified models available"
        if snapshot.error_rate > limits.max_error_rate:
            return False, "Error rate exceeded threshold"
        if snapshot.timeout_rate > limits.max_timeout_rate:
            return False, "Timeout rate exceeded threshold"
        if (
            snapshot.avg_latency_ms is not None
            and snapshot.avg_latency_ms > limits.max_avg_latency_ms
        ):
            return False, "Latency exceeded threshold"

        return True, "Eligible"
