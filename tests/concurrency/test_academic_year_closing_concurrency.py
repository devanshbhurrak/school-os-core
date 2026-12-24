"""Concurrency tests for CLOSING and ARCHIVED academic-year write protection."""
from __future__ import annotations

import asyncio
from datetime import date

from sqlalchemy import func, select

from app.core.security import create_access_token
from app.modules.academic.models import AcademicTerm, AcademicYear, Cohort
from app.modules.attendance.models import AttendanceSession
from app.modules.platform_.models import AuditLog
from app.modules.students.models import StudentEnrollment
from app.modules.teachers.models import TeacherAssignment
from app.modules.timetables.models import PeriodDefinition, Timetable, TimetableSlot


def auth(user_id: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(user_id)}"}


def school_auth(user_id: str, school_id: str) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {create_access_token(user_id)}",
        "X-School-ID": school_id,
    }


async def _create_year(client, user_id: str, school_id: str, code: str) -> dict:
    resp = await client.post(
        "/api/v1/academic-years",
        json={
            "code": code,
            "name": f"Year {code}",
            "start_date": "2024-04-01",
            "end_date": "2025-03-31",
        },
        headers=school_auth(user_id, school_id),
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


async def _setup_stack(client, world, code: str) -> dict:
    u = world.school_admin_a1
    sid = world.school_a1_id
    hdrs = school_auth(u.id, sid)
    year = await _create_year(client, u.id, sid, f"{code}-Y")
    activated = await client.post(
        f"/api/v1/academic-years/{year['id']}/activate",
        json={"version": year["version"]},
        headers=hdrs,
    )
    assert activated.status_code == 200, activated.text
    year = activated.json()

    cls = await client.post(
        "/api/v1/academic-classes",
        json={"code": f"{code}-CLS", "name": f"Class {code}"},
        headers=hdrs,
    )
    assert cls.status_code == 201, cls.text
    cls = cls.json()
    cohort = await client.post(
        "/api/v1/cohorts",
        json={
            "academic_year_id": year["id"],
            "academic_class_id": cls["id"],
            "code": f"{code}-SEC",
            "name": f"Section {code}",
        },
        headers=hdrs,
    )
    assert cohort.status_code == 201, cohort.text
    cohort = cohort.json()

    person = await client.post(
        "/api/v1/persons",
        json={"first_name": "Closing", "last_name": "Student"},
        headers=auth(u.id),
    )
    assert person.status_code == 201, person.text
    student = await client.post(
        "/api/v1/students",
        json={
            "person_id": person.json()["id"],
            "admission_number": f"ADM-{code}",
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


async def _close_year(client, world, year: dict) -> dict:
    u = world.school_admin_a1
    sid = world.school_a1_id
    resp = await client.post(
        f"/api/v1/academic-years/{year['id']}/close",
        json={"version": year["version"]},
        headers=school_auth(u.id, sid),
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


async def test_closing_year_rejects_new_operational_records(
    seeded_world, client, migrator_session
):
    u = seeded_world.school_admin_a1
    sid = seeded_world.school_a1_id
    hdrs = school_auth(u.id, sid)
    stack = await _setup_stack(client, seeded_world, "CLOSE")
    year = stack["year"]
    cohort = stack["cohort"]
    cls = stack["class"]
    student = stack["student"]
    enrollment = stack["enrollment"]

    # Pre-create supporting config so slot and assignment guards are reached.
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
    teacher_person = await client.post(
        "/api/v1/persons",
        json={"first_name": "Closing", "last_name": "Teacher"},
        headers=auth(u.id),
    )
    assert teacher_person.status_code == 201, teacher_person.text
    teacher = await client.post(
        "/api/v1/teachers",
        json={
            "person_id": teacher_person.json()["id"],
            "employee_number": "EMP-CLOSE",
            "designation": "Teacher",
            "joining_date": "2024-01-15",
        },
        headers=hdrs,
    )
    assert teacher.status_code == 201, teacher.text
    subject = await client.post(
        "/api/v1/subjects",
        json={"code": "SUB-CLOSE", "name": "Subject Closing"},
        headers=hdrs,
    )
    assert subject.status_code == 201, subject.text
    period = await client.post(
        "/api/v1/period-definitions",
        json={
            "academic_year_id": year["id"],
            "name": "Period 1",
            "period_type": "LESSON",
            "start_time": "08:00:00",
            "end_time": "09:00:00",
            "sort_order": 1,
        },
        headers=hdrs,
    )
    assert period.status_code == 201, period.text

    closing = await _close_year(client, seeded_world, year)
    assert closing["status"] == "CLOSING"
    assert closing["is_current"] is False

    async with migrator_session.begin():
        before_counts = {
            "terms": await migrator_session.scalar(
                select(func.count()).select_from(AcademicTerm)
            ),
            "cohorts": await migrator_session.scalar(
                select(func.count()).select_from(Cohort)
            ),
            "enrollments": await migrator_session.scalar(
                select(func.count()).select_from(StudentEnrollment)
            ),
            "attendance": await migrator_session.scalar(
                select(func.count()).select_from(AttendanceSession)
            ),
            "timetables": await migrator_session.scalar(
                select(func.count()).select_from(Timetable)
            ),
            "periods": await migrator_session.scalar(
                select(func.count()).select_from(PeriodDefinition)
            ),
            "slots": await migrator_session.scalar(
                select(func.count()).select_from(TimetableSlot)
            ),
            "assignments": await migrator_session.scalar(
                select(func.count()).select_from(TeacherAssignment)
            ),
        }

    attempts = [
        await client.post(
            "/api/v1/academic-terms",
            json={
                "academic_year_id": year["id"],
                "code": "LATE",
                "name": "Late Term",
                "start_date": "2024-04-01",
                "end_date": "2024-09-30",
            },
            headers=hdrs,
        ),
        await client.post(
            "/api/v1/cohorts",
            json={
                "academic_year_id": year["id"],
                "academic_class_id": cls["id"],
                "code": "LATE-SEC",
                "name": "Late Section",
            },
            headers=hdrs,
        ),
        await client.post(
            "/api/v1/enrollments",
            json={
                "student_id": student["id"],
                "academic_year_id": year["id"],
                "academic_class_id": cls["id"],
                "cohort_id": cohort["id"],
                "start_date": "2024-04-01",
            },
            headers=hdrs,
        ),
        await client.post(
            "/api/v1/attendance-sessions",
            json={
                "cohort_id": cohort["id"],
                "academic_year_id": year["id"],
                "session_date": "2024-11-01",
            },
            headers=hdrs,
        ),
        await client.post(
            "/api/v1/timetables",
            json={"academic_year_id": year["id"], "name": "Late Timetable"},
            headers=hdrs,
        ),
        await client.post(
            "/api/v1/period-definitions",
            json={
                "academic_year_id": year["id"],
                "name": "Period Late",
                "period_type": "LESSON",
                "start_time": "09:00:00",
                "end_time": "10:00:00",
                "sort_order": 2,
            },
            headers=hdrs,
        ),
        await client.post(
            "/api/v1/timetable-slots",
            json={
                "cohort_id": cohort["id"],
                "period_definition_id": period.json()["id"],
                "teacher_id": teacher.json()["id"],
                "subject_id": subject.json()["id"],
                "day_of_week": "MONDAY",
                "effective_from": "2024-09-01",
            },
            headers=hdrs,
        ),
        await client.post(
            "/api/v1/teacher-assignments",
            json={
                "teacher_id": teacher.json()["id"],
                "cohort_id": cohort["id"],
                "subject_id": subject.json()["id"],
                "academic_year_id": year["id"],
                "role": "SUBJECT_TEACHER",
                "start_date": "2024-06-01",
            },
            headers=hdrs,
        ),
    ]
    for resp in attempts:
        assert resp.status_code == 409, resp.text
        assert resp.json()["error"]["code"] == "ACADEMIC_YEAR_CLOSING"

    async with migrator_session.begin():
        after_counts = {
            "terms": await migrator_session.scalar(
                select(func.count()).select_from(AcademicTerm)
            ),
            "cohorts": await migrator_session.scalar(
                select(func.count()).select_from(Cohort)
            ),
            "enrollments": await migrator_session.scalar(
                select(func.count()).select_from(StudentEnrollment)
            ),
            "attendance": await migrator_session.scalar(
                select(func.count()).select_from(AttendanceSession)
            ),
            "timetables": await migrator_session.scalar(
                select(func.count()).select_from(Timetable)
            ),
            "periods": await migrator_session.scalar(
                select(func.count()).select_from(PeriodDefinition)
            ),
            "slots": await migrator_session.scalar(
                select(func.count()).select_from(TimetableSlot)
            ),
            "assignments": await migrator_session.scalar(
                select(func.count()).select_from(TeacherAssignment)
            ),
        }
        assert after_counts == before_counts
        persisted = await migrator_session.get(AcademicYear, year["id"])
        assert persisted.status == "CLOSING"
        assert persisted.is_current is False

    # Explicit closure-resolution updates remain usable while CLOSING.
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


async def test_concurrent_attendance_creation_and_closure_serialize(
    seeded_world, client, migrator_session
):
    u = seeded_world.school_admin_a1
    sid = seeded_world.school_a1_id
    hdrs = school_auth(u.id, sid)
    stack = await _setup_stack(client, seeded_world, "ATT")
    year = stack["year"]

    attendance_resp, close_resp = await asyncio.gather(
        client.post(
            "/api/v1/attendance-sessions",
            json={
                "cohort_id": stack["cohort"]["id"],
                "academic_year_id": year["id"],
                "session_date": "2024-11-01",
            },
            headers=hdrs,
        ),
        client.post(
            f"/api/v1/academic-years/{year['id']}/close",
            json={"version": year["version"]},
            headers=hdrs,
        ),
    )
    assert close_resp.status_code in {200, 409}, close_resp.text
    assert attendance_resp.status_code in {201, 409}, attendance_resp.text

    if close_resp.status_code == 200:
        assert attendance_resp.status_code == 409
        assert attendance_resp.json()["error"]["code"] == "ACADEMIC_YEAR_CLOSING"
        expected_year_status = "CLOSING"
        expected_attendance_count = 0
    else:
        assert close_resp.json()["error"]["code"] == "ACADEMIC_YEAR_CLOSURE_BLOCKED"
        assert attendance_resp.status_code == 201
        expected_year_status = "ACTIVE"
        expected_attendance_count = 1

    async with migrator_session.begin():
        persisted = await migrator_session.get(AcademicYear, year["id"])
        assert persisted.status == expected_year_status
        assert persisted.is_current is (expected_year_status == "ACTIVE")
        count = await migrator_session.scalar(
            select(func.count())
            .select_from(AttendanceSession)
            .where(AttendanceSession.academic_year_id == year["id"])
        )
        assert count == expected_attendance_count
        if expected_attendance_count:
            session = await migrator_session.scalar(
                select(AttendanceSession).where(
                    AttendanceSession.academic_year_id == year["id"]
                )
            )
            assert session.status == "DRAFT"


async def test_concurrent_enrollment_modification_and_closure_serialize(
    seeded_world, client, migrator_session
):
    u = seeded_world.school_admin_a1
    sid = seeded_world.school_a1_id
    hdrs = school_auth(u.id, sid)
    stack = await _setup_stack(client, seeded_world, "ENR")
    year = stack["year"]
    enrollment = stack["enrollment"]

    update_resp, close_resp = await asyncio.gather(
        client.patch(
            f"/api/v1/enrollments/{enrollment['id']}",
            json={"roll_number": "RACE-ROLL", "version": enrollment["version"]},
            headers=hdrs,
        ),
        client.post(
            f"/api/v1/academic-years/{year['id']}/close",
            json={"version": year["version"]},
            headers=hdrs,
        ),
    )
    assert close_resp.status_code == 200, close_resp.text
    assert update_resp.status_code in {200, 409}, update_resp.text
    if update_resp.status_code == 409:
        assert update_resp.json()["error"]["code"] == "ACADEMIC_YEAR_CLOSING"

    async with migrator_session.begin():
        persisted_year = await migrator_session.get(AcademicYear, year["id"])
        assert persisted_year.status == "CLOSING"
        assert persisted_year.is_current is False
        persisted_enrollment = await migrator_session.get(
            StudentEnrollment, enrollment["id"]
        )
        expected_roll = "RACE-ROLL" if update_resp.status_code == 200 else None
        assert persisted_enrollment.roll_number == expected_roll


async def test_concurrent_timetable_publish_and_closure_serialize(
    seeded_world, client, migrator_session
):
    u = seeded_world.school_admin_a1
    sid = seeded_world.school_a1_id
    hdrs = school_auth(u.id, sid)
    stack = await _setup_stack(client, seeded_world, "TT")
    year = stack["year"]
    draft = await client.post(
        "/api/v1/timetables",
        json={"academic_year_id": year["id"], "name": "Draft Timetable"},
        headers=hdrs,
    )
    assert draft.status_code == 201, draft.text
    timetable = draft.json()

    publish_resp, close_resp = await asyncio.gather(
        client.post(
            f"/api/v1/timetables/{timetable['id']}/publish",
            json={"version": timetable["version"]},
            headers=hdrs,
        ),
        client.post(
            f"/api/v1/academic-years/{year['id']}/close",
            json={"version": year["version"]},
            headers=hdrs,
        ),
    )
    assert publish_resp.status_code == 200, publish_resp.text
    assert publish_resp.json()["success"] is True
    assert close_resp.status_code in {200, 409}, close_resp.text
    if close_resp.status_code == 409:
        assert close_resp.json()["error"]["code"] == "ACADEMIC_YEAR_CLOSURE_BLOCKED"

    async with migrator_session.begin():
        persisted_year = await migrator_session.get(AcademicYear, year["id"])
        persisted_tt = await migrator_session.get(Timetable, timetable["id"])
        assert persisted_tt.status == "PUBLISHED"
        if close_resp.status_code == 200:
            assert persisted_year.status == "CLOSING"
            assert persisted_year.is_current is False
        else:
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


async def test_archive_revalidates_new_blocker_introduced_while_closing(
    seeded_world, client, migrator_session
):
    u = seeded_world.school_admin_a1
    sid = seeded_world.school_a1_id
    hdrs = school_auth(u.id, sid)
    stack = await _setup_stack(client, seeded_world, "ARCHREV")
    year = stack["year"]
    closing = await _close_year(client, seeded_world, year)

    # Simulate a blocker introduced out-of-band after the year entered CLOSING.
    async with migrator_session.begin():
        session_row = AttendanceSession(
            school_id=sid,
            organization_id=seeded_world.org_a_id,
            cohort_id=stack["cohort"]["id"],
            academic_year_id=year["id"],
            session_date=date(2024, 11, 3),
            status="DRAFT",
            created_by_id=u.id,
            updated_by_id=u.id,
        )
        migrator_session.add(session_row)
        await migrator_session.flush()
        blocker_id = session_row.id

    archive = await client.post(
        f"/api/v1/academic-years/{year['id']}/archive",
        json={"version": closing["version"]},
        headers=hdrs,
    )
    assert archive.status_code == 409, archive.text
    error = archive.json()["error"]
    assert error["code"] == "ACADEMIC_YEAR_CLOSURE_BLOCKED"
    blocker_codes = {b["code"] for b in error["details"]["blockers"]}
    assert "DRAFT_ATTENDANCE_SESSIONS" in blocker_codes
    assert any(
        blocker_id in b["sample_entity_ids"]
        for b in error["details"]["blockers"]
        if b["code"] == "DRAFT_ATTENDANCE_SESSIONS"
    )

    # Repeated archive attempts must keep failing without changing persisted state.
    repeated = await client.post(
        f"/api/v1/academic-years/{year['id']}/archive",
        json={"version": closing["version"]},
        headers=hdrs,
    )
    assert repeated.status_code == 409
    assert repeated.json()["error"]["code"] == "ACADEMIC_YEAR_CLOSURE_BLOCKED"

    async with migrator_session.begin():
        persisted = await migrator_session.get(AcademicYear, year["id"])
        assert persisted.status == "CLOSING"
        assert persisted.is_current is False
        assert persisted.archived_at is None
        archived_audits = await migrator_session.scalar(
            select(func.count())
            .select_from(AuditLog)
            .where(
                AuditLog.entity_type == "academic_year",
                AuditLog.entity_id == year["id"],
                AuditLog.action == "ACADEMIC_YEAR_ARCHIVED",
            )
        )
        assert archived_audits == 0
        session_row = await migrator_session.get(AttendanceSession, blocker_id)
        assert session_row.status == "DRAFT"
        assert session_row.academic_year_id == year["id"]
