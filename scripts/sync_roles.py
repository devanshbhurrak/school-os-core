"""Seed / refresh the immutable system roles.

System roles have `organization_id NULL` and `is_system = true`. Tenants cannot
edit them, so upgrades can add permissions here without merging per-tenant edits.
The role catalog below declares codes as explicit lists (all checked against the
registry at import time — a typo crashes, never silently 403s).

Usage:  python -m scripts.sync_roles
"""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import structlog  # noqa: E402

from app.core.permission_discovery import load_permission_modules  # noqa: E402
from app.core.permissions import DataScope, registry  # noqa: E402

load_permission_modules()

logger = structlog.get_logger(__name__)


def all_in_module(module: str) -> list[str]:
    return sorted(p.code for p in registry.all() if p.module == module)


def tenant_in_module(module: str) -> list[str]:
    return sorted(
        p.code for p in registry.all()
        if p.module == module and not p.platform_only
    )


def tenant_permissions() -> list[str]:
    return sorted(p.code for p in registry.all() if not p.platform_only)


def all_permissions() -> list[str]:
    return sorted(p.code for p in registry.all())


ROLE_CATALOG: list[dict] = [
    {
        "code": "SUPER_ADMIN",
        "name": "Platform Super Admin",
        "description": "Platform staff. Full access across all tenants.",
        "scope_level": "PLATFORM",
        "data_scope": DataScope.PLATFORM.value,
        "permissions": all_permissions(),
    },
    {
        "code": "ORG_ADMIN",
        "name": "Organization Administrator",
        "description": "Runs the whole organization: schools, users, roles.",
        "scope_level": "ORGANIZATION",
        "data_scope": DataScope.ORGANIZATION.value,
        "permissions": tenant_permissions(),
    },
    {
        "code": "SCHOOL_ADMIN",
        "name": "School Administrator",
        "description": "Operates one school: people, classes, and daily operations.",
        "scope_level": "SCHOOL",
        "data_scope": DataScope.SCHOOL.value,
        "permissions": sorted(
            {
                code
                for code in tenant_permissions()
                if not code.startswith("iam.organization.")
            }
            - {
                "iam.user.toggle_platform_admin",
                "platform.feature_flag.list",
                "platform.outbox.list",
                "platform.stats.read",
            }
        ),
    },
    {
        "code": "PRINCIPAL",
        "name": "Principal",
        "description": "Reads all school data, manages people.",
        "scope_level": "SCHOOL",
        "data_scope": DataScope.SCHOOL.value,
        "permissions": sorted(
            {
                *[c for c in tenant_permissions() if c.startswith(("people.", "students.", "teachers.", "search."))
                  and (c.endswith(".read") or c.endswith(".list"))],
                *[c for c in tenant_in_module("people") if c.endswith(".create") or c.endswith(".update")],
                "announcements.announcement.list",
                "announcements.announcement.read",
                "notifications.notification.list",
                "notifications.notification.update",
                "notifications.notification.preference",
                "documents.document.list",
                "documents.document.read",
                # HR — read/review without sensitive employee data or documents
                "hr.employee.list",
                "hr.employee.read",
                "hr.employee_assignment.list",
                "hr.employee_assignment.read",
                "hr.department.list",
                "hr.department.read",
                "hr.designation.list",
                "hr.designation.read",
                "hr.staff_attendance.list",
                "hr.staff_attendance.read",
                "hr.staff_attendance.correction_create",
                "hr.staff_attendance.correction_review",
                "hr.leave_type.list",
                "hr.leave_type.read",
                "hr.leave_policy.list",
                "hr.leave_policy.read",
                "hr.leave_application.list",
                "hr.leave_application.read",
                "hr.leave_application.create",
                "hr.leave_application.update",
                "hr.leave_application.cancel",
                "hr.leave_application.approve",
                "hr.leave_application.reject",
                "hr.leave_balance.read",
                # Operations — read-only oversight; no operational mutations
                *[
                    c
                    for c in tenant_in_module("operations")
                    if c.endswith(".list") or c.endswith(".read")
                ],
                # Intelligence, AI summaries and automation oversight (read/use only)
                "intelligence.dashboard.read",
                "intelligence.report.read",
                "intelligence.insight.list",
                "ai.assistant.query",
                "ai.summary.create",
                "automation.automation.list",
                "automation.automation.read",
                "automation.automation_run.list",
            }
        ),
    },
    {
        "code": "TEACHER",
        "name": "Teacher",
        "description": "Sees assigned students and their own profile.",
        "scope_level": "SCHOOL",
        "data_scope": DataScope.ASSIGNED.value,
        "permissions": sorted(
            {
                *[c for c in tenant_in_module("people") if c.endswith(".read") or c.endswith(".list")],
                "search.global.read",
                "announcements.announcement.list",
                "announcements.announcement.read",
                "notifications.notification.list",
                "notifications.notification.update",
                "notifications.notification.preference",
                "documents.document.list",
                "documents.document.read",
                # HR — basic directory and own leave only (no sensitive data)
                "hr.employee.list",
                "hr.employee.read",
                "hr.department.list",
                "hr.department.read",
                "hr.designation.list",
                "hr.designation.read",
                "hr.leave_type.list",
                "hr.leave_type.read",
                "hr.leave_policy.list",
                "hr.leave_policy.read",
                "hr.leave_application.list",
                "hr.leave_application.read",
                "hr.leave_application.create",
                "hr.leave_application.update",
                "hr.leave_application.cancel",
                "hr.leave_balance.read",
                # Operations — read-only library catalogue only
                "operations.library_book.list",
                "operations.library_book.read",
            }
        ),
    },
    {
        "code": "STAFF",
        "name": "Staff",
        "description": "Non-teaching staff. Read-only school access.",
        "scope_level": "SCHOOL",
        "data_scope": DataScope.SCHOOL.value,
        "permissions": sorted(
            {
                *[c for c in tenant_in_module("people") if c.endswith(".read") or c.endswith(".list")],
                "search.global.read",
                "announcements.announcement.list",
                "announcements.announcement.read",
                "notifications.notification.list",
                "notifications.notification.update",
                "notifications.notification.preference",
                "documents.document.list",
                "documents.document.read",
                # HR — basic directory and own leave only (no sensitive data)
                "hr.employee.list",
                "hr.employee.read",
                "hr.department.list",
                "hr.department.read",
                "hr.designation.list",
                "hr.designation.read",
                "hr.leave_type.list",
                "hr.leave_type.read",
                "hr.leave_policy.list",
                "hr.leave_policy.read",
                "hr.leave_application.list",
                "hr.leave_application.read",
                "hr.leave_application.create",
                "hr.leave_application.update",
                "hr.leave_application.cancel",
                "hr.leave_balance.read",
                # Operations — read-only library catalogue only
                "operations.library_book.list",
                "operations.library_book.read",
            }
        ),
    },
    {
        "code": "PARENT",
        "name": "Parent / Guardian",
        "description": "Reads only their own children.",
        "scope_level": "SCHOOL",
        "data_scope": DataScope.OWN.value,
        "permissions": sorted(
            {
                *[c for c in tenant_in_module("people") if c.endswith(".read") or c.endswith(".list")],
                "search.global.read",
                "announcements.announcement.list",
                "announcements.announcement.read",
                "notifications.notification.list",
                "notifications.notification.update",
                "notifications.notification.preference",
                "documents.document.list",
                "documents.document.read",
            }
        ),
    },
    {
        "code": "STUDENT",
        "name": "Student",
        "description": "Reads only their own record.",
        "scope_level": "SCHOOL",
        "data_scope": DataScope.OWN.value,
        "permissions": sorted(
            {
                *[c for c in tenant_in_module("people") if c.endswith(".read")],
                "search.global.read",
                "announcements.announcement.list",
                "announcements.announcement.read",
                "notifications.notification.list",
                "notifications.notification.update",
                "notifications.notification.preference",
                "documents.document.list",
                "documents.document.read",
            }
        ),
    },
]


