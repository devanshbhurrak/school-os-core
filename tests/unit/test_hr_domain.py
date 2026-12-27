"""Unit tests for HR validation rules and permission separation."""
from __future__ import annotations

from datetime import UTC, date, datetime

import pytest

from app.core.errors import InvalidRequestError
from app.modules.hr.attendance.service import _validate_times
from app.modules.hr.employees.service import _validate_employment_dates
from app.modules.hr.leave.service import _validate_leave_dates
from scripts.sync_roles import ROLE_CATALOG


def _role(code: str) -> dict:
    for role in ROLE_CATALOG:
        if role["code"] == code:
            return role
    raise AssertionError(f"role {code} missing")


def test_employment_date_order_rules() -> None:
    _validate_employment_dates(date(2026, 1, 1), date(2026, 1, 1), None)
    _validate_employment_dates(date(2026, 1, 1), date(2026, 1, 1), date(2026, 12, 31))
    with pytest.raises(InvalidRequestError) as exc:
        _validate_employment_dates(date(2026, 1, 1), date(2026, 6, 1), date(2026, 5, 31))
    assert exc.value.code == "EMPLOYEE_INVALID_DATES"
    with pytest.raises(InvalidRequestError):
        _validate_employment_dates(date(2026, 6, 1), date(2026, 1, 1), date(2026, 5, 31))


def test_leave_date_rules() -> None:
    _validate_leave_dates(date(2026, 3, 2), date(2026, 3, 4), False)
    _validate_leave_dates(date(2026, 3, 2), date(2026, 3, 2), True)
    with pytest.raises(InvalidRequestError) as exc:
        _validate_leave_dates(date(2026, 3, 4), date(2026, 3, 2), False)
    assert exc.value.code == "LEAVE_INVALID_DATES"
    with pytest.raises(InvalidRequestError) as exc:
        _validate_leave_dates(date(2026, 3, 2), date(2026, 3, 3), True)
    assert exc.value.code == "LEAVE_INVALID_DATES"


def test_staff_attendance_time_order_rules() -> None:
    t1 = datetime(2026, 3, 2, 8, 30, tzinfo=UTC)
    t2 = datetime(2026, 3, 2, 16, 30, tzinfo=UTC)
    _validate_times(t1, t2, code="X")
    _validate_times(t2, t2, code="X")
    with pytest.raises(InvalidRequestError):
        _validate_times(t2, t1, code="X")


def test_teacher_and_staff_roles_do_not_receive_sensitive_hr_permissions() -> None:
    for code in ("TEACHER", "STAFF"):
        perms = set(_role(code)["permissions"])
        assert "hr.employee.list" in perms
        assert "hr.leave_application.create" in perms
        # Directory-only access: no sensitive fields, no documents, no mutations.
        assert "hr.employee.sensitive_read" not in perms
        assert "hr.employee_document.read" not in perms
        assert "hr.employee_document.create" not in perms
        assert "hr.employee.create" not in perms
        assert "hr.employee.update" not in perms
        assert "hr.employee.archive" not in perms
        assert "hr.staff_attendance.create" not in perms
        assert "hr.leave_application.approve" not in perms


def test_principal_does_not_receive_employee_documents_or_sensitive_fields() -> None:
    perms = set(_role("PRINCIPAL")["permissions"])
    assert "hr.employee.read" in perms
    assert "hr.leave_application.approve" in perms
    assert "hr.employee.sensitive_read" not in perms
    assert "hr.employee_document.read" not in perms
    assert "hr.employee.create" not in perms


def test_school_admin_and_org_admin_receive_hr_permissions() -> None:
    for code in ("SCHOOL_ADMIN", "ORG_ADMIN"):
        perms = set(_role(code)["permissions"])
        assert "hr.employee.create" in perms
        assert "hr.employee.sensitive_read" in perms
        assert "hr.employee_document.read" in perms
        assert "hr.leave_application.approve" in perms
        assert "platform.hr.read" not in perms
