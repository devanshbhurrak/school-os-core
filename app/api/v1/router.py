"""API v1 aggregate router. Each module owns its sub-router and permissions."""
from __future__ import annotations

from fastapi import APIRouter

from app.modules.academic.academic_classes.router import router as academic_classes_router
from app.modules.academic.academic_terms.router import router as academic_terms_router
from app.modules.academic.academic_years.router import router as academic_years_router
from app.modules.academic.class_subjects.router import router as class_subjects_router
from app.modules.academic.cohorts.router import router as cohorts_router
from app.modules.academic.subjects.router import router as subjects_router
from app.modules.ai.router import router as ai_router
from app.modules.announcements.router import router as announcements_router
from app.modules.attendance.router import router as attendance_router
from app.modules.auth.router import router as auth_router
from app.modules.automation.router import router as automation_router
from app.modules.bulk_import.router import router as bulk_import_router
from app.modules.calendar.router import (
    calendars_router,
    days_router,
    events_router,
    exceptions_router,
)
from app.modules.documents.router import router as documents_router
from app.modules.hr.router import router as hr_router
from app.modules.iam.memberships.router import router as memberships_router
from app.modules.iam.organizations.router import router as organizations_router
from app.modules.iam.roles.router import router as roles_router
from app.modules.iam.schools.router import router as schools_router
from app.modules.iam.users.router import router as users_router
from app.modules.intelligence.router import router as intelligence_router
from app.modules.notifications.router import router as notifications_router
from app.modules.operations.router import router as operations_router
from app.modules.parents.router import parents_router, student_parents_router
from app.modules.people.addresses.router import router as addresses_router
from app.modules.people.contacts.router import router as contacts_router
from app.modules.people.persons.router import router as persons_router
from app.modules.platform_.audit.router import router as audit_logs_router
from app.modules.platform_.communication.router import router as communication_router
from app.modules.platform_.feature_flags.router import router as feature_flags_router
from app.modules.platform_.hr.router import router as platform_hr_router
from app.modules.platform_.intelligence.router import router as platform_intelligence_router
from app.modules.platform_.operations.router import router as platform_operations_router
from app.modules.platform_.outbox.router import router as outbox_router
from app.modules.platform_.stats.router import router as platform_stats_router
from app.modules.reports.router import router as reports_router
from app.modules.search.router import router as search_router
from app.modules.students.enrollments.router import router as enrollments_router
from app.modules.students.guardians.router import guardians_router
from app.modules.students.guardians.router import students_router as guardian_students_router
from app.modules.students.router import router as students_router
from app.modules.teachers.router import router as teachers_router
from app.modules.timetables.router import router as timetables_router

api_router = APIRouter()

api_router.include_router(auth_router)
api_router.include_router(audit_logs_router)
api_router.include_router(platform_stats_router)
api_router.include_router(outbox_router)
api_router.include_router(communication_router)
api_router.include_router(platform_hr_router)
api_router.include_router(platform_operations_router)
api_router.include_router(platform_intelligence_router)
api_router.include_router(feature_flags_router)
api_router.include_router(organizations_router)
api_router.include_router(schools_router)
api_router.include_router(users_router)
api_router.include_router(memberships_router)
api_router.include_router(roles_router)
api_router.include_router(persons_router)
api_router.include_router(addresses_router)
api_router.include_router(contacts_router)
api_router.include_router(academic_years_router)
api_router.include_router(academic_terms_router)
api_router.include_router(academic_classes_router)
api_router.include_router(subjects_router)
api_router.include_router(class_subjects_router)
api_router.include_router(cohorts_router)
api_router.include_router(students_router)
api_router.include_router(enrollments_router)
api_router.include_router(guardian_students_router)
api_router.include_router(guardians_router)
api_router.include_router(announcements_router)
api_router.include_router(teachers_router)
api_router.include_router(timetables_router)
api_router.include_router(attendance_router)
api_router.include_router(calendars_router)
api_router.include_router(exceptions_router)
api_router.include_router(events_router)
api_router.include_router(days_router)
api_router.include_router(bulk_import_router)
api_router.include_router(notifications_router)
api_router.include_router(documents_router)
api_router.include_router(hr_router)
api_router.include_router(operations_router)
api_router.include_router(reports_router)
api_router.include_router(intelligence_router)
api_router.include_router(ai_router)
api_router.include_router(automation_router)
api_router.include_router(parents_router)
api_router.include_router(student_parents_router)
api_router.include_router(search_router)
