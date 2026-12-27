"""Library business logic: catalogue, copies, policies, circulation and reservations."""
from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import RequestContext
from app.core.errors import ConflictError, InvalidRequestError, NotFoundError, StaleResourceError
from app.core.pagination import CursorPage, CursorParams
from app.modules.hr.common import school_local_today
from app.modules.hr.employees.models import Employee
from app.modules.operations.common import advisory_lock, require_school, snapshot
from app.modules.operations.enums import (
    BorrowerType,
    CopyStatus,
    EntityStatus,
    LoanStatus,
    ReservationStatus,
)
from app.modules.operations.library import repository
from app.modules.operations.library.models import (
    LibraryBook,
    LibraryCopy,
    LibraryLoan,
    LibraryPolicy,
    LibraryReservation,
)
from app.modules.operations.library.schemas import (
    BookCreate,
    BookRead,
    BookUpdate,
    CopyCreate,
    CopyRead,
    CopyUpdate,
    LoanCreate,
    LoanRead,
    LoanRenew,
    LoanReturn,
    PolicyCreate,
    PolicyRead,
    PolicyUpdate,
    ReservationCancel,
    ReservationCreate,
    ReservationRead,
)
from app.modules.people.models import Person
from app.modules.platform_.audit.service import audit
from app.modules.students.models import Student

_BOOK_FIELDS = ["isbn", "title", "author", "publisher", "category", "edition", "language", "status"]
_COPY_FIELDS = ["book_id", "copy_code", "status", "acquired_on", "notes"]
_POLICY_FIELDS = [
    "effective_from",
    "effective_to",
    "max_active_loans",
    "loan_duration_days",
    "max_renewals",
    "renewal_duration_days",
    "allow_reservations",
]
_LOAN_FIELDS = [
    "copy_id",
    "borrower_type",
    "borrower_student_id",
    "borrower_employee_id",
    "issued_on",
    "due_on",
    "returned_on",
    "status",
    "renewal_count",
]
_RESERVATION_FIELDS = [
    "book_id",
    "borrower_type",
    "borrower_student_id",
    "borrower_employee_id",
    "reserved_on",
    "status",
]

_INACTIVE_EMPLOYEE_STATUSES = ("RESIGNED", "TERMINATED", "RETIRED", "INACTIVE")


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------
async def _get_book_or_404(session: AsyncSession, school_id: str, book_id: str) -> LibraryBook:
    book = await repository.get_book(session, school_id, book_id)
    if book is None:
        raise NotFoundError("The library book was not found.", code="LIBRARY_BOOK_NOT_FOUND")
    return book


async def _get_copy_or_404(session: AsyncSession, school_id: str, copy_id: str) -> LibraryCopy:
    copy = await repository.get_copy(session, school_id, copy_id)
    if copy is None:
        raise NotFoundError("The library copy was not found.", code="LIBRARY_COPY_NOT_FOUND")
    return copy


async def _resolve_borrower(
    session: AsyncSession, school_id: str, borrower_type: BorrowerType, borrower_id: str
) -> tuple[str | None, str | None]:
    """Validate the borrower exists in this school and is active."""
    if borrower_type == BorrowerType.STUDENT:
        student = (
            await session.scalars(
                select(Student).where(
                    Student.id == borrower_id,
                    Student.school_id == school_id,
                    Student.deleted_at.is_(None),
                )
            )
        ).first()
        if student is None:
            raise NotFoundError("The student was not found.", code="STUDENT_NOT_FOUND")
        if student.status != "ACTIVE":
            raise ConflictError(
                "Only active students can borrow or reserve library items.",
                code="STUDENT_NOT_ACTIVE",
            )
        return borrower_id, None
    employee = (
        await session.scalars(
            select(Employee).where(
                Employee.id == borrower_id,
                Employee.school_id == school_id,
                Employee.deleted_at.is_(None),
            )
        )
    ).first()
    if employee is None:
        raise NotFoundError("The employee was not found.", code="EMPLOYEE_NOT_FOUND")
    if employee.archived_at is not None or employee.status in _INACTIVE_EMPLOYEE_STATUSES:
        raise ConflictError(
            "Only active employees can borrow or reserve library items.",
            code="EMPLOYEE_INACTIVE",
        )
    return None, borrower_id


async def _require_policy(session: AsyncSession, school_id: str, on_date: date) -> LibraryPolicy:
    policy = await repository.get_policy_on(session, school_id, on_date)
    if policy is None:
        raise ConflictError(
            "No library lending policy is effective for this date.",
            code="LIBRARY_POLICY_NOT_CONFIGURED",
            details={"date": str(on_date)},
        )
    return policy


