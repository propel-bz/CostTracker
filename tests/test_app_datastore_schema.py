"""F1 -- App-owned datastore: migrations 0001-0006 applied (0007/0008 held out).

Integration tests against a real Postgres instance (ADR-0001: this is never
Sonic prod). Skipped automatically when APP_DATABASE_URL isn't set -- see
tests/conftest.py's `requires_db` marker and app/db/README.md for how to
stand one up locally (e.g. `docker run ... postgres:16`).

Covers F1's six acceptance criteria:
  AC1 -- 0001-0006 applied: manual_bill_total, job_run, cost_fact,
         unattributed_llm, allocation_rule, org_warehouse_map all exist.
  AC2 -- cost_fact UNIQUE(org_id, cost_type, vendor_slice, period) (as two
         partial unique indexes) and CHECK (state='blocked') = (amount_usd
         IS NULL); both violation inserts are rejected.
  AC3 -- cost_fact.period is first-of-month; cost_type/vendor_slice are
         domain-constrained.
  AC4 -- manual_bill_total UNIQUE(cost_type, vendor_slice, period).
  AC5 -- 0007_login_session/0008_finops_role_grant exist on disk but are NOT
         applied: absent from schema_migrations AND the live schema
         (ADR-0005 control 4; V4).
  AC6 -- no migration DDL touches Sonic prod; the runner skips already-applied
         filenames (re-runnable).
"""
from __future__ import annotations

import pathlib
import re
from datetime import date

import psycopg2
import pytest

from app.db.migrate import HELD_OUT_MIGRATIONS, MIGRATIONS_DIR, run_migrations
from tests.conftest import APP_DATABASE_URL, requires_db

# F1 AC1: exactly the six v1 tables from migrations 0001-0006.
EXPECTED_TABLES = {
    "cost_fact",
    "manual_bill_total",
    "unattributed_llm",
    "job_run",
    "allocation_rule",
    "org_warehouse_map",
}

# F1 AC5: these exist on disk (migration files) but must never be applied
# as part of the v1 schema -- ADR-0005 control 4 (deferred auth, R14/R15).
HELD_OUT_TABLES = {
    "login_session",
    "finops_role_grant",
}


@pytest.fixture()
def conn():
    # F1 AC5: default run_migrations() must NOT apply HELD_OUT_MIGRATIONS
    # (0007/0008) -- login_session/finops_role_grant must not exist to truncate.
    run_migrations(dsn=APP_DATABASE_URL)
    c = psycopg2.connect(APP_DATABASE_URL)
    with c.cursor() as cur:
        # Child-before-parent order: cost_fact/unattributed_llm reference job_run.
        cur.execute("TRUNCATE cost_fact, unattributed_llm RESTART IDENTITY")
        cur.execute("TRUNCATE job_run RESTART IDENTITY CASCADE")
        cur.execute("TRUNCATE manual_bill_total RESTART IDENTITY")
        cur.execute("TRUNCATE org_warehouse_map RESTART IDENTITY")
    c.commit()
    yield c
    c.close()


def _make_job_run(cur) -> int:
    cur.execute(
        """
        INSERT INTO job_run (trigger, period, status)
        VALUES ('manual', '2026-07-01', 'running')
        RETURNING id
        """
    )
    return cur.fetchone()[0]


# ---------------------------------------------------------------------------
# AC1 -- every table exists
# ---------------------------------------------------------------------------

@requires_db
def test_all_ac1_tables_exist(conn):
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT table_name FROM information_schema.tables
            WHERE table_schema = 'public'
            """
        )
        found = {row[0] for row in cur.fetchall()}
    missing = EXPECTED_TABLES - found
    assert not missing, f"tables missing from app-owned datastore: {missing}"


# ---------------------------------------------------------------------------
# AC5 -- 0007/0008 exist on disk but are NOT applied (schema_migrations AND
# the live schema never carry them) -- ADR-0005 control 4.
# ---------------------------------------------------------------------------

def test_held_out_migration_files_exist_on_disk():
    on_disk = {p.name for p in MIGRATIONS_DIR.glob("*.sql")}
    missing = HELD_OUT_MIGRATIONS - on_disk
    assert not missing, f"held-out migration file(s) missing from disk: {missing}"


@requires_db
def test_held_out_migrations_absent_from_schema_migrations(conn):
    with conn.cursor() as cur:
        cur.execute("SELECT filename FROM schema_migrations")
        applied = {row[0] for row in cur.fetchall()}
    overlap = applied & HELD_OUT_MIGRATIONS
    assert not overlap, f"held-out migration(s) recorded as applied: {overlap}"


@requires_db
def test_held_out_tables_absent_from_live_schema(conn):
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT table_name FROM information_schema.tables
            WHERE table_schema = 'public'
            """
        )
        found = {row[0] for row in cur.fetchall()}
    present = HELD_OUT_TABLES & found
    assert not present, f"held-out table(s) exist in the live v1 schema: {present}"


