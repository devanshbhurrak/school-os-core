"""Tenant-scoped library data access."""
from __future__ import annotations

from datetime import date

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.pagination import CursorPage, CursorParams
from app.db.repository import paginate_cursor
from app.modules.operations.enums import (
    CopyStatus,
    EntityStatus,
    LoanStatus,
    ReservationStatus,
)
from app.modules.operations.library.models import (
    LibraryBook,
    LibraryCopy,
    LibraryLoan,
    LibraryPolicy,
    LibraryReservation,
)


def _like(value: str) -> str:
    return f"%{value.strip().lower()}%"


# --- Books ------------------------------------------------------------------
async def get_book(session: AsyncSession, school_id: str, book_id: str) -> LibraryBook | None:
    stmt = select(LibraryBook).where(
        LibraryBook.id == book_id,
        LibraryBook.school_id == school_id,
        LibraryBook.deleted_at.is_(None),
    )
    return (await session.scalars(stmt)).first()


async def get_book_by_isbn(
    session: AsyncSession, school_id: str, isbn: str, *, exclude_id: str | None = None
) -> LibraryBook | None:
    stmt = select(LibraryBook).where(
        LibraryBook.school_id == school_id,
        LibraryBook.isbn == isbn.strip(),
        LibraryBook.deleted_at.is_(None),
    )
    if exclude_id:
        stmt = stmt.where(LibraryBook.id != exclude_id)
    return (await session.scalars(stmt)).first()


async def list_books(
    session: AsyncSession,
    school_id: str,
    params: CursorParams,
    *,
    search: str | None = None,
    status: str | None = None,
    include_archived: bool = False,
) -> CursorPage[LibraryBook]:
    stmt = select(LibraryBook).where(
        LibraryBook.school_id == school_id,
        LibraryBook.deleted_at.is_(None),
    )
    if status:
        stmt = stmt.where(LibraryBook.status == status)
    elif not include_archived:
        stmt = stmt.where(LibraryBook.status != EntityStatus.ARCHIVED.value)
    if search:
        pattern = _like(search)
        stmt = stmt.where(
            or_(
                func.lower(LibraryBook.title).like(pattern),
                func.lower(func.coalesce(LibraryBook.author, "")).like(pattern),
                func.lower(func.coalesce(LibraryBook.isbn, "")).like(pattern),
            )
        )
    return await paginate_cursor(session, stmt, params, model=LibraryBook)


# --- Copies -----------------------------------------------------------------
async def get_copy(session: AsyncSession, school_id: str, copy_id: str) -> LibraryCopy | None:
    stmt = select(LibraryCopy).where(
        LibraryCopy.id == copy_id,
        LibraryCopy.school_id == school_id,
        LibraryCopy.deleted_at.is_(None),
    )
    return (await session.scalars(stmt)).first()


async def get_copy_by_code(
    session: AsyncSession, school_id: str, copy_code: str
) -> LibraryCopy | None:
    stmt = select(LibraryCopy).where(
        LibraryCopy.school_id == school_id,
        func.lower(LibraryCopy.copy_code) == copy_code.strip().lower(),
        LibraryCopy.deleted_at.is_(None),
    )
    return (await session.scalars(stmt)).first()


async def list_copies(
    session: AsyncSession,
    school_id: str,
    params: CursorParams,
    *,
    book_id: str | None = None,
    status: str | None = None,
    search: str | None = None,
    include_archived: bool = False,
) -> CursorPage[LibraryCopy]:
    stmt = select(LibraryCopy).where(
        LibraryCopy.school_id == school_id,
        LibraryCopy.deleted_at.is_(None),
    )
    if book_id:
        stmt = stmt.where(LibraryCopy.book_id == book_id)
    if status:
        stmt = stmt.where(LibraryCopy.status == status)
    if not include_archived:
        stmt = stmt.where(LibraryCopy.archived_at.is_(None))
    if search:
        stmt = stmt.where(func.lower(LibraryCopy.copy_code).like(_like(search)))
    return await paginate_cursor(session, stmt, params, model=LibraryCopy)


async def copy_status_counts(
    session: AsyncSession, school_id: str, book_ids: set[str]
) -> dict[str, tuple[int, int]]:
    if not book_ids:
        return {}
    rows = (
        await session.execute(
            select(
                LibraryCopy.book_id,
                func.count(),
                func.count().filter(LibraryCopy.status == CopyStatus.AVAILABLE.value),
            )
            .where(
                LibraryCopy.school_id == school_id,
                LibraryCopy.book_id.in_(book_ids),
                LibraryCopy.deleted_at.is_(None),
                LibraryCopy.archived_at.is_(None),
            )
            .group_by(LibraryCopy.book_id)
        )
    ).all()
    return {book_id: (int(total), int(available)) for book_id, total, available in rows}


async def count_available_copies(
    session: AsyncSession,
    school_id: str,
    book_id: str,
    *,
    exclude_copy_id: str | None = None,
) -> int:
    stmt = select(func.count()).select_from(LibraryCopy).where(
        LibraryCopy.school_id == school_id,
        LibraryCopy.book_id == book_id,
        LibraryCopy.status == CopyStatus.AVAILABLE.value,
        LibraryCopy.deleted_at.is_(None),
        LibraryCopy.archived_at.is_(None),
    )
    if exclude_copy_id:
        stmt = stmt.where(LibraryCopy.id != exclude_copy_id)
    return int((await session.scalar(stmt)) or 0)


# --- Policies ---------------------------------------------------------------
async def get_policy(session: AsyncSession, school_id: str, policy_id: str) -> LibraryPolicy | None:
    stmt = select(LibraryPolicy).where(
        LibraryPolicy.id == policy_id,
        LibraryPolicy.school_id == school_id,
    )
    return (await session.scalars(stmt)).first()


