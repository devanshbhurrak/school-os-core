"""Unit tests for academic-year lifecycle transition and date rules."""
from __future__ import annotations

from datetime import date
from types import SimpleNamespace

import pytest

from app.core.errors import ConflictError, InvalidRequestError
from app.modules.academic.academic_years.service import _ensure_transition, _validate_dates
from app.modules.academic.enums import AcademicYearStatus


def test_validate_dates_accepts_start_before_end() -> None:
    _validate_dates(date(2024, 4, 1), date(2025, 3, 31))


@pytest.mark.parametrize(
    ("start", "end"),
    [
        (date(2024, 4, 1), date(2024, 4, 1)),
        (date(2025, 3, 31), date(2024, 4, 1)),
    ],
)
def test_validate_dates_rejects_invalid_ranges(start: date, end: date) -> None:
    with pytest.raises(InvalidRequestError) as exc:
        _validate_dates(start, end)
    assert exc.value.code == "ACADEMIC_YEAR_INVALID_DATES"


@pytest.mark.parametrize(
    ("current", "target"),
    [
        (AcademicYearStatus.PLANNED, AcademicYearStatus.ACTIVE),
        (AcademicYearStatus.ACTIVE, AcademicYearStatus.CLOSING),
        (AcademicYearStatus.CLOSING, AcademicYearStatus.ARCHIVED),
    ],
)
def test_allowed_lifecycle_transitions(current: AcademicYearStatus, target: AcademicYearStatus) -> None:
    _ensure_transition(SimpleNamespace(status=current.value), target)


@pytest.mark.parametrize(
    ("current", "target"),
    [
        (AcademicYearStatus.PLANNED, AcademicYearStatus.CLOSING),
        (AcademicYearStatus.PLANNED, AcademicYearStatus.ARCHIVED),
        (AcademicYearStatus.ACTIVE, AcademicYearStatus.ARCHIVED),
        (AcademicYearStatus.ACTIVE, AcademicYearStatus.PLANNED),
        (AcademicYearStatus.CLOSING, AcademicYearStatus.ACTIVE),
        (AcademicYearStatus.ARCHIVED, AcademicYearStatus.ACTIVE),
        (AcademicYearStatus.ARCHIVED, AcademicYearStatus.ARCHIVED),
    ],
)
def test_invalid_lifecycle_transitions_rejected(
    current: AcademicYearStatus, target: AcademicYearStatus
) -> None:
    with pytest.raises(ConflictError) as exc:
        _ensure_transition(SimpleNamespace(status=current.value), target)
    assert exc.value.code == "INVALID_ACADEMIC_YEAR_TRANSITION"
