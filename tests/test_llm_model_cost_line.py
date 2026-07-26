"""BC5 acceptance-criteria tests: `app.persistence.llm_model_cost_line` -- the
idempotent per-(period, vendor) `llm_model_cost_line` detail writer.

Traces: R15, R16, R17, R19 (specs/003-daily-granularity-and-llm-vendor-split/
spec.md); plan.md Data Model Changes item 5; ADR-0033 SS2; tasks.md BC5.

Mirrors tests/test_azure_cost_line.py's structure/conventions closely:

Live-DB tests (skipped unless an isolated test database is available -- same
`requires_db` convention as tests/test_azure_cost_line.py, backed by
tests/conftest.py's ephemeral-container fixture, NEVER the shared/standing
`APP_DATABASE_URL` app datastore, per INC-001): exercise the real
`replace_period_vendor_lines` against a real `llm_model_cost_line` table
(BF2's migration, `0012_daily_grain_and_llm_vendor_model.sql`), proving:
  1. delete-then-insert within the caller's transaction, no internal commit.
  2. re-running the same (period, vendor) does not grow the row count
     (idempotent, R3), and a model dropped from this run's line list leaves
     no stale row.
  3. the DELETE is scoped to (period, vendor) only -- another vendor's rows
     for the same day, and another day's rows, are left untouched.
  4. `method` round-trips and distinguishes Anthropic's `admin_api_model`
     from OpenAI's `admin_api_lineitem_besteffort` (AC3), and the DB CHECK
     still rejects an invalid method/vendor value.
A pure, no-DB test proves this module never contains an `INSERT INTO
cost_fact` statement (R19 / ADR-0011), plus a whole-tree grep confirming
`INSERT INTO cost_fact` still resolves to exactly one production module.
"""
from __future__ import annotations

import pathlib
import re
from datetime import date
from decimal import Decimal

import psycopg2
import pytest

from app.persistence.job_run import start_job_run
from app.persistence.llm_model_cost_line import (
    LLMModelCostLine,
    LLMModelCostLineValidationError,
    replace_period_vendor_lines,
)
from tests.conftest import APP_DATABASE_URL, requires_db

# `job_run.period` for the parent job_run row this module's `run_id` FK
# points at (kept month-start so `start_job_run`'s default grain='month'
# CHECK is satisfied without needing BC7's not-yet-built grain threading --
# see tests/test_migration_0012.py::test_ac1_llm_model_cost_line_table_created_
# with_expected_constraints, which establishes this exact same convention:
# job_run's own period need not match the day period the detail rows carry,
# there is no invariant tying them together for this table (unlike
# cost_fact's ADR-0022 period-match rule, which is BC6/orchestrator's
# concern, not this persistence module's).
JOB_RUN_PERIOD = date(2026, 8, 1)

# The actual day period `llm_model_cost_line` rows carry -- deliberately NOT
# month-start, proving this table's real day-grain shape (ADR-0033 SS2),
# not just a month-start coincidence.
PERIOD = date(2026, 8, 5)

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent


def _line(
    *,
    model="claude-opus-4",
    amount_usd=Decimal("1.2300"),
    method="admin_api_model",
    note="",
) -> LLMModelCostLine:
    return LLMModelCostLine(model=model, amount_usd=amount_usd, method=method, note=note)


# ---------------------------------------------------------------------------
# R19 / ADR-0011: this module must never be a second cost_fact writer.
# ---------------------------------------------------------------------------


def test_bc5_this_modules_own_sql_constants_never_target_cost_fact():
    """Direct proof against this module's own SQL, not its prose: the only
    two SQL statements this module executes (_DELETE_SQL, _INSERT_SQL) must
    target llm_model_cost_line only -- never cost_fact."""
    from app.persistence.llm_model_cost_line import _DELETE_SQL, _INSERT_SQL

    assert "cost_fact" not in _DELETE_SQL
    assert "cost_fact" not in _INSERT_SQL
    assert _DELETE_SQL.strip().startswith("DELETE FROM llm_model_cost_line")
    assert "INSERT INTO llm_model_cost_line" in _INSERT_SQL


def _is_prose_mention(line: str, match_start: int) -> bool:
    """True if an `INSERT INTO cost_fact` occurrence on this line is a prose
    citation of the grep claim itself (this codebase's established
    convention, see tests/test_azure_cost_line.py's identical helper) rather
    than an actual executable SQL statement. A prose citation is always
    either a `#`-comment line, or the phrase is immediately preceded by a
    backtick or quote character (it is being quoted, not executed)."""
    stripped = line.strip()
    if stripped.startswith("#"):
        return True
    prefix = line[:match_start].rstrip()
    return prefix.endswith(("`", '"', "'"))


def test_bc5_insert_into_cost_fact_resolves_to_exactly_one_production_module():
    """Whole-tree grep-equivalent check (the same claim tasks.md BC5's
    acceptance criterion 2 requires): every ACTUAL (non-prose-citation)
    'INSERT INTO cost_fact' occurrence under app/ belongs to exactly one
    module -- the real cost_fact writer, app/persistence/cost_fact.py --
    and specifically NOT to this ticket's new
    app/persistence/llm_model_cost_line.py."""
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
    assert "app/persistence/llm_model_cost_line.py" not in hits


