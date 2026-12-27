"""Security tests for the communication domain."""
from __future__ import annotations

from sqlalchemy import select, update

from app.db.rls import set_tenant_context
from app.db.session import async_session_factory
from app.modules.iam.models import Membership
from app.modules.notifications.models import Notification
from tests.communication_helpers import build_audience_world, school_auth


async def _published_for(parent_headers, client, admin_headers, cohort_id):
    create = await client.post(
        "/api/v1/announcements",
        json={
            "title": "Cohort notice",
            "body": "For cohort A only.",
            "targets": [{"target_type": "COHORT", "target_id": cohort_id}],
        },
        headers=admin_headers,
    )
    assert create.status_code == 201, create.text
    ann = create.json()
    pub = await client.post(
        f"/api/v1/announcements/{ann['id']}/publish",
        json={"version": ann["version"]},
        headers=admin_headers,
    )
    assert pub.status_code == 200, pub.text
    return pub.json()


async def test_cross_school_announcement_operations_are_404(
    seeded_world, client, migrator_session
):
    world = await build_audience_world(client, seeded_world, migrator_session)
    ann = await _published_for(
        school_auth(seeded_world.parent_a1.id, world["school_id"]),
        client, world["headers"], world["cohort_a"]["id"],
    )
    other = school_auth(seeded_world.school_admin_b1.id, seeded_world.school_b1_id)

    for method, path, body in [
        ("GET", f"/api/v1/announcements/{ann['id']}", None),
        ("PATCH", f"/api/v1/announcements/{ann['id']}", {"title": "Hacked", "version": ann["version"]}),
        ("POST", f"/api/v1/announcements/{ann['id']}/publish", {"version": ann["version"]}),
        ("POST", f"/api/v1/announcements/{ann['id']}/schedule", {
            "scheduled_at": "2030-01-01T00:00:00Z", "version": ann["version"],
        }),
        ("POST", f"/api/v1/announcements/{ann['id']}/archive", {"version": ann["version"]}),
        ("DELETE", f"/api/v1/announcements/{ann['id']}", {"version": ann["version"]}),
    ]:
        resp = await client.request(method, path, json=body, headers=other)
        assert resp.status_code == 404, f"{method} {path}: {resp.status_code} {resp.text}"
        assert resp.json()["error"]["code"] == "ANNOUNCEMENT_NOT_FOUND"


async def test_forged_school_header_rejected(seeded_world, client, migrator_session):
    world = await build_audience_world(client, seeded_world, migrator_session)
    forged = {
        "Authorization": school_auth(seeded_world.school_admin_b1.id, world["school_id"])[
            "Authorization"
        ],
        "X-School-ID": world["school_id"],
    }
    resp = await client.get("/api/v1/announcements", headers=forged)
    assert resp.status_code == 403
    assert resp.json()["error"]["code"] == "TENANT_CONTEXT"


async def test_role_permissions_block_publishing_and_audience_management(
    seeded_world, client, migrator_session
):
    world = await build_audience_world(client, seeded_world, migrator_session)
    teacher = school_auth(seeded_world.teacher_a1.id, world["school_id"])
    parent = school_auth(seeded_world.parent_a1.id, world["school_id"])

    # Teacher can list announcements but cannot create, publish, schedule or preview.
    create = await client.post(
        "/api/v1/announcements",
        json={"title": "No", "body": "No", "targets": [{"target_type": "SCHOOL"}]},
        headers=teacher,
    )
    assert create.status_code == 403
    preview = await client.post(
        "/api/v1/announcements/audience/preview",
        json={"targets": [{"target_type": "SCHOOL"}]},
        headers=teacher,
    )
    assert preview.status_code == 403

    ann = await _published_for(
        parent, client, world["headers"], world["cohort_a"]["id"]
    )
    for path, body in [
        (f"/api/v1/announcements/{ann['id']}/publish", {"version": ann["version"]}),
        (f"/api/v1/announcements/{ann['id']}/schedule", {
            "scheduled_at": "2030-01-01T00:00:00Z", "version": ann["version"],
        }),
        (f"/api/v1/announcements/{ann['id']}/archive", {"version": ann["version"]}),
    ]:
        resp = await client.post(path, json=body, headers=teacher)
        assert resp.status_code == 403, (path, resp.status_code, resp.text)
    edit = await client.patch(
        f"/api/v1/announcements/{ann['id']}",
        json={"title": "No", "version": ann["version"]},
        headers=parent,
    )
    assert edit.status_code == 403


async def test_parent_cannot_see_drafts_or_other_audience_announcements(
    seeded_world, client, migrator_session
):
    world = await build_audience_world(client, seeded_world, migrator_session)
    hdrs = world["headers"]
    parent = school_auth(seeded_world.parent_a1.id, world["school_id"])

    draft = await client.post(
        "/api/v1/announcements",
        json={"title": "Secret draft", "body": "Draft", "targets": [{"target_type": "SCHOOL"}]},
        headers=hdrs,
    )
    assert draft.status_code == 201, draft.text
    draft_id = draft.json()["id"]

    other_cohort = await _published_for(
        parent, client, hdrs, world["cohort_b"]["id"]
    )
    own_cohort = await _published_for(
        parent, client, hdrs, world["cohort_a"]["id"]
    )

    listing = await client.get("/api/v1/announcements", headers=parent)
    assert listing.status_code == 200
    ids = {i["id"] for i in listing.json()["items"]}
    assert own_cohort["id"] in ids
    assert draft_id not in ids
    assert other_cohort["id"] not in ids

    # Direct access to draft or another audience returns indistinguishable 404.
    for hidden_id in (draft_id, other_cohort["id"]):
        resp = await client.get(f"/api/v1/announcements/{hidden_id}", headers=parent)
        assert resp.status_code == 404
        assert resp.json()["error"]["code"] == "ANNOUNCEMENT_NOT_FOUND"


