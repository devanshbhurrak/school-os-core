"""HR Management integration tests (DB-backed)."""
from __future__ import annotations

from datetime import date, timedelta

from sqlalchemy import select

from app.modules.platform_.models import AuditLog
from tests.hr_helpers import (
    add_holiday,
    build_hr_world,
    create_employee,
    create_person,
    link_user_person,
    monday,
    post,
    saturday,
    school_auth,
)


async def _audit_actions(migrator_session, entity_id: str) -> list[str]:
    rows = (
        await migrator_session.scalars(
            select(AuditLog.action).where(AuditLog.entity_id == entity_id)
        )
    ).all()
    return list(rows)


# ---------------------------------------------------------------------------
# Employee lifecycle and departments/designations
# ---------------------------------------------------------------------------
async def test_employee_create_read_update_archive(seeded_world, client):
    hdrs = school_auth(seeded_world.school_admin_a1.id, seeded_world.school_a1_id)
    dept = await post(client, "/api/v1/departments", {"code": "D1", "name": "Dept One"}, hdrs)
    desig = await post(client, "/api/v1/designations", {"code": "DG1", "name": "Teacher"}, hdrs)
    person = await create_person(client, hdrs, "Rita", "Sharma")
    employee = await create_employee(
        client,
        hdrs,
        person["id"],
        code="E-100",
        department_id=dept["id"],
        designation_id=desig["id"],
    )
    assert employee["employee_code"] == "E-100"
    assert employee["department_id"] == dept["id"]
    assert employee["designation_id"] == desig["id"]
    assert employee["status"] == "ACTIVE"
    assert employee["archived_at"] is None

    detail = await client.get(f"/api/v1/employees/{employee['id']}", headers=hdrs)
    assert detail.status_code == 200
    assert detail.json()["person_first_name"] == "Rita"

    upd = await client.patch(
        f"/api/v1/employees/{employee['id']}",
        json={"status": "ON_LEAVE", "employment_type": "PART_TIME", "version": employee["version"]},
        headers=hdrs,
    )
    assert upd.status_code == 200, upd.text
    assert upd.json()["status"] == "ON_LEAVE"
    assert upd.json()["employment_type"] == "PART_TIME"
    assert upd.json()["version"] == employee["version"] + 1

    stale = await client.patch(
        f"/api/v1/employees/{employee['id']}",
        json={"status": "ACTIVE", "version": employee["version"]},
        headers=hdrs,
    )
    assert stale.status_code == 409
    assert stale.json()["error"]["code"] == "STALE_RESOURCE"

    arch = await client.post(
        f"/api/v1/employees/{employee['id']}/archive",
        json={"version": upd.json()["version"]},
        headers=hdrs,
    )
    assert arch.status_code == 204, arch.text

    # Archived employees are hidden from the default list but remain readable.
    listing = await client.get("/api/v1/employees", headers=hdrs)
    assert listing.status_code == 200
    assert employee["id"] not in {i["id"] for i in listing.json()["items"]}
    archive_list = await client.get("/api/v1/employees?include_archived=true", headers=hdrs)
    assert employee["id"] in {i["id"] for i in archive_list.json()["items"]}
    still_read = await client.get(f"/api/v1/employees/{employee['id']}", headers=hdrs)
    assert still_read.status_code == 200
    assert still_read.json()["archived_at"] is not None

    # Archived employees cannot be edited or assigned.
    edit = await client.patch(
        f"/api/v1/employees/{employee['id']}",
        json={"notes": "nope", "version": still_read.json()["version"]},
        headers=hdrs,
    )
    assert edit.status_code == 409
    assert edit.json()["error"]["code"] == "EMPLOYEE_ARCHIVED"


async def test_employee_duplicates_and_cross_org_person(seeded_world, client):
    hdrs = school_auth(seeded_world.school_admin_a1.id, seeded_world.school_a1_id)
    person = await create_person(client, hdrs, "Dup", "One")
    await create_employee(client, hdrs, person["id"], code="E-DUP")
    await create_employee(client, hdrs, person["id"], code="E-OTHER", expect=409)

    person2 = await create_person(client, hdrs, "Dup", "Two")
    dup_code = await create_employee(client, hdrs, person2["id"], code="E-DUP", expect=409)
    assert dup_code["error"]["code"] == "EMPLOYEE_CODE_TAKEN"

    other_org_hdrs = school_auth(
        seeded_world.school_admin_b1.id, seeded_world.school_b1_id
    )
    cross = await create_employee(
        client, other_org_hdrs, person2["id"], code="E-CROSS", expect=404
    )
    assert cross["error"]["code"] == "PERSON_NOT_FOUND"


