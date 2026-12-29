"""Alembic environment.

Connects as the migrator role (MIGRATION_DATABASE_URL from settings) so
migrations run with BYPASSRLS. All ORM models are imported so autogenerate sees
the full metadata. Uses an asyncio engine because asyncpg is async-only.
"""
from __future__ import annotations

import asyncio
from logging.config import fileConfig

from sqlalchemy import pool
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import async_engine_from_config

from alembic import context
from app.core.config import get_settings
from app.db.base import Base
from app.modules.academic import models as _academic_models  # noqa: F401
from app.modules.announcements import models as _announcements_models  # noqa: F401
from app.modules.attendance import models as _attendance_models  # noqa: F401
from app.modules.auth import models as _auth_models  # noqa: F401
from app.modules.automation import models as _automation_models  # noqa: F401
from app.modules.bulk_import import models as _bulk_import_models  # noqa: F401
from app.modules.calendar import models as _calendar_models  # noqa: F401
from app.modules.hr.attendance import models as _hr_attendance_models  # noqa: F401
from app.modules.hr.employees import models as _hr_employee_models  # noqa: F401
from app.modules.hr.leave import models as _hr_leave_models  # noqa: F401
from app.modules.iam import models as _iam_models  # noqa: F401
from app.modules.operations.hostel import models as _operations_hostel_models  # noqa: F401
from app.modules.operations.inventory import models as _operations_inventory_models  # noqa: F401
from app.modules.operations.library import models as _operations_library_models  # noqa: F401
from app.modules.operations.transport import models as _operations_transport_models  # noqa: F401
from app.modules.people import models as _people_models  # noqa: F401
from app.modules.platform_ import models as _platform_models  # noqa: F401
from app.modules.students import models as _students_models  # noqa: F401
from app.modules.teachers import models as _teachers_models  # noqa: F401
from app.modules.timetables import models as _timetables_models  # noqa: F401

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def get_url() -> str:
    return get_settings().migration_database_url


def run_migrations_offline() -> None:
    context.configure(
        url=get_url(),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection: Connection) -> None:
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    section = config.config_ini_section
    config.set_section_option(section, "sqlalchemy.url", get_url())

    connectable = async_engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)

    await connectable.dispose()


def run_migrations_online() -> None:
    asyncio.run(run_async_migrations())


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
