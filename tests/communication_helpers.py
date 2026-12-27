"""Shared setup helpers for communication domain tests."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import update

from app.core.security import create_access_token
from app.modules.iam.models import User


def auth(user_id: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(user_id)}"}


def school_auth(user_id: str, school_id: str) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {create_access_token(user_id)}",
        "X-School-ID": school_id,
    }


async def _post(client, path: str, body: dict, headers: dict, expect: int = 201) -> dict:
    resp = await client.post(path, json=body, headers=headers)
    assert resp.status_code == expect, f"POST {path} -> {resp.status_code}: {resp.text}"
    return resp.json()


async def build_audience_world(client, seeded_world, migrator_session) -> dict:
    """Create academic structure, students, guardians, and link seeded users.

    Cohort A contains the seeded student (own login) and seeded parent
    (guardian login). Cohort B contains another student with no login.
    """
    admin_id = seeded_world.school_admin_a1.id
    sid = seeded_world.school_a1_id
    org_id = seeded_world.org_a_id
    hdrs = school_auth(admin_id, sid)

    today = datetime.now(UTC).date()
    start = (today - timedelta(days=60)).isoformat()
    end = (today + timedelta(days=300)).isoformat()

    year = await _post(
        client,
        "/api/v1/academic-years",
        {"code": "2026-27", "name": "2026-27", "start_date": start, "end_date": end},
        hdrs,
    )
    klass = await _post(
        client,
        "/api/v1/academic-classes",
        {"code": "G10", "name": "Grade 10"},
        hdrs,
    )
    cohort_a = await _post(
        client,
        "/api/v1/cohorts",
        {
            "academic_year_id": year["id"],
            "academic_class_id": klass["id"],
            "code": "10-A",
            "name": "10-A",
        },
        hdrs,
    )
    cohort_b = await _post(
        client,
        "/api/v1/cohorts",
        {
            "academic_year_id": year["id"],
            "academic_class_id": klass["id"],
            "code": "10-B",
            "name": "10-B",
        },
        hdrs,
    )

    student_person = await _post(
        client, "/api/v1/persons", {"first_name": "Asha", "last_name": "Student"}, auth(admin_id)
    )
    parent_person = await _post(
        client, "/api/v1/persons", {"first_name": "Ravi", "last_name": "Parent"}, auth(admin_id)
    )
    other_person = await _post(
        client, "/api/v1/persons", {"first_name": "Other", "last_name": "Student"}, auth(admin_id)
    )

    async with migrator_session.begin():
        await migrator_session.execute(
            update(User).where(User.id == seeded_world.student_a1.id).values(
                person_id=student_person["id"]
            )
        )
        await migrator_session.execute(
            update(User).where(User.id == seeded_world.parent_a1.id).values(
                person_id=parent_person["id"]
            )
        )

    student = await _post(
        client,
        "/api/v1/students",
        {
            "person_id": student_person["id"],
            "admission_number": "ADM-COMM-A1",
            "admission_date": "2024-01-15",
        },
        hdrs,
    )
    other_student = await _post(
        client,
        "/api/v1/students",
        {
            "person_id": other_person["id"],
            "admission_number": "ADM-COMM-B1",
            "admission_date": "2024-01-15",
        },
        hdrs,
    )

    await _post(
        client,
        "/api/v1/enrollments",
        {
            "student_id": student["id"],
            "academic_year_id": year["id"],
            "academic_class_id": klass["id"],
            "cohort_id": cohort_a["id"],
            "start_date": start,
        },
        hdrs,
    )
    await _post(
        client,
        "/api/v1/enrollments",
        {
            "student_id": other_student["id"],
            "academic_year_id": year["id"],
            "academic_class_id": klass["id"],
            "cohort_id": cohort_b["id"],
            "start_date": start,
        },
        hdrs,
    )
    await _post(
        client,
        "/api/v1/student-guardians",
        {
            "student_id": student["id"],
            "guardian_person_id": parent_person["id"],
            "relationship": "FATHER",
            "is_primary": True,
        },
        hdrs,
    )

    return {
        "admin_id": admin_id,
        "school_id": sid,
        "org_id": org_id,
        "headers": hdrs,
        "year": year,
        "class": klass,
        "cohort_a": cohort_a,
        "cohort_b": cohort_b,
        "student": student,
        "other_student": other_student,
        "student_person": student_person,
        "parent_person": parent_person,
    }
