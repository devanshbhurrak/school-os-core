"""Shared test setup. Registers the complete permission catalog so `registry`
is populated even for unit tests that never import the app."""
from __future__ import annotations

from app.core.permission_discovery import load_permission_modules
from app.modules.academic import models as _academic_models  # noqa: F401

load_permission_modules()
