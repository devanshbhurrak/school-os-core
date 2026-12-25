"""Calendar routes."""
from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, Query, status
from pydantic import BaseModel, Field

from app.core.authz import require
from app.core.context import RequestContext
from app.core.pagination import CursorPage, CursorParams
from app.db.session import SessionDep
from app.modules.calendar import service
from app.modules.calendar.permissions import (
    P_CALENDAR_ARCHIVE,
    P_CALENDAR_CREATE,
    P_CALENDAR_LIST,
    P_CALENDAR_READ,
    P_CALENDAR_UPDATE,
    P_EVENT_CREATE,
    P_EVENT_DELETE,
    P_EVENT_LIST,
    P_EVENT_READ,
    P_EVENT_UPDATE,
    P_EXCEPTION_BULK,
    P_EXCEPTION_CREATE,
    P_EXCEPTION_DELETE,
    P_EXCEPTION_LIST,
    P_EXCEPTION_READ,
    P_EXCEPTION_UPDATE,
    P_WORKING_DAY_READ,
    P_WORKING_DAY_UPDATE,
)
from app.modules.calendar.schemas import (
    BulkApplyRead,
    BulkExceptionRequest,
    BulkPreviewRead,
    CalendarCreate,
    CalendarDaysRead,
    CalendarRead,
    CalendarUpdate,
    DayResolutionRead,
    EventCreate,
    EventRead,
    EventUpdate,
    ExceptionCreate,
    ExceptionRead,
    ExceptionUpdate,
    WeeklyPatternRead,
    WeeklyPatternUpdate,
)


class VersionAction(BaseModel):
    version: int = Field(ge=1)


class ExceptionDelete(BaseModel):
    version: int = Field(ge=1)
    reason: str | None = Field(default=None, max_length=500)


calendars_router = APIRouter(prefix="/calendars", tags=["calendar"])
exceptions_router = APIRouter(prefix="/calendar-exceptions", tags=["calendar"])
events_router = APIRouter(prefix="/calendar-events", tags=["calendar"])
days_router = APIRouter(prefix="/calendar-days", tags=["calendar"])


# ---------------------------------------------------------------------------
# Calendars
# ---------------------------------------------------------------------------


@calendars_router.get("", response_model=CursorPage[CalendarRead])
async def list_calendars(
    academic_year_id: str | None = Query(default=None),
    params: CursorParams = Depends(),
    ctx: RequestContext = Depends(require(P_CALENDAR_LIST)),
    session: SessionDep = None,
):
    return await service.list_calendars(
        session, ctx, params, academic_year_id=academic_year_id
    )


@calendars_router.get("/{calendar_id}", response_model=CalendarRead)
async def get_calendar(
    calendar_id: str,
    ctx: RequestContext = Depends(require(P_CALENDAR_READ)),
    session: SessionDep = None,
):
    return await service.get_calendar(session, ctx, calendar_id)


@calendars_router.post("", response_model=CalendarRead, status_code=status.HTTP_201_CREATED)
async def create_calendar(
    data: CalendarCreate,
    ctx: RequestContext = Depends(require(P_CALENDAR_CREATE)),
    session: SessionDep = None,
):
    return await service.create_calendar(session, ctx, data)


@calendars_router.patch("/{calendar_id}", response_model=CalendarRead)
async def update_calendar(
    calendar_id: str,
    data: CalendarUpdate,
    ctx: RequestContext = Depends(require(P_CALENDAR_UPDATE)),
    session: SessionDep = None,
):
    return await service.update_calendar(session, ctx, calendar_id, data)


@calendars_router.post("/{calendar_id}/archive", response_model=CalendarRead)
async def archive_calendar(
    calendar_id: str,
    data: VersionAction,
    ctx: RequestContext = Depends(require(P_CALENDAR_ARCHIVE)),
    session: SessionDep = None,
):
    return await service.archive_calendar(session, ctx, calendar_id, data.version)


@calendars_router.get("/{calendar_id}/summary")
async def calendar_summary(
    calendar_id: str,
    ctx: RequestContext = Depends(require(P_CALENDAR_READ)),
    session: SessionDep = None,
):
    return await service.calendar_summary(session, ctx, calendar_id)


# ---------------------------------------------------------------------------
# Weekly working-day pattern
# ---------------------------------------------------------------------------


@calendars_router.get("/{calendar_id}/weekly-pattern", response_model=WeeklyPatternRead)
async def get_weekly_pattern(
    calendar_id: str,
    effective_on: date | None = Query(default=None),
    ctx: RequestContext = Depends(require(P_WORKING_DAY_READ)),
    session: SessionDep = None,
):
    return await service.get_weekly_pattern(session, ctx, calendar_id, effective_on)


@calendars_router.put("/{calendar_id}/weekly-pattern", response_model=WeeklyPatternRead)
async def update_weekly_pattern(
    calendar_id: str,
    data: WeeklyPatternUpdate,
    ctx: RequestContext = Depends(require(P_WORKING_DAY_UPDATE)),
    session: SessionDep = None,
):
    return await service.update_weekly_pattern(session, ctx, calendar_id, data)


# ---------------------------------------------------------------------------
# Exceptions (nested create/list; global update/delete)
# ---------------------------------------------------------------------------