async def _borrower_names(
    session: AsyncSession,
    school_id: str,
    student_ids: set[str],
    employee_ids: set[str],
) -> dict[str, str]:
    names: dict[str, str] = {}
    if student_ids:
        rows = (
            await session.execute(
                select(Student.id, Person.first_name, Person.last_name)
                .join(Person, Student.person_id == Person.id)
                .where(Student.school_id == school_id, Student.id.in_(student_ids))
            )
        ).all()
        for sid, first, last in rows:
            names[sid] = f"{first} {last}".strip()
    if employee_ids:
        rows = (
            await session.execute(
                select(Employee.id, Person.first_name, Person.last_name)
                .join(Person, Employee.person_id == Person.id)
                .where(Employee.school_id == school_id, Employee.id.in_(employee_ids))
            )
        ).all()
        for eid, first, last in rows:
            names[eid] = f"{first} {last}".strip()
    return names


async def _copy_and_book_maps(
    session: AsyncSession, school_id: str, copy_ids: set[str]
) -> dict[str, tuple[LibraryCopy, LibraryBook | None]]:
    if not copy_ids:
        return {}
    copies = (
        await session.scalars(
            select(LibraryCopy).where(
                LibraryCopy.school_id == school_id, LibraryCopy.id.in_(copy_ids)
            )
        )
    ).all()
    book_ids = {c.book_id for c in copies}
    books = (
        await session.scalars(
            select(LibraryBook).where(
                LibraryBook.school_id == school_id, LibraryBook.id.in_(book_ids)
            )
        )
    ).all() if book_ids else []
    book_map = {b.id: b for b in books}
    return {c.id: (c, book_map.get(c.book_id)) for c in copies}


# ---------------------------------------------------------------------------
# Books
# ---------------------------------------------------------------------------
async def list_books(
    session: AsyncSession,
    ctx: RequestContext,
    params: CursorParams,
    *,
    search: str | None = None,
    status: str | None = None,
    include_archived: bool = False,
) -> CursorPage[BookRead]:
    school_id = require_school(ctx)
    page = await repository.list_books(
        session,
        school_id,
        params,
        search=search,
        status=status,
        include_archived=include_archived,
    )
    counts = await repository.copy_status_counts(
        session, school_id, {b.id for b in page.items}
    )
    items = []
    for book in page.items:
        total, available = counts.get(book.id, (0, 0))
        items.append(
            BookRead.model_validate(book).model_copy(
                update={"total_copies": total, "available_copies": available}
            )
        )
    return CursorPage[BookRead](items=items, next_cursor=page.next_cursor, has_more=page.has_more)


async def get_book(session: AsyncSession, ctx: RequestContext, book_id: str) -> BookRead:
    school_id = require_school(ctx)
    book = await _get_book_or_404(session, school_id, book_id)
    counts = await repository.copy_status_counts(session, school_id, {book.id})
    total, available = counts.get(book.id, (0, 0))
    return BookRead.model_validate(book).model_copy(
        update={"total_copies": total, "available_copies": available}
    )


async def get_book_model(session: AsyncSession, ctx: RequestContext, book_id: str) -> LibraryBook:
    return await _get_book_or_404(session, require_school(ctx), book_id)


async def create_book(session: AsyncSession, ctx: RequestContext, data: BookCreate) -> BookRead:
    school_id = require_school(ctx)
    isbn = data.isbn.strip() if data.isbn else None
    if isbn and await repository.get_book_by_isbn(session, school_id, isbn):
        raise ConflictError(
            "A book with this ISBN already exists in the catalogue.",
            code="LIBRARY_ISBN_TAKEN",
            details={"isbn": isbn},
        )
    book = LibraryBook(
        school_id=school_id,
        organization_id=ctx.organization_id,
        isbn=isbn or None,
        title=data.title.strip(),
        author=data.author,
        publisher=data.publisher,
        category=data.category,
        edition=data.edition,
        language=data.language,
        created_by_id=ctx.user_id,
        updated_by_id=ctx.user_id,
    )
    session.add(book)
    await session.flush()
    await audit(
        session,
        ctx,
        action="LIBRARY_BOOK_CREATED",
        entity_type="library_book",
        entity_id=book.id,
        summary=f"Library book {book.title!r} created",
        after=snapshot(book, _BOOK_FIELDS),
    )
    return BookRead.model_validate(book).model_copy(
        update={"total_copies": 0, "available_copies": 0}
    )


