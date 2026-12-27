"""Library request/response schemas."""
from __future__ import annotations

from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, Field

from app.modules.operations.enums import (
    BorrowerType,
    CopyStatus,
    EntityStatus,
    LoanStatus,
    ReservationStatus,
)


class BookCreate(BaseModel):
    isbn: str | None = Field(default=None, max_length=20)
    title: str = Field(min_length=1, max_length=300)
    author: str | None = Field(default=None, max_length=200)
    publisher: str | None = Field(default=None, max_length=200)
    category: str | None = Field(default=None, max_length=80)
    edition: str | None = Field(default=None, max_length=40)
    language: str | None = Field(default=None, max_length=40)


class BookUpdate(BaseModel):
    isbn: str | None = Field(default=None, max_length=20)
    title: str | None = Field(default=None, min_length=1, max_length=300)
    author: str | None = Field(default=None, max_length=200)
    publisher: str | None = Field(default=None, max_length=200)
    category: str | None = Field(default=None, max_length=80)
    edition: str | None = Field(default=None, max_length=40)
    language: str | None = Field(default=None, max_length=40)
    version: int = Field(ge=1)


class VersionedAction(BaseModel):
    version: int = Field(ge=1)


class BookRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    school_id: str
    organization_id: str
    isbn: str | None
    title: str
    author: str | None
    publisher: str | None
    category: str | None
    edition: str | None
    language: str | None
    status: EntityStatus
    archived_at: datetime | None
    version: int
    created_at: datetime
    updated_at: datetime
    total_copies: int | None = None
    available_copies: int | None = None


class CopyCreate(BaseModel):
    book_id: str
    copy_code: str = Field(min_length=1, max_length=40)
    acquired_on: date | None = None
    notes: str | None = None


class CopyUpdate(BaseModel):
    status: CopyStatus | None = None
    notes: str | None = None
    version: int = Field(ge=1)


class CopyRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    school_id: str
    organization_id: str
    book_id: str
    book_title: str | None = None
    copy_code: str
    status: CopyStatus
    acquired_on: date | None
    notes: str | None
    version: int
    created_at: datetime
    updated_at: datetime


class PolicyCreate(BaseModel):
    effective_from: date
    effective_to: date | None = None
    max_active_loans: int = Field(ge=1, le=100)
    loan_duration_days: int = Field(ge=1, le=365)
    max_renewals: int = Field(default=0, ge=0, le=20)
    renewal_duration_days: int = Field(ge=1, le=365)
    allow_reservations: bool = True
    notes: str | None = None


class PolicyUpdate(BaseModel):
    effective_to: date | None = None
    max_active_loans: int | None = Field(default=None, ge=1, le=100)
    loan_duration_days: int | None = Field(default=None, ge=1, le=365)
    max_renewals: int | None = Field(default=None, ge=0, le=20)
    renewal_duration_days: int | None = Field(default=None, ge=1, le=365)
    allow_reservations: bool | None = None
    notes: str | None = None
    version: int = Field(ge=1)


class PolicyRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    school_id: str
    organization_id: str
    effective_from: date
    effective_to: date | None
    max_active_loans: int
    loan_duration_days: int
    max_renewals: int
    renewal_duration_days: int
    allow_reservations: bool
    notes: str | None
    version: int
    created_at: datetime
    updated_at: datetime


class LoanCreate(BaseModel):
    copy_id: str
    borrower_type: BorrowerType
    borrower_id: str


class LoanReturn(BaseModel):
    version: int = Field(ge=1)
    returned_on: date | None = None
    notes: str | None = None


class LoanRenew(BaseModel):
    version: int = Field(ge=1)


class LoanRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    school_id: str
    organization_id: str
    copy_id: str
    copy_code: str | None = None
    book_id: str | None = None
    book_title: str | None = None
    borrower_type: BorrowerType
    borrower_student_id: str | None
    borrower_employee_id: str | None
    borrower_name: str | None = None
    issued_on: date
    due_on: date
    returned_on: date | None
    status: LoanStatus
    renewal_count: int
    notes: str | None
    version: int
    created_at: datetime
    updated_at: datetime


class ReservationCreate(BaseModel):
    book_id: str
    borrower_type: BorrowerType
    borrower_id: str
    notes: str | None = None


class ReservationCancel(BaseModel):
    version: int = Field(ge=1)


class ReservationRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    school_id: str
    organization_id: str
    book_id: str
    book_title: str | None = None
    borrower_type: BorrowerType
    borrower_student_id: str | None
    borrower_employee_id: str | None
    borrower_name: str | None = None
    reserved_on: date
    status: ReservationStatus
    notes: str | None
    version: int
    created_at: datetime
    updated_at: datetime
