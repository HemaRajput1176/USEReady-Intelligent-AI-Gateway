"""Async repository for Phase 15 hashed email/reset tokens, transactional outbox, and delivery attempts."""

from datetime import datetime, timedelta, timezone

from sqlalchemy import func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.email import (
    EmailDeliveryAttemptRecord,
    EmailOutboxRecord,
    EmailVerificationTokenRecord,
    PasswordResetTokenRecord,
)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _ensure_utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


class EmailDeliveryRepository:
    """Persistence operations for verification/reset tokens, outbox jobs, and delivery telemetry."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    # ------------------------------------------------------------------
    # Email Verification Tokens
    # ------------------------------------------------------------------

    async def revoke_active_verification_tokens(self, user_id: str) -> int:
        now = _utcnow()
        res = await self.session.execute(
            update(EmailVerificationTokenRecord)
            .where(
                EmailVerificationTokenRecord.user_id == user_id,
                EmailVerificationTokenRecord.consumed_at.is_(None),
                EmailVerificationTokenRecord.revoked_at.is_(None),
            )
            .values(revoked_at=now)
        )
        return int(res.rowcount or 0)

    async def create_verification_token(
        self,
        *,
        user_id: str,
        email: str,
        token_hash: str,
        expires_at: datetime,
        outbox_id: str | None = None,
        request_metadata: dict[str, object] | None = None,
    ) -> EmailVerificationTokenRecord:
        rec = EmailVerificationTokenRecord(
            user_id=user_id,
            email=email.strip().lower(),
            token_hash=token_hash,
            outbox_id=outbox_id,
            request_metadata=request_metadata or {},
            expires_at=expires_at,
        )
        self.session.add(rec)
        await self.session.flush()
        return rec

    async def get_verification_token_by_hash(
        self, token_hash: str
    ) -> EmailVerificationTokenRecord | None:
        stmt = select(EmailVerificationTokenRecord).where(
            EmailVerificationTokenRecord.token_hash == token_hash
        )
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def consume_verification_token_atomically(self, token_id: str) -> bool:
        """Atomically mark a single-use verification token consumed once; returns False on replay."""
        now = _utcnow()
        res = await self.session.execute(
            update(EmailVerificationTokenRecord)
            .where(
                EmailVerificationTokenRecord.id == token_id,
                EmailVerificationTokenRecord.consumed_at.is_(None),
                EmailVerificationTokenRecord.revoked_at.is_(None),
                EmailVerificationTokenRecord.expires_at > now,
            )
            .values(consumed_at=now)
            .execution_options(synchronize_session=False)
        )
        return int(res.rowcount or 0) == 1

    # ------------------------------------------------------------------
    # Password Reset Tokens
    # ------------------------------------------------------------------

    async def revoke_active_password_reset_tokens(self, user_id: str) -> int:
        now = _utcnow()
        res = await self.session.execute(
            update(PasswordResetTokenRecord)
            .where(
                PasswordResetTokenRecord.user_id == user_id,
                PasswordResetTokenRecord.consumed_at.is_(None),
                PasswordResetTokenRecord.revoked_at.is_(None),
            )
            .values(revoked_at=now)
        )
        return int(res.rowcount or 0)

    async def create_password_reset_token(
        self,
        *,
        user_id: str,
        token_hash: str,
        expires_at: datetime,
        outbox_id: str | None = None,
        request_metadata: dict[str, object] | None = None,
    ) -> PasswordResetTokenRecord:
        rec = PasswordResetTokenRecord(
            user_id=user_id,
            token_hash=token_hash,
            outbox_id=outbox_id,
            request_metadata=request_metadata or {},
            expires_at=expires_at,
        )
        self.session.add(rec)
        await self.session.flush()
        return rec

    async def get_password_reset_token_by_hash(
        self, token_hash: str
    ) -> PasswordResetTokenRecord | None:
        stmt = select(PasswordResetTokenRecord).where(
            PasswordResetTokenRecord.token_hash == token_hash
        )
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def consume_password_reset_token_atomically(self, token_id: str) -> bool:
        """Atomically mark a single-use password reset token consumed once."""
        now = _utcnow()
        res = await self.session.execute(
            update(PasswordResetTokenRecord)
            .where(
                PasswordResetTokenRecord.id == token_id,
                PasswordResetTokenRecord.consumed_at.is_(None),
                PasswordResetTokenRecord.revoked_at.is_(None),
                PasswordResetTokenRecord.expires_at > now,
            )
            .values(consumed_at=now)
            .execution_options(synchronize_session=False)
        )
        return int(res.rowcount or 0) == 1

    # ------------------------------------------------------------------
    # Transactional Outbox & Delivery Attempts
    # ------------------------------------------------------------------

    async def count_active_queue_depth(self) -> int:
        stmt = select(func.count(EmailOutboxRecord.id)).where(
            EmailOutboxRecord.status.in_(["QUEUED", "RETRY_SCHEDULED", "PROCESSING"])
        )
        return int((await self.session.execute(stmt)).scalar_one())

    async def create_outbox_message(
        self,
        *,
        message_id: str,
        recipient_user_id: str | None,
        organization_id: str | None,
        recipient_email: str,
        email_type: str,
        template_version: str,
        subject: str,
        metadata_json: dict[str, object],
        encrypted_payload: str | None,
        provider_name: str,
        status: str,
        max_attempts: int,
        last_error_code: str | None = None,
        last_error_summary: str | None = None,
    ) -> EmailOutboxRecord:
        now = _utcnow()
        rec = EmailOutboxRecord(
            message_id=message_id,
            recipient_user_id=recipient_user_id,
            organization_id=organization_id,
            recipient_email=recipient_email.strip().lower(),
            email_type=email_type,
            template_version=template_version,
            subject=subject[:240],
            metadata_json=metadata_json,
            encrypted_payload=encrypted_payload,
            provider_name=provider_name,
            status=status,
            scheduled_at=now,
            max_attempts=max_attempts,
            last_error_code=last_error_code,
            last_error_summary=last_error_summary[:240] if last_error_summary else None,
        )
        self.session.add(rec)
        await self.session.flush()
        return rec

    async def get_outbox_by_id(self, outbox_id: str) -> EmailOutboxRecord | None:
        return (
            await self.session.execute(
                select(EmailOutboxRecord).where(EmailOutboxRecord.id == outbox_id)
            )
        ).scalar_one_or_none()

    async def get_outbox_by_message_id(self, message_id: str) -> EmailOutboxRecord | None:
        return (
            await self.session.execute(
                select(EmailOutboxRecord).where(EmailOutboxRecord.message_id == message_id)
            )
        ).scalar_one_or_none()

    async def recover_stale_processing_locks(self, *, stale_after_seconds: int = 120) -> int:
        now = _utcnow()
        cutoff = now - timedelta(seconds=max(30, stale_after_seconds))
        res = await self.session.execute(
            update(EmailOutboxRecord)
            .where(
                EmailOutboxRecord.status == "PROCESSING",
                or_(
                    EmailOutboxRecord.locked_at.is_(None),
                    EmailOutboxRecord.locked_at <= cutoff,
                ),
            )
            .values(
                status="RETRY_SCHEDULED",
                locked_at=None,
                locked_by=None,
                next_retry_at=now,
                last_error_code="worker_restart_recovered",
                last_error_summary="Recovered interrupted PROCESSING job after worker restart.",
            )
            .execution_options(synchronize_session=False)
        )
        return int(res.rowcount or 0)

    async def claim_due_outbox_ids(
        self, *, worker_id: str, batch_size: int = 10
    ) -> list[str]:
        """Atomically claim due outbox rows for a single worker cycle."""
        now = _utcnow()
        candidate_stmt = (
            select(EmailOutboxRecord.id)
            .where(
                or_(
                    EmailOutboxRecord.status == "QUEUED",
                    (
                        (EmailOutboxRecord.status == "RETRY_SCHEDULED")
                        & (
                            or_(
                                EmailOutboxRecord.next_retry_at.is_(None),
                                EmailOutboxRecord.next_retry_at <= now,
                            )
                        )
                    ),
                ),
                EmailOutboxRecord.scheduled_at <= now,
            )
            .order_by(EmailOutboxRecord.scheduled_at.asc())
            .limit(batch_size)
        )
        candidates = list((await self.session.execute(candidate_stmt)).scalars().all())
        claimed: list[str] = []
        for item_id in candidates:
            upd = await self.session.execute(
                update(EmailOutboxRecord)
                .where(
                    EmailOutboxRecord.id == item_id,
                    EmailOutboxRecord.status.in_(["QUEUED", "RETRY_SCHEDULED"]),
                )
                .values(status="PROCESSING", locked_at=now, locked_by=worker_id)
                .execution_options(synchronize_session=False)
            )
            if int(upd.rowcount or 0) == 1:
                claimed.append(item_id)
        return claimed

    async def add_delivery_attempt(
        self,
        *,
        outbox_id: str,
        attempt_number: int,
        provider: str,
        status: str,
        response_code: int | None,
        sanitized_error_code: str | None,
        sanitized_error_detail: str | None,
        duration_ms: int | None,
    ) -> EmailDeliveryAttemptRecord:
        rec = EmailDeliveryAttemptRecord(
            outbox_id=outbox_id,
            attempt_number=attempt_number,
            provider=provider,
            status=status,
            response_code=response_code,
            sanitized_error_code=sanitized_error_code,
            sanitized_error_detail=(
                sanitized_error_detail[:240] if sanitized_error_detail else None
            ),
            duration_ms=duration_ms,
        )
        self.session.add(rec)
        await self.session.flush()
        return rec

    async def list_outbox(
        self,
        *,
        status_filter: str | None = None,
        email_type: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[EmailOutboxRecord], int]:
        stmt = select(EmailOutboxRecord)
        cnt_stmt = select(func.count(EmailOutboxRecord.id))
        if status_filter:
            stmt = stmt.where(EmailOutboxRecord.status == status_filter)
            cnt_stmt = cnt_stmt.where(EmailOutboxRecord.status == status_filter)
        if email_type:
            stmt = stmt.where(EmailOutboxRecord.email_type == email_type)
            cnt_stmt = cnt_stmt.where(EmailOutboxRecord.email_type == email_type)
        total = int((await self.session.execute(cnt_stmt)).scalar_one())
        rows = list(
            (
                await self.session.execute(
                    stmt.order_by(EmailOutboxRecord.created_at.desc())
                    .limit(limit)
                    .offset(offset)
                )
            )
            .scalars()
            .all()
        )
        return rows, total

    async def list_delivery_attempts(
        self,
        *,
        outbox_id: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[EmailDeliveryAttemptRecord], int]:
        stmt = select(EmailDeliveryAttemptRecord)
        cnt_stmt = select(func.count(EmailDeliveryAttemptRecord.id))
        if outbox_id:
            stmt = stmt.where(EmailDeliveryAttemptRecord.outbox_id == outbox_id)
            cnt_stmt = cnt_stmt.where(EmailDeliveryAttemptRecord.outbox_id == outbox_id)
        total = int((await self.session.execute(cnt_stmt)).scalar_one())
        rows = list(
            (
                await self.session.execute(
                    stmt.order_by(EmailDeliveryAttemptRecord.attempted_at.desc())
                    .limit(limit)
                    .offset(offset)
                )
            )
            .scalars()
            .all()
        )
        return rows, total

    async def get_queue_stats(self) -> dict[str, int]:
        rows = (
            await self.session.execute(
                select(EmailOutboxRecord.status, func.count(EmailOutboxRecord.id)).group_by(
                    EmailOutboxRecord.status
                )
            )
        ).all()
        counts = {str(status): int(cnt) for status, cnt in rows}
        return {
            "total": sum(counts.values()),
            "queued": counts.get("QUEUED", 0),
            "processing": counts.get("PROCESSING", 0),
            "submitted": counts.get("SUBMITTED", 0) + counts.get("DELIVERY_CONFIRMED", 0),
            "retry_scheduled": counts.get("RETRY_SCHEDULED", 0),
            "failed": counts.get("FAILED", 0),
            "dead_letter": counts.get("DEAD_LETTER", 0),
        }