# ---------------------------------------------------------------------------
# AC2 -- cost_fact CHECK (state='blocked') = (amount_usd IS NULL)
# ---------------------------------------------------------------------------

@requires_db
def test_cost_fact_rejects_blocked_with_nonnull_amount(conn):
    with conn.cursor() as cur:
        run_id = _make_job_run(cur)
        conn.commit()
        with pytest.raises(psycopg2.errors.CheckViolation):
            with conn.cursor() as cur2:
                cur2.execute(
                    """
                    INSERT INTO cost_fact
                        (org_id, cost_type, vendor_slice, period, state, amount_usd,
                         blocked_reason, run_id)
                    VALUES (1, 'llm', NULL, '2026-07-01', 'blocked', 10.00,
                            'some reason', %s)
                    """,
                    (run_id,),
                )
    conn.rollback()


@requires_db
def test_cost_fact_rejects_computed_with_null_amount(conn):
    with conn.cursor() as cur:
        run_id = _make_job_run(cur)
        conn.commit()
        with pytest.raises(psycopg2.errors.CheckViolation):
            with conn.cursor() as cur2:
                cur2.execute(
                    """
                    INSERT INTO cost_fact
                        (org_id, cost_type, vendor_slice, period, state, amount_usd, run_id)
                    VALUES (1, 'llm', NULL, '2026-07-01', 'computed', NULL, %s)
                    """,
                    (run_id,),
                )
    conn.rollback()


@requires_db
def test_cost_fact_accepts_valid_computed_and_blocked_rows(conn):
    """Positive control: the CHECK constraints do not reject legitimate rows.

    BF2/ADR-0033 SS1: `llm` is now ALWAYS per-vendor-sliced (never a
    NULL-slice aggregate row) -- `vendor_slice='openai'` here, not NULL.
    """
    with conn.cursor() as cur:
        run_id = _make_job_run(cur)
        cur.execute(
            """
            INSERT INTO cost_fact
                (org_id, cost_type, vendor_slice, period, state, amount_usd, run_id)
            VALUES (1, 'llm', 'openai', '2026-07-01', 'computed', 0.00, %s)
            """,
            (run_id,),
        )
        cur.execute(
            """
            INSERT INTO cost_fact
                (org_id, cost_type, vendor_slice, period, state, amount_usd,
                 blocked_reason, run_id)
            VALUES (2, 'infra_storage', NULL, '2026-07-01', 'blocked', NULL,
                    'monthly total not supplied', %s)
            """,
            (run_id,),
        )
    conn.commit()
    with conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM cost_fact")
        assert cur.fetchone()[0] == 2


# ---------------------------------------------------------------------------
# AC2 -- UNIQUE(org_id, cost_type, vendor_slice, period), including the
# NULL-vendor_slice case (four of five cost_types) where a naive
# table-level UNIQUE would silently NOT reject a duplicate.
# ---------------------------------------------------------------------------

@requires_db
def test_cost_fact_unique_rejects_duplicate_non_vendor_row(conn):
    with conn.cursor() as cur:
        run_id = _make_job_run(cur)
        cur.execute(
            """
            INSERT INTO cost_fact
                (org_id, cost_type, vendor_slice, period, state, amount_usd, run_id)
            VALUES (3, 'infra_shared', NULL, '2026-07-01', 'computed', 5.00, %s)
            """,
            (run_id,),
        )
    conn.commit()
    with pytest.raises(psycopg2.errors.UniqueViolation):
        with conn.cursor() as cur2:
            cur2.execute(
                """
                INSERT INTO cost_fact
                    (org_id, cost_type, vendor_slice, period, state, amount_usd, run_id)
                VALUES (3, 'infra_shared', NULL, '2026-07-01', 'computed', 9.00, %s)
                """,
                (run_id,),
            )
    conn.rollback()


