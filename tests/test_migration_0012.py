"""BF2 acceptance-criteria tests: migration `0012_daily_grain_and_llm_vendor_
model.sql` -- relax four month-start CHECKs by grain, generalize `cost_fact.
vendor_slice` for the LLM per-vendor split, add `job_run.grain` +
`unattributed_llm.vendor`, and create `llm_model_cost_line`.

Traces: R1, R7, R8, R14 (specs/003-daily-granularity-and-llm-vendor-split/
spec.md); plan.md C2 + Data Model Changes; ADR-0031 SS1/SS2/SS7, ADR-0033
SS1-SS4 (specs/001-sonic-cost-dashboard/adr/).

BF2 AC2 ("existing month-start rows for the four categories remain valid and
unmodified after the migration") requires seeding data BEFORE `0012` runs and
inspecting it AFTER -- that is a fundamentally different DB lifecycle than
every other test module in this suite, which relies on
`tests/conftest.py`'s shared ephemeral container with the FULL migration set
(including `0012`) already applied at collection time. Rather than fight
that (or spin up a second throwaway container, duplicating
`tests/conftest.py`'s own INC-001-hardened logic), this module creates its
OWN, separate database inside the SAME shared ephemeral Postgres SERVER
`tests/conftest.py` already started (same INC-001 isolation guarantee: never
the real `APP_DATABASE_URL`), and drives that database's schema itself via
raw `CREATE DATABASE` / migration-file execution -- see `_migration_dsn`
fixture below.
"""
from __future__ import annotations

import pathlib
import uuid
from datetime import date
from decimal import Decimal
from urllib.parse import urlparse, urlunparse

import psycopg2
import pytest

from app.db.migrate import MIGRATIONS_DIR
from tests.conftest import APP_DATABASE_URL, requires_db

MIGRATION_0012 = MIGRATIONS_DIR / "0012_daily_grain_and_llm_vendor_model.sql"

PRE_0012_FILES = sorted(
    p for p in MIGRATIONS_DIR.glob("*.sql")
    if p.name < "0012" and p.name not in ("0007_login_session.sql", "0008_finops_role_grant.sql")
)


def _server_dsn_with_dbname(dbname: str) -> str:
    parsed = urlparse(APP_DATABASE_URL)
    return urlunparse(parsed._replace(path=f"/{dbname}"))


# psycopg2 connection objects don't support arbitrary attribute assignment
# (a C-extension type, no __dict__/__slots__ for this) -- this registry lets
# a test recover the fixture's own DSN (e.g. to call `run_migrations(dsn=
# ...)`, which opens its own connection rather than reusing `conn`) keyed by
# the connection object's id(), set right before yield and popped in
# teardown so it never leaks across tests.
_CONN_DSN_REGISTRY: dict = {}


@pytest.fixture()
def pre_cutover_conn():
    """A FRESH database, on the SAME shared ephemeral Postgres server
    `tests/conftest.py` already manages, with only 0001-0011 applied (the
    schema exactly as it stood immediately before BF2) -- so a test can seed
    genuine pre-cutover rows, then apply `0012` itself and inspect the
    result, without disturbing the main `APP_DATABASE_URL`-pointed database
    every other test module in this suite shares. Yields the live `conn`;
    a test that also needs this fixture's own DSN reads
    `_CONN_DSN_REGISTRY[id(conn)]`."""
    admin_conn = psycopg2.connect(_server_dsn_with_dbname("postgres"))
    admin_conn.autocommit = True
    dbname = f"bf2_migration_test_{uuid.uuid4().hex[:12]}"
    with admin_conn.cursor() as cur:
        cur.execute(f'CREATE DATABASE "{dbname}"')
    admin_conn.close()

    dsn = _server_dsn_with_dbname(dbname)
    conn = psycopg2.connect(dsn)
    with conn.cursor() as cur:
        for path in PRE_0012_FILES:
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
# BF2 AC2 (R7): existing month-start rows for the four categories remain
# valid and unmodified after the migration.
# ---------------------------------------------------------------------------