async def get_policy_on(
    session: AsyncSession, school_id: str, on_date: date
) -> LibraryPolicy | None:
    stmt = (
        select(LibraryPolicy)
        .where(
            LibraryPolicy.school_id == school_id,
            LibraryPolicy.effective_from <= on_date,
            or_(
                LibraryPolicy.effective_to.is_(None),
                LibraryPolicy.effective_to >= on_date,
            ),
        )
        .order_by(LibraryPolicy.effective_from.desc())
        .limit(1)
    )
    return (await session.scalars(stmt)).first()


async def find_overlapping_policy(
    session: AsyncSession,
    school_id: str,
    effective_from: date,
    effective_to: date | None,
    *,
    exclude_id: str | None = None,
) -> LibraryPolicy | None:
    stmt = select(LibraryPolicy).where(
        LibraryPolicy.school_id == school_id,
        or_(
            LibraryPolicy.effective_to.is_(None),
            LibraryPolicy.effective_to >= effective_from,
        ),
    )
    if effective_to is not None:
        stmt = stmt.where(LibraryPolicy.effective_from <= effective_to)
    if exclude_id:
        stmt = stmt.where(LibraryPolicy.id != exclude_id)
    return (await session.scalars(stmt)).first()


async def list_policies(
    session: AsyncSession, school_id: str, params: CursorParams
) -> CursorPage[LibraryPolicy]:
    stmt = select(LibraryPolicy).where(LibraryPolicy.school_id == school_id)
    return await paginate_cursor(session, stmt, params, model=LibraryPolicy)


# --- Loans ------------------------------------------------------------------
async def get_loan(session: AsyncSession, school_id: str, loan_id: str) -> LibraryLoan | None:
    stmt = select(LibraryLoan).where(
        LibraryLoan.id == loan_id,
        LibraryLoan.school_id == school_id,
    )
    return (await session.scalars(stmt)).first()


async def find_active_loan_for_copy(
    session: AsyncSession, school_id: str, copy_id: str
) -> LibraryLoan | None:
    stmt = select(LibraryLoan).where(
        LibraryLoan.school_id == school_id,
        LibraryLoan.copy_id == copy_id,
        LibraryLoan.status == LoanStatus.ACTIVE.value,
    )
    return (await session.scalars(stmt)).first()


async def count_active_loans_for_borrower(
    session: AsyncSession,
    school_id: str,
    *,
    student_id: str | None = None,
    employee_id: str | None = None,
) -> int:
    stmt = select(func.count()).select_from(LibraryLoan).where(
        LibraryLoan.school_id == school_id,
        LibraryLoan.status == LoanStatus.ACTIVE.value,
    )
    if student_id is not None:
        stmt = stmt.where(LibraryLoan.borrower_student_id == student_id)
    else:
        stmt = stmt.where(LibraryLoan.borrower_employee_id == employee_id)
    return int((await session.scalar(stmt)) or 0)


async def list_loans(
    session: AsyncSession,
    school_id: str,
    params: CursorParams,
    *,
    copy_id: str | None = None,
    borrower_type: str | None = None,
    borrower_id: str | None = None,
    status: str | None = None,
    include_history: bool = False,
    overdue_on: date | None = None,
) -> CursorPage[LibraryLoan]:
    stmt = select(LibraryLoan).where(LibraryLoan.school_id == school_id)
    if copy_id:
        stmt = stmt.where(LibraryLoan.copy_id == copy_id)
    if borrower_type and borrower_id:
        if borrower_type == "STUDENT":
            stmt = stmt.where(LibraryLoan.borrower_student_id == borrower_id)
        else:
            stmt = stmt.where(LibraryLoan.borrower_employee_id == borrower_id)
    if status:
        stmt = stmt.where(LibraryLoan.status == status)
    elif not include_history:
        stmt = stmt.where(LibraryLoan.status == LoanStatus.ACTIVE.value)
    if overdue_on is not None:
        stmt = stmt.where(
            LibraryLoan.status == LoanStatus.ACTIVE.value,
            LibraryLoan.due_on < overdue_on,
        )
    return await paginate_cursor(session, stmt, params, model=LibraryLoan)


# --- Reservations -----------------------------------------------------------
async def get_reservation(
    session: AsyncSession, school_id: str, reservation_id: str
) -> LibraryReservation | None:
    stmt = select(LibraryReservation).where(
        LibraryReservation.id == reservation_id,
        LibraryReservation.school_id == school_id,
    )
    return (await session.scalars(stmt)).first()


async def find_pending_reservation(
    session: AsyncSession,
    school_id: str,
    book_id: str,
    *,
    student_id: str | None = None,
    employee_id: str | None = None,
) -> LibraryReservation | None:
    stmt = select(LibraryReservation).where(
        LibraryReservation.school_id == school_id,
        LibraryReservation.book_id == book_id,
        LibraryReservation.status == ReservationStatus.PENDING.value,
    )
    if student_id is not None:
        stmt = stmt.where(LibraryReservation.borrower_student_id == student_id)
    else:
        stmt = stmt.where(LibraryReservation.borrower_employee_id == employee_id)
    return (await session.scalars(stmt)).first()


async def list_reservations(
    session: AsyncSession,
    school_id: str,
    params: CursorParams,
    *,
    book_id: str | None = None,
    status: str | None = None,
) -> CursorPage[LibraryReservation]:
    stmt = select(LibraryReservation).where(LibraryReservation.school_id == school_id)
    if book_id:
        stmt = stmt.where(LibraryReservation.book_id == book_id)
    if status:
        stmt = stmt.where(LibraryReservation.status == status)
    return await paginate_cursor(session, stmt, params, model=LibraryReservation)
