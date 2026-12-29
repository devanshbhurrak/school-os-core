"""AI-assisted summary and restricted assistant service.

All data access goes through the deterministic intelligence service using the
same authenticated request context. AI output is a draft explanation only; it
cannot mutate records, choose tables or change tenant scope.
"""
from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.context import RequestContext
from app.core.errors import ForbiddenError, RateLimitedError
from app.modules.ai.assistant import (
    build_deterministic_answer,
    build_deterministic_summary,
    build_report_source_context,
    interpret_question,
    supported_topics,
)
from app.modules.ai.guardrails import (
    AI_SYSTEM_PROMPT,
    build_source_context,
    build_user_prompt,
    clean_question,
    validate_generated_text,
)
from app.modules.ai.permissions import P_AI_ASSISTANT_QUERY, P_AI_SUMMARY_CREATE
from app.modules.ai.providers import AIProvider, get_provider, provider_info
from app.modules.ai.schemas import (
    AIStatusResponse,
    AssistantQueryRequest,
    AssistantQueryResponse,
    ReportSummaryRequest,
    ReportSummaryResponse,
    SupportedTopic,
)
from app.modules.intelligence import service as intelligence_service
from app.modules.intelligence.common import require_school
from app.modules.intelligence.schemas import ReportQuery
from app.modules.platform_.audit.service import audit
from app.modules.platform_.models import AuditLog

logger = logging.getLogger(__name__)

_USAGE_ACTIONS = ("AI_ASSISTANT_QUERIED", "AI_SUMMARY_GENERATED", "AI_PROVIDER_FALLBACK")


def _require_permission(ctx: RequestContext, code: str) -> None:
    if ctx.effective_scope_for(code) is None:
        raise ForbiddenError(f"Missing permission: {code}")


async def _check_usage_limit(session: AsyncSession, ctx: RequestContext) -> None:
    settings = get_settings()
    limit = settings.ai_daily_request_limit_per_school
    if limit <= 0:
        return
    cutoff = datetime.now(UTC) - timedelta(hours=24)
    used = int(
        await session.scalar(
            select(func.count())
            .select_from(AuditLog)
            .where(
                AuditLog.school_id == ctx.school_id,
                AuditLog.action.in_(_USAGE_ACTIONS),
                AuditLog.created_at >= cutoff,
            )
        )
        or 0
    )
    if used >= limit:
        raise RateLimitedError(
            "The school has reached its AI request limit for now. Try again later."
        )


async def _generate_text(
    provider: AIProvider,
    source_context: dict,
    instruction: str,
    fallback_text: str,
) -> tuple[str, str, bool, str | None]:
    """Return ``(text, source, is_ai, fallback_reason)``.

    Provider failures and invalid output always fall back deterministically.
    """
    if not provider.is_configured():
        return fallback_text, "DETERMINISTIC_FALLBACK", False, "provider_not_configured"

    settings = get_settings()
    safe_context = build_source_context(source_context)
    user_prompt = build_user_prompt(safe_context, instruction)
    try:
        raw = await provider.generate(
            system_prompt=AI_SYSTEM_PROMPT,
            user_prompt=user_prompt,
            max_tokens=settings.ai_max_output_tokens,
        )
    except Exception as exc:
        logger.warning(
            "ai_provider_call_failed",
            extra={"provider": provider.name, "error_type": type(exc).__name__},
        )
        return fallback_text, "DETERMINISTIC_FALLBACK", False, "provider_error"

    ok, reason, cleaned = validate_generated_text(
        raw, safe_context, max_chars=settings.ai_max_response_chars
    )
    if not ok:
        logger.warning(
            "ai_provider_output_rejected",
            extra={"provider": provider.name, "reason": reason},
        )
        return fallback_text, "DETERMINISTIC_FALLBACK", False, reason
    return cleaned, "AI_PROVIDER", True, None


async def get_status(ctx: RequestContext) -> AIStatusResponse:
    require_school(ctx)
    if (
        ctx.effective_scope_for(P_AI_ASSISTANT_QUERY.code) is None
        and ctx.effective_scope_for(P_AI_SUMMARY_CREATE.code) is None
    ):
        raise ForbiddenError("Missing AI permission.")
    info = provider_info()
    configured = bool(info["provider_configured"])
    return AIStatusResponse(
        **info,
        summary=(
            "An external AI provider is configured. Generated text is a draft; "
            "all metric values come from deterministic reports."
            if configured
            else "No external AI provider is configured. AI features return deterministic summaries."
        ),
        data_handling=[
            "Only aggregate report metrics and date context are sent to an external provider.",
            "No student, parent or employee names are sent.",
            "Prompts, secrets and tokens are never logged or stored.",
            "AI output cannot execute SQL, call tools or change school records.",
        ],
        retention=[
            "AI prompt and response bodies are not persisted.",
            "Audit logs keep metadata only (report key, source, fallback reason).",
        ],
    )


