"""Concurrency tests for academic-year date-overlap protection.

Verifies that the PostgreSQL exclusion constraint serializes competing
transactions and that adjacent years and different schools are allowed.
"""
from __future__ import annotations

import asyncio

from sqlalchemy import select

from app.core.security import create_access_token
from app.modules.academic.models import AcademicYear


def school_auth(user_id: str, school_id: str) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {create_access_token(user_id)}",
        "X-School-ID": school_id,
    }


async def _create_year(
    client, user_id: str, school_id: str, code: str, start: str, end: str
) -> dict:
    resp = await client.post(
        "/api/v1/academic-years",
        json={"code": code, "name": f"Year {code}", "start_date": start, "end_date": end},
        headers=school_auth(user_id, school_id),
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


async def test_concurrent_overlapping_create_same_school_one_wins(
    seeded_world, client, migrator_session
):
    u = seeded_world.school_admin_a1
    sid = seeded_world.school_a1_id
    hdrs = school_auth(u.id, sid)

    r1, r2 = await asyncio.gather(
        client.post(
            "/api/v1/academic-years",
            json={
                "code": "OV-R1",
                "name": "Overlap Race 1",
                "start_date": "2024-04-01",
                "end_date": "2025-03-31",
            },
            headers=hdrs,
        ),
        client.post(
            "/api/v1/academic-years",
            json={
                "code": "OV-R2",
                "name": "Overlap Race 2",
                "start_date": "2024-10-01",
                "end_date": "2025-06-30",
            },
            headers=hdrs,
        ),
    )
    assert sorted([r1.status_code, r2.status_code]) == [201, 409], (
        r1.status_code,
        r1.text,
        r2.status_code,
        r2.text,
    )
    loser = r1 if r1.status_code == 409 else r2
    assert loser.json()["error"]["code"] == "ACADEMIC_YEAR_DATE_OVERLAP"

    async with migrator_session.begin():
        rows = (
            await migrator_session.scalars(
                select(AcademicYear).where(
                    AcademicYear.school_id == sid,
                    AcademicYear.code.in_(["OV-R1", "OV-R2"]),
                    AcademicYear.deleted_at.is_(None),
                )
            )
        ).all()
        assert len(rows) == 1


async def test_concurrent_overlapping_update_same_school_one_wins(
    seeded_world, client, migrator_session
):
    u = seeded_world.school_admin_a1
    sid = seeded_world.school_a1_id
    hdrs = school_auth(u.id, sid)
    y1 = await _create_year(client, u.id, sid, "UPD-1", "2020-01-01", "2020-12-31")
    y2 = await _create_year(client, u.id, sid, "UPD-2", "2024-01-01", "2024-12-31")

    # Each new range is inside the gap (does not overlap the other year's old
    # dates), but the two new ranges overlap each other.
    r1, r2 = await asyncio.gather(
        client.patch(
            f"/api/v1/academic-years/{y1['id']}",
            json={"start_date": "2022-01-01", "end_date": "2022-12-31", "version": y1["version"]},
            headers=hdrs,
        ),
        client.patch(
            f"/api/v1/academic-years/{y2['id']}",
            json={"start_date": "2022-01-01", "end_date": "2022-12-31", "version": y2["version"]},
            headers=hdrs,
        ),
    )
    assert sorted([r1.status_code, r2.status_code]) == [200, 409], (
        r1.status_code,
        r1.text,
        r2.status_code,
        r2.text,
    )
    loser = r1 if r1.status_code == 409 else r2
    assert loser.json()["error"]["code"] == "ACADEMIC_YEAR_DATE_OVERLAP"

    async with migrator_session.begin():
        rows = (
            await migrator_session.scalars(
                select(AcademicYear).where(
                    AcademicYear.id.in_([y1["id"], y2["id"]]),
                    AcademicYear.deleted_at.is_(None),
                )
            )
        ).all()
        assert len(rows) == 2
        for i, a in enumerate(rows):
            for b in rows[i + 1 :]:
                assert a.end_date < b.start_date or b.end_date < a.start_date


async def test_concurrent_adjacent_create_both_succeed(
    seeded_world, client, migrator_session
):
    u = seeded_world.school_admin_a1
    sid = seeded_world.school_a1_id
    hdrs = school_auth(u.id, sid)

    r1, r2 = await asyncio.gather(
        client.post(
            "/api/v1/academic-years",
            json={
                "code": "ADJ-1",
                "name": "Adjacent 1",
                "start_date": "2024-04-01",
                "end_date": "2025-03-31",
            },
            headers=hdrs,
        ),
        client.post(
            "/api/v1/academic-years",
            json={
                "code": "ADJ-2",
                "name": "Adjacent 2",
                "start_date": "2025-04-01",
                "end_date": "2026-03-31",
            },
            headers=hdrs,
        ),
    )
    assert r1.status_code == 201, r1.text
    assert r2.status_code == 201, r2.text

    async with migrator_session.begin():
        rows = (
            await migrator_session.scalars(
                select(AcademicYear).where(
                    AcademicYear.school_id == sid,
                    AcademicYear.code.in_(["ADJ-1", "ADJ-2"]),
                )
            )
        ).all()
        assert len(rows) == 2


async def test_concurrent_overlapping_create_different_schools_both_succeed(
    seeded_world, client, migrator_session
):
    a = seeded_world.school_admin_a1
    b = seeded_world.school_admin_b1
    sa = seeded_world.school_a1_id
    sb = seeded_world.school_b1_id

    ra, rb = await asyncio.gather(
        client.post(
            "/api/v1/academic-years",
            json={
                "code": "DIFF-A",
                "name": "Different A",
                "start_date": "2024-04-01",
                "end_date": "2025-03-31",
            },
            headers=school_auth(a.id, sa),
        ),
        client.post(
            "/api/v1/academic-years",
            json={
                "code": "DIFF-B",
                "name": "Different B",
                "start_date": "2024-04-01",
                "end_date": "2025-03-31",
            },
            headers=school_auth(b.id, sb),
        ),
    )
    assert ra.status_code == 201, ra.text
    assert rb.status_code == 201, rb.text

    async with migrator_session.begin():
        rows = (
            await migrator_session.scalars(
                select(AcademicYear).where(
                    AcademicYear.id.in_([ra.json()["id"], rb.json()["id"]])
                )
            )
        ).all()
        assert {row.school_id for row in rows} == {sa, sb}