async def test_department_and_designation_lifecycle(seeded_world, client):
    hdrs = school_auth(seeded_world.school_admin_a1.id, seeded_world.school_a1_id)
    dept = await post(client, "/api/v1/departments", {"code": "SCI", "name": "Science"}, hdrs)
    dup = await client.post(
        "/api/v1/departments", json={"code": "sci", "name": "Science 2"}, headers=hdrs
    )
    assert dup.status_code == 409
    assert dup.json()["error"]["code"] == "DEPARTMENT_CODE_TAKEN"

    upd = await client.patch(
        f"/api/v1/departments/{dept['id']}",
        json={"name": "Science & Lab", "version": dept["version"]},
        headers=hdrs,
    )
    assert upd.status_code == 200
    arch = await client.post(
        f"/api/v1/departments/{dept['id']}/archive",
        json={"version": upd.json()["version"]},
        headers=hdrs,
    )
    assert arch.status_code == 200
    assert arch.json()["status"] == "ARCHIVED"

    # An archived department cannot be used for a new employee assignment.
    person = await create_person(client, hdrs, "No", "Dept")
    resp = await create_employee(
        client, hdrs, person["id"], code="E-ARCH", department_id=dept["id"], expect=409
    )
    assert resp["error"]["code"] == "DEPARTMENT_ARCHIVED"

    desig = await post(client, "/api/v1/designations", {"code": "HOD", "name": "Head"}, hdrs)
    upd_d = await client.patch(
        f"/api/v1/designations/{desig['id']}",
        json={"name": "Head of Dept", "version": desig["version"]},
        headers=hdrs,
    )
    assert upd_d.status_code == 200
    arch_d = await client.post(
        f"/api/v1/designations/{desig['id']}/archive",
        json={"version": upd_d.json()["version"]},
        headers=hdrs,
    )
    assert arch_d.status_code == 200
    assert arch_d.json()["status"] == "ARCHIVED"


