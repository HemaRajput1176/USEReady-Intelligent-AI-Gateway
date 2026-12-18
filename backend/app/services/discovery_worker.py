"""Asynchronous periodic discovery worker with overlap prevention and Redis locking."""

import asyncio
from contextlib import suppress
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import logging
import uuid

from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.core.config import Settings
from app.db.redis import get_redis_client
from app.db.session import get_session_factory
from app.repositories.registry_repository import RegistryRepository
from app.services.discovery_service import ProviderDiscoveryService

logger = logging.getLogger("gateway.discovery.worker")

_RELEASE_LOCK_LUA = """
if redis.call("GET", KEYS[1]) == ARGV[1] then
  return redis.call("DEL", KEYS[1])
end
return 0
"""


@dataclass(frozen=True)
class ProviderSyncOutcome:
    """Summary of a single provider discovery sync."""

    provider_slug: str
    status: str
    models_added: int
    models_updated: int
    models_deprecated: int
    error_message: str | None = None


@dataclass(frozen=True)
class WorkerCycleReport:
    """Result returned by a full discovery cycle."""

    status: str  # completed | skipped | already_running | lock_held
    trigger_type: str
    database_connected: bool
    started_at: datetime
    completed_at: datetime
    results: tuple[ProviderSyncOutcome, ...] = ()
    detail: str | None = None


