"""0030 - Least-privilege database role hardening.

Removes unnecessary role ADMIN OPTION and schema/database CREATE privileges
from the application login role. The app role must be able to use DML through
its app_user membership, but must not manage role memberships, create schemas,
or alter its own privileges.

This migration is safe to run on databases bootstrapped by older versions of
`scripts/db/init.sh` or by operations out-of-band. It is idempotent.
"""
from __future__ import annotations

from alembic import op

revision = "0030_least_privilege_roles"
down_revision = "0029_fix_audit_action_constraint"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'school_os_app') THEN
                BEGIN
                    ALTER ROLE school_os_app NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
                EXCEPTION WHEN insufficient_privilege THEN
                    NULL;
                END;
            END IF;
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_user') THEN
                BEGIN
                    ALTER ROLE app_user NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS NOLOGIN;
                EXCEPTION WHEN insufficient_privilege THEN
                    NULL;
                END;
            END IF;
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_migrator') THEN
                BEGIN
                    ALTER ROLE app_migrator NOSUPERUSER NOCREATEDB NOCREATEROLE BYPASSRLS NOLOGIN;
                EXCEPTION WHEN insufficient_privilege THEN
                    NULL;
                END;
            END IF;
        END $$;
        """
    )

    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (
                SELECT 1
                FROM pg_auth_members m
                JOIN pg_roles r ON r.oid = m.roleid
                JOIN pg_roles mem ON mem.oid = m.member
                WHERE r.rolname = 'app_user'
                  AND mem.rolname = 'school_os_app'
                  AND m.admin_option
            ) THEN
                BEGIN
                    EXECUTE 'REVOKE ADMIN OPTION FOR app_user FROM school_os_app';
                EXCEPTION WHEN insufficient_privilege THEN
                    NULL;
                END;
            END IF;
            IF EXISTS (
                SELECT 1
                FROM pg_auth_members m
                JOIN pg_roles r ON r.oid = m.roleid
                JOIN pg_roles mem ON mem.oid = m.member
                WHERE r.rolname = 'app_migrator'
                  AND mem.rolname = 'school_os_migrator'
                  AND m.admin_option
            ) THEN
                BEGIN
                    EXECUTE 'REVOKE ADMIN OPTION FOR app_migrator FROM school_os_migrator';
                EXCEPTION WHEN insufficient_privilege THEN
                    NULL;
                END;
            END IF;
        END $$;
        """
    )

    # Ensure membership still exists without admin option on databases where a
    # prior bootstrap omitted it. No-op when already a member.
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'school_os_app')
               AND EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_user')
               AND NOT EXISTS (
                   SELECT 1
                   FROM pg_auth_members m
                   JOIN pg_roles r ON r.oid = m.roleid
                   JOIN pg_roles mem ON mem.oid = m.member
                   WHERE r.rolname = 'app_user' AND mem.rolname = 'school_os_app'
               ) THEN
                BEGIN
                    EXECUTE 'GRANT app_user TO school_os_app';
                EXCEPTION WHEN insufficient_privilege THEN
                    NULL;
                END;
            END IF;
        END $$;
        """
    )

    # Remove any accidental schema/database CREATE privilege from the runtime
    # role. The app only needs CONNECT and USAGE on schema public.
    op.execute(
        """
        DO $$
        DECLARE
            db_name text := current_database();
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'school_os_app') THEN
                BEGIN
                    IF has_database_privilege('school_os_app', db_name, 'CREATE') THEN
                        EXECUTE format('REVOKE CREATE ON DATABASE %I FROM school_os_app', db_name);
                    END IF;
                EXCEPTION WHEN insufficient_privilege THEN
                    NULL;
                END;
                BEGIN
                    IF has_schema_privilege('school_os_app', 'public', 'CREATE') THEN
                        EXECUTE 'REVOKE CREATE ON SCHEMA public FROM school_os_app';
                    END IF;
                EXCEPTION WHEN insufficient_privilege THEN
                    NULL;
                END;
                BEGIN
                    EXECUTE 'GRANT USAGE ON SCHEMA public TO school_os_app';
                EXCEPTION WHEN insufficient_privilege THEN
                    NULL;
                END;
            END IF;
        END $$;
        """
    )


def downgrade() -> None:
    # Restore only the legacy role-membership admin options so a downgrade to
    # 0029 is faithful; privilege hardening is otherwise intentionally retained.
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'school_os_app') THEN
                EXECUTE 'GRANT app_user TO school_os_app WITH ADMIN OPTION';
            END IF;
        EXCEPTION WHEN insufficient_privilege THEN
            NULL;
        END $$;
        """
    )
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'school_os_migrator') THEN
                EXECUTE 'GRANT app_migrator TO school_os_migrator WITH ADMIN OPTION';
            END IF;
        EXCEPTION WHEN insufficient_privilege THEN
            NULL;
        END $$;
        """
    )
