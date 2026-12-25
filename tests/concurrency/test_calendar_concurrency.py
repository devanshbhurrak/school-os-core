"""Calendar concurrency tests against real PostgreSQL.

These verify final database state and status codes under genuine concurrent
requests. The calendar writes and attendance-session creation share a
per-school transaction-scoped advisory lock, so they serialize.
"""
from __future__ import annotations

import asyncio
from datetime import date, timedelta

from sqlalchemy import func, select

from app.core.security import create_access_token
from app.modules.attendance.models import AttendanceSession
from app.modules.calendar.models import CalendarException, WorkingDayRule

NEXT_YEAR = date.today().year + 1
YEAR_START = date(NEXT_YEAR, 1, 1)
YEAR_END = date(NEXT_YEAR, 12, 31)


def school_auth(user_id: str, school_id: str) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {create_access_token(user_id)}",
        "X-School-ID": school_id,
    }


async def _setup(client, world) -> dict:
    u = world.school_admin_a1
    sid = world.school_a1_id
    hdrs = school_auth(u.id, sid)
    year = await client.post(
        "/api/v1/academic-years",
        json={
            "code": "CONC-Y",
            "name": "Concurrency Year",
            "start_date": str(YEAR_START),
            "end_date": str(YEAR_END),
        },
        headers=hdrs,
    )
    assert year.status_code == 201, year.text
    cal = await client.post(
        "/api/v1/calendars",
        json={"academic_year_id": year.json()["id"]},
        headers=hdrs,
    )
    assert cal.status_code == 201, cal.text
    return {"year": year.json(), "calendar": cal.json(), "headers": hdrs, "user": u, "school_id": sid}


async def _first_weekday(start: date, end: date, weekday: int) -> date:
    current = start
    while current <= end:
        if current.weekday() == weekday:
            return current
        current += timedelta(days=1)
    raise AssertionError("weekday not found")


async def test_concurrent_duplicate_holiday_creation_only_one_succeeds(
    seeded_world, client, migrator_session
):
    ctx = await _setup(client, seeded_world)
    cal_id = ctx["calendar"]["id"]
    day = await _first_weekday(YEAR_START, YEAR_END, 2)  # Wednesday
    payload = {
        "exception_type": "SCHOOL_HOLIDAY",
        "name": "Race Holiday",
        "exception_date": str(day),
    }

    r1, r2 = await asyncio.gather(
        client.post(
            f"/api/v1/calendars/{cal_id}/exceptions", json=payload, headers=ctx["headers"]
        ),
        client.post(
            f"/api/v1/calendars/{cal_id}/exceptions", json=payload, headers=ctx["headers"]
        ),
    )
    codes = sorted([r1.status_code, r2.status_code])
    assert codes == [201, 409], (r1.text, r2.text)
    conflict = r1 if r1.status_code == 409 else r2
    assert conflict.json()["error"]["code"] == "CALENDAR_EXCEPTION_CONFLICT"

    count = await migrator_session.scalar(
        select(func.count())
        .select_from(CalendarException)
        .where(CalendarException.calendar_id == cal_id, CalendarException.exception_date == day)
    )
    assert count == 1


async def test_concurrent_weekly_pattern_updates_leave_consistent_state(
    seeded_world, client, migrator_session
):
    ctx = await _setup(client, seeded_world)
    cal_id = ctx["calendar"]["id"]
    effective = YEAR_START + timedelta(days=30)

    async def put(is_working: bool):
        return await client.put(
            f"/api/v1/calendars/{cal_id}/weekly-pattern",
            json={
                "effective_from": str(effective),
                "days": [{"weekday": 5, "is_working": is_working}],
                "reason": "Concurrent change",
            },
            headers=ctx["headers"],
        )

    r1, r2 = await asyncio.gather(put(True), put(False))
    assert r1.status_code == 200, r1.text
    assert r2.status_code == 200, r2.text

    rows = (
        await migrator_session.scalars(
            select(WorkingDayRule).where(
                WorkingDayRule.calendar_id == cal_id,
                WorkingDayRule.weekday == 5,
                WorkingDayRule.effective_from == effective,
            )
        )
    ).all()
    assert len(rows) == 1

    final = await client.get(
        f"/api/v1/calendars/{cal_id}/weekly-pattern",
        params={"effective_on": str(effective)},
        headers=ctx["headers"],
    )
    assert final.status_code == 200, final.text
    assert {d["weekday"]: d["is_working"] for d in final.json()["days"]}[5] == rows[0].is_working


