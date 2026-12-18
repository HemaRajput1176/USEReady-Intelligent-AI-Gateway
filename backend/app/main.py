"""FastAPI application entrypoint and lifecycle management."""

from contextlib import asynccontextmanager
import logging
from typing import AsyncIterator

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app.api.v1.admin_registry import router as admin_registry_router
from app.api.v1.admin_reliability import router as admin_reliability_router
from app.api.v1.admin_routing import router as admin_routing_router
from app.api.v1.admin_security import router as admin_security_router
from app.api.v1.auth_saas import router as auth_saas_router
from app.api.v1.saas_sessions import router as saas_sessions_router
from app.api.v1.workflows import router as workflows_router
from app.api.v1.demo_data import router as demo_data_router
from app.api.v1.billing import router as billing_router
from app.api.v1.health import router as health_router
from app.api.v1.organizations import router as organizations_router
from app.api.v1.platform_admin import router as platform_admin_router
from app.api.v1.router import v1_router
from app.core.config import Settings, get_settings
from app.core.exceptions import register_exception_handlers
from app.core.logging import configure_logging
from app.db.redis import close_redis_client, init_redis_client
from app.db.session import dispose_db_engine, init_db_engine
from app.middleware.request_context import RequestContextMiddleware
from app.middleware.security import RequestSizeLimitMiddleware, SecurityHeadersMiddleware
from app.services.discovery_worker import DiscoveryWorker
from app.services.email_service import EmailDeliveryWorker, PublicEndpointRateLimiter
from app.services.entitlement_service import EntitlementEngine

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Initialize and cleanly tear down infrastructure foundations."""
    settings: Settings = app.state.settings
    db_engine = init_db_engine(settings)
    redis_client = init_redis_client(settings)
    worker = DiscoveryWorker(settings=settings)
    app.state.discovery_worker = worker
    worker.start()

    email_worker = EmailDeliveryWorker(settings=settings)
    app.state.email_worker = email_worker
    email_worker.start()

    logger.info(
        "Started %s v%s (%s) db_configured=%s redis_configured=%s discovery_enabled=%s email_enabled=%s zero_paid_policy=%s",
        settings.app_name,
        settings.app_version,
        settings.phase,
        db_engine is not None,
        redis_client is not None,
        settings.discovery_enabled,
        settings.email_enabled,
        settings.zero_paid_api_policy,
    )
    try:
        yield
    finally:
        await email_worker.stop()
        await worker.stop()
        await close_redis_client()
        await dispose_db_engine()
        logger.info("Shut down %s", settings.app_name)


def create_app(settings: Settings | None = None) -> FastAPI:
    """Create and configure a modular FastAPI gateway instance."""
    EntitlementEngine.invalidate_all()
    PublicEndpointRateLimiter.reset_memory_fallback()
    resolved_settings = settings or get_settings()
    resolved_settings.validate_production_security()
    configure_logging(resolved_settings.log_level)

    is_prod = resolved_settings.environment.strip().lower() == "production"
    show_docs = (not is_prod) or resolved_settings.expose_docs_in_production

    app = FastAPI(
        title=resolved_settings.app_name,
        version=resolved_settings.app_version,
        description=(
            "Enterprise LLM Gateway foundation with modular routing, "
            "failover, observability, and cost governance architecture."
        ),
        docs_url="/docs" if show_docs else None,
        redoc_url="/redoc" if show_docs else None,
        openapi_url="/openapi.json" if show_docs else None,
        lifespan=lifespan,
    )
    app.state.settings = resolved_settings

    # Note: Starlette executes outermost middleware first; attach SecurityHeaders & RequestContext outside SizeLimit
    app.add_middleware(
        RequestSizeLimitMiddleware,
        max_body_bytes=resolved_settings.max_request_body_bytes,
    )
    app.add_middleware(RequestContextMiddleware)
    app.add_middleware(SecurityHeadersMiddleware)
    if resolved_settings.trusted_hosts and "*" not in resolved_settings.trusted_hosts:
        app.add_middleware(TrustedHostMiddleware, allowed_hosts=resolved_settings.trusted_hosts)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=resolved_settings.cors_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=[
            "Authorization",
            "Content-Type",
            "X-Request-ID",
            "X-Correlation-ID",
            "X-Organization-ID",
        ],
    )

    register_exception_handlers(app)

    app.include_router(health_router)
    app.include_router(auth_saas_router)
    app.include_router(saas_sessions_router)
    app.include_router(workflows_router)
    app.include_router(demo_data_router)
    app.include_router(billing_router)
    app.include_router(organizations_router)
    app.include_router(platform_admin_router)
    app.include_router(admin_registry_router)
    app.include_router(admin_reliability_router)
    app.include_router(admin_routing_router)
    app.include_router(admin_security_router)
    app.include_router(v1_router)

    return app


app = create_app()
