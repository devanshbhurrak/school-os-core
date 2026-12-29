"""Intelligence reporting routes — school-scoped, permission-checked."""
from __future__ import annotations

from fastapi import APIRouter, Depends

from app.core.authz import require
from app.core.context import RequestContext
from app.db.session import SessionDep
from app.modules.intelligence import service
from app.modules.intelligence.permissions import (
    P_DASHBOARD_READ,
    P_INSIGHT_LIST,
    P_REPORT_EXPORT,
    P_REPORT_READ,
)
from app.modules.intelligence.schemas import (
    Insight,
    OverviewResponse,
    ReportDefinition,
    ReportExportRequest,
    ReportQuery,
    ReportResult,
)
from app.modules.reports.schemas import ExportJobRead

router = APIRouter(prefix="/intelligence", tags=["intelligence"])


@router.get("/overview", response_model=OverviewResponse)
async def intelligence_overview(
    query: ReportQuery = Depends(),
    ctx: RequestContext = Depends(require(P_DASHBOARD_READ)),
    session: SessionDep = None,
) -> OverviewResponse:
    return await service.get_overview(session, ctx, query)


@router.get("/definitions", response_model=list[ReportDefinition])
async def report_definitions(
    ctx: RequestContext = Depends(require(P_REPORT_READ)),
) -> list[ReportDefinition]:
    return await service.get_definitions(ctx)


@router.get("/reports/{report_key}", response_model=ReportResult)
async def run_intelligence_report(
    report_key: str,
    query: ReportQuery = Depends(),
    ctx: RequestContext = Depends(require(P_REPORT_READ)),
    session: SessionDep = None,
) -> ReportResult:
    return await service.run_report(session, ctx, report_key, query)


@router.post("/reports/export", response_model=ExportJobRead, status_code=201)
async def export_intelligence_report(
    payload: ReportExportRequest,
    ctx: RequestContext = Depends(require(P_REPORT_EXPORT)),
    session: SessionDep = None,
) -> ExportJobRead:
    from app.modules.reports import service as reports_service
    from app.modules.reports.schemas import ExportRequest

    filters = payload.to_query().model_dump(mode="json", exclude_none=True)
    filters["report_key"] = payload.report_key
    job, _ = await reports_service.request_export(
        session, ctx, ExportRequest(report_type="INTELLIGENCE_REPORT", filters=filters)
    )
    return ExportJobRead.model_validate(job)


@router.get("/insights", response_model=list[Insight])
async def intelligence_insights(
    query: ReportQuery = Depends(),
    ctx: RequestContext = Depends(require(P_INSIGHT_LIST)),
    session: SessionDep = None,
) -> list[Insight]:
    return await service.list_insights(session, ctx, query)
