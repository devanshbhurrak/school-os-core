"""HR permission codes.

HR access is deliberately separated from general teacher access. In
particular, employee documents and sensitive employee fields use their own
permissions so an ordinary teacher with directory visibility cannot read
identity or employment documents.
"""
from __future__ import annotations

from app.core.permissions import Action, registry

# Employees
P_EMPLOYEE_LIST = registry.register("hr", "employee", Action.LIST, "List employees")
P_EMPLOYEE_READ = registry.register("hr", "employee", Action.READ, "View an employee")
P_EMPLOYEE_CREATE = registry.register("hr", "employee", Action.CREATE, "Create an employee")
P_EMPLOYEE_UPDATE = registry.register("hr", "employee", Action.UPDATE, "Update an employee")
P_EMPLOYEE_ARCHIVE = registry.register("hr", "employee", Action.ARCHIVE, "Archive an employee")
P_EMPLOYEE_SENSITIVE_READ = registry.register(
    "hr", "employee", "sensitive_read", "View sensitive employee information"
)

# Effective-dated employment assignments
P_ASSIGNMENT_LIST = registry.register(
    "hr", "employee_assignment", Action.LIST, "List employee assignments"
)
P_ASSIGNMENT_READ = registry.register(
    "hr", "employee_assignment", Action.READ, "View an employee assignment"
)
P_ASSIGNMENT_CREATE = registry.register(
    "hr", "employee_assignment", Action.CREATE, "Create an employee assignment"
)
P_ASSIGNMENT_UPDATE = registry.register(
    "hr", "employee_assignment", Action.UPDATE, "Update or end an employee assignment"
)

# Departments
P_DEPARTMENT_LIST = registry.register("hr", "department", Action.LIST, "List departments")
P_DEPARTMENT_READ = registry.register("hr", "department", Action.READ, "View a department")
P_DEPARTMENT_CREATE = registry.register("hr", "department", Action.CREATE, "Create a department")
P_DEPARTMENT_UPDATE = registry.register("hr", "department", Action.UPDATE, "Update a department")
P_DEPARTMENT_ARCHIVE = registry.register(
    "hr", "department", Action.ARCHIVE, "Archive a department"
)

# Designations
P_DESIGNATION_LIST = registry.register("hr", "designation", Action.LIST, "List designations")
P_DESIGNATION_READ = registry.register("hr", "designation", Action.READ, "View a designation")
P_DESIGNATION_CREATE = registry.register(
    "hr", "designation", Action.CREATE, "Create a designation"
)
P_DESIGNATION_UPDATE = registry.register(
    "hr", "designation", Action.UPDATE, "Update a designation"
)
P_DESIGNATION_ARCHIVE = registry.register(
    "hr", "designation", Action.ARCHIVE, "Archive a designation"
)

# Staff attendance
P_STAFF_ATTENDANCE_LIST = registry.register(
    "hr", "staff_attendance", Action.LIST, "List staff attendance"
)
P_STAFF_ATTENDANCE_READ = registry.register(
    "hr", "staff_attendance", Action.READ, "View a staff attendance record"
)
P_STAFF_ATTENDANCE_CREATE = registry.register(
    "hr", "staff_attendance", Action.CREATE, "Record staff attendance"
)
P_STAFF_ATTENDANCE_UPDATE = registry.register(
    "hr", "staff_attendance", Action.UPDATE, "Update a staff attendance record"
)
P_STAFF_ATTENDANCE_CORRECTION_CREATE = registry.register(
    "hr", "staff_attendance", "correction_create", "Request a staff attendance correction"
)
P_STAFF_ATTENDANCE_CORRECTION_REVIEW = registry.register(
    "hr", "staff_attendance", "correction_review", "Approve or reject staff attendance corrections"
)

# Leave types and policies
P_LEAVE_TYPE_LIST = registry.register("hr", "leave_type", Action.LIST, "List leave types")
P_LEAVE_TYPE_READ = registry.register("hr", "leave_type", Action.READ, "View a leave type")
P_LEAVE_TYPE_CREATE = registry.register("hr", "leave_type", Action.CREATE, "Create a leave type")
P_LEAVE_TYPE_UPDATE = registry.register("hr", "leave_type", Action.UPDATE, "Update a leave type")
P_LEAVE_TYPE_ARCHIVE = registry.register(
    "hr", "leave_type", Action.ARCHIVE, "Archive a leave type"
)
P_LEAVE_POLICY_LIST = registry.register(
    "hr", "leave_policy", Action.LIST, "List leave policies"
)
P_LEAVE_POLICY_READ = registry.register(
    "hr", "leave_policy", Action.READ, "View a leave policy"
)
P_LEAVE_POLICY_CREATE = registry.register(
    "hr", "leave_policy", Action.CREATE, "Create a leave policy"
)
P_LEAVE_POLICY_UPDATE = registry.register(
    "hr", "leave_policy", Action.UPDATE, "Update or end a leave policy"
)

# Leave applications and balances
P_LEAVE_APPLICATION_LIST = registry.register(
    "hr", "leave_application", Action.LIST, "List leave applications"
)
P_LEAVE_APPLICATION_READ = registry.register(
    "hr", "leave_application", Action.READ, "View a leave application"
)
P_LEAVE_APPLICATION_CREATE = registry.register(
    "hr", "leave_application", Action.CREATE, "Apply for leave"
)
P_LEAVE_APPLICATION_UPDATE = registry.register(
    "hr", "leave_application", Action.UPDATE, "Update a pending leave application"
)
P_LEAVE_APPLICATION_CANCEL = registry.register(
    "hr", "leave_application", "cancel", "Cancel or withdraw a leave application"
)
P_LEAVE_APPLICATION_APPROVE = registry.register(
    "hr", "leave_application", "approve", "Approve a leave application"
)
P_LEAVE_APPLICATION_REJECT = registry.register(
    "hr", "leave_application", "reject", "Reject a leave application"
)
P_LEAVE_BALANCE_READ = registry.register(
    "hr", "leave_balance", Action.READ, "View leave balances"
)

# Employee documents (sensitive; separate from ordinary directory access)
P_EMPLOYEE_DOCUMENT_LIST = registry.register(
    "hr", "employee_document", Action.LIST, "List employee documents"
)
P_EMPLOYEE_DOCUMENT_READ = registry.register(
    "hr", "employee_document", Action.READ, "Download an employee document"
)
P_EMPLOYEE_DOCUMENT_CREATE = registry.register(
    "hr", "employee_document", Action.CREATE, "Upload an employee document"
)
P_EMPLOYEE_DOCUMENT_DELETE = registry.register(
    "hr", "employee_document", Action.DELETE, "Delete an employee document"
)
