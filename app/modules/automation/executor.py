"""Automation execution via the transactional outbox.

Scheduled automations enqueue an ``AUTOMATION_SCHEDULED`` outbox row delayed
until the next school-local occurrence. Event automations are evaluated after
their source outbox event handler runs. The dispatcher provides locking,
bounded retries and dead-lettering; this executor adds occurrence-level
idempotency through ``automation_runs(automation_id, occurrence_key)``.
"""
from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.context import RequestContext
from app.modules.automation import repository
from app.modules.automation.actions import execute_action
from app.modules.automation.enums import (
    AutomationRunStatus,
    AutomationStatus,
    AutomationTriggerType,
)
from app.modules.automation.models import Automation, AutomationRun
from app.modules.automation.rules import next_run_for_automation
from app.modules.intelligence.periods import school_timezone
from app.modules.platform_.audit.service import audit
from app.modules.platform_.outbox.service import publish as publish_event

logger = logging.getLogger(__name__)


def _aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


def _parse_iso(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value))
    except ValueError:
        return None
    return _aware(parsed)


def _system_ctx(automation: Automation, request_id: str | None = None) -> RequestContext:
    return RequestContext(
        user_id="",
        person_id=None,
        email=None,
        organization_id=automation.organization_id,
        school_id=automation.school_id,
        accessible_school_ids=frozenset(),
        permissions=frozenset(),
        request_id=request_id or "",
    )


async def _audit_execution(
    session: AsyncSession,
    automation: Automation,
    action: str,
    summary: str,
    after: dict,
    request_id: str | None = None,
) -> None:
    await audit(
        session,
        _system_ctx(automation, request_id),
        action=action,
        entity_type="automation",
        entity_id=automation.id,
        summary=summary[:400],
        after=after,
        organization_id=automation.organization_id,
        school_id=automation.school_id,
    )


async def _schedule_next(
    session: AsyncSession, automation: Automation, *, now_utc: datetime
) -> None:
    if automation.status != AutomationStatus.ACTIVE.value:
        return
    if automation.trigger_type != AutomationTriggerType.SCHEDULED.value:
        automation.next_run_at = None
        return
    tz_name = await school_timezone(session, automation.school_id)
    next_run = next_run_for_automation(
        frequency=automation.schedule_frequency or "DAILY",
        run_time=automation.schedule_time or "09:00",
        day_of_week=automation.schedule_day_of_week,
        day_of_month=automation.schedule_day_of_month,
        tz_name=tz_name,
        now_utc=now_utc,
    )
    automation.next_run_at = next_run
    probability_occurrence = next_run.isoformat()
    await publish_event(
        session,
        "AUTOMATION_SCHEDULED",
        payload={
            "automation_id": automation.id,
            "occurrence_key": probability_occurrence,
            "scheduled_for": probability_occurrence,
        },
        organization_id=automation.organization_id,
        school_id=automation.school_id,
        entity_type="automation",
        entity_id=automation.id,
        next_attempt_at=next_run,
    )


