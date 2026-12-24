"""Academic-year lifecycle authorization and tenant-isolation tests."""
from __future__ import annotations

from app.core.security import create_access_token


def auth(user_id: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(user_id)}"}


def school_auth(user_id: str, school_id: str) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {create_access_token(user_id)}",
        "X-School-ID": school_id,
    }


async def _create_year(client, user_id: str, school_id: str, code: str = "SEC-Y") -> dict:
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


async def test_teacher_without_permission_cannot_run_lifecycle(seeded_world, client):
    admin = seeded_world.school_admin_a1
    sid = seeded_world.school_a1_id
    year = await _create_year(client, admin.id, sid, "TEACH-DENY")
    teacher = school_auth(seeded_world.teacher_a1.id, sid)

    assert (
        await client.post(
            "/api/v1/academic-years",
            json={
                "code": "T-CREATE",
                "name": "Denied",
                "start_date": "2025-04-01",
                "end_date": "2026-03-31",
            },
            headers=teacher,
        )
    ).status_code == 403

    for path, payload in [
        (f"/api/v1/academic-years/{year['id']}/activate", {"version": year["version"]}),
        (f"/api/v1/academic-years/{year['id']}/close", {"version": year["version"]}),
        (f"/api/v1/academic-years/{year['id']}/archive", {"version": year["version"]}),
    ]:
        resp = await client.post(path, json=payload, headers=teacher)
        assert resp.status_code == 403, (path, resp.text)

    preview = await client.get(
        f"/api/v1/academic-years/{year['id']}/closure-validation", headers=teacher
    )
    assert preview.status_code == 403

    unchanged = await client.get(
        f"/api/v1/academic-years/{year['id']}",
        headers=school_auth(admin.id, sid),
    )
    assert unchanged.json()["status"] == "PLANNED"


async def test_cross_school_lifecycle_access_is_404(seeded_world, client):
    admin_a = seeded_world.school_admin_a1
    sid_a = seeded_world.school_a1_id
    year = await _create_year(client, admin_a.id, sid_a, "CROSS-A")

    foreign = school_auth(seeded_world.school_admin_b1.id, seeded_world.school_b1_id)

    assert (
        await client.get(f"/api/v1/academic-years/{year['id']}", headers=foreign)
    ).status_code == 404
    assert (
        await client.get(
            f"/api/v1/academic-years/{year['id']}/closure-validation", headers=foreign
        )
    ).status_code == 404
    for action in ("activate", "close", "archive"):
        resp = await client.post(
            f"/api/v1/academic-years/{year['id']}/{action}",
            json={"version": year["version"]},
            headers=foreign,
        )
        assert resp.status_code == 404, (action, resp.text)
        assert resp.json()["error"]["code"] == "ACADEMIC_YEAR_NOT_FOUND"

    patch = await client.patch(
        f"/api/v1/academic-years/{year['id']}",
        json={"name": "Foreign Edit", "version": year["version"]},
        headers=foreign,
    )
    assert patch.status_code == 404

    unchanged = await client.get(
        f"/api/v1/academic-years/{year['id']}",
        headers=school_auth(admin_a.id, sid_a),
    )
    assert unchanged.status_code == 200
    assert unchanged.json()["status"] == "PLANNED"
    assert unchanged.json()["name"] == "Year CROSS-A"


async def test_header_school_must_belong_to_user(seeded_world, client):
    admin_a = seeded_world.school_admin_a1
    sid_a = seeded_world.school_a1_id
    year = await _create_year(client, admin_a.id, sid_a, "CTX-A")

    # Selecting a school the caller is not a member of must be rejected.
    wrong_ctx = school_auth(admin_a.id, seeded_world.school_b1_id)
    resp = await client.get(f"/api/v1/academic-years/{year['id']}", headers=wrong_ctx)
    assert resp.status_code == 403
    assert resp.json()["error"]["code"] == "TENANT_CONTEXT"

    # Cross-organization admin cannot select another organization's school.
    cross_org = school_auth(seeded_world.admin_b.id, sid_a)
    resp2 = await client.get(f"/api/v1/academic-years/{year['id']}", headers=cross_org)
    assert resp2.status_code == 403


async def test_generic_update_and_create_cannot_inject_lifecycle_status(seeded_world, client):
    admin = seeded_world.school_admin_a1
    sid = seeded_world.school_a1_id
    hdrs = school_auth(admin.id, sid)
    year = await _create_year(client, admin.id, sid, "INJECT-2")

    for payload in (
        {"status": "ACTIVE", "version": year["version"]},
        {"status": "ARCHIVED", "version": year["version"]},
        {"status": "CLOSING", "version": year["version"]},
        {"school_id": seeded_world.school_b1_id, "version": year["version"]},
    ):
        resp = await client.patch(
            f"/api/v1/academic-years/{year['id']}", json=payload, headers=hdrs
        )
        assert resp.status_code == 422

    get_after = await client.get(f"/api/v1/academic-years/{year['id']}", headers=hdrs)
    assert get_after.json()["status"] == "PLANNED"
    assert get_after.json()["version"] == year["version"]


async def test_platform_admin_requires_explicit_school_context(seeded_world, client):
    admin_a = seeded_world.school_admin_a1
    sid_a = seeded_world.school_a1_id
    year = await _create_year(client, admin_a.id, sid_a, "PLAT-Y")
    platform = auth(seeded_world.platform_admin.id)

    # No school context: the year is not addressable.
    no_ctx = await client.get(f"/api/v1/academic-years/{year['id']}", headers=platform)
    assert no_ctx.status_code == 404

    # With an explicit, valid school context the platform admin can act.
    scoped = {**platform, "X-School-ID": sid_a}
    activate = await client.post(
        f"/api/v1/academic-years/{year['id']}/activate",
        json={"version": year["version"]},
        headers=scoped,
    )
    assert activate.status_code == 200
    assert activate.json()["status"] == "ACTIVE"
    assert activate.json()["is_current"] is True


async def test_archived_year_edit_is_forbidden_for_lower_roles(seeded_world, client):
    admin = seeded_world.school_admin_a1
    sid = seeded_world.school_a1_id
    hdrs = school_auth(admin.id, sid)
    year = await _create_year(client, admin.id, sid, "LOWROLE")

    active = await client.post(
        f"/api/v1/academic-years/{year['id']}/activate",
        json={"version": year["version"]},
        headers=hdrs,
    )
    closing = await client.post(
        f"/api/v1/academic-years/{year['id']}/close",
        json={"version": active.json()["version"]},
        headers=hdrs,
    )
    archived = await client.post(
        f"/api/v1/academic-years/{year['id']}/archive",
        json={"version": closing.json()["version"]},
        headers=hdrs,
    )
    assert archived.status_code == 200

    teacher = school_auth(seeded_world.teacher_a1.id, sid)
    resp = await client.patch(
        f"/api/v1/academic-years/{year['id']}",
        json={"name": "Teacher Edit", "version": archived.json()["version"]},
        headers=teacher,
    )
    assert resp.status_code == 403
