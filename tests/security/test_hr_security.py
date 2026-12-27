"""Security and tenant isolation tests for HR Management."""
from __future__ import annotations

from sqlalchemy import select, update

from app.modules.hr.employees.models import Employee
from app.modules.iam.models import Membership
from app.modules.platform_.models import AuditLog
from tests.hr_helpers import build_hr_world, create_employee, create_person, school_auth


async def test_cross_school_hr_records_are_invisible(seeded_world, client):
    world = await build_hr_world(client, seeded_world, None)
    employee = world["employee"]
    other = school_auth(seeded_world.school_admin_b1.id, seeded_world.school_b1_id)

    for method, path, body in [
        ("GET", f"/api/v1/employees/{employee['id']}", None),
        (
            "PATCH",
            f"/api/v1/employees/{employee['id']}",
            {"notes": "hacked", "version": employee["version"]},
        ),
        (
            "POST",
            f"/api/v1/employees/{employee['id']}/archive",
            {"version": employee["version"]},
        ),
        (
            "GET",
            f"/api/v1/departments/{world['department']['id']}",
            None,
        ),
        (
            "GET",
            f"/api/v1/leave-applications?employee_id={employee['id']}",
            None,
        ),
    ]:
        resp = await client.request(method, path, json=body, headers=other)
        assert resp.status_code in (200, 404), f"{method} {path}: {resp.status_code} {resp.text}"
        if resp.status_code == 200:
            # A list endpoint may succeed, but must never return school A rows.
            text = resp.text
            assert employee["id"] not in text
            assert world["department"]["id"] not in text
        else:
            assert resp.json()["error"]["code"] in (
                "EMPLOYEE_NOT_FOUND",
                "DEPARTMENT_NOT_FOUND",
                "LEAVE_APPLICATION_NOT_FOUND",
            )


async def test_forged_school_header_and_cross_org_denied(seeded_world, client):
    world = await build_hr_world(client, seeded_world, None)
    forged = {
        "Authorization": school_auth(
            seeded_world.school_admin_b1.id, world["school_id"]
        )["Authorization"],
        "X-School-ID": world["school_id"],
    }
    resp = await client.get("/api/v1/employees", headers=forged)
    assert resp.status_code == 403
    assert resp.json()["error"]["code"] == "TENANT_CONTEXT"

    # School B admin creating an employee from org A's person gets 404.
    other = school_auth(seeded_world.school_admin_b1.id, seeded_world.school_b1_id)
    resp = await client.post(
        "/api/v1/employees",
        json={
            "person_id": world["person"]["id"],
            "employee_code": "CROSS-1",
            "joining_date": "2026-01-01",
        },
        headers=other,
    )
    assert resp.status_code == 404


async def test_revoked_membership_blocks_hr_access(seeded_world, client, migrator_session):
    world = await build_hr_world(client, seeded_world, None)
    teacher = school_auth(seeded_world.teacher_a1.id, world["school_id"])
    ok = await client.get("/api/v1/employees", headers=teacher)
    assert ok.status_code == 200

    async with migrator_session.begin():
        await migrator_session.execute(
            update(Membership)
            .where(
                Membership.user_id == seeded_world.teacher_a1.id,
                Membership.school_id == world["school_id"],
            )
            .values(status="ENDED")
        )
    denied = await client.get("/api/v1/employees", headers=teacher)
    assert denied.status_code in (401, 403)


