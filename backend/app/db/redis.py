"""Production-ready asynchronous Redis connection pool and health management."""

import asyncio
import logging

from redis.asyncio import ConnectionPool, Redis
from redis.exceptions import RedisError

from app.core.config import Settings
from app.core.exceptions import DependencyUnavailableError

logger = logging.getLogger("gateway.redis")

_redis_pool: ConnectionPool | None = None
_redis_client: Redis | None = None


def init_redis_client(settings: Settings) -> Redis | None:
    """Initialize pooled async Redis client when REDIS_URL is configured."""
    global _redis_pool, _redis_client
    if not settings.redis_url:
        return None

    _redis_pool = ConnectionPool.from_url(
        settings.redis_url,
        encoding="utf-8",
        decode_responses=True,
        max_connections=settings.redis_max_connections,
        socket_connect_timeout=settings.redis_socket_connect_timeout_seconds,
        socket_timeout=settings.redis_socket_timeout_seconds,
        health_check_interval=30,
        retry_on_timeout=True,
    )
    _redis_client = Redis(connection_pool=_redis_pool)
    return _redis_client


async def close_redis_client() -> None:
    """Gracefully close Redis client and disconnect underlying connection pool."""
    global _redis_pool, _redis_client
    if _redis_client is not None:
        await _redis_client.aclose()
        _redis_client = None
    if _redis_pool is not None:
        await _redis_pool.disconnect()
        _redis_pool = None


def get_redis_client() -> Redis | None:
    """Return initialized pooled Redis client if available."""
    return _redis_client


async def ensure_redis_ready(settings: Settings) -> Redis | None:
    """Verify Redis connectivity; fail closed with 503 if redis_required=True."""
    client = get_redis_client()
    if client is None:
        if settings.redis_required:
            raise DependencyUnavailableError(
                "Distributed Redis service is required but REDIS_URL is not configured."
            )
        return None

    try:
        async with asyncio.timeout(settings.redis_socket_timeout_seconds):
            await client.ping()
        return client
    except (RedisError, TimeoutError, OSError) as exc:
        logger.warning("Redis ping failed (%s)", type(exc).__name__)
        if settings.redis_required:
            raise DependencyUnavailableError(
                "Distributed Redis service is currently unavailable."
            ) from exc
        return None


async def probe_redis(settings: Settings) -> tuple[bool, str | None]:
    """Check Redis connectivity safely without exposing connection secrets."""
    if not settings.redis_url:
        return False, "REDIS_URL not set"

    client = _redis_client or Redis.from_url(
        settings.redis_url,
        encoding="utf-8",
        decode_responses=True,
        socket_connect_timeout=settings.dependency_probe_timeout_seconds,
        socket_timeout=settings.dependency_probe_timeout_seconds,
    )
    should_close = _redis_client is None

    try:
        async with asyncio.timeout(settings.dependency_probe_timeout_seconds):
            pong = await client.ping()
        return bool(pong), None
    except Exception as exc:
        return False, type(exc).__name__
    finally:
        if should_close:
            await client.aclose()
