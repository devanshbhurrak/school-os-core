"""Scoped platform-admin access and catalog isolation regression tests."""
from __future__ import annotations

from sqlalchemy import func, select

from app.core.security import create_access_token
from app.modules.iam.models import Membership, Organization, Role, School


def auth_header(user_id: str, **additional: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(user_id)}", **additional}


async def test_platform_admin_catalog_lists_without_tenant_context(seeded_world, client):
    headers = auth_header(seeded_world.platform_admin.id)

    orgs = await client.get("/api/v1/organizations", headers=headers)
    assert orgs.status_code == 200
    assert {o["id"] for o in orgs.json()["items"]} >= {
        seeded_world.org_a_id,
        seeded_world.org_b_id,
    }

    schools = await client.get("/api/v1/schools", headers=headers)
    assert schools.status_code == 200
    assert {s["id"] for s in schools.json()["items"]} >= {
        seeded_world.school_a1_id,
        seeded_world.school_a2_id,
        seeded_world.school_b1_id,
        seeded_world.school_b2_id,
    }

    roles = await client.get("/api/v1/roles?limit=100", headers=headers)
    assert roles.status_code == 200
    assert any(r["code"] == "ORG_ADMIN" for r in roles.json()["items"])

    memberships = await client.get("/api/v1/memberships?limit=100", headers=headers)
    assert memberships.status_code == 200
    assert any(m["organization_id"] == seeded_world.org_a_id for m in memberships.json()["items"])
    assert any(m["organization_id"] == seeded_world.org_b_id for m in memberships.json()["items"])


async def test_platform_admin_derives_explicit_targets_for_creates(seeded_world, client):
    headers = auth_header(seeded_world.platform_admin.id)

    school_resp = await client.post(
        "/api/v1/schools",
        json={"organization_id": seeded_world.org_b_id, "code": "sch-new-b", "name": "New B School"},
        headers=headers,
    )
    assert school_resp.status_code == 201
    school_id = school_resp.json()["id"]
    assert school_resp.json()["organization_id"] == seeded_world.org_b_id

    school_read = await client.get(f"/api/v1/schools/{school_id}", headers=headers)
    assert school_read.status_code == 200
    assert school_read.json()["organization_id"] == seeded_world.org_b_id

    user_resp = await client.post(
        "/api/v1/users",
        json={
            "email": "platform.created.b@acme-school.org",
            "password": "StrongPass2026!",
            "school_id": school_id,
        },
        headers=headers,
    )
    assert user_resp.status_code == 201
    user_body = user_resp.json()
    assert user_body["memberships"][0]["organization_id"] == seeded_world.org_b_id
    assert user_body["memberships"][0]["school_id"] == school_id

    membership_resp = await client.post(
        "/api/v1/memberships",
        json={
            "user_id": user_body["id"],
            "organization_id": seeded_world.org_b_id,
            "school_id": None,
        },
        headers=headers,
    )
    assert membership_resp.status_code == 201
    assert membership_resp.json()["organization_id"] == seeded_world.org_b_id
    assert membership_resp.json()["school_id"] is None

    mismatch = await client.post(
        "/api/v1/memberships",
        json={
            "user_id": user_body["id"],
            "organization_id": seeded_world.org_a_id,
            "school_id": school_id,
        },
        headers=headers,
    )
    assert mismatch.status_code == 400


async def test_platform_admin_scoped_lists_use_explicit_targets(seeded_world, client):
    headers = auth_header(seeded_world.platform_admin.id)

    org_a_memberships = await client.get(
        f"/api/v1/memberships?organization_id={seeded_world.org_a_id}&limit=100",
        headers=headers,
    )
    assert org_a_memberships.status_code == 200
    assert all(
        m["organization_id"] == seeded_world.org_a_id
        for m in org_a_memberships.json()["items"]
    )
    assert all(
        m["organization_id"] != seeded_world.org_b_id
        for m in org_a_memberships.json()["items"]
    )

    school_memberships = await client.get(
        f"/api/v1/memberships?school_id={seeded_world.school_b1_id}&limit=100",
        headers=headers,
    )
    assert school_memberships.status_code == 200
    assert all(
        m["school_id"] == seeded_world.school_b1_id
        for m in school_memberships.json()["items"]
    )

    org_roles = await client.get(
        f"/api/v1/roles?organization_id={seeded_world.org_a_id}&limit=100",
        headers=headers,
    )
    assert org_roles.status_code == 200
    assert all(
        r["organization_id"] in (None, seeded_world.org_a_id)
        for r in org_roles.json()["items"]
    )


async def test_non_platform_callers_cannot_switch_target(seeded_world, client):
    org_a_admin = auth_header(seeded_world.admin_a.id)

    cross_school = await client.get(
        f"/api/v1/schools/{seeded_world.school_b1_id}", headers=org_a_admin
    )
    assert cross_school.status_code == 404

    forged_school_header = await client.get(
        f"/api/v1/schools/{seeded_world.school_b1_id}",
        headers=auth_header(seeded_world.admin_a.id, **{"X-School-ID": seeded_world.school_b1_id}),
    )
    assert forged_school_header.status_code == 403

    forged_org_header = await client.get(
        f"/api/v1/memberships?organization_id={seeded_world.org_b_id}&limit=100",
        headers=auth_header(seeded_world.admin_a.id, **{"X-Organization-ID": seeded_world.org_b_id}),
    )
    assert forged_org_header.status_code == 200
    assert all(
        m["organization_id"] == seeded_world.org_a_id
        for m in forged_org_header.json()["items"]
    )


async def test_catalog_context_reads_metadata_only(app_session, seeded_world):
    from app.db.rls import clear_principal_identity, set_tenant_context
    from app.db.types import gen_ulid
    from app.modules.people.models import Person

    app_session.add(
        Person(
            id=gen_ulid(),
            organization_id=seeded_world.org_a_id,
            first_name="Tenant",
            last_name="Person",
        )
    )
    await app_session.flush()

    await clear_principal_identity(app_session)
    await set_tenant_context(
        app_session, school_id=None, organization_id=None, platform_catalog=True
    )

    assert await app_session.scalar(select(func.count()).select_from(Person)) == 0
    assert await app_session.scalar(select(func.count()).select_from(Organization)) >= 2
    assert await app_session.scalar(select(func.count()).select_from(School)) >= 4
    assert await app_session.scalar(select(func.count()).select_from(Role)) >= 1
    assert await app_session.scalar(select(func.count()).select_from(Membership)) >= 1
