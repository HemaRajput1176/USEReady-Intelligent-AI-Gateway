"""Routing policy interfaces prepared for Phase 2."""

from abc import ABC, abstractmethod
from dataclasses import dataclass


@dataclass(frozen=True)
class RoutingContext:
    """Inputs evaluated when selecting an upstream provider/model."""

    requested_model: str
    tenant_id: str | None = None
    strategy: str = "priority"


class BaseRoutingPolicy(ABC):
    """Contract for intelligent routing and fallback chain resolution."""

    @abstractmethod
    async def select_targets(self, context: RoutingContext) -> list[str]:
        """Return ordered provider target identifiers for execution."""