async def main() -> None:
    from sqlalchemy import select
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    from app.core.config import get_settings
    from app.db.types import gen_ulid
    from app.modules.iam.models import Permission, Role, RolePermission

    # Validate catalog at import time.
    for definition in ROLE_CATALOG:
        for code in definition["permissions"]:
            registry.require_registered(code)

    engine = create_async_engine(get_settings().migration_database_url)
    session = async_sessionmaker(engine, expire_on_commit=False)()
    async with session.begin():
        permission_rows = {
            row.code: row for row in (await session.scalars(select(Permission))).all()
        }

        for definition in ROLE_CATALOG:
            role = await session.scalar(
                select(Role).where(
                    Role.code == definition["code"],
                    Role.organization_id.is_(None),
                    Role.deleted_at.is_(None),
                )
            )
            if role is None:
                role = Role(
                    id=gen_ulid(),
                    organization_id=None,
                    code=definition["code"],
                    name=definition["name"],
                    description=definition["description"],
                    scope_level=definition["scope_level"],
                    data_scope=definition["data_scope"],
                    is_system=True,
                )
                session.add(role)
                await session.flush()
                await session.refresh(role, attribute_names=["permission_links"])
                logger.info("role_created", code=definition["code"])
            else:
                role.name = definition["name"]
                role.description = definition["description"]
                role.scope_level = definition["scope_level"]
                role.data_scope = definition["data_scope"]

            desired = set(definition["permissions"])
            current = {
                link.permission.code
                for link in role.permission_links
                if link.permission and link.permission.code in permission_rows
            }
            for link in list(role.permission_links):
                if link.permission.code not in desired:
                    await session.delete(link)
            for code in sorted(desired - current):
                session.add(
                    RolePermission(
                        id=gen_ulid(),
                        role_id=role.id,
                        permission_id=permission_rows[code].id,
                    )
                )
                logger.info("permission_granted", role=definition["code"], permission=code)

    await session.close()
    await engine.dispose()
    logger.info("sync_roles_complete", roles=len(ROLE_CATALOG))


if __name__ == "__main__":
    asyncio.run(main())
