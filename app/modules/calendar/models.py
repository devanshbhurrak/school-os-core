"""Calendar ORM models — all school-scoped.

Design notes
------------
* ``SchoolCalendar``: exactly one active calendar per (school, academic year).
* ``WorkingDayRule``: effective-dated weekly pattern rows. Each row defines one
  weekday's working status from ``effective_from`` (inclusive). The resolver
  picks the newest row with ``effective_from <= date`` for that weekday, so
  changing the pattern never rewrites historical dates.
* ``CalendarException``: one date-specific exception per calendar per date.
  A partial unique index prevents conflicting exceptions for the same date.
* ``SchoolEvent``: informational school events. Events never change the
  working-day classification by themselves; a school that wants an event day
  to be a half day or holiday creates a calendar exception explicitly.
"""
from __future__ import annotations

from datetime import date

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    ForeignKey,
    Index,
    SmallInteger,
    String,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.mixins import ActorMixin, PKMixin, SoftDeleteMixin, TimestampMixin, VersionMixin
from app.db.types import ULIDType, enum_check
from app.modules.calendar.enums import (
    CalendarExceptionType,
    CalendarStatus,
    EventCategory,
    EventVisibility,
)


class SchoolCalendar(PKMixin, TimestampMixin, VersionMixin, SoftDeleteMixin, ActorMixin, Base):
    """Calendar configuration for one school and academic year."""

    __tablename__ = "school_calendars"

    school_id: Mapped[str] = mapped_column(
        ULIDType, ForeignKey("schools.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    organization_id: Mapped[str] = mapped_column(
        ULIDType, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    academic_year_id: Mapped[str] = mapped_column(
        ULIDType, ForeignKey("academic_years.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(String(500))
    status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default=CalendarStatus.ACTIVE.value,
        server_default=CalendarStatus.ACTIVE.value,
    )

    __table_args__ = (
        enum_check("status", CalendarStatus, "status"),
        Index(
            "uq_school_calendars_school_year_active",
            "school_id",
            "academic_year_id",
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
    )


class WorkingDayRule(PKMixin, TimestampMixin, ActorMixin, Base):
    """Effective-dated weekly working-day configuration for one weekday.

    ``weekday`` uses ISO numbering: 0 = Monday ... 6 = Sunday.
    """

    __tablename__ = "working_day_rules"

    school_id: Mapped[str] = mapped_column(
        ULIDType, ForeignKey("schools.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    organization_id: Mapped[str] = mapped_column(
        ULIDType, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False
    )
    calendar_id: Mapped[str] = mapped_column(
        ULIDType, ForeignKey("school_calendars.id", ondelete="RESTRICT"), nullable=False
    )
    weekday: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    is_working: Mapped[bool] = mapped_column(Boolean, nullable=False)
    effective_from: Mapped[date] = mapped_column(Date, nullable=False)
    reason: Mapped[str | None] = mapped_column(String(500))

    __table_args__ = (
        CheckConstraint("weekday >= 0 AND weekday <= 6", name="weekday_range"),
        Index(
            "uq_working_day_rules_calendar_weekday_effective",
            "calendar_id",
            "weekday",
            "effective_from",
            unique=True,
        ),
        Index(
            "ix_working_day_rules_calendar_effective",
            "calendar_id",
            "effective_from",
        ),
    )


class CalendarException(PKMixin, TimestampMixin, VersionMixin, SoftDeleteMixin, ActorMixin, Base):
    """A date-specific calendar exception (holiday, special working day, half day)."""

    __tablename__ = "calendar_exceptions"

    school_id: Mapped[str] = mapped_column(
        ULIDType, ForeignKey("schools.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    organization_id: Mapped[str] = mapped_column(
        ULIDType, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False
    )
    calendar_id: Mapped[str] = mapped_column(
        ULIDType, ForeignKey("school_calendars.id", ondelete="RESTRICT"), nullable=False
    )
    exception_date: Mapped[date] = mapped_column(Date, nullable=False)
    exception_type: Mapped[str] = mapped_column(String(30), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(String(500))
    reason: Mapped[str | None] = mapped_column(String(500))

    __table_args__ = (
        enum_check("exception_type", CalendarExceptionType, "exception_type"),
        Index(
            "uq_calendar_exceptions_calendar_date_active",
            "calendar_id",
            "exception_date",
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
        Index(
            "ix_calendar_exceptions_school_date",
            "school_id",
            "exception_date",
        ),
    )


class SchoolEvent(PKMixin, TimestampMixin, VersionMixin, SoftDeleteMixin, ActorMixin, Base):
    """Informational school event. Does not change working-day classification."""

    __tablename__ = "school_events"

    school_id: Mapped[str] = mapped_column(
        ULIDType, ForeignKey("schools.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    organization_id: Mapped[str] = mapped_column(
        ULIDType, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False
    )
    academic_year_id: Mapped[str | None] = mapped_column(
        ULIDType, ForeignKey("academic_years.id", ondelete="RESTRICT"), nullable=True, index=True
    )
    calendar_id: Mapped[str | None] = mapped_column(
        ULIDType, ForeignKey("school_calendars.id", ondelete="RESTRICT"), nullable=True
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(String(1000))
    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    end_date: Mapped[date] = mapped_column(Date, nullable=False)
    category: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
        default=EventCategory.GENERAL.value,
        server_default=EventCategory.GENERAL.value,
    )
    visibility: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default=EventVisibility.SCHOOL.value,
        server_default=EventVisibility.SCHOOL.value,
    )

    __table_args__ = (
        enum_check("category", EventCategory, "category"),
        enum_check("visibility", EventVisibility, "visibility"),
        CheckConstraint("end_date >= start_date", name="valid_date_range"),
        Index("ix_school_events_school_dates", "school_id", "start_date", "end_date"),
    )
