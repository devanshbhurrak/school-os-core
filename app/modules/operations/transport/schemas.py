"""Transport request/response schemas."""
from __future__ import annotations

from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, Field

from app.modules.operations.enums import (
    AssignmentStatus,
    EntityStatus,
    VehicleStatus,
)


class RouteCreate(BaseModel):
    code: str = Field(min_length=1, max_length=40)
    name: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=500)


class RouteUpdate(BaseModel):
    code: str | None = Field(default=None, min_length=1, max_length=40)
    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=500)
    version: int = Field(ge=1)


class VersionedAction(BaseModel):
    version: int = Field(ge=1)


class RouteRead(BaseModel):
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


class StopCreate(BaseModel):
    route_id: str
    name: str = Field(min_length=1, max_length=200)
    landmark: str | None = Field(default=None, max_length=300)
    sequence_no: int = Field(ge=1)


class StopUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    landmark: str | None = Field(default=None, max_length=300)
    sequence_no: int | None = Field(default=None, ge=1)
    version: int = Field(ge=1)


class StopRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    school_id: str
    organization_id: str
    route_id: str
    route_name: str | None = None
    name: str
    landmark: str | None
    sequence_no: int
    status: EntityStatus
    archived_at: datetime | None
    version: int
    created_at: datetime
    updated_at: datetime


class VehicleCreate(BaseModel):
    registration_number: str = Field(min_length=1, max_length=40)
    make: str | None = Field(default=None, max_length=80)
    model: str | None = Field(default=None, max_length=80)
    capacity: int = Field(ge=1, le=200)
    status: VehicleStatus = VehicleStatus.ACTIVE
    notes: str | None = None


class VehicleUpdate(BaseModel):
    registration_number: str | None = Field(default=None, min_length=1, max_length=40)
    make: str | None = Field(default=None, max_length=80)
    model: str | None = Field(default=None, max_length=80)
    capacity: int | None = Field(default=None, ge=1, le=200)
    status: VehicleStatus | None = None
    notes: str | None = None
    version: int = Field(ge=1)


class VehicleRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    school_id: str
    organization_id: str
    registration_number: str
    make: str | None
    model: str | None
    capacity: int
    status: VehicleStatus
    notes: str | None
    archived_at: datetime | None
    version: int
    created_at: datetime
    updated_at: datetime


class RouteAssignmentCreate(BaseModel):
    route_id: str
    vehicle_id: str
    driver_employee_id: str | None = None
    attendant_employee_id: str | None = None
    effective_from: date
    effective_to: date | None = None
    notes: str | None = None


class RouteAssignmentUpdate(BaseModel):
    vehicle_id: str | None = None
    driver_employee_id: str | None = None
    attendant_employee_id: str | None = None
    effective_from: date | None = None
    effective_to: date | None = None
    notes: str | None = None
    version: int = Field(ge=1)


class RouteAssignmentRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    school_id: str
    organization_id: str
    route_id: str
    route_name: str | None = None
    vehicle_id: str
    vehicle_registration: str | None = None
    vehicle_capacity: int | None = None
    driver_employee_id: str | None
    driver_name: str | None = None
    attendant_employee_id: str | None
    attendant_name: str | None = None
    effective_from: date
    effective_to: date | None
    status: AssignmentStatus
    notes: str | None
    version: int
    created_at: datetime
    updated_at: datetime


class StudentAssignmentCreate(BaseModel):
    student_id: str
    route_id: str
    stop_id: str | None = None
    effective_from: date
    effective_to: date | None = None
    notes: str | None = None


class StudentAssignmentUpdate(BaseModel):
    route_id: str | None = None
    stop_id: str | None = None
    effective_from: date | None = None
    effective_to: date | None = None
    notes: str | None = None
    version: int = Field(ge=1)


class StudentAssignmentEnd(BaseModel):
    version: int = Field(ge=1)
    end_date: date
    reason: str | None = Field(default=None, max_length=300)


class StudentAssignmentRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    school_id: str
    organization_id: str
    student_id: str
    student_name: str | None = None
    admission_number: str | None = None
    route_id: str
    route_name: str | None = None
    stop_id: str | None
    stop_name: str | None = None
    effective_from: date
    effective_to: date | None
    status: AssignmentStatus
    notes: str | None
    version: int
    created_at: datetime
    updated_at: datetime
