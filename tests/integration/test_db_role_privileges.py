"""Least-privilege database role and RLS policy regressions."""
from __future__ import annotations

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.db.rls import set_tenant_context
from app.db.session import async_session_factory
from app.db.types import gen_ulid
from app.modules.people.models import Person


async def test_runtime_role_has_least_privilege_system_attributes(migrator_session):
    row = (
        await migrator_session.execute(
            text(
                """
                SELECT rolsuper, rolcreatedb, rolcreaterole, rolbypassrls, rolcanlogin
                FROM pg_roles
                WHERE rolname = 'school_os_app'
                """
            )
        )
    ).one()
    assert tuple(row) == (False, False, False, False, True)

    migrator_row = (
        await migrator_session.execute(
            text(
                """
                SELECT rolsuper, rolcreatedb, rolcreaterole, rolbypassrls
                FROM pg_roles
                WHERE rolname = 'school_os_migrator'
                """
            )
        )
    ).one()
    assert tuple(migrator_row) == (False, False, True, True)

    admin_memberships = await migrator_session.scalar(
        text(
            """
            SELECT count(*)
            FROM pg_auth_members m
            JOIN pg_roles r ON r.oid = m.roleid
            JOIN pg_roles mem ON mem.oid = m.member
            WHERE m.admin_option
              AND (
                  (r.rolname = 'app_user' AND mem.rolname = 'school_os_app')
                  OR (r.rolname = 'app_migrator' AND mem.rolname = 'school_os_migrator')
              )
            """
        )
    )
    assert admin_memberships == 0

    assert (
        await migrator_session.scalar(
            text(
                "SELECT has_database_privilege('school_os_app', current_database(), 'CREATE')"
            )
        )
        is False
    )
    assert (
        await migrator_session.scalar(
            text("SELECT has_schema_privilege('school_os_app', 'public', 'CREATE')")
        )
        is False
    )
    assert (
        await migrator_session.scalar(
            text("SELECT has_schema_privilege('school_os_app', 'public', 'USAGE')")
        )
        is True
    )
    assert (
        await migrator_session.scalar(
            text(
                """
                SELECT count(*)
                FROM pg_tables
                WHERE schemaname = 'public' AND tableowner = 'school_os_app'
                """
            )
        )
        == 0
    )


@pytest.mark.parametrize(
    "statement",
    [
        "CREATE TABLE public.rls_probe (id integer)",
        "ALTER TABLE public.students DISABLE ROW LEVEL SECURITY",
        "CREATE POLICY probe_policy ON public.students USING (true)",
        "ALTER TABLE public.students NO FORCE ROW LEVEL SECURITY",
        "ALTER ROLE school_os_app BYPASSRLS",
        "GRANT app_migrator TO school_os_app",
        "SET ROLE app_migrator",
    ],
)
async def test_runtime_role_cannot_change_ddl_rls_or_role_membership(statement):
    async with async_session_factory() as session:
        with pytest.raises(DBAPIError):
            await session.execute(text(statement))
        await session.rollback()


async def test_platform_catalog_context_cannot_write_tenant_rows(seeded_world):
    async with async_session_factory() as session:
        await set_tenant_context(
            session, school_id=None, organization_id=None, platform_catalog=True
        )
        session.add(
            Person(
                id=gen_ulid(),
                organization_id=seeded_world.org_a_id,
                first_name="Blocked",
                last_name="Catalog",
            )
        )
        with pytest.raises(DBAPIError):
            await session.flush()
        await session.rollback()
