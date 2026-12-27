"""Communication domain integration tests (DB-backed)."""
from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select

from app.core.config import get_settings
from app.db.rls import set_tenant_context
from app.db.session import async_session_factory
from app.db.types import gen_ulid
from app.modules.announcements.models import AnnouncementRecipient
from app.modules.documents.models import Document
from app.modules.notifications.models import (
    Notification,
    NotificationDelivery,
    NotificationDeliveryAttempt,
)
from app.modules.platform_.models import AuditLog, OutboxEvent
from tests.communication_helpers import build_audience_world, school_auth


async def _publish(client, headers, announcement_id: str, version: int):
    return await client.post(
        f"/api/v1/announcements/{announcement_id}/publish",
        json={"version": version},
        headers=headers,
    )


async def _dispatch_all() -> int:
    """Run outbox dispatcher until no due events remain."""
    from app.workers import outbox_dispatcher

    processed = 0
    for _ in range(6):
        stats = await outbox_dispatcher.run_once()
        processed += stats["processed"]
        if stats["processed"] == 0:
            break
    return processed


async def test_announcement_lifecycle_publish_snapshot_notifications(
    seeded_world, client, migrator_session
):
    world = await build_audience_world(client, seeded_world, migrator_session)
    hdrs = world["headers"]

    create = await client.post(
        "/api/v1/announcements",
        json={
            "title": "Uniform change",
            "body": "New uniform starts Monday.",
            "priority": "HIGH",
            "targets": [{"target_type": "COHORT", "target_id": world["cohort_a"]["id"]}],
        },
        headers=hdrs,
    )
    assert create.status_code == 201, create.text
    ann = create.json()
    assert ann["status"] == "DRAFT"
    assert ann["scheduled_at"] is None

    # Draft edit works.
    edit = await client.patch(
        f"/api/v1/announcements/{ann['id']}",
        json={"title": "Uniform update", "version": ann["version"]},
        headers=hdrs,
    )
    assert edit.status_code == 200, edit.text
    ann = edit.json()

    pub = await _publish(client, hdrs, ann["id"], ann["version"])
    assert pub.status_code == 200, pub.text
    published = pub.json()
    assert published["status"] == "PUBLISHED"
    assert published["published_at"] is not None

    # Recipient snapshot persisted: cohort A student + guardian only.
    recipients = list((await migrator_session.scalars(
        select(AnnouncementRecipient.user_id).where(
            AnnouncementRecipient.announcement_id == ann["id"]
        )
    )).all())
    assert set(recipients) == {seeded_world.student_a1.id, seeded_world.parent_a1.id}

    # Editing after publication is rejected.
    locked = await client.patch(
        f"/api/v1/announcements/{ann['id']}",
        json={"title": "Changed", "version": published["version"]},
        headers=hdrs,
    )
    assert locked.status_code == 400
    assert locked.json()["error"]["code"] == "ANNOUNCEMENT_NOT_EDITABLE"

    # Publish enqueues an outbox event, dispatched to in-app notifications.
    events = list((await migrator_session.scalars(
        select(OutboxEvent).where(OutboxEvent.entity_id == ann["id"])
    )).all())
    assert any(e.event_name == "ANNOUNCEMENT_PUBLISHED" for e in events)

    await _dispatch_all()

    async with async_session_factory() as session, session.begin():
        await set_tenant_context(
            session, school_id=world["school_id"], organization_id=world["org_id"]
        )
        notifications = list((await session.scalars(
            select(Notification).where(
                Notification.related_entity_type == "announcement",
                Notification.related_entity_id == ann["id"],
            )
        )).all())
    assert {n.user_id for n in notifications} == set(recipients)
    assert all(n.type == "ANNOUNCEMENT" and not n.is_read for n in notifications)

    # Re-dispatching duplicate handler work creates no duplicates.
    from app.workers import channels, handlers

    async with async_session_factory() as session, session.begin():
        await set_tenant_context(
            session, school_id=world["school_id"], organization_id=world["org_id"]
        )
        await handlers.handle_announcement_published(
            session,
            {
                "announcement_id": ann["id"],
                "title": "Uniform update",
                "priority": "HIGH",
                "targets": [],
            },
            channels.default_registry,
            {
                "event_id": str(gen_ulid()),
                "organization_id": world["org_id"],
                "school_id": world["school_id"],
            },
        )
        count = await session.scalar(
            select(func.count()).select_from(Notification).where(
                Notification.related_entity_id == ann["id"]
            )
        )
    assert count == 2

    # Audit trail records creation, update, publish.
    audits = list((await migrator_session.scalars(
        select(AuditLog.action).where(AuditLog.entity_id == ann["id"])
    )).all())
    assert "ANNOUNCEMENT_CREATED" in audits
    assert "ANNOUNCEMENT_UPDATED" in audits
    assert "ANNOUNCEMENT_PUBLISHED" in audits

    # Archived announcements are no longer visible in the feed.
    archive = await client.post(
        f"/api/v1/announcements/{ann['id']}/archive",
        json={"version": published["version"]},
        headers=hdrs,
    )
    assert archive.status_code == 200, archive.text
    feed = await client.get(
        "/api/v1/announcements/feed",
        headers=school_auth(seeded_world.parent_a1.id, world["school_id"]),
    )
    assert ann["id"] not in {i["id"] for i in feed.json()["items"]}