async def update_book(
    session: AsyncSession, ctx: RequestContext, book: LibraryBook, data: BookUpdate
) -> LibraryBook:
    if book.version != data.version:
        raise StaleResourceError()
    if book.archived_at is not None or book.status == EntityStatus.ARCHIVED.value:
        raise ConflictError("This book is archived and cannot be modified.", code="BOOK_ARCHIVED")
    payload = data.model_dump(exclude_unset=True, exclude={"version"})
    if "isbn" in payload:
        isbn = payload["isbn"].strip() if payload["isbn"] else None
        payload["isbn"] = isbn or None
        if isbn:
            other = await repository.get_book_by_isbn(
                session, book.school_id, isbn, exclude_id=book.id
            )
            if other is not None:
                raise ConflictError(
                    "A book with this ISBN already exists in the catalogue.",
                    code="LIBRARY_ISBN_TAKEN",
                )
    if payload.get("title"):
        payload["title"] = payload["title"].strip()
    before = snapshot(book, _BOOK_FIELDS)
    for field, value in payload.items():
        setattr(book, field, value)
    book.updated_by_id = ctx.user_id
    await session.flush()
    await audit(
        session,
        ctx,
        action="LIBRARY_BOOK_UPDATED",
        entity_type="library_book",
        entity_id=book.id,
        summary=f"Library book {book.title!r} updated",
        before=before,
        after=snapshot(book, _BOOK_FIELDS),
    )
    return book


async def archive_book(
    session: AsyncSession, ctx: RequestContext, book: LibraryBook, version: int
) -> LibraryBook:
    if book.version != version:
        raise StaleResourceError()
    if book.archived_at is not None:
        raise ConflictError("This book is already archived.", code="BOOK_ALREADY_ARCHIVED")
    copies = (
        await session.scalars(
            select(LibraryCopy).where(
                LibraryCopy.school_id == book.school_id,
                LibraryCopy.book_id == book.id,
                LibraryCopy.deleted_at.is_(None),
            )
        )
    ).all()
    for copy in copies:
        if await repository.find_active_loan_for_copy(session, book.school_id, copy.id):
            raise ConflictError(
                "Return all active loans before archiving this book.",
                code="BOOK_HAS_ACTIVE_LOANS",
            )
    before = snapshot(book, _BOOK_FIELDS)
    book.status = EntityStatus.ARCHIVED.value
    book.archived_at = datetime.now(UTC)
    book.updated_by_id = ctx.user_id
    await session.flush()
    await audit(
        session,
        ctx,
        action="LIBRARY_BOOK_ARCHIVED",
        entity_type="library_book",
        entity_id=book.id,
        summary=f"Library book {book.title!r} archived",
        before=before,
        after=snapshot(book, _BOOK_FIELDS),
    )
    return book


# ---------------------------------------------------------------------------
# Copies
# ---------------------------------------------------------------------------
async def list_copies(
    session: AsyncSession,
    ctx: RequestContext,
    params: CursorParams,
    *,
    book_id: str | None = None,
    status: str | None = None,
    search: str | None = None,
    include_archived: bool = False,
) -> CursorPage[CopyRead]:
    school_id = require_school(ctx)
    page = await repository.list_copies(
        session,
        school_id,
        params,
        book_id=book_id,
        status=status,
        search=search,
        include_archived=include_archived,
    )
    book_ids = {c.book_id for c in page.items}
    book_map: dict[str, LibraryBook] = {}
    if book_ids:
        books = (
            await session.scalars(
                select(LibraryBook).where(
                    LibraryBook.school_id == school_id, LibraryBook.id.in_(book_ids)
                )
            )
        ).all()
        book_map = {b.id: b for b in books}
    items = [
        CopyRead.model_validate(c).model_copy(
            update={
                "book_title": book_map[c.book_id].title if c.book_id in book_map else None
            }
        )
        for c in page.items
    ]
    return CursorPage[CopyRead](items=items, next_cursor=page.next_cursor, has_more=page.has_more)


async def get_copy(session: AsyncSession, ctx: RequestContext, copy_id: str) -> CopyRead:
    school_id = require_school(ctx)
    copy = await _get_copy_or_404(session, school_id, copy_id)
    book = await repository.get_book(session, school_id, copy.book_id)
    return CopyRead.model_validate(copy).model_copy(
        update={"book_title": book.title if book else None}
    )


async def get_copy_model(session: AsyncSession, ctx: RequestContext, copy_id: str) -> LibraryCopy:
    return await _get_copy_or_404(session, require_school(ctx), copy_id)


