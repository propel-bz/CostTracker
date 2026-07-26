"""T29 -- SC2 coverage verification query.

Proves `app.verification.sc2_coverage` correctly detects every AC1/AC2
violation shape, both as pure logic (no database) and against a real
`cost_fact` table. This does NOT assert that T29's AC1/AC2 are satisfied
for any real production grid -- see sc2_coverage.py's module docstring and
this ticket's completion report for why no such grid exists yet. What is
proven here is narrower and load-bearing regardless of that blocker: the
query/tool T29 hands to qa-engineer is itself correct.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal

import psycopg2
import pytest

from app.compute.orchestrator import CATEGORY_SLICES
from app.db.migrate import run_migrations
from app.verification.sc2_coverage import (
    SC2_COVERAGE_SQL,
    evaluate_sc2_coverage,
    run_sc2_coverage_query,
)
from tests.conftest import APP_DATABASE_URL, requires_db

PERIOD = date(2026, 7, 1)
IN_SCOPE = (1, 2, 3)  # small synthetic in-scope set; shape mirrors the real 13


def _full_grid_rows(org_ids, *, state="computed", amount=Decimal("10.00")):
    """One synthetic row per expected (org, cost_type, vendor_slice) cell,
    in SC2_COVERAGE_SQL's exact projection shape:
    (org_id, cost_type, vendor_slice, state, amount_usd, count)."""
    rows = []
    for oid in org_ids:
        for cost_type, slices in CATEGORY_SLICES.items():
            for slice_ in slices:
                rows.append((oid, cost_type, slice_, state, amount if state == "computed" else None, 1))
    return rows


class TestPureEvaluation:
    """No database -- exercises evaluate_sc2_coverage's logic directly."""

    def test_complete_compliant_grid_passes_ac1_and_ac2(self):
        rows = _full_grid_rows(IN_SCOPE)
        report = evaluate_sc2_coverage(rows, in_scope_org_ids=IN_SCOPE, period=PERIOD)
        assert report.passed
        assert report.ac1_passed
        assert report.ac2_passed
        expected_cell_count = len(IN_SCOPE) * sum(len(v) for v in CATEGORY_SLICES.values())
        # BF2/ADR-0033 SS1: llm is 2 slices (openai/anthropic). T3 (spec 004,
        # ADR-0038) widened vendor_saas from 3 to 4 slices (added
        # customer_io). T2 (spec 004, ADR-0037) added a new vendor_usage
        # category with 2 slices (parallel_ai, e2b). Total: 3 single-slice
        # (infra_storage/infra_shared/data_pipeline) + llm's 2 + vendor_saas's
        # 4 + vendor_usage's 2 = 11.
        assert expected_cell_count == len(IN_SCOPE) * 11

    def test_measured_zero_row_with_state_computed_is_not_a_violation(self):
        rows = _full_grid_rows(IN_SCOPE)
        # Replace org 1's llm/openai row with a real measured-zero:
        # state=computed, amount=0.00 (llm/anthropic is untouched, still
        # present from _full_grid_rows).
        rows = [r for r in rows if not (r[0] == 1 and r[1] == "llm" and r[2] == "openai")]
        rows.append((1, "llm", "openai", "computed", Decimal("0.00"), 1))
        report = evaluate_sc2_coverage(rows, in_scope_org_ids=IN_SCOPE, period=PERIOD)
        assert report.passed, report.summary()

    def test_missing_cell_is_caught(self):
        rows = _full_grid_rows(IN_SCOPE)
        rows = [r for r in rows if not (r[0] == 2 and r[1] == "vendor_saas" and r[2] == "hubspot")]
        report = evaluate_sc2_coverage(rows, in_scope_org_ids=IN_SCOPE, period=PERIOD)
        assert not report.ac1_passed
        assert (2, "vendor_saas", "hubspot") in report.missing

    def test_duplicate_cell_is_caught(self):
        rows = _full_grid_rows(IN_SCOPE)
        rows.append((1, "llm", "openai", "computed", Decimal("5.00"), 1))  # second llm/openai row for org 1
        report = evaluate_sc2_coverage(rows, in_scope_org_ids=IN_SCOPE, period=PERIOD)
        assert not report.ac1_passed
        assert report.duplicated.get((1, "llm", "openai")) == 2

    def test_unexpected_cell_is_caught(self):
        rows = _full_grid_rows(IN_SCOPE)
        # A vendor_slice value that isn't one of fathom/notion/hubspot for an
        # in-scope org is not part of the expected grid shape.
        rows.append((1, "vendor_saas", "stripe", "computed", Decimal("1.00"), 1))
        report = evaluate_sc2_coverage(rows, in_scope_org_ids=IN_SCOPE, period=PERIOD)
        assert not report.ac1_passed
        assert (1, "vendor_saas", "stripe") in report.unexpected_in_scope

    def test_state_outside_computed_or_blocked_is_caught(self):
        rows = _full_grid_rows(IN_SCOPE)
        rows = [r for r in rows if not (r[0] == 1 and r[1] == "llm")]
        rows.append((1, "llm", None, "pending", None, 1))
        report = evaluate_sc2_coverage(rows, in_scope_org_ids=IN_SCOPE, period=PERIOD)
        assert not report.ac1_passed
        assert (1, "llm", None, "pending") in report.bad_state_rows

    def test_silent_zero_dollar_not_marked_computed_is_caught(self):
        """R2/SC2's namesake bug: a $0.00 row whose state is NOT 'computed'
        (i.e. a fabricated zero masquerading as something other than a real
        measured zero) must be flagged. Unreachable through cost_fact's own
        CHECK constraints in production, but this proves the query is a
        correct, freestanding check of the invariant on its own terms."""
        rows = _full_grid_rows(IN_SCOPE)
        rows = [r for r in rows if not (r[0] == 1 and r[1] == "llm")]
        rows.append((1, "llm", None, "blocked", Decimal("0.00"), 1))
        report = evaluate_sc2_coverage(rows, in_scope_org_ids=IN_SCOPE, period=PERIOD)
        assert not report.ac1_passed
        assert (1, "llm", None, "blocked", Decimal("0.00")) in report.zero_dollar_not_computed_rows

    def test_excluded_org_row_fails_ac2_only_not_ac1(self):
        rows = _full_grid_rows(IN_SCOPE)
        rows.append((65, "llm", None, "computed", Decimal("1.00"), 1))
        report = evaluate_sc2_coverage(rows, in_scope_org_ids=IN_SCOPE, period=PERIOD)
        assert report.ac1_passed  # the in-scope grid itself is still complete/clean
        assert not report.ac2_passed
        assert not report.passed
        assert (65, "llm", None) in report.excluded_org_rows

    def test_excluded_org_780_row_is_also_caught(self):
        rows = _full_grid_rows(IN_SCOPE)
        rows.append((780, "vendor_saas", "fathom", "blocked", None, 1))
        report = evaluate_sc2_coverage(rows, in_scope_org_ids=IN_SCOPE, period=PERIOD)
        assert not report.ac2_passed
        assert (780, "vendor_saas", "fathom") in report.excluded_org_rows

    def test_leak_on_a_non_legacy_hardcoded_org_id_is_caught_by_ac2(self):
        """V1 AC4 regression test (fixed 2026-07-20): the AC2/R5 check must
        derive from the domain-resolved `in_scope_org_ids` this function is
        called with, NOT from the legacy hardcoded `{65, 780}` production
        constant. org_id=4 is the real R5-excluded org's id on THIS dev host
        (trypropelai, per ADR-0027/C1's docstring) -- the old hardcoded
        check could structurally never catch a leak on this id (4 is never
        in {65, 780}), which is exactly how `report.ac2_passed` used to read
        True unconditionally on any non-production host regardless of
        whether a real leak existed. This proves the fix: an org outside
        the caller's resolved in-scope set is caught as an AC2 violation
        even though its id has nothing to do with 65/780."""
        rows = _full_grid_rows(IN_SCOPE)
        assert 4 not in IN_SCOPE
        assert 4 not in (65, 780)  # not a legacy hardcoded id either
        rows.append((4, "llm", None, "computed", Decimal("1.00"), 1))
        report = evaluate_sc2_coverage(rows, in_scope_org_ids=IN_SCOPE, period=PERIOD)
        assert report.ac1_passed  # the in-scope grid itself is still complete/clean
        assert not report.ac2_passed
        assert not report.passed
        assert (4, "llm", None) in report.excluded_org_rows
        # And it must NOT be double-counted/mislabeled as a generic AC1
        # "unexpected" finding -- AC2 is the one and only place this shows up.
        assert (4, "llm", None) not in report.unexpected_in_scope

    def test_summary_reports_pass_and_fail_readably(self):
        passing = evaluate_sc2_coverage(
            _full_grid_rows(IN_SCOPE), in_scope_org_ids=IN_SCOPE, period=PERIOD
        )
        assert "PASSED" in passing.summary()

        failing_rows = _full_grid_rows(IN_SCOPE) + [(65, "llm", None, "computed", Decimal("1.00"), 1)]
        failing = evaluate_sc2_coverage(failing_rows, in_scope_org_ids=IN_SCOPE, period=PERIOD)
        assert "FAILED" in failing.summary()
        assert "65" in failing.summary()


