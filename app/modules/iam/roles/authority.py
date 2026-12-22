"""Authority checks for granting roles and permissions."""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import RequestContext
from app.core.errors import ForbiddenError, InvalidRequestError
from app.core.permissions import DataScope, registry
from app.modules.iam.models import Permission, Role

_SCOPE_LEVELS = {
    "SCHOOL": DataScope.SCHOOL,
    "ORGANIZATION": DataScope.ORGANIZATION,
    "PLATFORM": DataScope.PLATFORM,
}


async def assert_grantable_scope(ctx: RequestContext, data_scope: DataScope) -> None:
    """Reject a scope broader than the caller's own effective scope."""
    if ctx.is_platform_admin:
        return
    if ctx.scope is None or ctx.scope.strength() < data_scope.strength():
        raise ForbiddenError(f"Cannot grant at {data_scope.value} scope.")


async def assert_grantable_scope_level(ctx: RequestContext, scope_level: str) -> None:
    """Reject a role placement broader than the caller's own scope."""
    value = scope_level.value if hasattr(scope_level, "value") else scope_level
    await assert_grantable_scope(ctx, _SCOPE_LEVELS[value])


async def assert_grantable_permission_codes(
    session: AsyncSession,
    ctx: RequestContext,
    codes: list[str],
    data_scope: DataScope,
) -> None:
    """Reject grants above the caller's own permission and data scope."""
    if ctx.is_platform_admin:
        return

    rows = {
        row.code: row
        for row in (await session.scalars(select(Permission).where(Permission.code.in_(codes)))).all()
    }
    missing = sorted(set(codes) - set(rows))
    if missing:
        raise InvalidRequestError(
            "One or more permission codes are unknown.",
            code="UNKNOWN_PERMISSION_CODES",
            details={"codes": missing},
        )

    await assert_grantable_scope(ctx, data_scope)
    for code in codes:
        declared = registry.get(code)
        platform_only = bool(declared.platform_only) if declared else bool(rows[code].platform_only)
        if platform_only:
            raise ForbiddenError(
                f"Permission {code!r} is platform-only.", code="PLATFORM_PERMISSION"
            )
        if not ctx.has_permission(code):
            raise ForbiddenError(f"Cannot grant permission {code!r} you do not hold.")
        held_scope = ctx.effective_scope_for(code)
        if held_scope is None or held_scope.strength() < data_scope.strength():
            raise ForbiddenError(
                f"Cannot grant permission {code!r} at {data_scope.value} scope."
            )


async def assert_grantable_role(
    session: AsyncSession,
    ctx: RequestContext,
    role: Role,
    granted_scope: DataScope | None = None,
) -> None:
    """Reject a role grant whose permissions or scope exceed the caller's."""
    if ctx.is_platform_admin:
        return
    if role.is_system and role.organization_id is None and role.scope_level == "PLATFORM":
        raise ForbiddenError("This role cannot be granted.")

    await assert_grantable_scope_level(ctx, role.scope_level)
    role_scope = DataScope(role.data_scope)
    if granted_scope is not None and granted_scope.strength() > role_scope.strength():
        raise ForbiddenError("Grant scope exceeds the role's own data scope.")
    effective_scope = granted_scope or role_scope
    await assert_grantable_scope(ctx, effective_scope)

    for link in role.permission_links:
        if link.permission is None:
            continue
        code = link.permission.code
        declared = registry.get(code)
        platform_only = bool(declared.platform_only) if declared else bool(link.permission.platform_only)
        if platform_only:
            raise ForbiddenError(
                f"Role {role.code!r} contains a platform-only permission.",
                code="PLATFORM_PERMISSION",
            )
        if not ctx.has_permission(code):
            raise ForbiddenError(
                f"Role {role.code!r} contains permission {code!r} you do not hold."
            )
        held_scope = ctx.effective_scope_for(code)
        link_scope = DataScope(link.data_scope) if link.data_scope else effective_scope
        if held_scope is None or held_scope.strength() < link_scope.strength():
            raise ForbiddenError(
                f"Role {role.code!r} exceeds your scope for {code!r}."
            )