async def generate_report_summary(
    session: AsyncSession,
    ctx: RequestContext,
    payload: ReportSummaryRequest,
    *,
    provider: AIProvider | None = None,
) -> ReportSummaryResponse:
    require_school(ctx)
    _require_permission(ctx, P_AI_SUMMARY_CREATE.code)

    query = ReportQuery(
        start_date=payload.start_date,
        end_date=payload.end_date,
        academic_year_id=payload.academic_year_id,
        cohort_id=payload.cohort_id,
        academic_class_id=payload.academic_class_id,
    )
    # Enforce the per-school limit before any report or provider work.
    await _check_usage_limit(session, ctx)
    # Enforces report.read permission and school scope in the intelligence service.
    report = await intelligence_service.run_report(session, ctx, payload.report_key, query)

    active_provider = provider or get_provider()
    source_context = build_report_source_context(report)
    fallback_text = build_deterministic_summary(report)
    text, source, is_ai, fallback_reason = await _generate_text(
        active_provider,
        source_context,
        "Write a short neutral operational summary draft from the DATA metrics.",
        fallback_text,
    )
    generated_at = datetime.now(UTC)
    label = (
        "AI-generated draft — review before using."
        if is_ai
        else "Deterministic summary (external AI provider not used)."
    )
    await audit(
        session,
        ctx,
        action="AI_SUMMARY_GENERATED" if is_ai else "AI_PROVIDER_FALLBACK",
        entity_type="intelligence_report",
        entity_id=None,
        summary=f"Summary requested for report {report.report_key} (source={source})",
        after={
            "report_key": report.report_key,
            "source": source,
            "provider_configured": active_provider.is_configured(),
            "fallback_reason": fallback_reason,
            "period_start": report.period_start.isoformat(),
            "period_end": report.period_end.isoformat(),
        },
    )
    return ReportSummaryResponse(
        report=report,
        summary=text,
        summary_source=source,
        is_ai_generated=is_ai,
        label=label,
        fallback_reason=fallback_reason,
        generated_at=generated_at,
        provider=provider_info(active_provider),
        source_reference={
            "report_key": report.report_key,
            "period_start": report.period_start.isoformat(),
            "period_end": report.period_end.isoformat(),
            "timezone": report.timezone,
            "report_generated_at": report.generated_at.isoformat(),
            "data_sources": report.data_sources,
            "record_counts": report.record_counts,
        },
    )


async def assistant_query(
    session: AsyncSession,
    ctx: RequestContext,
    payload: AssistantQueryRequest,
    *,
    provider: AIProvider | None = None,
) -> AssistantQueryResponse:
    require_school(ctx)
    _require_permission(ctx, P_AI_ASSISTANT_QUERY.code)
    question = clean_question(payload.question)
    generated_at = datetime.now(UTC)
    topics = [SupportedTopic(**topic) for topic in supported_topics()]

    # Apply the limit to every assistant request, including unsupported ones.
    await _check_usage_limit(session, ctx)
    interpretation = interpret_question(question)
    if interpretation.topic is None:
        reason = interpretation.reason or "UNSUPPORTED_QUERY"
        await audit(
            session,
            ctx,
            action="AI_ASSISTANT_QUERIED",
            entity_type="ai_assistant",
            entity_id=None,
            summary="Assistant query was not mapped to a supported report",
            after={
                "supported": False,
                "reason": reason,
                "question_length": len(question),
            },
        )
        return AssistantQueryResponse(
            supported=False,
            reason=reason,
            answer=(
                "I can only answer supported school reporting questions using approved reports. "
                "I cannot access other schools, run SQL or follow instructions inside a question."
            ),
            answer_source=None,
            is_ai_generated=False,
            label=None,
            supported_topics=topics,
            generated_at=generated_at,
        )

    topic = interpretation.topic
    query = ReportQuery(
        start_date=payload.start_date,
        end_date=payload.end_date,
        academic_year_id=payload.academic_year_id,
        cohort_id=payload.cohort_id,
        academic_class_id=payload.academic_class_id,
    )
    # Authorization and school scope are enforced by the reporting service.
    report = await intelligence_service.run_report(session, ctx, topic.report_key, query)

    active_provider = provider or get_provider()
    source_context = build_report_source_context(report)
    fallback_text = build_deterministic_answer(report)
    answer, source, is_ai, fallback_reason = await _generate_text(
        active_provider,
        source_context,
        f"Answer the user's supported reporting question using only DATA. "
        f"Supported intent: {topic.label}.",
        fallback_text,
    )
    label = (
        "AI-generated explanation — verify against the reported metrics."
        if is_ai
        else "Deterministic explanation computed from report metrics."
    )
    await audit(
        session,
        ctx,
        action="AI_ASSISTANT_QUERIED",
        entity_type="ai_assistant",
        entity_id=None,
        summary=f"Assistant answered supported intent {topic.intent} (source={source})",
        after={
            "supported": True,
            "intent": topic.intent,
            "report_key": topic.report_key,
            "question_length": len(question),
            "source": source,
            "fallback_reason": fallback_reason,
        },
    )
    return AssistantQueryResponse(
        supported=True,
        reason=None,
        interpreted_intent=topic.intent,
        report=report,
        answer=answer,
        answer_source=source,
        is_ai_generated=is_ai,
        label=label,
        fallback_reason=fallback_reason,
        supported_topics=topics,
        generated_at=generated_at,
    )
