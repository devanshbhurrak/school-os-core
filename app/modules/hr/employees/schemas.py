"""HR employee, department, designation and assignment DTOs."""
from __future__ import annotations

from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, Field

from app.modules.hr.enums import (
    EmployeeAssignmentStatus,
    EmployeeStatus,
    EmploymentType,
    EntityStatus,
)


class DepartmentCreate(BaseModel):
    code: str = Field(min_length=1, max_length=40)
    name: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=500)


class DepartmentUpdate(BaseModel):
    code: str | None = Field(default=None, min_length=1, max_length=40)
    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=500)
    version: int = Field(ge=1)


class DepartmentRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    school_id: str
    organization_id: str
    code: str
    name: str
    description: str | None
    status: EntityStatus
    archived_at: datetime | None
    version: int
    created_at: datetime
    updated_at: datetime


class DesignationCreate(BaseModel):
    code: str = Field(min_length=1, max_length=40)
    name: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=500)


class DesignationUpdate(BaseModel):
    code: str | None = Field(default=None, min_length=1, max_length=40)
    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=500)
    version: int = Field(ge=1)


class DesignationRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    school_id: str
    organization_id: str
    code: str
    name: str
    description: str | None
    status: EntityStatus
    archived_at: datetime | None
    version: int
    created_at: datetime
    updated_at: datetime


class EmployeeCreate(BaseModel):
    person_id: str
    employee_code: str = Field(min_length=1, max_length=50)
    employment_type: EmploymentType = EmploymentType.FULL_TIME
    status: EmployeeStatus = EmployeeStatus.ACTIVE
    joining_date: date
    employment_start_date: date | None = None
    employment_end_date: date | None = None
    department_id: str | None = None
    designation_id: str | None = None
    reporting_manager_id: str | None = None
    assignment_start_date: date | None = None
    emergency_contact_name: str | None = Field(default=None, max_length=200)
    emergency_contact_phone: str | None = Field(default=None, max_length=24)
    emergency_contact_relationship: str | None = Field(default=None, max_length=80)
    notes: str | None = None


class EmployeeUpdate(BaseModel):
    employee_code: str | None = Field(default=None, min_length=1, max_length=50)
    employment_type: EmploymentType | None = None
    status: EmployeeStatus | None = None
    joining_date: date | None = None
    employment_start_date: date | None = None
    employment_end_date: date | None = None
    emergency_contact_name: str | None = Field(default=None, max_length=200)
    emergency_contact_phone: str | None = Field(default=None, max_length=24)
    emergency_contact_relationship: str | None = Field(default=None, max_length=80)
    notes: str | None = None
    version: int = Field(ge=1)


class EmployeeArchive(BaseModel):
    version: int = Field(ge=1)


class EmployeeRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    school_id: str
    organization_id: str
    person_id: str
    employee_code: str
    employment_type: EmploymentType
    status: EmployeeStatus
    joining_date: date
    employment_start_date: date
    employment_end_date: date | None
    person_first_name: str
    person_last_name: str | None
    person_primary_email: str | None
    person_primary_phone: str | None
    department_id: str | None = None
    department_name: str | None = None
    designation_id: str | None = None
    designation_name: str | None = None
    reporting_manager_id: str | None = None
    reporting_manager_name: str | None = None
    # Sensitive fields — only populated for detail reads with
    # hr.employee.sensitive_read. Always null in list responses.
    emergency_contact_name: str | None = None
    emergency_contact_phone: str | None = None
    emergency_contact_relationship: str | None = None
    notes: str | None = None
    sensitive_included: bool = False
    archived_at: datetime | None = None
    version: int
    created_at: datetime
    updated_at: datetime


class AssignmentCreate(BaseModel):
    employee_id: str
    department_id: str | None = None
    designation_id: str | None = None
    reporting_manager_id: str | None = None
    start_date: date
    end_date: date | None = None
    notes: str | None = None


class AssignmentUpdate(BaseModel):
    end_date: date | None = None
    status: EmployeeAssignmentStatus | None = None
    notes: str | None = None
    version: int = Field(ge=1)


class AssignmentRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    school_id: str
    organization_id: str
    employee_id: str
    department_id: str | None
    department_name: str | None
    designation_id: str | None
    designation_name: str | None
    reporting_manager_id: str | None
    reporting_manager_name: str | None
    start_date: date
    end_date: date | None
    status: EmployeeAssignmentStatus
    notes: str | None
    version: int
    created_at: datetime
    updated_at: datetime
