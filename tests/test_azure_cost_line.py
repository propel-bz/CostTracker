"""AC2 acceptance-criteria tests: `app.persistence.azure_cost_line` -- the
idempotent per-period `azure_cost_line` detail writer.

Traces: R6, R11, R13 (specs/002-azure-live-cost-source/spec.md); plan.md
Component C5; tasks.md AC2.

Live-DB tests (skipped unless a test database is available -- same
`requires_db` convention as tests/test_org_warehouse_map.py): exercise the
real `replace_period_lines` against a real `azure_cost_line` table (AF2's
migration, `0011_azure_cost_line.sql`), proving:
  1. delete-then-insert within the caller's transaction, no internal commit.
  2. re-running a period does not grow the row count (idempotent), and a
     resource dropped from this run's line list leaves no stale row.
  3. `bucket=NULL` (R3-excluded) lines round-trip correctly against AF2's
     CHECK constraint.
A pure, no-DB test proves this module never contains an `INSERT INTO
cost_fact` statement (R11 / ADR-0011), plus a whole-tree grep confirming
`INSERT INTO cost_fact` still resolves to exactly one production module.
"""
from __future__ import annotations

import pathlib
import re
from datetime import date
from decimal import Decimal

import psycopg2
import pytest

from app.compute.azure_infra_cost import AzureLineDetail
from app.persistence.azure_cost_line import replace_period_lines
from app.persistence.job_run import start_job_run
from tests.conftest import APP_DATABASE_URL, requires_db

PERIOD = date(2026, 7, 1)
REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent


def _line(
    *,
    bucket,
    resource_name="res",
    resource_group="rg",
    resource_type="Microsoft.Storage/storageAccounts",
    category="storage",
    method="computed",
    amount_usd=Decimal("1.2300"),
    note="",
) -> AzureLineDetail:
    return AzureLineDetail(
        bucket=bucket,
        resource_name=resource_name,
        resource_group=resource_group,
        resource_type=resource_type,
        category=category,
        method=method,
        amount_usd=amount_usd,
        note=note,
    )


# ---------------------------------------------------------------------------
# R11 / ADR-0011: this module must never be a second cost_fact writer.
# ---------------------------------------------------------------------------


def test_ac3_this_modules_own_sql_constants_never_target_cost_fact():
    """Direct proof against this module's own SQL, not its prose: the only
    two SQL statements this module executes (_DELETE_SQL, _INSERT_SQL) must
    target azure_cost_line only -- never cost_fact."""
    from app.persistence.azure_cost_line import _DELETE_SQL, _INSERT_SQL

    assert "cost_fact" not in _DELETE_SQL
    assert "cost_fact" not in _INSERT_SQL
    assert _DELETE_SQL.strip().startswith("DELETE FROM azure_cost_line")
    assert "INSERT INTO azure_cost_line" in _INSERT_SQL


def _is_prose_mention(line: str, match_start: int) -> bool:
    """True if an `INSERT INTO cost_fact` occurrence on this line is a prose
    citation of the grep claim itself (this codebase's own established
    convention -- see app/compute/{llm_cost,data_pipeline,storage_shared_infra,
    orchestrator}.py, whose comments/docstrings quote the literal phrase
    while explaining that the REAL writer was removed/never added, e.g.
    'so "INSERT INTO cost_fact" greps to exactly one module') rather than an
    actual executable SQL statement. A prose citation is always either a
    `#`-comment line, or the phrase is immediately preceded by a backtick or
    quote character (it is being quoted, not executed)."""
    stripped = line.strip()
    if stripped.startswith("#"):
        return True
    prefix = line[:match_start].rstrip()
    return prefix.endswith(("`", '"', "'"))