@requires_db
def test_ac2_pre_cutover_llm_and_infra_rows_survive_0012_completely_unmodified(pre_cutover_conn):
    conn = pre_cutover_conn
    with conn.cursor() as cur:
        run_id = _make_job_run(cur)
        # Pre-cutover shape: llm/infra rows are month-start, NULL vendor_slice
        # (the schema 0012 supersedes -- valid under 0001-0011 alone).
        cur.execute(
            """INSERT INTO cost_fact (org_id, cost_type, vendor_slice, period, state, amount_usd, run_id)
               VALUES (1, 'llm', NULL, '2026-01-01', 'computed', 12.34, %s) RETURNING id""",
            (run_id,),
        )
        legacy_llm_id = cur.fetchone()[0]
        cur.execute(
            """INSERT INTO cost_fact (org_id, cost_type, vendor_slice, period, state, amount_usd, run_id)
               VALUES (1, 'infra_storage', NULL, '2026-01-01', 'computed', 56.78, %s) RETURNING id""",
            (run_id,),
        )
        legacy_infra_id = cur.fetchone()[0]
    conn.commit()

    def _snapshot():
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, org_id, cost_type, vendor_slice, period, state, amount_usd, run_id "
                "FROM cost_fact WHERE id IN (%s, %s) ORDER BY id",
                (legacy_llm_id, legacy_infra_id),
            )
            return cur.fetchall()

    before = _snapshot()
    assert len(before) == 2

    with conn.cursor() as cur:
        cur.execute(MIGRATION_0012.read_text())
    conn.commit()

    after = _snapshot()
    assert before == after, "BF2 AC2/R7: pre-cutover rows must survive migration 0012 byte-for-byte"


@requires_db
def test_ac2_migration_0012_raw_sql_is_re_runnable_a_second_time_is_a_no_op(pre_cutover_conn):
    """BF2 AC1: "re-runnable (second run a no-op)" -- executes the raw SQL
    file content directly a second time (not via `python -m app.db.migrate`'s
    `schema_migrations` bookkeeping, which already guarantees this trivially
    -- this proves the SQL ITSELF is idempotent, matching the
    `0009_reconcile_unattributed_llm_state.sql` precedent's own discipline)."""
    conn = pre_cutover_conn
    sql = MIGRATION_0012.read_text()
    with conn.cursor() as cur:
        cur.execute(sql)
    conn.commit()
    with conn.cursor() as cur:
        cur.execute(sql)  # must not raise
    conn.commit()


# ---------------------------------------------------------------------------
# BF2 AC3: the two cost_fact partial unique indexes are UNCHANGED; a day row
# and a month-start row for the same (org, cost_type[, vendor_slice])
# coexist without collision.
# ---------------------------------------------------------------------------

@requires_db
def test_ac3_day_row_and_month_start_row_coexist_for_same_org_cost_type(pre_cutover_conn):
    conn = pre_cutover_conn
    with conn.cursor() as cur:
        cur.execute(MIGRATION_0012.read_text())
    conn.commit()

    with conn.cursor() as cur:
        run_id = _make_job_run(cur, period="2026-02-01")
        cur.execute(
            """INSERT INTO cost_fact (org_id, cost_type, vendor_slice, period, state, amount_usd, run_id)
               VALUES (7, 'infra_shared', NULL, '2026-02-01', 'computed', 1.00, %s)""",
            (run_id,),
        )
        cur.execute(
            """INSERT INTO cost_fact (org_id, cost_type, vendor_slice, period, state, amount_usd, run_id)
               VALUES (7, 'infra_shared', NULL, '2026-02-15', 'computed', 2.00, %s)""",
            (run_id,),
        )
    conn.commit()
    with conn.cursor() as cur:
        cur.execute(
            "SELECT period FROM cost_fact WHERE org_id = 7 AND cost_type = 'infra_shared' ORDER BY period"
        )
        periods = [row[0] for row in cur.fetchall()]
    assert periods == [date(2026, 2, 1), date(2026, 2, 15)]


