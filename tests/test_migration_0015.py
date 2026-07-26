"""T1 acceptance-criteria tests: migration `0015_gap_vendor_slices_and_
vendor_usage.sql` -- widen cost_fact's cost_type/vendor_slice CHECKs to
admit the new `vendor_usage` cost_type (Parallel.ai/E2B) and the three new
vendor_slice values (`customer_io`, `parallel_ai`, `e2b`), and widen
manual_bill_total's vendor_slice CHECK to admit `customer_io`.

Traces: R2, R4, R6, R7, R9, R13 (specs/004-gap-vendor-cost-sources/spec.md);
plan.md C1 + Data Model Changes; ADR-0037 SS4, ADR-0038 SS3.

Mirrors tests/test_migration_0012.py's own lifecycle exactly (same
"seed pre-cutover data on a throwaway database, then apply the migration and
inspect" shape, on the SAME shared ephemeral Postgres server tests/conftest.py
already manages) -- see that module's own docstring for the full rationale.
"""
from __future__ import annotations

import uuid
from datetime import date
from urllib.parse import urlparse, urlunparse

import psycopg2
import pytest

from app.db.migrate import MIGRATIONS_DIR
from tests.conftest import APP_DATABASE_URL, requires_db

MIGRATION_0015 = MIGRATIONS_DIR / "0015_gap_vendor_slices_and_vendor_usage.sql"

# Full pre-0015 schema: every migration up to (not including) 0015, minus the
# permanently-held-out 0007/0008 (same exclusion test_migration_0012.py uses).
PRE_0015_FILES = sorted(
    p for p in MIGRATIONS_DIR.glob("*.sql")
    if p.name < "0015" and p.name not in ("0007_login_session.sql", "0008_finops_role_grant.sql")
)


def _server_dsn_with_dbname(dbname: str) -> str:
    parsed = urlparse(APP_DATABASE_URL)
    return urlunparse(parsed._replace(path=f"/{dbname}"))


_CONN_DSN_REGISTRY: dict = {}


@pytest.fixture()
def pre_cutover_conn():
    """A FRESH database, on the SAME shared ephemeral Postgres server
    tests/conftest.py manages, with 0001-0014 applied (minus 0007/0008) --
    i.e. the schema exactly as it stood immediately before T1/0015."""
    admin_conn = psycopg2.connect(_server_dsn_with_dbname("postgres"))
    admin_conn.autocommit = True
    dbname = f"t1_migration_test_{uuid.uuid4().hex[:12]}"
    with admin_conn.cursor() as cur:
        cur.execute(f'CREATE DATABASE "{dbname}"')
    admin_conn.close()

    dsn = _server_dsn_with_dbname(dbname)
    conn = psycopg2.connect(dsn)
    with conn.cursor() as cur:
        for path in PRE_0015_FILES:
            cur.execute(path.read_text())
    conn.commit()

    _CONN_DSN_REGISTRY[id(conn)] = dsn
    yield conn

    _CONN_DSN_REGISTRY.pop(id(conn), None)
    conn.close()
    cleanup_conn = psycopg2.connect(_server_dsn_with_dbname("postgres"))
    cleanup_conn.autocommit = True
    with cleanup_conn.cursor() as cur:
        cur.execute(f'DROP DATABASE IF EXISTS "{dbname}"')
    cleanup_conn.close()


def _make_job_run(cur, *, period="2026-01-01") -> int:
    cur.execute(
        "INSERT INTO job_run (trigger, period, status) VALUES ('scheduled', %s, 'succeeded') RETURNING id",
        (period,),
    )
    return cur.fetchone()[0]


# ---------------------------------------------------------------------------
# AC2 (R7-analogue): existing rows remain valid and unmodified after 0015.
# ---------------------------------------------------------------------------

