"""AcademicYear request/response schemas."""
from __future__ import annotations

from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, Field

from app.modules.academic.enums import AcademicYearStatus


class AcademicYearCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str = Field(min_length=1, max_length=40)
    name: str = Field(min_length=1, max_length=200)
    start_date: date
    end_date: date


class AcademicYearUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=200)
    start_date: date | None = None
    end_date: date | None = None
    version: int = Field(ge=1)


class AcademicYearLifecycleAction(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: int = Field(ge=1)


class ClosureIssue(BaseModel):
    """Structured closure finding shared by blockers and warnings."""

    code: str
    description: str
    entity_type: str
    entity_id: str | None = None
    sample_entity_ids: list[str] = Field(default_factory=list)
    affected_count: int = Field(ge=1)
    recommended_resolution: str


class ClosureBlocker(ClosureIssue):
    pass


class ClosureWarning(ClosureIssue):
    pass


class ClosureValidationRead(BaseModel):
    academic_year_id: str
    status: AcademicYearStatus
    can_close: bool
    blockers: list[ClosureBlocker] = Field(default_factory=list)
    warnings: list[ClosureWarning] = Field(default_factory=list)
    validated_at: datetime


class AcademicYearRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    school_id: str
    organization_id: str
    code: str
    name: str
    start_date: date
    end_date: date
    is_current: bool
    status: AcademicYearStatus
    version: int
    created_at: datetime
    updated_at: datetime