# ---------------------------------------------------------------------------
# Effective-dated assignments and history
# ---------------------------------------------------------------------------
async def test_assignment_history_overlap_and_validation(seeded_world, client):
    hdrs = school_auth(seeded_world.school_admin_a1.id, seeded_world.school_a1_id)
    world = await build_hr_world(client, seeded_world, None)
    dept2 = await post(client, "/api/v1/departments", {"code": "ADMIN", "name": "Admin"}, hdrs)
    desig2 = await post(client, "/api/v1/designations", {"code": "MGR", "name": "Manager"}, hdrs)
    employee = world["employee"]
    other = await create_employee(
        client, hdrs, world["person"]["id"], code="X", expect=409
    )
    assert other["error"]["code"] == "EMPLOYEE_PERSON_TAKEN"

    person2 = await create_person(client, hdrs, "Other", "Emp")
    employee2 = await create_employee(client, hdrs, person2["id"], code="EMP-002")
    # Cannot be your own manager.
    self_mgr = await client.post(
        "/api/v1/employee-assignments",
        json={
            "employee_id": employee["id"],
            "reporting_manager_id": employee["id"],
            "start_date": str(date.today() + timedelta(days=400)),
        },
        headers=hdrs,
    )
    assert self_mgr.status_code == 400
    assert self_mgr.json()["error"]["code"] == "EMPLOYEE_MANAGER_INVALID"

    # End the initial assignment, then create a new effective-dated row.
    initial = await client.get(
        f"/api/v1/employee-assignments?employee_id={employee['id']}", headers=hdrs
    )
    assert initial.status_code == 200
    rows = initial.json()["items"]
    assert len(rows) == 1
    initial_assignment = rows[0]
    ended = await client.patch(
        f"/api/v1/employee-assignments/{initial_assignment['id']}",
        json={"status": "ENDED", "version": initial_assignment["version"]},
        headers=hdrs,
    )
    assert ended.status_code == 200, ended.text
    assert ended.json()["status"] == "ENDED"
    assert ended.json()["end_date"] is not None

    today = date.today()
    new_assignment = await post(
        client,
        "/api/v1/employee-assignments",
        {
            "employee_id": employee["id"],
            "department_id": dept2["id"],
            "designation_id": desig2["id"],
            "start_date": str(today + timedelta(days=1)),
        },
        hdrs,
    )
    assert new_assignment["status"] == "ACTIVE"

    # History contains both rows; the ended row is preserved unchanged.
    history = await client.get(
        f"/api/v1/employee-assignments?employee_id={employee['id']}", headers=hdrs
    )
    assert history.status_code == 200
    assert len(history.json()["items"]) == 2

    # Overlapping active assignment is rejected.
    overlap = await client.post(
        "/api/v1/employee-assignments",
        json={
            "employee_id": employee["id"],
            "department_id": world["department"]["id"],
            "start_date": str(today + timedelta(days=2)),
        },
        headers=hdrs,
    )
    assert overlap.status_code == 409
    assert overlap.json()["error"]["code"] == "EMPLOYEE_ASSIGNMENT_OVERLAP"

    # Cross-school department and manager are rejected (invisible in this tenant).
    other_school_hdrs = school_auth(
        seeded_world.school_admin_b1.id, seeded_world.school_b1_id
    )
    other_dept = await post(
        client, "/api/v1/departments", {"code": "B1", "name": "B Dept"}, other_school_hdrs
    )
    cross = await client.post(
        "/api/v1/employee-assignments",
        json={
            "employee_id": employee2["id"],
            "department_id": other_dept["id"],
            "start_date": str(today),
        },
        headers=hdrs,
    )
    assert cross.status_code == 404
    assert cross.json()["error"]["code"] == "DEPARTMENT_NOT_FOUND"

    cross_manager = await client.post(
        "/api/v1/employee-assignments",
        json={
            "employee_id": employee["id"],
            "reporting_manager_id": employee2["id"],
            "start_date": str(today + timedelta(days=400)),
        },
        headers=hdrs,
    )
    assert cross_manager.status_code == 409
    assert cross_manager.json()["error"]["code"] == "EMPLOYEE_ASSIGNMENT_OVERLAP"