async def test_audience_preview_and_validation(seeded_world, client, migrator_session):
    world = await build_audience_world(client, seeded_world, migrator_session)
    hdrs = world["headers"]

    preview = await client.post(
        "/api/v1/announcements/audience/preview",
        json={
            "targets": [
                {"target_type": "COHORT", "target_id": world["cohort_a"]["id"]},
                {"target_type": "ROLE", "target_id": "TEACHER"},
            ]
        },
        headers=hdrs,
    )
    assert preview.status_code == 200, preview.text
    body = preview.json()
    # student + parent + teacher + overlapping_teacher (active in school A)
    assert body["total_recipients"] == 4
    assert body["by_role"]["TEACHER"] == 2
    assert body["by_role"]["STUDENT"] == 1
    assert body["by_role"]["PARENT"] == 1
    # Sample must not expose raw emails.
    assert all("@" not in r["display_name"] or r["display_name"] != "" for r in body["sample_recipients"])
    assert all("email" not in r for r in body["sample_recipients"])

    # Duplicate targets rejected.
    dup = await client.post(
        "/api/v1/announcements/audience/preview",
        json={"targets": [
            {"target_type": "SCHOOL"},
            {"target_type": "SCHOOL"},
        ]},
        headers=hdrs,
    )
    assert dup.status_code == 400
    assert dup.json()["error"]["code"] == "ANNOUNCEMENT_DUPLICATE_TARGET"

    # Platform role is not an allowed audience.
    bad_role = await client.post(
        "/api/v1/announcements/audience/preview",
        json={"targets": [{"target_type": "ROLE", "target_id": "SUPER_ADMIN"}]},
        headers=hdrs,
    )
    assert bad_role.status_code == 400

    # Cross-school target is rejected as not found.
    other_class = await client.post(
        "/api/v1/academic-classes",
        json={"code": "B-X", "name": "B X"},
        headers=school_auth(seeded_world.school_admin_b1.id, seeded_world.school_b1_id),
    )
    assert other_class.status_code == 201, other_class.text
    forged = await client.post(
        "/api/v1/announcements",
        json={
            "title": "Forged",
            "body": "Should fail",
            "targets": [{"target_type": "CLASS", "target_id": other_class.json()["id"]}],
        },
        headers=hdrs,
    )
    assert forged.status_code == 404
    assert forged.json()["error"]["code"] == "ANNOUNCEMENT_TARGET_NOT_FOUND"


