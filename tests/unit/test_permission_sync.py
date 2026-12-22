"""Unit tests for complete permission discovery and safe role seeding."""
from __future__ import annotations

from app.core.permission_discovery import load_permission_modules
from app.core.permissions import registry
from scripts.sync_roles import ROLE_CATALOG


def test_discovery_registers_complete_catalog() -> None:
    load_permission_modules()
    codes = {permission.code for permission in registry.all()}
    assert "search.global.read" in codes
    assert "platform.stats.read" in codes
    assert registry.get("platform.stats.read").platform_only is True


def test_tenant_roles_exclude_platform_only_permissions() -> None:
    load_permission_modules()
    platform_codes = {p.code for p in registry.all() if p.platform_only}
    for role in ROLE_CATALOG:
        if role["code"] == "SUPER_ADMIN":
            continue
        assert platform_codes.isdisjoint(set(role["permissions"]))


def test_org_admin_receives_all_tenant_permissions() -> None:
    load_permission_modules()
    org_admin = next(role for role in ROLE_CATALOG if role["code"] == "ORG_ADMIN")
    tenant_codes = {p.code for p in registry.all() if not p.platform_only}
    assert tenant_codes == set(org_admin["permissions"])