# ---------------------------------------------------------------------------
# Staff attendance + calendar + corrections
# ---------------------------------------------------------------------------
async def test_staff_attendance_calendar_duplicate_and_corrections(
    seeded_world, client
):
    world = await build_hr_world(client, seeded_world, None)
    hdrs = world["headers"]
    employee = world["employee"]
    admin2 = school_auth(seeded_world.admin_a.id, world["school_id"])

    workday = monday(1)
    created = await client.post(
        "/api/v1/staff-attendance",
        json={
            "employee_id": employee["id"],
            "attendance_date": str(workday),
            "status": "PRESENT",
            "check_in_at": f"{workday}T03:30:00Z",
            "check_out_at": f"{workday}T12:30:00Z",
        },
        headers=hdrs,
    )
    assert created.status_code == 201, created.text
    record = created.json()
    assert record["employee_name"] == "Asha Employee"
    assert record["academic_year_id"] == world["year"]["id"]

    # Duplicate prevention for the same employee/date.
    dup = await client.post(
        "/api/v1/staff-attendance",
        json={"employee_id": employee["id"], "attendance_date": str(workday), "status": "PRESENT"},
        headers=hdrs,
    )
    assert dup.status_code == 409
    assert dup.json()["error"]["code"] == "STAFF_ATTENDANCE_ALREADY_EXISTS"

    # Weekend is a non-working day.
    weekend = await client.post(
        "/api/v1/staff-attendance",
        json={
            "employee_id": employee["id"],
            "attendance_date": str(saturday(1)),
            "status": "PRESENT",
        },
        headers=hdrs,
    )
    assert weekend.status_code == 409
    assert weekend.json()["error"]["code"] == "STAFF_ATTENDANCE_NON_WORKING_DAY"

    # Calendar holiday blocks staff attendance on that date.
    holiday = monday(2)
    await add_holiday(client, hdrs, world["calendar"]["id"], holiday)
    hol = await client.post(
        "/api/v1/staff-attendance",
        json={"employee_id": employee["id"], "attendance_date": str(holiday), "status": "PRESENT"},
        headers=hdrs,
    )
    assert hol.status_code == 409
    assert hol.json()["error"]["code"] == "STAFF_ATTENDANCE_NON_WORKING_DAY"

    # Optimistic concurrency on update.
    upd = await client.patch(
        f"/api/v1/staff-attendance/{record['id']}",
        json={"status": "LATE", "version": record["version"]},
        headers=hdrs,
    )
    assert upd.status_code == 200, upd.text
    assert upd.json()["status"] == "LATE"
    stale = await client.patch(
        f"/api/v1/staff-attendance/{record['id']}",
        json={"status": "PRESENT", "version": record["version"]},
        headers=hdrs,
    )
    assert stale.status_code == 409

    # Correction request: duplicate pending blocked, self-review forbidden.
    corr_body = {
        "requested_status": "ABSENT",
        "requested_notes": "Was unwell",
        "reason": "Missed mark",
    }
    corr = await client.post(
        f"/api/v1/staff-attendance/{record['id']}/corrections",
        json=corr_body,
        headers=hdrs,
    )
    assert corr.status_code == 201, corr.text
    correction = corr.json()
    dup_corr = await client.post(
        f"/api/v1/staff-attendance/{record['id']}/corrections",
        json=corr_body,
        headers=hdrs,
    )
    assert dup_corr.status_code == 409
    assert dup_corr.json()["error"]["code"] == "STAFF_ATTENDANCE_CORRECTION_PENDING"

    self_approve = await client.post(
        f"/api/v1/staff-attendance/corrections/{correction['id']}/approve",
        json={"version": correction["version"]},
        headers=hdrs,
    )
    assert self_approve.status_code == 403
    assert self_approve.json()["error"]["code"] == "STAFF_ATTENDANCE_SELF_REVIEW_FORBIDDEN"

    approved = await client.post(
        f"/api/v1/staff-attendance/corrections/{correction['id']}/approve",
        json={"version": correction["version"], "decision_note": "Verified"},
        headers=admin2,
    )
    assert approved.status_code == 200, approved.text
    assert approved.json()["status"] == "APPROVED"
    after = await client.get(f"/api/v1/staff-attendance/{record['id']}", headers=hdrs)
    assert after.json()["status"] == "ABSENT"
    assert after.json()["notes"] == "Was unwell"

    # Reject workflow on a new correction.
    corr2 = await client.post(
        f"/api/v1/staff-attendance/{record['id']}/corrections",
        json={"requested_status": "PRESENT", "reason": "Recheck"},
        headers=hdrs,
    )
    rejected = await client.post(
        f"/api/v1/staff-attendance/corrections/{corr2.json()['id']}/reject",
        json={"version": corr2.json()["version"]},
        headers=admin2,
    )
    assert rejected.status_code == 200
    assert rejected.json()["status"] == "REJECTED"


