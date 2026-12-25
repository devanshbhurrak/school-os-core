"""Calendar business logic: calendars, weekly patterns, exceptions, events, queries."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import RequestContext
from app.core.errors import (
    ConflictError,
    ForbiddenError,
    InvalidRequestError,
    NotFoundError,
    StaleResourceError,
)
from app.modules.academic.academic_years.guards import (
    ensure_year_accepts_new_records,
    ensure_year_allows_changes,
)
from app.modules.academic.models import AcademicYear
from app.modules.calendar import repository, resolver
from app.modules.calendar.enums import (
    EXCEPTION_CLASSIFICATION,
    HOLIDAY_EXCEPTION_TYPES,
    CalendarExceptionType,
    CalendarStatus,
    DayClassification,
)
from app.modules.calendar.models import (
    CalendarException,
    SchoolCalendar,
    SchoolEvent,
    WorkingDayRule,
)
from app.modules.calendar.permissions import P_CALENDAR_RETROACTIVE
from app.modules.calendar.schemas import (
    BulkApplyRead,
    BulkExceptionRequest,
    BulkPreviewRead,
    BulkRowResult,
    CalendarCreate,
    CalendarDaysRead,
    CalendarUpdate,
    DayResolutionRead,
    EventCreate,
    EventUpdate,
    ExceptionCreate,
    ExceptionUpdate,
    WeeklyPatternRead,
    WeeklyPatternUpdate,
)
from app.modules.platform_.audit.service import audit, snapshot

_EXCEPTION_FIELDS = [
    "exception_date",
    "exception_type",
    "name",
    "description",
    "reason",
]
_EVENT_FIELDS = ["title", "description", "start_date", "end_date", "category", "visibility"]
_CALENDAR_FIELDS = ["name", "description", "status", "academic_year_id"]


def _calendar_snapshot(cal: SchoolCalendar) -> dict[str, Any]:
    return snapshot(cal, _CALENDAR_FIELDS)


def _exception_snapshot(exc: CalendarException) -> dict[str, Any]:
    data = snapshot(exc, _EXCEPTION_FIELDS)
    data["exception_date"] = str(exc.exception_date)
    return data


def _event_snapshot(event: SchoolEvent) -> dict[str, Any]:
    data = snapshot(event, _EVENT_FIELDS)
    data["start_date"] = str(event.start_date)
    data["end_date"] = str(event.end_date)
    return data


def _require_school(ctx: RequestContext) -> str:
    if ctx.school_id is None:
        raise InvalidRequestError("No school context is set for this request.", code="TENANT_CONTEXT")
    return ctx.school_id


async def _get_calendar(session: AsyncSession, school_id: str, calendar_id: str) -> SchoolCalendar:
    cal = await repository.get_calendar_by_id(session, school_id, calendar_id)
    if cal is None:
        raise NotFoundError("The school calendar was not found.", code="CALENDAR_NOT_FOUND")
    return cal


async def _get_year(session: AsyncSession, school_id: str, calendar: SchoolCalendar) -> AcademicYear:
    year = await repository.get_academic_year(session, school_id, calendar.academic_year_id)
    if year is None:
        raise NotFoundError("The academic year was not found.", code="ACADEMIC_YEAR_NOT_FOUND")
    return year


def _ensure_calendar_writable(calendar: SchoolCalendar) -> None:
    if calendar.status == CalendarStatus.ARCHIVED.value:
        raise ConflictError(
            "This calendar is archived and cannot be modified.",
            code="CALENDAR_ARCHIVED",
            details={"calendar_id": calendar.id},
        )


def _ensure_within_year(on_date: date, year: AcademicYear) -> None:
    if on_date < year.start_date or on_date > year.end_date:
        raise InvalidRequestError(
            "The date must fall within the academic year date range.",
            code="CALENDAR_DATE_OUTSIDE_ACADEMIC_YEAR",
            details={
                "date": str(on_date),
                "academic_year_start": str(year.start_date),
                "academic_year_end": str(year.end_date),
            },
        )


def _is_retroactive(on_date: date) -> bool:
    return on_date < datetime.now(UTC).date()


def _check_retroactive(
    ctx: RequestContext, on_date: date, reason: str | None, *, action: str
) -> None:
    if not _is_retroactive(on_date):
        return
    if P_CALENDAR_RETROACTIVE.code not in ctx.permissions:
        raise ForbiddenError(
            "You do not have permission to change past calendar dates. "
            "Ask an administrator with retroactive correction permission.",
            code="CALENDAR_RETROACTIVE_FORBIDDEN",
        )
    if not (reason and reason.strip()):
        raise InvalidRequestError(
            f"A reason is required to {action} a past date.",
            code="CALENDAR_RETROACTIVE_REASON_REQUIRED",
            details={"date": str(on_date)},
        )


# ---------------------------------------------------------------------------
# Calendar lifecycle
# ---------------------------------------------------------------------------


async def list_calendars(session: AsyncSession, ctx: RequestContext, params, *, academic_year_id=None):
    school_id = _require_school(ctx)
    return await repository.list_calendars(
        session, school_id, params, academic_year_id=academic_year_id
    )


async def get_calendar(session: AsyncSession, ctx: RequestContext, calendar_id: str) -> SchoolCalendar:
    school_id = _require_school(ctx)
    return await _get_calendar(session, school_id, calendar_id)


async def create_calendar(
    session: AsyncSession, ctx: RequestContext, data: CalendarCreate
) -> SchoolCalendar:
    school_id = _require_school(ctx)
    await repository.lock_school_calendar_writes(session, school_id)

    year = await repository.get_academic_year(session, school_id, data.academic_year_id)
    if year is None:
        raise NotFoundError("The academic year was not found.", code="ACADEMIC_YEAR_NOT_FOUND")
    await ensure_year_accepts_new_records(session, school_id, year.id)

    existing = await repository.get_calendar_for_year(session, school_id, year.id)
    if existing is not None:
        raise ConflictError(
            "A calendar already exists for this academic year.",
            code="CALENDAR_ALREADY_EXISTS",
            details={"calendar_id": existing.id, "academic_year_id": year.id},
        )

    calendar = SchoolCalendar(
        school_id=school_id,
        organization_id=ctx.organization_id,
        academic_year_id=year.id,
        name=data.name or f"Calendar {year.name}",
        description=data.description,
        created_by_id=ctx.user_id,
        updated_by_id=ctx.user_id,
    )
    session.add(calendar)
    await session.flush()

    # Seed the documented default weekly pattern (Mon-Fri working, Sat-Sun off)
    # effective from the academic-year start so the calendar is usable at once.
    for weekday in range(7):
        session.add(
            WorkingDayRule(
                school_id=school_id,
                organization_id=ctx.organization_id,
                calendar_id=calendar.id,
                weekday=weekday,
                is_working=weekday in resolver.DEFAULT_WORKING_WEEKDAYS,
                effective_from=year.start_date,
                reason="Default weekly pattern",
                created_by_id=ctx.user_id,
                updated_by_id=ctx.user_id,
            )
        )
    await session.flush()

    await audit(
        session,
        ctx,
        action="CALENDAR_CREATED",
        entity_type="school_calendar",
        entity_id=calendar.id,
        summary=f"School calendar created for academic year {year.code}",
        after=_calendar_snapshot(calendar),
    )
    return calendar


async def update_calendar(
    session: AsyncSession, ctx: RequestContext, calendar_id: str, data: CalendarUpdate
) -> SchoolCalendar:
    school_id = _require_school(ctx)
    calendar = await _get_calendar(session, school_id, calendar_id)
    await ensure_year_allows_changes(session, school_id, calendar.academic_year_id)
    _ensure_calendar_writable(calendar)
    if calendar.version != data.version:
        raise StaleResourceError()

    before = _calendar_snapshot(calendar)
    if data.name is not None:
        calendar.name = data.name
    if "description" in data.model_fields_set:
        calendar.description = data.description
    calendar.updated_by_id = ctx.user_id
    await session.flush()

    await audit(
        session,
        ctx,
        action="CALENDAR_UPDATED",
        entity_type="school_calendar",
        entity_id=calendar.id,
        summary=f"School calendar {calendar.id} updated",
        before=before,
        after=_calendar_snapshot(calendar),
    )
    return calendar


async def archive_calendar(
    session: AsyncSession, ctx: RequestContext, calendar_id: str, version: int
) -> SchoolCalendar:
    school_id = _require_school(ctx)
    await repository.lock_school_calendar_writes(session, school_id)
    calendar = await _get_calendar(session, school_id, calendar_id)
    await ensure_year_allows_changes(session, school_id, calendar.academic_year_id)
    if calendar.version != version:
        raise StaleResourceError()
    if calendar.status == CalendarStatus.ARCHIVED.value:
        return calendar

    before = _calendar_snapshot(calendar)
    calendar.status = CalendarStatus.ARCHIVED.value
    calendar.archived_at = datetime.now(UTC)
    calendar.updated_by_id = ctx.user_id
    await session.flush()

    await audit(
        session,
        ctx,
        action="CALENDAR_ARCHIVED",
        entity_type="school_calendar",
        entity_id=calendar.id,
        summary=f"School calendar {calendar.id} archived",
        before=before,
        after=_calendar_snapshot(calendar),
    )
    return calendar


# ---------------------------------------------------------------------------
# Weekly working-day pattern
# ---------------------------------------------------------------------------


async def get_weekly_pattern(
    session: AsyncSession, ctx: RequestContext, calendar_id: str, effective_on: date | None = None
) -> WeeklyPatternRead:
    school_id = _require_school(ctx)
    calendar = await _get_calendar(session, school_id, calendar_id)
    await _get_year(session, school_id, calendar)
    on_date = effective_on or datetime.now(UTC).date()
    days = await resolver.weekly_pattern_snapshot(session, school_id, calendar, on_date)
    return WeeklyPatternRead(calendar_id=calendar.id, effective_on=on_date, days=days)


async def update_weekly_pattern(
    session: AsyncSession, ctx: RequestContext, calendar_id: str, data: WeeklyPatternUpdate
) -> WeeklyPatternRead:
    school_id = _require_school(ctx)
    await repository.lock_school_calendar_writes(session, school_id)
    calendar = await _get_calendar(session, school_id, calendar_id)
    _ensure_calendar_writable(calendar)
    year = await _get_year(session, school_id, calendar)
    await ensure_year_accepts_new_records(session, school_id, calendar.academic_year_id)
    _ensure_within_year(data.effective_from, year)
    _check_retroactive(
        ctx, data.effective_from, data.reason, action="change the weekly working-day pattern from"
    )

    before_days = await resolver.weekly_pattern_snapshot(
        session, school_id, calendar, data.effective_from
    )
    changed: list[dict[str, Any]] = []
    for day in data.days:
        rule = await repository.get_working_day_rule(
            session, school_id, calendar.id, day.weekday, data.effective_from
        )
        if rule is None:
            session.add(
                WorkingDayRule(
                    school_id=school_id,
                    organization_id=ctx.organization_id,
                    calendar_id=calendar.id,
                    weekday=day.weekday,
                    is_working=day.is_working,
                    effective_from=data.effective_from,
                    reason=data.reason,
                    created_by_id=ctx.user_id,
                    updated_by_id=ctx.user_id,
                )
            )
            changed.append({"weekday": day.weekday, "is_working": day.is_working})
        elif rule.is_working != day.is_working:
            rule.is_working = day.is_working
            rule.reason = data.reason
            rule.updated_by_id = ctx.user_id
            changed.append({"weekday": day.weekday, "is_working": day.is_working})
    await session.flush()

    after_days = await resolver.weekly_pattern_snapshot(
        session, school_id, calendar, data.effective_from
    )

    def _audit_days(days: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return [
            {
                "weekday": d["weekday"],
                "is_working": d["is_working"],
                "effective_from": str(d["effective_from"]) if d["effective_from"] else None,
                "source": getattr(d["source"], "value", d["source"]),
            }
            for d in days
        ]

    await audit(
        session,
        ctx,
        action="CALENDAR_WEEKLY_PATTERN_UPDATED",
        entity_type="working_day_rule",
        entity_id=calendar.id,
        summary=(
            f"Weekly working-day pattern updated effective {data.effective_from}"
            + (f" (reason: {data.reason})" if data.reason else "")
        ),
        before={"effective_on": str(data.effective_from), "days": _audit_days(before_days)},
        after={
            "effective_on": str(data.effective_from),
            "days": _audit_days(after_days),
            "changed": changed,
        },
    )
    return WeeklyPatternRead(
        calendar_id=calendar.id, effective_on=data.effective_from, days=after_days
    )


# ---------------------------------------------------------------------------
# Calendar exceptions
# ---------------------------------------------------------------------------


async def list_exceptions(
    session: AsyncSession,
    ctx: RequestContext,
    calendar_id: str,
    *,
    from_date: date | None = None,
    to_date: date | None = None,
    exception_type: str | None = None,
) -> list[CalendarException]:
    school_id = _require_school(ctx)
    calendar = await _get_calendar(session, school_id, calendar_id)
    return await repository.list_exceptions(
        session,
        school_id,
        calendar.id,
        from_date=from_date,
        to_date=to_date,
        exception_type=exception_type,
    )


async def get_exception(
    session: AsyncSession, ctx: RequestContext, exception_id: str
) -> CalendarException:
    school_id = _require_school(ctx)
    exc = await repository.get_exception_by_id(session, school_id, exception_id)
    if exc is None:
        raise NotFoundError("The calendar exception was not found.", code="CALENDAR_EXCEPTION_NOT_FOUND")
    return exc


async def create_exception(
    session: AsyncSession, ctx: RequestContext, calendar_id: str, data: ExceptionCreate
) -> CalendarException:
    school_id = _require_school(ctx)
    await repository.lock_school_calendar_writes(session, school_id)
    calendar = await _get_calendar(session, school_id, calendar_id)
    _ensure_calendar_writable(calendar)
    year = await _get_year(session, school_id, calendar)
    await ensure_year_accepts_new_records(session, school_id, calendar.academic_year_id)
    _ensure_within_year(data.exception_date, year)
    _check_retroactive(ctx, data.exception_date, data.reason, action="add")

    existing = await repository.get_exception_for_date(
        session, school_id, calendar.id, data.exception_date
    )
    if existing is not None:
        raise ConflictError(
            "A calendar exception already exists for this date. Update the existing entry "
            "to change its classification.",
            code="CALENDAR_EXCEPTION_CONFLICT",
            details={
                "date": str(data.exception_date),
                "existing_exception_id": existing.id,
                "existing_exception_type": existing.exception_type,
            },
        )

    exc = CalendarException(
        school_id=school_id,
        organization_id=ctx.organization_id,
        calendar_id=calendar.id,
        exception_date=data.exception_date,
        exception_type=data.exception_type.value,
        name=data.name,
        description=data.description,
        reason=data.reason,
        created_by_id=ctx.user_id,
        updated_by_id=ctx.user_id,
    )
    session.add(exc)
    await session.flush()

    await audit(
        session,
        ctx,
        action="CALENDAR_EXCEPTION_CREATED",
        entity_type="calendar_exception",
        entity_id=exc.id,
        summary=f"{data.exception_type.value} {data.name!r} created for {data.exception_date}",
        after=_exception_snapshot(exc),
    )
    return exc


async def update_exception(
    session: AsyncSession, ctx: RequestContext, exception_id: str, data: ExceptionUpdate
) -> CalendarException:
    school_id = _require_school(ctx)
    await repository.lock_school_calendar_writes(session, school_id)
    exc = await repository.get_exception_by_id(session, school_id, exception_id)
    if exc is None:
        raise NotFoundError("The calendar exception was not found.", code="CALENDAR_EXCEPTION_NOT_FOUND")
    calendar = await _get_calendar(session, school_id, exc.calendar_id)
    _ensure_calendar_writable(calendar)
    await ensure_year_allows_changes(session, school_id, calendar.academic_year_id)
    if exc.version != data.version:
        raise StaleResourceError()

    new_type = data.exception_type.value if data.exception_type is not None else exc.exception_type
    reason = data.reason if "reason" in data.model_fields_set else exc.reason
    overrides_holiday = new_type == CalendarExceptionType.SPECIAL_WORKING_DAY.value and (
        exc.exception_type in HOLIDAY_EXCEPTION_TYPES
    )
    if overrides_holiday and not (reason and reason.strip()):
        raise InvalidRequestError(
            "A reason is required to make a holiday a special working day.",
            code="CALENDAR_REASON_REQUIRED",
            details={"date": str(exc.exception_date)},
        )
    _check_retroactive(
        ctx, exc.exception_date, reason, action="change"
    )

    before = _exception_snapshot(exc)
    if data.exception_type is not None:
        exc.exception_type = new_type
    if data.name is not None:
        exc.name = data.name
    if "description" in data.model_fields_set:
        exc.description = data.description
    if "reason" in data.model_fields_set:
        exc.reason = data.reason
    exc.updated_by_id = ctx.user_id
    await session.flush()

    await audit(
        session,
        ctx,
        action="CALENDAR_EXCEPTION_UPDATED",
        entity_type="calendar_exception",
        entity_id=exc.id,
        summary=f"Calendar exception {exc.id} updated for {exc.exception_date}",
        before=before,
        after=_exception_snapshot(exc),
    )
    return exc


async def delete_exception(
    session: AsyncSession,
    ctx: RequestContext,
    exception_id: str,
    version: int,
    reason: str | None = None,
) -> None:
    school_id = _require_school(ctx)
    await repository.lock_school_calendar_writes(session, school_id)
    exc = await repository.get_exception_by_id(session, school_id, exception_id)
    if exc is None:
        raise NotFoundError("The calendar exception was not found.", code="CALENDAR_EXCEPTION_NOT_FOUND")
    calendar = await _get_calendar(session, school_id, exc.calendar_id)
    _ensure_calendar_writable(calendar)
    await ensure_year_allows_changes(session, school_id, calendar.academic_year_id)
    if exc.version != version:
        raise StaleResourceError()
    _check_retroactive(ctx, exc.exception_date, reason, action="remove")

    before = _exception_snapshot(exc)
    exc.deleted_at = datetime.now(UTC)
    exc.updated_by_id = ctx.user_id
    await session.flush()

    await audit(
        session,
        ctx,
        action="CALENDAR_EXCEPTION_DELETED",
        entity_type="calendar_exception",
        entity_id=exc.id,
        summary=(
            f"Calendar exception {exc.exception_type} {exc.name!r} removed for {exc.exception_date}"
            + (f" (reason: {reason})" if reason else "")
        ),
        before=before,
    )


# ---------------------------------------------------------------------------
# Bulk holiday configuration
# ---------------------------------------------------------------------------


@dataclass(slots=True)
class _BulkRow:
    date: date
    exception_type: str
    name: str
    description: str | None
    status: str = "VALID"  # VALID | EXISTS | ERROR
    error_code: str | None = None
    message: str | None = None


async def _plan_bulk(
    session: AsyncSession,
    ctx: RequestContext,
    school_id: str,
    calendar: SchoolCalendar,
    year: AcademicYear,
    data: BulkExceptionRequest,
) -> list[_BulkRow]:
    """Expand ranges and validate every date. Never writes."""
    rows: list[_BulkRow] = []
    total = 0
    for item in data.items:
        current = item.start_date
        while current <= item.end_date:
            total += 1
            if total > 2000:
                raise InvalidRequestError(
                    "A bulk request may cover at most 2000 dates.",
                    code="CALENDAR_INVALID_DATE_RANGE",
                )
            rows.append(
                _BulkRow(
                    date=current,
                    exception_type=item.exception_type.value,
                    name=item.name,
                    description=item.description,
                )
            )
            current += timedelta(days=1)

    existing = {
        e.exception_date: e
        for e in await repository.list_exceptions(session, school_id, calendar.id)
    }

    seen: dict[date, _BulkRow] = {}
    has_retro_permission = P_CALENDAR_RETROACTIVE.code in ctx.permissions
    for row in rows:
        if row.date < year.start_date or row.date > year.end_date:
            row.status = "ERROR"
            row.error_code = "CALENDAR_DATE_OUTSIDE_ACADEMIC_YEAR"
            row.message = "The date is outside the academic year."
            continue
        if _is_retroactive(row.date):
            if not has_retro_permission:
                row.status = "ERROR"
                row.error_code = "CALENDAR_RETROACTIVE_FORBIDDEN"
                row.message = "Past dates require retroactive correction permission."
                continue
            if not (data.reason and data.reason.strip()):
                row.status = "ERROR"
                row.error_code = "CALENDAR_RETROACTIVE_REASON_REQUIRED"
                row.message = "A reason is required to configure past dates."
                continue
        prior = seen.get(row.date)
        if prior is not None:
            if prior.exception_type == row.exception_type and prior.name == row.name:
                row.status = "EXISTS"
                row.error_code = "CALENDAR_EXCEPTION_DUPLICATE"
                row.message = "Duplicate entry in this request."
            else:
                row.status = "ERROR"
                row.error_code = "CALENDAR_EXCEPTION_CONFLICT"
                row.message = "Conflicting entries for the same date in this request."
            continue
        seen[row.date] = row

        db_existing = existing.get(row.date)
        if db_existing is not None:
            if db_existing.exception_type == row.exception_type and db_existing.name == row.name:
                row.status = "EXISTS"
                row.error_code = "CALENDAR_EXCEPTION_DUPLICATE"
                row.message = "An identical exception already exists."
            else:
                row.status = "ERROR"
                row.error_code = "CALENDAR_EXCEPTION_CONFLICT"
                row.message = "A different calendar exception already exists for this date."
    return rows


def _bulk_counts(rows: list[_BulkRow]) -> tuple[int, int, int, int]:
    valid = sum(1 for r in rows if r.status == "VALID")
    dup = sum(1 for r in rows if r.status == "EXISTS")
    conflict = sum(
        1
        for r in rows
        if r.status == "ERROR" and r.error_code == "CALENDAR_EXCEPTION_CONFLICT"
    )
    errors = sum(1 for r in rows if r.status == "ERROR")
    return valid, dup, conflict, errors


def _to_row_result(row: _BulkRow) -> BulkRowResult:
    status = row.status
    if status == "VALID":
        status = "CREATED"
    return BulkRowResult(
        date=row.date,
        status=status,
        exception_type=row.exception_type,
        name=row.name,
        error_code=row.error_code,
        message=row.message,
    )


async def preview_bulk_exceptions(
    session: AsyncSession, ctx: RequestContext, calendar_id: str, data: BulkExceptionRequest
) -> BulkPreviewRead:
    school_id = _require_school(ctx)
    calendar = await _get_calendar(session, school_id, calendar_id)
    year = await _get_year(session, school_id, calendar)
    rows = await _plan_bulk(session, ctx, school_id, calendar, year, data)
    valid, dup, conflict, errors = _bulk_counts(rows)
    return BulkPreviewRead(
        valid_count=valid,
        duplicate_count=dup,
        conflict_count=conflict,
        error_count=errors,
        results=[_to_row_result(r) for r in rows],
    )


async def apply_bulk_exceptions(
    session: AsyncSession, ctx: RequestContext, calendar_id: str, data: BulkExceptionRequest
) -> BulkApplyRead:
    """Atomic bulk apply. Any invalid/conflicting row rejects the whole request."""
    school_id = _require_school(ctx)
    await repository.lock_school_calendar_writes(session, school_id)
    calendar = await _get_calendar(session, school_id, calendar_id)
    _ensure_calendar_writable(calendar)
    year = await _get_year(session, school_id, calendar)
    await ensure_year_accepts_new_records(session, school_id, calendar.academic_year_id)

    rows = await _plan_bulk(session, ctx, school_id, calendar, year, data)
    valid, dup, conflict, errors = _bulk_counts(rows)
    if errors > 0:
        raise ConflictError(
            "Some entries conflict with existing calendar exceptions or are invalid. "
            "Review the preview and fix the listed dates.",
            code="CALENDAR_BULK_INVALID",
            details={
                "valid_count": valid,
                "duplicate_count": dup,
                "conflict_count": conflict,
                "error_count": errors,
                "results": [r.model_dump(mode="json") for r in [_to_row_result(x) for x in rows]],
            },
        )

    to_create = [r for r in rows if r.status == "VALID"]
    for row in to_create:
        session.add(
            CalendarException(
                school_id=school_id,
                organization_id=ctx.organization_id,
                calendar_id=calendar.id,
                exception_date=row.date,
                exception_type=row.exception_type,
                name=row.name,
                description=row.description,
                reason=data.reason,
                created_by_id=ctx.user_id,
                updated_by_id=ctx.user_id,
            )
        )
    await session.flush()

    await audit(
        session,
        ctx,
        action="CALENDAR_BULK_EXCEPTIONS_CREATED",
        entity_type="school_calendar",
        entity_id=calendar.id,
        summary=(
            f"Bulk calendar exceptions applied: {len(to_create)} created, "
            f"{dup} skipped as duplicates"
            + (f" (reason: {data.reason})" if data.reason else "")
        ),
        after={
            "created_count": len(to_create),
            "skipped_count": dup,
            "dates": [str(r.date) for r in to_create],
        },
    )
    return BulkApplyRead(
        created_count=len(to_create),
        skipped_count=dup,
        results=[_to_row_result(r) for r in rows],
    )


# ---------------------------------------------------------------------------
# School events (informational; never change working-day classification)
# ---------------------------------------------------------------------------


async def list_events(
    session: AsyncSession,
    ctx: RequestContext,
    calendar_id: str,
    *,
    from_date: date | None = None,
    to_date: date | None = None,
    category: str | None = None,
) -> list[SchoolEvent]:
    school_id = _require_school(ctx)
    calendar = await _get_calendar(session, school_id, calendar_id)
    return await repository.list_events(
        session,
        school_id,
        calendar_id=calendar.id,
        academic_year_id=calendar.academic_year_id,
        from_date=from_date,
        to_date=to_date,
        category=category,
    )


async def get_event(session: AsyncSession, ctx: RequestContext, event_id: str) -> SchoolEvent:
    school_id = _require_school(ctx)
    event = await repository.get_event_by_id(session, school_id, event_id)
    if event is None:
        raise NotFoundError("The school event was not found.", code="CALENDAR_EVENT_NOT_FOUND")
    return event


async def create_event(
    session: AsyncSession, ctx: RequestContext, calendar_id: str, data: EventCreate
) -> SchoolEvent:
    school_id = _require_school(ctx)
    await repository.lock_school_calendar_writes(session, school_id)
    calendar = await _get_calendar(session, school_id, calendar_id)
    _ensure_calendar_writable(calendar)
    year = await _get_year(session, school_id, calendar)
    await ensure_year_accepts_new_records(session, school_id, calendar.academic_year_id)
    if data.end_date < data.start_date:
        raise InvalidRequestError(
            "The event end date must be on or after the start date.",
            code="CALENDAR_INVALID_DATE_RANGE",
        )
    _ensure_within_year(data.start_date, year)
    _ensure_within_year(data.end_date, year)
    if data.academic_year_id is not None and data.academic_year_id != calendar.academic_year_id:
        raise InvalidRequestError(
            "The event academic year must match the calendar academic year.",
            code="CALENDAR_DATE_OUTSIDE_ACADEMIC_YEAR",
        )

    event = SchoolEvent(
        school_id=school_id,
        organization_id=ctx.organization_id,
        academic_year_id=calendar.academic_year_id,
        calendar_id=calendar.id,
        title=data.title,
        description=data.description,
        start_date=data.start_date,
        end_date=data.end_date,
        category=data.category.value,
        visibility=data.visibility.value,
        created_by_id=ctx.user_id,
        updated_by_id=ctx.user_id,
    )
    session.add(event)
    await session.flush()

    await audit(
        session,
        ctx,
        action="CALENDAR_EVENT_CREATED",
        entity_type="school_event",
        entity_id=event.id,
        summary=f"School event {event.title!r} created for {event.start_date} to {event.end_date}",
        after=_event_snapshot(event),
    )
    return event


async def update_event(
    session: AsyncSession, ctx: RequestContext, event_id: str, data: EventUpdate
) -> SchoolEvent:
    school_id = _require_school(ctx)
    await repository.lock_school_calendar_writes(session, school_id)
    event = await repository.get_event_by_id(session, school_id, event_id)
    if event is None:
        raise NotFoundError("The school event was not found.", code="CALENDAR_EVENT_NOT_FOUND")
    if event.academic_year_id is not None:
        await ensure_year_allows_changes(session, school_id, event.academic_year_id)
    if event.version != data.version:
        raise StaleResourceError()

    new_start = data.start_date or event.start_date
    new_end = data.end_date or event.end_date
    if new_end < new_start:
        raise InvalidRequestError(
            "The event end date must be on or after the start date.",
            code="CALENDAR_INVALID_DATE_RANGE",
        )
    if event.calendar_id is not None:
        calendar = await _get_calendar(session, school_id, event.calendar_id)
        _ensure_calendar_writable(calendar)
        year = await _get_year(session, school_id, calendar)
        _ensure_within_year(new_start, year)
        _ensure_within_year(new_end, year)

    before = _event_snapshot(event)
    if data.title is not None:
        event.title = data.title
    if "description" in data.model_fields_set:
        event.description = data.description
    event.start_date = new_start
    event.end_date = new_end
    if data.category is not None:
        event.category = data.category.value
    if data.visibility is not None:
        event.visibility = data.visibility.value
    event.updated_by_id = ctx.user_id
    await session.flush()

    await audit(
        session,
        ctx,
        action="CALENDAR_EVENT_UPDATED",
        entity_type="school_event",
        entity_id=event.id,
        summary=f"School event {event.id} updated",
        before=before,
        after=_event_snapshot(event),
    )
    return event


async def delete_event(
    session: AsyncSession, ctx: RequestContext, event_id: str, version: int
) -> None:
    school_id = _require_school(ctx)
    await repository.lock_school_calendar_writes(session, school_id)
    event = await repository.get_event_by_id(session, school_id, event_id)
    if event is None:
        raise NotFoundError("The school event was not found.", code="CALENDAR_EVENT_NOT_FOUND")
    if event.academic_year_id is not None:
        await ensure_year_allows_changes(session, school_id, event.academic_year_id)
    if event.calendar_id is not None:
        calendar = await _get_calendar(session, school_id, event.calendar_id)
        _ensure_calendar_writable(calendar)
    if event.version != version:
        raise StaleResourceError()

    before = _event_snapshot(event)
    event.deleted_at = datetime.now(UTC)
    event.updated_by_id = ctx.user_id
    await session.flush()

    await audit(
        session,
        ctx,
        action="CALENDAR_EVENT_DELETED",
        entity_type="school_event",
        entity_id=event.id,
        summary=f"School event {event.title!r} deleted",
        before=before,
    )


# ---------------------------------------------------------------------------
# Read-only calendar queries (used by UI and attendance)
# ---------------------------------------------------------------------------


def _day_read(day: resolver.ResolvedDay) -> DayResolutionRead:
    return DayResolutionRead(
        school_id=day.school_id,
        academic_year_id=day.academic_year_id,
        date=day.date,
        weekday=day.weekday,
        classification=day.classification,
        is_working_day=day.is_working_day,
        is_half_day=day.is_half_day,
        source=day.source,
        exception_id=day.exception_id,
        exception_type=day.exception_type,
        exception_name=day.exception_name,
        exception_version=day.exception_version,
        description=day.description,
        reason=day.reason,
        is_within_academic_year=day.is_within_academic_year,
    )


async def resolve_day(
    session: AsyncSession, ctx: RequestContext, academic_year_id: str, on_date: date
) -> DayResolutionRead:
    school_id = _require_school(ctx)
    day = await resolver.resolve_date(session, school_id, academic_year_id, on_date)
    return _day_read(day)


async def get_calendar_days(
    session: AsyncSession,
    ctx: RequestContext,
    academic_year_id: str,
    from_date: date,
    to_date: date,
) -> CalendarDaysRead:
    school_id = _require_school(ctx)
    result = await resolver.resolve_range(
        session, school_id, academic_year_id, from_date, to_date
    )
    year = result.academic_year
    if from_date < year.start_date or to_date > year.end_date:
        raise InvalidRequestError(
            "The requested date range must fall within the academic year.",
            code="CALENDAR_DATE_OUTSIDE_ACADEMIC_YEAR",
            details={
                "from_date": str(from_date),
                "to_date": str(to_date),
                "academic_year_start": str(year.start_date),
                "academic_year_end": str(year.end_date),
            },
        )
    events = await repository.list_events(
        session,
        school_id,
        academic_year_id=academic_year_id,
        from_date=from_date,
        to_date=to_date,
    )
    from app.modules.calendar.schemas import EventRead

    return CalendarDaysRead(
        academic_year_id=academic_year_id,
        calendar_id=result.calendar.id if result.calendar is not None else None,
        from_date=from_date,
        to_date=to_date,
        days=[_day_read(d) for d in result.days],
        events=[EventRead.model_validate(e) for e in events],
        summary=resolver.summarize(result.days),
    )


async def calendar_summary(
    session: AsyncSession, ctx: RequestContext, calendar_id: str
) -> dict[str, Any]:
    school_id = _require_school(ctx)
    calendar = await _get_calendar(session, school_id, calendar_id)
    year = await _get_year(session, school_id, calendar)
    # A calendar summary covers the whole academic year, which can exceed the
    # public range cap used for month views; pass no cap for this internal call.
    result = await resolver.resolve_range(
        session,
        school_id,
        calendar.academic_year_id,
        year.start_date,
        year.end_date,
        max_days=None,
    )
    summary = resolver.summarize(result.days)
    exceptions = await repository.list_exceptions(session, school_id, calendar.id)
    events = await repository.list_events(
        session, school_id, calendar_id=calendar.id, academic_year_id=calendar.academic_year_id
    )
    return {
        "calendar_id": calendar.id,
        "academic_year_id": calendar.academic_year_id,
        "start_date": year.start_date,
        "end_date": year.end_date,
        "summary": summary,
        "exception_count": len(exceptions),
        "event_count": len(events),
        "holiday_dates": [
            e.exception_date
            for e in exceptions
            if e.exception_type in HOLIDAY_EXCEPTION_TYPES
        ],
    }


def classification_of_exception(exception_type: str) -> DayClassification:
    """Expose the deterministic exception -> classification mapping."""
    return EXCEPTION_CLASSIFICATION[exception_type]