async def test_parent_cannot_use_documents_endpoint_for_private_announcement(
    seeded_world, client, migrator_session
):
    world = await build_audience_world(client, seeded_world, migrator_session)
    hdrs = world["headers"]
    draft = await client.post(
        "/api/v1/announcements",
        json={"title": "Draft", "body": "Draft", "targets": [{"target_type": "SCHOOL"}]},
        headers=hdrs,
    )
    from app.db.types import gen_ulid
    from app.modules.documents.models import Document

    doc_id = gen_ulid()
    async with migrator_session.begin():
        migrator_session.add(Document(
            id=doc_id,
            school_id=world["school_id"],
            organization_id=world["org_id"],
            entity_type="ANNOUNCEMENT",
            entity_id=draft.json()["id"],
            document_type="ATTACHMENT",
            original_filename="private.pdf",
            storage_key="org/school/ANNOUNCEMENT/x/private.pdf",
            mime_type="application/pdf",
            file_size=10,
            status="CONFIRMED",
        ))
    # Parent has document read, but the announcement visibility check denies it.
    parent = school_auth(seeded_world.parent_a1.id, world["school_id"])
    resp = await client.get(f"/api/v1/documents/{doc_id}/download-url", headers=parent)
    assert resp.status_code == 404
    assert resp.json()["error"]["code"] == "DOCUMENT_NOT_FOUND"

    # Forged target from another school on a draft is rejected.
    other_class = await client.post(
        "/api/v1/academic-classes",
        json={"code": "SEC-B", "name": "B"},
        headers=school_auth(seeded_world.school_admin_b1.id, seeded_world.school_b1_id),
    )
    edit = await client.patch(
        f"/api/v1/announcements/{draft.json()['id']}",
        json={
            "targets": [{"target_type": "CLASS", "target_id": other_class.json()["id"]}],
            "version": draft.json()["version"],
        },
        headers=hdrs,
    )
    assert edit.status_code == 404


async def test_revoked_membership_blocks_access(seeded_world, client, migrator_session):
    world = await build_audience_world(client, seeded_world, migrator_session)
    async with migrator_session.begin():
        await migrator_session.execute(
            update(Membership)
            .where(
                Membership.user_id == seeded_world.parent_a1.id,
                Membership.school_id == world["school_id"],
            )
            .values(status="ENDED")
        )
    parent = school_auth(seeded_world.parent_a1.id, world["school_id"])
    resp = await client.get("/api/v1/announcements", headers=parent)
    assert resp.status_code == 403
    assert resp.json()["error"]["code"] in ("TENANT_CONTEXT", "FORBIDDEN")


async def test_missing_tenant_context_fails_closed(seeded_world, client, migrator_session):
    # Give the admin two accessible schools with no default. Without
    # X-School-ID there is no active school and school-scoped writes fail.
    from app.db.types import gen_ulid
    from app.modules.iam.models import MembershipRole, Role

    membership = Membership(
        id=gen_ulid(),
        user_id=seeded_world.school_admin_a1.id,
        organization_id=seeded_world.org_a_id,
        school_id=seeded_world.school_a2_id,
        status="ACTIVE",
    )
    async with migrator_session.begin():
        role = await migrator_session.scalar(
            select(Role).where(Role.code == "SCHOOL_ADMIN", Role.organization_id.is_(None))
        )
        migrator_session.add(membership)
        await migrator_session.flush()
        migrator_session.add(
            MembershipRole(
                id=gen_ulid(), membership_id=membership.id, role_id=role.id
            )
        )
    headers = {"Authorization": school_auth(seeded_world.school_admin_a1.id, "x")["Authorization"]}
    listing = await client.get("/api/v1/announcements", headers=headers)
    assert listing.status_code == 403
    create = await client.post(
        "/api/v1/announcements",
        json={"title": "No tenant", "body": "x"},
        headers=headers,
    )
    assert create.status_code in (400, 403)


async def test_worker_handler_scope_prevents_cross_tenant_fanout(
    seeded_world, client, migrator_session
):
    world = await build_audience_world(client, seeded_world, migrator_session)
    ann = await _published_for(
        school_auth(seeded_world.parent_a1.id, world["school_id"]),
        client, world["headers"], world["cohort_a"]["id"],
    )
    from app.workers import channels, handlers

    # Simulate a mislabelled event: tenant B context with school A announcement id.
    async with async_session_factory() as session, session.begin():
        await set_tenant_context(
            session, school_id=seeded_world.school_b1_id, organization_id=seeded_world.org_b_id
        )
        await handlers.handle_announcement_published(
            session,
            {
                "announcement_id": ann["id"],
                "title": "Cross tenant",
                "priority": "NORMAL",
                "targets": [],
            },
            channels.default_registry,
            {
                "event_id": "evt-cross-tenant",
                "organization_id": seeded_world.org_b_id,
                "school_id": seeded_world.school_b1_id,
            },
        )

    async with async_session_factory() as session, session.begin():
        await set_tenant_context(
            session, school_id=world["school_id"], organization_id=world["org_id"]
        )
        count = await session.scalar(
            select(Notification.id).where(
                Notification.related_entity_id == ann["id"],
                Notification.user_id == seeded_world.parent_a1.id,
            )
        )
    assert count is None