@requires_db
def test_ac3_day_row_and_month_start_row_coexist_for_same_org_cost_type_vendor_slice(pre_cutover_conn):
    """Same coexistence proof for the vendor-sliced partial index
    (`cost_fact_uniq_vendor`), using an llm/openai slice."""
    conn = pre_cutover_conn
    with conn.cursor() as cur:
        cur.execute(MIGRATION_0012.read_text())
    conn.commit()

    with conn.cursor() as cur:
        run_id = _make_job_run(cur, period="2026-03-01")
        cur.execute(
            """INSERT INTO cost_fact (org_id, cost_type, vendor_slice, period, state, amount_usd, run_id)
               VALUES (8, 'llm', 'openai', '2026-03-01', 'computed', 1.00, %s)""",
            (run_id,),
        )
        cur.execute(
            """INSERT INTO cost_fact (org_id, cost_type, vendor_slice, period, state, amount_usd, run_id)
               VALUES (8, 'llm', 'openai', '2026-03-20', 'computed', 2.00, %s)""",
            (run_id,),
        )
    conn.commit()
    with conn.cursor() as cur:
        cur.execute(
            "SELECT period FROM cost_fact WHERE org_id = 8 AND cost_type = 'llm' AND vendor_slice = 'openai' "
            "ORDER BY period"
        )
        periods = [row[0] for row in cur.fetchall()]
    assert periods == [date(2026, 3, 1), date(2026, 3, 20)]


@requires_db
def test_ac1a_ac3_partial_unique_index_definitions_are_byte_for_byte_unchanged(pre_cutover_conn):
    """BF2 AC1(a)/AC3: `cost_fact_uniq_vendor`/`cost_fact_uniq_non_vendor`
    must not be touched by migration 0012 at all -- confirmed by comparing
    their `pg_get_indexdef` before and after 0012 runs."""
    conn = pre_cutover_conn

    def _index_defs():
        with conn.cursor() as cur:
            cur.execute(
                "SELECT indexname, indexdef FROM pg_indexes WHERE tablename = 'cost_fact' "
                "AND indexname IN ('cost_fact_uniq_vendor', 'cost_fact_uniq_non_vendor') ORDER BY indexname"
            )
            return cur.fetchall()

    before = _index_defs()
    assert len(before) == 2, "sanity: both partial indexes must exist pre-0012 (from 0003_cost_fact.sql)"

    with conn.cursor() as cur:
        cur.execute(MIGRATION_0012.read_text())
    conn.commit()

    after = _index_defs()
    assert before == after, "cost_fact_uniq_vendor/cost_fact_uniq_non_vendor must be byte-for-byte unchanged"


# ---------------------------------------------------------------------------
# BF2 AC1: the new grain-by-cost_type CHECK, generalized vendor_slice CHECK,
# job_run.grain, unattributed_llm.vendor, and llm_model_cost_line all behave
# per spec once 0012 is applied.
# ---------------------------------------------------------------------------

@requires_db
def test_ac1_llm_accepts_any_day_but_still_requires_a_real_vendor_slice(pre_cutover_conn):
    conn = pre_cutover_conn
    with conn.cursor() as cur:
        cur.execute(MIGRATION_0012.read_text())
        run_id = _make_job_run(cur, period="2026-04-01")

        # Any day is now fine for llm...
        cur.execute(
            """INSERT INTO cost_fact (org_id, cost_type, vendor_slice, period, state, amount_usd, run_id)
               VALUES (9, 'llm', 'anthropic', '2026-04-17', 'computed', 5.00, %s)""",
            (run_id,),
        )
        conn.commit()

        # ...but a NULL slice is rejected going forward (R14/ADR-0033 SS1).
        with pytest.raises(psycopg2.errors.CheckViolation):
            with conn.cursor() as cur2:
                cur2.execute(
                    """INSERT INTO cost_fact (org_id, cost_type, vendor_slice, period, state, amount_usd, run_id)
                       VALUES (9, 'llm', NULL, '2026-04-18', 'computed', 1.00, %s)""",
                    (run_id,),
                )
        conn.rollback()


@requires_db
def test_ac1_vendor_saas_still_requires_month_start(pre_cutover_conn):
    conn = pre_cutover_conn
    with conn.cursor() as cur:
        cur.execute(MIGRATION_0012.read_text())
        run_id = _make_job_run(cur, period="2026-04-01")
    conn.commit()

    with pytest.raises(psycopg2.errors.CheckViolation):
        with conn.cursor() as cur:
            cur.execute(
                """INSERT INTO cost_fact (org_id, cost_type, vendor_slice, period, state, amount_usd, run_id)
                   VALUES (9, 'vendor_saas', 'fathom', '2026-04-15', 'computed', 1.00, %s)""",
                (run_id,),
            )
    conn.rollback()


