"""Genuine concurrent PostgreSQL test for student promotion.

Uses two independent SQLAlchemy AsyncSessions to test actual database-level
concurrency behavior under the default READ COMMITTED isolation level.
"""
import asyncio
import sys
from datetime import date

sys.path.insert(0, r"C:\Users\devan\OneDrive\Desktop\Files\Web Development\Full-Stack Projects\school-management-system\school-os-api")

from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from app.core.config import get_settings
from app.core.context import RequestContext
from app.db.rls import set_tenant_context
from app.modules.academic.models import AcademicYear, AcademicClass, Cohort
from app.modules.students.enrollments import service
from app.modules.students.enrollments.schemas import PromotionAssignment
from app.modules.students.enums import EnrollmentStatus, StudentStatus
from app.modules.students.models import Student, StudentEnrollment
from app.modules.iam.models import Organization, School, User, Membership, Role, MembershipRole
from app.modules.people.models import Person
from app.modules.platform_.models import AuditLog
from ulid import ULID

settings = get_settings()

# Use the test database URLs
TEST_DB_URL = "postgresql+asyncpg://school_os_app:school_os_app_dev@localhost:5432/school_os_test"
MIGRATOR_DB_URL = "postgresql+asyncpg://school_os_migrator:school_os_migrator_dev@localhost:5432/school_os_test"


async def setup_test_data():
    """Create test data for concurrent promotion test using migrator role (BYPASSRLS)."""
    engine = create_async_engine(MIGRATOR_DB_URL, echo=False)
    
    async with AsyncSession(engine) as session:
        async with session.begin():
            # No need for set_tenant_context - migrator has BYPASSRLS
            
            # Create organization
            org = Organization(
                id=str(ULID()),
                code="TESTORG",
                name="Test Organization",
                status="ACTIVE",
            )
            session.add(org)
            
            # Create school
            school = School(
                id=str(ULID()),
                organization_id=org.id,
                code="TESTHS",
                name="Test High School",
                status="ACTIVE",
            )
            session.add(school)
            
            # Create user
            user = User(
                id=str(ULID()),
                email="test@test.test",
                password_hash="hashed",
                status="ACTIVE",
            )
            session.add(user)
            
            # Create membership
            membership = Membership(
                id=str(ULID()),
                organization_id=org.id,
                user_id=user.id,
                school_id=school.id,
                status="ACTIVE",
            )
            session.add(membership)
            
            # Create role
            role = Role(
                id=str(ULID()),
                organization_id=org.id,
                code="ADMIN",
                name="Admin",
                is_system=True,
            )
            session.add(role)
            
            # Create membership_role link
            membership_role = MembershipRole(
                id=str(ULID()),
                membership_id=membership.id,
                role_id=role.id,
            )
            session.add(membership_role)
            
            await session.flush()
            
            # Create academic years
            source_year = AcademicYear(
                id=str(ULID()),
                school_id=school.id,
                organization_id=org.id,
                code="2024-25",
                name="2024-2025",
                start_date=date(2024, 4, 1),
                end_date=date(2025, 3, 31),
                is_current=True,
                status="DRAFT",
                created_by_id=user.id,
            )
            session.add(source_year)
            
            dest_year = AcademicYear(
                id=str(ULID()),
                school_id=school.id,
                organization_id=org.id,
                code="2025-26",
                name="2025-2026",
                start_date=date(2025, 4, 1),
                end_date=date(2026, 3, 31),
                is_current=False,
                status="DRAFT",
                created_by_id=user.id,
            )
            session.add(dest_year)
            
            # Create academic class
            academic_class = AcademicClass(
                id=str(ULID()),
                school_id=school.id,
                organization_id=org.id,
                code="G5",
                name="Grade 5",
                sort_order=0,
                status="ACTIVE",
            )
            session.add(academic_class)
            
            await session.flush()
            
            # Create cohorts
            source_cohort = Cohort(
                id=str(ULID()),
                school_id=school.id,
                organization_id=org.id,
                academic_year_id=source_year.id,
                academic_class_id=academic_class.id,
                name="Grade 5 A",
                code="G5A",
            )
            session.add(source_cohort)
            
            dest_cohort = Cohort(
                id=str(ULID()),
                school_id=school.id,
                organization_id=org.id,
                academic_year_id=dest_year.id,
                academic_class_id=academic_class.id,
                name="Grade 6 A",
                code="G6A",
            )
            session.add(dest_cohort)
            
            await session.flush()
            
            # Create students
            students = []
            for i in range(3):
                person = Person(
                    id=str(ULID()),
                    organization_id=org.id,
                    first_name=f"Student{i}",
                    last_name="Test",
                )
                session.add(person)
                
                student = Student(
                    id=str(ULID()),
                    school_id=school.id,
                    organization_id=org.id,
                    person_id=person.id,
                    admission_number=f"STU{i:03d}",
                    admission_date=date(2024, 6, 1),
                    status=StudentStatus.ACTIVE.value,
                )
                session.add(student)
                
                enrollment = StudentEnrollment(
                    id=str(ULID()),
                    school_id=school.id,
                    organization_id=org.id,
                    created_by_id=user.id,
                    student_id=student.id,
                    academic_year_id=source_year.id,
                    academic_class_id=academic_class.id,
                    cohort_id=source_cohort.id,
                    start_date=date(2024, 6, 1),
                    enrollment_type="REGULAR",
                    status=EnrollmentStatus.ACTIVE.value,
                )
                session.add(enrollment)
                
                students.append({
                    "student_id": student.id,
                    "source_enrollment_id": enrollment.id,
                    "person_id": person.id,
                })
            
            await session.flush()
            
            return {
                "org_id": org.id,
                "school_id": school.id,
                "user_id": user.id,
                "source_year_id": source_year.id,
                "dest_year_id": dest_year.id,
                "academic_class_id": academic_class.id,
                "source_cohort_id": source_cohort.id,
                "dest_cohort_id": dest_cohort.id,
                "students": students,
            }


