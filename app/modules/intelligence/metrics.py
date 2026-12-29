"""Pure metric formula helpers.

Keeping these functions separate makes the written metric definitions and the
computed values share one tested implementation.
"""
from __future__ import annotations

from collections.abc import Mapping


def percent(numerator: int | float, denominator: int | float) -> float:
    """Percentage rounded to two decimals; zero denominator returns 0.0."""
    if not denominator:
        return 0.0
    return round(float(numerator) * 100.0 / float(denominator), 2)


def attendance_present_rate_percent(counts: Mapping[str, int]) -> float:
    """PRESENT / (PRESENT + ABSENT + LATE + EXCUSED) * 100.

    HOLIDAY records are excluded from the denominator.
    """
    denominator = (
        int(counts.get("present_count", 0))
        + int(counts.get("absent_count", 0))
        + int(counts.get("late_count", 0))
        + int(counts.get("excused_count", 0))
    )
    return percent(int(counts.get("present_count", 0)), denominator)


def staff_present_rate_percent(counts: Mapping[str, int]) -> float:
    """PRESENT / (all staff attendance records excluding ON_LEAVE) * 100."""
    denominator = sum(
        int(counts.get(status, 0))
        for status in ("PRESENT", "ABSENT", "LATE", "HALF_DAY", "EXCUSED")
    )
    return percent(int(counts.get("PRESENT", 0)), denominator)
