"""Unit test for worker tenant-context isolation."""
from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock

from app.workers import outbox_dispatcher


async def test_process_event_binds_and_clears_context(monkeypatch) -> None:
    calls: list[tuple[str, object]] = []

    async def record(name: str):
        async def _record(session, **kwargs):
            calls.append((name, kwargs))

        return _record

    async def handler(session, payload, channels, envelope):
        calls.append(("handler", envelope))
        return 1

    monkeypatch.setattr(outbox_dispatcher, "set_principal_context", await record("principal"))
    monkeypatch.setattr(outbox_dispatcher, "set_tenant_context", await record("tenant"))
    monkeypatch.setattr(outbox_dispatcher, "clear_principal_identity", await record("clear"))
    monkeypatch.setitem(outbox_dispatcher.HANDLERS, "TEST_EVENT", handler)

    event = SimpleNamespace(
        id="event-1",
        event_name="TEST_EVENT",
        organization_id="org-1",
        school_id="school-1",
        entity_type="test",
        entity_id="entity-1",
        actor_user_id="user-1",
        payload={},
        status="PENDING",
        attempts=0,
        last_error=None,
        locked_by=None,
        locked_at=None,
        processed_at=None,
        next_attempt_at=None,
    )
    session = SimpleNamespace(flush=AsyncMock())

    await outbox_dispatcher._process_event(session, event)

    assert [name for name, _ in calls] == ["principal", "tenant", "clear", "handler"]
    assert calls[0][1]["user_id"] == "user-1"
    assert calls[1][1] == {"organization_id": "org-1", "school_id": "school-1"}