# ---------------------------------------------------------------------------
# Pure validation tests (no DB required).
# ---------------------------------------------------------------------------


def test_invalid_method_rejected_at_construction():
    with pytest.raises(LLMModelCostLineValidationError):
        LLMModelCostLine(model="x", amount_usd=Decimal("1.00"), method="not_a_real_method")


def test_valid_methods_distinguish_anthropic_from_openai_confidence():
    """AC3: the two allowed methods are exactly the Anthropic high-confidence
    marker and the OpenAI best-effort marker -- never a third, blended value."""
    from app.persistence.llm_model_cost_line import VALID_METHODS

    assert VALID_METHODS == ("admin_api_model", "admin_api_lineitem_besteffort")


# ---------------------------------------------------------------------------
# Live-DB tests
# ---------------------------------------------------------------------------


@pytest.fixture()
def conn():
    from app.db.migrate import run_migrations

    run_migrations(dsn=APP_DATABASE_URL)
    connection = psycopg2.connect(APP_DATABASE_URL)
    with connection.cursor() as cur:
        cur.execute("DELETE FROM llm_model_cost_line")
        cur.execute("DELETE FROM job_run")
    connection.commit()
    yield connection
    connection.close()


def _row_count(connection, period=PERIOD, vendor=None) -> int:
    with connection.cursor() as cur:
        if vendor is None:
            cur.execute("SELECT count(*) FROM llm_model_cost_line WHERE period = %s", (period,))
        else:
            cur.execute(
                "SELECT count(*) FROM llm_model_cost_line WHERE period = %s AND vendor = %s",
                (period, vendor),
            )
        (n,) = cur.fetchone()
    return n


def _rows(connection, period=PERIOD, vendor="anthropic"):
    with connection.cursor() as cur:
        cur.execute(
            "SELECT run_id, vendor, model, amount_usd, method, note FROM llm_model_cost_line "
            "WHERE period = %s AND vendor = %s ORDER BY model",
            (period, vendor),
        )
        return cur.fetchall()


def _run_id(connection) -> int:
    return start_job_run(
        connection, trigger="manual", triggered_by="qa@example.com", period=JOB_RUN_PERIOD
    )


@requires_db
def test_ac1_replace_period_vendor_lines_inserts_within_callers_transaction_no_internal_commit(conn):
    """AC1: replace_period_vendor_lines must not commit itself -- a
    caller-side rollback after the call must undo everything it did."""
    run_id = _run_id(conn)
    conn.commit()  # commit the job_run row itself so it's visible below

    lines = [_line(model="claude-opus-4")]
    replace_period_vendor_lines(conn, run_id, PERIOD, "anthropic", lines)

    # Rows are visible on this same (uncommitted) connection/transaction...
    assert _row_count(conn, vendor="anthropic") == 1

    conn.rollback()
    # ...but a caller-side rollback undoes them, proving no internal commit happened.
    assert _row_count(conn, vendor="anthropic") == 0


@requires_db
def test_ac1_replace_period_vendor_lines_persists_after_caller_commits(conn):
    run_id = _run_id(conn)
    conn.commit()

    lines = [
        _line(model="claude-opus-4", amount_usd=Decimal("10.5000")),
        _line(model="claude-sonnet-4", amount_usd=Decimal("3.0000")),
    ]
    stats = replace_period_vendor_lines(conn, run_id, PERIOD, "anthropic", lines)
    conn.commit()

    assert stats["inserted"] == 2
    assert _row_count(conn, vendor="anthropic") == 2


@requires_db
def test_ac1_rerunning_same_period_vendor_does_not_grow_row_count(conn):
    """R3: re-running the same (period, vendor) twice with the same line list
    must leave the row count unchanged, not doubled."""
    run_id_1 = _run_id(conn)
    conn.commit()
    lines = [
        _line(model="claude-opus-4"),
        _line(model="claude-sonnet-4"),
        _line(model="claude-haiku-4"),
    ]
    replace_period_vendor_lines(conn, run_id_1, PERIOD, "anthropic", lines)
    conn.commit()
    count_after_run_1 = _row_count(conn, vendor="anthropic")
    assert count_after_run_1 == 3

    run_id_2 = _run_id(conn)
    conn.commit()
    replace_period_vendor_lines(conn, run_id_2, PERIOD, "anthropic", lines)
    conn.commit()
    count_after_run_2 = _row_count(conn, vendor="anthropic")

    assert count_after_run_2 == count_after_run_1 == 3, "row count grew on identical re-run"


