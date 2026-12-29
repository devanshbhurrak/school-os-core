"""Phase 8 security, event-trigger, action and concurrency integration tests."""
from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import DBAPIError

from app.core.security import create_access_token
from app.db.rls import set_tenant_context
from app.db.session import async_session_factory
from app.db.types import gen_ulid
from app.modules.automation import executor
from app.modules.automation.models import Automation, AutomationRun
from app.modules.notifications.models import Notification
from app.modules.platform_.models import AuditLog, OutboxEvent


def auth(user_id: str, school_id: str | None = None) -> dict[str, str]:
    headers = {"Authorization": f"Bearer {create_access_token(user_id)}"}
    if school_id:
        headers["X-School-ID"] = school_id
    return headers


def _low_stock_payload(name: str) -> dict:
    return {
        "name": name,
        "automation_type": "LOW_STOCK_ALERT",
        "trigger_type": "SCHEDULED",
        "schedule_frequency": "DAILY",
        "schedule_time": "09:00",
        "conditions": {"min_low_stock_items": 0},
        "action_config": {"recipient_roles": ["SCHOOL_ADMIN"]},
    }


async def _create_active_low_stock(client, headers, name: str) -> dict:
    created = await client.post(
        "/api/v1/automations", json=_low_stock_payload(name), headers=headers
    )
    assert created.status_code == 201, created.text
    automation = created.json()
    activated = await client.post(
        f"/api/v1/automations/{automation['id']}/activate",
        json={"version": automation["version"]},
        headers=headers,
    )
    assert activated.status_code == 200, activated.text
    return activated.json()


async def test_phase8_tables_enforce_fail_closed_rls(seeded_world, client, migrator_session):
    headers_a = auth(seeded_world.school_admin_a1.id, seeded_world.school_a1_id)
    headers_b = auth(seeded_world.school_admin_b1.id, seeded_world.school_b1_id)

    created_a = await client.post(
        "/api/v1/automations",
        json=_low_stock_payload("RLS A"),
        headers=headers_a,
    )
    assert created_a.status_code == 201, created_a.text
    created_b = await client.post(
        "/api/v1/automations",
        json=_low_stock_payload("RLS B"),
        headers=headers_b,
    )
    assert created_b.status_code == 201, created_b.text
    a_id = created_a.json()["id"]
    b_id = created_b.json()["id"]

    async with async_session_factory() as session, session.begin():
        await set_tenant_context(session, school_id=None, organization_id=None)
        assert await session.scalar(select(func.count()).select_from(Automation)) == 0
        assert await session.scalar(select(func.count()).select_from(AutomationRun)) == 0

    async with async_session_factory() as session, session.begin():
        await set_tenant_context(
            session,
            school_id=seeded_world.school_b1_id,
            organization_id=seeded_world.org_b_id,
        )
        assert await session.scalar(
            select(func.count()).select_from(Automation).where(Automation.school_id == seeded_world.school_a1_id)
        ) == 0
        visible = set((await session.scalars(select(Automation.id))).all())
        assert visible == {b_id}

        updated = await session.execute(
            update(Automation)
            .where(Automation.id == a_id)
            .values(name="Cross-school update")
        )
        assert updated.rowcount == 0
        deleted = await session.execute(delete(Automation).where(Automation.id == a_id))
        assert deleted.rowcount == 0

        rogue = Automation(
            id=gen_ulid(),
            school_id=seeded_world.school_a1_id,
            organization_id=seeded_world.org_a_id,
            name="Cross-school insert",
            automation_type="LOW_STOCK_ALERT",
            trigger_type="SCHEDULED",
            schedule_frequency="DAILY",
            schedule_time="09:00",
            status="DRAFT",
            conditions={},
            action_config={},
        )
        with pytest.raises(DBAPIError):
            async with session.begin_nested():
                session.add(rogue)
                await session.flush()

    # The attempted cross-school update/delete did not change the row.
    async with async_session_factory() as session, session.begin():
        await set_tenant_context(
            session,
            school_id=seeded_world.school_a1_id,
            organization_id=seeded_world.org_a_id,
        )
        row = await session.scalar(select(Automation).where(Automation.id == a_id))
        assert row is not None
        assert row.name == "RLS A"


async def test_export_download_requires_permission_and_school_scope(seeded_world, client):
    headers_a = auth(seeded_world.school_admin_a1.id, seeded_world.school_a1_id)
    headers_b = auth(seeded_world.school_admin_b1.id, seeded_world.school_b1_id)
    teacher_headers = auth(seeded_world.teacher_a1.id, seeded_world.school_a1_id)

    export = await client.post(
        "/api/v1/intelligence/reports/export",
        json={"report_key": "attendance_summary"},
        headers=headers_a,
    )
    assert export.status_code == 201, export.text
    job_id = export.json()["id"]

    cross_download = await client.get(
        f"/api/v1/reports/jobs/{job_id}/download", headers=headers_b
    )
    assert cross_download.status_code == 404, cross_download.text

    teacher_report = await client.get("/api/v1/intelligence/reports/attendance_summary", headers=teacher_headers)
    assert teacher_report.status_code == 403
    teacher_export = await client.post(
        "/api/v1/intelligence/reports/export",
        json={"report_key": "attendance_summary"},
        headers=teacher_headers,
    )
    assert teacher_export.status_code == 403
    teacher_download = await client.get(
        f"/api/v1/reports/jobs/{job_id}/download", headers=teacher_headers
    )
    assert teacher_download.status_code == 403


async def test_event_automation_runs_once_and_records_skip(seeded_world, client):
    headers = auth(seeded_world.school_admin_a1.id, seeded_world.school_a1_id)
    created = await client.post(
        "/api/v1/automations",
        json={
            "name": "Attendance exception E2E",
            "automation_type": "ATTENDANCE_EXCEPTION_ALERT",
            "trigger_type": "EVENT",
            "event_name": "ATTENDANCE_SUBMITTED",
            "conditions": {"absent_count_gte": 1},
            "action_config": {"recipient_roles": ["SCHOOL_ADMIN"]},
        },
        headers=headers,
    )
    assert created.status_code == 201, created.text
    automation = created.json()
    activated = await client.post(
        f"/api/v1/automations/{automation['id']}/activate",
        json={"version": automation["version"]},
        headers=headers,
    )
    assert activated.status_code == 200, activated.text
    assert activated.json()["next_run_at"] is None

    event_id = gen_ulid()
    envelope = {
        "event_id": event_id,
        "event_name": "ATTENDANCE_SUBMITTED",
        "organization_id": seeded_world.org_a_id,
        "school_id": seeded_world.school_a1_id,
    }
    payload = {"session_id": gen_ulid(), "cohort_id": gen_ulid()}

    async with async_session_factory() as session, session.begin():
        await set_tenant_context(
            session,
            school_id=seeded_world.school_a1_id,
            organization_id=seeded_world.org_a_id,
        )
        assert (
            await executor.process_event_trigger(
                session,
                event_name="ATTENDANCE_SUBMITTED",
                payload=payload,
                envelope=envelope,
            )
            == 0
        )
        assert (
            await executor.process_event_trigger(
                session,
                event_name="ATTENDANCE_SUBMITTED",
                payload=payload,
                envelope=envelope,
            )
            == 0
        )

    async with async_session_factory() as session, session.begin():
        await set_tenant_context(
            session,
            school_id=seeded_world.school_a1_id,
            organization_id=seeded_world.org_a_id,
        )
        runs = list(
            (
                await session.scalars(
                    select(AutomationRun).where(
                        AutomationRun.automation_id == automation["id"]
                    )
                )
            ).all()
        )
        assert len(runs) == 1
        assert runs[0].status == "SKIPPED"
        assert runs[0].result_summary.get("reason") == "session_not_found"
        audit_count = await session.scalar(
            select(func.count())
            .select_from(AuditLog)
            .where(
                AuditLog.action == "AUTOMATION_EXECUTED",
                AuditLog.entity_id == automation["id"],
            )
        )
        assert audit_count == 1


