"""Intelligence reporting DTOs."""
from __future__ import annotations

from datetime import date, datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class ReportQuery(BaseModel):
    """Validated report filters. All fields are optional; defaults are resolved
    from the school timezone and current academic year context."""

    model_config = ConfigDict(extra="forbid")

    start_date: date | None = None
    end_date: date | None = None
    academic_year_id: str | None = Field(default=None, max_length=26)
    cohort_id: str | None = Field(default=None, max_length=26)
    academic_class_id: str | None = Field(default=None, max_length=26)


class ReportExportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    report_key: str = Field(min_length=1, max_length=60)
    start_date: date | None = None
    end_date: date | None = None
    academic_year_id: str | None = Field(default=None, max_length=26)
    cohort_id: str | None = Field(default=None, max_length=26)
    academic_class_id: str | None = Field(default=None, max_length=26)

    def to_query(self) -> ReportQuery:
        return ReportQuery(
            start_date=self.start_date,
            end_date=self.end_date,
            academic_year_id=self.academic_year_id,
            cohort_id=self.cohort_id,
            academic_class_id=self.academic_class_id,
        )


class MetricDefinition(BaseModel):
    key: str
    label: str
    unit: str
    formula: str
    description: str | None = None


class ReportDefinition(BaseModel):
    key: str
    title: str
    description: str
    category: str
    required_permission: str
    supported_filters: list[str]
    metrics: list[MetricDefinition]
    data_sources: list[str]
    notes: list[str] = Field(default_factory=list)


class ReportResult(BaseModel):
    report_key: str
    title: str
    category: str
    generated_at: datetime
    period_start: date
    period_end: date
    timezone: str
    academic_year_id: str | None = None
    cohort_id: str | None = None
    academic_class_id: str | None = None
    metrics: dict[str, int | float] = Field(default_factory=dict)
    metric_definitions: list[MetricDefinition] = Field(default_factory=list)
    breakdowns: dict[str, list[dict[str, Any]]] = Field(default_factory=dict)
    data_sources: list[str] = Field(default_factory=list)
    record_counts: dict[str, int] = Field(default_factory=dict)
    deterministic: bool = True
    notes: list[str] = Field(default_factory=list)


class Insight(BaseModel):
    code: str
    severity: str
    title: str
    detail: str
    report_key: str
    metrics: dict[str, int | float] = Field(default_factory=dict)
    kind: str = "DETERMINISTIC_RULE"
    generated_at: datetime
    period_start: date
    period_end: date


class OverviewResponse(BaseModel):
    report: ReportResult
    insights: list[Insight]
