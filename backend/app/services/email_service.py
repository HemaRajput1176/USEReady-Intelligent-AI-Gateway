"""Transactional email outbox service, retry backoff, rate limiter, and background delivery worker."""

import asyncio
from collections import deque
from contextlib import suppress
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import hashlib
import json
import logging
import secrets
import time
import uuid

from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.exceptions import (
    DependencyUnavailableError,
    GatewayException,
    RateLimitExhaustedError,
)
from app.core.logging import redact_sensitive_text
from app.core.security import SecretVault
from app.db.redis import get_redis_client
from app.db.session import get_session_factory
from app.models.email import EmailOutboxRecord
from app.models.saas import OrganizationInvitationRecord
from app.repositories.email_repository import EmailDeliveryRepository
from app.services.email_providers import (
    EmailConfigurationService,
    EmailDeliveryMessage,
    EmailProviderInterface,
    SMTPEmailProvider,
)
from app.services.email_templates import EmailTemplateRenderer, build_safe_action_url

logger = logging.getLogger("gateway.email")

_RELEASE_LOCK_LUA = """
if redis.call("GET", KEYS[1]) == ARGV[1] then
  return redis.call("DEL", KEYS[1])
end
return 0
"""

_AUTH_RL_LUA = """
local key = KEYS[1]
local limit = tonumber(ARGV[1])
local ttl = tonumber(ARGV[2])
local cur = tonumber(redis.call("GET", key) or "0")
if (cur + 1) > limit then
  local rem_ttl = redis.call("TTL", key)
  if rem_ttl < 1 then rem_ttl = ttl end
  return {0, cur, rem_ttl}
end
local next_v = redis.call("INCR", key)
if next_v == 1 then
  redis.call("EXPIRE", key, ttl)
end
return {1, next_v, ttl}
"""


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _outbox_aad(message_id: str) -> str:
    return f"email_outbox:{message_id}"


