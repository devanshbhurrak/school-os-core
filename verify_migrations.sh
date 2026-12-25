#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
DB_FRESH=school_os_verify_fresh
DB_UPG=school_os_verify_upgrade
PSQL="docker exec -i school_os_db psql -U postgres -v ON_ERROR_STOP=1 -X"

setup_db() {
  local db=$1
  $PSQL -d postgres -q -c "DROP DATABASE IF EXISTS $db WITH (FORCE);" >/dev/null
  $PSQL -d postgres -q -c "CREATE DATABASE $db;" >/dev/null
  $PSQL -d postgres -q -c "GRANT CREATE ON DATABASE $db TO school_os_migrator;" >/dev/null
  $PSQL -d postgres -q -c "GRANT CONNECT ON DATABASE $db TO school_os_app;" >/dev/null
  $PSQL -d "$db" -q -c "GRANT USAGE ON SCHEMA public TO school_os_app; GRANT CREATE, USAGE ON SCHEMA public TO school_os_migrator; REVOKE CREATE ON SCHEMA public FROM school_os_app;" >/dev/null
}

run_alembic() {
  local db=$1; shift
  MIGRATION_DATABASE_URL="postgresql+asyncpg://school_os_migrator:school_os_migrator_dev@localhost:5432/$db" \
    .venv/Scripts/python -m alembic "$@"
}

verify_calendar_objects() {
  local db=$1
  $PSQL -d "$db" -t -A -c "
    SELECT 'tables=' || string_agg(table_name, ',' ORDER BY table_name)
    FROM information_schema.tables
    WHERE table_schema='public' AND table_name IN
      ('school_calendars','working_day_rules','calendar_exceptions','school_events');
    SELECT 'rls=' || string_agg(relname || ':' || relrowsecurity || ':' || relforcerowsecurity, ',' ORDER BY relname)
    FROM pg_class WHERE relname IN
      ('school_calendars','working_day_rules','calendar_exceptions','school_events');
    SELECT 'policies=' || string_agg(tablename || ':' || policyname || ':' || cmd, ',' ORDER BY tablename)
    FROM pg_policies WHERE tablename IN
      ('school_calendars','working_day_rules','calendar_exceptions','school_events');
    SELECT 'unique_indexes=' || string_agg(indexname, ',' ORDER BY indexname)
    FROM pg_indexes WHERE indexname IN
      ('uq_school_calendars_school_year_active','uq_working_day_rules_calendar_weekday_effective','uq_calendar_exceptions_calendar_date_active');
    SELECT 'checks=' || string_agg(conname, ',' ORDER BY conname)
    FROM pg_constraint WHERE conname IN
      ('ck_school_calendars_status','ck_working_day_rules_weekday_range','ck_calendar_exceptions_exception_type','ck_school_events_valid_date_range','ck_school_events_category','ck_school_events_visibility');
    SELECT 'attendance_cols=' || string_agg(column_name || ':' || is_nullable || ':' || coalesce(column_default,''), ',' ORDER BY column_name)
    FROM information_schema.columns WHERE table_name='attendance_sessions' AND column_name IN ('is_exceptional','exceptional_reason');
    SELECT 'audit_has_calendar=' || (position('CALENDAR_CREATED' in pg_get_constraintdef(oid)) > 0)::text
      || ',audit_has_exceptional=' || (position('ATTENDANCE_EXCEPTIONAL_SESSION_CREATED' in pg_get_constraintdef(oid)) > 0)::text
    FROM pg_constraint WHERE conname='ck_audit_logs_action';
  "
}

verify_seed() {
  local db=$1
  $PSQL -d "$db" -t -A -c "
    SELECT 'org=' || count(*) || ':' || min(name) FROM organizations;
    SELECT 'school=' || count(*) || ':' || min(name) FROM schools;
    SELECT 'year=' || count(*) || ':' || min(code) || ':' || min(status) FROM academic_years;
    SELECT 'class=' || count(*) || ':' || min(code) FROM academic_classes;
    SELECT 'cohort=' || count(*) || ':' || min(code) FROM cohorts;
    SELECT 'session=' || count(*) || ':' || min(session_date::text) FROM attendance_sessions;
  "
}

