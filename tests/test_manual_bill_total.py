"""T14 acceptance-criteria tests.

Run against a real, disposable Postgres instance:

    docker run -d --name trypropel-t14-test -p 5544:5432 \\
        -e POSTGRES_PASSWORD=test -e POSTGRES_DB=sonic_cost_dashboard_test \\
        postgres:16
    APP_DATABASE_URL=postgresql://postgres:test@localhost:5544/sonic_cost_dashboard_test \\
        .venv/bin/python -m pytest tests/test_manual_bill_total.py -v
"""
import os
import pathlib
import subprocess
import sys
from datetime import date
from decimal import Decimal

import pytest
import psycopg2

from app.cli.manual_bill_total import (
    ManualBillTotalInputError,
    upsert_manual_bill_total,
    validate_args,
)
from app.compute.manual_totals import fetch_manual_bill_total, resolve_category_total
from tests.conftest import requires_db

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]


# --- AC1: offline mechanism writes rows with entered_by/at/source, unique keyed ---


@requires_db
def test_cli_upsert_writes_row_with_provenance(db_conn):
    upsert_manual_bill_total(
        db_conn,
        cost_type="infra_storage",
        vendor_slice=None,
        period=date(2026, 7, 1),
        amount_usd=Decimal("4200.00"),
        entered_by="finops@example.com",
        source="Azure invoice INV-2026-07-storage.pdf",
    )
    row = fetch_manual_bill_total(db_conn, "infra_storage", None, date(2026, 7, 1))
    assert row is not None
    assert row.amount_usd == Decimal("4200.00")
    assert row.entered_by == "finops@example.com"
    assert row.source == "Azure invoice INV-2026-07-storage.pdf"
    assert row.entered_at is not None


@requires_db
def test_cli_upsert_is_idempotent_correction_not_duplicate(db_conn):
    upsert_manual_bill_total(
        db_conn, cost_type="data_pipeline", vendor_slice=None, period=date(2026, 7, 1),
        amount_usd=Decimal("900.00"), entered_by="finops@example.com", source="v1",
    )
    upsert_manual_bill_total(
        db_conn, cost_type="data_pipeline", vendor_slice=None, period=date(2026, 7, 1),
        amount_usd=Decimal("950.00"), entered_by="finops2@example.com", source="v2 (corrected)",
    )
    with db_conn.cursor() as cur:
        cur.execute(
            "SELECT count(*) FROM manual_bill_total WHERE cost_type='data_pipeline' AND period='2026-07-01'"
        )
        (count,) = cur.fetchone()
    assert count == 1, "re-entry must correct in place, not duplicate"
    row = fetch_manual_bill_total(db_conn, "data_pipeline", None, date(2026, 7, 1))
    assert row.amount_usd == Decimal("950.00")
    assert row.source == "v2 (corrected)"


@requires_db
def test_unique_constraint_rejects_duplicate_non_vendor_row_with_null_slice(db_conn):
    """Regression guard: plain Postgres UNIQUE does not treat two NULLs as equal.

    A naive UNIQUE(cost_type, vendor_slice, period) would silently allow two
    distinct rows for the same (infra_shared, NULL, period). The partial
    indexes in 0001_manual_bill_total.sql must prevent that -- verified here
    with a raw duplicate INSERT that bypasses the CLI's upsert path.
    """
    with db_conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO manual_bill_total (cost_type, vendor_slice, period, amount_usd, entered_by, source)
            VALUES ('infra_shared', NULL, '2026-07-01', 100.00, 'a@example.com', 's1')
            """
        )
    db_conn.commit()
    with pytest.raises(psycopg2.errors.UniqueViolation):
        with db_conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO manual_bill_total (cost_type, vendor_slice, period, amount_usd, entered_by, source)
                VALUES ('infra_shared', NULL, '2026-07-01', 200.00, 'b@example.com', 's2')
                """
            )
    db_conn.rollback()


@requires_db
def test_unique_constraint_allows_three_independent_vendor_slices_same_period(db_conn):
    for slice_name, amount in (("fathom", 100), ("notion", 200), ("hubspot", 300)):
        upsert_manual_bill_total(
            db_conn, cost_type="vendor_saas", vendor_slice=slice_name, period=date(2026, 7, 1),
            amount_usd=Decimal(amount), entered_by="finops@example.com", source=f"{slice_name} bill",
        )
    with db_conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM manual_bill_total WHERE cost_type='vendor_saas' AND period='2026-07-01'")
        (count,) = cur.fetchone()
    assert count == 3


def test_cli_validation_rejects_vendor_saas_without_slice():
    with pytest.raises(ManualBillTotalInputError):
        validate_args("vendor_saas", None, "100.00")


