# Phase 6 — HR Management

## Scope and ownership

| Concept | Table(s) | Notes |
|---|---|---|
| Departments | `departments` | School-scoped catalog; archive only (`status = ARCHIVED`), no hard delete |
| Designations | `designations` | School-scoped job titles; archive only |
| Employees | `employees` | One per `persons` row per school; links to existing Person, never creates a User/login |
| Effective-dated assignments | `employee_assignments` | Department, designation and reporting manager history; current values derived from active rows |
| Staff attendance | `staff_attendance_records` | Separate from student attendance; uses the school calendar resolver |
| Attendance corrections | `staff_attendance_corrections` | Request/review workflow; one pending request per record; self-review blocked |
| Leave types | `leave_types` | Configure `requires_approval` and `allow_half_day` |
| Leave policies | `leave_policies` | Effective-dated annual entitlement per leave type; no overlapping periods |
| Leave applications | `leave_applications` | Working-day calculation, overlap prevention, balances, approve/reject/cancel/withdraw |
| Employee documents | `documents` rows (`entity_type = EMPLOYEE`, `document_type = CONTRACT` etc.) | Reuses the private documents module and signed-URL flow |

All new tables carry `school_id` and `organization_id`, are registered in
`app/db/rls.py` (`SCHOOL_SCOPED_TABLES`) and have RLS policies bound to
`app_user`. Migration `0036_hr_management.py` creates tables, constraints,
indexes, RLS policies, HR audit actions and document entity/type constraints.

### Explicitly out of scope

* **Payroll and compensation** — deferred. Roadmap Phase 24 requires compliance
  and accounting review, and the PRD splits payroll into a separate workflow.
  No salary fields, pay runs, payslips, statutory deductions or financial
  calculations exist in this phase.
* **Performance records** — deferred; no approved detailed PRD workflow exists
  in this phase.

## Employees and effective-dated employment

* `employees` references `persons` (organization-scoped person table) and is
  scoped to a school. A person can have at most one employee row per school.
* Employees are not users and users are not employees. Creating an employee
  never creates a login or membership. Employee `status`
  (`ACTIVE`, `ON_LEAVE`, `SUSPENDED`, `RESIGNED`, `TERMINATED`, `RETIRED`,
  `INACTIVE`) is independent of user account and membership status.
* Department, designation and reporting manager are **not** stored on the
  employee row. They live on `employee_assignments` rows with
  `start_date` / `end_date` and `ACTIVE` / `ENDED` status. Current values are
  resolved from the active assignment effective today (school timezone).
* All referenced rows (person, department, designation, manager) must belong to
  the same school/organization. Cross-school IDs return `404`.
* **Overlap prevention:** per-employee transaction advisory lock + service
  overlap query + partial unique index `uq_employee_assignments_one_open_active`
  enforce one active open-ended assignment per employee. Overlap returns
  `409 EMPLOYEE_ASSIGNMENT_OVERLAP`. Ended assignments cannot be reopened;
  history rows are never rewritten or deleted. End an active assignment, then
  create the next one with a new effective start date.
* Creating an employee can optionally create the first assignment
  (`assignment_start_date`, defaulting to `employment_start_date`).
* **Archive:** `POST /employees/{id}/archive` sets `archived_at` and
  `status = ARCHIVED` (soft archive, no hard delete). Archived employees remain
  readable with their history/documents, are hidden from the default list
  (`include_archived=true` shows them), and block new assignments, edits,
  staff attendance and leave applications. Departments and designations use the
  same archive-only pattern and archived catalog rows cannot be used for new
  assignments.
* Updates use optimistic concurrency (`version`) and return `409 STALE_RESOURCE`
  on mismatch.

## Staff attendance

* `staff_attendance_records` is separate from student attendance tables and
  routes.
* Every record stores `academic_year_id`, derived from `attendance_date` using
  the school's academic years. Dates outside a configured academic year are
  rejected.
* Calendar validation reuses the existing calendar resolver: weekends,
  `PUBLIC_HOLIDAY` / other non-working exceptions and dates without a calendar
  are rejected with `409 STAFF_ATTENDANCE_NON_WORKING_DAY`. Admission writes
  use the calendar school lock so calendar changes and attendance writes do not
  race.
* Unique `(school_id, employee_id, attendance_date)` prevents duplicates
  (`409 STAFF_ATTENDANCE_ALREADY_EXISTS`). `check_out_at` must not be earlier
  than `check_in_at`.
* **Corrections:** `POST /staff-attendance/{id}/corrections` records a pending
  request without changing the original record. Only one `PENDING` correction
  per record is allowed (`STAFF_ATTENDANCE_CORRECTION_PENDING`). Approval
  updates the attendance record transactionally and records the reviewer;
  rejection leaves the record unchanged. The requester cannot approve or reject
  their own request (`403 STAFF_ATTENDANCE_SELF_REVIEW_FORBIDDEN`). Historical
  records are not silently rewritten.

