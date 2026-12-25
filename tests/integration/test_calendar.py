"""School calendar integration tests (Phase 4).

Uses a future academic year (next calendar year) so ordinary exception creation
is not retroactive. Retroactive behaviour is tested explicitly with a past year.
"""
from __future__ import annotations

from datetime import date, timedelta

from sqlalchemy import select, text

from app.core.security import create_access_token
from app.modules.platform_.models import AuditLog

NEXT_YEAR = date.today().year + 1
YEAR_START = date(NEXT_YEAR, 1, 1)
YEAR_END = date(NEXT_YEAR, 12, 31)


def auth(user_id: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(user_id)}"}


def school_auth(user_id: str, school_id: str) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {create_access_token(user_id)}",
        "X-School-ID": school_id,
    }


def _nth_weekday(start: date, end: date, weekday: int, n: int = 1) -> date:
    current = start
    count = 0
    while current <= end:
        if current.weekday() == weekday:
            count += 1
            if count == n:
                return current
        current += timedelta(days=1)
    raise AssertionError("weekday not found in range")


def _monday(n: int = 1) -> date:
    return _nth_weekday(YEAR_START, YEAR_END, 0, n)


def _saturday(n: int = 1) -> date:
    return _nth_weekday(YEAR_START, YEAR_END, 5, n)


def _sunday(n: int = 1) -> date:
    return _nth_weekday(YEAR_START, YEAR_END, 6, n)


