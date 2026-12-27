"""Shared helpers for School Operations services (tenant guard, audit snapshot)."""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import RequestContext
from app.core.errors import ForbiddenError


def require_school(ctx: RequestContext) -> str:
    """Return the school id or fail closed.

    Platform administrators get no direct school operational access; they use
    the read-only aggregate platform endpoints instead.
    """
    if ctx.school_id is None:
        raise ForbiddenError("No school context is set for this request.")
    if ctx.is_platform_admin:
        raise ForbiddenError(
            "Platform administrators can only view aggregated operations oversight.",
            code="PLATFORM_OPERATIONS_AGGREGATE_ONLY",
        )
    return ctx.school_id


def snapshot(obj: object, fields: list[str]) -> dict:
    data: dict = {}
    for field in fields:
        value = getattr(obj, field, None)
        if isinstance(value, (date, datetime)):
            data[field] = value.isoformat()
        elif isinstance(value, Decimal):
            data[field] = float(value)
        else:
            data[field] = value
    return data


async def advisory_lock(session: AsyncSession, key: str) -> None:
    """Transaction-scoped advisory lock keyed by an arbitrary string."""
    await session.execute(
        text("SELECT pg_advisory_xact_lock(hashtext(:key)::bigint)"),
        {"key": key},
    )