async def create_copy(session: AsyncSession, ctx: RequestContext, data: CopyCreate) -> CopyRead:
    school_id = require_school(ctx)
    book = await _get_book_or_404(session, school_id, data.book_id)
    if book.status != EntityStatus.ACTIVE.value or book.archived_at is not None:
        raise ConflictError(
            "Copies can be added only to an active catalogue book.",
            code="BOOK_NOT_ACTIVE",
        )
    code = data.copy_code.strip()
    if await repository.get_copy_by_code(session, school_id, code):
        raise ConflictError(
            "A copy with this barcode already exists.",
            code="LIBRARY_COPY_CODE_TAKEN",
            details={"copy_code": code},
        )
    copy = LibraryCopy(
        school_id=school_id,
        organization_id=ctx.organization_id,
        book_id=book.id,
        copy_code=code,
        acquired_on=data.acquired_on,
        notes=data.notes,
        created_by_id=ctx.user_id,
        updated_by_id=ctx.user_id,
    )
    session.add(copy)
    await session.flush()
    await audit(
        session,
        ctx,
        action="LIBRARY_COPY_CREATED",
        entity_type="library_copy",
        entity_id=copy.id,
        summary=f"Library copy {copy.copy_code} added",
        after=snapshot(copy, _COPY_FIELDS),
    )
    return CopyRead.model_validate(copy).model_copy(update={"book_title": book.title})


async def update_copy(
    session: AsyncSession, ctx: RequestContext, copy: LibraryCopy, data: CopyUpdate
) -> LibraryCopy:
    if copy.version != data.version:
        raise StaleResourceError()
    if copy.archived_at is not None:
        raise ConflictError("This copy is archived and cannot be modified.", code="COPY_ARCHIVED")
    payload = data.model_dump(exclude_unset=True, exclude={"version"})
    if await repository.find_active_loan_for_copy(session, copy.school_id, copy.id):
        raise ConflictError(
            "This copy is currently on loan and cannot change status.",
            code="LIBRARY_COPY_ON_LOAN",
        )
    if payload.get("status") is not None:
        payload["status"] = payload["status"].value
    before = snapshot(copy, _COPY_FIELDS)
    for field, value in payload.items():
        setattr(copy, field, value)
    copy.updated_by_id = ctx.user_id
    await session.flush()
    await audit(
        session,
        ctx,
        action="LIBRARY_COPY_UPDATED",
        entity_type="library_copy",
        entity_id=copy.id,
        summary=f"Library copy {copy.copy_code} updated",
        before=before,
        after=snapshot(copy, _COPY_FIELDS),
    )
    return copy


# ---------------------------------------------------------------------------
# Policies
# ---------------------------------------------------------------------------
async def list_policies(
    session: AsyncSession, ctx: RequestContext, params: CursorParams
) -> CursorPage[PolicyRead]:
    school_id = require_school(ctx)
    page = await repository.list_policies(session, school_id, params)
    return CursorPage[PolicyRead](
        items=[PolicyRead.model_validate(p) for p in page.items],
        next_cursor=page.next_cursor,
        has_more=page.has_more,
    )


async def get_policy(session: AsyncSession, ctx: RequestContext, policy_id: str) -> PolicyRead:
    school_id = require_school(ctx)
    policy = await repository.get_policy(session, school_id, policy_id)
    if policy is None:
        raise NotFoundError("The library policy was not found.", code="LIBRARY_POLICY_NOT_FOUND")
    return PolicyRead.model_validate(policy)


async def get_policy_model(
    session: AsyncSession, ctx: RequestContext, policy_id: str
) -> LibraryPolicy:
    school_id = require_school(ctx)
    policy = await repository.get_policy(session, school_id, policy_id)
    if policy is None:
        raise NotFoundError("The library policy was not found.", code="LIBRARY_POLICY_NOT_FOUND")
    return policy


async def create_policy(
    session: AsyncSession, ctx: RequestContext, data: PolicyCreate
) -> PolicyRead:
    school_id = require_school(ctx)
    if data.effective_to is not None and data.effective_to < data.effective_from:
        raise InvalidRequestError(
            "The policy end date cannot be before its start date.",
            code="INVALID_DATE_RANGE",
        )
    await advisory_lock(session, f"library-policy:{school_id}")
    overlap = await repository.find_overlapping_policy(
        session, school_id, data.effective_from, data.effective_to
    )
    if overlap is not None:
        raise ConflictError(
            "The policy dates overlap an existing library policy.",
            code="LIBRARY_POLICY_OVERLAP",
        )
    policy = LibraryPolicy(
        school_id=school_id,
        organization_id=ctx.organization_id,
        effective_from=data.effective_from,
        effective_to=data.effective_to,
        max_active_loans=data.max_active_loans,
        loan_duration_days=data.loan_duration_days,
        max_renewals=data.max_renewals,
        renewal_duration_days=data.renewal_duration_days,
        allow_reservations=data.allow_reservations,
        notes=data.notes,
        created_by_id=ctx.user_id,
        updated_by_id=ctx.user_id,
    )
    session.add(policy)
    await session.flush()
    await audit(
        session,
        ctx,
        action="LIBRARY_POLICY_CREATED",
        entity_type="library_policy",
        entity_id=policy.id,
        summary="Library lending policy created",
        after=snapshot(policy, _POLICY_FIELDS),
    )
    return PolicyRead.model_validate(policy)


