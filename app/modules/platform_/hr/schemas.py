"""Platform HR oversight response schemas (aggregated counts only)."""
from __future__ import annotations

from pydantic import BaseModel


class SchoolHrSummary(BaseModel):
    school_id: str
    employees_total: int
    employees_by_status: dict[str, int]
    employees_by_type: dict[str, int]
    departments_active: int
    designations_active: int
    staff_attendance_total: int
    staff_attendance_by_status: dict[str, int]
    leave_applications_total: int
    leave_applications_by_status: dict[str, int]
