"""0028 - Fail-closed RLS tenant policies and principal bootstrap.

Empty tenant context must never match tenant rows. A separate narrow
membership self-discovery policy allows an authenticated user to read their own
memberships for principal resolution before the active tenant is selected.
Platform admin access is explicit via `app.current_is_platform_admin`.
"""
from __future__ import annotations

from alembic import op
from sqlalchemy import text
from app.db.rls import (
    GUC_IS_PLATFORM_ADMIN,
    GUC_ORG_ID,
    GUC_SCHOOL_ID,
    GUC_USER_ID,
    MEMBERSHIP_SELF_POLICY,
    ORG_SCOPED_TABLES,
    POLICY_SUFFIX,
    SCHOOL_SCOPED_TABLES,
    SELF_ORG_TABLES,
)

revision = "0028_fail_closed_rls"
down_revision = "0027_promotion_lineage"
branch_labels = None
depends_on = None

RLS_TABLES = tuple({*SELF_ORG_TABLES, *ORG_SCOPED_TABLES, *SCHOOL_SCOPED_TABLES})


def _school_ctx() -> str:
    return f"coalesce(current_setting('{GUC_SCHOOL_ID}', true), '')"


def _org_ctx() -> str:
    return f"coalesce(current_setting('{GUC_ORG_ID}', true), '')"


def _user_ctx() -> str:
    return f"coalesce(current_setting('{GUC_USER_ID}', true), '')"


def _is_admin() -> str:
    return f"coalesce(current_setting('{GUC_IS_PLATFORM_ADMIN}', true), '') = 'true'"


def _create_policy(table: str, predicate: str) -> None:
    policy = f"{table}_{POLICY_SUFFIX}"
    op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;")
    op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY;")
    op.execute(f"DROP POLICY IF EXISTS {policy} ON {table};")
    op.execute(
        f"CREATE POLICY {policy} ON {table} AS PERMISSIVE TO app_user "
        f"USING ({predicate}) WITH CHECK ({predicate});"
    )


def _create_self_membership_policy() -> None:
    policy = f"memberships_{MEMBERSHIP_SELF_POLICY}"
    ctx = _user_ctx()
    predicate = f"({ctx} <> '' AND user_id::text = {ctx})"
    op.execute(f"DROP POLICY IF EXISTS {policy} ON memberships;")
    op.execute(
        f"CREATE POLICY {policy} ON memberships AS PERMISSIVE FOR SELECT TO app_user "
        f"USING ({predicate});"
    )


def _existing(tables: tuple[str, ...]) -> list[str]:
    """Only touch tables that exist at this revision (later migrations add more)."""
    bind = op.get_bind()
    return [
        table
        for table in tables
        if bind.execute(text("SELECT to_regclass(:t)"), {"t": f"public.{table}"}).scalar()
        is not None
    ]


def upgrade() -> None:
    school_ctx = _school_ctx()
    org_ctx = _org_ctx()
    admin = _is_admin()

    for table in _existing(SELF_ORG_TABLES):
        _create_policy(table, f"(({org_ctx} <> '' AND id::text = {org_ctx}) OR ({admin}))")
    for table in _existing(ORG_SCOPED_TABLES):
        if table == "roles":
            predicate = (
                f"(({org_ctx} <> '' AND (organization_id IS NULL OR organization_id::text = {org_ctx})) "
                f"OR ({admin}))"
            )
        else:
            predicate = f"(({org_ctx} <> '' AND organization_id::text = {org_ctx}) OR ({admin}))"
        _create_policy(table, predicate)
    for table in _existing(SCHOOL_SCOPED_TABLES):
        _create_policy(table, f"(({school_ctx} <> '' AND school_id::text = {school_ctx}) OR ({admin}))")

    _create_self_membership_policy()


def downgrade() -> None:
    school_ctx = _school_ctx()
    org_ctx = _org_ctx()
    for table in _existing(SELF_ORG_TABLES):
        _create_policy(table, f"(id::text = {org_ctx} OR {org_ctx} = '')")
    for table in _existing(ORG_SCOPED_TABLES):
        if table == "roles":
            predicate = f"(organization_id IS NULL OR organization_id::text = {org_ctx} OR {org_ctx} = '')"
        else:
            predicate = f"(organization_id::text = {org_ctx} OR {org_ctx} = '')"
        _create_policy(table, predicate)
    for table in _existing(SCHOOL_SCOPED_TABLES):
        _create_policy(table, f"(school_id::text = {school_ctx} OR {school_ctx} = '')")
    op.execute(f"DROP POLICY IF EXISTS memberships_{MEMBERSHIP_SELF_POLICY} ON memberships;")