async def update_policy(
    session: AsyncSession, ctx: RequestContext, policy: LibraryPolicy, data: PolicyUpdate
) -> LibraryPolicy:
    if policy.version != data.version:
        raise StaleResourceError()
    payload = data.model_dump(exclude_unset=True, exclude={"version"})
    new_end = payload.get("effective_to", policy.effective_to)
    if new_end is not None and new_end < policy.effective_from:
        raise InvalidRequestError(
            "The policy end date cannot be before its start date.",
            code="INVALID_DATE_RANGE",
        )
    await advisory_lock(session, f"library-policy:{policy.school_id}")
    overlap = await repository.find_overlapping_policy(
        session,
        policy.school_id,
        policy.effective_from,
        new_end,
        exclude_id=policy.id,
    )
    if overlap is not None:
        raise ConflictError(
            "The policy dates overlap an existing library policy.",
            code="LIBRARY_POLICY_OVERLAP",
        )
    before = snapshot(policy, _POLICY_FIELDS)
    for field, value in payload.items():
        setattr(policy, field, value)
    policy.updated_by_id = ctx.user_id
    await session.flush()
    await audit(
        session,
        ctx,
        action="LIBRARY_POLICY_UPDATED",
        entity_type="library_policy",
        entity_id=policy.id,
        summary="Library lending policy updated",
        before=before,
        after=snapshot(policy, _POLICY_FIELDS),
    )
    return policy


# ---------------------------------------------------------------------------
# Loans (circulation)
# ---------------------------------------------------------------------------
async def _present_loan(session: AsyncSession, loan: LibraryLoan) -> LoanRead:
    maps = await _copy_and_book_maps(session, loan.school_id, {loan.copy_id})
    copy, book = maps.get(loan.copy_id, (None, None))
    student_ids = {loan.borrower_student_id} if loan.borrower_student_id else set()
    employee_ids = {loan.borrower_employee_id} if loan.borrower_employee_id else set()
    names = await _borrower_names(session, loan.school_id, student_ids, employee_ids)
    borrower_id = loan.borrower_student_id or loan.borrower_employee_id
    return LoanRead.model_validate(loan).model_copy(
        update={
            "copy_code": copy.copy_code if copy else None,
            "book_id": book.id if book else None,
            "book_title": book.title if book else None,
            "borrower_name": names.get(borrower_id or ""),
        }
    )


async def list_loans(
    session: AsyncSession,
    ctx: RequestContext,
    params: CursorParams,
    *,
    copy_id: str | None = None,
    borrower_type: BorrowerType | None = None,
    borrower_id: str | None = None,
    status: str | None = None,
    include_history: bool = False,
    overdue_only: bool = False,
) -> CursorPage[LoanRead]:
    school_id = require_school(ctx)
    today = await school_local_today(session, school_id) if overdue_only else None
    page = await repository.list_loans(
        session,
        school_id,
        params,
        copy_id=copy_id,
        borrower_type=borrower_type.value if borrower_type else None,
        borrower_id=borrower_id,
        status=status,
        include_history=include_history,
        overdue_on=today,
    )
    maps = await _copy_and_book_maps(session, school_id, {loan.copy_id for loan in page.items})
    student_ids = {loan.borrower_student_id for loan in page.items if loan.borrower_student_id}
    employee_ids = {loan.borrower_employee_id for loan in page.items if loan.borrower_employee_id}
    names = await _borrower_names(session, school_id, student_ids, employee_ids)
    items = []
    for loan in page.items:
        copy, book = maps.get(loan.copy_id, (None, None))
        borrower_id = loan.borrower_student_id or loan.borrower_employee_id
        items.append(
            LoanRead.model_validate(loan).model_copy(
                update={
                    "copy_code": copy.copy_code if copy else None,
                    "book_id": book.id if book else None,
                    "book_title": book.title if book else None,
                    "borrower_name": names.get(borrower_id or ""),
                }
            )
        )
    return CursorPage[LoanRead](items=items, next_cursor=page.next_cursor, has_more=page.has_more)


