"""Unit tests for search row-scope predicates."""
from __future__ import annotations

from app.core.context import RequestContext
from app.core.permissions import DataScope
from app.modules.search.router import _escaped_term, _scope_filters


def _ctx() -> RequestContext:
    return RequestContext(
        user_id="user",
        person_id="person",
        email=None,
        organization_id="org",
        school_id="school",
        accessible_school_ids=frozenset({"school"}),
        permissions=frozenset({"search.global.read"}),
        permission_scopes={"search.global.read": DataScope.SCHOOL},
        scope=DataScope.SCHOOL,
    )


def test_wildcards_are_literal() -> None:
    assert _escaped_term("100%\\_") == "%100\\%\\\\\\_%"


def test_platform_scope_has_no_tenant_filters() -> None:
    students, teachers = _scope_filters(_ctx(), DataScope.PLATFORM)
    assert students == []
    assert teachers == []


def test_organization_scope_filters_by_organization() -> None:
    students, teachers = _scope_filters(_ctx(), DataScope.ORGANIZATION)
    assert "organization_id" in str(students[0])
    assert "organization_id" in str(teachers[0])


def test_school_scope_filters_by_school() -> None:
    students, teachers = _scope_filters(_ctx(), DataScope.SCHOOL)
    assert "school_id" in str(students[0])
    assert "school_id" in str(teachers[0])


def test_own_scope_filters_by_person_and_guardian_link() -> None:
    students, teachers = _scope_filters(_ctx(), DataScope.OWN)
    assert "person_id" in str(students[-1])
    assert "guardian_person_id" in str(students[-1])
    assert "person_id" in str(teachers[-1])


def test_assigned_scope_filters_by_assignment() -> None:
    students, teachers = _scope_filters(_ctx(), DataScope.ASSIGNED)
    assert "teacher_assignments" in str(students[-1])
    assert "teachers.person_id" in str(teachers[-1])
