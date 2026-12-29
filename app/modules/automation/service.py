"""Automation CRUD and lifecycle transitions."""
from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import RequestContext
from app.core.errors import (
    ConflictError,
    DuplicateError,
    ForbiddenError,
    InvalidRequestError,
    NotFoundError,
    StaleResourceError,
)
from app.core.pagination import CursorPage, CursorParams
from app.modules.automation import repository, rules
from app.modules.automation.enums import (
    AutomationStatus,
    AutomationTriggerType,
)
from app.modules.automation.models import Automation, AutomationRun
from app.modules.automation.permissions import (
    P_AUTOMATION_ACTIVATE,
    P_AUTOMATION_ARCHIVE,
    P_AUTOMATION_CREATE,
    P_AUTOMATION_LIST,
    P_AUTOMATION_PAUSE,
    P_AUTOMATION_READ,
    P_AUTOMATION_RUN_LIST,
    P_AUTOMATION_UPDATE,
)
from app.modules.automation.schemas import AutomationCreate, AutomationUpdate
from app.modules.intelligence.common import require_school
from app.modules.intelligence.periods import school_timezone
from app.modules.platform_.audit.service import audit
from app.modules.platform_.outbox.service import publish as publish_event


def _require_permission(ctx: RequestContext, code: str) -> None:
    if ctx.effective_scope_for(code) is None:
        raise ForbiddenError(f"Missing permission: {code}")


def _snapshot(automation: Automation) -> dict[str, Any]:
    return {
        "id": automation.id,
        "name": automation.name,
        "description": automation.description,
        "automation_type": automation.automation_type,
        "trigger_type": automation.trigger_type,
        "schedule_frequency": automation.schedule_frequency,
        "schedule_time": automation.schedule_time,
        "schedule_day_of_week": automation.schedule_day_of_week,
        "schedule_day_of_month": automation.schedule_day_of_month,
        "event_name": automation.event_name,
        "conditions": automation.conditions,
        "action_config": automation.action_config,
        "status": automation.status,
        "next_run_at": automation.next_run_at.isoformat() if automation.next_run_at else None,
        "last_run_at": automation.last_run_at.isoformat() if automation.last_run_at else None,
        "last_error": automation.last_error,
        "version": automation.version,
    }


def _clean_name(name: str | None) -> str:
    if name is None or not name.strip():
        raise InvalidRequestError("Automation name is required.", code="AUTOMATION_NAME_REQUIRED")
    return name.strip()


async def list_automations(
    session: AsyncSession,
    ctx: RequestContext,
    params: CursorParams,
    *,
    status: str | None = None,
    automation_type: str | None = None,
) -> CursorPage[Automation]:
    school_id = require_school(ctx)
    _require_permission(ctx, P_AUTOMATION_LIST.code)
    return await repository.list_automations(
        session, school_id, params, status=status, automation_type=automation_type
    )


async def _get_or_404(
    session: AsyncSession, school_id: str, automation_id: str
) -> Automation:
    automation = await repository.get_by_id(session, automation_id, school_id)
    if automation is None:
        raise NotFoundError("The automation was not found.", code="AUTOMATION_NOT_FOUND")
    return automation


async def get_automation(
    session: AsyncSession, ctx: RequestContext, automation_id: str
) -> Automation:
    school_id = require_school(ctx)
    _require_permission(ctx, P_AUTOMATION_READ.code)
    return await _get_or_404(session, school_id, automation_id)