def test_ac3_insert_into_cost_fact_resolves_to_exactly_one_production_module():
    """Whole-tree grep-equivalent check (the same claim tasks.md AC2's
    acceptance criterion 3 requires): every ACTUAL (non-prose-citation)
    'INSERT INTO cost_fact' occurrence under app/ belongs to exactly one
    module -- the real cost_fact writer, app/persistence/cost_fact.py --
    and specifically NOT to this ticket's new
    app/persistence/azure_cost_line.py. Every other hit in the tree today is
    a `#`/docstring citation of this exact grep claim (pre-existing,
    verified by inspection above), not a second real writer."""
    pattern = re.compile(r"INSERT INTO cost_fact")
    hits = []
    for path in (REPO_ROOT / "app").rglob("*.py"):
        text = path.read_text()
        for line in text.splitlines():
            m = pattern.search(line)
            if m and not _is_prose_mention(line, m.start()):
                hits.append(path.relative_to(REPO_ROOT).as_posix())
                break

    assert hits == ["app/persistence/cost_fact.py"], (
        f"'INSERT INTO cost_fact' (as real SQL, not a prose citation) must resolve to "
        f"exactly one module (app/persistence/cost_fact.py); found: {hits}"
    )
    assert "app/persistence/azure_cost_line.py" not in hits


# ---------------------------------------------------------------------------
# Live-DB tests
# ---------------------------------------------------------------------------


@pytest.fixture()
def conn():
    from app.db.migrate import run_migrations

    run_migrations(dsn=APP_DATABASE_URL)
    connection = psycopg2.connect(APP_DATABASE_URL)
    with connection.cursor() as cur:
        cur.execute("DELETE FROM azure_cost_line")
        cur.execute("DELETE FROM job_run")
    connection.commit()
    yield connection
    connection.close()


def _row_count(connection, period=PERIOD) -> int:
    with connection.cursor() as cur:
        cur.execute("SELECT count(*) FROM azure_cost_line WHERE period = %s", (period,))
        (n,) = cur.fetchone()
    return n


def _rows(connection, period=PERIOD):
    with connection.cursor() as cur:
        cur.execute(
            "SELECT run_id, bucket, resource_name, resource_group, resource_type, "
            "category, method, amount_usd, note FROM azure_cost_line WHERE period = %s "
            "ORDER BY resource_name",
            (period,),
        )
        return cur.fetchall()


def _run_id(connection) -> int:
    return start_job_run(connection, trigger="manual", triggered_by="qa@example.com", period=PERIOD)


@requires_db
def test_ac1_replace_period_lines_inserts_within_callers_transaction_no_internal_commit(conn):
    """AC1: replace_period_lines must not commit itself -- a caller-side
    rollback after the call must undo everything it did."""
    run_id = _run_id(conn)
    conn.commit()  # commit the job_run row itself so it's visible below

    lines = [_line(bucket="infra_storage", resource_name="disk-a")]
    replace_period_lines(conn, run_id, PERIOD, lines)

    # Rows are visible on this same (uncommitted) connection/transaction...
    assert _row_count(conn) == 1

    conn.rollback()
    # ...but a caller-side rollback undoes them, proving no internal commit happened.
    assert _row_count(conn) == 0


@requires_db
def test_ac1_replace_period_lines_persists_after_caller_commits(conn):
    run_id = _run_id(conn)
    conn.commit()

    lines = [
        _line(bucket="infra_storage", resource_name="disk-a", amount_usd=Decimal("10.5000")),
        _line(bucket="infra_shared", resource_name="app-service-b", amount_usd=Decimal("3.0000")),
    ]
    stats = replace_period_lines(conn, run_id, PERIOD, lines)
    conn.commit()

    assert stats["inserted"] == 2
    assert _row_count(conn) == 2


