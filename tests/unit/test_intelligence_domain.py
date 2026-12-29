"""Phase 8 intelligence metric and period rules."""
from __future__ import annotations

from datetime import UTC, date, datetime

import pytest

from app.core.errors import InvalidRequestError
from app.modules.intelligence.definitions import get_definition, list_definitions
from app.modules.intelligence.insights import build_insights
from app.modules.intelligence.metrics import (
    attendance_present_rate_percent,
    percent,
    staff_present_rate_percent,
)
from app.modules.intelligence.periods import validate_date_range


def test_percent_zero_denominator_is_zero() -> None:
    assert percent(5, 0) == 0.0
    assert percent(1, 3) == 33.33


def test_attendance_present_rate_excludes_holiday() -> None:
    counts = {
        "present_count": 80,
        "absent_count": 10,
        "late_count": 5,
        "excused_count": 5,
    }
    assert attendance_present_rate_percent(counts) == 80.0
    assert attendance_present_rate_percent({"holiday_count": 7}) == 0.0


def test_staff_present_rate_formula() -> None:
    counts = {"PRESENT": 9, "ABSENT": 1, "LATE": 0, "HALF_DAY": 0, "EXCUSED": 0}
    assert staff_present_rate_percent(counts) == 90.0


def test_date_range_rejects_inverted_and_oversized() -> None:
    with pytest.raises(InvalidRequestError) as inverted:
        validate_date_range(date(2026, 2, 2), date(2026, 2, 1))
    assert inverted.value.code == "INVALID_REPORT_DATE_RANGE"

    with pytest.raises(InvalidRequestError) as oversized:
        validate_date_range(date(2025, 1, 1), date(2026, 1, 2))
    assert oversized.value.code == "REPORT_RANGE_TOO_LARGE"

    validate_date_range(date(2025, 1, 1), date(2025, 12, 31))


def test_catalogue_definitions_are_explicit_and_unique() -> None:
    definitions = list_definitions()
    keys = [definition.key for definition in definitions]
    assert len(keys) == len(set(keys))
    assert "attendance_summary" in keys
    assert "operations_summary" in keys
    for definition in definitions:
        if definition.metrics:
            for metric in definition.metrics:
                assert metric.formula.strip()
                assert metric.unit in {"COUNT", "PERCENT"}


def test_get_definition_unknown_key_returns_none() -> None:
    assert get_definition("does_not_exist") is None
    assert get_definition("attendance_summary") is not None


def test_insights_are_deterministic_and_aggregate_only() -> None:
    generated_at = datetime(2026, 5, 1, tzinfo=UTC)
    insights = build_insights(
        {
            "attendance_summary": {"countable_records": 100, "present_rate_percent": 70.0},
            "hr_summary": {"leave_applications_pending": 7},
            "operations_summary": {"library_loans_overdue": 2, "inventory_low_stock_items": 0},
            "data_quality_summary": {
                "active_students_without_active_enrollment": 3,
                "active_students_without_contact": 0,
                "draft_attendance_sessions_in_period": 1,
            },
        },
        generated_at=generated_at,
        period_start=date(2026, 4, 1),
        period_end=date(2026, 4, 30),
    )
    codes = [insight.code for insight in insights]
    assert codes == [
        "ATTENDANCE_BELOW_THRESHOLD",
        "PENDING_LEAVE_BACKLOG",
        "LIBRARY_OVERDUE_LOANS",
        "STUDENTS_WITHOUT_ENROLLMENT",
        "DRAFT_ATTENDANCE_SESSIONS",
    ]
    by_code = {insight.code: insight for insight in insights}
    assert by_code["PENDING_LEAVE_BACKLOG"].severity == "WARNING"
    assert by_code["DRAFT_ATTENDANCE_SESSIONS"].severity == "INFO"


def test_no_data_insight_for_empty_attendance() -> None:
    insights = build_insights(
        {"attendance_summary": {"countable_records": 0, "present_rate_percent": 0.0}},
        generated_at=datetime(2026, 5, 1, tzinfo=UTC),
        period_start=date(2026, 4, 1),
        period_end=date(2026, 4, 30),
    )
    assert [insight.code for insight in insights] == ["ATTENDANCE_NO_DATA"]
    assert insights[0].severity == "INFO"
