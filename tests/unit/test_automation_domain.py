"""Phase 8 automation lifecycle, schedule and condition rules."""
from __future__ import annotations

from datetime import UTC, datetime

import pytest

from app.core.clock import is_valid_time
from app.core.errors import ConflictError, InvalidRequestError
from app.modules.automation.enums import AutomationStatus, AutomationTriggerType, AutomationType
from app.modules.automation.rules import (
    assert_transition,
    can_transition,
    next_run_for_automation,
    validate_action_config,
    validate_conditions,
    validate_trigger_and_schedule,
)


def test_lifecycle_transitions_are_bounded() -> None:
    assert can_transition("DRAFT", "ACTIVE")
    assert can_transition("ACTIVE", "PAUSED")
    assert can_transition("PAUSED", "ACTIVE")
    assert can_transition("ACTIVE", "ARCHIVED")
    assert not can_transition("ARCHIVED", "ACTIVE")
    assert not can_transition("DRAFT", "PAUSED")
    assert not can_transition("PAUSED", "DRAFT")

    with pytest.raises(ConflictError) as exc:
        assert_transition("ARCHIVED", "ACTIVE")
    assert exc.value.code == "INVALID_AUTOMATION_TRANSITION"


def test_conditions_are_allowlisted_and_bounded() -> None:
    assert validate_conditions("ATTENDANCE_SUMMARY_NOTICE", {}) == {"lookback_days": 1}
    assert validate_conditions("LOW_STOCK_ALERT", {"min_low_stock_items": 3}) == {
        "min_low_stock_items": 3
    }
    with pytest.raises(InvalidRequestError):
        validate_conditions("ATTENDANCE_SUMMARY_NOTICE", {"sql": "select 1"})
    with pytest.raises(InvalidRequestError):
        validate_conditions("LOW_STOCK_ALERT", {"min_low_stock_items": 100000})
    with pytest.raises(InvalidRequestError):
        validate_conditions("ATTENDANCE_SUMMARY_NOTICE", {"lookback_days": "3"})
    with pytest.raises(InvalidRequestError):
        validate_conditions("ATTENDANCE_SUMMARY_NOTICE", {"lookback_days": True})


def test_action_config_only_allows_fixed_recipient_roles() -> None:
    assert validate_action_config({}) == {"recipient_roles": ["SCHOOL_ADMIN"]}
    assert validate_action_config({"recipient_roles": ["PRINCIPAL", "PRINCIPAL"]}) == {
        "recipient_roles": ["PRINCIPAL"]
    }
    with pytest.raises(InvalidRequestError):
        validate_action_config({"recipient_roles": ["PARENT"]})
    with pytest.raises(InvalidRequestError):
        validate_action_config({"url": "https://example.invalid"})
    with pytest.raises(InvalidRequestError):
        validate_action_config({"recipient_roles": []})


def test_trigger_type_must_match_automation_type() -> None:
    with pytest.raises(InvalidRequestError) as exc:
        validate_trigger_and_schedule(
            "ATTENDANCE_SUMMARY_NOTICE",
            trigger_type="EVENT",
            event_name="ATTENDANCE_SUBMITTED",
        )
    assert exc.value.code == "AUTOMATION_TRIGGER_NOT_ALLOWED"

    result = validate_trigger_and_schedule(
        "ATTENDANCE_EXCEPTION_ALERT",
        trigger_type="EVENT",
        event_name="ATTENDANCE_SUBMITTED",
    )
    assert result["event_name"] == "ATTENDANCE_SUBMITTED"
    assert result["schedule_frequency"] is None


