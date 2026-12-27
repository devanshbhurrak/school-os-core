"""Leave management DTOs."""
from __future__ import annotations

from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, Field

from app.modules.hr.enums import EntityStatus, LeaveApplicationStatus


class LeaveTypeCreate(BaseModel):
    code: str = Field(min_length=1, max_length=40)
    name: str = Field(min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=500)
    requires_approval: bool = True
    allow_half_day: bool = True


class LeaveTypeUpdate(BaseModel):
    code: str | None = Field(default=None, min_length=1, max_length=40)
    name: str | None = Field(default=None, min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=500)
    requires_approval: bool | None = None
    allow_half_day: bool | None = None
    version: int = Field(ge=1)


class LeaveTypeRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    school_id: str
    organization_id: str
    code: str
    name: str
    description: str | None
    requires_approval: bool
    allow_half_day: bool
    status: EntityStatus
    version: int
    created_at: datetime
    updated_at: datetime


class LeavePolicyCreate(BaseModel):
    leave_type_id: str
    effective_from: date
    effective_to: date | None = None
    annual_entitlement_days: float = Field(ge=0, le=366)
    max_carry_forward_days: float = Field(default=0, ge=0, le=366)
    notes: str | None = None


class LeavePolicyUpdate(BaseModel):
    effective_to: date | None = None
    annual_entitlement_days: float | None = Field(default=None, ge=0, le=366)
    max_carry_forward_days: float | None = Field(default=None, ge=0, le=366)
    notes: str | None = None
    version: int = Field(ge=1)


class LeavePolicyRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    school_id: str
    organization_id: str
    leave_type_id: str
    leave_type_name: str | None = None
    effective_from: date
    effective_to: date | None
    annual_entitlement_days: float
    max_carry_forward_days: float
    notes: str | None
    version: int
    created_at: datetime
    updated_at: datetime


class LeaveApplicationCreate(BaseModel):
    employee_id: str
    leave_type_id: str
    start_date: date
    end_date: date
    is_half_day: bool = False
    reason: str = Field(min_length=1)


class LeaveApplicationUpdate(BaseModel):
    leave_type_id: str | None = None
    start_date: date | None = None
    end_date: date | None = None
    is_half_day: bool | None = None
    reason: str | None = Field(default=None, min_length=1)
    version: int = Field(ge=1)


class LeaveApplicationDecision(BaseModel):
    decision_note: str | None = None
    version: int = Field(ge=1)


class LeaveApplicationRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    school_id: str
    organization_id: str
    employee_id: str
    employee_name: str | None = None
    employee_code: str | None = None
    leave_type_id: str
    leave_type_name: str | None = None
    academic_year_id: str
    start_date: date
    end_date: date
    is_half_day: bool
    total_days: float
    reason: str
    status: LeaveApplicationStatus
    applied_by_user_id: str | None
    decided_by_user_id: str | None
    decided_at: datetime | None
    decision_note: str | None
    version: int
    created_at: datetime
    updated_at: datetime


class LeaveBalanceRead(BaseModel):
    employee_id: str
    academic_year_id: str
    leave_type_id: str
    leave_type_name: str
    entitlement_days: float
    approved_days: float
    pending_days: float
    available_days: float
    policy_effective_from: date
