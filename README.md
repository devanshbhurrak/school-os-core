# School OS API

Multi-tenant School Management System backend. Phase 1 delivers the load-bearing
foundation: modular-monolith FastAPI service, identity + access management, and
PostgreSQL row-level security.

See the workspace root `ARCHITECTURE.md` and `implementation_plan.md` for the
design decisions and rationale. Feature notes: `docs/CALENDAR.md`,
`docs/COMMUNICATION.md`, `docs/HR.md`, `docs/Operations.md`,
`docs/Intelligence_AI_Automation.md`.

## Quick start

```bash
make install              # creates .venv and installs dependencies
cp .env.example .env      # then set a real SECRET_KEY
docker compose up -d      # PostgreSQL 16 with dev roles
make migrate              # alembic upgrade head
make sync-perms           # sync code-declared permissions -> DB
make sync-roles           # seed system roles
make bootstrap            # create a demo org/school/admin
make dev                  # uvicorn on http://localhost:8000
make worker               # outbox dispatcher (schedules, expiry, notifications)
make delivery-worker      # email/SMS delivery worker (separate process)
```

API docs at `http://localhost:8000/docs`.

## Testing

```bash
make test-unit            # no database required
docker compose up -d      # database for integration tests
make migrate              # dev schema
export TEST_DATABASE_URL=postgresql+asyncpg://school_os_app:school_os_app_dev@localhost:5432/school_os_test
make test-int             # RLS + tenant isolation + auth + IAM
```

## Layout

```
app/
├── core/          config, errors, context, security, permissions, authz, pagination
├── db/            base + mixins, session, RLS, types, repository helpers
├── modules/       iam · people · auth · academics · students · attendance · calendar · announcements · notifications · documents · hr · platform_ (audit, outbox)
├── api/v1/        router aggregation (only shared file touched per module)
alembic/           migrations, run as the BYPASSRLS migrator role
scripts/           sync-permissions · sync-roles · bootstrap · check-rls
tests/             unit (no DB) · integration (needs TEST_DATABASE_URL)
```

Adding a module touches exactly two shared files: one `include_router` line in
`app/api/v1/router.py` and one import in `alembic/env.py`.

## Academic-year lifecycle and write rules

Lifecycle: `PLANNED -> ACTIVE -> CLOSING -> ARCHIVED`. `status = ACTIVE` is the
single source of truth for the current year; the legacy `is_current` response
field is derived and protected by the database check constraint
`ck_academic_years_status_is_current`.

* **Closure blockers:** draft attendance sessions, draft timetables,
  enrollment/cohort academic-year or class mismatches, deleted cohorts,
  invalid enrollment dates, ACTIVE enrollments for non-ACTIVE students, and
  teacher-assignment/cohort year mismatches.
* **Non-blocking warnings:** active enrollments with valid year placement
  (historical records are preserved; promotion can run before closure if the
  school requires it), active terms, and unscoped pending imports.
* **During `CLOSING`:** creating or structurally changing year-scoped records
  is rejected with `ACADEMIC_YEAR_CLOSING` (terms, cohorts, enrollments,
  attendance sessions, timetables, periods, slots, teacher assignments,
  class-subject links). Existing records can still be updated, submitted,
  published, archived, transferred or completed to resolve closure work;
  enrollment roll-number edits and reactivation are blocked. Final archival
  revalidates blockers under an exclusive lock on the academic-year row.
* **Overlap:** non-deleted academic years for the same school cannot overlap
  (`ex_academic_years_no_overlap`, inclusive date-range semantics). Adjacent
  years are allowed. Writes are serialized per school with a transaction-scoped
  advisory lock, and the exclusion constraint is the database backstop.