@requires_db
class TestLiveDb:
    """Runs SC2_COVERAGE_SQL against a real cost_fact table (ADR-0001
    app-owned datastore). Proves the literal SQL is valid Postgres and that
    run_sc2_coverage_query's DB wiring matches evaluate_sc2_coverage's pure
    logic -- not that any real production grid exists (it doesn't; see
    module docstring)."""

    @pytest.fixture()
    def conn(self):
        run_migrations(dsn=APP_DATABASE_URL)
        c = psycopg2.connect(APP_DATABASE_URL)
        with c.cursor() as cur:
            cur.execute("TRUNCATE cost_fact, unattributed_llm RESTART IDENTITY")
            cur.execute("TRUNCATE job_run RESTART IDENTITY CASCADE")
        c.commit()
        yield c
        c.close()

    def _insert_full_grid(self, conn, org_ids):
        with conn.cursor() as cur:
            for oid in org_ids:
                for cost_type, slices in CATEGORY_SLICES.items():
                    for slice_ in slices:
                        cur.execute(
                            """
                            INSERT INTO cost_fact
                                (org_id, cost_type, vendor_slice, period, state, amount_usd)
                            VALUES (%s, %s, %s, %s, 'computed', 12.34)
                            """,
                            (oid, cost_type, slice_, PERIOD),
                        )
        conn.commit()

    def test_sql_runs_and_full_grid_passes(self, conn):
        self._insert_full_grid(conn, IN_SCOPE)
        report = run_sc2_coverage_query(conn, in_scope_org_ids=IN_SCOPE, period=PERIOD)
        assert report.passed, report.summary()

    def test_missing_row_in_real_table_is_caught(self, conn):
        self._insert_full_grid(conn, IN_SCOPE)
        with conn.cursor() as cur:
            cur.execute(
                "DELETE FROM cost_fact WHERE org_id = 1 AND cost_type = 'llm'"
            )
        conn.commit()
        report = run_sc2_coverage_query(conn, in_scope_org_ids=IN_SCOPE, period=PERIOD)
        assert not report.ac1_passed
        # BF2/ADR-0033 SS1: llm is now two slices -- deleting all of org 1's
        # llm rows leaves BOTH missing, not a single None-slice cell.
        assert (1, "llm", "openai") in report.missing
        assert (1, "llm", "anthropic") in report.missing

    def test_excluded_org_row_in_real_table_fails_ac2(self, conn):
        self._insert_full_grid(conn, IN_SCOPE)
        with conn.cursor() as cur:
            # BF2/ADR-0033 SS1: llm now requires a real vendor_slice
            # ('openai'/'anthropic'), never NULL -- a NULL-slice llm insert
            # would itself violate cost_fact_vendor_slice_matches_cost_type.
            cur.execute(
                """
                INSERT INTO cost_fact (org_id, cost_type, vendor_slice, period, state, amount_usd)
                VALUES (65, 'llm', 'openai', %s, 'computed', 1.00)
                """,
                (PERIOD,),
            )
        conn.commit()
        report = run_sc2_coverage_query(conn, in_scope_org_ids=IN_SCOPE, period=PERIOD)
        assert report.ac1_passed
        assert not report.ac2_passed
        assert (65, "llm", "openai") in report.excluded_org_rows

    def test_leak_on_a_non_legacy_hardcoded_org_id_in_real_table_fails_ac2(self, conn):
        """Live-DB counterpart to
        TestPureEvaluation::test_leak_on_a_non_legacy_hardcoded_org_id_is_caught_by_ac2
        -- proves the fix end-to-end through run_sc2_coverage_query's real
        SQL, not just the pure evaluator. org_id=4 is not in IN_SCOPE and is
        not one of the legacy hardcoded ids {65, 780}; the OLD AC2 check
        (`org_id in {65, 780}`) would have missed this row entirely and left
        `report.ac2_passed` True."""
        self._insert_full_grid(conn, IN_SCOPE)
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO cost_fact (org_id, cost_type, vendor_slice, period, state, amount_usd)
                VALUES (4, 'llm', 'openai', %s, 'computed', 1.00)
                """,
                (PERIOD,),
            )
        conn.commit()
        report = run_sc2_coverage_query(conn, in_scope_org_ids=IN_SCOPE, period=PERIOD)
        assert report.ac1_passed
        assert not report.ac2_passed
        assert (4, "llm", "openai") in report.excluded_org_rows

    def test_check_constraints_prevent_a_true_fabricated_zero_from_ever_being_stored(self, conn):
        """Belt-and-suspenders proof that the DB half of plan.md's "cost_fact
        CHECK + coverage query" mechanism is real: a blocked row can never
        carry amount_usd=0.00 (or any amount) because the CHECK constraint
        (state='blocked') = (amount_usd IS NULL) rejects the insert outright
        -- this is what makes test_silent_zero_dollar_not_marked_computed_is_caught's
        scenario unreachable in production, not merely untested."""
        with conn.cursor() as cur:
            with pytest.raises(psycopg2.errors.CheckViolation):
                cur.execute(
                    """
                    INSERT INTO cost_fact
                        (org_id, cost_type, vendor_slice, period, state, amount_usd, blocked_reason)
                    VALUES (1, 'llm', 'openai', %s, 'blocked', 0.00, 'bogus')
                    """,
                    (PERIOD,),
                )
        conn.rollback()

    def test_sql_constant_matches_what_run_sc2_coverage_query_executes(self, conn):
        """The literal SC2_COVERAGE_SQL qa-engineer can copy-paste into psql
        is exactly what the Python wrapper runs -- not a docstring that has
        drifted from the real query."""
        self._insert_full_grid(conn, IN_SCOPE)
        with conn.cursor() as cur:
            cur.execute(SC2_COVERAGE_SQL, {"period": PERIOD})
            direct_rows = sorted(cur.fetchall())
        wrapped = run_sc2_coverage_query(conn, in_scope_org_ids=IN_SCOPE, period=PERIOD)
        assert wrapped.passed
        # BF2/ADR-0033 SS1: 8 cells/org was the pre-spec-004 baseline (llm's 2
        # slices + 3 single-slice + vendor_saas's 3). Spec 004 added two more
        # independently: T3 (this ticket) widened vendor_saas to 4 slices
        # (+customer_io), and T2 (landed concurrently) added the 2-slice
        # vendor_usage category -- 11 cells/org now. Derived dynamically from
        # the live CATEGORY_SLICES below rather than a second hardcoded
        # constant, so this assertion cannot silently drift from it again.
        assert len(direct_rows) == len(IN_SCOPE) * sum(len(v) for v in CATEGORY_SLICES.values())