async def create_automation(
    session: AsyncSession, ctx: RequestContext, payload: AutomationCreate
) -> Automation:
    school_id = require_school(ctx)
    _require_permission(ctx, P_AUTOMATION_CREATE.code)
    if ctx.organization_id is None:  # pragma: no cover - require_school checks org
        raise ForbiddenError("No organization context is set for this request.", code="TENANT_CONTEXT")

    name = _clean_name(payload.name)
    schedule = rules.validate_trigger_and_schedule(
        payload.automation_type,
        trigger_type=payload.trigger_type,
        schedule_frequency=payload.schedule_frequency,
        schedule_time=payload.schedule_time,
        schedule_day_of_week=payload.schedule_day_of_week,
        schedule_day_of_month=payload.schedule_day_of_month,
        event_name=payload.event_name,
    )
    conditions = rules.validate_conditions(payload.automation_type, payload.conditions)
    action_config = rules.validate_action_config(payload.action_config)

    existing = await repository.get_by_name(session, school_id, name)
    if existing is not None:
        raise DuplicateError(
            "An automation with this name already exists.",
            code="AUTOMATION_NAME_TAKEN",
        )

    automation = Automation(
        school_id=school_id,
        organization_id=ctx.organization_id,
        name=name,
        description=payload.description,
        automation_type=payload.automation_type,
        status=AutomationStatus.DRAFT.value,
        conditions=conditions,
        action_config=action_config,
        created_by_id=ctx.user_id,
        updated_by_id=ctx.user_id,
        **schedule,
    )
    try:
        await repository.create_automation(session, automation)
    except IntegrityError as exc:
        raise DuplicateError(
            "An automation with this name already exists.",
            code="AUTOMATION_NAME_TAKEN",
        ) from exc

    await audit(
        session,
        ctx,
        action="AUTOMATION_CREATED",
        entity_type="automation",
        entity_id=automation.id,
        summary=f"Automation {automation.name} created",
        after=_snapshot(automation),
    )
    return automation


async def update_automation(
    session: AsyncSession,
    ctx: RequestContext,
    automation_id: str,
    payload: AutomationUpdate,
) -> Automation:
    school_id = require_school(ctx)
    _require_permission(ctx, P_AUTOMATION_UPDATE.code)
    automation = await _get_or_404(session, school_id, automation_id)
    if automation.status not in (
        AutomationStatus.DRAFT.value,
        AutomationStatus.PAUSED.value,
    ):
        raise ConflictError(
            "Pause the automation before editing it.",
            code="AUTOMATION_NOT_EDITABLE",
            details={"status": automation.status},
        )
    if payload.version != automation.version:
        raise StaleResourceError()

    before = _snapshot(automation)
    fields = payload.model_fields_set

    name = _clean_name(payload.name) if "name" in fields else automation.name
    automation_type = (
        payload.automation_type
        if "automation_type" in fields and payload.automation_type is not None
        else automation.automation_type
    )
    trigger_type = (
        payload.trigger_type
        if "trigger_type" in fields and payload.trigger_type is not None
        else automation.trigger_type
    )
    schedule_frequency = (
        payload.schedule_frequency
        if "schedule_frequency" in fields
        else automation.schedule_frequency
    )
    schedule_time = payload.schedule_time if "schedule_time" in fields else automation.schedule_time
    schedule_day_of_week = (
        payload.schedule_day_of_week
        if "schedule_day_of_week" in fields
        else automation.schedule_day_of_week
    )
    schedule_day_of_month = (
        payload.schedule_day_of_month
        if "schedule_day_of_month" in fields
        else automation.schedule_day_of_month
    )
    event_name = payload.event_name if "event_name" in fields else automation.event_name

    schedule = rules.validate_trigger_and_schedule(
        automation_type,
        trigger_type=trigger_type,
        schedule_frequency=schedule_frequency,
        schedule_time=schedule_time,
        schedule_day_of_week=schedule_day_of_week,
        schedule_day_of_month=schedule_day_of_month,
        event_name=event_name,
    )
    raw_conditions = payload.conditions if "conditions" in fields else automation.conditions
    if raw_conditions is None:
        raise InvalidRequestError(
            "Automation conditions must be an object.", code="AUTOMATION_INVALID_CONDITIONS"
        )
    conditions = rules.validate_conditions(automation_type, raw_conditions)
    raw_action = payload.action_config if "action_config" in fields else automation.action_config
    if raw_action is None:
        raise InvalidRequestError(
            "Automation action configuration must be an object.",
            code="AUTOMATION_INVALID_ACTION_CONFIG",
        )
    action_config = rules.validate_action_config(raw_action)

    if name != automation.name:
        duplicate = await repository.get_by_name(session, school_id, name)
        if duplicate is not None and duplicate.id != automation.id:
            raise DuplicateError(
                "An automation with this name already exists.",
                code="AUTOMATION_NAME_TAKEN",
            )

    automation.name = name
    if "description" in fields:
        automation.description = payload.description
    automation.automation_type = automation_type
    automation.conditions = conditions
    automation.action_config = action_config
    for key, value in schedule.items():
        setattr(automation, key, value)
    automation.updated_by_id = ctx.user_id
    try:
        await session.flush()
    except IntegrityError as exc:
        raise DuplicateError(
            "An automation with this name already exists.",
            code="AUTOMATION_NAME_TAKEN",
        ) from exc

    await audit(
        session,
        ctx,
        action="AUTOMATION_UPDATED",
        entity_type="automation",
        entity_id=automation.id,
        summary=f"Automation {automation.name} updated",
        before=before,
        after=_snapshot(automation),
    )
    return automation