async def test_scheduled_announcement_publishes_and_expires(
    seeded_world, client, migrator_session
):
    world = await build_audience_world(client, seeded_world, migrator_session)
    hdrs = world["headers"]

    scheduled_at = datetime.now(UTC) + timedelta(seconds=2)
    create = await client.post(
        "/api/v1/announcements",
        json={
            "title": "Scheduled notice",
            "body": "Will publish automatically.",
            "publish_mode": "SCHEDULED",
            "published_at": scheduled_at.isoformat(),
            "targets": [{"target_type": "SCHOOL"}],
        },
        headers=hdrs,
    )
    assert create.status_code == 201, create.text
    ann = create.json()
    assert ann["status"] == "SCHEDULED"
    assert ann["scheduled_at"] is not None

    # Not visible before due time.
    feed = await client.get(
        "/api/v1/announcements/feed",
        headers=school_auth(seeded_world.parent_a1.id, world["school_id"]),
    )
    assert ann["id"] not in {i["id"] for i in feed.json()["items"]}

    await asyncio.sleep(2.1)
    async with migrator_session.begin():
        await migrator_session.execute(
            OutboxEvent.__table__.update()
            .where(OutboxEvent.event_name == "ANNOUNCEMENT_SCHEDULED")
            .values(next_attempt_at=datetime.now(UTC) - timedelta(seconds=5))
        )

    await _dispatch_all()
    refreshed = await client.get(f"/api/v1/announcements/{ann['id']}", headers=hdrs)
    assert refreshed.json()["status"] == "PUBLISHED"

    # Schedule a second announcement with expiry, then force expiry due.
    expiring = await client.post(
        "/api/v1/announcements",
        json={
            "title": "Expiring notice",
            "body": "Short notice.",
            "expires_at": (datetime.now(UTC) + timedelta(seconds=2)).isoformat(),
            "targets": [{"target_type": "SCHOOL"}],
        },
        headers=hdrs,
    )
    assert expiring.status_code == 201, expiring.text
    exp_ann = expiring.json()
    pub = await _publish(client, hdrs, exp_ann["id"], exp_ann["version"])
    assert pub.status_code == 200, pub.text

    await asyncio.sleep(2.1)
    async with migrator_session.begin():
        await migrator_session.execute(
            OutboxEvent.__table__.update()
            .where(OutboxEvent.event_name == "ANNOUNCEMENT_EXPIRY")
            .values(next_attempt_at=datetime.now(UTC) - timedelta(seconds=5))
        )
    await _dispatch_all()

    expired = await client.get(f"/api/v1/announcements/{exp_ann['id']}", headers=hdrs)
    assert expired.json()["status"] == "EXPIRED"
    # Expired content is hidden from recipient feed.
    feed2 = await client.get(
        "/api/v1/announcements/feed",
        headers=school_auth(seeded_world.parent_a1.id, world["school_id"]),
    )
    assert exp_ann["id"] not in {i["id"] for i in feed2.json()["items"]}


async def test_notification_list_read_and_preferences(seeded_world, client, migrator_session):
    world = await build_audience_world(client, seeded_world, migrator_session)
    hdrs = world["headers"]
    parent_headers = school_auth(seeded_world.parent_a1.id, world["school_id"])

    create = await client.post(
        "/api/v1/announcements",
        json={
            "title": "Notice one",
            "body": "Body one",
            "targets": [{"target_type": "COHORT", "target_id": world["cohort_a"]["id"]}],
        },
        headers=hdrs,
    )
    ann = create.json()
    await _publish(client, hdrs, ann["id"], ann["version"])
    await _dispatch_all()

    unread = await client.get("/api/v1/notifications/unread-count", headers=parent_headers)
    assert unread.status_code == 200
    assert unread.json()["count"] == 1

    listing = await client.get("/api/v1/notifications", headers=parent_headers)
    assert listing.status_code == 200
    items = listing.json()["items"]
    assert len(items) == 1
    notif_id = items[0]["id"]
    assert items[0]["related_entity_type"] == "announcement"
    assert items[0]["related_entity_id"] == ann["id"]

    # Another user cannot mark this notification read.
    student_headers = school_auth(seeded_world.student_a1.id, world["school_id"])
    other = await client.post(
        f"/api/v1/notifications/{notif_id}/read", headers=student_headers
    )
    assert other.status_code == 404

    read = await client.post(f"/api/v1/notifications/{notif_id}/read", headers=parent_headers)
    assert read.status_code == 200
    assert read.json()["is_read"] is True
    assert read.json()["read_at"] is not None

    # Preferences: disable in-app announcements for the parent.
    prefs = await client.get("/api/v1/notifications/preferences", headers=parent_headers)
    assert prefs.status_code == 200
    assert any(
        p["notification_type"] == "ANNOUNCEMENT" and p["channel"] == "INAPP" and p["enabled"]
        for p in prefs.json()["preferences"]
    )
    upd = await client.put(
        "/api/v1/notifications/preferences",
        json={"preferences": [
            {"notification_type": "ANNOUNCEMENT", "channel": "INAPP", "enabled": False}
        ]},
        headers=parent_headers,
    )
    assert upd.status_code == 200, upd.text

    create2 = await client.post(
        "/api/v1/announcements",
        json={
            "title": "Notice two",
            "body": "Body two",
            "targets": [{"target_type": "COHORT", "target_id": world["cohort_a"]["id"]}],
        },
        headers=hdrs,
    )
    ann2 = create2.json()
    await _publish(client, hdrs, ann2["id"], ann2["version"])
    await _dispatch_all()

    listing2 = await client.get("/api/v1/notifications", headers=parent_headers)
    assert all(i["related_entity_id"] != ann2["id"] for i in listing2.json()["items"])
    # Student still receives it.
    student_list = await client.get("/api/v1/notifications", headers=student_headers)
    assert any(i["related_entity_id"] == ann2["id"] for i in student_list.json()["items"])

    audits = list((await migrator_session.scalars(
        select(AuditLog.action).where(AuditLog.entity_type == "notification_preference")
    )).all())
    assert "NOTIFICATION_PREFERENCES_UPDATED" in audits