@requires_db
def test_ac2_preexisting_llm_and_vendor_saas_rows_survive_0015_unmodified(pre_cutover_conn):
    """T1 AC2: pre-existing cost_fact/manual_bill_total rows remain valid
    and unmodified after 0015 (a widening CHECK can never reject data a
    narrower one already accepted; the CASE constraint is re-added
    NOT VALID). NOTE: a genuinely pre-ADR-0033 NULL-vendor_slice `llm` row
    cannot be freshly inserted here to prove this -- the pre-0015 schema
    already includes migration 0012, whose own (already-applied, already-
    validated-going-forward) CASE constraint rejects a NEW NULL-slice llm
    insert regardless of 0015. That legacy-row-survives guarantee belongs to
    migration 0012's own test suite (tests/test_migration_0012.py); this
    test instead proves 0015's actual scope: ordinary pre-existing llm/
    vendor_saas/manual_bill_total rows, of the kind already valid under
    0001-0014, are untouched by 0015's widening."""
    conn = pre_cutover_conn
    with conn.cursor() as cur:
        run_id = _make_job_run(cur)
        cur.execute(
            """INSERT INTO cost_fact (org_id, cost_type, vendor_slice, period, state, amount_usd, run_id)
               VALUES (1, 'llm', 'openai', '2026-01-15', 'computed', 12.34, %s) RETURNING id""",
            (run_id,),
        )
        preexisting_llm_id = cur.fetchone()[0]
        cur.execute(
            """INSERT INTO cost_fact (org_id, cost_type, vendor_slice, period, state, amount_usd, run_id)
               VALUES (1, 'vendor_saas', 'fathom', '2026-01-01', 'computed', 56.78, %s) RETURNING id""",
            (run_id,),
        )
        preexisting_saas_id = cur.fetchone()[0]
        cur.execute(
            """INSERT INTO manual_bill_total (cost_type, vendor_slice, period, amount_usd, entered_by, source)
               VALUES ('vendor_saas', 'hubspot', '2026-01-01', 99.00, 'finops@example.com', 'invoice')
               RETURNING id"""
        )
        preexisting_bill_id = cur.fetchone()[0]
    conn.commit()

    def _snapshot():
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, org_id, cost_type, vendor_slice, period, state, amount_usd, run_id "
                "FROM cost_fact WHERE id IN (%s, %s) ORDER BY id",
                (preexisting_llm_id, preexisting_saas_id),
            )
            cost_fact_rows = cur.fetchall()
            cur.execute(
                "SELECT id, cost_type, vendor_slice, period, amount_usd FROM manual_bill_total WHERE id = %s",
                (preexisting_bill_id,),
            )
            bill_rows = cur.fetchall()
        return cost_fact_rows, bill_rows

    before = _snapshot()

    with conn.cursor() as cur:
        cur.execute(MIGRATION_0015.read_text())
    conn.commit()

    after = _snapshot()
    assert before == after, "T1 AC2: pre-existing rows must survive migration 0015 byte-for-byte"


@requires_db
def test_ac1_migration_0015_raw_sql_is_re_runnable_a_second_time_is_a_no_op(pre_cutover_conn):
    conn = pre_cutover_conn
    sql = MIGRATION_0015.read_text()
    with conn.cursor() as cur:
        cur.execute(sql)
    conn.commit()
    with conn.cursor() as cur:
        cur.execute(sql)  # must not raise
    conn.commit()


# ---------------------------------------------------------------------------
# AC3: vendor_usage/parallel_ai/e2b accepted (any day); rejected with a
# wrong slice; vendor_saas/customer_io accepted at month-start, rejected at
# a non-month-start day.
# ---------------------------------------------------------------------------

@requires_db
def test_ac3_vendor_usage_parallel_ai_and_e2b_accepted_at_any_day(pre_cutover_conn):
    conn = pre_cutover_conn
    with conn.cursor() as cur:
        cur.execute(MIGRATION_0015.read_text())
        run_id = _make_job_run(cur, period="2026-04-01")

        cur.execute(
            """INSERT INTO cost_fact (org_id, cost_type, vendor_slice, period, state, amount_usd, run_id)
               VALUES (10, 'vendor_usage', 'parallel_ai', '2026-04-17', 'computed', 0.30, %s)""",
            (run_id,),
        )
        cur.execute(
            """INSERT INTO cost_fact (org_id, cost_type, vendor_slice, period, state, amount_usd, run_id)
               VALUES (10, 'vendor_usage', 'e2b', '2026-04-17', 'computed', 1.11, %s)""",
            (run_id,),
        )
    conn.commit()
    with conn.cursor() as cur:
        cur.execute(
            "SELECT vendor_slice FROM cost_fact WHERE org_id = 10 AND cost_type = 'vendor_usage' "
            "ORDER BY vendor_slice"
        )
        slices = [r[0] for r in cur.fetchall()]
    assert slices == ["e2b", "parallel_ai"]


@requires_db
def test_ac3_vendor_usage_rejects_null_or_wrong_slice(pre_cutover_conn):
    conn = pre_cutover_conn
    with conn.cursor() as cur:
        cur.execute(MIGRATION_0015.read_text())
        run_id = _make_job_run(cur, period="2026-04-01")
    conn.commit()

    for bad_slice_sql, params in [
        (
            """INSERT INTO cost_fact (org_id, cost_type, vendor_slice, period, state, amount_usd, run_id)
               VALUES (11, 'vendor_usage', NULL, '2026-04-17', 'computed', 1.00, %s)""",
            (run_id,),
        ),
        (
            """INSERT INTO cost_fact (org_id, cost_type, vendor_slice, period, state, amount_usd, run_id)
               VALUES (11, 'vendor_usage', 'fathom', '2026-04-17', 'computed', 1.00, %s)""",
            (run_id,),
        ),
        (
            """INSERT INTO cost_fact (org_id, cost_type, vendor_slice, period, state, amount_usd, run_id)
               VALUES (11, 'vendor_usage', 'openai', '2026-04-17', 'computed', 1.00, %s)""",
            (run_id,),
        ),
    ]:
        with pytest.raises(psycopg2.errors.CheckViolation):
            with conn.cursor() as cur:
                cur.execute(bad_slice_sql, params)
        conn.rollback()


