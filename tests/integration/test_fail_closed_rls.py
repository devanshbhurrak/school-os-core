"""Fail-closed RLS regression tests.

These tests require the disposable integration database and are not part of the
unit suite.
"""
from __future__ import annotations

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import DBAPIError

from app.db.rls import clear_principal_identity, set_tenant_context
from app.db.types import gen_ulid
from app.modules.people.models import Person
from app.modules.students.models import Student


async def test_empty_tenant_context_reads_no_tenant_rows(app_session, seeded_world) -> None:
    await clear_principal_identity(app_session)
    await set_tenant_context(app_session, school_id=None, organization_id=None)

    count = await app_session.scalar(select(func.count()).select_from(Student))
    assert count == 0


async def test_empty_tenant_context_rejects_tenant_write(app_session, seeded_world) -> None:
    await clear_principal_identity(app_session)
    await set_tenant_context(app_session, school_id=None, organization_id=None)

    app_session.add(
        Person(
            id=gen_ulid(),
            organization_id=seeded_world.org_a_id,
            first_name="Blocked",
            last_name="ByRls",
        )
    )
    with pytest.raises(DBAPIError):
        await app_session.flush()


async def test_wrong_tenant_context_cannot_read_other_school(app_session, seeded_world) -> None:
    await set_tenant_context(
        app_session,
        school_id=seeded_world.school_b1_id,
        organization_id=seeded_world.org_b_id,
    )
    count = await app_session.scalar(
        select(func.count()).select_from(Student).where(Student.school_id == seeded_world.school_a1_id)
    )
    assert count == 0