async def test_attendance_creation_races_calendar_holiday_update(
    seeded_world, client, migrator_session
):
    ctx = await _setup(client, seeded_world)
    hdrs = ctx["headers"]
    year = ctx["year"]

    cls = await client.post(
        "/api/v1/academic-classes",
        json={"code": "RC-GR1", "name": "Race Grade", "academic_year_id": year["id"]},
        headers=hdrs,
    )
    assert cls.status_code == 201, cls.text
    cohort = await client.post(
        "/api/v1/cohorts",
        json={
            "academic_year_id": year["id"],
            "academic_class_id": cls.json()["id"],
            "code": "RC-SEC",
            "name": "Race Section",
        },
        headers=hdrs,
    )
    assert cohort.status_code == 201, cohort.text

    day = await _first_weekday(YEAR_START, YEAR_END, 0)  # Monday, working day

    make_session = client.post(
        "/api/v1/attendance-sessions",
        json={
            "cohort_id": cohort.json()["id"],
            "academic_year_id": year["id"],
            "session_date": str(day),
        },
        headers=hdrs,
    )
    make_holiday = client.post(
        f"/api/v1/calendars/{ctx['calendar']['id']}/exceptions",
        json={"exception_type": "SCHOOL_HOLIDAY", "name": "Race Holiday", "exception_date": str(day)},
        headers=hdrs,
    )
    attendance_resp, holiday_resp = await asyncio.gather(make_session, make_holiday)

    assert attendance_resp.status_code in (201, 409), attendance_resp.text
    assert holiday_resp.status_code == 201, holiday_resp.text
    if attendance_resp.status_code == 409:
        assert attendance_resp.json()["error"]["code"] == "ATTENDANCE_DATE_NON_WORKING"

    session_count = await migrator_session.scalar(
        select(func.count())
        .select_from(AttendanceSession)
        .where(
            AttendanceSession.cohort_id == cohort.json()["id"],
            AttendanceSession.session_date == day,
        )
    )
    assert session_count == (1 if attendance_resp.status_code == 201 else 0)

    # Final calendar state has the holiday regardless of outcome.
    holiday_count = await migrator_session.scalar(
        select(func.count())
        .select_from(CalendarException)
        .where(
            CalendarException.calendar_id == ctx["calendar"]["id"],
            CalendarException.exception_date == day,
        )
    )
    assert holiday_count == 1


async def test_archive_serializes_with_exception_creation(
    seeded_world, client, migrator_session
):
    """Archive and exception creation share the per-school advisory lock.

    Valid serial outcomes: exception first (201, then archive 200), or archive
    first (200, then exception rejected with CALENDAR_ARCHIVED). An exception
    must never be created after archive has checked ACTIVE status.
    """
    from app.modules.calendar.models import SchoolCalendar

    ctx = await _setup(client, seeded_world)
    cal = ctx["calendar"]
    day = await _first_weekday(YEAR_START, YEAR_END, 3)  # Thursday

    archive_coro = client.post(
        f"/api/v1/calendars/{cal['id']}/archive",
        json={"version": cal["version"]},
        headers=ctx["headers"],
    )
    exception_coro = client.post(
        f"/api/v1/calendars/{cal['id']}/exceptions",
        json={
            "exception_type": "SCHOOL_HOLIDAY",
            "name": "Archive Race Holiday",
            "exception_date": str(day),
        },
        headers=ctx["headers"],
    )
    archive_resp, exception_resp = await asyncio.gather(archive_coro, exception_coro)

    assert archive_resp.status_code == 200, archive_resp.text
    assert exception_resp.status_code in (201, 409), exception_resp.text
    if exception_resp.status_code == 409:
        assert exception_resp.json()["error"]["code"] == "CALENDAR_ARCHIVED"

    calendar = await migrator_session.get(SchoolCalendar, cal["id"])
    await migrator_session.refresh(calendar)
    assert calendar.status == "ARCHIVED"

    count = await migrator_session.scalar(
        select(func.count())
        .select_from(CalendarException)
        .where(
            CalendarException.calendar_id == cal["id"],
            CalendarException.exception_date == day,
        )
    )
    assert count == (1 if exception_resp.status_code == 201 else 0)