@requires_db
def test_ac3_vendor_saas_customer_io_accepted_at_month_start_rejected_otherwise(pre_cutover_conn):
    conn = pre_cutover_conn
    with conn.cursor() as cur:
        cur.execute(MIGRATION_0015.read_text())
        run_id = _make_job_run(cur, period="2026-05-01")

        cur.execute(
            """INSERT INTO cost_fact (org_id, cost_type, vendor_slice, period, state, amount_usd, run_id)
               VALUES (12, 'vendor_saas', 'customer_io', '2026-05-01', 'computed', 4.00, %s)""",
            (run_id,),
        )
    conn.commit()
    with conn.cursor() as cur:
        cur.execute(
            "SELECT amount_usd FROM cost_fact WHERE org_id = 12 AND vendor_slice = 'customer_io'"
        )
        (amount,) = cur.fetchone()
    assert amount == 4.00

    with pytest.raises(psycopg2.errors.CheckViolation):
        with conn.cursor() as cur:
            cur.execute(
                """INSERT INTO cost_fact (org_id, cost_type, vendor_slice, period, state, amount_usd, run_id)
                   VALUES (12, 'vendor_saas', 'customer_io', '2026-05-15', 'computed', 1.00, %s)""",
                (run_id,),
            )
    conn.rollback()


# ---------------------------------------------------------------------------
# AC4: manual_bill_total accepts customer_io under vendor_saas at
# month-start; rejects customer_io under a non-vendor_saas cost_type.
# ---------------------------------------------------------------------------

@requires_db
def test_ac4_manual_bill_total_accepts_vendor_saas_customer_io(pre_cutover_conn):
    conn = pre_cutover_conn
    with conn.cursor() as cur:
        cur.execute(MIGRATION_0015.read_text())
        cur.execute(
            """INSERT INTO manual_bill_total (cost_type, vendor_slice, period, amount_usd, entered_by, source)
               VALUES ('vendor_saas', 'customer_io', '2026-06-01', 250.00, 'finops@example.com', 'invoice')"""
        )
    conn.commit()
    with conn.cursor() as cur:
        cur.execute(
            "SELECT amount_usd FROM manual_bill_total WHERE cost_type = 'vendor_saas' "
            "AND vendor_slice = 'customer_io'"
        )
        (amount,) = cur.fetchone()
    assert amount == 250.00


@requires_db
def test_ac4_manual_bill_total_rejects_customer_io_with_non_vendor_saas_cost_type(pre_cutover_conn):
    conn = pre_cutover_conn
    with conn.cursor() as cur:
        cur.execute(MIGRATION_0015.read_text())
    conn.commit()

    # manual_bill_total_vendor_slice_matches_cost_type (0001, unchanged):
    # (cost_type = 'vendor_saas') = (vendor_slice IS NOT NULL) -- a
    # non-vendor_saas cost_type with any vendor_slice (including
    # customer_io) is rejected by THAT constraint, independent of 0015's
    # widened value-domain CHECK.
    with pytest.raises(psycopg2.errors.CheckViolation):
        with conn.cursor() as cur:
            cur.execute(
                """INSERT INTO manual_bill_total (cost_type, vendor_slice, period, amount_usd, entered_by, source)
                   VALUES ('infra_storage', 'customer_io', '2026-06-01', 1.00, 'finops@example.com', 'invoice')"""
            )
    conn.rollback()


# ---------------------------------------------------------------------------
# AC9 (R13): no DDL in 0015 touches Sonic prod; file exists, not held out,
# auto-applied and idempotent via run_migrations.
# ---------------------------------------------------------------------------

def test_ac9_migration_0015_ddl_never_references_sonic_prod():
    import re

    forbidden = re.compile(r"\bsonic\.|proddashboarddatabase", re.IGNORECASE)
    ddl_only = "\n".join(
        line.split("--", 1)[0] for line in MIGRATION_0015.read_text().splitlines()
    )
    assert not forbidden.search(ddl_only), "migration 0015 must never reference Sonic prod (R13)"


def test_migration_0015_file_exists_and_is_not_held_out():
    from app.db.migrate import HELD_OUT_MIGRATIONS

    assert MIGRATION_0015.exists()
    assert MIGRATION_0015.name not in HELD_OUT_MIGRATIONS


@requires_db
def test_migration_0015_is_auto_applied_by_run_migrations_and_idempotent(pre_cutover_conn):
    from app.db.migrate import run_migrations

    dsn = _CONN_DSN_REGISTRY[id(pre_cutover_conn)]
    pre_cutover_conn.close()

    first = run_migrations(dsn=dsn)
    assert "0015_gap_vendor_slices_and_vendor_usage.sql" in first

    second = run_migrations(dsn=dsn)
    assert second == [], "re-running via run_migrations must apply nothing (schema_migrations bookkeeping)"

    conn = psycopg2.connect(dsn)
    with conn.cursor() as cur:
        cur.execute("SELECT filename FROM schema_migrations WHERE filename = %s",
                    ("0015_gap_vendor_slices_and_vendor_usage.sql",))
        assert cur.fetchone() is not None
    conn.close()
