"""0033 - Academic-year integrity hardening.

* Enforce ``is_current = (status = 'ACTIVE')`` with a CHECK constraint.
* Reject existing inconsistent rows explicitly instead of rewriting customer data.
* Prevent overlapping non-deleted academic years per school with a PostgreSQL
  exclusion constraint using ``daterange(start_date, end_date, '[]')`` and
  ``btree_gist``. Adjacent years do not overlap because both dates are inclusive.
"""
from __future__ import annotations

from alembic import op

revision = "0033_academic_year_integrity"
down_revision = "0032_academic_year_lifecycle"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        DO $$
        DECLARE
            offending text;
        BEGIN
            SELECT string_agg(
                id::text || ' (code=' || code || ', status=' || status ||
                ', is_current=' || is_current::text || ')',
                '; '
            )
            INTO offending
            FROM academic_years
            WHERE is_current <> (status = 'ACTIVE');

            IF offending IS NOT NULL THEN
                RAISE EXCEPTION
                    'Academic year status/is_current inconsistencies found: %. '
                    'Remediation: set is_current=true only for the single ACTIVE year '
                    'and false for PLANNED/CLOSING/ARCHIVED years, then re-run the migration.',
                    offending;
            END IF;
        END $$;
        """
    )

    op.execute(
        """
        DO $$
        DECLARE
            offending text;
        BEGIN
            SELECT string_agg(
                a.school_id::text || ': ' || a.code || ' (' || a.id::text || ') overlaps ' ||
                b.code || ' (' || b.id::text || ')',
                '; '
            )
            INTO offending
            FROM academic_years a
            JOIN academic_years b
              ON a.school_id = b.school_id
             AND a.id < b.id
             AND a.deleted_at IS NULL
             AND b.deleted_at IS NULL
             AND daterange(a.start_date, a.end_date, '[]')
                 && daterange(b.start_date, b.end_date, '[]');

            IF offending IS NOT NULL THEN
                RAISE EXCEPTION
                    'Overlapping academic years found: %. '
                    'Remediation: correct the dates or soft-delete duplicate records '
                    'before applying the exclusion constraint.',
                    offending;
            END IF;
        END $$;
        """
    )

    op.execute("CREATE EXTENSION IF NOT EXISTS btree_gist")

    op.execute(
        "ALTER TABLE academic_years ADD CONSTRAINT ck_academic_years_status_is_current "
        "CHECK (is_current = (status = 'ACTIVE'))"
    )
    op.execute(
        """
        ALTER TABLE academic_years ADD CONSTRAINT ex_academic_years_no_overlap
        EXCLUDE USING gist (
            school_id WITH =,
            daterange(start_date, end_date, '[]') WITH &&
        ) WHERE (deleted_at IS NULL)
        """
    )


def downgrade() -> None:
    op.execute(
        "ALTER TABLE academic_years DROP CONSTRAINT IF EXISTS ex_academic_years_no_overlap"
    )
    op.execute(
        "ALTER TABLE academic_years DROP CONSTRAINT IF EXISTS ck_academic_years_status_is_current"
    )
    # btree_gist is left installed: it is a shared trusted extension and may be
    # used by other database objects; dropping it is not required for rollback.