async def get_loan(session: AsyncSession, ctx: RequestContext, loan_id: str) -> LoanRead:
    return await _present_loan(session, await get_loan_model(session, ctx, loan_id))


async def get_loan_model(session: AsyncSession, ctx: RequestContext, loan_id: str) -> LibraryLoan:
    school_id = require_school(ctx)
    loan = await repository.get_loan(session, school_id, loan_id)
    if loan is None:
        raise NotFoundError("The library loan was not found.", code="LIBRARY_LOAN_NOT_FOUND")
    return loan


async def issue_loan(session: AsyncSession, ctx: RequestContext, data: LoanCreate) -> LoanRead:
    school_id = require_school(ctx)
    copy = await _get_copy_or_404(session, school_id, data.copy_id)
    await advisory_lock(session, f"library-copy:{school_id}:{copy.id}")
    await advisory_lock(session, f"library-borrower:{school_id}:{data.borrower_type.value}:{data.borrower_id}")
    fresh_copy = await _get_copy_or_404(session, school_id, data.copy_id)
    if fresh_copy.archived_at is not None:
        raise ConflictError("This copy is archived.", code="COPY_ARCHIVED")
    if await repository.find_active_loan_for_copy(session, school_id, copy.id):
        raise ConflictError(
            "This copy is already on loan.", code="LIBRARY_COPY_ALREADY_ISSUED"
        )
    if fresh_copy.status != CopyStatus.AVAILABLE.value:
        raise ConflictError(
            "This copy is not available for issue.",
            code="LIBRARY_COPY_NOT_AVAILABLE",
            details={"status": fresh_copy.status},
        )
    book = await repository.get_book(session, school_id, copy.book_id)
    if book is None or book.status != EntityStatus.ACTIVE.value:
        raise ConflictError("The book is not active.", code="BOOK_NOT_ACTIVE")
    student_id, employee_id = await _resolve_borrower(
        session, school_id, data.borrower_type, data.borrower_id
    )
    today = await school_local_today(session, school_id)
    policy = await _require_policy(session, school_id, today)
    active = await repository.count_active_loans_for_borrower(
        session, school_id, student_id=student_id, employee_id=employee_id
    )
    if active >= policy.max_active_loans:
        raise ConflictError(
            "The borrower has reached the maximum number of active loans.",
            code="LIBRARY_LOAN_LIMIT_REACHED",
            details={"max_active_loans": policy.max_active_loans},
        )
    loan = LibraryLoan(
        school_id=school_id,
        organization_id=ctx.organization_id,
        copy_id=copy.id,
        borrower_type=data.borrower_type.value,
        borrower_student_id=student_id,
        borrower_employee_id=employee_id,
        issued_on=today,
        due_on=today + timedelta(days=policy.loan_duration_days),
        status=LoanStatus.ACTIVE.value,
        renewal_count=0,
        created_by_id=ctx.user_id,
        updated_by_id=ctx.user_id,
    )
    session.add(loan)
    fresh_copy.status = CopyStatus.UNAVAILABLE.value
    fresh_copy.updated_by_id = ctx.user_id
    # Fulfil a matching pending reservation, if one exists.
    reservation = await repository.find_pending_reservation(
        session, school_id, book.id, student_id=student_id, employee_id=employee_id
    )
    if reservation is not None:
        reservation.status = ReservationStatus.FULFILLED.value
        reservation.updated_by_id = ctx.user_id
    await session.flush()
    await audit(
        session,
        ctx,
        action="LIBRARY_LOAN_CREATED",
        entity_type="library_loan",
        entity_id=loan.id,
        summary=f"Copy {fresh_copy.copy_code} issued",
        after=snapshot(loan, _LOAN_FIELDS),
    )
    if reservation is not None:
        await audit(
            session,
            ctx,
            action="LIBRARY_RESERVATION_FULFILLED",
            entity_type="library_reservation",
            entity_id=reservation.id,
            summary="Reservation fulfilled by loan",
            before={**snapshot(reservation, _RESERVATION_FIELDS), "status": "PENDING"},
            after=snapshot(reservation, _RESERVATION_FIELDS),
        )
    return await _present_loan(session, loan)