@requires_db
def test_cost_fact_unique_rejects_duplicate_vendor_row(conn):
    with conn.cursor() as cur:
        run_id = _make_job_run(cur)
        cur.execute(
            """
            INSERT INTO cost_fact
                (org_id, cost_type, vendor_slice, period, state, amount_usd, run_id)
            VALUES (4, 'vendor_saas', 'fathom', '2026-07-01', 'computed', 5.00, %s)
            """,
            (run_id,),
        )
    conn.commit()
    with pytest.raises(psycopg2.errors.UniqueViolation):
        with conn.cursor() as cur2:
            cur2.execute(
                """
                INSERT INTO cost_fact
                    (org_id, cost_type, vendor_slice, period, state, amount_usd, run_id)
                VALUES (4, 'vendor_saas', 'fathom', '2026-07-01', 'computed', 9.00, %s)
                """,
                (run_id,),
            )
    conn.rollback()


# ---------------------------------------------------------------------------
# AC3 -- period first-of-month; cost_type/vendor_slice domain constraints
# ---------------------------------------------------------------------------

@requires_db
def test_cost_fact_rejects_non_month_start_period(conn):
    """BF2/ADR-0031 SS1: grain is now cost_type-conditional -- `vendor_saas`
    remains permanently month-grain (R8, sponsor carve-out); this test moved
    from `llm` (which BF2 deliberately relaxes to any day, see
    `test_cost_fact_accepts_a_non_month_start_period_for_a_daily_category`
    directly below) to `vendor_saas` so it keeps proving what its name
    claims."""
    with conn.cursor() as cur:
        run_id = _make_job_run(cur)
        conn.commit()
        with pytest.raises(psycopg2.errors.CheckViolation):
            with conn.cursor() as cur2:
                cur2.execute(
                    """
                    INSERT INTO cost_fact
                        (org_id, cost_type, vendor_slice, period, state, amount_usd, run_id)
                    VALUES (5, 'vendor_saas', 'fathom', '2026-07-15', 'computed', 1.00, %s)
                    """,
                    (run_id,),
                )
    conn.rollback()


@requires_db
def test_cost_fact_accepts_a_non_month_start_period_for_a_daily_category(conn):
    """BF2/ADR-0031 SS1 (R1/R7) positive control: the four daily categories
    (llm, infra_storage, infra_shared, data_pipeline) now admit ANY calendar
    day -- the exact relaxation this ticket exists to make. Proven for `llm`
    (vendor-sliced) and `infra_storage` (non-vendor) in one test."""
    with conn.cursor() as cur:
        run_id = _make_job_run(cur)
        cur.execute(
            """
            INSERT INTO cost_fact
                (org_id, cost_type, vendor_slice, period, state, amount_usd, run_id)
            VALUES (5, 'llm', 'anthropic', '2026-07-15', 'computed', 1.00, %s)
            """,
            (run_id,),
        )
        cur.execute(
            """
            INSERT INTO cost_fact
                (org_id, cost_type, vendor_slice, period, state, amount_usd, run_id)
            VALUES (5, 'infra_storage', NULL, '2026-07-16', 'computed', 2.00, %s)
            """,
            (run_id,),
        )
    conn.commit()
    with conn.cursor() as cur:
        cur.execute(
            "SELECT cost_type, period FROM cost_fact WHERE org_id = 5 ORDER BY cost_type"
        )
        rows = cur.fetchall()
    assert rows == [
        ("infra_storage", date(2026, 7, 16)),
        ("llm", date(2026, 7, 15)),
    ]