echo "===== PATH A: FRESH INSTALL ====="
setup_db "$DB_FRESH"
run_alembic "$DB_FRESH" upgrade head 2>&1 | tail -3
$PSQL -d "$DB_FRESH" -t -A -c "SELECT 'version=' || version_num FROM alembic_version;"
verify_calendar_objects "$DB_FRESH"

echo "===== PATH B: EXISTING 0033 INSTALL ====="
setup_db "$DB_UPG"
run_alembic "$DB_UPG" upgrade 0033_academic_year_integrity 2>&1 | tail -3
$PSQL -d "$DB_UPG" -t -A -c "SELECT 'pre_version=' || version_num FROM alembic_version;"
$PSQL -d "$DB_UPG" -q -c "
  INSERT INTO organizations (id, code, name) VALUES ('01VERIFY000000000000000001','VER-ORG','Verify Org');
  INSERT INTO schools (id, organization_id, code, name) VALUES ('01VERIFY000000000000000002','01VERIFY000000000000000001','VER-SCH','Verify School');
  INSERT INTO academic_years (id, school_id, organization_id, code, name, start_date, end_date)
    VALUES ('01VERIFY000000000000000003','01VERIFY000000000000000002','01VERIFY000000000000000001','VER-Y','Verify Year','2026-01-01','2026-12-31');
  INSERT INTO academic_classes (id, school_id, organization_id, code, name)
    VALUES ('01VERIFY000000000000000004','01VERIFY000000000000000002','01VERIFY000000000000000001','VER-C','Verify Class');
  INSERT INTO cohorts (id, school_id, organization_id, academic_year_id, academic_class_id, code, name)
    VALUES ('01VERIFY000000000000000005','01VERIFY000000000000000002','01VERIFY000000000000000001','01VERIFY000000000000000003','01VERIFY000000000000000004','VER-COH','Verify Cohort');
  INSERT INTO attendance_sessions (id, school_id, organization_id, cohort_id, academic_year_id, session_date)
    VALUES ('01VERIFY000000000000000006','01VERIFY000000000000000002','01VERIFY000000000000000001','01VERIFY000000000000000005','01VERIFY000000000000000003','2026-06-01');
" >/dev/null
verify_seed "$DB_UPG"

run_alembic "$DB_UPG" upgrade head 2>&1 | tail -3
$PSQL -d "$DB_UPG" -t -A -c "SELECT 'post_version=' || version_num FROM alembic_version;"
verify_seed "$DB_UPG"
$PSQL -d "$DB_UPG" -t -A -c "SELECT 'session_flags=' || is_exceptional::text || ':' || coalesce(exceptional_reason,'NULL') FROM attendance_sessions;"
verify_calendar_objects "$DB_UPG"

echo "===== DOWNGRADE 0034 -> 0033 ====="
run_alembic "$DB_UPG" downgrade 0033_academic_year_integrity 2>&1 | tail -3
$PSQL -d "$DB_UPG" -t -A -c "SELECT 'down_version=' || version_num FROM alembic_version;"
verify_seed "$DB_UPG"
$PSQL -d "$DB_UPG" -t -A -c "
  SELECT 'calendar_tables_after_down=' || count(*) FROM information_schema.tables
  WHERE table_schema='public' AND table_name IN ('school_calendars','working_day_rules','calendar_exceptions','school_events');
  SELECT 'attendance_cols_after_down=' || count(*) FROM information_schema.columns
  WHERE table_name='attendance_sessions' AND column_name IN ('is_exceptional','exceptional_reason');
"
run_alembic "$DB_UPG" upgrade head 2>&1 | tail -2
$PSQL -d "$DB_UPG" -t -A -c "SELECT 'reup_version=' || version_num FROM alembic_version;"
verify_seed "$DB_UPG"
verify_calendar_objects "$DB_UPG"
echo "DONE"
