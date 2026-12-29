"""Timezone-aware date and scheduling helpers.

School OS stores timestamps in UTC but reports, attendance and automation
schedules are interpreted in the *school's* configured timezone. Keeping the
conversion here gives reporting and automation one tested implementation.
"""
from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

DEFAULT_TIMEZONE = "Asia/Kolkata"
_FALLBACK_IST = timezone(timedelta(hours=5, minutes=30))


def get_zone(tz_name: str | None) -> ZoneInfo | timezone:
    """Return a timezone, falling back to IST when tzdata is unavailable."""
    name = tz_name or DEFAULT_TIMEZONE
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError, Exception):
        if name == DEFAULT_TIMEZONE:
            return _FALLBACK_IST
        try:
            return ZoneInfo(DEFAULT_TIMEZONE)
        except Exception:
            return _FALLBACK_IST


def local_today(tz_name: str | None, *, now_utc: datetime | None = None) -> date:
    """Current date in the school's timezone."""
    now = now_utc or datetime.now(UTC)
    if now.tzinfo is None:
        now = now.replace(tzinfo=UTC)
    return now.astimezone(get_zone(tz_name)).date()


def local_day_bounds_utc(
    start_date: date, end_date: date, tz_name: str | None
) -> tuple[datetime, datetime]:
    """Inclusive local dates -> half-open UTC timestamp range ``[start, end)``.

    Reports use the school timezone so a "day" means midnight-to-midnight in
    that school, not UTC.
    """
    tz = get_zone(tz_name)
    start_local = datetime.combine(start_date, time.min, tzinfo=tz)
    end_exclusive_local = datetime.combine(end_date + timedelta(days=1), time.min, tzinfo=tz)
    return start_local.astimezone(UTC), end_exclusive_local.astimezone(UTC)


def utc_now() -> datetime:
    return datetime.now(UTC)


def compute_next_run_at(
    *,
    now_utc: datetime,
    frequency: str,
    run_time: str,
    day_of_week: int | None,
    day_of_month: int | None,
    tz_name: str | None,
) -> datetime:
    """Compute the next scheduled occurrence strictly after ``now_utc`` (UTC).

    ``run_time`` is ``HH:MM`` local school time. Weekly uses Monday=0; monthly
    uses day 1..28 so every month has the day. The result is always UTC.
    """
    if now_utc.tzinfo is None:
        now_utc = now_utc.replace(tzinfo=UTC)
    tz = get_zone(tz_name)
    local_now = now_utc.astimezone(tz)

    hour_str, minute_str = run_time.split(":")
    hour, minute = int(hour_str), int(minute_str)
    candidate_date = local_now.date()
    local_time = time(hour=hour, minute=minute)

    for _ in range(0, 400):
        if frequency == "WEEKLY":
            if candidate_date.weekday() != day_of_week:
                candidate_date += timedelta(days=1)
                continue
        elif frequency == "MONTHLY" and candidate_date.day != day_of_month:
            candidate_date += timedelta(days=1)
            continue

        candidate_local = datetime.combine(candidate_date, local_time, tzinfo=tz)
        if candidate_local > local_now:
            return candidate_local.astimezone(UTC)
        candidate_date += timedelta(days=1)

    raise ValueError("Could not compute the next scheduled run.")


def is_valid_time(value: str) -> bool:
    """Validate strict ``HH:MM`` (two digits each), matching the DB constraint."""
    if not isinstance(value, str) or len(value) != 5 or value[2] != ":":
        return False
    hour_str, minute_str = value[:2], value[3:]
    if not (hour_str.isdigit() and minute_str.isdigit()):
        return False
    return 0 <= int(hour_str) <= 23 and 0 <= int(minute_str) <= 59
