"""DB-backed worker tenant-context isolation tests."""
from __future__ import annotations

from types import SimpleNamespace

from sqlalchemy import select

from app.core.security import create_access_token


def auth(user_id: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(user_id)}"}


def school_auth(user_id: str, school_id: str) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {create_access_token(user_id)}",
        "X-School-ID": school_id,
    }


async def _create_student(client, user_id: str, school_id: str, admission_number: str) -> dict:
    person_resp = await client.post(
        "/api/v1/persons",
        json={"first_name": "Worker", "last_name": "Isolation"},
        headers=auth(user_id),
    )
    assert person_resp.status_code == 201, person_resp.text
    person = person_resp.json()
    resp = await client.post(
        "/api/v1/students",
        json={
            "person_id": person["id"],
            "admission_number": admission_number,
            "admission_date": "2024-01-15",
        },
        headers=school_auth(user_id, school_id),
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def _event(event_name: str, organization_id: str, school_id: str, actor_user_id: str) -> SimpleNamespace:
    return SimpleNamespace(
        id=f"event-{school_id}",
        event_name=event_name,
        organization_id=organization_id,
        school_id=school_id,
        entity_type="test",
        entity_id=f"entity-{school_id}",
        actor_user_id=actor_user_id,
        payload={},
        status="PENDING",
        attempts=0,
        last_error=None,
        locked_by=None,
        locked_at=None,
        processed_at=None,
        next_attempt_at=None,
    )


async def test_worker_handler_reads_only_event_tenant_rows(seeded_world, client, monkeypatch):
    from app.db.session import async_session_factory
    from app.modules.students.models import Student
    from app.workers import outbox_dispatcher

    a_student = await _create_student(
        client,
        seeded_world.school_admin_a1.id,
        seeded_world.school_a1_id,
        "WORKER-A1",
    )
    b_student = await _create_student(
        client,
        seeded_world.school_admin_b1.id,
        seeded_world.school_b1_id,
        "WORKER-B1",
    )

    observed: list[list[str]] = []

    async def handler(session, payload, channels, envelope):
        ids = list((await session.scalars(select(Student.id))).all())
        observed.append(ids)
        return 1

    monkeypatch.setitem(outbox_dispatcher.HANDLERS, "TEST_WORKER_EVENT", handler)

    async with async_session_factory() as session, session.begin():
        event_a = _event(
            "TEST_WORKER_EVENT",
            seeded_world.org_a_id,
            seeded_world.school_a1_id,
            seeded_world.school_admin_a1.id,
        )
        event_b = _event(
            "TEST_WORKER_EVENT",
            seeded_world.org_b_id,
            seeded_world.school_b1_id,
            seeded_world.school_admin_b1.id,
        )
        await outbox_dispatcher._process_event(session, event_a)
        await outbox_dispatcher._process_event(session, event_b)

    assert event_a.status == "SENT"
    assert event_b.status == "SENT"
    assert observed == [[a_student["id"]], [b_student["id"]]]