async def test_announcement_attachments_authorization(
    seeded_world, client, migrator_session, monkeypatch
):
    from app.modules.documents import service as documents_service
    from app.modules.documents.storage import ObjectInfo

    world = await build_audience_world(client, seeded_world, migrator_session)
    hdrs = world["headers"]

    create = await client.post(
        "/api/v1/announcements",
        json={
            "title": "With attachment",
            "body": "See attached.",
            "targets": [{"target_type": "COHORT", "target_id": world["cohort_a"]["id"]}],
        },
        headers=hdrs,
    )
    ann = create.json()

    # Upload URL requires announcement update permission (parents cannot).
    parent_headers = school_auth(seeded_world.parent_a1.id, world["school_id"])
    denied = await client.post(
        f"/api/v1/announcements/{ann['id']}/attachments/upload-url",
        json={"original_filename": "x.pdf", "mime_type": "application/pdf", "file_size": 100},
        headers=parent_headers,
    )
    assert denied.status_code == 403

    upload = await client.post(
        f"/api/v1/announcements/{ann['id']}/attachments/upload-url",
        json={"original_filename": "notice.pdf", "mime_type": "application/pdf", "file_size": 1024},
        headers=hdrs,
    )
    assert upload.status_code == 201, upload.text
    doc_id = upload.json()["id"]

    # Confirm upload (storage HEAD mocked; no network call).
    monkeypatch.setattr(
        documents_service,
        "head_object_info",
        lambda key, timeout=10.0: ObjectInfo(size_bytes=1024, content_type="application/pdf", etag="e"),
    )
    monkeypatch.setattr(documents_service, "get_object_bytes", lambda key: b"")
    confirm = await client.post(
        f"/api/v1/announcements/{ann['id']}/attachments/{doc_id}/confirm",
        headers=hdrs,
    )
    assert confirm.status_code == 200, confirm.text
    assert confirm.json()["status"] == "CONFIRMED"

    # Publish, then recipient can list and download.
    pub = await _publish(client, hdrs, ann["id"], ann["version"])
    assert pub.status_code == 200, pub.text
    listed = await client.get(
        f"/api/v1/announcements/{ann['id']}/attachments", headers=parent_headers
    )
    assert listed.status_code == 200, listed.text
    assert [d["id"] for d in listed.json()] == [doc_id]

    download = await client.get(
        f"/api/v1/announcements/{ann['id']}/attachments/{doc_id}/download-url",
        headers=parent_headers,
    )
    assert download.status_code == 200, download.text
    assert "download_url" in download.json()

    # A user from another school cannot list or download.
    other_headers = school_auth(seeded_world.school_admin_b1.id, seeded_world.school_b1_id)
    cross_list = await client.get(
        f"/api/v1/announcements/{ann['id']}/attachments", headers=other_headers
    )
    assert cross_list.status_code == 404
    cross_dl = await client.get(
        f"/api/v1/announcements/{ann['id']}/attachments/{doc_id}/download-url",
        headers=other_headers,
    )
    assert cross_dl.status_code == 404

    # Non-recipient teacher in the same school cannot view the announcement attachment.
    teacher_headers = school_auth(seeded_world.teacher_a1.id, world["school_id"])
    teacher_list = await client.get(
        f"/api/v1/announcements/{ann['id']}/attachments", headers=teacher_headers
    )
    assert teacher_list.status_code == 404


