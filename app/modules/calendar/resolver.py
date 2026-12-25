"""Authoritative working-day resolver.

This is the ONE place that decides whether a school date is a working day,
non-working day, half day, or special working day. The calendar UI, attendance
services and any future domain must call this module instead of reimplementing
the rules.

Deterministic precedence (highest first):

1. Explicit date-specific ``CalendarException`` for the school calendar.
   * PUBLIC_HOLIDAY / SCHOOL_HOLIDAY -> NON_WORKING_DAY
   * SPECIAL_WORKING_DAY             -> SPECIAL_WORKING_DAY
   * HALF_DAY                        -> HALF_DAY
   The partial unique index ``uq_calendar_exceptions_calendar_date_active``
   guarantees at most one exception per calendar per date, so conflicts are
   rejected at write time rather than resolved by query order.
2. Effective weekly working-day rule for the date's weekday: the newest
   ``WorkingDayRule`` with ``effective_from <= date``.
3. Documented default when no calendar or rule exists: Monday-Friday working,
   Saturday-Sunday non-working.

``is_working_day`` is True for WORKING_DAY, HALF_DAY and SPECIAL_WORKING_DAY.
"""
from __future__ import annotations

from bisect import bisect_right
from dataclasses import dataclass, field
from datetime import date, timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import InvalidRequestError, NotFoundError
from app.modules.academic.models import AcademicYear
from app.modules.calendar import repository
from app.modules.calendar.enums import (
    EXCEPTION_CLASSIFICATION,
    DayClassification,
    ResolutionSource,
)
from app.modules.calendar.models import CalendarException, SchoolCalendar, WorkingDayRule

#: Default weekly pattern when a school has not configured one: Mon-Fri working.
DEFAULT_WORKING_WEEKDAYS: frozenset[int] = frozenset({0, 1, 2, 3, 4})
MAX_RANGE_DAYS = 366


@dataclass(slots=True)
class ResolvedDay:
    school_id: str
    academic_year_id: str
    date: date
    weekday: int
    classification: DayClassification
    is_working_day: bool
    is_half_day: bool
    source: ResolutionSource
    exception_id: str | None = None
    exception_type: str | None = None
    exception_name: str | None = None
    exception_version: int | None = None
    description: str | None = None
    reason: str | None = None
    is_within_academic_year: bool = True


@dataclass(slots=True)
class RangeResolution:
    academic_year: AcademicYear
    calendar: SchoolCalendar | None
    days: list[ResolvedDay] = field(default_factory=list)


def _working_flag(classification: DayClassification) -> bool:
    return classification in (
        DayClassification.WORKING_DAY,
        DayClassification.HALF_DAY,
        DayClassification.SPECIAL_WORKING_DAY,
    )


def classify_day(
    on_date: date,
    *,
    exception: CalendarException | None,
    latest_rule: WorkingDayRule | None,
    school_id: str,
    academic_year_id: str,
    within_year: bool = True,
) -> ResolvedDay:
    """Pure classification of one date from its exception and weekly rule."""
    weekday = on_date.weekday()
    if exception is not None:
        classification = EXCEPTION_CLASSIFICATION[exception.exception_type]
        return ResolvedDay(
            school_id=school_id,
            academic_year_id=academic_year_id,
            date=on_date,
            weekday=weekday,
            classification=classification,
            is_working_day=_working_flag(classification),
            is_half_day=classification is DayClassification.HALF_DAY,
            source=ResolutionSource.EXCEPTION,
            exception_id=exception.id,
            exception_type=exception.exception_type,
            exception_name=exception.name,
            exception_version=exception.version,
            description=exception.description,
            reason=exception.reason,
            is_within_academic_year=within_year,
        )

    if latest_rule is not None:
        classification = (
            DayClassification.WORKING_DAY
            if latest_rule.is_working
            else DayClassification.NON_WORKING_DAY
        )
        return ResolvedDay(
            school_id=school_id,
            academic_year_id=academic_year_id,
            date=on_date,
            weekday=weekday,
            classification=classification,
            is_working_day=latest_rule.is_working,
            is_half_day=False,
            source=ResolutionSource.WEEKLY_PATTERN,
            is_within_academic_year=within_year,
        )

    is_working = weekday in DEFAULT_WORKING_WEEKDAYS
    classification = (
        DayClassification.WORKING_DAY if is_working else DayClassification.NON_WORKING_DAY
    )
    return ResolvedDay(
        school_id=school_id,
        academic_year_id=academic_year_id,
        date=on_date,
        weekday=weekday,
        classification=classification,
        is_working_day=is_working,
        is_half_day=False,
        source=ResolutionSource.DEFAULT,
        is_within_academic_year=within_year,
    )