class EmailRetryService:
    """Bounded exponential backoff with jitter for transient SMTP failures."""

    @staticmethod
    def compute_next_retry(*, attempt_number: int, base_seconds: int = 15) -> datetime:
        exp = min(8, max(0, attempt_number - 1))
        delay = min(3600, max(1, base_seconds) * (2**exp))
        jitter = secrets.randbelow(max(2, min(15, max(2, delay // 4))))
        return _utcnow() + timedelta(seconds=delay + jitter)


class PublicEndpointRateLimiter:
    """Abuse protection for public auth/email-triggering endpoints (Redis primary + dev fallback)."""

    _memory_windows: dict[str, deque[float]] = {}

    @classmethod
    def reset_memory_fallback(cls) -> None:
        cls._memory_windows.clear()

    @classmethod
    async def check_and_consume(
        cls,
        settings: Settings,
        *,
        action: str,
        identity_key: str,
        limit: int | None = None,
        window_seconds: int = 60,
        redis_override: Redis | None = None,
    ) -> None:
        if not settings.rate_limit_enabled:
            return
        max_req = max(1, int(limit if limit is not None else settings.email_auth_rate_limit_rpm))
        digest = hashlib.sha256(identity_key.strip().lower().encode("utf-8")).hexdigest()[:24]
        bucket = int(time.time() // window_seconds)
        redis_key = f"gw:rl:auth:{action}:{digest}:{bucket}"

        client = redis_override if redis_override is not None else get_redis_client()
        if client is not None:
            try:
                res = await client.eval(
                    _AUTH_RL_LUA, 1, redis_key, str(max_req), str(window_seconds)
                )
                allowed = int(res[0]) == 1
                retry_after = max(1, int(res[2]))
                if not allowed:
                    raise RateLimitExhaustedError(
                        f"Too many '{action}' requests. Please retry later.",
                        retry_after_seconds=retry_after,
                        quota_context={
                            "limit_type": f"auth_{action}_rpm",
                            "current_usage": int(res[1]),
                            "limit": max_req,
                            "remaining": 0,
                        },
                    )
                return
            except RateLimitExhaustedError:
                raise
            except (RedisError, TimeoutError, OSError) as exc:
                if settings.redis_required and settings.environment.strip().lower() == "production":
                    raise DependencyUnavailableError(
                        "Rate-limiting protection is temporarily unavailable."
                    ) from exc

        if (
            settings.redis_required
            and settings.environment.strip().lower() == "production"
        ):
            raise DependencyUnavailableError(
                "Distributed rate limiting is required in production."
            )

        # Fail-safe bounded in-process sliding window when Redis is absent/unavailable in non-prod
        # (ensures Redis absence never silently disables abuse protection)
        now = time.monotonic()
        mem_key = f"{action}:{digest}"
        dq = cls._memory_windows.setdefault(mem_key, deque())
        while dq and (now - dq[0]) >= window_seconds:
            dq.popleft()
        if len(dq) >= max_req:
            retry_after = max(1, int(window_seconds - (now - dq[0])))
            raise RateLimitExhaustedError(
                f"Too many '{action}' requests. Please retry later.",
                retry_after_seconds=retry_after,
                quota_context={
                    "limit_type": f"auth_{action}_rpm",
                    "current_usage": len(dq),
                    "limit": max_req,
                    "remaining": 0,
                },
            )
        dq.append(now)


@dataclass(frozen=True)
class EnqueuedEmailResult:
    """Result describing newly queued outbox message and honest transport readiness."""

    outbox: EmailOutboxRecord
    delivery_status: str  # queued | pending_email_provider
    smtp_configured: bool


class EmailService:
    """Enqueues transactional emails into PostgreSQL outbox with encrypted ephemeral URLs."""

    @staticmethod
    async def enqueue_email(
        session: AsyncSession,
        *,
        settings: Settings,
        recipient_email: str,
        email_type: str,
        recipient_user_id: str | None = None,
        organization_id: str | None = None,
        metadata: dict[str, object] | None = None,
        action_path: str | None = None,
        raw_token: str | None = None,
    ) -> EnqueuedEmailResult:
        repo = EmailDeliveryRepository(session)
        queue_depth = await repo.count_active_queue_depth()
        if queue_depth >= max(10, int(settings.email_max_queue_depth)):
            raise GatewayException(
                "Transactional email queue is at capacity; please retry shortly.",
                status_code=429,
                error_code="email_queue_full",
                retry_after_seconds=30,
            )

        clean_metadata = dict(metadata or {})
        action_url: str | None = None
        if action_path:
            action_url = build_safe_action_url(settings, action_path, raw_token)

        rendered = EmailTemplateRenderer.render(
            email_type=email_type,
            settings=settings,
            metadata=clean_metadata,
            action_url=action_url,
        )

        message_id = f"<{uuid.uuid4().hex}@useready.local>"
        encrypted_payload: str | None = None
        if action_url:
            vault = SecretVault.from_settings(settings)
            encrypted_payload = vault.encrypt(
                json.dumps({"action_url": action_url}),
                aad=_outbox_aad(message_id),
            )

        cfg = EmailConfigurationService.inspect(settings)
        outbox = await repo.create_outbox_message(
            message_id=message_id,
            recipient_user_id=recipient_user_id,
            organization_id=organization_id,
            recipient_email=recipient_email,
            email_type=email_type,
            template_version=rendered.template_version,
            subject=rendered.subject,
            metadata_json=clean_metadata,
            encrypted_payload=encrypted_payload,
            provider_name=cfg.provider,
            status="QUEUED",
            max_attempts=max(1, int(settings.email_max_retries)),
            last_error_code=None if cfg.configured else cfg.status_code,
            last_error_summary=None if cfg.configured else cfg.status_message,
        )
        return EnqueuedEmailResult(
            outbox=outbox,
            delivery_status="queued" if cfg.configured else "pending_email_provider",
            smtp_configured=cfg.configured,
        )


class EmailQueueService:
    """Claims and processes queued transactional outbox items reliably and idempotently."""

    @staticmethod
    def _decrypt_action_url(outbox: EmailOutboxRecord, settings: Settings) -> str | None:
        if not outbox.encrypted_payload:
            return None
        vault = SecretVault.from_settings(settings)
        raw = vault.decrypt(outbox.encrypted_payload, aad=_outbox_aad(outbox.message_id))
        parsed = json.loads(raw)
        if isinstance(parsed, dict) and isinstance(parsed.get("action_url"), str):
            return str(parsed["action_url"])
        return None

    @classmethod
    async def process_outbox_item(
        cls,
        *,
        session_factory,  # type: ignore[no-untyped-def]
        settings: Settings,
        outbox_id: str,
        provider_override: EmailProviderInterface | None = None,
        redis_client: Redis | None = None,
    ) -> str:
        """Process one claimed outbox item safely; returns resulting outbox status."""
        lock_token = uuid.uuid4().hex
        lock_key = f"gw:email:lock:{outbox_id}"
        acquired_redis = False
        if redis_client is not None:
            try:
                ok = await redis_client.set(lock_key, lock_token, nx=True, ex=60)
                if not ok:
                    return "LOCK_HELD"
                acquired_redis = True
            except (RedisError, TimeoutError, OSError):
                acquired_redis = False

        try:
            async with session_factory() as session:
                repo = EmailDeliveryRepository(session)
                outbox = await repo.get_outbox_by_id(outbox_id)
                if outbox is None:
                    return "NOT_FOUND"
                if outbox.status in {"SUBMITTED", "DELIVERY_CONFIRMED"}:
                    return outbox.status

                recipient = outbox.recipient_email
                email_type = outbox.email_type
                message_id = outbox.message_id
                metadata = dict(outbox.metadata_json or {})
                attempt_no = int(outbox.attempts or 0) + 1
                max_attempts = int(outbox.max_attempts or settings.email_max_retries)

                try:
                    action_url = cls._decrypt_action_url(outbox, settings)
                except Exception:
                    async with session.begin():
                        row = await repo.get_outbox_by_id(outbox_id)
                        if row is not None:
                            row.status = "FAILED"
                            row.failed_at = _utcnow()
                            row.locked_at = None
                            row.locked_by = None
                            row.last_error_code = "payload_decrypt_failed"
                            row.last_error_summary = "Unable to decrypt ephemeral delivery payload."
                            await repo.add_delivery_attempt(
                                outbox_id=row.id,
                                attempt_number=attempt_no,
                                provider=row.provider_name,
                                status="FAILED",
                                response_code=None,
                                sanitized_error_code="payload_decrypt_failed",
                                sanitized_error_detail="Unable to decrypt ephemeral delivery payload.",
                                duration_ms=0,
                            )
                    return "FAILED"

            rendered = EmailTemplateRenderer.render(
                email_type=email_type,
                settings=settings,
                metadata=metadata,
                action_url=action_url,
            )
            provider = provider_override or SMTPEmailProvider(settings)
            started = time.perf_counter()
            result = await provider.send_email(
                EmailDeliveryMessage(
                    message_id=message_id,
                    recipient_email=recipient,
                    subject=rendered.subject,
                    text_body=rendered.text_body,
                    html_body=rendered.html_body,
                )
            )
            duration_ms = max(0, int((time.perf_counter() - started) * 1000))

            async with session_factory() as session:
                async with session.begin():
                    repo = EmailDeliveryRepository(session)
                    row = await repo.get_outbox_by_id(outbox_id)
                    if row is None:
                        return "NOT_FOUND"
                    now = _utcnow()
                    row.locked_at = None
                    row.locked_by = None
                    row.provider_name = result.provider_name

                    if result.accepted:
                        row.attempts = attempt_no
                        row.status = result.status
                        row.sent_at = now
                        row.failed_at = None
                        row.next_retry_at = None
                        row.last_error_code = None
                        row.last_error_summary = None
                        # Scrub ephemeral encrypted URL once SMTP server confirms submission
                        row.encrypted_payload = None
                        await repo.add_delivery_attempt(
                            outbox_id=row.id,
                            attempt_number=attempt_no,
                            provider=result.provider_name,
                            status=result.status,
                            response_code=result.response_code,
                            sanitized_error_code=None,
                            sanitized_error_detail=None,
                            duration_ms=duration_ms,
                        )
                        if email_type == "org_invitation" and metadata.get("invitation_id"):
                            await session.execute(
                                update(OrganizationInvitationRecord)
                                .where(
                                    OrganizationInvitationRecord.id
                                    == str(metadata["invitation_id"])
                                )
                                .values(delivery_status="submitted", last_sent_at=now)
                            )
                        logger.info(
                            "Transactional email submitted type=%s message_id=%s attempt=%d",
                            row.email_type,
                            row.message_id,
                            attempt_no,
                        )
                        return row.status

                    if result.status == "PROVIDER_UNCONFIGURED":
                        row.status = "QUEUED"
                        row.last_error_code = result.sanitized_error_code
                        row.last_error_summary = result.sanitized_error_detail
                        await repo.add_delivery_attempt(
                            outbox_id=row.id,
                            attempt_number=max(1, int(row.attempts or 0)),
                            provider=result.provider_name,
                            status="PROVIDER_UNCONFIGURED",
                            response_code=None,
                            sanitized_error_code=result.sanitized_error_code,
                            sanitized_error_detail=result.sanitized_error_detail,
                            duration_ms=duration_ms,
                        )
                        return row.status

                    row.attempts = attempt_no
                    row.last_error_code = result.sanitized_error_code
                    row.last_error_summary = (
                        redact_sensitive_text(result.sanitized_error_detail)
                        if result.sanitized_error_detail
                        else None
                    )

                    if result.uncertain_timeout:
                        row.status = "FAILED"
                        row.failed_at = now
                        row.next_retry_at = None
                    elif result.retryable and attempt_no < max_attempts:
                        row.status = "RETRY_SCHEDULED"
                        row.next_retry_at = EmailRetryService.compute_next_retry(
                            attempt_number=attempt_no,
                            base_seconds=settings.email_base_backoff_seconds,
                        )
                    elif result.retryable and attempt_no >= max_attempts:
                        row.status = "DEAD_LETTER"
                        row.failed_at = now
                        row.next_retry_at = None
                    else:
                        row.status = "FAILED"
                        row.failed_at = now
                        row.next_retry_at = None

                    await repo.add_delivery_attempt(
                        outbox_id=row.id,
                        attempt_number=attempt_no,
                        provider=result.provider_name,
                        status=row.status,
                        response_code=result.response_code,
                        sanitized_error_code=row.last_error_code,
                        sanitized_error_detail=row.last_error_summary,
                        duration_ms=duration_ms,
                    )
                    logger.warning(
                        "Transactional email failure type=%s message_id=%s status=%s code=%s",
                        row.email_type,
                        row.message_id,
                        row.status,
                        row.last_error_code,
                    )
                    return row.status
        finally:
            if acquired_redis and redis_client is not None:
                with suppress(Exception):
                    await redis_client.eval(_RELEASE_LOCK_LUA, 1, lock_key, lock_token)

    @classmethod
    async def run_batch(
        cls,
        *,
        session_factory,  # type: ignore[no-untyped-def]
        settings: Settings,
        worker_id: str,
        provider_override: EmailProviderInterface | None = None,
        redis_client: Redis | None = None,
    ) -> dict[str, int]:
        """Recover stale locks, claim due jobs atomically, and process them."""
        async with session_factory() as session:
            async with session.begin():
                repo = EmailDeliveryRepository(session)
                recovered = await repo.recover_stale_processing_locks()
                claimed_ids = await repo.claim_due_outbox_ids(
                    worker_id=worker_id,
                    batch_size=max(1, int(settings.email_worker_batch_size)),
                )

        summary: dict[str, int] = {
            "recovered": recovered,
            "claimed": len(claimed_ids),
            "submitted": 0,
            "retry_scheduled": 0,
            "failed": 0,
            "dead_letter": 0,
            "unconfigured": 0,
        }
        for item_id in claimed_ids:
            status = await cls.process_outbox_item(
                session_factory=session_factory,
                settings=settings,
                outbox_id=item_id,
                provider_override=provider_override,
                redis_client=redis_client,
            )
            if status in {"SUBMITTED", "DELIVERY_CONFIRMED"}:
                summary["submitted"] += 1
            elif status == "RETRY_SCHEDULED":
                summary["retry_scheduled"] += 1
            elif status == "DEAD_LETTER":
                summary["dead_letter"] += 1
            elif status == "FAILED":
                summary["failed"] += 1
            else:
                summary["unconfigured"] += 1
        return summary


class EmailDeliveryWorker:
    """Asynchronous background worker draining the email outbox with restart recovery."""

    HEARTBEAT_KEY = "gw:email_worker:heartbeat"

    def __init__(
        self,
        *,
        settings: Settings,
        worker_id: str | None = None,
        provider_override: EmailProviderInterface | None = None,
        redis_client_override: Redis | None = None,
    ) -> None:
        self._settings = settings
        self._worker_id = worker_id or f"email-worker-{uuid.uuid4().hex[:8]}"
        self._provider_override = provider_override
        self._redis_override = redis_client_override
        self._task: asyncio.Task[None] | None = None
        self._stop_event = asyncio.Event()
        self._running = False
        self._last_cycle_at: datetime | None = None
        self._last_summary: dict[str, int] | None = None

    def _get_redis(self) -> Redis | None:
        return self._redis_override if self._redis_override is not None else get_redis_client()

    async def _touch_heartbeat(self) -> None:
        client = self._get_redis()
        if client is None:
            return
        with suppress(RedisError, TimeoutError, OSError):
            await client.set(
                self.HEARTBEAT_KEY,
                json.dumps(
                    {
                        "worker_id": self._worker_id,
                        "ts": _utcnow().isoformat(),
                    }
                ),
                ex=60,
            )

    def start(self) -> None:
        if (
            not self._settings.email_worker_enabled
            or not self._settings.email_enabled
            or self._task is not None
        ):
            return
        cfg = EmailConfigurationService.inspect(self._settings)
        if not cfg.configured:
            return
        self._stop_event.clear()
        self._running = True
        self._task = asyncio.create_task(self._loop(), name="email-delivery-worker")
        logger.info("Email delivery worker started worker_id=%s", self._worker_id)

    async def stop(self) -> None:
        self._running = False
        self._stop_event.set()
        if self._task is not None:
            self._task.cancel()
            with suppress(asyncio.CancelledError):
                await self._task
            self._task = None
        logger.info("Email delivery worker stopped worker_id=%s", self._worker_id)

    async def run_once(self) -> dict[str, int]:
        session_factory = get_session_factory()
        if session_factory is None or not self._settings.database_url:
            return {"recovered": 0, "claimed": 0, "submitted": 0, "failed": 0}
        summary = await EmailQueueService.run_batch(
            session_factory=session_factory,
            settings=self._settings,
            worker_id=self._worker_id,
            provider_override=self._provider_override,
            redis_client=self._get_redis(),
        )
        self._last_cycle_at = _utcnow()
        self._last_summary = summary
        await self._touch_heartbeat()
        return summary

    async def _loop(self) -> None:
        # Recover any interrupted jobs immediately on worker startup before polling loop
        with suppress(Exception):
            await self.run_once()
        interval = max(0.5, float(self._settings.email_worker_poll_interval_seconds))
        while not self._stop_event.is_set():
            try:
                await asyncio.wait_for(self._stop_event.wait(), timeout=interval)
                break
            except TimeoutError:
                with suppress(Exception):
                    await self.run_once()

    def get_status(self) -> dict[str, object]:
        return {
            "enabled": bool(self._settings.email_worker_enabled and self._settings.email_enabled),
            "running": self._running,
            "worker_id": self._worker_id,
            "poll_interval_seconds": self._settings.email_worker_poll_interval_seconds,
            "last_cycle_at": self._last_cycle_at.isoformat() if self._last_cycle_at else None,
            "last_summary": self._last_summary,
        }