async def test_delivery_worker_retry_dead_letter_and_isolation(
    seeded_world, client, migrator_session, monkeypatch
):
    from app.workers import delivery_worker
    from app.workers.providers import ProviderError

    world = await build_audience_world(client, seeded_world, migrator_session)
    hdrs = world["headers"]
    settings = get_settings()
    monkeypatch.setattr(settings, "email_provider_url", "https://mail.test/send")
    monkeypatch.setattr(settings, "email_provider_api_key", "test-key")
    monkeypatch.setattr(settings, "delivery_max_attempts", 2)
    for uid in (seeded_world.parent_a1.id, seeded_world.student_a1.id):
        pref = await client.put(
            "/api/v1/notifications/preferences",
            json={"preferences": [
                {"notification_type": "ANNOUNCEMENT", "channel": "EMAIL", "enabled": True}
            ]},
            headers=school_auth(uid, world["school_id"]),
        )
        assert pref.status_code == 200, pref.text

    create = await client.post(
        "/api/v1/announcements",
        json={
            "title": "Delivery notice",
            "body": "Check email",
            "priority": "URGENT",
            "targets": [{"target_type": "COHORT", "target_id": world["cohort_a"]["id"]}],
        },
        headers=hdrs,
    )
    ann = create.json()
    pub = await _publish(client, hdrs, ann["id"], ann["version"])
    assert pub.status_code == 200, pub.text
    await _dispatch_all()

    async with async_session_factory() as session, session.begin():
        await set_tenant_context(
            session, school_id=world["school_id"], organization_id=world["org_id"]
        )
        deliveries = list((await session.scalars(
            select(NotificationDelivery).where(
                NotificationDelivery.related_entity_id == ann["id"]
            )
        )).all())
    assert len(deliveries) == 2  # student + parent
    assert all(d.channel == "EMAIL" for d in deliveries)
    assert all(d.status == "PENDING" for d in deliveries)

    class FailingProvider:
        name = "email"
        channel = "EMAIL"

        def is_configured(self) -> bool:
            return True

        async def send(self, message):
            raise ProviderError("provider down", status_code=503)

    stats = await delivery_worker.run_once(providers={"EMAIL": FailingProvider()})
    assert stats["claimed"] == 2
    assert stats["retried"] == 2

    async with async_session_factory() as session, session.begin():
        await set_tenant_context(
            session, school_id=world["school_id"], organization_id=world["org_id"]
        )
        rows = list((await session.scalars(
            select(NotificationDelivery).where(
                NotificationDelivery.related_entity_id == ann["id"]
            )
        )).all())
        attempts = int((await session.scalar(
            select(func.count()).select_from(NotificationDeliveryAttempt)
        )) or 0)
    assert all(d.status == "RETRYING" for d in rows)
    assert all(d.attempts == 1 for d in rows)
    assert all(d.next_attempt_at is not None for d in rows)
    assert attempts == 2

    # Announcement and notifications stay intact after provider failure.
    ann_check = await client.get(f"/api/v1/announcements/{ann['id']}", headers=hdrs)
    assert ann_check.json()["status"] == "PUBLISHED"
    async with async_session_factory() as session, session.begin():
        await set_tenant_context(
            session, school_id=world["school_id"], organization_id=world["org_id"]
        )
        notification_count = await session.scalar(
            select(func.count()).select_from(Notification).where(
                Notification.related_entity_id == ann["id"]
            )
        )
    assert notification_count == 2

    # Make due again; second failure dead-letters after max_attempts=2.
    async with migrator_session.begin():
        await migrator_session.execute(
            NotificationDelivery.__table__.update()
            .where(NotificationDelivery.related_entity_id == ann["id"])
            .values(next_attempt_at=datetime.now(UTC) - timedelta(seconds=5))
        )
    stats2 = await delivery_worker.run_once(providers={"EMAIL": FailingProvider()})
    assert stats2["dead"] == 2
    async with async_session_factory() as session, session.begin():
        await set_tenant_context(
            session, school_id=world["school_id"], organization_id=world["org_id"]
        )
        rows2 = list((await session.scalars(
            select(NotificationDelivery).where(
                NotificationDelivery.related_entity_id == ann["id"]
            )
        )).all())
    assert all(d.status == "DEAD_LETTERED" for d in rows2)
    assert all(d.next_attempt_at is None for d in rows2)


