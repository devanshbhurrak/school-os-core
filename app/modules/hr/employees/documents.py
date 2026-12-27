"""Employee document authorization helpers (reused by the documents module)."""
from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import RequestContext
from app.core.errors import ConflictError, ForbiddenError, NotFoundError
from app.core.permissions import Permission
from app.modules.hr.employees import repository
from app.modules.hr.employees.models import Employee


async def authorize_employee_entity(
    session: AsyncSession,
    ctx: RequestContext,
    employee_id: str,
    permission: Permission,
    *,
    allow_archived: bool = True,
) -> Employee:
    """Require an HR document permission and a same-school employee.

    Employee documents are sensitive. Holding a generic documents permission is
    not enough; each operation also requires the matching HR document
    permission. Archived employees remain readable so historical documents stay
    private but available to authorized HR users.
    """
    if ctx.school_id is None:
        raise ForbiddenError("No school context is set for this request.")
    if ctx.is_platform_admin:
        raise ForbiddenError(
            "Platform administrators cannot access employee documents.",
            code="PLATFORM_HR_AGGREGATE_ONLY",
        )
    if ctx.effective_scope_for(permission.code) is None:
        raise ForbiddenError(
            f"Missing permission: {permission.code}",
            code="EMPLOYEE_DOCUMENT_FORBIDDEN",
        )
    employee = await repository.get_employee(session, ctx.school_id, employee_id)
    if employee is None:
        raise NotFoundError("The employee was not found.", code="EMPLOYEE_NOT_FOUND")
    if not allow_archived and employee.archived_at is not None:
        raise ConflictError(
            "Documents cannot be added to an archived employee.",
            code="EMPLOYEE_ARCHIVED",
        )
    return employee
