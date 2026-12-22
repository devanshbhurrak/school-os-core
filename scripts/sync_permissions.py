"""Sync the code-declared permission registry into the `permissions` table.

Runs as the migrator role (BYPASSRLS). Idempotent: inserts new codes and
updates changed metadata. Non-destructive by design — codes no longer present
in the registry are reported but never removed, because unknown rows may still
be referenced by tenant roles.

Usage:  python -m scripts.sync_permissions
"""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import structlog  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.core.permission_discovery import load_permission_modules  # noqa: E402
from app.core.permissions import registry  # noqa: E402

logger = structlog.get_logger(__name__)


async def main() -> None:
    from sqlalchemy import select, text
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    from app.db.types import gen_ulid
    from app.modules.iam.models import Permission

    load_permission_modules()

    engine = create_async_engine(get_settings().migration_database_url)
    session = async_sessionmaker(engine, expire_on_commit=False)()
    async with session.begin():
        await session.execute(text("SET ROLE school_os_migrator"))

        declared = registry.all()
        existing_rows = list((await session.scalars(select(Permission))).all())
        existing = {row.code: row for row in existing_rows}

        for permission in declared:
            row = existing.get(permission.code)
            if row is None:
                session.add(
                    Permission(
                        id=gen_ulid(),
                        code=permission.code,
                        module=permission.module,
                        resource=permission.resource,
                        action=permission.action,
                        description=permission.description,
                        platform_only=permission.platform_only,
                    )
                )
                logger.info("permission_added", code=permission.code)
            elif (
                row.module != permission.module
                or row.resource != permission.resource
                or row.action != permission.action
                or row.description != permission.description
                or row.platform_only != permission.platform_only
            ):
                row.module = permission.module
                row.resource = permission.resource
                row.action = permission.action
                row.description = permission.description
                row.platform_only = permission.platform_only
                logger.info("permission_updated", code=permission.code)

        declared_codes = {p.code for p in declared}
        stale = sorted(row.code for row in existing_rows if row.code not in declared_codes)
        if stale:
            logger.warning("permissions_not_in_registry_preserved", codes=stale)
    await session.close()
    await engine.dispose()
    logger.info("sync_complete", total=len(declared), preserved=len(stale))


if __name__ == "__main__":
    asyncio.run(main())
