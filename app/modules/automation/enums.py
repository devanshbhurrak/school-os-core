"""Automation vocabulary."""
from __future__ import annotations

from enum import StrEnum


class AutomationStatus(StrEnum):
    DRAFT = "DRAFT"
    ACTIVE = "ACTIVE"
    PAUSED = "PAUSED"
    ARCHIVED = "ARCHIVED"


class AutomationTriggerType(StrEnum):
    SCHEDULED = "SCHEDULED"
    EVENT = "EVENT"


class ScheduleFrequency(StrEnum):
    DAILY = "DAILY"
    WEEKLY = "WEEKLY"
    MONTHLY = "MONTHLY"


class AutomationType(StrEnum):
    ATTENDANCE_SUMMARY_NOTICE = "ATTENDANCE_SUMMARY_NOTICE"
    ATTENDANCE_EXCEPTION_ALERT = "ATTENDANCE_EXCEPTION_ALERT"
    PENDING_LEAVE_REMINDER = "PENDING_LEAVE_REMINDER"
    LOW_STOCK_ALERT = "LOW_STOCK_ALERT"


class AutomationRunStatus(StrEnum):
    RUNNING = "RUNNING"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"
    SKIPPED = "SKIPPED"
