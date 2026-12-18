"""Reliability and circuit-breaker interfaces prepared for Phase 2."""

from abc import ABC, abstractmethod
from enum import StrEnum


class CircuitState(StrEnum):
    """Standard circuit-breaker states."""

    CLOSED = "closed"
    OPEN = "open"
    HALF_OPEN = "half_open"


class BaseCircuitBreaker(ABC):
    """Contract for distributed provider circuit breaking."""

    @abstractmethod
    async def get_state(self, provider_name: str) -> CircuitState:
        """Retrieve current circuit state for a provider."""

    @abstractmethod
    async def record_success(self, provider_name: str) -> None:
        """Record successful upstream invocation."""

    @abstractmethod
    async def record_failure(self, provider_name: str) -> None:
        """Record upstream failure for threshold evaluation."""
