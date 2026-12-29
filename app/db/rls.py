"""PostgreSQL Row-Level Security: the last line of tenant defence.

The repository layer already filters by tenant. RLS exists because that layer
is written by humans — a single forgotten `.where(organization_id == ...)` in a
future module is a cross-tenant data breach. With RLS enabled, that mistake
returns zero rows.

How it works
------------
`set_tenant_context` sets transaction-local GUCs via `set_config(..., true)`:

    app.current_school_id       = '<ulid>' or ''
    app.current_organization_id = '<ulid>' or ''
    app.current_user_id         = '<ulid>' or '' (principal bootstrap only)
    app.current_platform_catalog = 'true' or 'false' (read-only platform metadata)

`SET LOCAL` / `set_config` with `is_local=true` is transaction-scoped, so a
pooled connection cannot leak one request's tenant context into the next.

Every tenant-scoped table gets an `AS PERMISSIVE` policy bound `TO app_user`.
`app_user` is a NOLOGIN role; the application connects as `school_os_app`.
`FORCE ROW LEVEL SECURITY` applies the policy even to the table owner.

Fail-closed rule: an empty tenant GUC never matches tenant rows. Membership
bootstrap is granted by a separate narrow self-membership policy keyed to
`app.current_user_id` so principal resolution cannot expose other users' data.

Platform administrators get no unrestricted tenant bypass. Their catalog
access is a separate read-only SELECT policy for organization/school/role/
membership metadata keyed to `app.current_platform_catalog`; all student,
staff, finance and other tenant rows still require an explicit organization or
school context.
"""
from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

GUC_SCHOOL_ID = "app.current_school_id"
GUC_ORG_ID = "app.current_organization_id"
GUC_USER_ID = "app.current_user_id"
GUC_PLATFORM_CATALOG = "app.current_platform_catalog"
# Backward-compatible alias retained for historical migrations (0028).
GUC_IS_PLATFORM_ADMIN = "app.current_is_platform_admin"

POLICY_SUFFIX = "tenant_isolation"
PLATFORM_CATALOG_POLICY_SUFFIX = "platform_catalog_read"
MEMBERSHIP_SELF_POLICY = "membership_self_discovery"
PLATFORM_CATALOG_TABLES: tuple[str, ...] = (
    "organizations",
    "schools",
    "roles",
    "memberships",
)


async def set_tenant_context(
    session: AsyncSession,
    *,
    school_id: str | None = None,
    organization_id: str | None = None,
    platform_catalog: bool = False,
) -> None:
    """Bind the tenant RLS context for the current transaction."""
    await session.execute(
        text("SELECT set_config(:guc, :value, true)"),
        {"guc": GUC_ORG_ID, "value": str(organization_id) if organization_id else ""},
    )
    await session.execute(
        text("SELECT set_config(:guc, :value, true)"),
        {"guc": GUC_SCHOOL_ID, "value": str(school_id) if school_id else ""},
    )
    await session.execute(
        text("SELECT set_config(:guc, :value, true)"),
        {"guc": GUC_PLATFORM_CATALOG, "value": "true" if platform_catalog else "false"},
    )


async def set_principal_context(session: AsyncSession, *, user_id: str | None) -> None:
    """Bind the authenticated principal identity for membership self-discovery."""
    await session.execute(
        text("SELECT set_config(:guc, :value, true)"),
        {"guc": GUC_USER_ID, "value": str(user_id) if user_id else ""},
    )
    await session.execute(
        text("SELECT set_config(:guc, :value, true)"),
        {"guc": GUC_SCHOOL_ID, "value": ""},
    )
    await session.execute(
        text("SELECT set_config(:guc, :value, true)"),
        {"guc": GUC_PLATFORM_CATALOG, "value": "false"},
    )


async def clear_principal_identity(session: AsyncSession) -> None:
    """Disable self-membership discovery without clearing tenant context."""
    await session.execute(
        text("SELECT set_config(:guc, :value, true)"),
        {"guc": GUC_USER_ID, "value": ""},
    )


def _school_ctx() -> str:
    return f"coalesce(current_setting('{GUC_SCHOOL_ID}', true), '')"


def _org_ctx() -> str:
    return f"coalesce(current_setting('{GUC_ORG_ID}', true), '')"


def _user_ctx() -> str:
    return f"coalesce(current_setting('{GUC_USER_ID}', true), '')"


def _platform_catalog_ctx() -> str:
    return f"coalesce(current_setting('{GUC_PLATFORM_CATALOG}', true), '') = 'true'"


def _policy_statements(table: str, predicate: str) -> list[str]:
    policy = f"{table}_{POLICY_SUFFIX}"
    return [
        f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;",
        f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY;",
        f"DROP POLICY IF EXISTS {policy} ON {table};",
        f"CREATE POLICY {policy} ON {table} AS PERMISSIVE TO app_user "
        f"USING ({predicate}) WITH CHECK ({predicate});",
    ]


def platform_catalog_policy_sql(table: str) -> list[str]:
    """Read-only platform metadata visibility; never grants writes."""
    policy = f"{table}_{PLATFORM_CATALOG_POLICY_SUFFIX}"
    return [
        f"DROP POLICY IF EXISTS {policy} ON {table};",
        f"CREATE POLICY {policy} ON {table} AS PERMISSIVE FOR SELECT TO app_user "
        f"USING ({_platform_catalog_ctx()});",
    ]


