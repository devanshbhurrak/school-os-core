"""Hostel request/response schemas."""
from __future__ import annotations

from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, Field

from app.modules.operations.enums import (
    AllocationStatus,
    BedStatus,
    EntityStatus,
    GenderPolicy,
)


class HostelCreate(BaseModel):
    code: str = Field(min_length=1, max_length=40)
    name: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=500)
    gender_policy: GenderPolicy | None = None
    warden_employee_id: str | None = None


class HostelUpdate(BaseModel):
    code: str | None = Field(default=None, min_length=1, max_length=40)
    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=500)
    gender_policy: GenderPolicy | None = None
    warden_employee_id: str | None = None
    version: int = Field(ge=1)


class VersionedAction(BaseModel):
    version: int = Field(ge=1)


class HostelRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    school_id: str
    organization_id: str
    code: str
    name: str
    description: str | None
    gender_policy: GenderPolicy | None
    warden_employee_id: str | None
    warden_name: str | None = None
    status: EntityStatus
    archived_at: datetime | None
    version: int
    created_at: datetime
    updated_at: datetime
    room_count: int | None = None
    bed_count: int | None = None
    occupied_beds: int | None = None


class RoomCreate(BaseModel):
    hostel_id: str
    building_name: str | None = Field(default=None, max_length=120)
    floor: int | None = Field(default=None, ge=-5, le=100)
    room_number: str = Field(min_length=1, max_length=40)


class RoomUpdate(BaseModel):
    building_name: str | None = Field(default=None, max_length=120)
    floor: int | None = Field(default=None, ge=-5, le=100)
    room_number: str | None = Field(default=None, min_length=1, max_length=40)
    version: int = Field(ge=1)


class RoomRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    school_id: str
    organization_id: str
    hostel_id: str
    hostel_name: str | None = None
    building_name: str | None
    floor: int | None
    room_number: str
    status: EntityStatus
    archived_at: datetime | None
    version: int
    created_at: datetime
    updated_at: datetime
    bed_count: int | None = None
    occupied_beds: int | None = None


class BedCreate(BaseModel):
    room_id: str
    bed_code: str = Field(min_length=1, max_length=40)


class BedUpdate(BaseModel):
    bed_code: str | None = Field(default=None, min_length=1, max_length=40)
    status: BedStatus | None = None
    version: int = Field(ge=1)


class BedRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    school_id: str
    organization_id: str
    room_id: str
    room_number: str | None = None
    hostel_id: str | None = None
    hostel_name: str | None = None
    bed_code: str
    status: BedStatus
    archived_at: datetime | None
    version: int
    created_at: datetime
    updated_at: datetime
    occupied: bool | None = None


class AllocationCreate(BaseModel):
    student_id: str
    bed_id: str
    allocated_from: date
    notes: str | None = None


class AllocationTransfer(BaseModel):
    version: int = Field(ge=1)
    new_bed_id: str
    transfer_date: date
    notes: str | None = None


class AllocationEnd(BaseModel):
    version: int = Field(ge=1)
    allocated_to: date
    notes: str | None = None


class AllocationRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    school_id: str
    organization_id: str
    student_id: str
    student_name: str | None = None
    admission_number: str | None = None
    bed_id: str
    bed_code: str | None = None
    room_id: str | None = None
    room_number: str | None = None
    hostel_id: str | None = None
    hostel_name: str | None = None
    allocated_from: date
    allocated_to: date | None
    status: AllocationStatus
    notes: str | None
    version: int
    created_at: datetime
    updated_at: datetime
