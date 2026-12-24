"""Academic-year lifecycle integration tests (Phase 3).

Covers creation validation, lifecycle transitions, single-active-year invariant,
closure blockers/warnings, archival immutability and historical preservation.
"""
from __future__ import annotations

from datetime import UTC, date, datetime

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.core.security import create_access_token
from app.db.types import gen_ulid
from app.modules.academic.models import AcademicYear, Cohort
from app.modules.people.models import Person
from app.modules.platform_.models import AuditLog
from app.modules.students.models import Student, StudentEnrollment


def auth(user_id: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(user_id)}"}


def school_auth(user_id: str, school_id: str) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {create_access_token(user_id)}",
        "X-School-ID": school_id,
    }


async def _create_year(
    client,
    user_id: str,
    school_id: str,
    code: str = "Y-2024",
    start: str = "2024-04-01",
    end: str = "2025-03-31",
    **extra,
) -> dict:
    resp = await client.post(
        "/api/v1/academic-years",
        json={"code": code, "name": f"Year {code}", "start_date": start, "end_date": end, **extra},
        headers=school_auth(user_id, school_id),
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


async def _setup_stack(client, world, code_prefix: str = "LIFE") -> dict:
    """Create year/class/cohort/student/enrollment for closure tests."""
    u = world.school_admin_a1
    sid = world.school_a1_id
    hdrs = school_auth(u.id, sid)
    year = await _create_year(client, u.id, sid, code=f"{code_prefix}-Y")
    activate = await client.post(
        f"/api/v1/academic-years/{year['id']}/activate",
        json={"version": year["version"]},
        headers=hdrs,
    )
    assert activate.status_code == 200, activate.text
    year = activate.json()

    cls = await client.post(
        "/api/v1/academic-classes",
        json={"code": f"{code_prefix}-CLS", "name": f"Class {code_prefix}"},
        headers=hdrs,
    )
    assert cls.status_code == 201, cls.text
    cls = cls.json()

    cohort = await client.post(
        "/api/v1/cohorts",
        json={
            "academic_year_id": year["id"],
            "academic_class_id": cls["id"],
            "code": f"{code_prefix}-SEC",
            "name": f"Section {code_prefix}",
        },
        headers=hdrs,
    )
    assert cohort.status_code == 201, cohort.text
    cohort = cohort.json()

    person = await client.post(
        "/api/v1/persons",
        json={"first_name": "Lifecycle", "last_name": "Student"},
        headers=auth(u.id),
    )
    assert person.status_code == 201, person.text
    student = await client.post(
        "/api/v1/students",
        json={
            "person_id": person.json()["id"],
            "admission_number": f"ADM-{code_prefix}",
            "admission_date": "2024-01-15",
        },
        headers=hdrs,
    )
    assert student.status_code == 201, student.text
    student = student.json()

    enrollment = await client.post(
        "/api/v1/enrollments",
        json={
            "student_id": student["id"],
            "academic_year_id": year["id"],
            "academic_class_id": cls["id"],
            "cohort_id": cohort["id"],
            "start_date": "2024-04-01",
        },
        headers=hdrs,
    )
    assert enrollment.status_code == 201, enrollment.text
    return {
        "year": year,
        "class": cls,
        "cohort": cohort,
        "student": student,
        "enrollment": enrollment.json(),
    }


async def _activate(client, year: dict, user_id: str, school_id: str) -> dict:
    resp = await client.post(
        f"/api/v1/academic-years/{year['id']}/activate",
        json={"version": year["version"]},
        headers=school_auth(user_id, school_id),
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


async def test_create_sets_planned_and_rejects_status_injection(seeded_world, client):
    hdrs = school_auth(seeded_world.school_admin_a1.id, seeded_world.school_a1_id)

    injected = await client.post(
        "/api/v1/academic-years",
        json={
            "code": "INJECT",
            "name": "Inject",
            "start_date": "2024-04-01",
            "end_date": "2025-03-31",
            "status": "ACTIVE",
        },
        headers=hdrs,
    )
    assert injected.status_code == 422
    assert injected.json()["error"]["code"] == "VALIDATION_ERROR"

    created = await client.post(
        "/api/v1/academic-years",
        json={
            "code": "PLAN-1",
            "name": "Planned Year",
            "start_date": "2024-04-01",
            "end_date": "2025-03-31",
        },
        headers=hdrs,
    )
    assert created.status_code == 201
    assert created.json()["status"] == "PLANNED"


async def test_create_invalid_date_range_400(seeded_world, client):
    hdrs = school_auth(seeded_world.school_admin_a1.id, seeded_world.school_a1_id)

    same = await client.post(
        "/api/v1/academic-years",
        json={"code": "SAME", "name": "Same", "start_date": "2024-04-01", "end_date": "2024-04-01"},
        headers=hdrs,
    )
    assert same.status_code == 400
    assert same.json()["error"]["code"] == "ACADEMIC_YEAR_INVALID_DATES"

    reversed_dates = await client.post(
        "/api/v1/academic-years",
        json={"code": "REV", "name": "Rev", "start_date": "2025-03-31", "end_date": "2024-04-01"},
        headers=hdrs,
    )
    assert reversed_dates.status_code == 400
    assert reversed_dates.json()["error"]["code"] == "ACADEMIC_YEAR_INVALID_DATES"


async def test_create_overlapping_dates_409_but_adjacent_allowed(seeded_world, client):
    u = seeded_world.school_admin_a1
    sid = seeded_world.school_a1_id
    hdrs = school_auth(u.id, sid)

    first = await _create_year(client, u.id, sid, code="OV-1", start="2024-04-01", end="2025-03-31")
    assert first["status"] == "PLANNED"

    overlap = await client.post(
        "/api/v1/academic-years",
        json={
            "code": "OV-2",
            "name": "Overlap",
            "start_date": "2025-01-01",
            "end_date": "2025-12-31",
        },
        headers=hdrs,
    )
    assert overlap.status_code == 409
    assert overlap.json()["error"]["code"] == "ACADEMIC_YEAR_DATE_OVERLAP"

    adjacent = await client.post(
        "/api/v1/academic-years",
        json={
            "code": "OV-3",
            "name": "Adjacent",
            "start_date": "2025-04-01",
            "end_date": "2026-03-31",
        },
        headers=hdrs,
    )
    assert adjacent.status_code == 201


async def test_update_cannot_bypass_lifecycle_status(seeded_world, client):
    u = seeded_world.school_admin_a1
    sid = seeded_world.school_a1_id
    hdrs = school_auth(u.id, sid)
    year = await _create_year(client, u.id, sid, code="BYPASS")

    bypass = await client.patch(
        f"/api/v1/academic-years/{year['id']}",
        json={"status": "ACTIVE", "version": year["version"]},
        headers=hdrs,
    )
    assert bypass.status_code == 422

    get_after = await client.get(f"/api/v1/academic-years/{year['id']}", headers=hdrs)
    assert get_after.status_code == 200
    assert get_after.json()["status"] == "PLANNED"

    renamed = await client.patch(
        f"/api/v1/academic-years/{year['id']}",
        json={"name": "Renamed Year", "version": year["version"]},
        headers=hdrs,
    )
    assert renamed.status_code == 200
    assert renamed.json()["status"] == "PLANNED"


async def test_activate_audit_and_single_active_per_school(seeded_world, client, migrator_session):
    u = seeded_world.school_admin_a1
    sid = seeded_world.school_a1_id
    hdrs = school_auth(u.id, sid)

    y1 = await _create_year(client, u.id, sid, code="ACT-1", start="2024-04-01", end="2025-03-31")
    y2 = await _create_year(client, u.id, sid, code="ACT-2", start="2025-04-01", end="2026-03-31")

    active1 = await client.post(
        f"/api/v1/academic-years/{y1['id']}/activate",
        json={"version": y1["version"]},
        headers=hdrs,
    )
    assert active1.status_code == 200
    assert active1.json()["status"] == "ACTIVE"
    assert active1.json()["is_current"] is True

    second = await client.post(
        f"/api/v1/academic-years/{y2['id']}/activate",
        json={"version": y2["version"]},
        headers=hdrs,
    )
    assert second.status_code == 409
    assert second.json()["error"]["code"] == "ACADEMIC_YEAR_ALREADY_ACTIVE"

    y2_after = await client.get(f"/api/v1/academic-years/{y2['id']}", headers=hdrs)
    assert y2_after.json()["status"] == "PLANNED"

    # A different school can have its own active year.
    b = seeded_world.school_admin_b1
    bsid = seeded_world.school_b1_id
    by = await _create_year(client, b.id, bsid, code="B-ACT", start="2024-04-01", end="2025-03-31")
    bactivate = await client.post(
        f"/api/v1/academic-years/{by['id']}/activate",
        json={"version": by["version"]},
        headers=school_auth(b.id, bsid),
    )
    assert bactivate.status_code == 200
    assert bactivate.json()["status"] == "ACTIVE"

    async with migrator_session.begin():
        logs = (
            await migrator_session.scalars(
                select(AuditLog).where(
                    AuditLog.entity_type == "academic_year",
                    AuditLog.entity_id == y1["id"],
                    AuditLog.action == "ACADEMIC_YEAR_ACTIVATED",
                )
            )
        ).all()
        assert len(logs) == 1
        assert logs[0].school_id == sid
        assert logs[0].after_snapshot["status"] == "ACTIVE"


async def test_closure_blockers_reported_then_resolved_and_archived(
    seeded_world, client, migrator_session
):
    u = seeded_world.school_admin_a1
    sid = seeded_world.school_a1_id
    hdrs = school_auth(u.id, sid)
    stack = await _setup_stack(client, seeded_world, "BLK")
    year = stack["year"]

    attendance = await client.post(
        "/api/v1/attendance-sessions",
        json={
            "cohort_id": stack["cohort"]["id"],
            "academic_year_id": year["id"],
            "session_date": "2024-11-01",
        },
        headers=hdrs,
    )
    assert attendance.status_code == 201, attendance.text
    attendance = attendance.json()

    timetable = await client.post(
        "/api/v1/timetables",
        json={"academic_year_id": year["id"], "name": "Draft timetable"},
        headers=hdrs,
    )
    assert timetable.status_code == 201, timetable.text
    timetable = timetable.json()

    preview = await client.get(
        f"/api/v1/academic-years/{year['id']}/closure-validation", headers=hdrs
    )
    assert preview.status_code == 200
    body = preview.json()
    assert body["can_close"] is False
    codes = {b["code"] for b in body["blockers"]}
    assert {"DRAFT_ATTENDANCE_SESSIONS", "DRAFT_TIMETABLES"} <= codes
    assert "ACTIVE_ENROLLMENTS" not in codes
    warning_codes = {w["code"] for w in body["warnings"]}
    assert "ACTIVE_ENROLLMENTS" in warning_codes
    for blocker in body["blockers"]:
        assert blocker["affected_count"] >= 1
        assert blocker["description"]
        assert blocker["recommended_resolution"]
        assert blocker["entity_type"]

    blocked = await client.post(
        f"/api/v1/academic-years/{year['id']}/close",
        json={"version": year["version"]},
        headers=hdrs,
    )
    assert blocked.status_code == 409
    assert blocked.json()["error"]["code"] == "ACADEMIC_YEAR_CLOSURE_BLOCKED"
    assert blocked.json()["error"]["details"]["blockers"]

    unchanged = await client.get(f"/api/v1/academic-years/{year['id']}", headers=hdrs)
    assert unchanged.json()["status"] == "ACTIVE"
    assert unchanged.json()["is_current"] is True
    async with migrator_session.begin():
        persisted_year = await migrator_session.get(AcademicYear, year["id"])
        assert persisted_year.status == "ACTIVE"
        assert persisted_year.is_current is True
        closing_audits = await migrator_session.scalar(
            select(func.count())
            .select_from(AuditLog)
            .where(
                AuditLog.entity_type == "academic_year",
                AuditLog.entity_id == year["id"],
                AuditLog.action == "ACADEMIC_YEAR_CLOSING_STARTED",
            )
        )
        assert closing_audits == 0

    # Resolve blockers explicitly (no automatic mutation during closure).
    submitted = await client.post(
        f"/api/v1/attendance-sessions/{attendance['id']}/submit",
        json={"version": attendance["version"]},
        headers=hdrs,
    )
    assert submitted.status_code == 200, submitted.text
    # The ACTIVE enrollment with valid year placement is not a blocker.
    published = await client.post(
        f"/api/v1/timetables/{timetable['id']}/publish",
        json={"version": timetable["version"]},
        headers=hdrs,
    )
    assert published.status_code == 200
    assert published.json()["success"] is True

    ready = await client.get(
        f"/api/v1/academic-years/{year['id']}/closure-validation", headers=hdrs
    )
    assert ready.status_code == 200
    assert ready.json()["can_close"] is True
    assert ready.json()["blockers"] == []

    closing = await client.post(
        f"/api/v1/academic-years/{year['id']}/close",
        json={"version": year["version"]},
        headers=hdrs,
    )
    assert closing.status_code == 200, closing.text
    assert closing.json()["status"] == "CLOSING"
    assert closing.json()["is_current"] is False

    archived = await client.post(
        f"/api/v1/academic-years/{year['id']}/archive",
        json={"version": closing.json()["version"]},
        headers=hdrs,
    )
    assert archived.status_code == 200, archived.text
    assert archived.json()["status"] == "ARCHIVED"
    assert archived.json()["is_current"] is False

    # Historical records stay queryable with original academic-year relationship.
    year_read = await client.get(f"/api/v1/academic-years/{year['id']}", headers=hdrs)
    assert year_read.status_code == 200
    enrollment_read = await client.get(
        f"/api/v1/enrollments/{stack['enrollment']['id']}", headers=hdrs
    )
    assert enrollment_read.status_code == 200
    assert enrollment_read.json()["academic_year_id"] == year["id"]
    assert enrollment_read.json()["status"] == "ACTIVE"
    async with migrator_session.begin():
        persisted_enrollment = await migrator_session.get(
            StudentEnrollment, stack["enrollment"]["id"]
        )
        assert persisted_enrollment.status == "ACTIVE"
        assert persisted_enrollment.academic_year_id == year["id"]
    attendance_read = await client.get(
        f"/api/v1/attendance-sessions/{attendance['id']}", headers=hdrs
    )
    assert attendance_read.status_code == 200
    assert attendance_read.json()["academic_year_id"] == year["id"]
    timetable_read = await client.get(
        f"/api/v1/timetables/{timetable['id']}", headers=hdrs
    )
    assert timetable_read.status_code == 200
    assert timetable_read.json()["academic_year_id"] == year["id"]

    audit = await client.get(
        "/api/v1/audit-logs",
        params={"entity_type": "academic_year", "entity_id": year["id"], "limit": 50},
        headers=hdrs,
    )
    assert audit.status_code == 200
    actions = {item["action"] for item in audit.json()["items"]}
    assert {
        "ACADEMIC_YEAR_CREATED",
        "ACADEMIC_YEAR_ACTIVATED",
        "ACADEMIC_YEAR_CLOSING_STARTED",
        "ACADEMIC_YEAR_ARCHIVED",
    } <= actions


async def test_closure_warnings_are_non_blocking(seeded_world, client):
    u = seeded_world.school_admin_a1
    sid = seeded_world.school_a1_id
    hdrs = school_auth(u.id, sid)
    year = await _activate(
        client, await _create_year(client, u.id, sid, code="WARN-Y"), u.id, sid
    )

    term = await client.post(
        "/api/v1/academic-terms",
        json={
            "academic_year_id": year["id"],
            "code": "T1",
            "name": "Term 1",
            "start_date": "2024-04-01",
            "end_date": "2024-09-30",
        },
        headers=hdrs,
    )
    assert term.status_code == 201, term.text

    preview = await client.get(
        f"/api/v1/academic-years/{year['id']}/closure-validation", headers=hdrs
    )
    assert preview.status_code == 200
    body = preview.json()
    assert body["can_close"] is True
    assert body["blockers"] == []
    assert any(w["code"] == "ACTIVE_TERMS" for w in body["warnings"])

    closing = await client.post(
        f"/api/v1/academic-years/{year['id']}/close",
        json={"version": year["version"]},
        headers=hdrs,
    )
    assert closing.status_code == 200
    assert closing.json()["status"] == "CLOSING"


async def test_archived_year_immutable_and_rejects_new_records(seeded_world, client):
    u = seeded_world.school_admin_a1
    sid = seeded_world.school_a1_id
    hdrs = school_auth(u.id, sid)
    stack = await _setup_stack(client, seeded_world, "ARCH")
    year = stack["year"]

    # Complete the active enrollment so closure is unblocked.
    completed = await client.patch(
        f"/api/v1/enrollments/{stack['enrollment']['id']}",
        json={"status": "COMPLETED", "version": stack["enrollment"]["version"]},
        headers=hdrs,
    )
    assert completed.status_code == 200, completed.text

    closing = await client.post(
        f"/api/v1/academic-years/{year['id']}/close",
        json={"version": year["version"]},
        headers=hdrs,
    )
    assert closing.status_code == 200, closing.text
    archived = await client.post(
        f"/api/v1/academic-years/{year['id']}/archive",
        json={"version": closing.json()["version"]},
        headers=hdrs,
    )
    assert archived.status_code == 200, archived.text
    archived_body = archived.json()

    edit = await client.patch(
        f"/api/v1/academic-years/{year['id']}",
        json={"name": "Should Fail", "version": archived_body["version"]},
        headers=hdrs,
    )
    assert edit.status_code == 409
    assert edit.json()["error"]["code"] == "ACADEMIC_YEAR_ARCHIVED"

    date_edit = await client.patch(
        f"/api/v1/academic-years/{year['id']}",
        json={"end_date": "2025-06-30", "version": archived_body["version"]},
        headers=hdrs,
    )
    assert date_edit.status_code == 409
    assert date_edit.json()["error"]["code"] == "ACADEMIC_YEAR_ARCHIVED"

    delete = await client.request(
        "DELETE",
        f"/api/v1/academic-years/{year['id']}",
        json={"version": archived_body["version"]},
        headers=hdrs,
    )
    assert delete.status_code == 409
    assert delete.json()["error"]["code"] == "ACADEMIC_YEAR_ARCHIVED"

    term = await client.post(
        "/api/v1/academic-terms",
        json={
            "academic_year_id": year["id"],
            "code": "LATE",
            "name": "Late Term",
            "start_date": "2024-04-01",
            "end_date": "2024-09-30",
        },
        headers=hdrs,
    )
    assert term.status_code == 409
    assert term.json()["error"]["code"] == "ACADEMIC_YEAR_ARCHIVED"

    cohort = await client.post(
        "/api/v1/cohorts",
        json={
            "academic_year_id": year["id"],
            "academic_class_id": stack["class"]["id"],
            "code": "LATE-SEC",
            "name": "Late Section",
        },
        headers=hdrs,
    )
    assert cohort.status_code == 409
    assert cohort.json()["error"]["code"] == "ACADEMIC_YEAR_ARCHIVED"

    attendance = await client.post(
        "/api/v1/attendance-sessions",
        json={
            "cohort_id": stack["cohort"]["id"],
            "academic_year_id": year["id"],
            "session_date": "2024-11-02",
        },
        headers=hdrs,
    )
    assert attendance.status_code == 409
    assert attendance.json()["error"]["code"] == "ACADEMIC_YEAR_ARCHIVED"


async def test_invalid_lifecycle_transitions_and_repeat_closure(seeded_world, client):
    u = seeded_world.school_admin_a1
    sid = seeded_world.school_a1_id
    hdrs = school_auth(u.id, sid)
    year = await _create_year(client, u.id, sid, code="TRANS-Y")

    # PLANNED cannot skip directly to CLOSING or ARCHIVED.
    close_planned = await client.post(
        f"/api/v1/academic-years/{year['id']}/close",
        json={"version": year["version"]},
        headers=hdrs,
    )
    assert close_planned.status_code == 409
    assert close_planned.json()["error"]["code"] == "INVALID_ACADEMIC_YEAR_TRANSITION"

    archive_planned = await client.post(
        f"/api/v1/academic-years/{year['id']}/archive",
        json={"version": year["version"]},
        headers=hdrs,
    )
    assert archive_planned.status_code == 409
    assert archive_planned.json()["error"]["code"] == "INVALID_ACADEMIC_YEAR_TRANSITION"

    active = await _activate(client, year, u.id, sid)
    closing = await client.post(
        f"/api/v1/academic-years/{year['id']}/close",
        json={"version": active["version"]},
        headers=hdrs,
    )
    assert closing.status_code == 200

    # Repeated close must not corrupt state or duplicate effects.
    repeated = await client.post(
        f"/api/v1/academic-years/{year['id']}/close",
        json={"version": closing.json()["version"]},
        headers=hdrs,
    )
    assert repeated.status_code == 409
    assert repeated.json()["error"]["code"] == "INVALID_ACADEMIC_YEAR_TRANSITION"

    archived = await client.post(
        f"/api/v1/academic-years/{year['id']}/archive",
        json={"version": closing.json()["version"]},
        headers=hdrs,
    )
    assert archived.status_code == 200
    reactivate = await client.post(
        f"/api/v1/academic-years/{year['id']}/activate",
        json={"version": archived.json()["version"]},
        headers=hdrs,
    )
    assert reactivate.status_code == 409
    assert reactivate.json()["error"]["code"] == "INVALID_ACADEMIC_YEAR_TRANSITION"


async def test_invalid_enrollment_relationships_block_closure(
    seeded_world, client, migrator_session
):
    u = seeded_world.school_admin_a1
    sid = seeded_world.school_a1_id
    org = seeded_world.org_a_id
    hdrs = school_auth(u.id, sid)
    stack = await _setup_stack(client, seeded_world, "INV")
    year = stack["year"]
    cls = stack["class"]
    cohort = stack["cohort"]
    start = date(2024, 4, 1)

    year2 = await _create_year(
        client, u.id, sid, code="INV-Y2", start="2025-04-01", end="2026-03-31"
    )
    cls2_resp = await client.post(
        "/api/v1/academic-classes",
        json={"code": "INV-CLS2", "name": "Class 2"},
        headers=hdrs,
    )
    assert cls2_resp.status_code == 201, cls2_resp.text
    cls2 = cls2_resp.json()
    cohort2_resp = await client.post(
        "/api/v1/cohorts",
        json={
            "academic_year_id": year2["id"],
            "academic_class_id": cls["id"],
            "code": "INV-C2",
            "name": "Other year cohort",
        },
        headers=hdrs,
    )
    assert cohort2_resp.status_code == 201, cohort2_resp.text
    cohort3_resp = await client.post(
        "/api/v1/cohorts",
        json={
            "academic_year_id": year["id"],
            "academic_class_id": cls["id"],
            "code": "INV-C3",
            "name": "Deleted cohort",
        },
        headers=hdrs,
    )
    assert cohort3_resp.status_code == 201, cohort3_resp.text
    deleted_cohort = cohort3_resp.json()

    async with migrator_session.begin():
        cohort_row = await migrator_session.get(Cohort, deleted_cohort["id"])
        cohort_row.deleted_at = datetime.now(UTC)
        await migrator_session.flush()

        def make_student(admission: str, status: str = "ACTIVE") -> Student:
            person = Person(
                id=gen_ulid(),
                organization_id=org,
                first_name="Invalid",
                last_name=admission,
            )
            student = Student(
                id=gen_ulid(),
                school_id=sid,
                organization_id=org,
                person_id=person.id,
                admission_number=admission,
                admission_date=date(2024, 1, 15),
                status=status,
            )
            migrator_session.add_all([person, student])
            return student

        def make_enrollment(
            student: Student,
            *,
            academic_year_id: str,
            academic_class_id: str,
            cohort_id: str,
            start_date: date = start,
            end_date: date | None = None,
        ) -> StudentEnrollment:
            enrollment = StudentEnrollment(
                id=gen_ulid(),
                school_id=sid,
                organization_id=org,
                student_id=student.id,
                academic_year_id=academic_year_id,
                academic_class_id=academic_class_id,
                cohort_id=cohort_id,
                start_date=start_date,
                end_date=end_date,
                enrollment_type="REGULAR",
                status="ACTIVE",
            )
            migrator_session.add(enrollment)
            return enrollment

        year_mismatch_student = make_student("INV-S-YEAR")
        year_mismatch = make_enrollment(
            year_mismatch_student,
            academic_year_id=year["id"],
            academic_class_id=cls["id"],
            cohort_id=cohort2_resp.json()["id"],
        )
        class_mismatch_student = make_student("INV-S-CLASS")
        class_mismatch = make_enrollment(
            class_mismatch_student,
            academic_year_id=year["id"],
            academic_class_id=cls2["id"],
            cohort_id=cohort["id"],
        )
        invalid_dates_student = make_student("INV-S-DATE")
        invalid_dates = make_enrollment(
            invalid_dates_student,
            academic_year_id=year["id"],
            academic_class_id=cls["id"],
            cohort_id=cohort["id"],
            start_date=date(2024, 6, 1),
            end_date=date(2024, 5, 1),
        )
        inactive_student = make_student("INV-S-STATUS", status="WITHDRAWN")
        status_mismatch = make_enrollment(
            inactive_student,
            academic_year_id=year["id"],
            academic_class_id=cls["id"],
            cohort_id=cohort["id"],
        )
        deleted_cohort_student = make_student("INV-S-COHORT")
        deleted_cohort_enrollment = make_enrollment(
            deleted_cohort_student,
            academic_year_id=year["id"],
            academic_class_id=cls["id"],
            cohort_id=deleted_cohort["id"],
        )
        await migrator_session.flush()

    preview = await client.get(
        f"/api/v1/academic-years/{year['id']}/closure-validation", headers=hdrs
    )
    assert preview.status_code == 200
    body = preview.json()
    assert body["can_close"] is False
    blockers_by_code = {b["code"]: b for b in body["blockers"]}
    expected_codes = {
        "ENROLLMENT_YEAR_MISMATCH",
        "ENROLLMENT_CLASS_MISMATCH",
        "ENROLLMENT_INVALID_DATES",
        "ENROLLMENT_STUDENT_STATUS_MISMATCH",
        "ENROLLMENT_COHORT_DELETED",
    }
    assert expected_codes <= set(blockers_by_code)
    assert "ACTIVE_ENROLLMENTS" not in blockers_by_code
    expected_samples = {
        "ENROLLMENT_YEAR_MISMATCH": year_mismatch.id,
        "ENROLLMENT_CLASS_MISMATCH": class_mismatch.id,
        "ENROLLMENT_INVALID_DATES": invalid_dates.id,
        "ENROLLMENT_STUDENT_STATUS_MISMATCH": status_mismatch.id,
        "ENROLLMENT_COHORT_DELETED": deleted_cohort_enrollment.id,
    }
    for code, enrollment_id in expected_samples.items():
        blocker = blockers_by_code[code]
        assert blocker["affected_count"] >= 1
        assert enrollment_id in blocker["sample_entity_ids"]
        assert blocker["description"]
        assert blocker["recommended_resolution"]

    blocked = await client.post(
        f"/api/v1/academic-years/{year['id']}/close",
        json={"version": year["version"]},
        headers=hdrs,
    )
    assert blocked.status_code == 409
    assert blocked.json()["error"]["code"] == "ACADEMIC_YEAR_CLOSURE_BLOCKED"

    async with migrator_session.begin():
        persisted = await migrator_session.get(AcademicYear, year["id"])
        assert persisted.status == "ACTIVE"
        assert persisted.is_current is True


async def test_status_is_current_consistency_and_db_constraints(
    seeded_world, client, migrator_session
):
    u = seeded_world.school_admin_a1
    sid = seeded_world.school_a1_id
    org = seeded_world.org_a_id
    hdrs = school_auth(u.id, sid)

    y1 = await _create_year(client, u.id, sid, code="INV-C1", start="2024-04-01", end="2025-03-31")
    y2 = await _create_year(client, u.id, sid, code="INV-C2", start="2025-04-01", end="2026-03-31")
    assert y1["status"] == "PLANNED"
    assert y1["is_current"] is False

    active = await _activate(client, y1, u.id, sid)
    assert active["status"] == "ACTIVE"
    assert active["is_current"] is True

    # DB must reject contradictory status/is_current combinations.
    try:
        async with migrator_session.begin():
            migrator_session.add(
                AcademicYear(
                    id=gen_ulid(),
                    school_id=sid,
                    organization_id=org,
                    code="INV-BAD",
                    name="Bad Year",
                    start_date=date(2026, 4, 1),
                    end_date=date(2027, 3, 31),
                    status="PLANNED",
                    is_current=True,
                )
            )
            await migrator_session.flush()
    except IntegrityError as exc:
        assert "ck_academic_years_status_is_current" in str(exc)
    else:
        pytest.fail("PLANNED is_current=true was accepted by PostgreSQL")

    try:
        async with migrator_session.begin():
            row = await migrator_session.get(AcademicYear, y1["id"])
            row.is_current = False
            await migrator_session.flush()
    except IntegrityError as exc:
        assert "ck_academic_years_status_is_current" in str(exc)
    else:
        pytest.fail("ACTIVE is_current=false was accepted by PostgreSQL")

    try:
        async with migrator_session.begin():
            row = await migrator_session.get(AcademicYear, y2["id"])
            row.is_current = True
            await migrator_session.flush()
    except IntegrityError as exc:
        assert "ck_academic_years_status_is_current" in str(exc)
    else:
        pytest.fail("PLANNED is_current=true update was accepted by PostgreSQL")

    # Failed activation leaves both persisted rows consistent.
    failed_activation = await client.post(
        f"/api/v1/academic-years/{y2['id']}/activate",
        json={"version": y2["version"]},
        headers=hdrs,
    )
    assert failed_activation.status_code == 409
    assert failed_activation.json()["error"]["code"] == "ACADEMIC_YEAR_ALREADY_ACTIVE"
    async with migrator_session.begin():
        row1 = await migrator_session.get(AcademicYear, y1["id"])
        row2 = await migrator_session.get(AcademicYear, y2["id"])
        assert row1.status == "ACTIVE" and row1.is_current is True
        assert row2.status == "PLANNED" and row2.is_current is False

    closing = await client.post(
        f"/api/v1/academic-years/{y1['id']}/close",
        json={"version": active["version"]},
        headers=hdrs,
    )
    assert closing.status_code == 200, closing.text
    assert closing.json()["status"] == "CLOSING"
    assert closing.json()["is_current"] is False
    archived = await client.post(
        f"/api/v1/academic-years/{y1['id']}/archive",
        json={"version": closing.json()["version"]},
        headers=hdrs,
    )
    assert archived.status_code == 200, archived.text
    assert archived.json()["status"] == "ARCHIVED"
    assert archived.json()["is_current"] is False

    listed = await client.get("/api/v1/academic-years", headers=hdrs)
    assert listed.status_code == 200
    items = {item["id"]: item for item in listed.json()["items"]}
    assert items[y1["id"]]["status"] == "ARCHIVED"
    assert items[y1["id"]]["is_current"] is False
    assert items[y2["id"]]["status"] == "PLANNED"
    assert items[y2["id"]]["is_current"] is False


async def test_closing_allows_resolution_update_but_blocks_roll_number_change(
    seeded_world, client, migrator_session
):
    u = seeded_world.school_admin_a1
    sid = seeded_world.school_a1_id
    hdrs = school_auth(u.id, sid)
    stack = await _setup_stack(client, seeded_world, "CLSRES")
    year = stack["year"]
    enrollment = stack["enrollment"]

    closing = await client.post(
        f"/api/v1/academic-years/{year['id']}/close",
        json={"version": year["version"]},
        headers=hdrs,
    )
    assert closing.status_code == 200, closing.text

    blocked_edit = await client.patch(
        f"/api/v1/enrollments/{enrollment['id']}",
        json={"roll_number": "NEW-ROLL", "version": enrollment["version"]},
        headers=hdrs,
    )
    assert blocked_edit.status_code == 409
    assert blocked_edit.json()["error"]["code"] == "ACADEMIC_YEAR_CLOSING"

    resolution = await client.patch(
        f"/api/v1/enrollments/{enrollment['id']}",
        json={"status": "COMPLETED", "version": enrollment["version"]},
        headers=hdrs,
    )
    assert resolution.status_code == 200, resolution.text
    assert resolution.json()["status"] == "COMPLETED"
    async with migrator_session.begin():
        persisted = await migrator_session.get(StudentEnrollment, enrollment["id"])
        assert persisted.status == "COMPLETED"
        assert persisted.roll_number is None


async def test_soft_deleted_planned_year_excluded_from_overlap(
    seeded_world, client, migrator_session
):
    u = seeded_world.school_admin_a1
    sid = seeded_world.school_a1_id
    hdrs = school_auth(u.id, sid)
    old = await _create_year(
        client, u.id, sid, code="DEL-OLD", start="2024-04-01", end="2025-03-31"
    )
    deleted = await client.request(
        "DELETE",
        f"/api/v1/academic-years/{old['id']}",
        json={"version": old["version"]},
        headers=hdrs,
    )
    assert deleted.status_code in {200, 204}, deleted.text

    new = await _create_year(
        client, u.id, sid, code="DEL-NEW", start="2024-04-01", end="2025-03-31"
    )
    assert new["status"] == "PLANNED"
    async with migrator_session.begin():
        old_row = await migrator_session.get(AcademicYear, old["id"])
        assert old_row.deleted_at is not None
        new_row = await migrator_session.get(AcademicYear, new["id"])
        assert new_row.deleted_at is None