async def _execute_once(
    session: AsyncSession,
    automation: Automation,
    *,
    trigger_type: str,
    occurrence_key: str,
    scheduled_for: datetime | None,
    event_context: dict | None = None,
    request_id: str | None = None,
) -> int:
    now = datetime.now(UTC)
    existing = await repository.get_run_by_occurrence(
        session, automation.id, occurrence_key
    )
    if existing is not None and existing.status in (
        AutomationRunStatus.SUCCEEDED.value,
        AutomationRunStatus.SKIPPED.value,
    ):
        return 0

    if existing is not None:
        run = existing
        run.attempts += 1
        run.status = AutomationRunStatus.RUNNING.value
        run.finished_at = None
        run.error_message = None
        await session.flush()
    else:
        run = AutomationRun(
            automation_id=automation.id,
            school_id=automation.school_id,
            organization_id=automation.organization_id,
            trigger_type=trigger_type,
            occurrence_key=occurrence_key,
            status=AutomationRunStatus.RUNNING.value,
            attempts=1,
            scheduled_for=scheduled_for,
            started_at=now,
            result_summary={},
        )
        try:
            async with session.begin_nested():
                session.add(run)
                await session.flush()
        except IntegrityError:
            # A concurrent worker claimed this occurrence first.
            existing = await repository.get_run_by_occurrence(
                session, automation.id, occurrence_key
            )
            if existing is None:
                raise
            if existing.status in (
                AutomationRunStatus.SUCCEEDED.value,
                AutomationRunStatus.SKIPPED.value,
            ):
                return 0
            run = existing
            run.attempts += 1
            run.status = AutomationRunStatus.RUNNING.value
            run.finished_at = None
            run.error_message = None
            await session.flush()

    try:
        # Roll back only the action's partial writes on failure; the failed run
        # and audit record below remain in the caller's transaction.
        async with session.begin_nested():
            run_status, summary, recipients = await execute_action(
                session,
                automation,
                occurrence_key=occurrence_key,
                event_context=event_context,
            )
    except Exception as exc:
        finished = datetime.now(UTC)
        run.status = AutomationRunStatus.FAILED.value
        run.finished_at = finished
        run.error_message = f"{type(exc).__name__}: {exc}"[:1000]
        automation.last_error = run.error_message
        await session.flush()
        await _audit_execution(
            session,
            automation,
            "AUTOMATION_EXECUTION_FAILED",
            f"Automation execution failed on attempt {run.attempts}",
            {
                "automation_id": automation.id,
                "automation_type": automation.automation_type,
                "attempts": run.attempts,
                "error_type": type(exc).__name__,
            },
            request_id,
        )
        raise

    finished = datetime.now(UTC)
    run.status = run_status
    run.finished_at = finished
    run.result_summary = summary
    run.error_message = None
    automation.last_run_at = finished
    automation.last_error = None
    if trigger_type == AutomationTriggerType.SCHEDULED.value:
        await _schedule_next(session, automation, now_utc=finished)
    await session.flush()

    await _audit_execution(
        session,
        automation,
        "AUTOMATION_EXECUTED",
        f"Automation executed (status={run_status}, recipients={recipients})",
        {
            "automation_id": automation.id,
            "automation_type": automation.automation_type,
            "trigger_type": trigger_type,
            "status": run_status,
            "recipients": recipients,
            "result_summary": summary,
        },
        request_id,
    )
    return recipients


async def handle_scheduled_event(
    session: AsyncSession,
    payload: dict[str, Any],
    envelope: dict[str, Any],
) -> int:
    """Outbox handler for ``AUTOMATION_SCHEDULED``."""
    org_id = envelope.get("organization_id")
    school_id = envelope.get("school_id")
    automation_id = payload.get("automation_id") or envelope.get("entity_id")
    occurrence_key = str(payload.get("occurrence_key") or "")
    if not (org_id and school_id and automation_id and occurrence_key):
        logger.warning(
            "automation_event_missing_refs",
            extra={"event_id": envelope.get("event_id")},
        )
        return 0

    automation = await repository.get_by_id(session, str(automation_id), str(school_id))
    if automation is None or automation.organization_id != org_id:
        return 0
    if automation.status != AutomationStatus.ACTIVE.value:
        return 0
    if automation.trigger_type != AutomationTriggerType.SCHEDULED.value:
        return 0

    scheduled_for = _parse_iso(payload.get("scheduled_for"))
    if scheduled_for is not None and (
        automation.next_run_at is None or _aware(automation.next_run_at) != scheduled_for
    ):
        # Stale event after rescheduling/pausing; idempotent no-op.
        return 0

    try:
        return await _execute_once(
            session,
            automation,
            trigger_type=AutomationTriggerType.SCHEDULED.value,
            occurrence_key=occurrence_key,
            scheduled_for=scheduled_for,
            request_id=envelope.get("request_id"),
        )
    except Exception:
        # The outbox dispatcher will dead-letter the event after the final
        # attempt. Advance the schedule before that happens so one failed
        # occurrence never stops future runs of an ACTIVE automation.
        attempt = int(envelope.get("attempt") or 0)
        if (
            attempt >= get_settings().outbox_max_attempts
            and automation.status == AutomationStatus.ACTIVE.value
        ):
            await _schedule_next(session, automation, now_utc=datetime.now(UTC))
        raise


async def process_event_trigger(
    session: AsyncSession,
    *,
    event_name: str,
    payload: dict[str, Any],
    envelope: dict[str, Any],
) -> int:
    """Evaluate active event-triggered automations for a domain outbox event."""
    org_id = envelope.get("organization_id")
    school_id = envelope.get("school_id")
    event_id = envelope.get("event_id")
    if not (org_id and school_id and event_id):
        return 0
    automations = await repository.list_active_event_automations(
        session, str(school_id), str(org_id), event_name
    )
    total = 0
    for automation in automations:
        total += await _execute_once(
            session,
            automation,
            trigger_type=AutomationTriggerType.EVENT.value,
            occurrence_key=str(event_id),
            scheduled_for=None,
            event_context={"event_name": event_name, "payload": payload},
            request_id=envelope.get("request_id"),
        )
    return total