async def cleanup_test_data():
    """Clean up test data using migrator role (BYPASSRLS)."""
    engine = create_async_engine(MIGRATOR_DB_URL, echo=False)
    
    async with engine.begin() as conn:
        await conn.execute(text("""
            TRUNCATE TABLE 
                student_enrollments, students, persons, cohorts, 
                academic_classes, academic_years, schools, organizations, 
                users, memberships, roles, membership_roles,
                audit_logs
            CASCADE
        """))
    
    await engine.dispose()


async def test_concurrent_promotion():
    """Test that concurrent promotions for the same student don't create duplicates."""
    # Clean up any existing test data
    await cleanup_test_data()
    
    # Setup test data
    test_data = await setup_test_data()
    print("Test data created successfully")
    print(f"Source year: {test_data['source_year_id']}")
    print(f"Dest year: {test_data['dest_year_id']}")
    print(f"Dest cohort: {test_data['dest_cohort_id']}")
    print(f"Students: {len(test_data['students'])}")
    
    # Now run concurrent promotions for the same student
    student_id = test_data['students'][0]['student_id']
    source_enrollment_id = test_data['students'][0]['source_enrollment_id']
    
    assignments = [PromotionAssignment(
        student_id=student_id,
        destination_cohort_id=test_data['dest_cohort_id'],
        destination_academic_class_id=test_data['academic_class_id'],
        start_date=date(2025, 6, 1),
    )]
    
    ctx = RequestContext(
        user_id=test_data['user_id'],
        person_id=None,
        email="test@test.test",
        organization_id=test_data['org_id'],
        school_id=test_data['school_id'],
        accessible_school_ids=frozenset([test_data['school_id']]),
        permissions=frozenset(["*"]),
        role_codes=frozenset(["ADMIN"]),
    )
    
    # Barrier to synchronize the start of both transactions
    start_barrier = asyncio.Barrier(2)
    # Barrier to synchronize after source enrollment is loaded but before modification
    modify_barrier = asyncio.Barrier(2)
    
    results = {}
    exceptions = {}
    
    async def promote_session(session_id: int):
        async with AsyncSession(create_async_engine(TEST_DB_URL, echo=False)) as session:
            async with session.begin():
                await set_tenant_context(session, school_id=test_data['school_id'], organization_id=test_data['org_id'])
                print(f"Session {session_id}: Transaction started, RLS context set")
                
                # Wait for both sessions to be ready
                await start_barrier.wait()
                
                # Load source enrollment (this is where the race window opens)
                source_enrollment = await session.get(StudentEnrollment, source_enrollment_id)
                if source_enrollment is None:
                    raise Exception(f"Session {session_id}: Source enrollment not found")
                print(f"Session {session_id}: Loaded source enrollment {source_enrollment.id}, version={source_enrollment.version}, status={source_enrollment.status}")
                
                # Synchronize before modification to maximize race chance
                await modify_barrier.wait()
                
                # Now execute the promotion
                try:
                    result = await service.execute_promotion(
                        session, ctx,
                        test_data['source_year_id'],
                        test_data['dest_year_id'],
                        assignments
                    )
                    results[session_id] = result
                    print(f"Session {session_id}: Promotion SUCCEEDED - {result.promoted_count} promoted")
                except Exception as e:
                    exceptions[session_id] = e
                    print(f"Session {session_id}: Promotion FAILED - {type(e).__name__}: {e}")
                    raise
    
    print("\nRunning concurrent promotions...")
    # Run both sessions concurrently
    await asyncio.gather(
        promote_session(1),
        promote_session(2),
        return_exceptions=True
    )
    
    print(f"\nResults: {results}")
    print(f"Exceptions: {exceptions}")
    
    # Check final state
    check_engine = create_async_engine(TEST_DB_URL, echo=False)
    dest_count = 0
    dest_enrollment_data = None
    source_status = None
    audit_actions = []
    
    async with AsyncSession(check_engine) as session:
        async with session.begin():
            await set_tenant_context(session, school_id=test_data['school_id'], organization_id=test_data['org_id'])
            
            # Check source enrollment
            source = await session.get(StudentEnrollment, source_enrollment_id)
            source_status = source.status
            print(f"\nSource enrollment status: {source_status}")
            print(f"Source enrollment end_date: {source.end_date}")
            print(f"Source enrollment version: {source.version}")
            
            # Check destination enrollments
            dest_enrollments = await session.scalars(
                select(StudentEnrollment).where(
                    StudentEnrollment.student_id == student_id,
                    StudentEnrollment.academic_year_id == test_data['dest_year_id'],
                )
            )
            dest_list = dest_enrollments.all()
            dest_count = len(dest_list)
            print(f"\nDestination enrollments count: {dest_count}")
            for e in dest_list:
                print(f"  - ID: {e.id}, status: {e.status}, type: {e.enrollment_type}, promoted_from: {e.promoted_from_enrollment_id}, version: {e.version}")
            
            # Store destination enrollment data for later validation
            if dest_list:
                dest_enrollment_data = {
                    'id': dest_list[0].id,
                    'status': dest_list[0].status,
                    'enrollment_type': dest_list[0].enrollment_type,
                    'promoted_from_enrollment_id': dest_list[0].promoted_from_enrollment_id,
                    'version': dest_list[0].version,
                }
            
            # Check audit logs
            audits = await session.scalars(
                select(AuditLog).where(
                    AuditLog.entity_type == "student_enrollment",
                ).order_by(AuditLog.created_at)
            )
            audit_list = audits.all()
            audit_actions = [a.action for a in audit_list]
            print(f"\nAudit logs count: {len(audit_list)}")
            for a in audit_list:
                print(f"  - Action: {a.action}, entity_id: {a.entity_id}, actor: {a.actor_user_id}")
    
    await check_engine.dispose()
    
    # Validation
    success_count = len([r for r in results.values() if r.promoted_count > 0])
    fail_count = len(exceptions)
    
    print(f"\n=== VALIDATION ===")
    print(f"Successful promotions: {success_count}")
    print(f"Failed promotions: {fail_count}")
    print(f"Destination enrollments: {dest_count}")
    print(f"Source enrollment status: {source_status}")
    
    assert success_count == 1, f"Expected exactly 1 successful promotion, got {success_count}"
    assert fail_count == 1, f"Expected exactly 1 failed promotion, got {fail_count}"
    assert dest_count == 1, f"Expected exactly 1 destination enrollment, got {dest_count}"
    assert source_status == "COMPLETED", f"Expected source status COMPLETED, got {source_status}"
    assert dest_enrollment_data['promoted_from_enrollment_id'] == source_enrollment_id, "Lineage mismatch"
    assert dest_enrollment_data['enrollment_type'] == "PROMOTION", "Destination enrollment type should be PROMOTION"
    assert dest_enrollment_data['status'] == "ACTIVE", "Destination enrollment should be ACTIVE"
    
    # Check audit consistency
    assert "ENROLLMENT_UPDATED" in audit_actions, "Missing ENROLLMENT_UPDATED audit"
    assert "ENROLLMENT_PROMOTED" in audit_actions, "Missing ENROLLMENT_PROMOTED audit"
    assert audit_actions.count("ENROLLMENT_PROMOTED") == 1, "Should have exactly 1 ENROLLMENT_PROMOTED audit"
    
    print("\nALL VALIDATIONS PASSED")
    return True


