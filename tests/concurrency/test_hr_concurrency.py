"""Concurrency tests for HR assignments, attendance and leave."""
from __future__ import annotations

import asyncio
from datetime import date, timedelta

from tests.hr_helpers import build_hr_world, monday, school_auth


async def test_concurrent_overlapping_assignments_only_one_wins(seeded_world, client):
    world = await build_hr_world(client, seeded_world, None)
    hdrs = world["headers"]
    employee = world["employee"]
    # End the initial assignment first.
    initial = await client.get(
        f"/api/v1/employee-assignments?employee_id={employee['id']}", headers=hdrs
    )
    row = initial.json()["items"][0]
    ended = await client.patch(
        f"/api/v1/employee-assignments/{row['id']}",
        json={"status": "ENDED", "version": row["version"]},
        headers=hdrs,
    )
    assert ended.status_code == 200, ended.text

    start = date.today() + timedelta(days=5)
    body = {
        "employee_id": employee["id"],
        "department_id": world["department"]["id"],
        "start_date": str(start),
    }
    r1, r2 = await asyncio.gather(
        client.post("/api/v1/employee-assignments", json=body, headers=hdrs),
        client.post("/api/v1/employee-assignments", json=body, headers=hdrs),
    )
    codes = sorted([r1.status_code, r2.status_code])
    assert codes == [201, 409], (r1.text, r2.text)
    conflict = r1 if r1.status_code == 409 else r2
    assert conflict.json()["error"]["code"] == "EMPLOYEE_ASSIGNMENT_OVERLAP"


async def test_concurrent_staff_attendance_only_one_record(seeded_world, client):
    world = await build_hr_world(client, seeded_world, None)
    hdrs = world["headers"]
    body = {
        "employee_id": world["employee"]["id"],
        "attendance_date": str(monday(1)),
        "status": "PRESENT",
    }
    r1, r2 = await asyncio.gather(
        client.post("/api/v1/staff-attendance", json=body, headers=hdrs),
        client.post("/api/v1/staff-attendance", json=body, headers=hdrs),
    )
    codes = sorted([r1.status_code, r2.status_code])
    assert codes == [201, 409], (r1.text, r2.text)
    conflict = r1 if r1.status_code == 409 else r2
    assert conflict.json()["error"]["code"] == "STAFF_ATTENDANCE_ALREADY_EXISTS"


async def test_concurrent_overlapping_leave_applications_only_one_wins(
    seeded_world, client
):
    world = await build_hr_world(client, seeded_world, None)
    hdrs = world["headers"]
    day = monday(5)
    body = {
        "employee_id": world["employee"]["id"],
        "leave_type_id": world["leave_type"]["id"],
        "start_date": str(day),
        "end_date": str(day),
        "reason": "Race",
    }
    r1, r2 = await asyncio.gather(
        client.post("/api/v1/leave-applications", json=body, headers=hdrs),
        client.post("/api/v1/leave-applications", json=body, headers=hdrs),
    )
    codes = sorted([r1.status_code, r2.status_code])
    assert codes == [201, 409], (r1.text, r2.text)
    conflict = r1 if r1.status_code == 409 else r2
    assert conflict.json()["error"]["code"] == "LEAVE_OVERLAP"


async def test_concurrent_leave_approval_only_one_wins(seeded_world, client):
    world = await build_hr_world(client, seeded_world, None)
    hdrs = world["headers"]
    admin2 = school_auth(seeded_world.admin_a.id, world["school_id"])
    day = monday(6)
    created = await client.post(
        "/api/v1/leave-applications",
        json={
            "employee_id": world["employee"]["id"],
            "leave_type_id": world["leave_type"]["id"],
            "start_date": str(day),
            "end_date": str(day),
            "reason": "Approval race",
        },
        headers=hdrs,
    )
    assert created.status_code == 201, created.text
    app = created.json()
    payload = {"version": app["version"]}
    r1, r2 = await asyncio.gather(
        client.post(
            f"/api/v1/leave-applications/{app['id']}/approve",
            json=payload,
            headers=admin2,
        ),
        client.post(
            f"/api/v1/leave-applications/{app['id']}/approve",
            json=payload,
            headers=admin2,
        ),
    )
    codes = sorted([r1.status_code, r2.status_code])
    assert codes == [200, 409], (r1.text, r2.text)
    conflict = r1 if r1.status_code == 409 else r2
    assert conflict.json()["error"]["code"] in ("STALE_RESOURCE", "LEAVE_APPLICATION_NOT_PENDING")
