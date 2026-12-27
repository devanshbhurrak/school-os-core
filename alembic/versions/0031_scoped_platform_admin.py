"""0031 - Replace unrestricted platform-admin RLS bypass with scoped catalog access.

Tenant tables no longer trust `app.current_is_platform_admin` inside row-level
security predicates. Platform administrators resolve an explicit target
organization/school in the principal layer for tenant operations. The only
platform-wide exception is a narrow, read-only catalog policy for organizations,
schools, roles and memberships, keyed to `app.current_platform_catalog`.
"""
from __future__ import annotations

from alembic import op
from sqlalchemy import text
from app.db.rls import (
    GUC_ORG_ID,
    GUC_SCHOOL_ID,
    MEMBERSHIP_SELF_POLICY,
    ORG_SCOPED_TABLES,
    PLATFORM_CATALOG_TABLES,
    POLICY_SUFFIX,
    SCHOOL_SCOPED_TABLES,
    SELF_ORG_TABLES,
    org_scoped_policy_sql,
    platform_catalog_policy_sql,
    school_scoped_policy_sql,
    self_org_policy_sql,
)

revision = "0031_scoped_platform_admin"
down_revision = "0030_least_privilege_roles"
branch_labels = None
depends_on = None

_GUC_LEGACY_ADMIN = "app.current_is_platform_admin"


def _legacy_admin() -> str:
    return f"coalesce(current_setting('{_GUC_LEGACY_ADMIN}', true), '') = 'true'"


def _org_ctx() -> str:
    return f"coalesce(current_setting('{GUC_ORG_ID}', true), '')"


def _school_ctx() -> str:
    return f"coalesce(current_setting('{GUC_SCHOOL_ID}', true), '')"


def _create_policy(table: str, predicate: str) -> None:
    policy = f"{table}_{POLICY_SUFFIX}"
    op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;")
    op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY;")
    op.execute(f"DROP POLICY IF EXISTS {policy} ON {table};")
    op.execute(
        f"CREATE POLICY {policy} ON {table} AS PERMISSIVE TO app_user "
        f"USING ({predicate}) WITH CHECK ({predicate});"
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
    for table in _existing(SELF_ORG_TABLES):
        for statement in self_org_policy_sql(table, fail_closed=True):
            op.execute(statement)
    for table in _existing(ORG_SCOPED_TABLES):
        for statement in org_scoped_policy_sql(
            table, allow_null_org=(table == "roles"), fail_closed=True
        ):
            op.execute(statement)
    for table in _existing(SCHOOL_SCOPED_TABLES):
        for statement in school_scoped_policy_sql(table, fail_closed=True):
            op.execute(statement)
    for table in PLATFORM_CATALOG_TABLES:
        for statement in platform_catalog_policy_sql(table):
            op.execute(statement)


def downgrade() -> None:
    for table in PLATFORM_CATALOG_TABLES:
        op.execute(
            f"DROP POLICY IF EXISTS {table}_platform_catalog_read ON {table};"
        )

    school_ctx = _school_ctx()
    org_ctx = _org_ctx()
    admin = _legacy_admin()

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
    op.execute(f"DROP POLICY IF EXISTS memberships_{MEMBERSHIP_SELF_POLICY} ON memberships;")
    op.execute(
        f"CREATE POLICY memberships_{MEMBERSHIP_SELF_POLICY} ON memberships "
        f"AS PERMISSIVE FOR SELECT TO app_user "
        f"USING (coalesce(current_setting('app.current_user_id', true), '') <> '' "
        f"AND user_id::text = coalesce(current_setting('app.current_user_id', true), ''));"
    )
