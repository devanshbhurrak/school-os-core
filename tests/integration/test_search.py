"""DB-backed search isolation tests."""
from __future__ import annotations

from app.core.security import create_access_token


def auth(user_id: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(user_id)}"}


def school_auth(user_id: str, school_id: str) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {create_access_token(user_id)}",
        "X-School-ID": school_id,
    }


async def _create_person(client, user_id: str, first_name: str, last_name: str) -> dict:
    resp = await client.post(
        "/api/v1/persons",
        json={"first_name": first_name, "last_name": last_name},
        headers=auth(user_id),
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


async def _create_student(
    client, user_id: str, school_id: str, person_id: str, admission_number: str
) -> dict:
    resp = await client.post(
        "/api/v1/students",
        json={
            "person_id": person_id,
            "admission_number": admission_number,
            "admission_date": "2024-01-15",
        },
        headers=school_auth(user_id, school_id),
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


async def _create_teacher(
    client, user_id: str, school_id: str, person_id: str, employee_number: str
) -> dict:
    resp = await client.post(
        "/api/v1/teachers",
        json={
            "person_id": person_id,
            "employee_number": employee_number,
            "designation": "Teacher",
            "joining_date": "2024-01-15",
        },
        headers=school_auth(user_id, school_id),
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


async def test_school_scoped_search_hides_other_school(seeded_world, client):
    a_student_person = await _create_person(client, seeded_world.school_admin_a1.id, "Zebulon", "SearchA")
    a_teacher_person = await _create_person(client, seeded_world.school_admin_a1.id, "Zebulon", "TeacherA")
    a_student = await _create_student(
        client,
        seeded_world.school_admin_a1.id,
        seeded_world.school_a1_id,
        a_student_person["id"],
        "SEARCH-A1",
    )
    a_teacher = await _create_teacher(
        client,
        seeded_world.school_admin_a1.id,
        seeded_world.school_a1_id,
        a_teacher_person["id"],
        "EMP-SEARCH-A1",
    )

    b_student_person = await _create_person(client, seeded_world.school_admin_b1.id, "Zebulon", "SearchB")
    b_teacher_person = await _create_person(client, seeded_world.school_admin_b1.id, "Zebulon", "TeacherB")
    b_student = await _create_student(
        client,
        seeded_world.school_admin_b1.id,
        seeded_world.school_b1_id,
        b_student_person["id"],
        "SEARCH-B1",
    )
    b_teacher = await _create_teacher(
        client,
        seeded_world.school_admin_b1.id,
        seeded_world.school_b1_id,
        b_teacher_person["id"],
        "EMP-SEARCH-B1",
    )

    own = await client.get(
        "/api/v1/search",
        params={"q": "Zebulon"},
        headers=school_auth(seeded_world.school_admin_a1.id, seeded_world.school_a1_id),
    )
    assert own.status_code == 200, own.text
    body = own.json()
    assert {row["id"] for row in body["students"]} == {a_student["id"]}
    assert {row["id"] for row in body["teachers"]} == {a_teacher["id"]}

    foreign_admission = await client.get(
        "/api/v1/search",
        params={"q": "SEARCH-B1"},
        headers=school_auth(seeded_world.school_admin_a1.id, seeded_world.school_a1_id),
    )
    assert foreign_admission.status_code == 200
    assert foreign_admission.json()["students"] == []

    other = await client.get(
        "/api/v1/search",
        params={"q": "Zebulon"},
        headers=school_auth(seeded_world.school_admin_b1.id, seeded_world.school_b1_id),
    )
    assert other.status_code == 200
    assert {row["id"] for row in other.json()["students"]} == {b_student["id"]}
    assert {row["id"] for row in other.json()["teachers"]} == {b_teacher["id"]}


async def test_search_wildcards_are_literal(seeded_world, client):
    person = await _create_person(client, seeded_world.school_admin_a1.id, "Percent", "Literal")
    await _create_student(
        client,
        seeded_world.school_admin_a1.id,
        seeded_world.school_a1_id,
        person["id"],
        "SEARCH-LITERAL",
    )

    resp = await client.get(
        "/api/v1/search",
        params={"q": "Percent%"},
        headers=school_auth(seeded_world.school_admin_a1.id, seeded_world.school_a1_id),
    )
    assert resp.status_code == 200
    assert resp.json()["students"] == []
