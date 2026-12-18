"""SQLAlchemy models for persistent Demo Mode and 100-student synthetic demo dataset."""

from datetime import datetime, timezone
import uuid

from sqlalchemy import Boolean, DateTime, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class DemoSystemSetting(Base):
    """Singleton server-side persistent Demo Mode ON/OFF configuration."""

    __tablename__ = "demo_system_settings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    demo_mode_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    active_batch_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    last_generated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    updated_by: Mapped[str | None] = mapped_column(String(128), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )


class DemoStudentProfile(Base):
    """100 synthetic Indian student profiles for persistent SaaS demo mode."""

    __tablename__ = "demo_student_profiles"
    __table_args__ = (
        UniqueConstraint("display_email", name="uq_demo_student_display_email"),
    )

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid.uuid4())
    )
    demo_batch_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    is_demo: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    data_source: Mapped[str] = mapped_column(
        String(32), nullable=False, default="demo_generator"
    )
    full_name: Mapped[str] = mapped_column(String(120), nullable=False)
    display_email: Mapped[str] = mapped_column(String(180), nullable=False)
    college_name: Mapped[str] = mapped_column(String(160), nullable=False)
    academic_branch: Mapped[str] = mapped_column(String(120), nullable=False)
    academic_year: Mapped[str] = mapped_column(String(32), nullable=False)
    organization_name: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    assigned_role: Mapped[str] = mapped_column(String(32), nullable=False)
    account_status: Mapped[str] = mapped_column(String(32), nullable=False, default="active")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )


class DemoBatchRecord(Base):
    """Tracks every demo record (orgs, requests, audits, invoices, etc.) by batch_id."""

    __tablename__ = "demo_batch_records"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid.uuid4())
    )
    demo_batch_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    record_type: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    record_id: Mapped[str] = mapped_column(String(128), nullable=False)
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )
