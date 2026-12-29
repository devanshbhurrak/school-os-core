"""DB-backed outbox dispatcher reliability tests.

Covers permanent dead-lettering, unknown-event handling and missing tenant
context. These tests require the disposable PostgreSQL integration database.
"""
from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select

from app.core.config import get_settings
from app.modules.platform_.models import OutboxEvent
from app.modules.students.models import Student
from app.workers import outbox_dispatcher


def _event(
    *,
    event_name: str = "TEST_RELIABILITY_EVENT",
    status: str = "PENDING",
    attempts: int = 0,
    next_attempt_at: datetime | None = None,
    organization_id: str | None = None,
    school_id: str | None = None,
) -> OutboxEvent:
    return OutboxEvent(
        event_name=event_name,
        status=status,
        attempts=attempts,
        next_attempt_at=next_attempt_at,
        organization_id=organization_id,
        school_id=school_id,
        payload={},
    )


async def test_dead_lettered_events_are_not_reclaimed(seeded_world, migrator_session):
    max_attempts = get_settings().outbox_max_attempts
    async with migrator_session.begin():
        dead = _event(
            event_name="TEST_DEAD_LETTER",
            status="FAILED",
            attempts=max_attempts,
            next_attempt_at=None,
        )
        retryable = _event(
            event_name="TEST_RETRYABLE",
            status="FAILED",
            attempts=1,
            next_attempt_at=datetime.now(UTC) - timedelta(seconds=1),
        )
        pending = _event(event_name="TEST_PENDING")
        migrator_session.add_all([dead, retryable, pending])
        await migrator_session.flush()

        claimed = await outbox_dispatcher._fetch_due_events(migrator_session, 10)
        claimed_ids = {event.id for event in claimed}
        assert dead.id not in claimed_ids
        assert retryable.id in claimed_ids
        assert pending.id in claimed_ids


async def test_unknown_event_dead_letters_at_max_attempts(seeded_world):
    from app.db.session import async_session_factory

    max_attempts = get_settings().outbox_max_attempts
    async with async_session_factory() as session, session.begin():
        event = _event(
            event_name="TEST_EVENT_WITHOUT_HANDLER",
            attempts=max_attempts - 1,
        )
        session.add(event)
        await session.flush()

        await outbox_dispatcher._process_event(session, event)
        assert event.status == "FAILED"
        assert event.attempts == max_attempts
        assert event.next_attempt_at is None
        assert "No handler registered" in (event.last_error or "")

        claimed = await outbox_dispatcher._fetch_due_events(session, 10)
        assert event.id not in {item.id for item in claimed}


async def test_handler_failure_dead_letters_at_max_attempts(seeded_world, monkeypatch):
    from app.db.session import async_session_factory

    async def failing_handler(session, payload, channels, envelope):
        raise RuntimeError("deterministic failure")

    monkeypatch.setitem(outbox_dispatcher.HANDLERS, "TEST_ALWAYS_FAILS", failing_handler)
    max_attempts = get_settings().outbox_max_attempts
    async with async_session_factory() as session, session.begin():
        event = _event(event_name="TEST_ALWAYS_FAILS", attempts=max_attempts - 1)
        session.add(event)
        await session.flush()

        await outbox_dispatcher._process_event(session, event)
        assert event.status == "FAILED"
        assert event.attempts == max_attempts
        assert event.next_attempt_at is None
        assert "RuntimeError" in (event.last_error or "")

        claimed = await outbox_dispatcher._fetch_due_events(session, 10)
        assert event.id not in {item.id for item in claimed}


async def test_missing_worker_tenant_context_reads_no_tenant_rows(seeded_world, monkeypatch):
    from app.db.session import async_session_factory

    observed: list[int] = []

    async def counting_handler(session, payload, channels, envelope):
        count = await session.scalar(select(func.count()).select_from(Student))
        observed.append(int(count or 0))
        return 0

    monkeypatch.setitem(outbox_dispatcher.HANDLERS, "TEST_NO_TENANT", counting_handler)
    async with async_session_factory() as session, session.begin():
        event = _event(event_name="TEST_NO_TENANT")
        session.add(event)
        await session.flush()

        await outbox_dispatcher._process_event(session, event)
        assert event.status == "SENT"

    assert observed == [0]