def school_scoped_policy_sql(table: str, *, fail_closed: bool = False) -> list[str]:
    """For tables carrying a `school_id` column."""
    ctx = _school_ctx()
    if fail_closed:
        predicate = f"({ctx} <> '' AND school_id::text = {ctx})"
    else:
        predicate = f"(school_id::text = {ctx} OR {ctx} = '')"
    return _policy_statements(table, predicate)


def org_scoped_policy_sql(table: str, *, allow_null_org: bool = False, fail_closed: bool = False) -> list[str]:
    """For tables carrying an `organization_id` column."""
    ctx = _org_ctx()
    if fail_closed:
        if allow_null_org:
            predicate = f"({ctx} <> '' AND (organization_id IS NULL OR organization_id::text = {ctx}))"
        else:
            predicate = f"({ctx} <> '' AND organization_id::text = {ctx})"
    else:
        if allow_null_org:
            predicate = f"(organization_id IS NULL OR organization_id::text = {ctx} OR {ctx} = '')"
        else:
            predicate = f"(organization_id::text = {ctx} OR {ctx} = '')"
    return _policy_statements(table, predicate)


def self_org_policy_sql(table: str, *, fail_closed: bool = False) -> list[str]:
    """For the `organizations` root: the row's own id IS the tenant key."""
    ctx = _org_ctx()
    if fail_closed:
        predicate = f"({ctx} <> '' AND id::text = {ctx})"
    else:
        predicate = f"(id::text = {ctx} OR {ctx} = '')"
    return _policy_statements(table, predicate)


def membership_self_policy_sql(table: str = "memberships") -> list[str]:
    """Allow an authenticated user to read their own memberships for bootstrap."""
    policy = f"{table}_{MEMBERSHIP_SELF_POLICY}"
    ctx = _user_ctx()
    predicate = f"({ctx} <> '' AND user_id::text = {ctx})"
    return [
        f"DROP POLICY IF EXISTS {policy} ON {table};",
        f"CREATE POLICY {policy} ON {table} AS PERMISSIVE FOR SELECT TO app_user "
        f"USING ({predicate});",
    ]


def drop_policy_sql(table: str) -> list[str]:
    policy = f"{table}_{POLICY_SUFFIX}"
    return [
        f"DROP POLICY IF EXISTS {policy} ON {table};",
        f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY;",
        f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY;",
    ]


# Tables protected by organization-level RLS. Every new org-scoped table MUST be
# added here in the same migration that creates it; tests/integration/
# test_rls_coverage.py fails CI if a tenant table is left unprotected.
ORG_SCOPED_TABLES: tuple[str, ...] = (
    "schools",
    "persons",
    "addresses",
    "contacts",
    "memberships",
    "roles",
    "notifications",
    "notification_preferences",
    "notification_deliveries",
    "notification_delivery_attempts",
)

# Tables protected by school-level RLS. Empty in Phase 1; future modules
# (students, attendance, ...) add their tables here with their policy.
SCHOOL_SCOPED_TABLES: tuple[str, ...] = (
    "academic_years",
    "academic_terms",
    "academic_classes",
    "subjects",
    "class_subjects",
    "cohorts",
    "students",
    "student_enrollments",
    "teachers",
    "teacher_assignments",
    "announcements",
    "announcement_targets",
    "announcement_recipients",
    "period_definitions",
    "timetables",
    "timetable_slots",
    "student_guardians",
    "attendance_sessions",
    "attendance_records",
    "school_calendars",
    "working_day_rules",
    "calendar_exceptions",
    "school_events",
    "import_jobs",
    "documents",
    "export_jobs",
    "parents",
    "student_parents",
    "departments",
    "designations",
    "employees",
    "employee_assignments",
    "staff_attendance_records",
    "staff_attendance_corrections",
    "leave_types",
    "leave_policies",
    "leave_applications",
    # Phase 7 — School Operations
    "transport_routes",
    "transport_stops",
    "vehicles",
    "transport_route_assignments",
    "student_transport_assignments",
    "library_books",
    "library_copies",
    "library_policies",
    "library_loans",
    "library_reservations",
    "inventory_categories",
    "inventory_locations",
    "inventory_items",
    "inventory_stock_movements",
    "assets",
    "asset_assignments",
    "asset_events",
    "hostels",
    "hostel_rooms",
    "hostel_beds",
    "hostel_allocations",
    # Phase 8 — Intelligence, AI and Automation
    "automations",
    "automation_runs",
)

# The organizations root is protected by a policy keyed on its own id.
SELF_ORG_TABLES: tuple[str, ...] = ("organizations",)

# Tables carrying a *nullable* tenant column. RLS would reject legitimate writes
# (a failed login has no school yet), so access is enforced at the API and
# repository layer only. This allowlist is asserted in test_rls_coverage.py;
# extending it requires deliberate review.
RLS_EXEMPT_TABLES: tuple[str, ...] = (
    "audit_logs",
    "outbox_events",
    "background_jobs",
    "feature_flags",
)
