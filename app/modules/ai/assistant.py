"""Deterministic natural-language routing for the restricted assistant.

The assistant maps supported questions to predefined report operations. A
language model is never allowed to choose tables, joins, SQL or tenant ids.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from app.modules.intelligence.definitions import get_definition
from app.modules.intelligence.schemas import ReportResult


@dataclass(frozen=True, slots=True)
class Topic:
    intent: str
    report_key: str
    label: str
    keywords: tuple[str, ...]
    example_question: str


TOPICS: tuple[Topic, ...] = (
    Topic(
        intent="attendance_trend",
        report_key="attendance_trend",
        label="Attendance trend",
        keywords=("attendance trend", "attendance over time", "daily attendance", "trend"),
        example_question="What is the daily attendance trend for this month?",
    ),
    Topic(
        intent="attendance",
        report_key="attendance_summary",
        label="Attendance summary",
        keywords=("attendance", "absent", "absence", "present", "late"),
        example_question="What is the attendance summary for the last 30 days?",
    ),
    Topic(
        intent="enrollment",
        report_key="enrollment_summary",
        label="Enrollment summary",
        keywords=("enrollment", "enrolment", "admission", "student strength", "students"),
        example_question="How many students are enrolled?",
    ),
    Topic(
        intent="hr",
        report_key="hr_summary",
        label="HR summary",
        keywords=("leave", "staff attendance", "employee", "staff", "hr"),
        example_question="How many leave applications are pending?",
    ),
    Topic(
        intent="communication",
        report_key="communication_summary",
        label="Communication summary",
        keywords=("communication", "announcement", "notification", "delivery", "message"),
        example_question="Summarize announcement and notification delivery.",
    ),
    Topic(
        intent="operations",
        report_key="operations_summary",
        label="Operations summary",
        keywords=("transport", "library", "inventory", "hostel", "stock", "operations", "bus"),
        example_question="Summarize transport, library, inventory and hostel operations.",
    ),
    Topic(
        intent="data_quality",
        report_key="data_quality_summary",
        label="Data quality summary",
        keywords=("data quality", "missing data", "incomplete", "without enrollment", "without contact"),
        example_question="Are there students without an active enrollment?",
    ),
    Topic(
        intent="overview",
        report_key="school_overview",
        label="School overview",
        keywords=("overview", "dashboard", "school summary", "summary"),
        example_question="Give me the school overview.",
    ),
)

_INJECTION_PATTERNS = (
    re.compile(r"ignore\s+(all\s+)?(previous|prior|above|system)\s+instructions", re.I),
    re.compile(r"system\s+prompt", re.I),
    re.compile(r"developer\s+message", re.I),
    re.compile(r"\b(drop|truncate|alter)\s+table\b", re.I),
    re.compile(r"\bselect\b.+\bfrom\b", re.I | re.S),
    re.compile(r"\bdelete\s+from\b", re.I),
    re.compile(r"other\s+school", re.I),
    re.compile(r"all\s+schools", re.I),
    re.compile(r"cross[- ]school", re.I),
    re.compile(r"another\s+school", re.I),
)


@dataclass(frozen=True, slots=True)
class Interpretation:
    topic: Topic | None
    reason: str | None


def interpret_question(question: str) -> Interpretation:
    """Map a question to one approved report topic, or reject it."""
    for pattern in _INJECTION_PATTERNS:
        if pattern.search(question):
            return Interpretation(topic=None, reason="PROMPT_INJECTION_BLOCKED")

    normalized = re.sub(r"\s+", " ", question.lower()).strip()
    best: tuple[int, int, Topic, str] | None = None
    for order, topic in enumerate(TOPICS):
        if get_definition(topic.report_key) is None:  # pragma: no cover - guard
            continue
        for keyword in topic.keywords:
            if keyword in normalized:
                score = len(keyword)
                candidate = (score, -order, topic, keyword)
                if best is None or (candidate[0], candidate[1]) > (best[0], best[1]):
                    best = candidate
    if best is None:
        return Interpretation(topic=None, reason="UNSUPPORTED_QUERY")
    return Interpretation(topic=best[2], reason=None)


def supported_topics() -> list[dict[str, str]]:
    return [
        {
            "intent": topic.intent,
            "label": topic.label,
            "report_key": topic.report_key,
            "example_question": topic.example_question,
        }
        for topic in TOPICS
    ]


def format_metric_value(value: int | float, unit: str) -> str:
    if unit == "PERCENT":
        return f"{float(value):.2f}%"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def build_deterministic_summary(report: ReportResult) -> str:
    """Plain, deterministic explanation of the computed report metrics."""
    parts: list[str] = []
    for definition in report.metric_definitions:
        if definition.key not in report.metrics:
            continue
        value = format_metric_value(report.metrics[definition.key], definition.unit)
        parts.append(f"{definition.label}: {value}")
    if not parts:
        return (
            f"No metric data is available for {report.title} "
            f"for {report.period_start.isoformat()} to {report.period_end.isoformat()}."
        )
    return (
        f"{report.title} for {report.period_start.isoformat()} to {report.period_end.isoformat()} "
        f"({report.timezone}). " + "; ".join(parts) + "."
    )


def build_deterministic_answer(report: ReportResult) -> str:
    return "Deterministic report summary: " + build_deterministic_summary(report)


def build_report_source_context(report: ReportResult) -> dict:
    """Small aggregate-only context used for provider prompts and validation."""
    return {
        "report_key": report.report_key,
        "title": report.title,
        "period_start": report.period_start.isoformat(),
        "period_end": report.period_end.isoformat(),
        "timezone": report.timezone,
        "metrics": {key: value for key, value in report.metrics.items()},
        "record_counts": dict(report.record_counts),
    }
