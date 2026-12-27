"""Concurrency tests for announcement publication and delivery."""
from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select

from app.db.types import gen_ulid
from app.modules.notifications.models import (
    Notification,
    NotificationDelivery,
)
from tests.communication_helpers import build_audience_world


async def _create_draft(client, hdrs, cohort_id: str) -> dict:
    resp = await client.post(
        "/api/v1/announcements",
        json={
            "title": "Race notice",
            "body": "Race body",
            "targets": [{"target_type": "COHORT", "target_id": cohort_id}],
        },
        headers=hdrs,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


async def test_concurrent_publish_same_version_only_one_wins(
    seeded_world, client, migrator_session
):
    world = await build_audience_world(client, seeded_world, migrator_session)
    hdrs = world["headers"]
    ann = await _create_draft(client, hdrs, world["cohort_a"]["id"])

    payload = {"version": ann["version"]}
    r1, r2 = await asyncio.gather(
        client.post(f"/api/v1/announcements/{ann['id']}/publish", json=payload, headers=hdrs),
        client.post(f"/api/v1/announcements/{ann['id']}/publish", json=payload, headers=hdrs),
    )
    codes = sorted([r1.status_code, r2.status_code])
    assert codes == [200, 409], (r1.text, r2.text)
    conflict = r1 if r1.status_code == 409 else r2
    assert conflict.json()["error"]["code"] == "STALE_RESOURCE"

    # Exactly one recipient snapshot and one publish outbox event exist.
    from app.modules.announcements.models import AnnouncementRecipient
    from app.modules.platform_.models import OutboxEvent

    snapshots = int((await migrator_session.scalar(
        select(func.count()).select_from(AnnouncementRecipient).where(
            AnnouncementRecipient.announcement_id == ann["id"]
        )
    )) or 0)
    assert snapshots == 2
    events = int((await migrator_session.scalar(
        select(func.count()).select_from(OutboxEvent).where(
            OutboxEvent.entity_id == ann["id"],
            OutboxEvent.event_name == "ANNOUNCEMENT_PUBLISHED",
        )
    )) or 0)
    assert events == 1


async def test_concurrent_schedule_same_version_only_one_wins(
    seeded_world, client, migrator_session
):
    world = await build_audience_world(client, seeded_world, migrator_session)
    hdrs = world["headers"]
    ann = await _create_draft(client, hdrs, world["cohort_a"]["id"])
    when = (datetime.now(UTC) + timedelta(days=1)).isoformat()
    payload = {"scheduled_at": when, "version": ann["version"]}

    r1, r2 = await asyncio.gather(
        client.post(f"/api/v1/announcements/{ann['id']}/schedule", json=payload, headers=hdrs),
        client.post(f"/api/v1/announcements/{ann['id']}/schedule", json=payload, headers=hdrs),
    )
    codes = sorted([r1.status_code, r2.status_code])
    assert codes == [200, 409], (r1.text, r2.text)

    from app.modules.platform_.models import OutboxEvent

    events = int((await migrator_session.scalar(
        select(func.count()).select_from(OutboxEvent).where(
            OutboxEvent.entity_id == ann["id"],
            OutboxEvent.event_name == "ANNOUNCEMENT_SCHEDULED",
        )
    )) or 0)
    assert events == 1


async def test_concurrent_outbox_dispatch_no_duplicate_notifications(
    seeded_world, client, migrator_session
):
    world = await build_audience_world(client, seeded_world, migrator_session)
    hdrs = world["headers"]
    ann = await _create_draft(client, hdrs, world["cohort_a"]["id"])
    pub = await client.post(
        f"/api/v1/announcements/{ann['id']}/publish",
        json={"version": ann["version"]},
        headers=hdrs,
    )
    assert pub.status_code == 200, pub.text

    from app.workers import outbox_dispatcher

    await asyncio.gather(outbox_dispatcher.run_once(), outbox_dispatcher.run_once())
    # Drain any remaining events (e.g. one claim won, the other skipped).
    for _ in range(3):
        stats = await outbox_dispatcher.run_once()
        if stats["processed"] == 0:
            break

    count = int((await migrator_session.scalar(
        select(func.count()).select_from(Notification).where(
            Notification.related_entity_id == ann["id"]
        )
    )) or 0)
    assert count == 2


async def test_concurrent_delivery_claim_processes_once(
    seeded_world, client, migrator_session
):
    world = await build_audience_world(client, seeded_world, migrator_session)
    delivery_id = gen_ulid()
    async with migrator_session.begin():
        migrator_session.add(
            NotificationDelivery(
                id=delivery_id,
                user_id=seeded_world.parent_a1.id,
                organization_id=world["org_id"],
                school_id=world["school_id"],
                channel="EMAIL",
                notification_type="ANNOUNCEMENT",
                title="Race delivery",
                body="Body",
                idempotency_key=f"race:{delivery_id}:EMAIL",
                status="PENDING",
                attempts=0,
                max_attempts=3,
                next_attempt_at=datetime.now(UTC) - timedelta(seconds=1),
            )
        )

    from app.workers import delivery_worker
    from app.workers.providers import DeliveryResult

    calls = {"count": 0}

    class SlowProvider:
        name = "email"
        channel = "EMAIL"

        def is_configured(self) -> bool:
            return True

        async def send(self, message):
            calls["count"] += 1
            await asyncio.sleep(0.1)
            return DeliveryResult(provider_name="email", message_id="m-race", http_status=200)

    s1, s2 = await asyncio.gather(
        delivery_worker.run_once(providers={"EMAIL": SlowProvider()}),
        delivery_worker.run_once(providers={"EMAIL": SlowProvider()}),
    )
    assert calls["count"] == 1
    assert s1["claimed"] + s2["claimed"] == 1
    assert s1["sent"] + s2["sent"] == 1

    final = await migrator_session.scalar(
        select(NotificationDelivery.status).where(NotificationDelivery.id == delivery_id)
    )
    assert final == "SENT"
