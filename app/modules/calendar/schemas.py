"""Calendar request/response schemas."""
from __future__ import annotations

from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.modules.calendar.enums import (
    CalendarExceptionType,
    CalendarStatus,
    DayClassification,
    EventCategory,
    EventVisibility,
    ResolutionSource,
)

# ---------------------------------------------------------------------------
# Calendar
# ---------------------------------------------------------------------------


class CalendarCreate(BaseModel):
    academic_year_id: str = Field(min_length=1)
    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=500)


class CalendarUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=500)
    version: int = Field(ge=1)


class CalendarRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    school_id: str
    organization_id: str
    academic_year_id: str
    name: str
    description: str | None
    status: CalendarStatus
    version: int
    created_at: datetime
    updated_at: datetime


# ---------------------------------------------------------------------------
# Weekly pattern
# ---------------------------------------------------------------------------


class WeeklyDayConfig(BaseModel):
    weekday: int = Field(ge=0, le=6, description="ISO weekday: 0=Monday .. 6=Sunday")
    is_working: bool


class WeeklyPatternUpdate(BaseModel):
    effective_from: date
    days: list[WeeklyDayConfig] = Field(min_length=1, max_length=7)
    reason: str | None = Field(default=None, max_length=500)

    @model_validator(mode="after")
    def _unique_weekdays(self) -> WeeklyPatternUpdate:
        weekdays = [d.weekday for d in self.days]
        if len(set(weekdays)) != len(weekdays):
            raise ValueError("Each weekday may appear only once.")
        return self


class WeeklyDayRead(BaseModel):
    weekday: int
    is_working: bool
    effective_from: date | None
    source: ResolutionSource


class WeeklyPatternRead(BaseModel):
    calendar_id: str
    effective_on: date
    days: list[WeeklyDayRead]


# ---------------------------------------------------------------------------
# Exceptions (holidays, special working days, half days)
# ---------------------------------------------------------------------------


class ExceptionCreate(BaseModel):
    exception_type: CalendarExceptionType
    name: str = Field(min_length=1, max_length=200)
    exception_date: date
    description: str | None = Field(default=None, max_length=500)
    reason: str | None = Field(default=None, max_length=500)


class ExceptionUpdate(BaseModel):
    exception_type: CalendarExceptionType | None = None
    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=500)
    reason: str | None = Field(default=None, max_length=500)
    version: int = Field(ge=1)


class ExceptionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    school_id: str
    organization_id: str
    calendar_id: str
    exception_date: date
    exception_type: CalendarExceptionType
    name: str
    description: str | None
    reason: str | None
    version: int
    created_at: datetime
    updated_at: datetime


class BulkExceptionItem(BaseModel):
    exception_type: CalendarExceptionType
    name: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=500)
    start_date: date
    end_date: date

    @model_validator(mode="after")
    def _valid_range(self) -> BulkExceptionItem:
        if self.end_date < self.start_date:
            raise ValueError("end_date must be on or after start_date.")
        return self


class BulkExceptionRequest(BaseModel):
    items: list[BulkExceptionItem] = Field(min_length=1, max_length=100)
    reason: str | None = Field(default=None, max_length=500)


class BulkRowResult(BaseModel):
    date: date
    status: str  # CREATED | EXISTS | ERROR
    exception_type: str | None = None
    name: str | None = None
    error_code: str | None = None
    message: str | None = None


class BulkPreviewRead(BaseModel):
    valid_count: int
    duplicate_count: int
    conflict_count: int
    error_count: int
    results: list[BulkRowResult]


class BulkApplyRead(BaseModel):
    created_count: int
    skipped_count: int
    results: list[BulkRowResult]


# ---------------------------------------------------------------------------
# Events
# ---------------------------------------------------------------------------


class EventCreate(BaseModel):
    academic_year_id: str | None = None
    title: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=1000)
    start_date: date
    end_date: date
    category: EventCategory = EventCategory.GENERAL
    visibility: EventVisibility = EventVisibility.SCHOOL

    @model_validator(mode="after")
    def _valid_range(self) -> EventCreate:
        if self.end_date < self.start_date:
            raise ValueError("end_date must be on or after start_date.")
        return self


class EventUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=1000)
    start_date: date | None = None
    end_date: date | None = None
    category: EventCategory | None = None
    visibility: EventVisibility | None = None
    version: int = Field(ge=1)


class EventRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    school_id: str
    organization_id: str
    academic_year_id: str | None
    calendar_id: str | None
    title: str
    description: str | None
    start_date: date
    end_date: date
    category: EventCategory
    visibility: EventVisibility
    version: int
    created_at: datetime
    updated_at: datetime


# ---------------------------------------------------------------------------
# Resolved days
# ---------------------------------------------------------------------------


class DayResolutionRead(BaseModel):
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


class CalendarDaysRead(BaseModel):
    academic_year_id: str
    calendar_id: str | None
    from_date: date
    to_date: date
    days: list[DayResolutionRead]
    events: list[EventRead]
    summary: dict[str, int]
