"""Calendar domain enums.

The resolver returns one of four day classifications:

    WORKING_DAY        - normal working day per the effective weekly pattern
    NON_WORKING_DAY    - weekly non-working day or a holiday exception
    HALF_DAY           - a working day with a half-day exception
    SPECIAL_WORKING_DAY- a date explicitly made working (overrides weekend/holiday)
"""
from __future__ import annotations

from enum import StrEnum


class DayClassification(StrEnum):
    WORKING_DAY = "WORKING_DAY"
    NON_WORKING_DAY = "NON_WORKING_DAY"
    HALF_DAY = "HALF_DAY"
    SPECIAL_WORKING_DAY = "SPECIAL_WORKING_DAY"


class CalendarStatus(StrEnum):
    ACTIVE = "ACTIVE"
    ARCHIVED = "ARCHIVED"


class CalendarExceptionType(StrEnum):
    """Date-specific deviation from the normal weekly working-day pattern."""

    PUBLIC_HOLIDAY = "PUBLIC_HOLIDAY"
    SCHOOL_HOLIDAY = "SCHOOL_HOLIDAY"
    SPECIAL_WORKING_DAY = "SPECIAL_WORKING_DAY"
    HALF_DAY = "HALF_DAY"


#: Deterministic mapping from exception type to day classification.
EXCEPTION_CLASSIFICATION: dict[str, DayClassification] = {
    CalendarExceptionType.PUBLIC_HOLIDAY.value: DayClassification.NON_WORKING_DAY,
    CalendarExceptionType.SCHOOL_HOLIDAY.value: DayClassification.NON_WORKING_DAY,
    CalendarExceptionType.SPECIAL_WORKING_DAY.value: DayClassification.SPECIAL_WORKING_DAY,
    CalendarExceptionType.HALF_DAY.value: DayClassification.HALF_DAY,
}

HOLIDAY_EXCEPTION_TYPES: frozenset[str] = frozenset(
    {
        CalendarExceptionType.PUBLIC_HOLIDAY.value,
        CalendarExceptionType.SCHOOL_HOLIDAY.value,
    }
)


class EventCategory(StrEnum):
    GENERAL = "GENERAL"
    EXAM = "EXAM"
    SPORTS = "SPORTS"
    CULTURAL = "CULTURAL"
    MEETING = "MEETING"
    HOLIDAY = "HOLIDAY"
    OTHER = "OTHER"


class EventVisibility(StrEnum):
    SCHOOL = "SCHOOL"
    STAFF = "STAFF"
    ADMIN = "ADMIN"


class ResolutionSource(StrEnum):
    EXCEPTION = "EXCEPTION"
    WEEKLY_PATTERN = "WEEKLY_PATTERN"
    DEFAULT = "DEFAULT"
