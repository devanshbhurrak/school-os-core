"""Automation definitions and append-only execution history."""
from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.mixins import ActorMixin, PKMixin, TimestampMixin, VersionMixin
from app.db.types import ULIDType, enum_check
from app.modules.automation.enums import (
    AutomationRunStatus,
    AutomationStatus,
    AutomationTriggerType,
    AutomationType,
    ScheduleFrequency,
)


class Automation(
    PKMixin, TimestampMixin, VersionMixin, ActorMixin, Base
):
    """A bounded, school-scoped automation definition."""

    __tablename__ = "automations"

    school_id: Mapped[str] = mapped_column(
        ULIDType, ForeignKey("schools.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    organization_id: Mapped[str] = mapped_column(
        ULIDType, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(String(500), nullable=True)
    automation_type: Mapped[str] = mapped_column(String(40), nullable=False)
    trigger_type: Mapped[str] = mapped_column(String(20), nullable=False)
    schedule_frequency: Mapped[str | None] = mapped_column(String(20), nullable=True)
    schedule_time: Mapped[str | None] = mapped_column(String(5), nullable=True)
    schedule_day_of_week: Mapped[int | None] = mapped_column(Integer, nullable=True)
    schedule_day_of_month: Mapped[int | None] = mapped_column(Integer, nullable=True)
    event_name: Mapped[str | None] = mapped_column(String(80), nullable=True)
    conditions: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    action_config: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default=AutomationStatus.DRAFT.value,
        server_default=AutomationStatus.DRAFT.value,
    )
    next_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        UniqueConstraint("school_id", "name", name="uq_automations_school_name"),
        enum_check("automation_type", AutomationType, "type"),
        enum_check("trigger_type", AutomationTriggerType, "trigger_type"),
        enum_check("status", AutomationStatus, "status"),
        enum_check("schedule_frequency", ScheduleFrequency, "schedule_frequency"),
        Index("ix_automations_school_status", "school_id", "status"),
        Index("ix_automations_school_next_run", "school_id", "status", "next_run_at"),
        CheckConstraint(
            "schedule_time IS NULL OR schedule_time ~ '^([01][0-9]|2[0-3]):[0-5][0-9]$'",
            name="schedule_time_format",
        ),
        CheckConstraint(
            "(trigger_type = 'SCHEDULED' AND schedule_frequency IS NOT NULL AND schedule_time IS NOT NULL) "
            "OR (trigger_type = 'EVENT' AND event_name IS NOT NULL)",
            name="trigger_schedule",
        ),
        CheckConstraint(
            "(schedule_day_of_week IS NULL OR (schedule_day_of_week >= 0 AND schedule_day_of_week <= 6)) "
            "AND (schedule_day_of_month IS NULL OR (schedule_day_of_month >= 1 AND schedule_day_of_month <= 28))",
            name="schedule_day_range",
        ),
    )


class AutomationRun(PKMixin, TimestampMixin, Base):
    """Append-only-ish execution record for one automation occurrence.

    History is deliberately preserved when an automation changes, pauses or is
    archived (FK RESTRICT; no cascade delete).
    """

    __tablename__ = "automation_runs"

    automation_id: Mapped[str] = mapped_column(
        ULIDType, ForeignKey("automations.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    school_id: Mapped[str] = mapped_column(
        ULIDType, ForeignKey("schools.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    organization_id: Mapped[str] = mapped_column(
        ULIDType, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False
    )
    trigger_type: Mapped[str] = mapped_column(String(20), nullable=False)
    occurrence_key: Mapped[str] = mapped_column(String(120), nullable=False)
    status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default=AutomationRunStatus.RUNNING.value,
        server_default=AutomationRunStatus.RUNNING.value,
    )
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")
    scheduled_for: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    result_summary: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )

    __table_args__ = (
        UniqueConstraint(
            "automation_id", "occurrence_key", name="uq_automation_runs_occurrence"
        ),
        enum_check("trigger_type", AutomationTriggerType, "trigger_type"),
        enum_check("status", AutomationRunStatus, "status"),
        Index("ix_automation_runs_automation_created", "automation_id", "created_at"),
        Index("ix_automation_runs_school_created", "school_id", "created_at"),
        Index("ix_automation_runs_school_status", "school_id", "status"),
    )