async def test_scheduled_action_notifies_recipients_and_advances_schedule(
    seeded_world, client
):
    headers = auth(seeded_world.school_admin_a1.id, seeded_world.school_a1_id)
    automation = await _create_active_low_stock(client, headers, "Low stock notify")
    automation_id = automation["id"]
    # Simulate a due occurrence that the worker picked up after its scheduled
    # time, not an early manual call before the next run.
    scheduled_for = datetime.now(UTC) - timedelta(minutes=1)
    occurrence_key = scheduled_for.isoformat()

    async with async_session_factory() as session, session.begin():
        await set_tenant_context(
            session,
            school_id=seeded_world.school_a1_id,
            organization_id=seeded_world.org_a_id,
        )
        row = await session.scalar(select(Automation).where(Automation.id == automation_id))
        assert row is not None
        row.next_run_at = scheduled_for

    async with async_session_factory() as session, session.begin():
        await set_tenant_context(
            session,
            school_id=seeded_world.school_a1_id,
            organization_id=seeded_world.org_a_id,
        )
        row = await session.scalar(select(Automation).where(Automation.id == automation_id))
        assert row is not None
        recipients = await executor.handle_scheduled_event(
            session,
            {
                "automation_id": automation_id,
                "occurrence_key": occurrence_key,
                "scheduled_for": occurrence_key,
            },
            {
                "event_id": gen_ulid(),
                "organization_id": seeded_world.org_a_id,
                "school_id": seeded_world.school_a1_id,
                "attempt": 1,
            },
        )
        assert recipients >= 1
        assert row.next_run_at is not None
        assert row.next_run_at.astimezone(UTC) > scheduled_for

    async with async_session_factory() as session, session.begin():
        await set_tenant_context(
            session,
            school_id=seeded_world.school_a1_id,
            organization_id=seeded_world.org_a_id,
        )
        run = await session.scalar(
            select(AutomationRun).where(AutomationRun.automation_id == automation_id)
        )
        assert run is not None
        assert run.status == "SUCCEEDED"
        assert run.result_summary.get("recipients") >= 1
        notifications = int(
            await session.scalar(
                select(func.count())
                .select_from(Notification)
                .where(
                    Notification.school_id == seeded_world.school_a1_id,
                    Notification.type == "AUTOMATION",
                )
            )
            or 0
        )
        assert notifications >= 1
        scheduled_events = int(
            await session.scalar(
                select(func.count())
                .select_from(OutboxEvent)
                .where(
                    OutboxEvent.event_name == "AUTOMATION_SCHEDULED",
                    OutboxEvent.school_id == seeded_world.school_a1_id,
                )
            )
            or 0
        )
        assert scheduled_events >= 2

        # Replaying the old occurrence is a stale no-op.
        row = await session.scalar(select(Automation).where(Automation.id == automation_id))
        assert row is not None
        replay = await executor.handle_scheduled_event(
            session,
            {
                "automation_id": automation_id,
                "occurrence_key": occurrence_key,
                "scheduled_for": occurrence_key,
            },
            {
                "event_id": gen_ulid(),
                "organization_id": seeded_world.org_a_id,
                "school_id": seeded_world.school_a1_id,
                "attempt": 1,
            },
        )
        assert replay == 0


async def test_concurrent_scheduled_execution_creates_one_run_and_notification(
    seeded_world, client
):
    headers = auth(seeded_world.school_admin_a1.id, seeded_world.school_a1_id)
    automation = await _create_active_low_stock(client, headers, "Concurrent low stock")
    automation_id = automation["id"]
    next_run = automation["next_run_at"]
    occurrence_key = datetime.fromisoformat(next_run).astimezone(UTC).isoformat()

    async def worker() -> int:
        async with async_session_factory() as session, session.begin():
            await set_tenant_context(
                session,
                school_id=seeded_world.school_a1_id,
                organization_id=seeded_world.org_a_id,
            )
            row = await session.scalar(
                select(Automation).where(Automation.id == automation_id)
            )
            assert row is not None
            return await executor._execute_once(
                session,
                row,
                trigger_type="SCHEDULED",
                occurrence_key=occurrence_key,
                scheduled_for=datetime.fromisoformat(next_run).astimezone(UTC),
            )

    results = await asyncio.gather(worker(), worker())
    assert sum(1 for result in results if result > 0) == 1
    assert sorted(results)[0] == 0

    async with async_session_factory() as session, session.begin():
        await set_tenant_context(
            session,
            school_id=seeded_world.school_a1_id,
            organization_id=seeded_world.org_a_id,
        )
        run_count = int(
            await session.scalar(
                select(func.count())
                .select_from(AutomationRun)
                .where(AutomationRun.automation_id == automation_id)
            )
            or 0
        )
        assert run_count == 1
        run = await session.scalar(
            select(AutomationRun).where(AutomationRun.automation_id == automation_id)
        )
        assert run is not None
        assert run.status == "SUCCEEDED"
        assert run.attempts == 1
        notification_count = int(
            await session.scalar(
                select(func.count())
                .select_from(Notification)
                .where(
                    Notification.school_id == seeded_world.school_a1_id,
                    Notification.type == "AUTOMATION",
                )
            )
            or 0
        )
        assert notification_count == 1