@requires_db
def test_ac1_job_run_grain_column_and_conditional_check(pre_cutover_conn):
    conn = pre_cutover_conn
    with conn.cursor() as cur:
        cur.execute(MIGRATION_0012.read_text())
    conn.commit()

    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO job_run (trigger, period, status) VALUES ('scheduled', '2026-05-01', 'succeeded') "
            "RETURNING grain"
        )
        (grain,) = cur.fetchone()
    assert grain == "month", "existing/default job_run rows backfill to grain='month'"

    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO job_run (trigger, period, status, grain) VALUES ('scheduled', '2026-05-09', "
            "'succeeded', 'day') RETURNING id"
        )
    conn.commit()

    with pytest.raises(psycopg2.errors.CheckViolation):
        with conn.cursor() as cur:
            cur.execute(
                "INSERT INTO job_run (trigger, period, status, grain) VALUES ('scheduled', '2026-05-09', "
                "'succeeded', 'month')"
            )
    conn.rollback()


@requires_db
def test_ac1_unattributed_llm_vendor_column_and_period_vendor_uniqueness(pre_cutover_conn):
    conn = pre_cutover_conn
    with conn.cursor() as cur:
        cur.execute(MIGRATION_0012.read_text())
        run_id = _make_job_run(cur, period="2026-06-01")

        cur.execute(
            "INSERT INTO unattributed_llm (period, vendor, amount_usd, run_id) VALUES "
            "('2026-06-01', 'openai', 1.00, %s)",
            (run_id,),
        )
        cur.execute(
            "INSERT INTO unattributed_llm (period, vendor, amount_usd, run_id) VALUES "
            "('2026-06-01', 'anthropic', 2.00, %s)",
            (run_id,),
        )
    conn.commit()

    with conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM unattributed_llm WHERE period = '2026-06-01'")
        (n,) = cur.fetchone()
    assert n == 2, "two different vendors for the same period must both be accepted"

    with pytest.raises(psycopg2.errors.UniqueViolation):
        with conn.cursor() as cur:
            cur.execute(
                "INSERT INTO unattributed_llm (period, vendor, amount_usd, run_id) VALUES "
                "('2026-06-01', 'openai', 9.00, %s)",
                (run_id,),
            )
    conn.rollback()


@requires_db
def test_ac1_unattributed_llm_null_vendor_upsert_is_idempotent_not_a_duplicate(pre_cutover_conn):
    """BC4 UPDATE (specs/003-daily-granularity-and-llm-vendor-split/tasks.md):
    this test originally drove `app.compute.llm_cost.upsert_unattributed_llm`
    directly as "the exact real-writer shape" for the legacy vendor=NULL
    case -- accurate at BF2's time, when that writer had not yet gained a
    required `vendor` field. BC4 has now landed and changed that writer's
    contract (`UnattributedLLM.vendor` is REQUIRED; the real writer always
    targets the `(period, vendor) WHERE vendor IS NOT NULL` arbiter going
    forward) -- see app/compute/llm_cost.py's own docstring. This test's
    actual, still-current purpose is unchanged: prove the MIGRATION's own
    two-partial-index schema design (BF2's cited deviation from plan.md's
    literal single-composite-index DDL) preserves idempotency for a
    vendor=NULL row -- so it now drives that arbiter directly via raw SQL
    (the same `ON CONFLICT (period) WHERE vendor IS NULL DO UPDATE` shape
    the pre-BC4 writer used), rather than through the now-vendor-required
    compute-layer function. The schema-level guarantee this asserts (a
    historical/legacy NULL-vendor row upserts in place, never duplicates)
    is exactly as real after BC4 as before it."""
    conn = pre_cutover_conn
    with conn.cursor() as cur:
        cur.execute(MIGRATION_0012.read_text())
        run_id = _make_job_run(cur, period="2026-07-01")
    conn.commit()

    upsert_sql = """
        INSERT INTO unattributed_llm (period, vendor, amount_usd, pct_of_llm, run_id)
        VALUES (%(period)s, NULL, %(amount_usd)s, NULL, %(run_id)s)
        ON CONFLICT (period) WHERE vendor IS NULL DO UPDATE SET
            amount_usd = EXCLUDED.amount_usd, computed_at = now()
    """
    with conn.cursor() as cur:
        cur.execute(upsert_sql, {"period": date(2026, 7, 1), "amount_usd": Decimal("1.00"), "run_id": run_id})
    conn.commit()
    with conn.cursor() as cur:
        cur.execute(upsert_sql, {"period": date(2026, 7, 1), "amount_usd": Decimal("2.00"), "run_id": run_id})
    conn.commit()

    with conn.cursor() as cur:
        cur.execute("SELECT count(*), max(amount_usd) FROM unattributed_llm WHERE period = '2026-07-01'")
        n, amount = cur.fetchone()
    assert n == 1, "re-running with vendor=NULL must update in place, not duplicate"
    assert amount == Decimal("2.00")