@requires_db
def test_ac2_rerunning_same_period_does_not_grow_row_count(conn):
    """R13: re-running the same period twice with the same line list must
    leave the row count unchanged, not doubled."""
    run_id_1 = _run_id(conn)
    conn.commit()
    lines = [
        _line(bucket="infra_storage", resource_name="disk-a"),
        _line(bucket="infra_shared", resource_name="app-service-b"),
        _line(bucket="data_pipeline", resource_name="databricks-c"),
    ]
    replace_period_lines(conn, run_id_1, PERIOD, lines)
    conn.commit()
    count_after_run_1 = _row_count(conn)
    assert count_after_run_1 == 3

    run_id_2 = _run_id(conn)
    conn.commit()
    replace_period_lines(conn, run_id_2, PERIOD, lines)
    conn.commit()
    count_after_run_2 = _row_count(conn)

    assert count_after_run_2 == count_after_run_1 == 3, "row count grew on identical re-run"


@requires_db
def test_ac2_resource_dropped_from_this_runs_lines_leaves_no_stale_row(conn):
    """R13: a resource present in run 1 but absent from run 2's line list
    (e.g. decommissioned) must leave no stale row after run 2."""
    run_id_1 = _run_id(conn)
    conn.commit()
    run_1_lines = [
        _line(bucket="infra_storage", resource_name="disk-a"),
        _line(bucket="infra_storage", resource_name="disk-doomed"),
    ]
    replace_period_lines(conn, run_id_1, PERIOD, run_1_lines)
    conn.commit()
    assert _row_count(conn) == 2

    run_id_2 = _run_id(conn)
    conn.commit()
    run_2_lines = [_line(bucket="infra_storage", resource_name="disk-a")]  # disk-doomed is gone
    replace_period_lines(conn, run_id_2, PERIOD, run_2_lines)
    conn.commit()

    rows = _rows(conn)
    assert len(rows) == 1
    resource_names = {row[2] for row in rows}
    assert resource_names == {"disk-a"}
    assert "disk-doomed" not in resource_names


@requires_db
def test_ac4_r3_excluded_lines_persist_with_bucket_null_and_round_trip(conn):
    """DG-AZ-R3: an R3-excluded line (AzureLineDetail.bucket=None) must be
    persisted with bucket IS NULL -- proving AF2's CHECK constraint permits
    it, and that the value round-trips through the writer correctly."""
    run_id = _run_id(conn)
    conn.commit()
    lines = [
        _line(bucket="infra_shared", resource_name="app-service-b"),
        _line(
            bucket=None,  # R3-excluded Azure OpenAI / Agents-API line
            resource_name="openai-account-x",
            resource_group="rg-ai",
            resource_type="Microsoft.CognitiveServices/accounts",
            category="ai",
            method="computed",
            amount_usd=Decimal("42.5000"),
            note="R3-excluded: Azure OpenAI / AI-Foundry-Agents, captured for audit only",
        ),
    ]
    replace_period_lines(conn, run_id, PERIOD, lines)
    conn.commit()  # must not raise IntegrityError against azure_cost_line_bucket_check

    rows = {row[2]: row for row in _rows(conn)}
    excluded_row = rows["openai-account-x"]
    _run_id_col, bucket, _name, resource_group, resource_type, category, method, amount_usd, note = excluded_row
    assert bucket is None
    assert resource_group == "rg-ai"
    assert resource_type == "Microsoft.CognitiveServices/accounts"
    assert amount_usd == Decimal("42.5000")
    assert "R3-excluded" in note

    mapped_row = rows["app-service-b"]
    assert mapped_row[1] == "infra_shared"


@requires_db
def test_ac4_bucket_check_still_rejects_a_genuinely_invalid_bucket_value():
    """Sanity check that the nullable CHECK is not simply absent: a bogus
    non-NULL bucket value must still be rejected by the database, proving
    the round-trip test above is validating a real constraint, not the
    absence of one."""
    conn = psycopg2.connect(APP_DATABASE_URL)
    try:
        with conn.cursor() as cur:
            with pytest.raises(psycopg2.errors.CheckViolation):
                cur.execute(
                    "INSERT INTO azure_cost_line "
                    "(period, bucket, resource_name, resource_group, resource_type, "
                    "category, method, amount_usd, note) "
                    "VALUES (%s, 'not_a_real_bucket', 'x', 'rg', 'Microsoft.Foo/bar', "
                    "'x', 'computed', 1.0, '')",
                    (PERIOD,),
                )
    finally:
        conn.rollback()
        conn.close()