@requires_db
def test_ac1_model_dropped_from_this_runs_lines_leaves_no_stale_row(conn):
    """R3: a model present in run 1 but absent from run 2's line list (e.g.
    no spend that model that day) must leave no stale row after run 2."""
    run_id_1 = _run_id(conn)
    conn.commit()
    run_1_lines = [
        _line(model="claude-opus-4"),
        _line(model="claude-instant-doomed"),
    ]
    replace_period_vendor_lines(conn, run_id_1, PERIOD, "anthropic", run_1_lines)
    conn.commit()
    assert _row_count(conn, vendor="anthropic") == 2

    run_id_2 = _run_id(conn)
    conn.commit()
    run_2_lines = [_line(model="claude-opus-4")]  # claude-instant-doomed is gone
    replace_period_vendor_lines(conn, run_id_2, PERIOD, "anthropic", run_2_lines)
    conn.commit()

    rows = _rows(conn, vendor="anthropic")
    assert len(rows) == 1
    models = {row[2] for row in rows}
    assert models == {"claude-opus-4"}
    assert "claude-instant-doomed" not in models


@requires_db
def test_delete_scopes_to_the_given_period_and_vendor_only(conn):
    """Deleting/re-inserting one (period, vendor) must never touch another
    vendor's rows for the same day, nor another day's rows for the same
    vendor -- a correctness guard on the DELETE's WHERE clause (this table's
    key dimension beyond azure_cost_line's single-dimension `period` scope)."""
    run_id = _run_id(conn)
    conn.commit()

    replace_period_vendor_lines(
        conn, run_id, PERIOD, "anthropic", [_line(model="claude-opus-4")]
    )
    replace_period_vendor_lines(
        conn,
        run_id,
        PERIOD,
        "openai",
        [LLMModelCostLine(model="gpt line item", amount_usd=Decimal("2.00"), method="admin_api_lineitem_besteffort")],
    )
    other_period = date(2026, 8, 6)
    replace_period_vendor_lines(
        conn, run_id, other_period, "anthropic", [_line(model="claude-opus-4-next-day")]
    )
    conn.commit()

    assert _row_count(conn, PERIOD, vendor="anthropic") == 1
    assert _row_count(conn, PERIOD, vendor="openai") == 1
    assert _row_count(conn, other_period, vendor="anthropic") == 1

    # Re-running anthropic for PERIOD must not disturb openai's PERIOD row or
    # anthropic's other_period row.
    replace_period_vendor_lines(
        conn, run_id, PERIOD, "anthropic", [_line(model="claude-opus-4-v2")]
    )
    conn.commit()
    assert _row_count(conn, PERIOD, vendor="openai") == 1
    assert _row_count(conn, other_period, vendor="anthropic") == 1
    anthropic_rows = _rows(conn, PERIOD, vendor="anthropic")
    assert [row[2] for row in anthropic_rows] == ["claude-opus-4-v2"]


@requires_db
def test_ac3_method_round_trips_and_distinguishes_anthropic_from_openai(conn):
    """AC3: method must be stored and round-tripped distinctly per vendor --
    Anthropic's high-confidence 'admin_api_model' vs OpenAI's best-effort
    'admin_api_lineitem_besteffort' -- never collapsed to one value."""
    run_id = _run_id(conn)
    conn.commit()

    replace_period_vendor_lines(
        conn, run_id, PERIOD, "anthropic",
        [_line(model="claude-opus-4", method="admin_api_model")],
    )
    replace_period_vendor_lines(
        conn, run_id, PERIOD, "openai",
        [LLMModelCostLine(
            model="gpt-4o completion tokens",
            amount_usd=Decimal("7.5000"),
            method="admin_api_lineitem_besteffort",
        )],
    )
    conn.commit()

    anthropic_rows = _rows(conn, PERIOD, vendor="anthropic")
    openai_rows = _rows(conn, PERIOD, vendor="openai")
    assert anthropic_rows[0][4] == "admin_api_model"
    assert openai_rows[0][4] == "admin_api_lineitem_besteffort"
    assert anthropic_rows[0][4] != openai_rows[0][4]


@requires_db
def test_ac3_db_check_still_rejects_an_invalid_method_value():
    """Sanity check that the DB CHECK is not simply absent: a bogus method
    value must still be rejected, proving the round-trip test above is
    validating a real constraint, not the absence of one."""
    conn = psycopg2.connect(APP_DATABASE_URL)
    try:
        with conn.cursor() as cur:
            with pytest.raises(psycopg2.errors.CheckViolation):
                cur.execute(
                    "INSERT INTO llm_model_cost_line "
                    "(period, vendor, model, amount_usd, method) "
                    "VALUES (%s, 'openai', 'x', 1.00, 'not_a_real_method')",
                    (PERIOD,),
                )
    finally:
        conn.rollback()
        conn.close()


@requires_db
def test_replace_period_vendor_lines_rejects_an_invalid_vendor_before_touching_the_db(conn):
    """The Python-side vendor check (first line of defense, mirroring
    records.py's discipline) must reject an invalid vendor before any SQL
    runs -- proven by the row count staying at zero after the call raises."""
    run_id = _run_id(conn)
    conn.commit()

    with pytest.raises(LLMModelCostLineValidationError):
        replace_period_vendor_lines(conn, run_id, PERIOD, "fathom", [_line()])
    conn.rollback()
    assert _row_count(conn, PERIOD, vendor="fathom") == 0
