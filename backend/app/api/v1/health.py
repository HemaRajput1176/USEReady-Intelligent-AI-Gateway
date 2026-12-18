"""Health and readiness endpoint router."""

from fastapi import APIRouter, Response, status

from app.api.dependencies.common import SettingsDep
from app.schemas.health import HealthResponseSchema, ReadinessResponseSchema
from app.services.health_service import get_gateway_health, get_gateway_readiness

router = APIRouter(tags=["Health"])


@router.get(
    "/health",
    response_model=HealthResponseSchema,
    summary="Verify gateway service health",
)
async def health_check(settings: SettingsDep) -> HealthResponseSchema:
    """Verify that the LLM Gateway FastAPI application is running."""
    return await get_gateway_health(settings)


@router.get(
    "/ready",
    response_model=ReadinessResponseSchema,
    summary="Verify strict dependency readiness (returns HTTP 503 if degraded)",
    responses={503: {"model": ReadinessResponseSchema}},
)
async def readiness_check(
    settings: SettingsDep, response: Response
) -> ReadinessResponseSchema:
    """Verify database, required Redis, and non-secret policy readiness."""
    is_ready, payload = await get_gateway_readiness(settings)
    if not is_ready:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return payload
