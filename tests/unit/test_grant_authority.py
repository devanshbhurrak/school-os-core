"""Unit tests for role-grant authority checks."""
from __future__ import annotations

import pytest

from app.core.context import RequestContext
from app.core.errors import ForbiddenError
from app.core.permissions import DataScope
from app.modules.iam.models import Permission, Role, RolePermission
from app.modules.iam.roles.authority import assert_grantable_role


def _ctx(*, scope: DataScope, permissions: set[str], platform_admin: bool = False) -> RequestContext:
    return RequestContext(
        user_id="user",
        person_id=None,
        email=None,
        organization_id="org",
        school_id="school",
        accessible_school_ids=frozenset({"school"}),
        permissions=frozenset(permissions),
        permission_scopes={code: scope for code in permissions},
        scope=scope,
        is_platform_admin=platform_admin,
    )


def _role(*, data_scope: DataScope, code: str, scope_level: str = "SCHOOL") -> Role:
    permission = Permission(code="people.person.read", module="people", resource="person", action="read", description="x")
    role = Role(
        organization_id="org",
        code="CUSTOM",
        name="Custom",
        scope_level=scope_level,
        data_scope=data_scope.value,
    )
    role.permission_links = [RolePermission(permission=permission)]
    return role


async def test_school_admin_cannot_grant_broader_scope() -> None:
    ctx = _ctx(scope=DataScope.SCHOOL, permissions={"people.person.read"})
    role = _role(data_scope=DataScope.PLATFORM, code="people.person.read")
    with pytest.raises(ForbiddenError):
        await assert_grantable_role(None, ctx, role)


async def test_school_admin_cannot_grant_unheld_permission() -> None:
    ctx = _ctx(scope=DataScope.SCHOOL, permissions=set())
    role = _role(data_scope=DataScope.SCHOOL, code="people.person.read")
    with pytest.raises(ForbiddenError):
        await assert_grantable_role(None, ctx, role)


async def test_school_admin_cannot_grant_organization_level_role() -> None:
    ctx = _ctx(scope=DataScope.SCHOOL, permissions={"people.person.read"})
    role = _role(
        data_scope=DataScope.SCHOOL,
        code="people.person.read",
        scope_level="ORGANIZATION",
    )
    with pytest.raises(ForbiddenError):
        await assert_grantable_role(None, ctx, role)


async def test_caller_can_grant_permission_at_own_scope() -> None:
    ctx = _ctx(scope=DataScope.SCHOOL, permissions={"people.person.read"})
    role = _role(data_scope=DataScope.SCHOOL, code="people.person.read")
    await assert_grantable_role(None, ctx, role)