@requires_db
def test_ac1_llm_model_cost_line_table_created_with_expected_constraints(pre_cutover_conn):
    conn = pre_cutover_conn
    with conn.cursor() as cur:
        cur.execute(MIGRATION_0012.read_text())
        run_id = _make_job_run(cur, period="2026-08-01")

        cur.execute(
            """INSERT INTO llm_model_cost_line (run_id, period, vendor, model, amount_usd, method)
               VALUES (%s, '2026-08-05', 'anthropic', 'claude-opus-4', 5.00, 'admin_api_model')""",
            (run_id,),
        )
        cur.execute(
            """INSERT INTO llm_model_cost_line (run_id, period, vendor, model, amount_usd, method)
               VALUES (%s, '2026-08-05', 'openai', 'gpt line item', 3.00, 'admin_api_lineitem_besteffort')""",
            (run_id,),
        )
    conn.commit()

    with conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM llm_model_cost_line WHERE period = '2026-08-05'")
        (n,) = cur.fetchone()
    assert n == 2

    with pytest.raises(psycopg2.errors.CheckViolation):
        with conn.cursor() as cur:
            cur.execute(
                """INSERT INTO llm_model_cost_line (run_id, period, vendor, model, amount_usd, method)
                   VALUES (%s, '2026-08-05', 'fathom', 'x', 1.00, 'admin_api_model')""",
                (run_id,),
            )
    conn.rollback()

    with pytest.raises(psycopg2.errors.CheckViolation):
        with conn.cursor() as cur:
            cur.execute(
                """INSERT INTO llm_model_cost_line (run_id, period, vendor, model, amount_usd, method)
                   VALUES (%s, '2026-08-05', 'openai', 'x', 1.00, 'not_a_real_method')""",
                (run_id,),
            )
    conn.rollback()


# ---------------------------------------------------------------------------
# BF2 AC5 (R20): no DDL in migration 0012 touches any Sonic prod table.
# (test_app_datastore_schema.py's test_no_migration_ddl_references_sonic_prod
# already scans every migration file including this one; repeated here,
# scoped to 0012 specifically, so this module is self-contained evidence.)
# ---------------------------------------------------------------------------

def test_ac5_migration_0012_ddl_never_references_sonic_prod():
    import re

    forbidden = re.compile(r"\bsonic\.|proddashboarddatabase", re.IGNORECASE)
    ddl_only = "\n".join(
        line.split("--", 1)[0] for line in MIGRATION_0012.read_text().splitlines()
    )
    assert not forbidden.search(ddl_only), "migration 0012 must never reference Sonic prod (R20)"


def test_migration_0012_file_exists_and_is_not_held_out():
    from app.db.migrate import HELD_OUT_MIGRATIONS

    assert MIGRATION_0012.exists()
    assert MIGRATION_0012.name not in HELD_OUT_MIGRATIONS


@requires_db
def test_migration_0012_is_auto_applied_by_run_migrations_and_idempotent(pre_cutover_conn):
    """BF2 AC1: "applied by `python -m app.db.migrate` (auto-picked; not in
    HELD_OUT_MIGRATIONS)" -- proven through the real `run_migrations` entry
    point (the same function the CLI wraps), not just raw SQL execution."""
    from app.db.migrate import run_migrations

    dsn = _CONN_DSN_REGISTRY[id(pre_cutover_conn)]
    pre_cutover_conn.close()  # run_migrations opens its own connection via get_connection(dsn)

    first = run_migrations(dsn=dsn)
    assert "0012_daily_grain_and_llm_vendor_model.sql" in first

    second = run_migrations(dsn=dsn)
    assert second == [], "re-running via run_migrations must apply nothing (schema_migrations bookkeeping)"

    conn = psycopg2.connect(dsn)
    with conn.cursor() as cur:
        cur.execute("SELECT filename FROM schema_migrations WHERE filename = %s",
                    ("0012_daily_grain_and_llm_vendor_model.sql",))
        assert cur.fetchone() is not None
    conn.close()
