"""Calendar data access — school-scoped."""
from __future__ import annotations

from datetime import date

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.pagination import CursorPage, CursorParams
from app.db.repository import paginate_cursor
from app.modules.academic.models import AcademicYear
from app.modules.calendar.models import (
    CalendarException,
    SchoolCalendar,
    SchoolEvent,
    WorkingDayRule,
)


async def lock_school_calendar_writes(session: AsyncSession, school_id: str) -> None:
    """Serialize calendar writes and attendance-session creation per school.

    Calendar changes and attendance creation must not race: attendance checks
    a date's classification and commits a session while another request turns
    that date into a holiday. Both paths take this transaction-scoped advisory
    lock so they run in a deterministic order.
    """
    await session.execute(
        text("SELECT pg_advisory_xact_lock(hashtext(:school_id)::bigint)"),
        {"school_id": school_id},
    )


async def get_academic_year(
    session: AsyncSession, school_id: str, academic_year_id: str
) -> AcademicYear | None:
    stmt = select(AcademicYear).where(
        AcademicYear.id == academic_year_id,
        AcademicYear.school_id == school_id,
        AcademicYear.deleted_at.is_(None),
    )
    return (await session.scalars(stmt)).first()


async def get_calendar_by_id(
    session: AsyncSession, school_id: str, calendar_id: str
) -> SchoolCalendar | None:
    stmt = select(SchoolCalendar).where(
        SchoolCalendar.id == calendar_id,
        SchoolCalendar.school_id == school_id,
        SchoolCalendar.deleted_at.is_(None),
    )
    return (await session.scalars(stmt)).first()


async def get_calendar_for_year(
    session: AsyncSession, school_id: str, academic_year_id: str
) -> SchoolCalendar | None:
    stmt = select(SchoolCalendar).where(
        SchoolCalendar.school_id == school_id,
        SchoolCalendar.academic_year_id == academic_year_id,
        SchoolCalendar.deleted_at.is_(None),
    )
    return (await session.scalars(stmt)).first()


async def list_calendars(
    session: AsyncSession,
    school_id: str,
    params: CursorParams,
    *,
    academic_year_id: str | None = None,
) -> CursorPage[SchoolCalendar]:
    stmt = select(SchoolCalendar).where(
        SchoolCalendar.school_id == school_id,
        SchoolCalendar.deleted_at.is_(None),
    )
    if academic_year_id:
        stmt = stmt.where(SchoolCalendar.academic_year_id == academic_year_id)
    return await paginate_cursor(session, stmt, params, model=SchoolCalendar)


# ---------------------------------------------------------------------------
# Weekly pattern
# ---------------------------------------------------------------------------


async def list_working_day_rules(
    session: AsyncSession, school_id: str, calendar_id: str
) -> list[WorkingDayRule]:
    stmt = (
        select(WorkingDayRule)
        .where(
            WorkingDayRule.school_id == school_id,
            WorkingDayRule.calendar_id == calendar_id,
        )
        .order_by(WorkingDayRule.weekday, WorkingDayRule.effective_from.desc())
    )
    return list((await session.scalars(stmt)).all())


async def get_working_day_rule(
    session: AsyncSession, school_id: str, calendar_id: str, weekday: int, effective_from: date
) -> WorkingDayRule | None:
    stmt = select(WorkingDayRule).where(
        WorkingDayRule.school_id == school_id,
        WorkingDayRule.calendar_id == calendar_id,
        WorkingDayRule.weekday == weekday,
        WorkingDayRule.effective_from == effective_from,
    )
    return (await session.scalars(stmt)).first()


async def rules_effective_through(
    session: AsyncSession, school_id: str, calendar_id: str, through: date
) -> list[WorkingDayRule]:
    stmt = (
        select(WorkingDayRule)
        .where(
            WorkingDayRule.school_id == school_id,
            WorkingDayRule.calendar_id == calendar_id,
            WorkingDayRule.effective_from <= through,
        )
        .order_by(WorkingDayRule.weekday, WorkingDayRule.effective_from)
    )
    return list((await session.scalars(stmt)).all())


# ---------------------------------------------------------------------------
# Exceptions
# ---------------------------------------------------------------------------


async def get_exception_by_id(
    session: AsyncSession, school_id: str, exception_id: str
) -> CalendarException | None:
    stmt = select(CalendarException).where(
        CalendarException.id == exception_id,
        CalendarException.school_id == school_id,
        CalendarException.deleted_at.is_(None),
    )
    return (await session.scalars(stmt)).first()


async def get_exception_for_date(
    session: AsyncSession, school_id: str, calendar_id: str, exception_date: date
) -> CalendarException | None:
    stmt = select(CalendarException).where(
        CalendarException.school_id == school_id,
        CalendarException.calendar_id == calendar_id,
        CalendarException.exception_date == exception_date,
        CalendarException.deleted_at.is_(None),
    )
    return (await session.scalars(stmt)).first()


async def list_exceptions(
    session: AsyncSession,
    school_id: str,
    calendar_id: str,
    *,
    from_date: date | None = None,
    to_date: date | None = None,
    exception_type: str | None = None,
) -> list[CalendarException]:
    stmt = select(CalendarException).where(
        CalendarException.school_id == school_id,
        CalendarException.calendar_id == calendar_id,
        CalendarException.deleted_at.is_(None),
    )
    if from_date is not None:
        stmt = stmt.where(CalendarException.exception_date >= from_date)
    if to_date is not None:
        stmt = stmt.where(CalendarException.exception_date <= to_date)
    if exception_type is not None:
        stmt = stmt.where(CalendarException.exception_type == exception_type)
    stmt = stmt.order_by(CalendarException.exception_date)
    return list((await session.scalars(stmt)).all())


async def exceptions_in_range(
    session: AsyncSession, school_id: str, calendar_id: str, from_date: date, to_date: date
) -> list[CalendarException]:
    return await list_exceptions(
        session, school_id, calendar_id, from_date=from_date, to_date=to_date
    )


# ---------------------------------------------------------------------------
# Events
# ---------------------------------------------------------------------------


async def get_event_by_id(
    session: AsyncSession, school_id: str, event_id: str
) -> SchoolEvent | None:
    stmt = select(SchoolEvent).where(
        SchoolEvent.id == event_id,
        SchoolEvent.school_id == school_id,
        SchoolEvent.deleted_at.is_(None),
    )
    return (await session.scalars(stmt)).first()


async def list_events(
    session: AsyncSession,
    school_id: str,
    *,
    calendar_id: str | None = None,
    academic_year_id: str | None = None,
    from_date: date | None = None,
    to_date: date | None = None,
    category: str | None = None,
    limit: int = 500,
) -> list[SchoolEvent]:
    stmt = select(SchoolEvent).where(
        SchoolEvent.school_id == school_id,
        SchoolEvent.deleted_at.is_(None),
    )
    if calendar_id is not None:
        stmt = stmt.where(SchoolEvent.calendar_id == calendar_id)
    if academic_year_id is not None:
        stmt = stmt.where(SchoolEvent.academic_year_id == academic_year_id)
    if from_date is not None:
        stmt = stmt.where(SchoolEvent.end_date >= from_date)
    if to_date is not None:
        stmt = stmt.where(SchoolEvent.start_date <= to_date)
    if category is not None:
        stmt = stmt.where(SchoolEvent.category == category)
    stmt = stmt.order_by(SchoolEvent.start_date, SchoolEvent.title).limit(limit)
    return list((await session.scalars(stmt)).all())
