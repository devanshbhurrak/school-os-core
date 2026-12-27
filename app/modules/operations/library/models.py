"""Library models: catalogue books, physical copies, lending policy, loans and reservations."""
from __future__ import annotations

from datetime import date

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.mixins import ActorMixin, PKMixin, SoftDeleteMixin, TimestampMixin, VersionMixin
from app.db.types import ULIDType, enum_check
from app.modules.operations.enums import (
    BorrowerType,
    CopyStatus,
    EntityStatus,
    LoanStatus,
    ReservationStatus,
)


class LibraryBook(
    PKMixin, TimestampMixin, VersionMixin, SoftDeleteMixin, ActorMixin, Base
):
    """Catalogue record (title-level). Physical copies live in `library_copies`."""

    __tablename__ = "library_books"

    school_id: Mapped[str] = mapped_column(
        ULIDType, ForeignKey("schools.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    organization_id: Mapped[str] = mapped_column(
        ULIDType, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False
    )
    isbn: Mapped[str | None] = mapped_column(String(20))
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    author: Mapped[str | None] = mapped_column(String(200))
    publisher: Mapped[str | None] = mapped_column(String(200))
    category: Mapped[str | None] = mapped_column(String(80))
    edition: Mapped[str | None] = mapped_column(String(40))
    language: Mapped[str | None] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default=EntityStatus.ACTIVE.value,
        server_default=EntityStatus.ACTIVE.value,
    )

    __table_args__ = (
        enum_check("status", EntityStatus, "ck_library_books_status"),
        Index("ix_library_books_school_title", "school_id", "title"),
        Index(
            "uq_library_books_school_isbn",
            "school_id",
            "isbn",
            unique=True,
            postgresql_where=text("isbn IS NOT NULL AND deleted_at IS NULL"),
        ),
    )


