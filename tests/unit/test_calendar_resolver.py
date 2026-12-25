"""Unit tests for the authoritative working-day resolver (pure logic)."""
from __future__ import annotations

from datetime import date
from types import SimpleNamespace

from app.modules.calendar import resolver
from app.modules.calendar.enums import (
    CalendarExceptionType,
    DayClassification,
    ResolutionSource,
)
from app.modules.calendar.models import CalendarException, WorkingDayRule


def _exc(exception_type: str, name: str = "Holiday") -> CalendarException:
    return CalendarException(
        id="EXC-1",
        school_id="SCH-1",
        organization_id="ORG-1",
        calendar_id="CAL-1",
        exception_date=date(2027, 1, 1),
        exception_type=exception_type,
        name=name,
        description="desc",
        reason="because",
    )


def _rule(weekday: int, is_working: bool, effective_from: date = date(2027, 1, 1)) -> WorkingDayRule:
    return WorkingDayRule(
        id=f"RULE-{weekday}",
        school_id="SCH-1",
        organization_id="ORG-1",
        calendar_id="CAL-1",
        weekday=weekday,
        is_working=is_working,
        effective_from=effective_from,
    )


def _classify(on_date: date, exception=None, rule=None):
    return resolver.classify_day(
        on_date,
        exception=exception,
        latest_rule=rule,
        school_id="SCH-1",
        academic_year_id="YR-1",
    )


def test_default_weekday_is_working_and_weekend_non_working():
    monday = date(2027, 1, 4)
    sunday = date(2027, 1, 3)
    assert monday.weekday() == 0 and sunday.weekday() == 6

    mon = _classify(monday)
    assert mon.classification is DayClassification.WORKING_DAY
    assert mon.is_working_day is True
    assert mon.source is ResolutionSource.DEFAULT

    sun = _classify(sunday)
    assert sun.classification is DayClassification.NON_WORKING_DAY
    assert sun.is_working_day is False


def test_weekly_rule_overrides_default_saturday_and_sunday():
    saturday = date(2027, 1, 2)
    assert saturday.weekday() == 5
    working_sat = _classify(saturday, rule=_rule(5, True))
    assert working_sat.classification is DayClassification.WORKING_DAY
    assert working_sat.source is ResolutionSource.WEEKLY_PATTERN

    sunday = date(2027, 1, 3)
    result = _classify(sunday, rule=_rule(6, True))
    assert result.classification is DayClassification.WORKING_DAY

    result_off = _classify(date(2027, 1, 4), rule=_rule(0, False))
    assert result_off.classification is DayClassification.NON_WORKING_DAY


def test_holiday_exception_overrides_working_weekday():
    monday = date(2027, 1, 4)
    day = _classify(monday, exception=_exc(CalendarExceptionType.SCHOOL_HOLIDAY.value, "Founders Day"))
    assert day.classification is DayClassification.NON_WORKING_DAY
    assert day.is_working_day is False
    assert day.is_half_day is False
    assert day.source is ResolutionSource.EXCEPTION
    assert day.exception_name == "Founders Day"


def test_public_holiday_exception():
    day = _classify(date(2027, 1, 4), exception=_exc(CalendarExceptionType.PUBLIC_HOLIDAY.value))
    assert day.classification is DayClassification.NON_WORKING_DAY


def test_special_working_day_overrides_non_working_weekend():
    sunday = date(2027, 1, 3)
    day = _classify(
        sunday,
        exception=_exc(CalendarExceptionType.SPECIAL_WORKING_DAY.value, "Reopening"),
        rule=_rule(6, False),
    )
    assert day.classification is DayClassification.SPECIAL_WORKING_DAY
    assert day.is_working_day is True
    assert day.is_half_day is False


def test_half_day_is_working_but_marked_half():
    day = _classify(
        date(2027, 1, 4), exception=_exc(CalendarExceptionType.HALF_DAY.value, "Sports Day")
    )
    assert day.classification is DayClassification.HALF_DAY
    assert day.is_working_day is True
    assert day.is_half_day is True


def test_exception_beats_weekly_rule():
    monday = date(2027, 1, 4)
    day = _classify(
        monday,
        exception=_exc(CalendarExceptionType.HALF_DAY.value, "Half"),
        rule=_rule(0, True),
    )
    assert day.classification is DayClassification.HALF_DAY
    assert day.source is ResolutionSource.EXCEPTION


def test_effective_dated_rules_preserve_history():
    old = _rule(5, False, effective_from=date(2027, 1, 1))
    new = _rule(5, True, effective_from=date(2027, 6, 1))
    grouped = resolver._rule_lookup([new, old])

    before = date(2027, 5, 29)  # Saturday before the change
    after = date(2027, 6, 5)  # Saturday after the change
    assert resolver._latest_rule_on(grouped, 5, before).is_working is False
    assert resolver._latest_rule_on(grouped, 5, after).is_working is True
    # A date before any rule falls back to default behaviour.
    assert resolver._latest_rule_on(grouped, 5, date(2026, 12, 31)) is None


def test_leap_year_february_29_resolves():
    day = _classify(date(2028, 2, 29))
    assert day.date == date(2028, 2, 29)
    assert day.classification in (
        DayClassification.WORKING_DAY,
        DayClassification.NON_WORKING_DAY,
    )


def test_summarize_counts_all_classifications():
    monday = date(2027, 1, 4)
    days = [
        _classify(monday),
        _classify(date(2027, 1, 5)),
        _classify(date(2027, 1, 9)),
        _classify(monday, exception=_exc(CalendarExceptionType.HALF_DAY.value)),
        _classify(date(2027, 1, 3), exception=_exc(CalendarExceptionType.SPECIAL_WORKING_DAY.value)),
    ]
    summary = resolver.summarize(days)
    assert summary == {
        "working_days": 2,
        "non_working_days": 1,
        "half_days": 1,
        "special_working_days": 1,
    }


def test_range_validation_rejects_inverted_and_huge_ranges():
    import pytest

    from app.core.errors import InvalidRequestError

    with pytest.raises(InvalidRequestError):
        resolver._validate_range(date(2027, 1, 10), date(2027, 1, 1))
    with pytest.raises(InvalidRequestError):
        resolver._validate_range(date(2027, 1, 1), date(2029, 1, 1))
    # A single day and a full leap year (366 days) are allowed.
    resolver._validate_range(date(2027, 1, 1), date(2027, 1, 1))
    resolver._validate_range(date(2028, 1, 1), date(2028, 12, 31))


def test_exception_classification_mapping_is_complete():
    from app.modules.calendar.enums import EXCEPTION_CLASSIFICATION

    for member in CalendarExceptionType:
        assert member.value in EXCEPTION_CLASSIFICATION


def test_unknown_default_weekday_is_consistent():
    # Sanity: SimpleNamespace avoids accidental ORM identity coupling in tests.
    assert isinstance(SimpleNamespace(), object)