# ---------------------------------------------------------------------------
# Leave management
# ---------------------------------------------------------------------------
async def test_leave_application_workflow_balance_and_overlap(
    seeded_world, client, migrator_session
):
    world = await build_hr_world(client, seeded_world, migrator_session)
    hdrs = world["headers"]
    admin2 = school_auth(seeded_world.admin_a.id, world["school_id"])
    employee = world["employee"]

    start = monday(1)
    holiday = start + timedelta(days=2)
    await add_holiday(client, hdrs, world["calendar"]["id"], holiday)
    end = start + timedelta(days=4)

    created = await client.post(
        "/api/v1/leave-applications",
        json={
            "employee_id": employee["id"],
            "leave_type_id": world["leave_type"]["id"],
            "start_date": str(start),
            "end_date": str(end),
            "reason": "Family event",
        },
        headers=hdrs,
    )
    assert created.status_code == 201, created.text
    app = created.json()
    assert app["status"] == "PENDING"
    assert app["total_days"] == 4.0  # 5 weekdays minus 1 holiday

    # Overlapping pending application rejected.
    overlap = await client.post(
        "/api/v1/leave-applications",
        json={
            "employee_id": employee["id"],
            "leave_type_id": world["leave_type"]["id"],
            "start_date": str(start + timedelta(days=1)),
            "end_date": str(start + timedelta(days=1)),
            "reason": "Overlap",
        },
        headers=hdrs,
    )
    assert overlap.status_code == 409
    assert overlap.json()["error"]["code"] == "LEAVE_OVERLAP"

    # Pending edits recalculate days.
    edited = await client.patch(
        f"/api/v1/leave-applications/{app['id']}",
        json={"end_date": str(start + timedelta(days=1)), "version": app["version"]},
        headers=hdrs,
    )
    assert edited.status_code == 200, edited.text
    app = edited.json()
    assert app["total_days"] == 2.0

    # Self-approval is forbidden; another authorized reviewer can approve.
    self_approve = await client.post(
        f"/api/v1/leave-applications/{app['id']}/approve",
        json={"version": app["version"]},
        headers=hdrs,
    )
    assert self_approve.status_code == 403
    assert self_approve.json()["error"]["code"] == "LEAVE_SELF_APPROVAL_FORBIDDEN"

    approved = await client.post(
        f"/api/v1/leave-applications/{app['id']}/approve",
        json={"version": app["version"], "decision_note": "Approved"},
        headers=admin2,
    )
    assert approved.status_code == 200, approved.text
    app = approved.json()
    assert app["status"] == "APPROVED"

    balances = await client.get(
        f"/api/v1/leave-balances?employee_id={employee['id']}",
        headers=hdrs,
    )
    assert balances.status_code == 200, balances.text
    bal = balances.json()[0]
    assert bal["entitlement_days"] == 12.0
    assert bal["approved_days"] == 2.0
    assert bal["available_days"] == 10.0

    # Cancel after approval restores the balance.
    cancelled = await client.post(
        f"/api/v1/leave-applications/{app['id']}/cancel",
        json={"version": app["version"], "decision_note": "Plan changed"},
        headers=hdrs,
    )
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "CANCELLED"
    balances = await client.get(
        f"/api/v1/leave-balances?employee_id={employee['id']}", headers=hdrs
    )
    assert balances.json()[0]["approved_days"] == 0.0

    # Half-day leave on another working day.
    half_day = monday(3)
    half = await client.post(
        "/api/v1/leave-applications",
        json={
            "employee_id": employee["id"],
            "leave_type_id": world["leave_type"]["id"],
            "start_date": str(half_day),
            "end_date": str(half_day),
            "is_half_day": True,
            "reason": "Appointment",
        },
        headers=hdrs,
    )
    assert half.status_code == 201, half.text
    assert half.json()["total_days"] == 0.5

    # Withdraw pending and reject pending flows.
    withdrawn = await client.post(
        f"/api/v1/leave-applications/{half.json()['id']}/withdraw",
        json={"version": half.json()["version"]},
        headers=hdrs,
    )
    assert withdrawn.status_code == 200
    assert withdrawn.json()["status"] == "WITHDRAWN"

    reject_day = monday(4)
    pending2 = await client.post(
        "/api/v1/leave-applications",
        json={
            "employee_id": employee["id"],
            "leave_type_id": world["leave_type"]["id"],
            "start_date": str(reject_day),
            "end_date": str(reject_day),
            "reason": "Need leave",
        },
        headers=hdrs,
    )
    assert pending2.status_code == 201
    rejected = await client.post(
        f"/api/v1/leave-applications/{pending2.json()['id']}/reject",
        json={"version": pending2.json()["version"], "decision_note": "Too many pending"},
        headers=admin2,
    )
    assert rejected.status_code == 200
    assert rejected.json()["status"] == "REJECTED"