def _rule_lookup(rules: list[WorkingDayRule]) -> dict[int, tuple[list[date], list[WorkingDayRule]]]:
    grouped: dict[int, tuple[list[date], list[WorkingDayRule]]] = {}
    for rule in sorted(rules, key=lambda r: (r.weekday, r.effective_from)):
        dates, items = grouped.setdefault(rule.weekday, ([], []))
        dates.append(rule.effective_from)
        items.append(rule)
    return grouped


def _latest_rule_on(
    grouped: dict[int, tuple[list[date], list[WorkingDayRule]]], weekday: int, on_date: date
) -> WorkingDayRule | None:
    entry = grouped.get(weekday)
    if not entry:
        return None
    dates, items = entry
    idx = bisect_right(dates, on_date) - 1
    if idx < 0:
        return None
    return items[idx]


def _validate_range(from_date: date, to_date: date, max_days: int | None = MAX_RANGE_DAYS) -> None:
    if to_date < from_date:
        raise InvalidRequestError(
            "The end date must be on or after the start date.",
            code="CALENDAR_INVALID_DATE_RANGE",
        )
    if max_days is not None and (to_date - from_date).days + 1 > max_days:
        raise InvalidRequestError(
            f"A calendar range may span at most {max_days} days.",
            code="CALENDAR_INVALID_DATE_RANGE",
        )


async def resolve_range(
    session: AsyncSession,
    school_id: str,
    academic_year_id: str,
    from_date: date,
    to_date: date,
    *,
    max_days: int | None = MAX_RANGE_DAYS,
) -> RangeResolution:
    """Resolve every date in an inclusive range with a bounded number of queries."""
    _validate_range(from_date, to_date, max_days)

    year = await repository.get_academic_year(session, school_id, academic_year_id)
    if year is None:
        raise NotFoundError("The academic year was not found.", code="ACADEMIC_YEAR_NOT_FOUND")

    calendar = await repository.get_calendar_for_year(session, school_id, academic_year_id)

    exceptions_by_date: dict[date, CalendarException] = {}
    grouped: dict[int, tuple[list[date], list[WorkingDayRule]]] = {}
    if calendar is not None:
        exceptions = await repository.exceptions_in_range(
            session, school_id, calendar.id, from_date, to_date
        )
        exceptions_by_date = {e.exception_date: e for e in exceptions}
        rules = await repository.rules_effective_through(
            session, school_id, calendar.id, to_date
        )
        grouped = _rule_lookup(rules)

    days: list[ResolvedDay] = []
    current = from_date
    one_day = timedelta(days=1)
    while current <= to_date:
        weekday = current.weekday()
        rule = _latest_rule_on(grouped, weekday, current)
        days.append(
            classify_day(
                current,
                exception=exceptions_by_date.get(current),
                latest_rule=rule,
                school_id=school_id,
                academic_year_id=academic_year_id,
                within_year=(year.start_date <= current <= year.end_date),
            )
        )
        current += one_day

    return RangeResolution(academic_year=year, calendar=calendar, days=days)


async def resolve_date(
    session: AsyncSession,
    school_id: str,
    academic_year_id: str,
    on_date: date,
) -> ResolvedDay:
    """Resolve one date. Raises NotFound if the academic year is unknown."""
    result = await resolve_range(session, school_id, academic_year_id, on_date, on_date)
    return result.days[0]


async def weekly_pattern_snapshot(
    session: AsyncSession, school_id: str, calendar: SchoolCalendar, effective_on: date
) -> list[dict]:
    """Return the effective weekly configuration for every weekday on a date."""
    rules = await repository.rules_effective_through(session, school_id, calendar.id, effective_on)
    grouped = _rule_lookup(rules)
    days: list[dict] = []
    for weekday in range(7):
        rule = _latest_rule_on(grouped, weekday, effective_on)
        if rule is not None:
            days.append(
                {
                    "weekday": weekday,
                    "is_working": rule.is_working,
                    "effective_from": rule.effective_from,
                    "source": ResolutionSource.WEEKLY_PATTERN,
                }
            )
        else:
            days.append(
                {
                    "weekday": weekday,
                    "is_working": weekday in DEFAULT_WORKING_WEEKDAYS,
                    "effective_from": None,
                    "source": ResolutionSource.DEFAULT,
                }
            )
    return days


def summarize(days: list[ResolvedDay]) -> dict[str, int]:
    summary = {
        "working_days": 0,
        "non_working_days": 0,
        "half_days": 0,
        "special_working_days": 0,
    }
    for day in days:
        if day.classification is DayClassification.WORKING_DAY:
            summary["working_days"] += 1
        elif day.classification is DayClassification.NON_WORKING_DAY:
            summary["non_working_days"] += 1
        elif day.classification is DayClassification.HALF_DAY:
            summary["half_days"] += 1
        elif day.classification is DayClassification.SPECIAL_WORKING_DAY:
            summary["special_working_days"] += 1
    return summary
