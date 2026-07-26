"""Minimal, re-runnable migration runner for the app-owned datastore.

Applies every `*.sql` file in `app/db/migrations/` in filename order,
recording each applied filename in a `schema_migrations` table so re-running
is a no-op for files already applied (T5 AC5: "migrations are re-runnable").

Scope note (T14): this runner is generic infrastructure any future migration
can reuse. T5 ("App-owned datastore: schema + migrations") owns the full
app-owned schema (`cost_fact`, `job_run`, `allocation_rule`,
`org_warehouse_map`, `login_session`, `finops_role_grant`) and had not been
started as of this ticket. T14 needed *somewhere* to persist
`manual_bill_total`, so this runner plus a single migration
(`0001_manual_bill_total.sql`) were built now, scoped to exactly what T14's
acceptance criteria require -- not the rest of T5's tables. See the
completion report for T14 for this flagged as a deviation from strict task
sequencing.

F1 (app-owned datastore, ADR-0001): by default this runner applies only the
v1 schema, `0001`-`0006` -- `0007_login_session.sql`/`0008_finops_role_grant.sql`
(deferred auth, R14/R15/ADR-0002) exist on disk but are held out of
`schema_migrations` and the live schema (ADR-0005 control 4; F1 AC5) until
that work resumes. See HELD_OUT_MIGRATIONS below.

Usage:
    python -m app.db.migrate                    # uses APP_DATABASE_URL, v1 schema only
    python -m app.db.migrate --dsn ...           # explicit DSN (tests/tools)
    python -m app.db.migrate --include-held-out  # also applies 0007/0008 (post-v1 auth work)
"""
from __future__ import annotations

import argparse
import pathlib
from typing import List, Optional

from app.db.connection import get_connection

MIGRATIONS_DIR = pathlib.Path(__file__).parent / "migrations"

# F1 AC5 / ADR-0005 control 4: the deferred-auth migrations exist on disk
# (0007_login_session.sql, 0008_finops_role_grant.sql -- R14/R15, ADR-0002
# `deferred`) but must NOT be applied as part of the v1 app-owned schema.
# They stay out of `run_migrations`'s default sweep so `schema_migrations`
# and the live schema never carry them; V4 verifies this absence. When
# ADR-0002/auth work (R14/R15) resumes, the intended path is to remove this
# filename from HELD_OUT_MIGRATIONS (or pass include_held_out=True), not to
# quietly special-case the runner further.
HELD_OUT_MIGRATIONS = frozenset({
    "0007_login_session.sql",
    "0008_finops_role_grant.sql",
})


def _ensure_migrations_table(conn) -> None:
    with conn.cursor() as cur:
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS schema_migrations (
                filename    TEXT PRIMARY KEY,
                applied_at  TIMESTAMPTZ NOT NULL DEFAULT now()
            )
            """
        )
    conn.commit()


def _applied(conn) -> set:
    with conn.cursor() as cur:
        cur.execute("SELECT filename FROM schema_migrations")
        return {row[0] for row in cur.fetchall()}


def run_migrations(dsn: Optional[str] = None, include_held_out: bool = False) -> List[str]:
    """Apply all not-yet-applied migrations in order. Returns newly-applied filenames.

    `include_held_out=True` opts into applying HELD_OUT_MIGRATIONS (the
    deferred-auth 0007/0008 files) -- default False so every normal caller
    (CLI, tests, the worker) gets the v1 schema only (F1 AC5).
    """
    newly_applied: List[str] = []
    conn = get_connection(dsn)
    try:
        _ensure_migrations_table(conn)
        already = _applied(conn)
        for path in sorted(MIGRATIONS_DIR.glob("*.sql")):
            if path.name in already:
                continue
            if path.name in HELD_OUT_MIGRATIONS and not include_held_out:
                continue
            sql = path.read_text()
            with conn.cursor() as cur:
                cur.execute(sql)
                cur.execute(
                    "INSERT INTO schema_migrations (filename) VALUES (%s)",
                    (path.name,),
                )
            conn.commit()
            newly_applied.append(path.name)
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    return newly_applied


def _main() -> None:
    parser = argparse.ArgumentParser(description="Apply app-owned datastore migrations.")
    parser.add_argument("--dsn", default=None, help="Override APP_DATABASE_URL for this run.")
    parser.add_argument(
        "--include-held-out",
        action="store_true",
        help="Also apply HELD_OUT_MIGRATIONS (0007/0008, deferred auth). Off by default (F1 AC5).",
    )
    args = parser.parse_args()
    applied = run_migrations(dsn=args.dsn, include_held_out=args.include_held_out)
    if applied:
        print(f"Applied {len(applied)} migration(s): {', '.join(applied)}")
    else:
        print("No new migrations to apply.")


if __name__ == "__main__":
    _main()
