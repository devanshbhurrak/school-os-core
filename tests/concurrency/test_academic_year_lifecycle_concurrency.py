"""Concurrency tests for the academic-year lifecycle (Phase 3).

Verifies persisted database state, not only HTTP status codes.
"""
from __future__ import annotations

import asyncio

from sqlalchemy import func, select

from app.core.security import create_access_token
from app.modules.academic.models import AcademicYear
from app.modules.platform_.models import AuditLog


def school_auth(user_id: str, school_id: str) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {create_access_token(user_id)}",
        "X-School-ID": school_id,
    }


async def _create_year(client, user_id: str, school_id: str, code: str, start: str, end: str) -> dict:
    resp = await client.post(
        "/api/v1/academic-years",
        json={"code": code, "name": f"Year {code}", "start_date": start, "end_date": end},
        headers=school_auth(user_id, school_id),
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


async def _active(client, year: dict, user_id: str, school_id: str) -> dict:
    resp = await client.post(
        f"/api/v1/academic-years/{year['id']}/activate",
        json={"version": year["version"]},
        headers=school_auth(user_id, school_id),
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


async def test_concurrent_activation_of_two_years_same_school(
    seeded_world, client, migrator_session
):
    u = seeded_world.school_admin_a1
    sid = seeded_world.school_a1_id
    y1 = await _create_year(client, u.id, sid, "RACE-A1", "2024-04-01", "2025-03-31")
    y2 = await _create_year(client, u.id, sid, "RACE-A2", "2025-04-01", "2026-03-31")
    hdrs = school_auth(u.id, sid)

    r1, r2 = await asyncio.gather(
        client.post(
            f"/api/v1/academic-years/{y1['id']}/activate",
            json={"version": y1["version"]},
            headers=hdrs,
        ),
        client.post(
            f"/api/v1/academic-years/{y2['id']}/activate",
            json={"version": y2["version"]},
            headers=hdrs,
        ),
    )
    statuses = sorted([r1.status_code, r2.status_code])
    assert statuses == [200, 409], (r1.status_code, r1.text, r2.status_code, r2.text)
    loser = r1 if r1.status_code == 409 else r2
    assert loser.json()["error"]["code"] in {
        "ACADEMIC_YEAR_ALREADY_ACTIVE",
        "STALE_RESOURCE",
    }

    async with migrator_session.begin():
        rows = (
            await migrator_session.scalars(
                select(AcademicYear).where(
                    AcademicYear.school_id == sid,
                    AcademicYear.status == "ACTIVE",
                    AcademicYear.deleted_at.is_(None),
                )
            )
        ).all()
        assert len(rows) == 1
        assert rows[0].id in {y1["id"], y2["id"]}


async def test_concurrent_activation_different_schools_both_succeed(
    seeded_world, client, migrator_session
):
    a = seeded_world.school_admin_a1
    b = seeded_world.school_admin_b1
    ya = await _create_year(client, a.id, seeded_world.school_a1_id, "RACE-SA", "2024-04-01", "2025-03-31")
    yb = await _create_year(client, b.id, seeded_world.school_b1_id, "RACE-SB", "2024-04-01", "2025-03-31")

    ra, rb = await asyncio.gather(
        client.post(
            f"/api/v1/academic-years/{ya['id']}/activate",
            json={"version": ya["version"]},
            headers=school_auth(a.id, seeded_world.school_a1_id),
        ),
        client.post(
            f"/api/v1/academic-years/{yb['id']}/activate",
            json={"version": yb["version"]},
            headers=school_auth(b.id, seeded_world.school_b1_id),
        ),
    )
    assert ra.status_code == 200, ra.text
    assert rb.status_code == 200, rb.text

    async with migrator_session.begin():
        active_ids = set(
            (
                await migrator_session.scalars(
                    select(AcademicYear.id).where(
                        AcademicYear.id.in_([ya["id"], yb["id"]]),
                        AcademicYear.status == "ACTIVE",
                    )
                )
            ).all()
        )
        assert active_ids == {ya["id"], yb["id"]}


async def test_concurrent_close_same_year_once(seeded_world, client, migrator_session):
    u = seeded_world.school_admin_a1
    sid = seeded_world.school_a1_id
    year = await _create_year(client, u.id, sid, "RACE-CLOSE", "2024-04-01", "2025-03-31")
    active = await _active(client, year, u.id, sid)
    hdrs = school_auth(u.id, sid)

    r1, r2 = await asyncio.gather(
        client.post(
            f"/api/v1/academic-years/{year['id']}/close",
            json={"version": active["version"]},
            headers=hdrs,
        ),
        client.post(
            f"/api/v1/academic-years/{year['id']}/close",
            json={"version": active["version"]},
            headers=hdrs,
        ),
    )
    statuses = sorted([r1.status_code, r2.status_code])
    assert statuses == [200, 409], (r1.status_code, r1.text, r2.status_code, r2.text)

    async with migrator_session.begin():
        persisted = await migrator_session.scalar(
            select(AcademicYear).where(AcademicYear.id == year["id"])
        )
        assert persisted.status == "CLOSING"
        closing_audits = await migrator_session.scalar(
            select(func.count())
            .select_from(AuditLog)
            .where(
                AuditLog.entity_type == "academic_year",
                AuditLog.entity_id == year["id"],
                AuditLog.action == "ACADEMIC_YEAR_CLOSING_STARTED",
            )
        )
        assert closing_audits == 1


async def test_concurrent_update_and_close_detect_conflict(
    seeded_world, client, migrator_session
):
    u = seeded_world.school_admin_a1
    sid = seeded_world.school_a1_id
    year = await _create_year(client, u.id, sid, "RACE-MOD", "2024-04-01", "2025-03-31")
    active = await _active(client, year, u.id, sid)
    hdrs = school_auth(u.id, sid)

    update_resp, close_resp = await asyncio.gather(
        client.patch(
            f"/api/v1/academic-years/{year['id']}",
            json={"name": "Concurrent Rename", "version": active["version"]},
            headers=hdrs,
        ),
        client.post(
            f"/api/v1/academic-years/{year['id']}/close",
            json={"version": active["version"]},
            headers=hdrs,
        ),
    )
    statuses = sorted([update_resp.status_code, close_resp.status_code])
    assert statuses == [200, 409], (
        update_resp.status_code,
        update_resp.text,
        close_resp.status_code,
        close_resp.text,
    )

    async with migrator_session.begin():
        persisted = await migrator_session.scalar(
            select(AcademicYear).where(AcademicYear.id == year["id"])
        )
        assert persisted.version == active["version"] + 1
        assert persisted.status in {"ACTIVE", "CLOSING"}