async def return_loan(
    session: AsyncSession, ctx: RequestContext, loan: LibraryLoan, data: LoanReturn
) -> LoanRead:
    if loan.version != data.version:
        raise StaleResourceError()
    if loan.status != LoanStatus.ACTIVE.value:
        raise ConflictError(
            "This loan is already returned.", code="LIBRARY_LOAN_ALREADY_RETURNED"
        )
    today = await school_local_today(session, loan.school_id)
    returned_on = data.returned_on or today
    if returned_on < loan.issued_on:
        raise InvalidRequestError(
            "The return date cannot be before the issue date.", code="INVALID_DATE_RANGE"
        )
    before = snapshot(loan, _LOAN_FIELDS)
    loan.returned_on = returned_on
    loan.status = LoanStatus.RETURNED.value
    if data.notes is not None:
        loan.notes = data.notes
    loan.updated_by_id = ctx.user_id
    copy = await repository.get_copy(session, loan.school_id, loan.copy_id)
    if copy is not None and copy.status == CopyStatus.UNAVAILABLE.value:
        copy.status = CopyStatus.AVAILABLE.value
        copy.updated_by_id = ctx.user_id
        await audit(
            session,
            ctx,
            action="LIBRARY_COPY_UPDATED",
            entity_type="library_copy",
            entity_id=copy.id,
            summary=f"Library copy {copy.copy_code} returned to shelf",
            before={**snapshot(copy, _COPY_FIELDS), "status": "UNAVAILABLE"},
            after=snapshot(copy, _COPY_FIELDS),
        )
    await session.flush()
    await audit(
        session,
        ctx,
        action="LIBRARY_LOAN_RETURNED",
        entity_type="library_loan",
        entity_id=loan.id,
        summary="Library copy returned",
        before=before,
        after=snapshot(loan, _LOAN_FIELDS),
    )
    return await _present_loan(session, loan)


async def renew_loan(
    session: AsyncSession, ctx: RequestContext, loan: LibraryLoan, data: LoanRenew
) -> LoanRead:
    if loan.version != data.version:
        raise StaleResourceError()
    if loan.status != LoanStatus.ACTIVE.value:
        raise ConflictError(
            "Only active loans can be renewed.", code="LIBRARY_LOAN_NOT_ACTIVE"
        )
    today = await school_local_today(session, loan.school_id)
    if today > loan.due_on:
        raise ConflictError(
            "Overdue loans cannot be renewed.", code="LIBRARY_LOAN_OVERDUE"
        )
    policy = await _require_policy(session, loan.school_id, today)
    if loan.renewal_count >= policy.max_renewals:
        raise ConflictError(
            "The maximum number of renewals has been reached.",
            code="LIBRARY_RENEWAL_LIMIT_REACHED",
            details={"max_renewals": policy.max_renewals},
        )
    before = snapshot(loan, _LOAN_FIELDS)
    loan.renewal_count += 1
    loan.due_on = loan.due_on + timedelta(days=policy.renewal_duration_days)
    loan.updated_by_id = ctx.user_id
    await session.flush()
    await audit(
        session,
        ctx,
        action="LIBRARY_LOAN_RENEWED",
        entity_type="library_loan",
        entity_id=loan.id,
        summary="Library loan renewed",
        before=before,
        after=snapshot(loan, _LOAN_FIELDS),
    )
    return await _present_loan(session, loan)


# ---------------------------------------------------------------------------
# Reservations
# ---------------------------------------------------------------------------
async def _present_reservation(
    session: AsyncSession, reservation: LibraryReservation
) -> ReservationRead:
    book = await repository.get_book(session, reservation.school_id, reservation.book_id)
    student_ids = (
        {reservation.borrower_student_id} if reservation.borrower_student_id else set()
    )
    employee_ids = (
        {reservation.borrower_employee_id} if reservation.borrower_employee_id else set()
    )
    names = await _borrower_names(session, reservation.school_id, student_ids, employee_ids)
    borrower_id = reservation.borrower_student_id or reservation.borrower_employee_id
    return ReservationRead.model_validate(reservation).model_copy(
        update={
            "book_title": book.title if book else None,
            "borrower_name": names.get(borrower_id or ""),
        }
    )


