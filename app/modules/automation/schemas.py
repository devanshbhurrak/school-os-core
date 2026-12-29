"""Automation request/response DTOs."""
from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class AutomationCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=500)
    automation_type: str
    trigger_type: str
    schedule_frequency: str | None = None
    schedule_time: str | None = None
    schedule_day_of_week: int | None = None
    schedule_day_of_month: int | None = None
    event_name: str | None = None
    conditions: dict[str, Any] = Field(default_factory=dict)
    action_config: dict[str, Any] = Field(default_factory=dict)


class AutomationUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: int = Field(ge=1)
    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=500)
    automation_type: str | None = None
    trigger_type: str | None = None
    schedule_frequency: str | None = None
    schedule_time: str | None = None
    schedule_day_of_week: int | None = None
    schedule_day_of_month: int | None = None
    event_name: str | None = None
    conditions: dict[str, Any] | None = None
    action_config: dict[str, Any] | None = None


class AutomationLifecycleRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: int = Field(ge=1)


class AutomationRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    school_id: str
    organization_id: str
    name: str
    description: str | None
    automation_type: str
    trigger_type: str
    schedule_frequency: str | None
    schedule_time: str | None
    schedule_day_of_week: int | None
    schedule_day_of_month: int | None
    event_name: str | None
    conditions: dict[str, Any]
    action_config: dict[str, Any]
    status: str
    next_run_at: datetime | None
    last_run_at: datetime | None
    last_error: str | None
    archived_at: datetime | None
    version: int
    created_by_id: str | None
    created_at: datetime
    updated_at: datetime


class AutomationRunRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    automation_id: str
    school_id: str
    organization_id: str
    trigger_type: str
    occurrence_key: str
    status: str
    attempts: int
    scheduled_for: datetime | None
    started_at: datetime | None
    finished_at: datetime | None
    error_message: str | None
    result_summary: dict[str, Any]
    created_at: datetime
    updated_at: datetime