async def _create_year(
    client, user_id: str, school_id: str, code: str = "CAL-Y",
    start: date = YEAR_START, end: date = YEAR_END,
) -> dict:
    resp = await client.post(
        "/api/v1/academic-years",
        json={
            "code": code,
            "name": f"Year {code}",
            "start_date": str(start),
            "end_date": str(end),
        },
        headers=school_auth(user_id, school_id),
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


async def _create_calendar(client, user_id: str, school_id: str, year_id: str) -> dict:
    resp = await client.post(
        "/api/v1/calendars",
        json={"academic_year_id": year_id, "name": "School Calendar"},
        headers=school_auth(user_id, school_id),
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


async def _setup_calendar(client, world) -> dict:
    u = world.school_admin_a1
    sid = world.school_a1_id
    year = await _create_year(client, u.id, sid)
    cal = await _create_calendar(client, u.id, sid, year["id"])
    return {"year": year, "calendar": cal, "user": u, "school_id": sid}


# ---------------------------------------------------------------------------
# Calendar lifecycle
# ---------------------------------------------------------------------------


async def test_create_calendar_seeds_default_weekly_pattern(seeded_world, client):
    ctx = await _setup_calendar(client, seeded_world)
    cal = ctx["calendar"]
    assert cal["status"] == "ACTIVE"

    resp = await client.get(
        f"/api/v1/calendars/{cal['id']}/weekly-pattern",
        headers=school_auth(ctx["user"].id, ctx["school_id"]),
    )
    assert resp.status_code == 200, resp.text
    days = {d["weekday"]: d for d in resp.json()["days"]}
    assert all(days[d]["is_working"] for d in range(5))
    assert days[5]["is_working"] is False
    assert days[6]["is_working"] is False


async def test_duplicate_calendar_for_same_year_is_rejected(seeded_world, client):
    ctx = await _setup_calendar(client, seeded_world)
    resp = await client.post(
        "/api/v1/calendars",
        json={"academic_year_id": ctx["year"]["id"]},
        headers=school_auth(ctx["user"].id, ctx["school_id"]),
    )
    assert resp.status_code == 409
    assert resp.json()["error"]["code"] == "CALENDAR_ALREADY_EXISTS"


async def test_calendar_archive_blocks_writes(seeded_world, client):
    ctx = await _setup_calendar(client, seeded_world)
    cal = ctx["calendar"]
    hdrs = school_auth(ctx["user"].id, ctx["school_id"])
    resp = await client.post(
        f"/api/v1/calendars/{cal['id']}/archive",
        json={"version": cal["version"]},
        headers=hdrs,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["status"] == "ARCHIVED"

    create = await client.post(
        f"/api/v1/calendars/{cal['id']}/exceptions",
        json={
            "exception_type": "SCHOOL_HOLIDAY",
            "name": "Late Holiday",
            "exception_date": str(_monday(5)),
        },
        headers=hdrs,
    )
    assert create.status_code == 409
    assert create.json()["error"]["code"] == "CALENDAR_ARCHIVED"


# ---------------------------------------------------------------------------
# Weekly pattern + effective dating
# ---------------------------------------------------------------------------


async def test_weekly_pattern_change_is_effective_dated(seeded_world, client):
    ctx = await _setup_calendar(client, seeded_world)
    cal = ctx["calendar"]
    hdrs = school_auth(ctx["user"].id, ctx["school_id"])

    sat_before = _saturday(1)
    effective = sat_before + timedelta(days=14)
    sat_after = effective + timedelta(days=7) if effective.weekday() == 5 else _saturday(4)

    resp = await client.put(
        f"/api/v1/calendars/{cal['id']}/weekly-pattern",
        json={
            "effective_from": str(effective),
            "days": [{"weekday": 5, "is_working": True}],
            "reason": "Saturday make-up classes",
        },
        headers=hdrs,
    )
    assert resp.status_code == 200, resp.text

    # Before the effective date the old (non-working) Saturday rule applies.
    before = await client.get(
        "/api/v1/calendar-days/resolve",
        params={"academic_year_id": ctx["year"]["id"], "date": str(sat_before)},
        headers=hdrs,
    )
    assert before.status_code == 200, before.text
    assert before.json()["classification"] == "NON_WORKING_DAY"
    assert before.json()["source"] == "WEEKLY_PATTERN"

    after = await client.get(
        "/api/v1/calendar-days/resolve",
        params={"academic_year_id": ctx["year"]["id"], "date": str(sat_after)},
        headers=hdrs,
    )
    assert after.status_code == 200, after.text
    assert after.json()["classification"] == "WORKING_DAY"


async def test_weekly_pattern_outside_academic_year_is_rejected(seeded_world, client):
    ctx = await _setup_calendar(client, seeded_world)
    cal = ctx["calendar"]
    resp = await client.put(
        f"/api/v1/calendars/{cal['id']}/weekly-pattern",
        json={
            "effective_from": str(YEAR_END + timedelta(days=10)),
            "days": [{"weekday": 5, "is_working": True}],
        },
        headers=school_auth(ctx["user"].id, ctx["school_id"]),
    )
    assert resp.status_code == 400
    assert resp.json()["error"]["code"] == "CALENDAR_DATE_OUTSIDE_ACADEMIC_YEAR"


# ---------------------------------------------------------------------------
# Exceptions: holidays, special working days, half days
# ---------------------------------------------------------------------------


async def test_holiday_special_day_and_half_day_resolution(seeded_world, client):
    ctx = await _setup_calendar(client, seeded_world)
    cal = ctx["calendar"]
    hdrs = school_auth(ctx["user"].id, ctx["school_id"])

    holiday_date = _monday(2)
    saturday_date = _saturday(3)
    half_date = _monday(3)

    r1 = await client.post(
        f"/api/v1/calendars/{cal['id']}/exceptions",
        json={
            "exception_type": "PUBLIC_HOLIDAY",
            "name": "Regional Festival",
            "exception_date": str(holiday_date),
        },
        headers=hdrs,
    )
    assert r1.status_code == 201, r1.text

    r2 = await client.post(
        f"/api/v1/calendars/{cal['id']}/exceptions",
        json={
            "exception_type": "SPECIAL_WORKING_DAY",
            "name": "Reopening Day",
            "exception_date": str(saturday_date),
            "reason": "School reopening",
        },
        headers=hdrs,
    )
    assert r2.status_code == 201, r2.text

    r3 = await client.post(
        f"/api/v1/calendars/{cal['id']}/exceptions",
        json={
            "exception_type": "HALF_DAY",
            "name": "Sports Day",
            "exception_date": str(half_date),
        },
        headers=hdrs,
    )
    assert r3.status_code == 201, r3.text

    # Range query resolves all dates in bounded queries.
    days_resp = await client.get(
        "/api/v1/calendar-days",
        params={
            "academic_year_id": ctx["year"]["id"],
            "from_date": str(YEAR_START),
            "to_date": str(YEAR_START + timedelta(days=60)),
        },
        headers=hdrs,
    )
    assert days_resp.status_code == 200, days_resp.text
    by_date = {d["date"]: d for d in days_resp.json()["days"]}
    assert by_date[str(holiday_date)]["classification"] == "NON_WORKING_DAY"
    assert by_date[str(holiday_date)]["exception_name"] == "Regional Festival"
    assert by_date[str(saturday_date)]["classification"] == "SPECIAL_WORKING_DAY"
    assert by_date[str(saturday_date)]["is_working_day"] is True
    assert by_date[str(half_date)]["classification"] == "HALF_DAY"
    assert by_date[str(half_date)]["is_working_day"] is True
    assert by_date[str(half_date)]["is_half_day"] is True
    summary = days_resp.json()["summary"]
    assert summary["half_days"] == 1
    assert summary["special_working_days"] == 1


async def test_conflicting_exception_for_same_date_is_rejected(seeded_world, client):
    ctx = await _setup_calendar(client, seeded_world)
    cal = ctx["calendar"]
    hdrs = school_auth(ctx["user"].id, ctx["school_id"])
    day = _monday(4)
    first = await client.post(
        f"/api/v1/calendars/{cal['id']}/exceptions",
        json={"exception_type": "SCHOOL_HOLIDAY", "name": "Holiday", "exception_date": str(day)},
        headers=hdrs,
    )
    assert first.status_code == 201, first.text
    second = await client.post(
        f"/api/v1/calendars/{cal['id']}/exceptions",
        json={"exception_type": "HALF_DAY", "name": "Half", "exception_date": str(day)},
        headers=hdrs,
    )
    assert second.status_code == 409
    assert second.json()["error"]["code"] == "CALENDAR_EXCEPTION_CONFLICT"


async def test_holiday_override_to_special_working_day_requires_reason(seeded_world, client):
    ctx = await _setup_calendar(client, seeded_world)
    cal = ctx["calendar"]
    hdrs = school_auth(ctx["user"].id, ctx["school_id"])
    day = _monday(5)
    created = await client.post(
        f"/api/v1/calendars/{cal['id']}/exceptions",
        json={"exception_type": "SCHOOL_HOLIDAY", "name": "Holiday", "exception_date": str(day)},
        headers=hdrs,
    )
    assert created.status_code == 201, created.text
    exc = created.json()

    no_reason = await client.patch(
        f"/api/v1/calendar-exceptions/{exc['id']}",
        json={"exception_type": "SPECIAL_WORKING_DAY", "version": exc["version"]},
        headers=hdrs,
    )
    assert no_reason.status_code == 400
    assert no_reason.json()["error"]["code"] == "CALENDAR_REASON_REQUIRED"

    with_reason = await client.patch(
        f"/api/v1/calendar-exceptions/{exc['id']}",
        json={
            "exception_type": "SPECIAL_WORKING_DAY",
            "reason": "Make-up day",
            "version": exc["version"],
        },
        headers=hdrs,
    )
    assert with_reason.status_code == 200, with_reason.text
    assert with_reason.json()["exception_type"] == "SPECIAL_WORKING_DAY"
    assert with_reason.json()["reason"] == "Make-up day"


async def test_exception_outside_academic_year_is_rejected(seeded_world, client):
    ctx = await _setup_calendar(client, seeded_world)
    resp = await client.post(
        f"/api/v1/calendars/{ctx['calendar']['id']}/exceptions",
        json={
            "exception_type": "SCHOOL_HOLIDAY",
            "name": "Too far",
            "exception_date": str(YEAR_END + timedelta(days=5)),
        },
        headers=school_auth(ctx["user"].id, ctx["school_id"]),
    )
    assert resp.status_code == 400
    assert resp.json()["error"]["code"] == "CALENDAR_DATE_OUTSIDE_ACADEMIC_YEAR"


# ---------------------------------------------------------------------------
# Retroactive corrections
# ---------------------------------------------------------------------------


async def test_retroactive_exception_requires_reason_and_permission(seeded_world, client):
    u = seeded_world.school_admin_a1
    sid = seeded_world.school_a1_id
    year = await _create_year(client, u.id, sid, code="PAST-Y", start=date(2024, 1, 1), end=date(2024, 12, 31))
    cal = await _create_calendar(client, u.id, sid, year["id"])
    hdrs = school_auth(u.id, sid)
    past_day = date(2024, 6, 3)

    no_reason = await client.post(
        f"/api/v1/calendars/{cal['id']}/exceptions",
        json={"exception_type": "SCHOOL_HOLIDAY", "name": "Past Holiday", "exception_date": str(past_day)},
        headers=hdrs,
    )
    assert no_reason.status_code == 400
    assert no_reason.json()["error"]["code"] == "CALENDAR_RETROACTIVE_REASON_REQUIRED"

    with_reason = await client.post(
        f"/api/v1/calendars/{cal['id']}/exceptions",
        json={
            "exception_type": "SCHOOL_HOLIDAY",
            "name": "Past Holiday",
            "exception_date": str(past_day),
            "reason": "Corrected historical record",
        },
        headers=hdrs,
    )
    assert with_reason.status_code == 201, with_reason.text


# ---------------------------------------------------------------------------
# Bulk configuration
# ---------------------------------------------------------------------------


async def test_bulk_preview_and_apply(seeded_world, client):
    ctx = await _setup_calendar(client, seeded_world)
    cal = ctx["calendar"]
    hdrs = school_auth(ctx["user"].id, ctx["school_id"])
    start = _monday(6)

    payload = {
        "items": [
            {
                "exception_type": "SCHOOL_HOLIDAY",
                "name": "Autumn Break",
                "start_date": str(start),
                "end_date": str(start + timedelta(days=2)),
            }
        ]
    }
    preview = await client.post(
        f"/api/v1/calendars/{cal['id']}/exceptions/bulk/preview", json=payload, headers=hdrs
    )
    assert preview.status_code == 200, preview.text
    body = preview.json()
    assert body["valid_count"] == 3
    assert body["error_count"] == 0

    applied = await client.post(
        f"/api/v1/calendars/{cal['id']}/exceptions/bulk", json=payload, headers=hdrs
    )
    assert applied.status_code == 200, applied.text
    assert applied.json()["created_count"] == 3

    # Safe retry: identical entries are skipped, not duplicated.
    retry = await client.post(
        f"/api/v1/calendars/{cal['id']}/exceptions/bulk", json=payload, headers=hdrs
    )
    assert retry.status_code == 200, retry.text
    assert retry.json()["created_count"] == 0
    assert retry.json()["skipped_count"] == 3

    listed = await client.get(
        f"/api/v1/calendars/{cal['id']}/exceptions", headers=hdrs
    )
    assert listed.status_code == 200
    assert len(listed.json()) == 3


async def test_bulk_conflict_is_atomic_and_writes_nothing(seeded_world, client):
    ctx = await _setup_calendar(client, seeded_world)
    cal = ctx["calendar"]
    hdrs = school_auth(ctx["user"].id, ctx["school_id"])
    conflict_day = _monday(8)
    created = await client.post(
        f"/api/v1/calendars/{cal['id']}/exceptions",
        json={"exception_type": "SCHOOL_HOLIDAY", "name": "Existing", "exception_date": str(conflict_day)},
        headers=hdrs,
    )
    assert created.status_code == 201, created.text

    payload = {
        "items": [
            {
                "exception_type": "SCHOOL_HOLIDAY",
                "name": "New Holiday",
                "start_date": str(_monday(9)),
                "end_date": str(_monday(9)),
            },
            {
                "exception_type": "HALF_DAY",
                "name": "Conflicting",
                "start_date": str(conflict_day),
                "end_date": str(conflict_day),
            },
        ]
    }
    preview = await client.post(
        f"/api/v1/calendars/{cal['id']}/exceptions/bulk/preview", json=payload, headers=hdrs
    )
    assert preview.status_code == 200
    assert preview.json()["conflict_count"] == 1
    assert preview.json()["valid_count"] == 1

    applied = await client.post(
        f"/api/v1/calendars/{cal['id']}/exceptions/bulk", json=payload, headers=hdrs
    )
    assert applied.status_code == 409
    assert applied.json()["error"]["code"] == "CALENDAR_BULK_INVALID"

    listed = await client.get(f"/api/v1/calendars/{cal['id']}/exceptions", headers=hdrs)
    # Only the pre-existing exception remains.
    assert len(listed.json()) == 1


# ---------------------------------------------------------------------------
# Events
# ---------------------------------------------------------------------------


async def test_event_does_not_change_working_day_classification(seeded_world, client):
    ctx = await _setup_calendar(client, seeded_world)
    cal = ctx["calendar"]
    hdrs = school_auth(ctx["user"].id, ctx["school_id"])
    working_day = _monday(10)
    weekend = _saturday(10)

    for title, day in (("Annual Day", working_day), ("Sports Meet", weekend)):
        resp = await client.post(
            f"/api/v1/calendars/{cal['id']}/events",
            json={
                "title": title,
                "description": "Informational event",
                "start_date": str(day),
                "end_date": str(day),
                "category": "CULTURAL",
                "visibility": "SCHOOL",
            },
            headers=hdrs,
        )
        assert resp.status_code == 201, resp.text

    working = await client.get(
        "/api/v1/calendar-days/resolve",
        params={"academic_year_id": ctx["year"]["id"], "date": str(working_day)},
        headers=hdrs,
    )
    assert working.json()["classification"] == "WORKING_DAY"
    weekend_day = await client.get(
        "/api/v1/calendar-days/resolve",
        params={"academic_year_id": ctx["year"]["id"], "date": str(weekend)},
        headers=hdrs,
    )
    assert weekend_day.json()["classification"] == "NON_WORKING_DAY"

    listed = await client.get(f"/api/v1/calendars/{cal['id']}/events", headers=hdrs)
    assert listed.status_code == 200
    assert len(listed.json()) == 2

    # Update and delete an event.
    event = listed.json()[0]
    upd = await client.patch(
        f"/api/v1/calendar-events/{event['id']}",
        json={"title": "Updated Event", "version": event["version"]},
        headers=hdrs,
    )
    assert upd.status_code == 200, upd.text
    assert upd.json()["title"] == "Updated Event"
    dele = await client.request(
        "DELETE",
        f"/api/v1/calendar-events/{event['id']}",
        headers=hdrs,
        json={"version": upd.json()["version"]},
    )
    assert dele.status_code == 204


# ---------------------------------------------------------------------------
# Summary and audit history
# ---------------------------------------------------------------------------


async def test_calendar_summary_and_audit_history(seeded_world, client, migrator_session):
    ctx = await _setup_calendar(client, seeded_world)
    cal = ctx["calendar"]
    hdrs = school_auth(ctx["user"].id, ctx["school_id"])
    resp = await client.post(
        f"/api/v1/calendars/{cal['id']}/exceptions",
        json={"exception_type": "SCHOOL_HOLIDAY", "name": "Summary Holiday", "exception_date": str(_monday(11))},
        headers=hdrs,
    )
    assert resp.status_code == 201

    summary = await client.get(f"/api/v1/calendars/{cal['id']}/summary", headers=hdrs)
    assert summary.status_code == 200, summary.text
    body = summary.json()
    assert body["exception_count"] == 1
    assert body["summary"]["non_working_days"] > 0

    rows = (
        await migrator_session.scalars(
            select(AuditLog).where(AuditLog.action == "CALENDAR_EXCEPTION_CREATED")
        )
    ).all()
    assert len(rows) == 1
    assert rows[0].after_snapshot["name"] == "Summary Holiday"


# ---------------------------------------------------------------------------
# Attendance integration
# ---------------------------------------------------------------------------


async def _create_attendance_stack(client, world, ctx):
    u = world.school_admin_a1
    sid = world.school_a1_id
    hdrs = school_auth(u.id, sid)
    year = ctx["year"]
    cls = await client.post(
        "/api/v1/academic-classes",
        json={"code": "CAL-GR1", "name": "Grade 1", "academic_year_id": year["id"]},
        headers=hdrs,
    )
    assert cls.status_code == 201, cls.text
    cohort = await client.post(
        "/api/v1/cohorts",
        json={
            "academic_year_id": year["id"],
            "academic_class_id": cls.json()["id"],
            "code": "CAL-SEC-A",
            "name": "Section A",
        },
        headers=hdrs,
    )
    assert cohort.status_code == 201, cohort.text
    person = await client.post(
        "/api/v1/persons",
        json={"first_name": "Cal", "last_name": "Student"},
        headers=auth(u.id),
    )
    assert person.status_code == 201, person.text
    student = await client.post(
        "/api/v1/students",
        json={
            "person_id": person.json()["id"],
            "admission_number": "CAL-ADM-1",
            "admission_date": str(YEAR_START),
        },
        headers=hdrs,
    )
    assert student.status_code == 201, student.text
    enrollment = await client.post(
        "/api/v1/enrollments",
        json={
            "student_id": student.json()["id"],
            "academic_year_id": year["id"],
            "academic_class_id": cls.json()["id"],
            "cohort_id": cohort.json()["id"],
            "start_date": str(YEAR_START),
        },
        headers=hdrs,
    )
    assert enrollment.status_code == 201, enrollment.text
    return {"cohort": cohort.json(), "year": year, "headers": hdrs}


async def test_attendance_rejects_non_working_day_and_allows_half_day(seeded_world, client):
    ctx = await _setup_calendar(client, seeded_world)
    stack = await _create_attendance_stack(client, seeded_world, ctx)
    cal = ctx["calendar"]
    hdrs = stack["headers"]

    sunday = _sunday(4)
    # Sunday is non-working by default.
    rejected = await client.post(
        "/api/v1/attendance-sessions",
        json={
            "cohort_id": stack["cohort"]["id"],
            "academic_year_id": stack["year"]["id"],
            "session_date": str(sunday),
        },
        headers=hdrs,
    )
    assert rejected.status_code == 409, rejected.text
    assert rejected.json()["error"]["code"] == "ATTENDANCE_DATE_NON_WORKING"

    # Authorized exceptional attendance with a reason succeeds and is recorded.
    exceptional = await client.post(
        "/api/v1/attendance-sessions",
        json={
            "cohort_id": stack["cohort"]["id"],
            "academic_year_id": stack["year"]["id"],
            "session_date": str(sunday),
            "exceptional_reason": "Board exam preparation class",
        },
        headers=hdrs,
    )
    assert exceptional.status_code == 201, exceptional.text
    assert exceptional.json()["is_exceptional"] is True
    assert exceptional.json()["exceptional_reason"] == "Board exam preparation class"

    # Half day is an eligible working day (no exception needed).
    half_day = _monday(15)
    mk = await client.post(
        f"/api/v1/calendars/{cal['id']}/exceptions",
        json={"exception_type": "HALF_DAY", "name": "Half Day", "exception_date": str(half_day)},
        headers=hdrs,
    )
    assert mk.status_code == 201, mk.text
    half_session = await client.post(
        "/api/v1/attendance-sessions",
        json={
            "cohort_id": stack["cohort"]["id"],
            "academic_year_id": stack["year"]["id"],
            "session_date": str(half_day),
        },
        headers=hdrs,
    )
    assert half_session.status_code == 201, half_session.text
    assert half_session.json()["is_exceptional"] is False

    # Special working day overriding a weekend is eligible.
    special_sat = _saturday(5)
    mk2 = await client.post(
        f"/api/v1/calendars/{cal['id']}/exceptions",
        json={
            "exception_type": "SPECIAL_WORKING_DAY",
            "name": "Special Saturday",
            "exception_date": str(special_sat),
        },
        headers=hdrs,
    )
    assert mk2.status_code == 201, mk2.text
    special_session = await client.post(
        "/api/v1/attendance-sessions",
        json={
            "cohort_id": stack["cohort"]["id"],
            "academic_year_id": stack["year"]["id"],
            "session_date": str(special_sat),
        },
        headers=hdrs,
    )
    assert special_session.status_code == 201, special_session.text


async def test_attendance_date_outside_academic_year_is_rejected(seeded_world, client):
    ctx = await _setup_calendar(client, seeded_world)
    stack = await _create_attendance_stack(client, seeded_world, ctx)
    resp = await client.post(
        "/api/v1/attendance-sessions",
        json={
            "cohort_id": stack["cohort"]["id"],
            "academic_year_id": stack["year"]["id"],
            "session_date": str(YEAR_START - timedelta(days=5)),
        },
        headers=stack["headers"],
    )
    assert resp.status_code == 400
    assert resp.json()["error"]["code"] == "ATTENDANCE_DATE_OUTSIDE_ACADEMIC_YEAR"


async def test_existing_attendance_preserved_when_calendar_changes(seeded_world, client):
    ctx = await _setup_calendar(client, seeded_world)
    stack = await _create_attendance_stack(client, seeded_world, ctx)
    cal = ctx["calendar"]
    hdrs = stack["headers"]
    day = _monday(20)

    created = await client.post(
        "/api/v1/attendance-sessions",
        json={
            "cohort_id": stack["cohort"]["id"],
            "academic_year_id": stack["year"]["id"],
            "session_date": str(day),
        },
        headers=hdrs,
    )
    assert created.status_code == 201, created.text

    # Turning the date into a holiday later does not delete or alter attendance.
    mk = await client.post(
        f"/api/v1/calendars/{cal['id']}/exceptions",
        json={"exception_type": "SCHOOL_HOLIDAY", "name": "Later Holiday", "exception_date": str(day)},
        headers=hdrs,
    )
    assert mk.status_code == 201, mk.text
    session_id = created.json()["id"]
    still = await client.get(f"/api/v1/attendance-sessions/{session_id}", headers=hdrs)
    assert still.status_code == 200, still.text
    assert still.json()["status"] == "DRAFT"
    assert still.json()["record_count"] == 1


async def test_archived_academic_year_blocks_calendar_writes(seeded_world, client, migrator_session):
    ctx = await _setup_calendar(client, seeded_world)
    cal = ctx["calendar"]
    year_id = ctx["year"]["id"]
    await migrator_session.execute(
        text(
            "UPDATE academic_years SET status = 'ARCHIVED', is_current = false WHERE id = :id"
        ),
        {"id": year_id},
    )
    await migrator_session.commit()
    resp = await client.post(
        f"/api/v1/calendars/{cal['id']}/exceptions",
        json={"exception_type": "SCHOOL_HOLIDAY", "name": "Blocked", "exception_date": str(_monday(21))},
        headers=school_auth(ctx["user"].id, ctx["school_id"]),
    )
    assert resp.status_code == 409
    assert resp.json()["error"]["code"] == "ACADEMIC_YEAR_ARCHIVED"


# ---------------------------------------------------------------------------
# Hardening regression tests
# ---------------------------------------------------------------------------


async def test_exception_description_can_be_cleared_and_version_is_exposed(seeded_world, client):
    ctx = await _setup_calendar(client, seeded_world)
    cal = ctx["calendar"]
    hdrs = school_auth(ctx["user"].id, ctx["school_id"])
    day = _monday(22)
    created = await client.post(
        f"/api/v1/calendars/{cal['id']}/exceptions",
        json={
            "exception_type": "SCHOOL_HOLIDAY",
            "name": "Versioned Holiday",
            "exception_date": str(day),
            "description": "Initial description",
        },
        headers=hdrs,
    )
    assert created.status_code == 201, created.text
    exc = created.json()
    assert exc["version"] == 1

    first = await client.get(
        "/api/v1/calendar-days/resolve",
        params={"academic_year_id": ctx["year"]["id"], "date": str(day)},
        headers=hdrs,
    )
    assert first.status_code == 200, first.text
    assert first.json()["exception_version"] == 1

    updated = await client.patch(
        f"/api/v1/calendar-exceptions/{exc['id']}",
        json={"description": None, "version": exc["version"]},
        headers=hdrs,
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["description"] is None
    assert updated.json()["version"] == 2

    second = await client.get(
        "/api/v1/calendar-days/resolve",
        params={"academic_year_id": ctx["year"]["id"], "date": str(day)},
        headers=hdrs,
    )
    assert second.status_code == 200, second.text
    assert second.json()["exception_version"] == 2


async def test_event_description_can_be_cleared(seeded_world, client):
    ctx = await _setup_calendar(client, seeded_world)
    cal = ctx["calendar"]
    hdrs = school_auth(ctx["user"].id, ctx["school_id"])
    day = _monday(23)
    created = await client.post(
        f"/api/v1/calendars/{cal['id']}/events",
        json={
            "title": "Clearable Event",
            "description": "Details",
            "start_date": str(day),
            "end_date": str(day),
        },
        headers=hdrs,
    )
    assert created.status_code == 201, created.text
    event = created.json()
    updated = await client.patch(
        f"/api/v1/calendar-events/{event['id']}",
        json={"description": None, "version": event["version"]},
        headers=hdrs,
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["description"] is None


async def test_working_day_session_does_not_store_exceptional_reason(seeded_world, client):
    ctx = await _setup_calendar(client, seeded_world)
    stack = await _create_attendance_stack(client, seeded_world, ctx)
    day = _monday(24)
    created = await client.post(
        "/api/v1/attendance-sessions",
        json={
            "cohort_id": stack["cohort"]["id"],
            "academic_year_id": stack["year"]["id"],
            "session_date": str(day),
            "exceptional_reason": "Should not be stored on a normal working day",
        },
        headers=stack["headers"],
    )
    assert created.status_code == 201, created.text
    assert created.json()["is_exceptional"] is False
    assert created.json()["exceptional_reason"] is None


async def test_summary_supports_academic_year_longer_than_366_days(seeded_world, client):
    u = seeded_world.school_admin_a1
    sid = seeded_world.school_a1_id
    year = await _create_year(
        client,
        u.id,
        sid,
        code="LONG-Y",
        start=date(NEXT_YEAR, 1, 1),
        end=date(NEXT_YEAR + 1, 12, 31),
    )
    cal = await _create_calendar(client, u.id, sid, year["id"])
    resp = await client.get(
        f"/api/v1/calendars/{cal['id']}/summary",
        headers=school_auth(u.id, sid),
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["summary"]["working_days"] > 0
    assert body["summary"]["non_working_days"] > 0


async def test_repeated_archive_is_idempotent(seeded_world, client):
    ctx = await _setup_calendar(client, seeded_world)
    cal = ctx["calendar"]
    hdrs = school_auth(ctx["user"].id, ctx["school_id"])
    first = await client.post(
        f"/api/v1/calendars/{cal['id']}/archive",
        json={"version": cal["version"]},
        headers=hdrs,
    )
    assert first.status_code == 200, first.text
    second = await client.post(
        f"/api/v1/calendars/{cal['id']}/archive",
        json={"version": first.json()["version"]},
        headers=hdrs,
    )
    assert second.status_code == 200, second.text
    assert second.json()["status"] == "ARCHIVED"


async def test_weekly_pattern_put_is_allowed_by_cors(client):
    """Browser clients must be able to preflight the PUT weekly-pattern route."""
    resp = await client.options(
        "/api/v1/calendars/any/weekly-pattern",
        headers={
            "Origin": "http://localhost:3000",
            "Access-Control-Request-Method": "PUT",
            "Access-Control-Request-Headers": "authorization,x-school-id,content-type",
        },
    )
    assert resp.status_code == 200, resp.text
    allowed = resp.headers.get("access-control-allow-methods", "")
    assert "PUT" in allowed, allowed