async def list_reservations(
    session: AsyncSession,
    ctx: RequestContext,
    params: CursorParams,
    *,
    book_id: str | None = None,
    status: str | None = None,
) -> CursorPage[ReservationRead]:
    school_id = require_school(ctx)
    page = await repository.list_reservations(
        session, school_id, params, book_id=book_id, status=status
    )
    book_ids = {r.book_id for r in page.items}
    book_map: dict[str, LibraryBook] = {}
    if book_ids:
        books = (
            await session.scalars(
                select(LibraryBook).where(
                    LibraryBook.school_id == school_id, LibraryBook.id.in_(book_ids)
                )
            )
        ).all()
        book_map = {b.id: b for b in books}
    student_ids = {r.borrower_student_id for r in page.items if r.borrower_student_id}
    employee_ids = {r.borrower_employee_id for r in page.items if r.borrower_employee_id}
    names = await _borrower_names(session, school_id, student_ids, employee_ids)
    items = []
    for r in page.items:
        borrower_id = r.borrower_student_id or r.borrower_employee_id
        items.append(
            ReservationRead.model_validate(r).model_copy(
                update={
                    "book_title": book_map[r.book_id].title if r.book_id in book_map else None,
                    "borrower_name": names.get(borrower_id or ""),
                }
            )
        )
    return CursorPage[ReservationRead](
        items=items, next_cursor=page.next_cursor, has_more=page.has_more
    )


async def get_reservation(
    session: AsyncSession, ctx: RequestContext, reservation_id: str
) -> ReservationRead:
    return await _present_reservation(
        session, await get_reservation_model(session, ctx, reservation_id)
    )


async def get_reservation_model(
    session: AsyncSession, ctx: RequestContext, reservation_id: str
) -> LibraryReservation:
    school_id = require_school(ctx)
    reservation = await repository.get_reservation(session, school_id, reservation_id)
    if reservation is None:
        raise NotFoundError(
            "The library reservation was not found.", code="LIBRARY_RESERVATION_NOT_FOUND"
        )
    return reservation


async def create_reservation(
    session: AsyncSession, ctx: RequestContext, data: ReservationCreate
) -> ReservationRead:
    school_id = require_school(ctx)
    book = await _get_book_or_404(session, school_id, data.book_id)
    if book.status != EntityStatus.ACTIVE.value or book.archived_at is not None:
        raise ConflictError("The book is not active.", code="BOOK_NOT_ACTIVE")
    student_id, employee_id = await _resolve_borrower(
        session, school_id, data.borrower_type, data.borrower_id
    )
    today = await school_local_today(session, school_id)
    policy = await _require_policy(session, school_id, today)
    if not policy.allow_reservations:
        raise ConflictError(
            "Reservations are not allowed by the current library policy.",
            code="LIBRARY_RESERVATIONS_DISABLED",
        )
    await advisory_lock(session, f"library-reservation:{school_id}:{book.id}")
    if await repository.find_pending_reservation(
        session, school_id, book.id, student_id=student_id, employee_id=employee_id
    ):
        raise ConflictError(
            "This borrower already has a pending reservation for this book.",
            code="LIBRARY_RESERVATION_DUPLICATE",
        )
    if await repository.count_available_copies(session, school_id, book.id) > 0:
        raise ConflictError(
            "A copy of this book is available; issue it instead of reserving.",
            code="LIBRARY_COPY_AVAILABLE",
        )
    reservation = LibraryReservation(
        school_id=school_id,
        organization_id=ctx.organization_id,
        book_id=book.id,
        borrower_type=data.borrower_type.value,
        borrower_student_id=student_id,
        borrower_employee_id=employee_id,
        reserved_on=today,
        notes=data.notes,
        created_by_id=ctx.user_id,
        updated_by_id=ctx.user_id,
    )
    session.add(reservation)
    await session.flush()
    await audit(
        session,
        ctx,
        action="LIBRARY_RESERVATION_CREATED",
        entity_type="library_reservation",
        entity_id=reservation.id,
        summary="Library reservation created",
        after=snapshot(reservation, _RESERVATION_FIELDS),
    )
    return await _present_reservation(session, reservation)


async def cancel_reservation(
    session: AsyncSession,
    ctx: RequestContext,
    reservation: LibraryReservation,
    data: ReservationCancel,
) -> ReservationRead:
    if reservation.version != data.version:
        raise StaleResourceError()
    if reservation.status != ReservationStatus.PENDING.value:
        raise ConflictError(
            "Only pending reservations can be cancelled.",
            code="LIBRARY_RESERVATION_NOT_PENDING",
        )
    before = snapshot(reservation, _RESERVATION_FIELDS)
    reservation.status = ReservationStatus.CANCELLED.value
    reservation.updated_by_id = ctx.user_id
    await session.flush()
    await audit(
        session,
        ctx,
        action="LIBRARY_RESERVATION_CANCELLED",
        entity_type="library_reservation",
        entity_id=reservation.id,
        summary="Library reservation cancelled",
        before=before,
        after=snapshot(reservation, _RESERVATION_FIELDS),
    )
    return await _present_reservation(session, reservation)
