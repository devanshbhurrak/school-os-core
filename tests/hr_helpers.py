"""Shared setup helpers for HR domain tests."""
from __future__ import annotations

from datetime import date, timedelta

from sqlalchemy import update

from app.core.security import create_access_token
from app.modules.iam.models import User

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


def nth_weekday(start: date, end: date, weekday: int, n: int = 1) -> date:
    current = start
    count = 0
    while current <= end:
        if current.weekday() == weekday:
            count += 1
            if count == n:
                return current
        current += timedelta(days=1)
    raise AssertionError("weekday not found in range")


def monday(n: int = 1) -> date:
    return nth_weekday(YEAR_START, YEAR_END, 0, n)


def saturday(n: int = 1) -> date:
    return nth_weekday(YEAR_START, YEAR_END, 5, n)


async def post(client, path: str, body: dict, headers: dict, expect: int = 201) -> dict:
    resp = await client.post(path, json=body, headers=headers)
    assert resp.status_code == expect, f"POST {path} -> {resp.status_code}: {resp.text}"
    return resp.json()


async def create_person(client, headers: dict, first: str, last: str = "Person") -> dict:
    return await post(
        client, "/api/v1/persons", {"first_name": first, "last_name": last}, headers
    )


async def create_employee(
    client,
    headers: dict,
    person_id: str,
    *,
    code: str = "EMP-001",
    joining_date: date | None = None,
    start_date: date | None = None,
    end_date: date | None = None,
    department_id: str | None = None,
    designation_id: str | None = None,
    reporting_manager_id: str | None = None,
    expect: int = 201,
) -> dict:
    start = start_date or (date.today() - timedelta(days=30))
    body = {
        "person_id": person_id,
        "employee_code": code,
        "joining_date": str(joining_date or start),
        "employment_start_date": str(start),
        "employment_end_date": str(end_date) if end_date else None,
        "department_id": department_id,
        "designation_id": designation_id,
        "reporting_manager_id": reporting_manager_id,
    }
    resp = await client.post("/api/v1/employees", json=body, headers=headers)
    assert resp.status_code == expect, resp.text
    return resp.json()


async def build_hr_world(client, seeded_world, migrator_session) -> dict:
    admin_id = seeded_world.school_admin_a1.id
    sid = seeded_world.school_a1_id
    hdrs = school_auth(admin_id, sid)

    year = await post(
        client,
        "/api/v1/academic-years",
        {
            "code": "HR-YEAR",
            "name": "HR Test Year",
            "start_date": str(YEAR_START),
            "end_date": str(YEAR_END),
        },
        hdrs,
    )
    calendar = await post(
        client,
        "/api/v1/calendars",
        {"academic_year_id": year["id"], "name": "HR Calendar"},
        hdrs,
    )
    dept = await post(
        client,
        "/api/v1/departments",
        {"code": "ACAD", "name": "Academics"},
        hdrs,
    )
    desig = await post(
        client,
        "/api/v1/designations",
        {"code": "TCH", "name": "Teacher"},
        hdrs,
    )
    person = await create_person(client, hdrs, "Asha", "Employee")
    employee = await create_employee(
        client,
        hdrs,
        person["id"],
        code="EMP-001",
        department_id=dept["id"],
        designation_id=desig["id"],
    )
    leave_type = await post(
        client,
        "/api/v1/leave-types",
        {
            "code": "CASUAL",
            "name": "Casual Leave",
            "requires_approval": True,
            "allow_half_day": True,
        },
        hdrs,
    )
    policy = await post(
        client,
        "/api/v1/leave-policies",
        {
            "leave_type_id": leave_type["id"],
            "effective_from": str(YEAR_START),
            "effective_to": str(YEAR_END),
            "annual_entitlement_days": 12,
        },
        hdrs,
    )
    return {
        "admin_id": admin_id,
        "school_id": sid,
        "org_id": seeded_world.org_a_id,
        "headers": hdrs,
        "year": year,
        "calendar": calendar,
        "department": dept,
        "designation": desig,
        "person": person,
        "employee": employee,
        "leave_type": leave_type,
        "policy": policy,
    }


async def add_holiday(client, headers: dict, calendar_id: str, on_date: date) -> dict:
    return await post(
        client,
        f"/api/v1/calendars/{calendar_id}/exceptions",
        {
            "exception_type": "PUBLIC_HOLIDAY",
            "name": "Test Holiday",
            "exception_date": str(on_date),
        },
        headers,
    )


async def link_user_person(
    migrator_session, user_id: str, person_id: str
) -> None:
    async with migrator_session.begin():
        await migrator_session.execute(
            update(User).where(User.id == user_id).values(person_id=person_id)
        )