async def _transition(
    session: AsyncSession,
    ctx: RequestContext,
    automation_id: str,
    version: int,
    *,
    target_status: AutomationStatus,
    permission_code: str,
    audit_action: str,
) -> Automation:
    school_id = require_school(ctx)
    _require_permission(ctx, permission_code)
    automation = await _get_or_404(session, school_id, automation_id)
    rules.assert_transition(automation.status, target_status.value)
    if version != automation.version:
        raise StaleResourceError()

    before_status = automation.status
    now = datetime.now(UTC)
    if target_status == AutomationStatus.ACTIVE:
        automation.status = AutomationStatus.ACTIVE.value
        automation.last_error = None
        if automation.trigger_type == AutomationTriggerType.SCHEDULED.value:
            tz_name = await school_timezone(session, school_id)
            next_run = rules.next_run_for_automation(
                frequency=automation.schedule_frequency or "DAILY",
                run_time=automation.schedule_time or "09:00",
                day_of_week=automation.schedule_day_of_week,
                day_of_month=automation.schedule_day_of_month,
                tz_name=tz_name,
                now_utc=now,
            )
            automation.next_run_at = next_run
            occurrence_key = next_run.isoformat()
            await publish_event(
                session,
                "AUTOMATION_SCHEDULED",
                payload={
                    "automation_id": automation.id,
                    "occurrence_key": occurrence_key,
                    "scheduled_for": occurrence_key,
                },
                ctx=ctx,
                entity_type="automation",
                entity_id=automation.id,
                next_attempt_at=next_run,
            )
        else:
            automation.next_run_at = None
    elif target_status == AutomationStatus.PAUSED:
        automation.status = AutomationStatus.PAUSED.value
        automation.next_run_at = None
    elif target_status == AutomationStatus.ARCHIVED:
        automation.status = AutomationStatus.ARCHIVED.value
        automation.next_run_at = None
        automation.archived_at = now
    else:  # pragma: no cover - transition table prevents this
        raise ConflictError(
            "Unsupported automation transition.", code="INVALID_AUTOMATION_TRANSITION"
        )

    automation.updated_by_id = ctx.user_id
    await session.flush()
    await audit(
        session,
        ctx,
        action=audit_action,
        entity_type="automation",
        entity_id=automation.id,
        summary=f"Automation {automation.name} {before_status} -> {target_status.value}",
        before={"status": before_status},
        after=_snapshot(automation),
    )
    return automation


async def activate_automation(
    session: AsyncSession, ctx: RequestContext, automation_id: str, version: int
) -> Automation:
    return await _transition(
        session,
        ctx,
        automation_id,
        version,
        target_status=AutomationStatus.ACTIVE,
        permission_code=P_AUTOMATION_ACTIVATE.code,
        audit_action="AUTOMATION_ACTIVATED",
    )


async def pause_automation(
    session: AsyncSession, ctx: RequestContext, automation_id: str, version: int
) -> Automation:
    return await _transition(
        session,
        ctx,
        automation_id,
        version,
        target_status=AutomationStatus.PAUSED,
        permission_code=P_AUTOMATION_PAUSE.code,
        audit_action="AUTOMATION_PAUSED",
    )


async def archive_automation(
    session: AsyncSession, ctx: RequestContext, automation_id: str, version: int
) -> Automation:
    return await _transition(
        session,
        ctx,
        automation_id,
        version,
        target_status=AutomationStatus.ARCHIVED,
        permission_code=P_AUTOMATION_ARCHIVE.code,
        audit_action="AUTOMATION_ARCHIVED",
    )


async def list_runs(
    session: AsyncSession,
    ctx: RequestContext,
    automation_id: str,
    params: CursorParams,
) -> CursorPage[AutomationRun]:
    school_id = require_school(ctx)
    _require_permission(ctx, P_AUTOMATION_RUN_LIST.code)
    await _get_or_404(session, school_id, automation_id)
    return await repository.list_runs(session, automation_id, school_id, params)