async def test_concurrent_bulk_promotion():
    """Test concurrent bulk promotions with overlapping student sets."""
    await cleanup_test_data()
    
    test_data = await setup_test_data()
    print("\n=== BULK PROMOTION TEST ===")
    print(f"Students: {len(test_data['students'])}")
    
    # Session 1 promotes all 3 students
    assignments_1 = [
        PromotionAssignment(
            student_id=s['student_id'],
            destination_cohort_id=test_data['dest_cohort_id'],
            destination_academic_class_id=test_data['academic_class_id'],
            start_date=date(2025, 6, 1),
        )
        for s in test_data['students']
    ]
    
    # Session 2 promotes first 2 students (overlap)
    assignments_2 = [
        PromotionAssignment(
            student_id=test_data['students'][0]['student_id'],
            destination_cohort_id=test_data['dest_cohort_id'],
            destination_academic_class_id=test_data['academic_class_id'],
            start_date=date(2025, 6, 1),
        ),
        PromotionAssignment(
            student_id=test_data['students'][1]['student_id'],
            destination_cohort_id=test_data['dest_cohort_id'],
            destination_academic_class_id=test_data['academic_class_id'],
            start_date=date(2025, 6, 1),
        ),
    ]
    
    ctx = RequestContext(
        user_id=test_data['user_id'],
        person_id=None,
        email="test@test.test",
        organization_id=test_data['org_id'],
        school_id=test_data['school_id'],
        accessible_school_ids=frozenset([test_data['school_id']]),
        permissions=frozenset(["*"]),
        role_codes=frozenset(["ADMIN"]),
    )
    
    start_barrier = asyncio.Barrier(2)
    modify_barrier = asyncio.Barrier(2)
    
    results = {}
    exceptions = {}
    
    async def promote_bulk(session_id: int, assignments):
        async with AsyncSession(create_async_engine(TEST_DB_URL, echo=False)) as session:
            async with session.begin():
                await set_tenant_context(session, school_id=test_data['school_id'], organization_id=test_data['org_id'])
                print(f"Session {session_id}: Transaction started")
                
                await start_barrier.wait()
                
                # Load all source enrollments
                student_ids = [a.student_id for a in assignments]
                source_enrollments = await session.scalars(
                    select(StudentEnrollment).where(
                        StudentEnrollment.student_id.in_(student_ids),
                        StudentEnrollment.academic_year_id == test_data['source_year_id'],
                        StudentEnrollment.status == EnrollmentStatus.ACTIVE.value,
                    )
                )
                for e in source_enrollments.all():
                    print(f"Session {session_id}: Loaded enrollment for student {e.student_id}, version={e.version}")
                
                await modify_barrier.wait()
                
                try:
                    result = await service.execute_promotion(
                        session, ctx,
                        test_data['source_year_id'],
                        test_data['dest_year_id'],
                        assignments
                    )
                    results[session_id] = result
                    print(f"Session {session_id}: Bulk promotion SUCCEEDED - {result.promoted_count} promoted")
                except Exception as e:
                    exceptions[session_id] = e
                    print(f"Session {session_id}: Bulk promotion FAILED - {type(e).__name__}: {e}")
                    raise
    
    await asyncio.gather(
        promote_bulk(1, assignments_1),
        promote_bulk(2, assignments_2),
        return_exceptions=True
    )
    
    # Check final state
    check_engine = create_async_engine(TEST_DB_URL, echo=False)
    dest_count = 0
    dest_statuses = []
    dest_types = []
    source_statuses = []
    audit_count = 0
    
    async with AsyncSession(check_engine) as session:
        async with session.begin():
            await set_tenant_context(session, school_id=test_data['school_id'], organization_id=test_data['org_id'])
            
            dest_enrollments = await session.scalars(
                select(StudentEnrollment).where(
                    StudentEnrollment.academic_year_id == test_data['dest_year_id'],
                )
            )
            dest_list = dest_enrollments.all()
            dest_count = len(dest_list)
            print(f"\nBulk test - Destination enrollments: {dest_count}")
            for e in dest_list:
                print(f"  - Student: {e.student_id}, status: {e.status}, type: {e.enrollment_type}, promoted_from: {e.promoted_from_enrollment_id}")
                dest_statuses.append(e.status)
                dest_types.append(e.enrollment_type)
            
            # Check source enrollments
            source_enrollments = await session.scalars(
                select(StudentEnrollment).where(
                    StudentEnrollment.academic_year_id == test_data['source_year_id'],
                )
            )
            source_list = source_enrollments.all()
            print(f"\nBulk test - Source enrollments:")
            for e in source_list:
                print(f"  - Student: {e.student_id}, status: {e.status}")
                source_statuses.append(e.status)
            
            audits = await session.scalars(
                select(AuditLog).where(
                    AuditLog.entity_type == "student_enrollment",
                ).order_by(AuditLog.created_at)
            )
            audit_list = audits.all()
            audit_count = len(audit_list)
            print(f"\nBulk test - Audit logs: {audit_count}")
            for a in audit_list:
                print(f"  - {a.action}: entity={a.entity_id}")
    
    await check_engine.dispose()
    
    # Validation: exactly 3 students should be promoted (all 3, no duplicates)
    assert dest_count == 3, f"Expected 3 destination enrollments, got {dest_count}"
    assert all(s == "ACTIVE" for s in dest_statuses), f"Expected all ACTIVE, got {dest_statuses}"
    assert all(t == "PROMOTION" for t in dest_types), f"Expected all PROMOTION, got {dest_types}"
    assert all(s == "COMPLETED" for s in source_statuses), f"Expected all COMPLETED, got {source_statuses}"
    
    print("\nBULK PROMOTION TEST PASSED")
    return True


if __name__ == "__main__":
    asyncio.run(test_concurrent_promotion())
    asyncio.run(test_concurrent_bulk_promotion())
    print("\n=== ALL TESTS PASSED ===")