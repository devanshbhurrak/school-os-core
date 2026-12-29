"""Shared tenant guard for intelligence, AI and automation services."""
from __future__ import annotations

from app.core.context import RequestContext
from app.core.errors import ForbiddenError


def require_school(ctx: RequestContext) -> str:
    """Return the school id or fail closed.

    Platform administrators get no direct school-level intelligence, AI or
    automation access. They use the read-only aggregate platform endpoints.
    Tenant scope always comes from the authenticated membership context, never
    from a client-supplied identifier.
    """
    if ctx.school_id is None:
        raise ForbiddenError("No school context is set for this request.", code="TENANT_CONTEXT")
    if ctx.organization_id is None:
        raise ForbiddenError(
            "No organization context is set for this request.", code="TENANT_CONTEXT"
        )
    if ctx.is_platform_admin:
        raise ForbiddenError(
            "Platform administrators can only view aggregated intelligence oversight.",
            code="PLATFORM_INTELLIGENCE_AGGREGATE_ONLY",
        )
    return ctx.school_id
