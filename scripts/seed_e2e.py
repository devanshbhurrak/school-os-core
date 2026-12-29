"""Seed deterministic users and memberships for Phase 4 Playwright E2E.

Run only against a disposable E2E database after ``alembic upgrade head`` and
``scripts.sync_permissions`` / ``scripts.sync_roles``. The database name must
contain ``e2e`` as a guard against accidental use on development data.

Creates:
* Organization A / School A with an E2E School Admin (full calendar + attendance).
* Organization A / School A with a limited user role that has normal attendance
  permissions but lacks ``attendance.session.exceptional`` and
  ``calendar.calendar.retroactive``.
* Organization B / School B with an E2E School Admin for cross-school checks.
* A platform administrator for Admin app route checks.

All users share the password from ``E2E_USER_PASSWORD`` (default E2ePass!2026).
"""
from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.core.hashing import hash_password  # noqa: E402
from app.db.types import gen_ulid  # noqa: E402

PASSWORD = os.getenv("E2E_USER_PASSWORD", "E2ePass!2026")


def _url() -> str:
    url = os.environ.get("MIGRATION_DATABASE_URL") or os.environ.get("DATABASE_URL")
    if not url:
        raise SystemExit("MIGRATION_DATABASE_URL or DATABASE_URL must be set")
    if "e2e" not in url.rsplit("/", 1)[-1].lower():
        raise SystemExit("Refusing to seed E2E data into a database name without 'e2e'")
    return url


async def main() -> None:
    from sqlalchemy import select
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
    from sqlalchemy.orm import selectinload

    from app.modules.iam.models import (
        Membership,
        MembershipRole,
        Organization,
        Permission,
        Role,
        RolePermission,
        School,
        User,
    )

    engine = create_async_engine(_url())
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    password_hash = hash_password(PASSWORD)

    async with session_factory() as session, session.begin():
        async def get_or_create_org(code: str, name: str) -> Organization:
            org = await session.scalar(select(Organization).where(Organization.code == code))
            if org is None:
                org = Organization(code=code, name=name, status="ACTIVE")
                session.add(org)
                await session.flush()
            return org

        async def get_or_create_school(org: Organization, code: str, name: str) -> School:
            school = await session.scalar(
                select(School).where(
                    School.organization_id == org.id, School.code == code
                )
            )
            if school is None:
                school = School(
                    organization_id=org.id, code=code, name=name, status="ACTIVE"
                )
                session.add(school)
                await session.flush()
            return school

        async def get_or_create_user(email: str) -> User:
            user = await session.scalar(select(User).where(User.email == email))
            if user is None:
                user = User(
                    email=email,
                    password_hash=password_hash,
                    status="ACTIVE",
                    is_platform_admin=False,
                    must_change_password=False,
                )
                session.add(user)
                await session.flush()
            return user

        async def get_system_role(code: str) -> Role:
            role = await session.scalar(
                select(Role)
                .options(selectinload(Role.permission_links))
                .where(Role.code == code, Role.organization_id.is_(None))
            )
            if role is None:
                raise SystemExit(f"System role {code} missing; run scripts.sync_roles first")
            return role

        async def get_or_create_membership(
            user: User, org: Organization, school: School
        ) -> Membership:
            membership = await session.scalar(
                select(Membership).where(
                    Membership.user_id == user.id,
                    Membership.organization_id == org.id,
                    Membership.school_id == school.id,
                )
            )
            if membership is None:
                membership = Membership(
                    user_id=user.id,
                    organization_id=org.id,
                    school_id=school.id,
                    status="ACTIVE",
                    is_default=True,
                )
                session.add(membership)
                await session.flush()
            return membership

        async def grant(membership: Membership, role: Role) -> None:
            existing = await session.scalar(
                select(MembershipRole).where(
                    MembershipRole.membership_id == membership.id,
                    MembershipRole.role_id == role.id,
                )
            )
            if existing is None:
                session.add(MembershipRole(membership_id=membership.id, role_id=role.id))

        org_a = await get_or_create_org("E2E-ORG-A", "E2E Organization A")
        org_b = await get_or_create_org("E2E-ORG-B", "E2E Organization B")
        school_a = await get_or_create_school(org_a, "E2E-SCH-A", "E2E School A")
        school_b = await get_or_create_school(org_b, "E2E-SCH-B", "E2E School B")

        school_admin_role = await get_system_role("SCHOOL_ADMIN")
        admin_a = await get_or_create_user("admin.a@e2e.local")
        admin_b = await get_or_create_user("admin.b@e2e.local")
        limited_a = await get_or_create_user("limited.a@e2e.local")
        platform_a = await get_or_create_user("platform.admin@e2e.local")
        platform_a.is_platform_admin = True
        platform_a.status = "ACTIVE"
        await session.flush()

        mem_a = await get_or_create_membership(admin_a, org_a, school_a)
        mem_b = await get_or_create_membership(admin_b, org_b, school_b)
        mem_limited = await get_or_create_membership(limited_a, org_a, school_a)
        await grant(mem_a, school_admin_role)
        await grant(mem_b, school_admin_role)

        # Tenant-limited role: every SCHOOL_ADMIN permission except the two
        # sensitive Phase 4 permissions under test.
        excluded = {
            "attendance.session.exceptional",
            "calendar.calendar.retroactive",
        }
        limited_role = await session.scalar(
            select(Role).where(
                Role.organization_id == org_a.id,
                Role.code == "E2E_LIMITED_ATTENDANCE",
            )
        )
        if limited_role is None:
            limited_role = Role(
                organization_id=org_a.id,
                code="E2E_LIMITED_ATTENDANCE",
                name="E2E Limited Attendance",
                description="Attendance without exceptional non-working-day rights",
                scope_level="SCHOOL",
                data_scope="SCHOOL",
                is_system=False,
            )
            session.add(limited_role)
            await session.flush()
            admin_links = (
                await session.scalars(
                    select(RolePermission).where(
                        RolePermission.role_id == school_admin_role.id
                    )
                )
            ).all()
            for link in admin_links:
                permission = await session.get(Permission, link.permission_id)
                if permission is not None and permission.code not in excluded:
                    session.add(
                        RolePermission(
                            id=gen_ulid(),
                            role_id=limited_role.id,
                            permission_id=permission.id,
                        )
                    )
        await grant(mem_limited, limited_role)

    await engine.dispose()
    print(
        "E2E seed complete: admin.a@e2e.local, admin.b@e2e.local, "
        "limited.a@e2e.local, platform.admin@e2e.local"
    )


if __name__ == "__main__":
    asyncio.run(main())