def test_scheduled_automation_requires_valid_schedule() -> None:
    daily = validate_trigger_and_schedule(
        "ATTENDANCE_SUMMARY_NOTICE",
        trigger_type="SCHEDULED",
        schedule_frequency="DAILY",
        schedule_time="08:30",
    )
    assert daily["schedule_time"] == "08:30"
    assert daily["event_name"] is None

    weekly = validate_trigger_and_schedule(
        "PENDING_LEAVE_REMINDER",
        trigger_type="SCHEDULED",
        schedule_frequency="WEEKLY",
        schedule_time="09:00",
        schedule_day_of_week=0,
        schedule_day_of_month=15,
    )
    assert weekly["schedule_day_of_week"] == 0
    assert weekly["schedule_day_of_month"] is None

    with pytest.raises(InvalidRequestError):
        validate_trigger_and_schedule(
            "PENDING_LEAVE_REMINDER",
            trigger_type="SCHEDULED",
            schedule_frequency="WEEKLY",
            schedule_time="09:00",
        )
    with pytest.raises(InvalidRequestError):
        validate_trigger_and_schedule(
            "LOW_STOCK_ALERT",
            trigger_type="SCHEDULED",
            schedule_frequency="MONTHLY",
            schedule_time="09:00",
            schedule_day_of_month=29,
        )
    with pytest.raises(InvalidRequestError):
        validate_trigger_and_schedule(
            "LOW_STOCK_ALERT",
            trigger_type="SCHEDULED",
            schedule_frequency="DAILY",
            schedule_time="24:00",
        )


def test_next_run_uses_school_timezone_and_is_strictly_future() -> None:
    # 2026-01-05 03:00 UTC is 08:30 in Asia/Kolkata; daily 09:00 is same day.
    now = datetime(2026, 1, 5, 3, 0, tzinfo=UTC)
    next_run = next_run_for_automation(
        frequency="DAILY",
        run_time="09:00",
        day_of_week=None,
        day_of_month=None,
        tz_name="Asia/Kolkata",
        now_utc=now,
    )
    assert next_run == datetime(2026, 1, 5, 3, 30, tzinfo=UTC)

    # Exactly at run time, next occurrence is tomorrow.
    at_time = datetime(2026, 1, 5, 3, 30, tzinfo=UTC)
    next_day = next_run_for_automation(
        frequency="DAILY",
        run_time="09:00",
        day_of_week=None,
        day_of_month=None,
        tz_name="Asia/Kolkata",
        now_utc=at_time,
    )
    assert next_day == datetime(2026, 1, 6, 3, 30, tzinfo=UTC)


def test_weekly_and_monthly_schedules() -> None:
    # Monday 2026-01-05 12:00 IST (06:30 UTC); next Monday 09:00 IST.
    now = datetime(2026, 1, 5, 6, 30, tzinfo=UTC)
    weekly = next_run_for_automation(
        frequency="WEEKLY",
        run_time="09:00",
        day_of_week=0,
        day_of_month=None,
        tz_name="Asia/Kolkata",
        now_utc=now,
    )
    assert weekly == datetime(2026, 1, 12, 3, 30, tzinfo=UTC)

    monthly = next_run_for_automation(
        frequency="MONTHLY",
        run_time="09:00",
        day_of_week=None,
        day_of_month=15,
        tz_name="Asia/Kolkata",
        now_utc=now,
    )
    assert monthly == datetime(2026, 1, 15, 3, 30, tzinfo=UTC)


def test_schedule_time_requires_strict_hh_mm_format() -> None:
    assert is_valid_time("00:00")
    assert is_valid_time("23:59")
    for bad in ("9:00", "09:5", "24:00", "09:60", "0900", "09:00:00", "", None):
        assert is_valid_time(bad) is False  # type: ignore[arg-type]

    with pytest.raises(InvalidRequestError) as exc:
        validate_trigger_and_schedule(
            "LOW_STOCK_ALERT",
            trigger_type="SCHEDULED",
            schedule_frequency="DAILY",
            schedule_time="9:00",
        )
    assert exc.value.code == "AUTOMATION_SCHEDULE_INVALID"


def test_only_supported_automation_types_are_validated() -> None:
    with pytest.raises(InvalidRequestError) as exc:
        validate_conditions("RUN_ARBITRARY_CODE", {})
    assert exc.value.code == "AUTOMATION_TYPE_INVALID"

    assert {t.value for t in AutomationType} == {
        "ATTENDANCE_SUMMARY_NOTICE",
        "ATTENDANCE_EXCEPTION_ALERT",
        "PENDING_LEAVE_REMINDER",
        "LOW_STOCK_ALERT",
    }
    assert {t.value for t in AutomationTriggerType} == {"SCHEDULED", "EVENT"}
    assert {s.value for s in AutomationStatus} == {
        "DRAFT",
        "ACTIVE",
        "PAUSED",
        "ARCHIVED",
    }
