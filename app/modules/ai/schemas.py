"""AI request/response DTOs."""
from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from app.modules.intelligence.schemas import ReportQuery, ReportResult


class ReportSummaryRequest(ReportQuery):
    report_key: str = Field(min_length=1, max_length=60)


class ReportSummaryResponse(BaseModel):
    report: ReportResult
    summary: str
    summary_source: str
    is_ai_generated: bool
    label: str
    fallback_reason: str | None = None
    generated_at: datetime
    provider: dict[str, Any]
    source_reference: dict[str, Any]


class AssistantQueryRequest(ReportQuery):
    question: str = Field(min_length=1, max_length=500)


class SupportedTopic(BaseModel):
    intent: str
    label: str
    report_key: str
    example_question: str


class AssistantQueryResponse(BaseModel):
    supported: bool
    reason: str | None = None
    interpreted_intent: str | None = None
    report: ReportResult | None = None
    answer: str
    answer_source: str | None = None
    is_ai_generated: bool = False
    label: str | None = None
    fallback_reason: str | None = None
    supported_topics: list[SupportedTopic] = Field(default_factory=list)
    generated_at: datetime


class AIStatusResponse(BaseModel):
    provider_configured: bool
    provider_name: str
    model: str | None
    timeout_seconds: float
    max_retries: int
    max_output_tokens: int
    daily_request_limit_per_school: int
    fallback_behavior: str
    summary: str
    data_handling: list[str]
    retention: list[str]
