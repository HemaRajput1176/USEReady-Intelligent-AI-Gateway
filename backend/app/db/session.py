"""Async SQLAlchemy 2.0 engine, session factory, and health probe."""

import asyncio
from collections.abc import AsyncGenerator

from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.core.config import Settings

_engine: AsyncEngine | None = None
_session_factory: async_sessionmaker[AsyncSession] | None = None


def init_db_engine(settings: Settings) -> AsyncEngine | None:
    """Initialize async database engine when DATABASE_URL is configured."""
    global _engine, _session_factory

    if not settings.database_url:
        return None

    _engine = create_async_engine(
        settings.database_url,
        pool_pre_ping=True,
        pool_size=5,
        max_overflow=10,
        echo=settings.debug,
    )
    _session_factory = async_sessionmaker(
        bind=_engine,
        class_=AsyncSession,
        expire_on_commit=False,
    )
    return _engine


async def dispose_db_engine() -> None:
    """Gracefully dispose active SQLAlchemy engine on shutdown."""
    global _engine, _session_factory
    if _engine is not None:
        await _engine.dispose()
        _engine = None
        _session_factory = None


def get_session_factory() -> async_sessionmaker[AsyncSession] | None:
    """Return initialized async session factory if DATABASE_URL was configured."""
    return _session_factory


async def get_db_session() -> AsyncGenerator[AsyncSession, None]:
    """Dependency yielding an async SQLAlchemy session when configured."""
    if _session_factory is None:
        raise RuntimeError("Database session factory is not initialized.")
    async with _session_factory() as session:
        yield session


async def probe_database(settings: Settings) -> tuple[bool, str | None]:
    """Check database connectivity without leaking credentials in errors."""
    if not settings.database_url:
        return False, "DATABASE_URL not set"

    engine = _engine or create_async_engine(settings.database_url, pool_pre_ping=True)
    should_dispose = _engine is None

    try:
        async with asyncio.timeout(settings.dependency_probe_timeout_seconds):
            async with engine.connect() as conn:
                await conn.execute(text("SELECT 1"))
        return True, None
    except Exception as exc:
        return False, type(exc).__name__
    finally:
        if should_dispose:
            await engine.dispose()