async def test_delivery_worker_success_and_provider_not_configured(
    seeded_world, client, migrator_session, monkeypatch
):
    from app.workers import delivery_worker
    from app.workers.providers import DeliveryResult

    world = await build_audience_world(client, seeded_world, migrator_session)
    hdrs = world["headers"]
    settings = get_settings()
    monkeypatch.setattr(settings, "email_provider_url", "https://mail.test/send")
    monkeypatch.setattr(settings, "email_provider_api_key", "test-key")
    for uid in (seeded_world.parent_a1.id, seeded_world.student_a1.id):
        await client.put(
            "/api/v1/notifications/preferences",
            json={"preferences": [
                {"notification_type": "ANNOUNCEMENT", "channel": "EMAIL", "enabled": True}
            ]},
            headers=school_auth(uid, world["school_id"]),
        )

    create = await client.post(
        "/api/v1/announcements",
        json={
            "title": "Success notice",
            "body": "Hello",
            "targets": [{"target_type": "COHORT", "target_id": world["cohort_a"]["id"]}],
        },
        headers=hdrs,
    )
    ann = create.json()
    await _publish(client, hdrs, ann["id"], ann["version"])
    await _dispatch_all()

    class OkProvider:
        name = "email"
        channel = "EMAIL"

        def is_configured(self) -> bool:
            return True

        async def send(self, message):
            assert message.to
            return DeliveryResult(provider_name="email", message_id="m1", http_status=200)

    stats = await delivery_worker.run_once(providers={"EMAIL": OkProvider()})
    assert stats["sent"] == 2

    async with async_session_factory() as session, session.begin():
        await set_tenant_context(
            session, school_id=world["school_id"], organization_id=world["org_id"]
        )
        rows = list((await session.scalars(
            select(NotificationDelivery).where(
                NotificationDelivery.related_entity_id == ann["id"]
            )
        )).all())
    assert all(d.status == "SENT" and d.sent_at is not None for d in rows)

    # Provider missing -> SKIPPED, not retried.
    async with migrator_session.begin():
        delivery = await migrator_session.scalar(
            select(NotificationDelivery).where(
                NotificationDelivery.related_entity_id == ann["id"]
            )
        )
        delivery.status = "PENDING"
        delivery.next_attempt_at = datetime.now(UTC) - timedelta(seconds=1)
        delivery.sent_at = None
    stats2 = await delivery_worker.run_once(providers={})
    assert stats2["claimed"] >= 1
    async with async_session_factory() as session, session.begin():
        await set_tenant_context(
            session, school_id=world["school_id"], organization_id=world["org_id"]
        )
        skipped = await session.scalar(
            select(NotificationDelivery.status).where(
                NotificationDelivery.id == delivery.id
            )
        )
    assert skipped == "SKIPPED"

    # Legacy document rows for announcement are protected by RLS.
    async with async_session_factory() as session, session.begin():
        await set_tenant_context(
            session, school_id=seeded_world.school_b1_id, organization_id=seeded_world.org_b_id
        )
        count = await session.scalar(
            select(func.count()).select_from(Document).where(
                Document.entity_type == "ANNOUNCEMENT"
            )
        )
    assert count == 0
