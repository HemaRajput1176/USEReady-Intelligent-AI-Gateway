"""Platform-operator control-plane endpoints strictly isolated from tenant organization roles."""

from fastapi import APIRouter

from app.api.dependencies.auth import PlatformAdminDep
from app.api.dependencies.common import SettingsDep
from app.core.exceptions import DependencyUnavailableError
from app.db.session import get_session_factory
from app.schemas.errors import GatewayErrorResponseSchema
from app.schemas.saas import PlatformOverviewResponse
from app.services.saas_service import SaasService

router = APIRouter(prefix="/platform", tags=["Platform Operator Control Plane"])


@router.get(
    "/overview",
    response_model=PlatformOverviewResponse,
    summary="Platform-wide multi-tenant overview (platform admins only)",
    responses={
        401: {"model": GatewayErrorResponseSchema},
        403: {"model": GatewayErrorResponseSchema},
    },
)
async def get_platform_overview(
    settings: SettingsDep,
    _platform_admin: PlatformAdminDep,
) -> PlatformOverviewResponse:
    session_factory = get_session_factory()
    if session_factory is None or not settings.database_url:
        raise DependencyUnavailableError(
            "PostgreSQL is required for platform operator overview."
        )
    async with session_factory() as session:
        return await SaasService.get_platform_overview(session, settings=settings)
