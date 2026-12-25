"""Calendar security and tenant-isolation tests."""
from __future__ import annotations

from datetime import date, timedelta

from app.core.security import create_access_token

NEXT_YEAR = date.today().year + 1
YEAR_START = date(NEXT_YEAR, 1, 1)
YEAR_END = date(NEXT_YEAR, 12, 31)


def school_auth(user_id: str, school_id: str) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {create_access_token(user_id)}",
        "X-School-ID": school_id,
    }


async def _year_and_calendar(client, user_id: str, school_id: str, code: str) -> dict:
    hdrs = school_auth(user_id, school_id)
    year = await client.post(
        "/api/v1/academic-years",
        json={
            "code": code,
            "name": f"Year {code}",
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
    return {"year": year.json(), "calendar": cal.json(), "headers": hdrs}


async def test_school_a_cannot_read_school_b_calendar(seeded_world, client):
    a = await _year_and_calendar(
        client, seeded_world.school_admin_a1.id, seeded_world.school_a1_id, "SEC-A"
    )
    b = await _year_and_calendar(
        client, seeded_world.school_admin_b1.id, seeded_world.school_b1_id, "SEC-B"
    )
    # Admin A's session cannot see B's calendar by deterministic ID.
    resp = await client.get(
        f"/api/v1/calendars/{b['calendar']['id']}", headers=a["headers"]
    )
    assert resp.status_code == 404

    listed = await client.get("/api/v1/calendars", headers=a["headers"])
    assert listed.status_code == 200
    ids = [c["id"] for c in listed.json()["items"]]
    assert ids == [a["calendar"]["id"]]
    assert b["calendar"]["id"] not in ids

    # Cannot create exceptions on B's calendar.
    blocked = await client.post(
        f"/api/v1/calendars/{b['calendar']['id']}/exceptions",
        json={
            "exception_type": "SCHOOL_HOLIDAY",
            "name": "Injected",
            "exception_date": str(YEAR_START + timedelta(days=3)),
        },
        headers=a["headers"],
    )
    assert blocked.status_code == 404


async def test_school_a_cannot_modify_school_b_exception(seeded_world, client):
    a = await _year_and_calendar(
        client, seeded_world.school_admin_a1.id, seeded_world.school_a1_id, "SEC-A2"
    )
    b = await _year_and_calendar(
        client, seeded_world.school_admin_b1.id, seeded_world.school_b1_id, "SEC-B2"
    )
    created = await client.post(
        f"/api/v1/calendars/{b['calendar']['id']}/exceptions",
        json={
            "exception_type": "SCHOOL_HOLIDAY",
            "name": "B Holiday",
            "exception_date": str(YEAR_START + timedelta(days=10)),
        },
        headers=b["headers"],
    )
    assert created.status_code == 201, created.text
    exc_id = created.json()["id"]

    get_resp = await client.get(f"/api/v1/calendar-exceptions/{exc_id}", headers=a["headers"])
    assert get_resp.status_code == 404
    patch_resp = await client.patch(
        f"/api/v1/calendar-exceptions/{exc_id}",
        json={"name": "Hijacked", "version": created.json()["version"]},
        headers=a["headers"],
    )
    assert patch_resp.status_code == 404


async def test_teacher_cannot_manage_calendar(seeded_world, client):
    a = await _year_and_calendar(
        client, seeded_world.school_admin_a1.id, seeded_world.school_a1_id, "SEC-A3"
    )
    teacher_hdrs = school_auth(seeded_world.teacher_a1.id, seeded_world.school_a1_id)
    cal_id = a["calendar"]["id"]

    attempts = [
        client.get(f"/api/v1/calendars/{cal_id}", headers=teacher_hdrs),
        client.put(
            f"/api/v1/calendars/{cal_id}/weekly-pattern",
            json={
                "effective_from": str(YEAR_START),
                "days": [{"weekday": 5, "is_working": True}],
            },
            headers=teacher_hdrs,
        ),
        client.post(
            f"/api/v1/calendars/{cal_id}/exceptions",
            json={
                "exception_type": "SPECIAL_WORKING_DAY",
                "name": "Teacher Special",
                "exception_date": str(YEAR_START + timedelta(days=6)),
            },
            headers=teacher_hdrs,
        ),
        client.post(
            f"/api/v1/calendars/{cal_id}/events",
            json={
                "title": "Teacher Event",
                "start_date": str(YEAR_START),
                "end_date": str(YEAR_START),
            },
            headers=teacher_hdrs,
        ),
        client.post(
            "/api/v1/calendars",
            json={"academic_year_id": a["year"]["id"]},
            headers=teacher_hdrs,
        ),
    ]
    for attempt in attempts:
        resp = await attempt
        assert resp.status_code == 403, resp.text


async def test_user_without_school_membership_is_rejected(seeded_world, client):
    hdrs = {"Authorization": f"Bearer {create_access_token(seeded_world.lone_user.id)}"}
    resp = await client.get("/api/v1/calendars", headers=hdrs)
    assert resp.status_code in (400, 403), resp.text


async def test_cross_organization_access_rejected(seeded_world, client):
    # Admin B uses School A's ID in the header: membership check rejects it.
    a = await _year_and_calendar(
        client, seeded_world.school_admin_a1.id, seeded_world.school_a1_id, "SEC-A4"
    )
    resp = await client.get(
        f"/api/v1/calendars/{a['calendar']['id']}",
        headers=school_auth(seeded_world.school_admin_b1.id, seeded_world.school_a1_id),
    )
    assert resp.status_code == 403