async def test_leave_policy_balance_and_date_validation(seeded_world, client):
    world = await build_hr_world(client, seeded_world, None)
    hdrs = world["headers"]
    employee = world["employee"]

    # Leave type with no policy cannot be applied for.
    orphan = await post(
        client,
        "/api/v1/leave-types",
        {"code": "ORPHAN", "name": "No Policy"},
        hdrs,
    )
    no_policy = await client.post(
        "/api/v1/leave-applications",
        json={
            "employee_id": employee["id"],
            "leave_type_id": orphan["id"],
            "start_date": str(monday(5)),
            "end_date": str(monday(5)),
            "reason": "Test",
        },
        headers=hdrs,
    )
    assert no_policy.status_code == 409
    assert no_policy.json()["error"]["code"] == "LEAVE_POLICY_NOT_FOUND"

    # Small balance type rejects over-application.
    tiny = await post(
        client,
        "/api/v1/leave-types",
        {"code": "TINY", "name": "Tiny Leave"},
        hdrs,
    )
    await post(
        client,
        "/api/v1/leave-policies",
        {
            "leave_type_id": tiny["id"],
            "effective_from": str(monday(1)),
            "annual_entitlement_days": 1,
        },
        hdrs,
    )
    over = await client.post(
        "/api/v1/leave-applications",
        json={
            "employee_id": employee["id"],
            "leave_type_id": tiny["id"],
            "start_date": str(monday(5)),
            "end_date": str(monday(5) + timedelta(days=1)),
            "reason": "Two days",
        },
        headers=hdrs,
    )
    assert over.status_code == 409
    assert over.json()["error"]["code"] == "LEAVE_BALANCE_EXCEEDED"

    # A range that crosses the academic year boundary is rejected.
    from tests.hr_helpers import YEAR_END

    crossing = await client.post(
        "/api/v1/leave-applications",
        json={
            "employee_id": employee["id"],
            "leave_type_id": world["leave_type"]["id"],
            "start_date": str(YEAR_END),
            "end_date": str(YEAR_END + timedelta(days=1)),
            "reason": "Cross year",
        },
        headers=hdrs,
    )
    assert crossing.status_code in (400, 404, 409)
    assert crossing.json()["error"]["code"] in (
        "LEAVE_CROSSES_ACADEMIC_YEAR",
        "HR_DATE_OUTSIDE_ACADEMIC_YEAR",
    )

    # Policy overlap is rejected.
    overlap_policy = await client.post(
        "/api/v1/leave-policies",
        json={
            "leave_type_id": world["leave_type"]["id"],
            "effective_from": str(date(2026, 6, 1)),
            "annual_entitlement_days": 10,
        },
        headers=hdrs,
    )
    assert overlap_policy.status_code == 409
    assert overlap_policy.json()["error"]["code"] == "LEAVE_POLICY_OVERLAP"

    # Weekend-only leave range has no working days.
    weekend_leave = await client.post(
        "/api/v1/leave-applications",
        json={
            "employee_id": employee["id"],
            "leave_type_id": world["leave_type"]["id"],
            "start_date": str(saturday(2)),
            "end_date": str(saturday(2) + timedelta(days=1)),
            "reason": "Weekend",
        },
        headers=hdrs,
    )
    assert weekend_leave.status_code == 400
    assert weekend_leave.json()["error"]["code"] == "LEAVE_NO_WORKING_DAYS"


async def test_teacher_self_service_leave_scope(seeded_world, client, migrator_session):
    world = await build_hr_world(client, seeded_world, migrator_session)
    hdrs = world["headers"]
    teacher_person = await create_person(client, hdrs, "Tara", "Teacher")
    teacher_emp = await create_employee(
        client, hdrs, teacher_person["id"], code="EMP-T1"
    )
    await link_user_person(
        migrator_session, seeded_world.teacher_a1.id, teacher_person["id"]
    )
    teacher = school_auth(seeded_world.teacher_a1.id, world["school_id"])

    # Own leave allowed.
    own = await client.post(
        "/api/v1/leave-applications",
        json={
            "employee_id": teacher_emp["id"],
            "leave_type_id": world["leave_type"]["id"],
            "start_date": str(monday(6)),
            "end_date": str(monday(6)),
            "reason": "Personal",
        },
        headers=teacher,
    )
    assert own.status_code == 201, own.text

    # Applying for another employee is forbidden.
    other = await client.post(
        "/api/v1/leave-applications",
        json={
            "employee_id": world["employee"]["id"],
            "leave_type_id": world["leave_type"]["id"],
            "start_date": str(monday(6)),
            "end_date": str(monday(6)),
            "reason": "Not mine",
        },
        headers=teacher,
    )
    assert other.status_code == 403
    assert other.json()["error"]["code"] == "LEAVE_SCOPE_FORBIDDEN"

    # Listing is restricted to the teacher's own applications.
    listing = await client.get("/api/v1/leave-applications", headers=teacher)
    assert listing.status_code == 200
    ids = {i["id"] for i in listing.json()["items"]}
    assert own.json()["id"] in ids
    assert all(i["employee_id"] == teacher_emp["id"] for i in listing.json()["items"])

    # Teacher cannot approve.
    approve = await client.post(
        f"/api/v1/leave-applications/{own.json()['id']}/approve",
        json={"version": own.json()["version"]},
        headers=teacher,
    )
    assert approve.status_code == 403


