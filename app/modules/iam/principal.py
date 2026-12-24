"""Resolves an authenticated user into a `Principal` for one request.

This is the single place where "who is this and what may they touch" is decided.
Everything downstream — route guards, repository filters, the RLS GUCs —
consumes its output. Keeping it in one function is what makes the tenant
isolation test suite meaningful: there is one code path to attack.

The active school is chosen as follows:
  1. If the caller sent `X-School-ID`, it must be among their active
     memberships. Otherwise 403 — the same 403 whether the school does not
     exist or the caller is simply not a member, so the header cannot be used
     to enumerate tenants.
  2. Otherwise, the caller's default membership.
  3. Otherwise, if they have exactly one, that one.
  4. Otherwise none, and school-scoped routes will reject the request.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, date, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import noload, selectinload

from app.core.errors import (
    AccountInactiveError,
    AuthenticationError,
    TenantContextError,
)
from app.core.permissions import DataScope
from app.db.rls import clear_principal_identity, set_principal_context, set_tenant_context
from app.modules.iam.enums import MembershipStatus, SchoolStatus, UserStatus
from app.modules.iam.models import (
    Membership,
    MembershipRole,
    Organization,
    Role,
    RolePermission,
    School,
    User,
)


@dataclass(slots=True)
class Principal:
    user_id: str
    person_id: str | None
    email: str | None
    organization_id: str | None
    school_id: str | None
    accessible_school_ids: frozenset[str] = frozenset()
    permissions: frozenset[str] = frozenset()
    permission_scopes: dict[str, DataScope] = field(default_factory=dict)
    role_codes: frozenset[str] = frozenset()
    scope: DataScope | None = None
    is_platform_admin: bool = False


async def resolve_principal(
    session: AsyncSession,
    *,
    user_id: str,
    requested_school_id: str | None = None,
    target_school_id: str | None = None,
    target_organization_id: str | None = None,
) -> Principal:
    user = await _load_user(session, user_id)

    if user.is_platform_admin:
        return await _platform_principal(
            session,
            user,
            target_school_id=target_school_id,
            target_organization_id=target_organization_id,
        )

    await set_principal_context(session, user_id=user_id)
    memberships = await _load_active_memberships(session, user_id)
    if not memberships:
        await set_tenant_context(session, school_id=None, organization_id=None)
        return Principal(
            user_id=user.id,
            person_id=user.person_id,
            email=user.email,
            organization_id=None,
            school_id=None,
        )

    organization_id, active_school_id, accessible = await _select_tenant_context(
        session, memberships, requested_school_id
    )
    await set_tenant_context(session, school_id=active_school_id, organization_id=organization_id)
    await clear_principal_identity(session)

    detailed_memberships = await _load_active_memberships(
        session, user_id, organization_id=organization_id, with_grants=True
    )
    applicable = [
        m
        for m in detailed_memberships
        if m.organization_id == organization_id
        and (m.school_id is None or m.school_id == active_school_id)
    ]
    permissions, scopes, role_codes = _collect_grants(applicable)

    return Principal(
        user_id=user.id,
        person_id=user.person_id,
        email=user.email,
        organization_id=organization_id,
        school_id=active_school_id,
        accessible_school_ids=frozenset(accessible),
        permissions=frozenset(permissions),
        permission_scopes=scopes,
        role_codes=frozenset(role_codes),
        scope=DataScope.strongest(set(scopes.values())) if scopes else None,
        is_platform_admin=False,
    )


async def _load_user(session: AsyncSession, user_id: str) -> User:
    user = await session.get(User, user_id)
    if user is None or user.deleted_at is not None:
        raise AuthenticationError()
    if user.status != UserStatus.ACTIVE.value:
        raise AccountInactiveError()
    return user


async def _load_active_memberships(
    session: AsyncSession,
    user_id: str,
    *,
    organization_id: str | None = None,
    with_grants: bool = False,
) -> list[Membership]:
    today = date.today()
    stmt = select(Membership).where(
        Membership.user_id == user_id,
        Membership.status == MembershipStatus.ACTIVE.value,
    )
    if organization_id is not None:
        stmt = stmt.where(Membership.organization_id == organization_id)
    if with_grants:
        stmt = stmt.options(
            selectinload(Membership.role_links)
            .selectinload(MembershipRole.role)
            .selectinload(Role.permission_links)
            .selectinload(RolePermission.permission)
        ).execution_options(populate_existing=True)
    else:
        stmt = stmt.options(noload(Membership.role_links))
    rows = list((await session.scalars(stmt)).unique().all())
    return [m for m in rows if _within_dates(m, today)]


def _within_dates(membership: Membership, today: date) -> bool:
    if membership.start_date and membership.start_date > today:
        return False
    return not (membership.end_date and membership.end_date < today)


async def _accessible_school_ids(
    session: AsyncSession,
    memberships: list[Membership],
    organization_id: str,
) -> set[str]:
    """Explicit school memberships, plus every school in the org when the user
    holds an org-level membership (school_id IS NULL)."""
    explicit = {m.school_id for m in memberships if m.school_id is not None and m.organization_id == organization_id}
    has_org_level = any(m.school_id is None and m.organization_id == organization_id for m in memberships)

    if has_org_level:
        stmt = (
            select(School.id)
            .where(
                School.organization_id == organization_id,
                School.deleted_at.is_(None),
                School.status.in_([SchoolStatus.ACTIVE.value, SchoolStatus.SETUP.value]),
            )
        )
        explicit |= set((await session.scalars(stmt)).all())
    return explicit


async def _select_tenant_context(
    session: AsyncSession,
    memberships: list[Membership],
    requested: str | None,
) -> tuple[str, str | None, set[str]]:
    org_ids = list(dict.fromkeys(m.organization_id for m in memberships))
    accessible_by_org: dict[str, set[str]] = {}
    for org_id in org_ids:
        org_memberships = [m for m in memberships if m.organization_id == org_id]
        await set_tenant_context(session, school_id=None, organization_id=org_id)
        accessible_by_org[org_id] = await _accessible_school_ids(session, org_memberships, org_id)

    if requested is not None:
        for org_id in org_ids:
            if requested in accessible_by_org[org_id]:
                return org_id, requested, accessible_by_org[org_id]
        raise TenantContextError()

    preferred_org = _preferred_org_id(memberships, org_ids)
    accessible = accessible_by_org.get(preferred_org, set())
    active = _default_school_for_org(memberships, preferred_org, accessible)
    return preferred_org, active, accessible


def _preferred_org_id(memberships: list[Membership], org_ids: list[str]) -> str:
    default_membership = next(
        (m for m in memberships if m.is_default),
        None,
    )
    if default_membership is not None:
        return default_membership.organization_id
    for org_id in org_ids:
        org_memberships = [m for m in memberships if m.organization_id == org_id]
        if any(m.school_id is not None for m in org_memberships):
            return org_id
    return org_ids[0]


def _default_school_for_org(
    memberships: list[Membership], organization_id: str, accessible: set[str]
) -> str | None:
    default = next(
        (
            m.school_id
            for m in memberships
            if m.is_default and m.organization_id == organization_id and m.school_id
        ),
        None,
    )
    if default is not None and default in accessible:
        return default
    if len(accessible) == 1:
        return next(iter(accessible))
    return None


def _collect_grants(
    memberships: list[Membership],
) -> tuple[set[str], dict[str, DataScope], set[str]]:
    now = datetime.now(UTC)
    permission_scopes: dict[str, DataScope] = {}
    role_codes: set[str] = set()

    for membership in memberships:
        for link in membership.role_links:
            if link.expires_at is not None and link.expires_at <= now:
                continue
            role = link.role
            if role is None or role.archived_at is not None:
                continue
            role_codes.add(role.code)
            grant_scope = DataScope(link.data_scope) if link.data_scope else DataScope(role.data_scope)

            for perm_link in role.permission_links:
                if perm_link.permission is None:
                    continue
                perm_scope = (
                    DataScope(perm_link.data_scope) if perm_link.data_scope else grant_scope
                )
                code = perm_link.permission.code
                existing = permission_scopes.get(code)
                if existing is None or perm_scope.strength() > existing.strength():
                    permission_scopes[code] = perm_scope

    return set(permission_scopes), permission_scopes, role_codes


async def _platform_principal(
    session: AsyncSession,
    user: User,
    *,
    target_school_id: str | None,
    target_organization_id: str | None,
) -> Principal:
    """Resolve an explicit platform target without any tenant-wide DB bypass.

    Platform staff may read the narrow platform catalog (organization, school,
    role and membership metadata), but tenant rows remain behind fail-closed
    RLS. If the request selects a school or organization, we validate it and
    bind that context for the transaction. Otherwise only catalog reads work.
    """
    await set_principal_context(session, user_id=user.id)
    await set_tenant_context(
        session, school_id=None, organization_id=None, platform_catalog=True
    )

    organization_id: str | None = None
    school_id: str | None = None
    if target_school_id is not None:
        school = await session.get(School, target_school_id)
        if school is None or school.deleted_at is not None:
            raise TenantContextError()
        school_id = school.id
        organization_id = school.organization_id
        if target_organization_id is not None and target_organization_id != organization_id:
            raise TenantContextError()
    elif target_organization_id is not None:
        organization = await session.get(Organization, target_organization_id)
        if organization is None or organization.deleted_at is not None:
            raise TenantContextError()
        organization_id = organization.id

    await set_tenant_context(
        session,
        school_id=school_id,
        organization_id=organization_id,
        platform_catalog=True,
    )
    await clear_principal_identity(session)

    return Principal(
        user_id=user.id,
        person_id=user.person_id,
        email=user.email,
        organization_id=organization_id,
        school_id=school_id,
        accessible_school_ids=frozenset({school_id}) if school_id else frozenset(),
        role_codes=frozenset({"SUPER_ADMIN"}),
        scope=DataScope.PLATFORM,
        is_platform_admin=True,
    )
