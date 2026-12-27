"""Aggregate HR router."""
from __future__ import annotations

from fastapi import APIRouter

from app.modules.hr.attendance.router import router as staff_attendance_router
from app.modules.hr.employees.router import router as employees_router
from app.modules.hr.leave.router import router as leave_router

router = APIRouter()
router.include_router(employees_router)
router.include_router(staff_attendance_router)
router.include_router(leave_router)