@requires_db
def test_bc3_day_grain_period_persists_and_is_idempotent_across_reruns(conn):
    """BC3 (spec 003) acceptance criterion 2: `azure_cost_line` rows written
    for a DAY (not a month-start date) carry that day as `period`, and a
    re-run for the same day is idempotent (row count does not grow).

    Uses a genuinely non-month-start date (the 15th) specifically to prove
    BF2's migration 0012 (`azure_cost_line_period_is_month_start` dropped)
    actually took effect against this real, migrated database -- a
    month-start-only PERIOD constant (as the rest of this file uses,
    inherited from 002-era tests) would not exercise that CHECK relaxation
    at all.

    NOTE on `run_id`'s own `job_run.period`: `start_job_run` does not yet
    accept a `grain` argument (threading `grain` through `start_job_run`/
    `job_run` is BC7's scope, not built yet as of this ticket) and
    `job_run.grain` defaults to `'month'`, whose CHECK
    (`job_run_period_grain_conditional`) requires a month-start `period` for
    any `grain='month'` row. So the `job_run` row backing `run_id` here is
    deliberately created with the existing month-start `PERIOD` constant
    (exactly like every other test in this file) -- `azure_cost_line.run_id`
    is a plain FK to `job_run.id` with no requirement that the two tables'
    `period` values match, so this is independent of, and does not weaken,
    the actual thing under test: `azure_cost_line.period` itself accepting
    and round-tripping a genuine non-month-start day."""
    day = date(2026, 7, 15)
    assert day.day != 1, "this test must use a genuinely non-month-start day"

    run_id_1 = _run_id(conn)
    conn.commit()
    lines = [
        _line(bucket="infra_storage", resource_name="disk-a"),
        _line(bucket="infra_shared", resource_name="app-service-b"),
        _line(bucket="data_pipeline", resource_name="databricks-c"),
    ]
    stats_1 = replace_period_lines(conn, run_id_1, day, lines)
    conn.commit()  # must NOT raise IntegrityError against a month-start CHECK -- BF2 relaxed it

    assert stats_1["inserted"] == 3
    assert _row_count(conn, day) == 3

    run_id_2 = _run_id(conn)
    conn.commit()
    stats_2 = replace_period_lines(conn, run_id_2, day, lines)
    conn.commit()

    assert stats_2["inserted"] == 3
    assert _row_count(conn, day) == 3, "re-running the same DAY period must not grow the row count"

    rows = _rows(conn, day)
    assert {row[2] for row in rows} == {"disk-a", "app-service-b", "databricks-c"}


@requires_db
def test_replace_period_lines_scopes_delete_to_the_given_period_only(conn):
    """Deleting/re-inserting one period must never touch another period's
    rows -- a correctness guard on the DELETE's WHERE clause."""
    other_period = date(2026, 8, 1)
    run_id = _run_id(conn)
    conn.commit()
    replace_period_lines(conn, run_id, PERIOD, [_line(bucket="infra_storage", resource_name="july-disk")])
    conn.commit()

    run_id_2 = start_job_run(conn, trigger="manual", triggered_by=None, period=other_period)
    conn.commit()
    replace_period_lines(conn, run_id_2, other_period, [_line(bucket="infra_storage", resource_name="aug-disk")])
    conn.commit()

    assert _row_count(conn, PERIOD) == 1
    assert _row_count(conn, other_period) == 1

    # Re-running July must not disturb August's row.
    replace_period_lines(conn, run_id, PERIOD, [_line(bucket="infra_storage", resource_name="july-disk-v2")])
    conn.commit()
    assert _row_count(conn, other_period) == 1