async def test_teacher_cannot_mutate_or_read_sensitive_employee_data(
    seeded_world, client, migrator_session
):
    world = await build_hr_world(client, seeded_world, None)
    hdrs = world["headers"]
    employee = world["employee"]

    # Set sensitive emergency contact as admin.
    upd = await client.patch(
        f"/api/v1/employees/{employee['id']}",
        json={
            "emergency_contact_name": "Secret Contact",
            "emergency_contact_phone": "9999999999",
            "notes": "Confidential HR note",
            "version": employee["version"],
        },
        headers=hdrs,
    )
    assert upd.status_code == 200, upd.text

    teacher = school_auth(seeded_world.teacher_a1.id, world["school_id"])
    # Directory detail is readable but sensitive fields are withheld.
    detail = await client.get(f"/api/v1/employees/{employee['id']}", headers=teacher)
    assert detail.status_code == 200
    body = detail.json()
    assert body["sensitive_included"] is False
    assert body["emergency_contact_name"] is None
    assert body["emergency_contact_phone"] is None
    assert body["notes"] is None

    # Admin detail includes sensitive fields and creates an audit record.
    admin_detail = await client.get(
        f"/api/v1/employees/{employee['id']}", headers=hdrs
    )
    assert admin_detail.status_code == 200
    assert admin_detail.json()["sensitive_included"] is True
    assert admin_detail.json()["emergency_contact_name"] == "Secret Contact"
    actions = (
        await migrator_session.scalars(
            select(AuditLog.action).where(
                AuditLog.entity_id == employee["id"],
                AuditLog.action == "EMPLOYEE_SENSITIVE_ACCESSED",
            )
        )
    ).all()
    assert actions

    # Teacher cannot create, update, archive or manage assignments.
    person = await create_person(client, hdrs, "Nope", "Person")
    create = await client.post(
        "/api/v1/employees",
        json={
            "person_id": person["id"],
            "employee_code": "DENIED-1",
            "joining_date": "2026-01-01",
        },
        headers=teacher,
    )
    assert create.status_code == 403
    patch = await client.patch(
        f"/api/v1/employees/{employee['id']}",
        json={"notes": "edit", "version": upd.json()["version"]},
        headers=teacher,
    )
    assert patch.status_code == 403
    archive = await client.post(
        f"/api/v1/employees/{employee['id']}/archive",
        json={"version": upd.json()["version"]},
        headers=teacher,
    )
    assert archive.status_code == 403
    assign = await client.post(
        "/api/v1/employee-assignments",
        json={
            "employee_id": employee["id"],
            "department_id": world["department"]["id"],
            "start_date": "2026-01-01",
        },
        headers=teacher,
    )
    assert assign.status_code == 403

    # Teacher cannot manage staff attendance.
    att = await client.post(
        "/api/v1/staff-attendance",
        json={
            "employee_id": employee["id"],
            "attendance_date": "2027-01-04",
            "status": "PRESENT",
        },
        headers=teacher,
    )
    assert att.status_code == 403


async def test_platform_admin_gets_only_aggregates(seeded_world, client, migrator_session):
    world = await build_hr_world(client, seeded_world, migrator_session)
    platform = school_auth(
        seeded_world.platform_admin.id, world["school_id"]
    )
    # Platform admin cannot call school-level HR APIs even with a school header.
    direct = await client.get(
        f"/api/v1/employees/{world['employee']['id']}", headers=platform
    )
    assert direct.status_code == 403
    assert direct.json()["error"]["code"] == "PLATFORM_HR_AGGREGATE_ONLY"
    listing = await client.get("/api/v1/employees", headers=platform)
    assert listing.status_code == 403
    assert listing.json()["error"]["code"] == "PLATFORM_HR_AGGREGATE_ONLY"

    # Aggregated summary is available and contains no personal fields.
    summary = await client.get(
        f"/api/v1/platform/hr/schools/{world['school_id']}/summary",
        headers=platform,
    )
    assert summary.status_code == 200, summary.text
    body = summary.json()
    assert body["employees_total"] == 1
    assert body["employees_by_status"]["ACTIVE"] == 1
    assert "Asha" not in summary.text
    assert "9999999999" not in summary.text
    assert "employee_code" not in body

    # Without an explicit school selection, platform overview fails closed.
    no_school = {"Authorization": platform["Authorization"]}
    overview = await client.get("/api/v1/platform/hr/overview", headers=no_school)
    assert overview.status_code == 404

    # Platform admin cannot download employee documents either.
    upload = await client.post(
        "/api/v1/documents/upload-url",
        json={
            "entity_type": "EMPLOYEE",
            "entity_id": world["employee"]["id"],
            "document_type": "CONTRACT",
            "original_filename": "x.pdf",
            "mime_type": "application/pdf",
            "file_size": 100,
        },
        headers=world["headers"],
    )
    assert upload.status_code == 201
    dl = await client.get(
        f"/api/v1/documents/{upload.json()['id']}/download-url", headers=platform
    )
    assert dl.status_code == 403


async def test_employee_cross_school_assignment_and_rls(seeded_world, client):
    world = await build_hr_world(client, seeded_world, None)
    other = school_auth(seeded_world.school_admin_b1.id, seeded_world.school_b1_id)
    person_b = await create_person(client, other, "Bee", "Person")
    emp_b = await create_employee(client, other, person_b["id"], code="B-EMP")

    # School A cannot reference school B's employee in assignments.
    resp = await client.post(
        "/api/v1/employee-assignments",
        json={
            "employee_id": emp_b["id"],
            "department_id": world["department"]["id"],
            "start_date": "2026-01-01",
        },
        headers=world["headers"],
    )
    assert resp.status_code == 404
    assert resp.json()["error"]["code"] == "EMPLOYEE_NOT_FOUND"

    # Direct DB check: only one employee row remains visible to school A.
    from app.db.rls import set_tenant_context
    from app.db.session import async_session_factory

    async with async_session_factory() as session, session.begin():
        await set_tenant_context(
            session,
            school_id=world["school_id"],
            organization_id=world["org_id"],
        )
        ids = set((await session.scalars(select(Employee.id))).all())
    assert world["employee"]["id"] in ids
    assert emp_b["id"] not in ids