class LibraryCopy(
    PKMixin, TimestampMixin, VersionMixin, SoftDeleteMixin, ActorMixin, Base
):
    __tablename__ = "library_copies"

    school_id: Mapped[str] = mapped_column(
        ULIDType, ForeignKey("schools.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    organization_id: Mapped[str] = mapped_column(
        ULIDType, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False
    )
    book_id: Mapped[str] = mapped_column(
        ULIDType, ForeignKey("library_books.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    copy_code: Mapped[str] = mapped_column(String(40), nullable=False)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default=CopyStatus.AVAILABLE.value,
        server_default=CopyStatus.AVAILABLE.value,
    )
    acquired_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    notes: Mapped[str | None] = mapped_column(Text)

    __table_args__ = (
        enum_check("status", CopyStatus, "ck_library_copies_status"),
        UniqueConstraint("school_id", "copy_code", name="uq_library_copies_school_code"),
        Index("ix_library_copies_school_book_status", "school_id", "book_id", "status"),
    )


class LibraryPolicy(PKMixin, TimestampMixin, VersionMixin, ActorMixin, Base):
    """Effective-dated borrowing policy; never hard-coded."""

    __tablename__ = "library_policies"

    school_id: Mapped[str] = mapped_column(
        ULIDType, ForeignKey("schools.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    organization_id: Mapped[str] = mapped_column(
        ULIDType, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False
    )
    effective_from: Mapped[date] = mapped_column(Date, nullable=False)
    effective_to: Mapped[date | None] = mapped_column(Date, nullable=True)
    max_active_loans: Mapped[int] = mapped_column(Integer, nullable=False)
    loan_duration_days: Mapped[int] = mapped_column(Integer, nullable=False)
    max_renewals: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    renewal_duration_days: Mapped[int] = mapped_column(Integer, nullable=False)
    allow_reservations: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("true")
    )
    notes: Mapped[str | None] = mapped_column(Text)

    __table_args__ = (
        CheckConstraint(
            "effective_to IS NULL OR effective_to >= effective_from",
            name="ck_library_policies_date_order",
        ),
        CheckConstraint("max_active_loans > 0", name="ck_library_policies_max_loans_positive"),
        CheckConstraint(
            "loan_duration_days > 0", name="ck_library_policies_loan_duration_positive"
        ),
        CheckConstraint("max_renewals >= 0", name="ck_library_policies_max_renewals_non_negative"),
        CheckConstraint(
            "renewal_duration_days > 0",
            name="ck_library_policies_renewal_duration_positive",
        ),
        Index("ix_library_policies_school_effective", "school_id", "effective_from"),
    )


class LibraryLoan(PKMixin, TimestampMixin, VersionMixin, ActorMixin, Base):
    __tablename__ = "library_loans"

    school_id: Mapped[str] = mapped_column(
        ULIDType, ForeignKey("schools.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    organization_id: Mapped[str] = mapped_column(
        ULIDType, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False
    )
    copy_id: Mapped[str] = mapped_column(
        ULIDType, ForeignKey("library_copies.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    borrower_type: Mapped[str] = mapped_column(String(16), nullable=False)
    borrower_student_id: Mapped[str | None] = mapped_column(
        ULIDType, ForeignKey("students.id", ondelete="RESTRICT"), nullable=True, index=True
    )
    borrower_employee_id: Mapped[str | None] = mapped_column(
        ULIDType, ForeignKey("employees.id", ondelete="RESTRICT"), nullable=True, index=True
    )
    issued_on: Mapped[date] = mapped_column(Date, nullable=False)
    due_on: Mapped[date] = mapped_column(Date, nullable=False)
    returned_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default=LoanStatus.ACTIVE.value,
        server_default=LoanStatus.ACTIVE.value,
    )
    renewal_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    notes: Mapped[str | None] = mapped_column(Text)

    __table_args__ = (
        enum_check("borrower_type", BorrowerType, "ck_library_loans_borrower_type"),
        enum_check("status", LoanStatus, "ck_library_loans_status"),
        CheckConstraint("due_on >= issued_on", name="ck_library_loans_due_after_issue"),
        CheckConstraint(
            "returned_on IS NULL OR returned_on >= issued_on",
            name="ck_library_loans_return_after_issue",
        ),
        CheckConstraint("renewal_count >= 0", name="ck_library_loans_renewal_non_negative"),
        CheckConstraint(
            "(borrower_type = 'STUDENT' AND borrower_student_id IS NOT NULL "
            "AND borrower_employee_id IS NULL) OR "
            "(borrower_type = 'EMPLOYEE' AND borrower_employee_id IS NOT NULL "
            "AND borrower_student_id IS NULL)",
            name="ck_library_loans_borrower_reference",
        ),
        CheckConstraint(
            "status <> 'RETURNED' OR returned_on IS NOT NULL",
            name="ck_library_loans_returned_date_required",
        ),
        Index("ix_library_loans_school_status_due", "school_id", "status", "due_on"),
        Index(
            "uq_library_loans_one_active_per_copy",
            "copy_id",
            unique=True,
            postgresql_where=text("status = 'ACTIVE'"),
        ),
    )


class LibraryReservation(PKMixin, TimestampMixin, VersionMixin, ActorMixin, Base):
    __tablename__ = "library_reservations"

    school_id: Mapped[str] = mapped_column(
        ULIDType, ForeignKey("schools.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    organization_id: Mapped[str] = mapped_column(
        ULIDType, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False
    )
    book_id: Mapped[str] = mapped_column(
        ULIDType, ForeignKey("library_books.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    borrower_type: Mapped[str] = mapped_column(String(16), nullable=False)
    borrower_student_id: Mapped[str | None] = mapped_column(
        ULIDType, ForeignKey("students.id", ondelete="RESTRICT"), nullable=True, index=True
    )
    borrower_employee_id: Mapped[str | None] = mapped_column(
        ULIDType, ForeignKey("employees.id", ondelete="RESTRICT"), nullable=True, index=True
    )
    reserved_on: Mapped[date] = mapped_column(Date, nullable=False)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default=ReservationStatus.PENDING.value,
        server_default=ReservationStatus.PENDING.value,
    )
    notes: Mapped[str | None] = mapped_column(Text)

    __table_args__ = (
        enum_check("borrower_type", BorrowerType, "ck_library_reservations_borrower_type"),
        enum_check("status", ReservationStatus, "ck_library_reservations_status"),
        CheckConstraint(
            "(borrower_type = 'STUDENT' AND borrower_student_id IS NOT NULL "
            "AND borrower_employee_id IS NULL) OR "
            "(borrower_type = 'EMPLOYEE' AND borrower_employee_id IS NOT NULL "
            "AND borrower_student_id IS NULL)",
            name="ck_library_reservations_borrower_reference",
        ),
        Index("ix_library_reservations_school_status", "school_id", "status"),
        Index(
            "uq_library_reservations_pending_student",
            "book_id",
            "borrower_student_id",
            unique=True,
            postgresql_where=text("status = 'PENDING' AND borrower_student_id IS NOT NULL"),
        ),
        Index(
            "uq_library_reservations_pending_employee",
            "book_id",
            "borrower_employee_id",
            unique=True,
            postgresql_where=text("status = 'PENDING' AND borrower_employee_id IS NOT NULL"),
        ),
    )
