"""Platform intelligence oversight — aggregate health only.

No school-level student, employee, AI conversation, prompt, document or private
automation content is exposed here. Counts come from platform metadata tables
and append-only audit metadata.
"""
from __future__ import annotations

from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends
from sqlalchemy import func, select

from app.core.authz import require
from app.core.config import get_settings
from app.core.context import RequestContext
from app.core.errors import ForbiddenError
from app.db.session import SessionDep
from app.modules.platform_.intelligence.permissions import P_PLATFORM_INTELLIGENCE_READ
from app.modules.platform_.intelligence.schemas import PlatformIntelligenceOverview
from app.modules.platform_.models import AuditLog, BackgroundJob, OutboxEvent

router = APIRouter(prefix="/platform/intelligence", tags=["platform"])

_REPORTING_ACTIONS = ("REPORT_EXPORTED",)
_AI_ACTIONS = ("AI_ASSISTANT_QUERIED", "AI_SUMMARY_GENERATED", "AI_PROVIDER_FALLBACK")
_AUTOMATION_RUN_ACTIONS = ("AUTOMATION_EXECUTED", "AUTOMATION_EXECUTION_FAILED")


async def _counts_by_column(session, column, model, *where) -> dict[str, int]:
    rows = (
        await session.execute(select(column, func.count()).select_from(model).where(*where).group_by(column))
    ).all()
    return {str(value): int(count) for value, count in rows}


async def _audit_counts(session, actions: tuple[str, ...], since: datetime) -> dict[str, int]:
    rows = (
        await session.execute(
            select(AuditLog.action, func.count())
            .where(AuditLog.action.in_(actions), AuditLog.created_at >= since)
            .group_by(AuditLog.action)
        )
    ).all()
    counts = {action: 0 for action in actions}
    counts.update({str(action): int(count) for action, count in rows})
    return counts


@router.get("/overview", response_model=PlatformIntelligenceOverview)
async def platform_intelligence_overview(
    ctx: RequestContext = Depends(require(P_PLATFORM_INTELLIGENCE_READ)),
    session: SessionDep = None,
) -> PlatformIntelligenceOverview:
    if not ctx.is_platform_admin:
        raise ForbiddenError(
            "Platform intelligence oversight is limited to platform administrators.",
            code="PLATFORM_ADMIN_REQUIRED",
        )
    settings = get_settings()
    now = datetime.now(UTC)
    since = now - timedelta(days=7)

    outbox = await _counts_by_column(session, OutboxEvent.status, OutboxEvent)
    for status in ("PENDING", "PROCESSING", "SENT", "FAILED"):
        outbox.setdefault(status, 0)

    jobs = await _counts_by_column(session, BackgroundJob.status, BackgroundJob)

    reporting = await _audit_counts(session, _REPORTING_ACTIONS, since)
    ai_usage = await _audit_counts(session, _AI_ACTIONS, since)
    automation_usage = await _audit_counts(session, _AUTOMATION_RUN_ACTIONS, since)

    return PlatformIntelligenceOverview(
        generated_at=now,
        outbox=outbox,
        background_jobs=jobs,
        reporting=reporting,
        automation={
            "executed_last_7_days": automation_usage.get("AUTOMATION_EXECUTED", 0),
            "failed_last_7_days": automation_usage.get("AUTOMATION_EXECUTION_FAILED", 0),
        },
        ai={
            "provider_configured": settings.ai_provider_configured,
            "provider_name": settings.ai_provider_name if settings.ai_provider_configured else "disabled",
            "model": settings.ai_provider_model if settings.ai_provider_configured else None,
            "fallback_behavior": "DETERMINISTIC_FALLBACK",
            "requests_last_7_days": sum(ai_usage.values()),
            "by_action_last_7_days": ai_usage,
        },
        configuration={
            "email_provider_configured": settings.email_provider_configured,
            "sms_provider_configured": settings.sms_provider_configured,
            "redis_configured": bool(settings.redis_url),
            "ai_provider_configured": settings.ai_provider_configured,
            "ai_daily_request_limit_per_school": settings.ai_daily_request_limit_per_school,
        },
    )