@requires_db
def test_cost_fact_rejects_unknown_cost_type(conn):
    with conn.cursor() as cur:
        run_id = _make_job_run(cur)
        conn.commit()
        with pytest.raises(psycopg2.errors.CheckViolation):
            with conn.cursor() as cur2:
                cur2.execute(
                    """
                    INSERT INTO cost_fact
                        (org_id, cost_type, vendor_slice, period, state, amount_usd, run_id)
                    VALUES (6, 'not_a_real_category', NULL, '2026-07-01', 'computed', 1.00, %s)
                    """,
                    (run_id,),
                )
    conn.rollback()


@requires_db
def test_cost_fact_rejects_unknown_vendor_slice(conn):
    with conn.cursor() as cur:
        run_id = _make_job_run(cur)
        conn.commit()
        with pytest.raises(psycopg2.errors.CheckViolation):
            with conn.cursor() as cur2:
                cur2.execute(
                    """
                    INSERT INTO cost_fact
                        (org_id, cost_type, vendor_slice, period, state, amount_usd, run_id)
                    VALUES (7, 'vendor_saas', 'not_a_real_vendor', '2026-07-01', 'computed', 1.00, %s)
                    """,
                    (run_id,),
                )
    conn.rollback()


# ---------------------------------------------------------------------------
# AC4 -- manual_bill_total UNIQUE(cost_type, vendor_slice, period)
# ---------------------------------------------------------------------------

@requires_db
def test_manual_bill_total_unique_rejects_duplicate_non_vendor_row(conn):
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO manual_bill_total
                (cost_type, vendor_slice, period, amount_usd, entered_by, source)
            VALUES ('infra_storage', NULL, '2026-07-01', 100.00, 'finops@example.com', 'invoice A')
            """
        )
    conn.commit()
    with pytest.raises(psycopg2.errors.UniqueViolation):
        with conn.cursor() as cur2:
            cur2.execute(
                """
                INSERT INTO manual_bill_total
                    (cost_type, vendor_slice, period, amount_usd, entered_by, source)
                VALUES ('infra_storage', NULL, '2026-07-01', 200.00, 'finops@example.com', 'invoice B')
                """
            )
    conn.rollback()


@requires_db
def test_manual_bill_total_unique_rejects_duplicate_vendor_row(conn):
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO manual_bill_total
                (cost_type, vendor_slice, period, amount_usd, entered_by, source)
            VALUES ('vendor_saas', 'notion', '2026-07-01', 60.00, 'finops@example.com', 'invoice C')
            """
        )
    conn.commit()
    with pytest.raises(psycopg2.errors.UniqueViolation):
        with conn.cursor() as cur2:
            cur2.execute(
                """
                INSERT INTO manual_bill_total
                    (cost_type, vendor_slice, period, amount_usd, entered_by, source)
                VALUES ('vendor_saas', 'notion', '2026-07-01', 61.00, 'finops@example.com', 'invoice D')
                """
            )
    conn.rollback()


# ---------------------------------------------------------------------------
# AC6 -- migrations are re-runnable; no DDL touches Sonic prod
# ---------------------------------------------------------------------------

@requires_db
def test_migrations_are_rerunnable(conn):
    # conn fixture already ran migrations once via run_migrations(). Running
    # again must apply nothing and must not raise.
    newly_applied = run_migrations(dsn=APP_DATABASE_URL)
    assert newly_applied == []


def test_no_migration_ddl_references_sonic_prod():
    """Static guard for F1 AC6: no migration's executable DDL may reference
    Sonic prod (its schemas or the proddashboarddatabase host), since this
    datastore is strictly app-owned per ADR-0001. Runs with no DB required.

    Comments are stripped before scanning: several migrations legitimately
    *discuss* sonic.user / sonic.user_roles in prose (e.g. finops_role_grant's
    ADR-0002 rationale) without any DDL statement touching them -- flagging
    prose would be a false positive against the actual AC ("no DDL touches
    any Sonic prod table"), not a real violation.
    """
    forbidden = re.compile(r"\bsonic\.|proddashboarddatabase", re.IGNORECASE)
    offending = []
    for path in sorted(pathlib.Path(MIGRATIONS_DIR).glob("*.sql")):
        ddl_only = "\n".join(
            line.split("--", 1)[0] for line in path.read_text().splitlines()
        )
        if forbidden.search(ddl_only):
            offending.append(path.name)
    assert not offending, f"migration(s) have DDL referencing Sonic prod: {offending}"
