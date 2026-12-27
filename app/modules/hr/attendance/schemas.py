"""Staff attendance DTOs."""
from __future__ import annotations

from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, Field

from app.modules.hr.enums import (
    StaffAttendanceCorrectionStatus,
    StaffAttendanceStatus,
)


class StaffAttendanceCreate(BaseModel):
    employee_id: str
    attendance_date: date
    status: StaffAttendanceStatus = StaffAttendanceStatus.PRESENT
    check_in_at: datetime | None = None
    check_out_at: datetime | None = None
    notes: str | None = None


class StaffAttendanceUpdate(BaseModel):
    status: StaffAttendanceStatus | None = None
    check_in_at: datetime | None = None
    check_out_at: datetime | None = None
    notes: str | None = None
    version: int = Field(ge=1)


class StaffAttendanceRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    school_id: str
    organization_id: str
    employee_id: str
    employee_name: str | None = None
    employee_code: str | None = None
    academic_year_id: str
    attendance_date: date
    status: StaffAttendanceStatus
    check_in_at: datetime | None
    check_out_at: datetime | None
    notes: str | None
    version: int
    created_at: datetime
    updated_at: datetime


class CorrectionCreate(BaseModel):
    requested_status: StaffAttendanceStatus
    requested_check_in_at: datetime | None = None
    requested_check_out_at: datetime | None = None
    requested_notes: str | None = None
    reason: str = Field(min_length=1, max_length=500)


class CorrectionDecision(BaseModel):
    decision_note: str | None = None
    version: int = Field(ge=1)


class CorrectionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    school_id: str
    organization_id: str
    attendance_record_id: str
    employee_id: str | None = None
    employee_name: str | None = None
    attendance_date: date | None = None
    current_status: StaffAttendanceStatus | None = None
    requested_status: StaffAttendanceStatus
    requested_check_in_at: datetime | None
    requested_check_out_at: datetime | None
    requested_notes: str | None
    reason: str
    status: StaffAttendanceCorrectionStatus
    requested_by_user_id: str | None
    reviewed_by_user_id: str | None
    reviewed_at: datetime | None
    decision_note: str | None
    version: int
    created_at: datetime
    updated_at: datetime
