"""Report period resolution with timezone and academic-year validation."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import get_zone, local_today
from app.core.context import RequestContext
from app.core.errors import InvalidRequestError, NotFoundError
from app.modules.academic.models import AcademicClass, AcademicYear, Cohort
from app.modules.iam.models import School
from app.modules.intelligence.common import require_school
from app.modules.intelligence.schemas import ReportQuery

MAX_REPORT_RANGE_DAYS = 366
DEFAULT_RANGE_DAYS = 30


@dataclass(frozen=True, slots=True)
class Period:
    start_date: date
    end_date: date
    academic_year_id: str | None
    timezone: str

    @property
    def day_count(self) -> int:
        return (self.end_date - self.start_date).days + 1


def validate_date_range(start_date: date, end_date: date, *, max_days: int = MAX_REPORT_RANGE_DAYS) -> None:
    if end_date < start_date:
        raise InvalidRequestError(
            "The report end date must be on or after the start date.",
            code="INVALID_REPORT_DATE_RANGE",
        )
    day_count = (end_date - start_date).days + 1
    if day_count > max_days:
        raise InvalidRequestError(
            f"Report ranges are limited to {max_days} days.",
            code="REPORT_RANGE_TOO_LARGE",
            details={"max_days": max_days, "requested_days": day_count},
        )


async def school_timezone(session: AsyncSession, school_id: str) -> str:
    tz_name = await session.scalar(
        select(School.timezone).where(School.id == school_id, School.deleted_at.is_(None))
    )
    return tz_name or "Asia/Kolkata"


async def resolve_period(
    session: AsyncSession,
    ctx: RequestContext,
    filters: ReportQuery,
) -> Period:
    school_id = require_school(ctx)
    tz_name = await school_timezone(session, school_id)
    today = local_today(tz_name)

    year: AcademicYear | None = None
    if filters.academic_year_id:
        year = await session.scalar(
            select(AcademicYear).where(
                AcademicYear.id == filters.academic_year_id,
                AcademicYear.school_id == school_id,
                AcademicYear.deleted_at.is_(None),
            )
        )
        if year is None:
            raise NotFoundError("The academic year was not found.", code="ACADEMIC_YEAR_NOT_FOUND")

    cohort: Cohort | None = None
    if filters.cohort_id:
        cohort = await session.scalar(
            select(Cohort).where(
                Cohort.id == filters.cohort_id,
                Cohort.school_id == school_id,
                Cohort.deleted_at.is_(None),
            )
        )
        if cohort is None:
            raise NotFoundError("The section was not found.", code="COHORT_NOT_FOUND")
        if filters.academic_year_id and cohort.academic_year_id != filters.academic_year_id:
            raise InvalidRequestError(
                "The selected section does not belong to the selected academic year.",
                code="COHORT_ACADEMIC_YEAR_MISMATCH",
            )

    if filters.academic_class_id:
        academic_class = await session.scalar(
            select(AcademicClass).where(
                AcademicClass.id == filters.academic_class_id,
                AcademicClass.school_id == school_id,
                AcademicClass.deleted_at.is_(None),
            )
        )
        if academic_class is None:
            raise NotFoundError("The class was not found.", code="ACADEMIC_CLASS_NOT_FOUND")
        if cohort is not None and cohort.academic_class_id != filters.academic_class_id:
            raise InvalidRequestError(
                "The selected section does not belong to the selected class.",
                code="COHORT_ACADEMIC_CLASS_MISMATCH",
            )

    if filters.start_date is not None or filters.end_date is not None:
        if year is not None:
            start = filters.start_date or year.start_date
            end = filters.end_date or year.end_date
            if start < year.start_date or end > year.end_date:
                raise InvalidRequestError(
                    "The report period must stay inside the selected academic year.",
                    code="REPORT_RANGE_OUTSIDE_ACADEMIC_YEAR",
                )
        else:
            start = filters.start_date or (today - timedelta(days=DEFAULT_RANGE_DAYS - 1))
            end = filters.end_date or today
    elif year is not None:
        start = year.start_date
        end = year.end_date
    else:
        end = today
        start = end - timedelta(days=DEFAULT_RANGE_DAYS - 1)

    validate_date_range(start, end)
    # Ensure the configured timezone is valid for downstream local day bounds.
    get_zone(tz_name)
    return Period(
        start_date=start,
        end_date=end,
        academic_year_id=filters.academic_year_id,
        timezone=tz_name,
    )