class DiscoveryWorker:
    """Manages periodic background and manual model discovery without blocking startup."""

    LOCK_KEY = "gw:discovery:lock"

    def __init__(
        self,
        settings: Settings,
        discovery_service: ProviderDiscoveryService | None = None,
        redis_client_override: Redis | None = None,
    ) -> None:
        self._settings = settings
        self._discovery = discovery_service or ProviderDiscoveryService()
        self._redis_override = redis_client_override
        self._local_lock = asyncio.Lock()
        self._task: asyncio.Task[None] | None = None
        self._stop_event = asyncio.Event()
        self._running = False
        self._in_progress = False
        self._last_run_at: datetime | None = None
        self._next_scheduled_run_at: datetime | None = None
        self._last_report: WorkerCycleReport | None = None

    @property
    def is_running(self) -> bool:
        return self._running

    @property
    def is_in_progress(self) -> bool:
        return self._in_progress

    def _get_redis(self) -> Redis | None:
        return self._redis_override if self._redis_override is not None else get_redis_client()

    async def _acquire_distributed_lock(self, token: str) -> tuple[bool, bool]:
        """Return (acquired, redis_lock_used)."""
        client = self._get_redis()
        if client is None:
            return True, False
        lock_ttl = max(30, int(self._settings.discovery_timeout_seconds * 10))
        try:
            ok = await client.set(self.LOCK_KEY, token, nx=True, ex=lock_ttl)
            return bool(ok), True
        except (RedisError, TimeoutError, OSError):
            return True, False

    async def _release_distributed_lock(self, token: str) -> None:
        client = self._get_redis()
        if client is None:
            return
        try:
            await client.eval(_RELEASE_LOCK_LUA, 1, self.LOCK_KEY, token)
        except (RedisError, TimeoutError, OSError):
            return

    def start(self) -> None:
        """Start periodic discovery task without blocking FastAPI startup."""
        if not self._settings.discovery_enabled or self._task is not None:
            return
        self._stop_event.clear()
        self._running = True
        self._next_scheduled_run_at = datetime.now(timezone.utc) + timedelta(
            minutes=max(1, self._settings.discovery_interval_minutes)
        )
        self._task = asyncio.create_task(self._loop(), name="discovery-worker")
        logger.info(
            "Discovery worker started interval_minutes=%d",
            self._settings.discovery_interval_minutes,
        )

    async def stop(self) -> None:
        """Gracefully stop periodic discovery loop."""
        self._running = False
        self._stop_event.set()
        if self._task is not None:
            self._task.cancel()
            with suppress(asyncio.CancelledError):
                await self._task
            self._task = None
        logger.info("Discovery worker stopped")

    async def _loop(self) -> None:
        interval_seconds = max(60, self._settings.discovery_interval_minutes * 60)
        while not self._stop_event.is_set():
            try:
                await asyncio.wait_for(self._stop_event.wait(), timeout=interval_seconds)
                break
            except TimeoutError:
                await self.run_once(trigger_type="scheduled")
                self._next_scheduled_run_at = datetime.now(timezone.utc) + timedelta(
                    seconds=interval_seconds
                )

    async def run_once(self, *, trigger_type: str = "manual") -> WorkerCycleReport:
        """Execute one isolated discovery cycle across enabled free/local providers."""
        started = datetime.now(timezone.utc)

        if self._local_lock.locked():
            return WorkerCycleReport(
                status="already_running",
                trigger_type=trigger_type,
                database_connected=get_session_factory() is not None,
                started_at=started,
                completed_at=datetime.now(timezone.utc),
                detail="Discovery run is already in progress on this instance.",
            )

        async with self._local_lock:
            lock_token = str(uuid.uuid4())
            acquired, redis_used = await self._acquire_distributed_lock(lock_token)
            if not acquired:
                return WorkerCycleReport(
                    status="lock_held",
                    trigger_type=trigger_type,
                    database_connected=get_session_factory() is not None,
                    started_at=started,
                    completed_at=datetime.now(timezone.utc),
                    detail="Distributed Redis discovery lock is currently held by another instance.",
                )

            self._in_progress = True
            outcomes: list[ProviderSyncOutcome] = []
            try:
                session_factory = get_session_factory()
                if session_factory is None or not self._settings.database_url:
                    report = WorkerCycleReport(
                        status="skipped",
                        trigger_type=trigger_type,
                        database_connected=False,
                        started_at=started,
                        completed_at=datetime.now(timezone.utc),
                        detail="PostgreSQL is not configured; discovery cycle skipped.",
                    )
                    self._last_report = report
                    return report

                async with session_factory() as session:
                    repo = RegistryRepository(session)
                    providers = await repo.list_enabled_providers()

                for provider in providers:
                    try:
                        async with session_factory() as p_session:
                            async with p_session.begin():
                                p_repo = RegistryRepository(p_session)
                                p_list = await p_repo.list_enabled_providers()
                                target_provider = next(
                                    (p for p in p_list if p.id == provider.id), None
                                )
                                if target_provider is None:
                                    continue
                                run_rec = await self._discovery.sync_provider(
                                    session=p_session,
                                    provider=target_provider,
                                    settings=self._settings,
                                    trigger_type=trigger_type,
                                )
                                outcomes.append(
                                    ProviderSyncOutcome(
                                        provider_slug=run_rec.provider_slug,
                                        status=run_rec.status,
                                        models_added=run_rec.models_added,
                                        models_updated=run_rec.models_updated,
                                        models_deprecated=run_rec.models_deprecated,
                                        error_message=run_rec.error_message,
                                    )
                                )
                    except Exception as exc:
                        logger.warning(
                            "Isolated discovery error provider=%s err=%s",
                            provider.slug,
                            type(exc).__name__,
                        )
                        outcomes.append(
                            ProviderSyncOutcome(
                                provider_slug=provider.slug,
                                status="failed",
                                models_added=0,
                                models_updated=0,
                                models_deprecated=0,
                                error_message=f"Sync error ({type(exc).__name__})",
                            )
                        )

                completed = datetime.now(timezone.utc)
                self._last_run_at = completed
                report = WorkerCycleReport(
                    status="completed",
                    trigger_type=trigger_type,
                    database_connected=True,
                    started_at=started,
                    completed_at=completed,
                    results=tuple(outcomes),
                    detail=(
                        f"Processed {len(outcomes)} enabled provider(s)"
                        f"{' with Redis lock' if redis_used else ''}."
                    ),
                )
                self._last_report = report
                logger.info(
                    "Discovery cycle finished trigger=%s providers=%d",
                    trigger_type,
                    len(outcomes),
                )
                return report
            finally:
                self._in_progress = False
                if redis_used:
                    await self._release_distributed_lock(lock_token)

    def get_status(self) -> dict[str, object]:
        return {
            "enabled": self._settings.discovery_enabled,
            "running": self._running,
            "in_progress": self._in_progress,
            "interval_minutes": self._settings.discovery_interval_minutes,
            "last_run_at": self._last_run_at,
            "next_scheduled_run_at": self._next_scheduled_run_at,
            "redis_lock_available": self._get_redis() is not None,
            "last_report": self._last_report,
        }
