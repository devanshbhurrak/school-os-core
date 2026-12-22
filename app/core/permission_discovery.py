"""Import every code-declared permission module once.

Permission codes are registered as a side effect of importing the owning
module's `permissions.py`. Loading them from one place prevents the sync scripts
and tests from drifting into a partial registry.
"""
from __future__ import annotations

from importlib import import_module
from pathlib import Path

import app.modules


def load_permission_modules() -> None:
    modules_root = Path(app.modules.__file__).resolve().parent
    app_root = modules_root.parent
    for path in sorted(modules_root.rglob("permissions.py")):
        relative = path.relative_to(app_root).with_suffix("")
        import_module(".".join(("app", *relative.parts)))