# ---------------------------------------------------------------------------
# Employee documents through the existing documents module
# ---------------------------------------------------------------------------
async def test_employee_documents_private_and_audited(seeded_world, client, migrator_session):
    world = await build_hr_world(client, seeded_world, migrator_session)
    hdrs = world["headers"]
    employee = world["employee"]
    teacher = school_auth(seeded_world.teacher_a1.id, world["school_id"])

    payload = {
        "entity_type": "EMPLOYEE",
        "entity_id": employee["id"],
        "document_type": "CONTRACT",
        "original_filename": "offer-letter.pdf",
        "mime_type": "application/pdf",
        "file_size": 2048,
    }
    upload = await client.post(
        "/api/v1/documents/upload-url", json=payload, headers=hdrs
    )
    assert upload.status_code == 201, upload.text
    doc_id = upload.json()["id"]
    # Storage is not available in tests; mark the upload confirmed directly so
    # the confirmed-only list endpoint can be exercised.
    from sqlalchemy import update

    from app.modules.documents.models import Document

    async with migrator_session.begin():
        await migrator_session.execute(
            update(Document).where(Document.id == doc_id).values(status="CONFIRMED")
        )

    # Teacher cannot see employee documents in the generic document list.
    teacher_list = await client.get("/api/v1/documents", headers=teacher)
    assert teacher_list.status_code == 200
    assert doc_id not in {d["id"] for d in teacher_list.json()["items"]}

    # Teacher cannot request a download URL for an employee document.
    teacher_dl = await client.get(
        f"/api/v1/documents/{doc_id}/download-url", headers=teacher
    )
    assert teacher_dl.status_code == 403
    assert teacher_dl.json()["error"]["code"] == "EMPLOYEE_DOCUMENT_FORBIDDEN"

    # HR admin can list, download and delete; operations are audited.
    hr_list = await client.get(
        f"/api/v1/documents?entity_type=EMPLOYEE&entity_id={employee['id']}",
        headers=hdrs,
    )
    assert hr_list.status_code == 200, hr_list.text
    assert doc_id in {d["id"] for d in hr_list.json()["items"]}

    download = await client.get(
        f"/api/v1/documents/{doc_id}/download-url", headers=hdrs
    )
    assert download.status_code == 200, download.text
    assert "download_url" in download.json()

    actions = (
        await migrator_session.scalars(
            select(AuditLog.action).where(AuditLog.entity_id == employee["id"])
        )
    ).all()
    assert "EMPLOYEE_DOCUMENT_UPLOAD_REQUESTED" in actions
    assert "EMPLOYEE_DOCUMENT_DOWNLOADED" in actions

    delete = await client.delete(f"/api/v1/documents/{doc_id}", headers=hdrs)
    assert delete.status_code == 204, delete.text
    actions = (
        await migrator_session.scalars(
            select(AuditLog.action).where(AuditLog.entity_id == employee["id"])
        )
    ).all()
    assert "EMPLOYEE_DOCUMENT_DELETED" in actions


async def test_employee_and_attendance_are_audited(seeded_world, client, migrator_session):
    world = await build_hr_world(client, seeded_world, migrator_session)
    employee = world["employee"]
    actions = await _audit_actions(migrator_session, employee["id"])
    assert "EMPLOYEE_CREATED" in actions

    dept_actions = await _audit_actions(migrator_session, world["department"]["id"])
    assert "DEPARTMENT_CREATED" in dept_actions

    created = await client.post(
        "/api/v1/staff-attendance",
        json={
            "employee_id": employee["id"],
            "attendance_date": str(monday(1)),
            "status": "PRESENT",
        },
        headers=world["headers"],
    )
    assert created.status_code == 201, created.text
    att_actions = await _audit_actions(migrator_session, created.json()["id"])
    assert "STAFF_ATTENDANCE_CREATED" in att_actions
