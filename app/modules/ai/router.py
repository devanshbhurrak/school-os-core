"""AI-assisted reporting routes — school-scoped and non-mutating."""
from __future__ import annotations

from fastapi import APIRouter, Depends

from app.core.authz import require
from app.core.context import RequestContext, get_context
from app.core.errors import ForbiddenError
from app.db.session import SessionDep
from app.modules.ai import service
from app.modules.ai.permissions import P_AI_ASSISTANT_QUERY, P_AI_SUMMARY_CREATE
from app.modules.ai.schemas import (
    AIStatusResponse,
    AssistantQueryRequest,
    AssistantQueryResponse,
    ReportSummaryRequest,
    ReportSummaryResponse,
)
from app.modules.intelligence.common import require_school

router = APIRouter(prefix="/ai", tags=["ai"])


def _require_ai_access(ctx: RequestContext = Depends(get_context)) -> RequestContext:
    require_school(ctx)
    if (
        ctx.effective_scope_for(P_AI_ASSISTANT_QUERY.code) is None
        and ctx.effective_scope_for(P_AI_SUMMARY_CREATE.code) is None
    ):
        raise ForbiddenError("Missing AI permission.")
    return ctx


@router.get("/status", response_model=AIStatusResponse)
async def ai_status(
    ctx: RequestContext = Depends(_require_ai_access),
) -> AIStatusResponse:
    return await service.get_status(ctx)


@router.post("/summaries/report", response_model=ReportSummaryResponse)
async def summarize_report(
    payload: ReportSummaryRequest,
    ctx: RequestContext = Depends(require(P_AI_SUMMARY_CREATE)),
    session: SessionDep = None,
) -> ReportSummaryResponse:
    return await service.generate_report_summary(session, ctx, payload)


@router.post("/assistant/query", response_model=AssistantQueryResponse)
async def assistant_query(
    payload: AssistantQueryRequest,
    ctx: RequestContext = Depends(require(P_AI_ASSISTANT_QUERY)),
    session: SessionDep = None,
) -> AssistantQueryResponse:
    return await service.assistant_query(session, ctx, payload)