def test_cli_validation_rejects_slice_on_non_vendor_category():
    with pytest.raises(ManualBillTotalInputError):
        validate_args("infra_storage", "fathom", "100.00")


# --- AC3: enterable for ANY month, including a closed prior one, via the
# real CLI entrypoint (not just the underlying function) ---


@requires_db
def test_cli_subprocess_accepts_closed_prior_month(db_conn):
    """F5 AC3: `--period M` for a CLOSED prior month must succeed through the
    actual `python -m app.cli.manual_bill_total` entrypoint -- there is no
    "current month only" restriction anywhere in the offline path. This is
    the expected timing per ADR-0003 (bills arrive after month close).

    Exercised against a period well before "today" so it is unambiguously a
    closed prior month, not the in-progress current one.
    """
    closed_period = "2026-05"  # closed relative to any plausible "today" for this suite
    result = subprocess.run(
        [
            sys.executable, "-m", "app.cli.manual_bill_total",
            "--cost-type", "infra_shared",
            "--period", closed_period,
            "--amount-usd", "777.00",
            "--entered-by", "finops@example.com",
            "--source", "Closed-month backfill invoice",
        ],
        capture_output=True,
        text=True,
        cwd=REPO_ROOT,
        env=os.environ.copy(),
    )
    assert result.returncode == 0, f"stdout={result.stdout!r} stderr={result.stderr!r}"
    assert "manual_bill_total written" in result.stdout

    row = fetch_manual_bill_total(db_conn, "infra_shared", None, date(2026, 5, 1))
    assert row is not None, "closed-month row must be persisted, not rejected"
    assert row.amount_usd == Decimal("777.00")

    # And it is immediately gate-resolvable as Computed for that closed period
    # (AC2's presence rule applies identically regardless of how old the period is).
    state, amount = resolve_category_total(db_conn, "infra_shared", None, date(2026, 5, 1))
    assert state == "computed"
    assert amount == Decimal("777.00")


# --- AC2: presence/absence (not a default) decides Computed vs Blocked ---


@requires_db
def test_absent_total_resolves_to_blocked(db_conn):
    state, reason = resolve_category_total(db_conn, "infra_storage", None, date(2026, 8, 1))
    assert state == "blocked"
    assert "infra_storage" in reason
    assert "2026-08-01" in reason


@requires_db
def test_present_total_resolves_to_computed(db_conn):
    upsert_manual_bill_total(
        db_conn, cost_type="infra_storage", vendor_slice=None, period=date(2026, 8, 1),
        amount_usd=Decimal("5000.00"), entered_by="finops@example.com", source="Azure invoice",
    )
    state, amount = resolve_category_total(db_conn, "infra_storage", None, date(2026, 8, 1))
    assert state == "computed"
    assert amount == Decimal("5000.00")


@requires_db
def test_zero_dollar_total_is_computed_not_blocked(db_conn):
    """Guards the classic falsy-zero bug: a legitimately entered $0.00 total
    must resolve to Computed, never fall through to Blocked because 0 is
    falsy in Python. Presence of the row is what decides -- not the value.
    """
    upsert_manual_bill_total(
        db_conn, cost_type="data_pipeline", vendor_slice=None, period=date(2026, 9, 1),
        amount_usd=Decimal("0.00"), entered_by="finops@example.com", source="No pipeline spend this month",
    )
    state, amount = resolve_category_total(db_conn, "data_pipeline", None, date(2026, 9, 1))
    assert state == "computed"
    assert amount == Decimal("0.00")


@requires_db
def test_missing_one_vendor_slice_blocks_only_that_slice(db_conn):
    """Mirrors R6/T12's stated test at the T14 boundary: fetch_manual_bill_total
    is per-slice, so a missing HubSpot bill does not affect Fathom/Notion reads.
    """
    upsert_manual_bill_total(
        db_conn, cost_type="vendor_saas", vendor_slice="fathom", period=date(2026, 10, 1),
        amount_usd=Decimal("150.00"), entered_by="finops@example.com", source="Fathom invoice",
    )
    upsert_manual_bill_total(
        db_conn, cost_type="vendor_saas", vendor_slice="notion", period=date(2026, 10, 1),
        amount_usd=Decimal("250.00"), entered_by="finops@example.com", source="Notion invoice",
    )
    # hubspot deliberately not entered
    fathom_state, _ = resolve_category_total(db_conn, "vendor_saas", "fathom", date(2026, 10, 1))
    notion_state, _ = resolve_category_total(db_conn, "vendor_saas", "notion", date(2026, 10, 1))
    hubspot_state, hubspot_reason = resolve_category_total(db_conn, "vendor_saas", "hubspot", date(2026, 10, 1))
    assert fathom_state == "computed"
    assert notion_state == "computed"
    assert hubspot_state == "blocked"
    assert "hubspot" in hubspot_reason