## Leave management

* **Types** configure `requires_approval` and `allow_half_day`; archived types
  cannot be used for new applications.
* **Policies** are effective-dated per leave type (`effective_from`,
  `effective_to`, `annual_entitlement_days`, `max_carry_forward_days`). Policy
  periods for the same leave type cannot overlap
  (`LEAVE_POLICY_OVERLAP`). An application requires a policy effective on its
  start date (`LEAVE_POLICY_NOT_FOUND`).
* **Applications**:
  * `start_date <= end_date`; a half-day request must be a single day
    (`LEAVE_INVALID_DATES`).
  * The range must fall within one academic year; the year is derived from the
    range and stored on the application (`LEAVE_CROSSES_ACADEMIC_YEAR`,
    `HR_DATE_OUTSIDE_ACADEMIC_YEAR`).
  * `total_days` is computed from the calendar resolver working days in the
    range; holidays and weekends are excluded; a half-day on a working day
    counts as `0.5`. A range with zero working days is rejected
    (`LEAVE_NO_WORKING_DAYS`).
  * Overlapping `PENDING` or `APPROVED` applications for the same employee are
    rejected (`LEAVE_OVERLAP`) using a per-employee advisory lock plus service
    check.
  * Balance = policy annual entitlement minus approved and pending days for the
    same leave type and academic year. Over-application returns
    `LEAVE_BALANCE_EXCEEDED`. Balances are read via
    `GET /leave-balances?employee_id=...` (defaults to the academic year
    covering today, or pass `academic_year_id`).
  * Pending applications can be edited (`PATCH`), which recalculates days and
    revalidates overlap/balance. Pending can be withdrawn or rejected; approved
    can be cancelled (restoring balance); cancelled/rejected/withdrawn are
    terminal.
  * A reviewer cannot approve or reject an application they submitted
    (`403 LEAVE_SELF_APPROVAL_FORBIDDEN`).

## Sensitive data and field-level authorization

* Sensitive employee fields are `emergency_contact_name`,
  `emergency_contact_phone`, `emergency_contact_relationship` and `notes`.
  List responses always return them as `null` with
  `sensitive_included = false`.
* Detail (`GET /employees/{id}`) includes sensitive fields only when the caller
  holds `hr.employee.sensitive_read`; otherwise they are `null` and
  `sensitive_included = false`. Each sensitive detail read by an authorized
  caller writes an `EMPLOYEE_SENSITIVE_ACCESSED` audit entry.
* **Employee documents** use the existing private documents module (private
  object storage, metadata in PostgreSQL, signed download URLs). In addition to
  the generic `documents.document.*` permissions, employee documents require
  dedicated HR permissions:
  * list/filter: `hr.employee_document.list`
  * download URL: `hr.employee_document.read`
  * upload: `hr.employee_document.create`
  * delete: `hr.employee_document.delete`
  Generic document lists exclude `EMPLOYEE` documents unless the caller holds
  `hr.employee_document.list`; document reads/writes are school-scoped and
  audited (`EMPLOYEE_DOCUMENT_UPLOAD_REQUESTED`, `EMPLOYEE_DOCUMENT_CONFIRMED`,
  `EMPLOYEE_DOCUMENT_DOWNLOADED`, `EMPLOYEE_DOCUMENT_DELETED`). There are no
  public blobs.
* Ordinary teachers/staff receive directory list/read and self-service leave
  permissions only. They do not receive `hr.employee.sensitive_read`,
  employee-document permissions, staff attendance, catalog or approval
  permissions. Self-service leave endpoints restrict non-reviewers to their own
  linked employee record (`LEAVE_SCOPE_FORBIDDEN`) and list queries return only
  their own applications.

## Permission matrix (role catalog defaults)

`scripts/sync_roles.py` grants:

| Role | HR permissions |
|---|---|
| `SCHOOL_ADMIN`, `ORG_ADMIN` | All tenant HR permissions (employees, assignments, departments, designations, staff attendance, leave, employee documents) |
| `PRINCIPAL` | Read/list employees, assignments, departments, designations, staff attendance and leave configuration; staff attendance correction request/review; leave application review; **no** sensitive employee fields, employee documents, or employee/catalog mutations |
| `TEACHER`, `STAFF` | Employee/department/designation/leave type/policy list and read; leave application list/read/create/update/cancel; **no** sensitive fields, employee documents, staff attendance, catalog mutations, or approvals |
| Platform admin | Only `platform.hr.read` aggregates through `/platform/hr/...`; school HR routes and employee documents explicitly return `403 PLATFORM_HR_AGGREGATE_ONLY` |