@calendars_router.get("/{calendar_id}/exceptions", response_model=list[ExceptionRead])
async def list_exceptions(
    calendar_id: str,
    from_date: date | None = Query(default=None),
    to_date: date | None = Query(default=None),
    exception_type: str | None = Query(default=None),
    ctx: RequestContext = Depends(require(P_EXCEPTION_LIST)),
    session: SessionDep = None,
):
    return await service.list_exceptions(
        session,
        ctx,
        calendar_id,
        from_date=from_date,
        to_date=to_date,
        exception_type=exception_type,
    )


@calendars_router.post(
    "/{calendar_id}/exceptions",
    response_model=ExceptionRead,
    status_code=status.HTTP_201_CREATED,
)
async def create_exception(
    calendar_id: str,
    data: ExceptionCreate,
    ctx: RequestContext = Depends(require(P_EXCEPTION_CREATE)),
    session: SessionDep = None,
):
    return await service.create_exception(session, ctx, calendar_id, data)


@calendars_router.post(
    "/{calendar_id}/exceptions/bulk/preview", response_model=BulkPreviewRead
)
async def preview_bulk_exceptions(
    calendar_id: str,
    data: BulkExceptionRequest,
    ctx: RequestContext = Depends(require(P_EXCEPTION_BULK)),
    session: SessionDep = None,
):
    return await service.preview_bulk_exceptions(session, ctx, calendar_id, data)


@calendars_router.post(
    "/{calendar_id}/exceptions/bulk", response_model=BulkApplyRead
)
async def apply_bulk_exceptions(
    calendar_id: str,
    data: BulkExceptionRequest,
    ctx: RequestContext = Depends(require(P_EXCEPTION_BULK)),
    session: SessionDep = None,
):
    return await service.apply_bulk_exceptions(session, ctx, calendar_id, data)


@exceptions_router.get("/{exception_id}", response_model=ExceptionRead)
async def get_exception(
    exception_id: str,
    ctx: RequestContext = Depends(require(P_EXCEPTION_READ)),
    session: SessionDep = None,
):
    return await service.get_exception(session, ctx, exception_id)


@exceptions_router.patch("/{exception_id}", response_model=ExceptionRead)
async def update_exception(
    exception_id: str,
    data: ExceptionUpdate,
    ctx: RequestContext = Depends(require(P_EXCEPTION_UPDATE)),
    session: SessionDep = None,
):
    return await service.update_exception(session, ctx, exception_id, data)


@exceptions_router.delete("/{exception_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_exception(
    exception_id: str,
    data: ExceptionDelete,
    ctx: RequestContext = Depends(require(P_EXCEPTION_DELETE)),
    session: SessionDep = None,
):
    await service.delete_exception(session, ctx, exception_id, data.version, data.reason)


# ---------------------------------------------------------------------------
# Events
# ---------------------------------------------------------------------------


@calendars_router.get("/{calendar_id}/events", response_model=list[EventRead])
async def list_events(
    calendar_id: str,
    from_date: date | None = Query(default=None),
    to_date: date | None = Query(default=None),
    category: str | None = Query(default=None),
    ctx: RequestContext = Depends(require(P_EVENT_LIST)),
    session: SessionDep = None,
):
    return await service.list_events(
        session, ctx, calendar_id, from_date=from_date, to_date=to_date, category=category
    )


@calendars_router.post(
    "/{calendar_id}/events", response_model=EventRead, status_code=status.HTTP_201_CREATED
)
async def create_event(
    calendar_id: str,
    data: EventCreate,
    ctx: RequestContext = Depends(require(P_EVENT_CREATE)),
    session: SessionDep = None,
):
    return await service.create_event(session, ctx, calendar_id, data)


@events_router.get("/{event_id}", response_model=EventRead)
async def get_event(
    event_id: str,
    ctx: RequestContext = Depends(require(P_EVENT_READ)),
    session: SessionDep = None,
):
    return await service.get_event(session, ctx, event_id)


@events_router.patch("/{event_id}", response_model=EventRead)
async def update_event(
    event_id: str,
    data: EventUpdate,
    ctx: RequestContext = Depends(require(P_EVENT_UPDATE)),
    session: SessionDep = None,
):
    return await service.update_event(session, ctx, event_id, data)


@events_router.delete("/{event_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_event(
    event_id: str,
    data: VersionAction,
    ctx: RequestContext = Depends(require(P_EVENT_DELETE)),
    session: SessionDep = None,
):
    await service.delete_event(session, ctx, event_id, data.version)


# ---------------------------------------------------------------------------
# Resolved calendar days (single source of truth for UI + attendance)
# ---------------------------------------------------------------------------


@days_router.get("/resolve", response_model=DayResolutionRead)
async def resolve_calendar_day(
    academic_year_id: str = Query(min_length=1),
    date: date = Query(),
    ctx: RequestContext = Depends(require(P_CALENDAR_READ)),
    session: SessionDep = None,
):
    return await service.resolve_day(session, ctx, academic_year_id, date)


@days_router.get("", response_model=CalendarDaysRead)
async def get_calendar_days(
    academic_year_id: str = Query(min_length=1),
    from_date: date = Query(),
    to_date: date = Query(),
    ctx: RequestContext = Depends(require(P_CALENDAR_READ)),
    session: SessionDep = None,
):
    return await service.get_calendar_days(
        session, ctx, academic_year_id, from_date, to_date
    )
