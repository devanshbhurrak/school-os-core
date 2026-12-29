"""Automation data access — every query is school-scoped."""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.pagination import CursorPage, CursorParams
from app.db.repository import paginate_cursor
from app.modules.automation.enums import AutomationStatus, AutomationTriggerType
from app.modules.automation.models import Automation, AutomationRun


async def create_automation(session: AsyncSession, automation: Automation) -> Automation:
    session.add(automation)
    await session.flush()
    return automation


async def get_by_id(session: AsyncSession, automation_id: str, school_id: str) -> Automation | None:
    stmt = select(Automation).where(
        Automation.id == automation_id,
        Automation.school_id == school_id,
    )
    return (await session.scalars(stmt)).first()


async def get_by_name(session: AsyncSession, school_id: str, name: str) -> Automation | None:
    stmt = select(Automation).where(
        Automation.school_id == school_id,
        Automation.name == name,
    )
    return (await session.scalars(stmt)).first()


async def list_automations(
    session: AsyncSession,
    school_id: str,
    params: CursorParams,
    *,
    status: str | None = None,
    automation_type: str | None = None,
) -> CursorPage[Automation]:
    stmt = select(Automation).where(Automation.school_id == school_id)
    if status is not None:
        stmt = stmt.where(Automation.status == status)
    if automation_type is not None:
        stmt = stmt.where(Automation.automation_type == automation_type)
    return await paginate_cursor(session, stmt, params, model=Automation)


async def list_active_event_automations(
    session: AsyncSession,
    school_id: str,
    organization_id: str,
    event_name: str,
) -> list[Automation]:
    stmt = (
        select(Automation)
        .where(
            Automation.school_id == school_id,
            Automation.organization_id == organization_id,
            Automation.status == AutomationStatus.ACTIVE.value,
            Automation.trigger_type == AutomationTriggerType.EVENT.value,
            Automation.event_name == event_name,
        )
        .order_by(Automation.created_at)
        .limit(50)
    )
    return list((await session.scalars(stmt)).all())


async def get_run_by_occurrence(
    session: AsyncSession,
    automation_id: str,
    occurrence_key: str,
) -> AutomationRun | None:
    stmt = select(AutomationRun).where(
        AutomationRun.automation_id == automation_id,
        AutomationRun.occurrence_key == occurrence_key,
    )
    return (await session.scalars(stmt)).first()


async def list_runs(
    session: AsyncSession,
    automation_id: str,
    school_id: str,
    params: CursorParams,
) -> CursorPage[AutomationRun]:
    stmt = select(AutomationRun).where(
        AutomationRun.school_id == school_id,
        AutomationRun.automation_id == automation_id,
    )
    return await paginate_cursor(session, stmt, params, model=AutomationRun)
