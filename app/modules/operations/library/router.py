"""Library catalogue, copies, policies, circulation and reservation routes."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query, status

from app.core.authz import require
from app.core.context import RequestContext
from app.core.pagination import CursorPage, CursorParams
from app.db.session import SessionDep
from app.modules.operations.enums import BorrowerType, CopyStatus
from app.modules.operations.library import service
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
    VersionedAction,
)
from app.modules.operations.permissions import (
    P_BOOK_ARCHIVE,
    P_BOOK_CREATE,
    P_BOOK_LIST,
    P_BOOK_READ,
    P_BOOK_UPDATE,
    P_COPY_CREATE,
    P_COPY_LIST,
    P_COPY_READ,
    P_COPY_UPDATE,
    P_LOAN_CREATE,
    P_LOAN_LIST,
    P_LOAN_READ,
    P_LOAN_RENEW,
    P_LOAN_RETURN,
    P_POLICY_CREATE,
    P_POLICY_LIST,
    P_POLICY_READ,
    P_POLICY_UPDATE,
    P_RESERVATION_CANCEL,
    P_RESERVATION_CREATE,
    P_RESERVATION_LIST,
    P_RESERVATION_READ,
)

router = APIRouter(prefix="/library", tags=["operations-library"])


# --- Books ------------------------------------------------------------------
@router.get("/books", response_model=CursorPage[BookRead])
async def list_books(
    params: CursorParams = Depends(),
    search: str | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    include_archived: bool = Query(default=False),
    ctx: RequestContext = Depends(require(P_BOOK_LIST)),
    session: SessionDep = None,
):
    return await service.list_books(
        session,
        ctx,
        params,
        search=search,
        status=status_filter,
        include_archived=include_archived,
    )


@router.get("/books/{book_id}", response_model=BookRead)
async def get_book(
    book_id: str,
    ctx: RequestContext = Depends(require(P_BOOK_READ)),
    session: SessionDep = None,
):
    return await service.get_book(session, ctx, book_id)


@router.post("/books", response_model=BookRead, status_code=status.HTTP_201_CREATED)
async def create_book(
    data: BookCreate,
    ctx: RequestContext = Depends(require(P_BOOK_CREATE)),
    session: SessionDep = None,
):
    return await service.create_book(session, ctx, data)


@router.patch("/books/{book_id}", response_model=BookRead)
async def update_book(
    book_id: str,
    data: BookUpdate,
    ctx: RequestContext = Depends(require(P_BOOK_UPDATE)),
    session: SessionDep = None,
):
    book = await service.get_book_model(session, ctx, book_id)
    updated = await service.update_book(session, ctx, book, data)
    return await service.get_book(session, ctx, updated.id)


@router.post("/books/{book_id}/archive", response_model=BookRead)
async def archive_book(
    book_id: str,
    data: VersionedAction,
    ctx: RequestContext = Depends(require(P_BOOK_ARCHIVE)),
    session: SessionDep = None,
):
    book = await service.get_book_model(session, ctx, book_id)
    archived = await service.archive_book(session, ctx, book, data.version)
    return await service.get_book(session, ctx, archived.id)


# --- Copies -----------------------------------------------------------------
@router.get("/copies", response_model=CursorPage[CopyRead])
async def list_copies(
    params: CursorParams = Depends(),
    book_id: str | None = Query(default=None),
    status_filter: CopyStatus | None = Query(default=None, alias="status"),
    search: str | None = Query(default=None),
    include_archived: bool = Query(default=False),
    ctx: RequestContext = Depends(require(P_COPY_LIST)),
    session: SessionDep = None,
):
    return await service.list_copies(
        session,
        ctx,
        params,
        book_id=book_id,
        status=status_filter.value if status_filter else None,
        search=search,
        include_archived=include_archived,
    )


@router.get("/copies/{copy_id}", response_model=CopyRead)
async def get_copy(
    copy_id: str,
    ctx: RequestContext = Depends(require(P_COPY_READ)),
    session: SessionDep = None,
):
    return await service.get_copy(session, ctx, copy_id)


@router.post("/copies", response_model=CopyRead, status_code=status.HTTP_201_CREATED)
async def create_copy(
    data: CopyCreate,
    ctx: RequestContext = Depends(require(P_COPY_CREATE)),
    session: SessionDep = None,
):
    return await service.create_copy(session, ctx, data)


@router.patch("/copies/{copy_id}", response_model=CopyRead)
async def update_copy(
    copy_id: str,
    data: CopyUpdate,
    ctx: RequestContext = Depends(require(P_COPY_UPDATE)),
    session: SessionDep = None,
):
    copy = await service.get_copy_model(session, ctx, copy_id)
    updated = await service.update_copy(session, ctx, copy, data)
    return await service.get_copy(session, ctx, updated.id)


# --- Policies ---------------------------------------------------------------
@router.get("/policies", response_model=CursorPage[PolicyRead])
async def list_policies(
    params: CursorParams = Depends(),
    ctx: RequestContext = Depends(require(P_POLICY_LIST)),
    session: SessionDep = None,
):
    return await service.list_policies(session, ctx, params)


@router.get("/policies/{policy_id}", response_model=PolicyRead)
async def get_policy(
    policy_id: str,
    ctx: RequestContext = Depends(require(P_POLICY_READ)),
    session: SessionDep = None,
):
    return await service.get_policy(session, ctx, policy_id)


@router.post("/policies", response_model=PolicyRead, status_code=status.HTTP_201_CREATED)
async def create_policy(
    data: PolicyCreate,
    ctx: RequestContext = Depends(require(P_POLICY_CREATE)),
    session: SessionDep = None,
):
    return await service.create_policy(session, ctx, data)


@router.patch("/policies/{policy_id}", response_model=PolicyRead)
async def update_policy(
    policy_id: str,
    data: PolicyUpdate,
    ctx: RequestContext = Depends(require(P_POLICY_UPDATE)),
    session: SessionDep = None,
):
    policy = await service.get_policy_model(session, ctx, policy_id)
    updated = await service.update_policy(session, ctx, policy, data)
    return PolicyRead.model_validate(updated)


# --- Loans ------------------------------------------------------------------
@router.get("/loans", response_model=CursorPage[LoanRead])
async def list_loans(
    params: CursorParams = Depends(),
    copy_id: str | None = Query(default=None),
    borrower_type: BorrowerType | None = Query(default=None),
    borrower_id: str | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    include_history: bool = Query(default=False),
    overdue_only: bool = Query(default=False),
    ctx: RequestContext = Depends(require(P_LOAN_LIST)),
    session: SessionDep = None,
):
    return await service.list_loans(
        session,
        ctx,
        params,
        copy_id=copy_id,
        borrower_type=borrower_type,
        borrower_id=borrower_id,
        status=status_filter,
        include_history=include_history,
        overdue_only=overdue_only,
    )


@router.get("/loans/{loan_id}", response_model=LoanRead)
async def get_loan(
    loan_id: str,
    ctx: RequestContext = Depends(require(P_LOAN_READ)),
    session: SessionDep = None,
):
    return await service.get_loan(session, ctx, loan_id)


@router.post("/loans", response_model=LoanRead, status_code=status.HTTP_201_CREATED)
async def issue_loan(
    data: LoanCreate,
    ctx: RequestContext = Depends(require(P_LOAN_CREATE)),
    session: SessionDep = None,
):
    return await service.issue_loan(session, ctx, data)


@router.post("/loans/{loan_id}/return", response_model=LoanRead)
async def return_loan(
    loan_id: str,
    data: LoanReturn,
    ctx: RequestContext = Depends(require(P_LOAN_RETURN)),
    session: SessionDep = None,
):
    loan = await service.get_loan_model(session, ctx, loan_id)
    return await service.return_loan(session, ctx, loan, data)


@router.post("/loans/{loan_id}/renew", response_model=LoanRead)
async def renew_loan(
    loan_id: str,
    data: LoanRenew,
    ctx: RequestContext = Depends(require(P_LOAN_RENEW)),
    session: SessionDep = None,
):
    loan = await service.get_loan_model(session, ctx, loan_id)
    return await service.renew_loan(session, ctx, loan, data)


# --- Reservations -----------------------------------------------------------
@router.get("/reservations", response_model=CursorPage[ReservationRead])
async def list_reservations(
    params: CursorParams = Depends(),
    book_id: str | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    ctx: RequestContext = Depends(require(P_RESERVATION_LIST)),
    session: SessionDep = None,
):
    return await service.list_reservations(
        session, ctx, params, book_id=book_id, status=status_filter
    )


@router.get("/reservations/{reservation_id}", response_model=ReservationRead)
async def get_reservation(
    reservation_id: str,
    ctx: RequestContext = Depends(require(P_RESERVATION_READ)),
    session: SessionDep = None,
):
    return await service.get_reservation(session, ctx, reservation_id)


@router.post(
    "/reservations", response_model=ReservationRead, status_code=status.HTTP_201_CREATED
)
async def create_reservation(
    data: ReservationCreate,
    ctx: RequestContext = Depends(require(P_RESERVATION_CREATE)),
    session: SessionDep = None,
):
    return await service.create_reservation(session, ctx, data)


@router.post("/reservations/{reservation_id}/cancel", response_model=ReservationRead)
async def cancel_reservation(
    reservation_id: str,
    data: ReservationCancel,
    ctx: RequestContext = Depends(require(P_RESERVATION_CANCEL)),
    session: SessionDep = None,
):
    reservation = await service.get_reservation_model(session, ctx, reservation_id)
    return await service.cancel_reservation(session, ctx, reservation, data)