All routes require `Authentication` + `X-School-ID` tenant context and the
listed permission; repositories and RLS enforce school/organization isolation.

## Platform oversight (read-only aggregates)

* `GET /platform/hr/schools/{school_id}/summary` (requires `platform.hr.read`,
  `X-School-ID` matching the path) and `GET /platform/hr/overview` return
  aggregate counts only: employees by status/type, active departments and
  designations, staff attendance counts by status, leave application counts by
  status. No employee IDs, names, contact details, sensitive fields, leave
  reasons, documents or compensation are returned.
* The admin app exposes this as the read-only **HR** tab on the school detail
  page (`/platform/schools/{schoolId}/hr`).

## API summary (prefix `/api/v1`)

| Area | Method & path | Permission |
|---|---|---|
| Departments | `GET/POST /departments`, `GET/PATCH /departments/{id}`, `POST /departments/{id}/archive` | `hr.department.list/read/create/update/archive` |
| Designations | `GET/POST /designations`, `GET/PATCH /designations/{id}`, `POST /designations/{id}/archive` | `hr.designation.*` |
| Employees | `GET/POST /employees`, `GET/PATCH /employees/{id}`, `POST /employees/{id}/archive` | `hr.employee.list/read/create/update/archive` (+ `hr.employee.sensitive_read` for sensitive fields) |
| Assignments | `GET/POST /employee-assignments`, `GET/PATCH /employee-assignments/{id}` | `hr.employee_assignment.list/read/create/update` |
| Staff attendance | `GET/POST /staff-attendance`, `GET/PATCH /staff-attendance/{id}` | `hr.staff_attendance.list/read/create/update` |
| Corrections | `GET /staff-attendance/corrections`, `GET /staff-attendance/corrections/{id}`, `POST /staff-attendance/{id}/corrections`, `POST /staff-attendance/corrections/{id}/approve|reject` | `hr.staff_attendance.read`, `.correction_create`, `.correction_review` |
| Leave types | `GET/POST /leave-types`, `GET/PATCH /leave-types/{id}`, `POST /leave-types/{id}/archive` | `hr.leave_type.list/read/create/update/archive` |
| Leave policies | `GET/POST /leave-policies`, `GET/PATCH /leave-policies/{id}` | `hr.leave_policy.list/read/create/update` |
| Leave balances | `GET /leave-balances?employee_id=...` | `hr.leave_balance.read` (+ self-scope for non-reviewers) |
| Leave applications | `GET/POST /leave-applications`, `GET/PATCH /leave-applications/{id}`, `POST /leave-applications/{id}/approve|reject|cancel|withdraw` | `hr.leave_application.list/read/create/update/approve/reject/cancel` |
| Employee documents | `/documents/upload-url`, `/documents/{id}/confirm`, `/documents/{id}/download-url`, `/documents`, `DELETE /documents/{id}` | generic `documents.document.*` **and** `hr.employee_document.*` for `EMPLOYEE` entities |
| Platform HR | `GET /platform/hr/schools/{school_id}/summary`, `GET /platform/hr/overview` | `platform.hr.read` |

## Portal and admin UI

* Portal (`school-os-portal`) routes: `/hr/employees`,
  `/hr/employees/[employeeId]`, `/hr/departments`, `/hr/designations`,
  `/hr/staff-attendance`, `/hr/leave` (Applications, Leave types, Policies,
  Balances tabs). Actions are permission-gated and sensitive fields/documents
  are hidden when the caller lacks the dedicated HR permissions.
* Admin (`school-os-admin`) adds a read-only HR tab on the school detail page
  showing aggregated counts only.

## Migration and tests

* Migration: `0036_hr_management.py` — upgrade creates all HR tables,
  constraints, indexes, RLS policies, HR audit actions and document
  entity/type constraint values; downgrade drops HR tables and restores the
  previous document constraints. Verified on PostgreSQL: upgrade head →
  downgrade `0035_communication` → upgrade head.
* Tests in `school-os-api`:
  * `tests/unit/test_hr_domain.py` — date/time validation and role permission
    separation.
  * `tests/integration/test_hr.py` — employee/catalog lifecycle, assignment
    history/overlap, staff attendance/calendar/corrections, leave
    workflow/balance/policy validation, teacher self-service scope, employee
    documents privacy/audit.
  * `tests/security/test_hr_security.py` — cross-school/tenant isolation,
    forged school header, revoked membership, sensitive-field gating, platform
    admin aggregate-only enforcement, RLS visibility.
  * `tests/concurrency/test_hr_concurrency.py` — concurrent assignment,
    attendance, leave overlap and leave approval races.
* Portal tests: `__tests__/hr.test.tsx`. Admin tests:
  `__tests__/hr-summary.test.tsx`.
