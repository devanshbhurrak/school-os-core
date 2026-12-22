"""Audit action enum must match the migration 0029 CHECK constraint."""
from __future__ import annotations

import ast
from pathlib import Path

from app.modules.platform_.enums import AuditAction


def _migration_actions() -> tuple[str, ...]:
    path = (
        Path(__file__).resolve().parents[2]
        / "alembic"
        / "versions"
        / "0029_fix_audit_action_constraint.py"
    )
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
            isinstance(target, ast.Name) and target.id == "ACTIONS" for target in node.targets
        ):
            return ast.literal_eval(node.value)
    raise AssertionError("ACTIONS not found in migration 0029")


def test_audit_action_enum_matches_migration_constraint() -> None:
    assert tuple(member.value for member in AuditAction) == _migration_actions()
