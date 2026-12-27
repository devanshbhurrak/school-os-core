"""Shared HR helpers: school-local date, academic year and locks."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import InvalidRequestError, NotFoundError
from app.modules.academic.models import AcademicYear
from app.modules.iam.models import School


async def school_local_today(session: AsyncSession, school_id: str) -> date:
    """Return today's date in the school's configured timezone."""
    tz_name = await session.scalar(
        select(School.timezone).where(School.id == school_id, School.deleted_at.is_(None))
    )
    try:
        tz = ZoneInfo(tz_name or "Asia/Kolkata")
    except Exception:
        try:
            tz = ZoneInfo("Asia/Kolkata")
        except Exception:
            # Windows without tzdata: India has no DST; fixed offset is exact.
            tz = timezone(timedelta(hours=5, minutes=30))
    return datetime.now(tz).date()


async def advisory_lock(session: AsyncSession, key: str) -> None:
    """Transaction-scoped advisory lock keyed by an arbitrary string."""
    await session.execute(
        text("SELECT pg_advisory_xact_lock(hashtext(:key)::bigint)"),
        {"key": key},
    )


async def find_academic_year_for_date(
    session: AsyncSession, school_id: str, on_date: date
) -> AcademicYear:
    stmt = (
        select(AcademicYear)
        .where(
            AcademicYear.school_id == school_id,
            AcademicYear.deleted_at.is_(None),
            AcademicYear.start_date <= on_date,
            AcademicYear.end_date >= on_date,
        )
        .order_by(AcademicYear.start_date.desc())
        .limit(1)
    )
    year = (await session.scalars(stmt)).first()
    if year is None:
        raise InvalidRequestError(
            "The date does not fall inside any academic year.",
            code="HR_DATE_OUTSIDE_ACADEMIC_YEAR",
            details={"date": str(on_date)},
        )
    return year


async def find_academic_year_for_range(
    session: AsyncSession, school_id: str, start_date: date, end_date: date
) -> AcademicYear:
    stmt = (
        select(AcademicYear)
        .where(
            AcademicYear.school_id == school_id,
            AcademicYear.deleted_at.is_(None),
            AcademicYear.start_date <= start_date,
            AcademicYear.end_date >= end_date,
        )
        .order_by(AcademicYear.start_date.desc())
        .limit(1)
    )
    year = (await session.scalars(stmt)).first()
    if year is None:
        # Distinguish "outside any year" from "spans multiple years".
        covering = await find_academic_year_for_date(session, school_id, start_date)
        if covering.end_date < end_date:
            raise InvalidRequestError(
                "The leave date range must stay within one academic year.",
                code="LEAVE_CROSSES_ACADEMIC_YEAR",
                details={"start_date": str(start_date), "end_date": str(end_date)},
            )
        raise NotFoundError(
            "The academic year was not found.", code="ACADEMIC_YEAR_NOT_FOUND"
        )
    return year


def active_on(as_of: date):
    """Reusable filter for an effective assignment active on `as_of`."""
    from sqlalchemy import or_

    return or_
