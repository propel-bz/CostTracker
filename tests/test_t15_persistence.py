"""Tests for T15: idempotent upsert persistence + job_run recording.

Two groups:
  - CostFactRecordValidationTests: pure Python, no database, always run.
  - Live-DB tests (skipped unless APP_DATABASE_URL is set and reachable):
    exercise the actual upsert + job_run behaviour against a real Postgres,
    per T15 AC1-AC3 and R3's/R12's stated tests in spec.md.

Run against a disposable Postgres, e.g.:
    docker run --rm -d --name t15-test-db -e POSTGRES_PASSWORD=test \\
        -e POSTGRES_DB=t15_test -p 5433:5432 postgres:16
    APP_DATABASE_URL=postgresql://postgres:test@localhost:5433/t15_test \\
        python -m unittest tests.test_t15_persistence -v
"""
from __future__ import annotations

import os
import unittest
from datetime import date
from decimal import Decimal

try:
    import psycopg2
except ImportError:  # pragma: no cover
    psycopg2 = None

from app.persistence.records import CostFactRecord, CostFactValidationError

DSN = os.environ.get("APP_DATABASE_URL")

# BF2 (spec 003, ADR-0031/ADR-0033): migration 0012 + records.py now require
# every `llm` CostFactRecord to carry `vendor_slice in ('openai', 'anthropic')`
# (CATEGORY_SLICES['llm'] changed from `(None,)`). `build_default_cells`'s
# real `llm` CellSpec still declares `vendor_slices=(None,)` and
# `_llm_cell_producer` still emits NULL-slice records -- rewiring that is
# BC4/BC6's job (a real per-vendor Admin-API/Langfuse-share split), not
# BF2's, and BC4 is itself blocked on the unresolved DG-LLM-A2 decision gate.
# Until BC4/BC6 land, any real `run_orchestrator` call that exercises the
# `llm` cell raises `CostFactValidationError` UNCAUGHT (see
# `app.compute.orchestrator.CATEGORY_SLICES`'s own docstring and
# `tests/test_orchestrator.py`'s identical marker for the exact mechanism).
# Verified empirically while implementing BF2 -- see BF2's completion
# report. Tests below decorated with this reason exercise the REAL,
# unmodified llm wiring end-to-end and cannot be fixed at the test level
# without either reverting BF2's validation (defeats the ticket) or building
# BC4/BC6 (out of BF2's scope, and blocked).
BF2_LLM_PRODUCER_NOT_YET_REWIRED = (
    "known BF2->BC4/BC6 sequencing gap: build_default_cells's llm CellSpec / "
    "_llm_cell_producer still emit vendor_slice=None, which migration 0012 + "
    "records.py (BF2) now reject in Python before the DB -- raises "
    "CostFactValidationError uncaught (via _blocked_fallback) until BC4/BC6 "
    "rewire the llm producer to emit real per-vendor slices. See BF2's "
    "completion report."
)


def _db_available() -> bool:
    if psycopg2 is None or not DSN:
        return False
    try:
        conn = psycopg2.connect(DSN)
        conn.close()
        return True
    except Exception:
        return False


DB_AVAILABLE = _db_available()


class CostFactRecordValidationTests(unittest.TestCase):
    """No database required -- pure validation of the C4 record contract."""

    PERIOD = date(2026, 7, 1)

    def test_computed_record_requires_amount(self):
        # BF2/ADR-0033 SS1: llm always needs a real vendor_slice now -- give
        # it a valid one so this test isolates the amount-required concern,
        # not vendor_slice validation (a separate, already-covered concern).
        with self.assertRaises(CostFactValidationError):
            CostFactRecord(org_id=1, cost_type="llm", vendor_slice="openai", period=self.PERIOD, state="computed")

    def test_blocked_record_rejects_amount(self):
        with self.assertRaises(CostFactValidationError):
            CostFactRecord(
                org_id=1, cost_type="llm", vendor_slice="openai", period=self.PERIOD, state="blocked",
                amount_usd=Decimal("0.00"), blocked_reason="x",
            )

    def test_blocked_record_requires_reason(self):
        with self.assertRaises(CostFactValidationError):
            CostFactRecord(org_id=1, cost_type="llm", vendor_slice="openai", period=self.PERIOD, state="blocked")

    def test_vendor_saas_requires_vendor_slice(self):
        with self.assertRaises(CostFactValidationError):
            CostFactRecord(
                org_id=1, cost_type="vendor_saas", period=self.PERIOD, state="computed",
                amount_usd=Decimal("1.00"),
            )

    def test_llm_requires_vendor_slice(self):
        """BF2/ADR-0033 SS1: llm is now ALWAYS per-vendor-sliced -- a
        NULL-slice llm record (the pre-BF2 shape) must be rejected, mirroring
        `test_vendor_saas_requires_vendor_slice` above."""
        with self.assertRaises(CostFactValidationError):
            CostFactRecord(
                org_id=1, cost_type="llm", period=self.PERIOD, state="computed",
                amount_usd=Decimal("1.00"),
            )

    def test_non_vendor_rejects_vendor_slice(self):
        with self.assertRaises(CostFactValidationError):
            CostFactRecord(
                org_id=1, cost_type="infra_storage", vendor_slice="fathom", period=self.PERIOD,
                state="computed", amount_usd=Decimal("1.00"),
            )

    def test_llm_rejects_a_vendor_saas_domain_slice(self):
        """BF2/ADR-0033 SS1: llm's slice domain is {openai, anthropic}, not
        vendor_saas's {fathom, notion, hubspot} -- a cross-domain slice must
        still raise, not just a missing one."""
        with self.assertRaises(CostFactValidationError):
            CostFactRecord(
                org_id=1, cost_type="llm", vendor_slice="fathom", period=self.PERIOD,
                state="computed", amount_usd=Decimal("1.00"),
            )

    def test_vendor_saas_period_must_be_month_start(self):
        """vendor_saas is the permanently month-grain category (R8, sponsor
        carve-out, ADR-0031 SS1) -- unchanged by BF2."""
        with self.assertRaises(CostFactValidationError):
            CostFactRecord(
                org_id=1, cost_type="vendor_saas", vendor_slice="fathom", period=date(2026, 7, 15),
                state="computed", amount_usd=Decimal("1.00"),
            )

    def test_llm_accepts_a_non_month_start_period(self):
        """BF2/ADR-0031 SS1 (R1/R7) positive control: llm is one of the four
        daily categories and now admits ANY calendar day, not just
        month-start -- the exact relaxation this ticket exists to make."""
        rec = CostFactRecord(
            org_id=1, cost_type="llm", vendor_slice="openai", period=date(2026, 7, 15),
            state="computed", amount_usd=Decimal("1.00"),
        )
        self.assertEqual(rec.period, date(2026, 7, 15))

    def test_measured_zero_is_valid_and_distinct_from_blocked(self):
        rec = CostFactRecord(
            org_id=1, cost_type="llm", vendor_slice="openai", period=self.PERIOD, state="computed",
            amount_usd=Decimal("0.00"),
        )
        self.assertEqual(rec.amount_usd, Decimal("0.00"))
        self.assertIsNone(rec.blocked_reason)

    # -- T1 (specs/004-gap-vendor-cost-sources, ADR-0037 SS4/ADR-0038 SS3) --

    def test_vendor_usage_accepts_parallel_ai_at_any_day(self):
        """ADR-0037 SS4: vendor_usage is day-grain (no month-start
        assertion, unlike vendor_saas)."""
        rec = CostFactRecord(
            org_id=1, cost_type="vendor_usage", vendor_slice="parallel_ai", period=date(2026, 7, 15),
            state="computed", amount_usd=Decimal("0.30"),
        )
        self.assertEqual(rec.vendor_slice, "parallel_ai")
        self.assertEqual(rec.period, date(2026, 7, 15))

    def test_vendor_usage_accepts_e2b_at_any_day(self):
        rec = CostFactRecord(
            org_id=1, cost_type="vendor_usage", vendor_slice="e2b", period=date(2026, 7, 15),
            state="computed", amount_usd=Decimal("1.11"),
        )
        self.assertEqual(rec.vendor_slice, "e2b")

    def test_vendor_usage_requires_vendor_slice(self):
        """Mirrors test_llm_requires_vendor_slice: vendor_usage is ALWAYS
        per-slice, never a NULL-slice aggregate."""
        with self.assertRaises(CostFactValidationError):
            CostFactRecord(
                org_id=1, cost_type="vendor_usage", period=self.PERIOD, state="computed",
                amount_usd=Decimal("1.00"),
            )

    def test_vendor_usage_rejects_a_non_vendor_usage_slice(self):
        """A vendor_usage row with a NULL/fathom/openai slice is rejected
        (T1 AC3) -- proven here for 'fathom' (a vendor_saas-domain slice)
        and 'openai' (an llm-domain slice); the NULL case is
        test_vendor_usage_requires_vendor_slice above."""
        with self.assertRaises(CostFactValidationError):
            CostFactRecord(
                org_id=1, cost_type="vendor_usage", vendor_slice="fathom", period=self.PERIOD,
                state="computed", amount_usd=Decimal("1.00"),
            )
        with self.assertRaises(CostFactValidationError):
            CostFactRecord(
                org_id=1, cost_type="vendor_usage", vendor_slice="openai", period=self.PERIOD,
                state="computed", amount_usd=Decimal("1.00"),
            )

    def test_vendor_saas_accepts_customer_io_at_month_start(self):
        """ADR-0038 SS3: customer_io is a fourth vendor_saas slice, riding
        the same permanently-month-grain rule as fathom/notion/hubspot."""
        rec = CostFactRecord(
            org_id=1, cost_type="vendor_saas", vendor_slice="customer_io", period=self.PERIOD,
            state="computed", amount_usd=Decimal("4.00"),
        )
        self.assertEqual(rec.vendor_slice, "customer_io")

    def test_vendor_saas_customer_io_still_requires_month_start(self):
        with self.assertRaises(CostFactValidationError):
            CostFactRecord(
                org_id=1, cost_type="vendor_saas", vendor_slice="customer_io", period=date(2026, 7, 15),
                state="computed", amount_usd=Decimal("1.00"),
            )


class C14PeriodMismatchAssertionTests(unittest.TestCase):
    """C14 AC3 (ADR-0022 SS3), pure Python -- no database required, so this
    invariant has coverage even where APP_DATABASE_URL is unavailable.
    Exercises `app.persistence.job_run._assert_records_match_period`
    directly, the same helper `run_job` calls after `produce_records(period,
    run_id)` and before `upsert_cost_facts`."""

    PERIOD = date(2026, 7, 1)
    OTHER_PERIOD = date(2026, 8, 1)

    def test_matching_periods_do_not_raise(self):
        from app.persistence.job_run import _assert_records_match_period

        records = [
            CostFactRecord(
                org_id=1, cost_type="llm", vendor_slice="openai", period=self.PERIOD, state="computed",
                amount_usd=Decimal("1.00"),
            ),
            CostFactRecord(
                org_id=2, cost_type="llm", vendor_slice="openai", period=self.PERIOD, state="blocked",
                blocked_reason="x",
            ),
        ]
        _assert_records_match_period(records, self.PERIOD)  # must not raise

    def test_a_single_mismatched_record_raises_period_mismatch_error(self):
        from app.persistence.job_run import PeriodMismatchError, _assert_records_match_period

        records = [
            CostFactRecord(
                org_id=1, cost_type="llm", vendor_slice="openai", period=self.PERIOD, state="computed",
                amount_usd=Decimal("1.00"),
            ),
            CostFactRecord(  # the odd one out
                org_id=2, cost_type="llm", vendor_slice="openai", period=self.OTHER_PERIOD, state="computed",
                amount_usd=Decimal("2.00"),
            ),
        ]
        with self.assertRaises(PeriodMismatchError):
            _assert_records_match_period(records, self.PERIOD)

    def test_period_mismatch_error_is_an_assertion_error_subclass(self):
        """Same failure class as orchestrator._assert_full_coverage (a
        producer/wiring bug, not an expected per-cell outcome) -- and still
        caught by run_job's broad `except Exception`, so a mismatch always
        marks the run 'failed' rather than escaping uncaught."""
        from app.persistence.job_run import PeriodMismatchError

        self.assertTrue(issubclass(PeriodMismatchError, AssertionError))

    def test_empty_records_never_raise(self):
        from app.persistence.job_run import _assert_records_match_period

        _assert_records_match_period([], self.PERIOD)  # must not raise


@unittest.skipUnless(
    DB_AVAILABLE, "APP_DATABASE_URL not set/reachable; skipping live-DB T15 tests"
)
class LiveDbTests(unittest.TestCase):
    PERIOD = date(2026, 7, 1)

    @classmethod
    def setUpClass(cls):
        from app.db.migrate import run_migrations

        run_migrations(dsn=DSN)

    def setUp(self):
        from app.db.connection import get_connection

        self.conn = get_connection(DSN)
        with self.conn.cursor() as cur:
            cur.execute("DELETE FROM cost_fact")
            cur.execute("DELETE FROM job_run")
        self.conn.commit()

    def tearDown(self):
        self.conn.close()

    def _row_count(self, period):
        with self.conn.cursor() as cur:
            cur.execute("SELECT count(*) FROM cost_fact WHERE period = %s", (period,))
            (n,) = cur.fetchone()
        return n

    def _job_run_count(self):
        with self.conn.cursor() as cur:
            cur.execute("SELECT count(*) FROM job_run")
            (n,) = cur.fetchone()
        return n

    def _sample_records(self, period=None, run_id=None):
        """Fixed T15 fixture batch, every record pinned to `self.PERIOD`.
        Accepts optional `period`/`run_id` (ignored) so this same method
        doubles as both a directly-called fixture (`self._sample_records()`)
        and a `run_job` producer (`produce_records=self._sample_records`,
        C14/ADR-0022's `(period, run_id) -> records` shape). Every call site
        below that passes this as a producer also passes `run_job`'s own
        `period=self.PERIOD`, so C14 AC3's period-identity assertion holds
        trivially for this fixture."""
        return [
            CostFactRecord(
                org_id=1, cost_type="llm", vendor_slice="openai", period=self.PERIOD, state="computed",
                amount_usd=Decimal("12.34"), method="langfuse-session-sum",
            ),
            CostFactRecord(
                org_id=1, cost_type="infra_storage", period=self.PERIOD, state="blocked",
                blocked_reason="monthly total not supplied",
            ),
            CostFactRecord(
                org_id=2, cost_type="llm", vendor_slice="openai", period=self.PERIOD, state="computed",
                amount_usd=Decimal("0.00"), method="langfuse-session-sum",
            ),
            CostFactRecord(
                org_id=2, cost_type="vendor_saas", vendor_slice="fathom", period=self.PERIOD,
                state="computed", amount_usd=Decimal("5.00"), method="word-count-share",
            ),
            CostFactRecord(
                org_id=2, cost_type="vendor_saas", vendor_slice="notion", period=self.PERIOD,
                state="blocked", blocked_reason="NOTION_API_KEY not set",
            ),
        ]

    # ---- AC1: re-running a period does not grow its row count (R3's stated test) ----

    def test_ac1_rerun_same_period_does_not_grow_row_count(self):
        from app.persistence.cost_fact import upsert_cost_facts
        from app.persistence.job_run import start_job_run

        run_id_1 = start_job_run(self.conn, trigger="scheduled", triggered_by=None, period=self.PERIOD)
        stats_1 = upsert_cost_facts(self.conn, run_id_1, self._sample_records())
        self.conn.commit()
        count_after_run_1 = self._row_count(self.PERIOD)
        self.assertEqual(count_after_run_1, 5)
        self.assertEqual(stats_1["inserted"], 5)
        self.assertEqual(stats_1["updated"], 0)

        run_id_2 = start_job_run(self.conn, trigger="scheduled", triggered_by=None, period=self.PERIOD)
        stats_2 = upsert_cost_facts(self.conn, run_id_2, self._sample_records())
        self.conn.commit()
        count_after_run_2 = self._row_count(self.PERIOD)

        self.assertEqual(count_after_run_2, count_after_run_1, "row count grew on identical re-run")
        self.assertEqual(stats_2["inserted"], 0, "second run should update every row, not insert")
        self.assertEqual(stats_2["updated"], 5)

    def test_ac1_null_vendor_slice_rows_still_collide_correctly(self):
        """Regression guard for the NULLS-NOT-DISTINCT correction: 4 of 5 cost
        categories always have vendor_slice IS NULL. Without the partial-index
        fix, ON CONFLICT would never fire for these and every re-run would
        insert a fresh duplicate row instead of updating in place."""
        from app.persistence.cost_fact import upsert_cost_facts
        from app.persistence.job_run import start_job_run

        rec_v1 = CostFactRecord(
            org_id=99, cost_type="data_pipeline", period=self.PERIOD, state="blocked",
            blocked_reason="no reporting_ingestion_runs table",
        )
        rec_v2 = CostFactRecord(
            org_id=99, cost_type="data_pipeline", period=self.PERIOD, state="computed",
            amount_usd=Decimal("3.50"), method="row-count-share",
        )
        run_id_1 = start_job_run(self.conn, trigger="scheduled", triggered_by=None, period=self.PERIOD)
        upsert_cost_facts(self.conn, run_id_1, [rec_v1])
        self.conn.commit()
        run_id_2 = start_job_run(self.conn, trigger="scheduled", triggered_by=None, period=self.PERIOD)
        upsert_cost_facts(self.conn, run_id_2, [rec_v2])
        self.conn.commit()

        with self.conn.cursor() as cur:
            cur.execute(
                "SELECT count(*), max(state) FROM cost_fact "
                "WHERE org_id=99 AND cost_type='data_pipeline' AND period=%s",
                (self.PERIOD,),
            )
            n, state = cur.fetchone()
        self.assertEqual(n, 1, "NULL vendor_slice rows must collide on (org_id, cost_type, period)")
        self.assertEqual(state, "computed")

    # ---- AC2: re-run updates in place, incl. Blocked -> Computed, no duplicates ----

    def test_ac2_rerun_updates_in_place_including_blocked_to_computed_flip(self):
        from app.persistence.cost_fact import upsert_cost_facts
        from app.persistence.job_run import start_job_run

        run_id_1 = start_job_run(self.conn, trigger="scheduled", triggered_by=None, period=self.PERIOD)
        upsert_cost_facts(self.conn, run_id_1, self._sample_records())
        self.conn.commit()

        flipped = [
            CostFactRecord(
                org_id=1, cost_type="llm", vendor_slice="openai", period=self.PERIOD, state="computed",
                amount_usd=Decimal("12.34"), method="langfuse-session-sum",
            ),
            # infra_storage: Blocked -> Computed (manual total arrived).
            CostFactRecord(
                org_id=1, cost_type="infra_storage", period=self.PERIOD, state="computed",
                amount_usd=Decimal("41.00"), method="storage-byte-share",
            ),
            CostFactRecord(
                org_id=2, cost_type="llm", vendor_slice="openai", period=self.PERIOD, state="computed",
                amount_usd=Decimal("0.00"), method="langfuse-session-sum",
            ),
            CostFactRecord(
                org_id=2, cost_type="vendor_saas", vendor_slice="fathom", period=self.PERIOD,
                state="computed", amount_usd=Decimal("5.00"), method="word-count-share",
            ),
            CostFactRecord(
                org_id=2, cost_type="vendor_saas", vendor_slice="notion", period=self.PERIOD,
                state="blocked", blocked_reason="NOTION_API_KEY not set",
            ),
        ]
        run_id_2 = start_job_run(self.conn, trigger="scheduled", triggered_by=None, period=self.PERIOD)
        stats_2 = upsert_cost_facts(self.conn, run_id_2, flipped)
        self.conn.commit()

        self.assertEqual(self._row_count(self.PERIOD), 5, "flip must update in place, not duplicate")
        self.assertEqual(stats_2["inserted"], 0)
        self.assertEqual(stats_2["updated"], 5)

        with self.conn.cursor() as cur:
            cur.execute(
                "SELECT state, amount_usd, blocked_reason, run_id FROM cost_fact "
                "WHERE org_id=1 AND cost_type='infra_storage' AND period=%s",
                (self.PERIOD,),
            )
            state, amount_usd, blocked_reason, run_id = cur.fetchone()
        self.assertEqual(state, "computed")
        self.assertEqual(amount_usd, Decimal("41.00"))
        self.assertIsNone(blocked_reason)
        self.assertEqual(run_id, run_id_2, "row must reflect the most recent run")

    # ---- AC3: each run writes one job_run row, running -> succeeded|failed ----

    def test_ac3_run_job_writes_one_succeeded_job_run_row_with_stats(self):
        from app.persistence.job_run import run_job

        result = run_job(
            self.conn,
            trigger="manual",
            triggered_by="finops@example.com",
            period=self.PERIOD,
            produce_records=self._sample_records,
        )
        self.assertEqual(self._job_run_count(), 1)
        self.assertEqual(result.status, "succeeded")
        self.assertEqual(result.stats["total"], 5)
        self.assertEqual(result.stats["computed"], 3)
        self.assertEqual(result.stats["blocked"], 2)

        with self.conn.cursor() as cur:
            cur.execute(
                "SELECT trigger, triggered_by, period, status, started_at, finished_at, stats "
                "FROM job_run WHERE id = %s",
                (result.run_id,),
            )
            trigger, triggered_by, period, status, started_at, finished_at, stats = cur.fetchone()
        self.assertEqual(trigger, "manual")
        self.assertEqual(triggered_by, "finops@example.com")
        self.assertEqual(period, self.PERIOD)
        self.assertEqual(status, "succeeded")
        self.assertIsNotNone(started_at)
        self.assertIsNotNone(finished_at)
        self.assertGreaterEqual(finished_at, started_at)
        self.assertEqual(stats["total"], 5)

    def test_ac3_two_runs_write_two_distinct_job_run_rows(self):
        from app.persistence.job_run import run_job

        result_1 = run_job(
            self.conn, trigger="scheduled", triggered_by=None, period=self.PERIOD,
            produce_records=self._sample_records,
        )
        result_2 = run_job(
            self.conn, trigger="scheduled", triggered_by=None, period=self.PERIOD,
            produce_records=self._sample_records,
        )
        self.assertEqual(self._job_run_count(), 2)
        self.assertNotEqual(result_1.run_id, result_2.run_id)
        # cost_fact still didn't grow even though job_run correctly grew by one per run.
        self.assertEqual(self._row_count(self.PERIOD), 5)

    def test_ac3_run_level_failure_marks_job_run_failed_and_rolls_back_facts(self):
        from app.persistence.job_run import run_job

        def boom(period, run_id):
            raise RuntimeError("simulated run-level failure (e.g. source outage)")

        with self.assertRaises(RuntimeError):
            run_job(
                self.conn, trigger="scheduled", triggered_by=None, period=self.PERIOD,
                produce_records=boom,
            )

        self.assertEqual(self._job_run_count(), 1)
        with self.conn.cursor() as cur:
            cur.execute("SELECT status, finished_at, stats FROM job_run LIMIT 1")
            status, finished_at, stats = cur.fetchone()
        self.assertEqual(status, "failed")
        self.assertIsNotNone(finished_at)
        self.assertIn("simulated run-level failure", stats["error"])
        # No half-written cost_fact rows survive a failed run.
        self.assertEqual(self._row_count(self.PERIOD), 0)

    def test_ac3_job_run_is_running_until_finished(self):
        from app.persistence.job_run import start_job_run, finish_job_run

        run_id = start_job_run(self.conn, trigger="manual", triggered_by="x@example.com", period=self.PERIOD)
        with self.conn.cursor() as cur:
            cur.execute("SELECT status, finished_at FROM job_run WHERE id=%s", (run_id,))
            status, finished_at = cur.fetchone()
        self.assertEqual(status, "running")
        self.assertIsNone(finished_at)

        finish_job_run(self.conn, run_id, status="succeeded", stats={"total": 0})
        with self.conn.cursor() as cur:
            cur.execute("SELECT status, finished_at FROM job_run WHERE id=%s", (run_id,))
            status, finished_at = cur.fetchone()
        self.assertEqual(status, "succeeded")
        self.assertIsNotNone(finished_at)

    def test_ac4_finish_job_run_merges_stats_not_clobbers(self):
        """C7 AC4, at the job_run.py level (independent of llm_cost.py's own
        scenario in test_llm_cost.py): a key written to job_run.stats BEFORE
        finish_job_run (simulating C2/RK6's data-quality note, written
        mid-run) survives finish_job_run's own terminal write; a key
        supplied by BOTH the pre-existing row and this finish_job_run call
        resolves to finish_job_run's value (last-writer-wins on genuine
        conflict, not a stale value blocking the real terminal stats) --
        proving this is a shallow jsonb `||` merge, not a naive
        never-overwrite union."""
        import json

        from app.persistence.job_run import finish_job_run, start_job_run

        run_id = start_job_run(self.conn, trigger="manual", triggered_by=None, period=self.PERIOD)

        # Simulate a mid-run write (e.g. the RK6 note) landing before the
        # terminal finish_job_run call, with one key ("total") that will
        # also be supplied by finish_job_run itself.
        with self.conn.cursor() as cur:
            cur.execute(
                "UPDATE job_run SET stats = %s::jsonb WHERE id = %s",
                (json.dumps({"data_quality_notes": ["pre-existing note"], "total": 999}), run_id),
            )
        self.conn.commit()

        finish_job_run(self.conn, run_id, status="succeeded", stats={"total": 5, "computed": 5, "blocked": 0})

        with self.conn.cursor() as cur:
            cur.execute("SELECT status, stats FROM job_run WHERE id=%s", (run_id,))
            status, stats = cur.fetchone()
        self.assertEqual(status, "succeeded")
        # Key present ONLY in the pre-existing row survives (the merge, not clobber).
        self.assertEqual(stats["data_quality_notes"], ["pre-existing note"])
        # Key present in BOTH resolves to finish_job_run's value (real terminal
        # stats win, not a stale mid-run placeholder).
        self.assertEqual(stats["total"], 5)
        # Keys supplied ONLY by finish_job_run land normally.
        self.assertEqual(stats["computed"], 5)
        self.assertEqual(stats["blocked"], 0)

    # ---- C10: zombie-`running` reaper (ADR-0018 §4 / ADR-0019 / ADR-0023 §4) ----

    def _insert_running_job_run(self, *, age, grain="month", period=None):
        """Seed a `job_run` row directly at a caller-chosen age (bypassing
        `start_job_run`, which always stamps `now()`) -- the only way to
        create a row old enough for the reaper to consider stale.

        BC7: `grain` defaults to `"month"` (this class's own pre-BC7
        convention, unchanged) -- a caller exercising the per-grain reaper
        (ADR-0031 SS5) passes `grain="day"` plus a day-shaped `period`.
        """
        with self.conn.cursor() as cur:
            cur.execute(
                "INSERT INTO job_run (trigger, triggered_by, period, grain, status, started_at) "
                "VALUES ('scheduled', NULL, %s, %s, 'running', now() - %s) RETURNING id",
                (period if period is not None else self.PERIOD, grain, age),
            )
            (run_id,) = cur.fetchone()
        self.conn.commit()
        return run_id

    def test_c10_ac1_ac3_stale_running_row_is_reaped_to_failed_with_presumed_crashed_reason(self):
        from datetime import timedelta

        from app.persistence.job_run import reap_stale_running_runs

        stale_id = self._insert_running_job_run(age=timedelta(hours=10))

        reaped = reap_stale_running_runs(self.conn, max_age=timedelta(hours=5))

        self.assertIn(stale_id, reaped)
        with self.conn.cursor() as cur:
            cur.execute("SELECT status, finished_at, stats FROM job_run WHERE id=%s", (stale_id,))
            status, finished_at, stats = cur.fetchone()
        self.assertEqual(status, "failed")
        self.assertIsNotNone(finished_at)
        self.assertEqual(stats["reap_reason"], "presumed-crashed")
        self.assertIn("presumed-crashed", stats["error"])

    def test_c10_ac5_fresh_running_row_is_not_falsely_reaped(self):
        """A legitimately-in-progress run younger than MAX_RUN_AGE must
        never be flipped to failed."""
        from datetime import timedelta

        from app.persistence.job_run import reap_stale_running_runs

        fresh_id = self._insert_running_job_run(age=timedelta(minutes=5))

        reaped = reap_stale_running_runs(self.conn, max_age=timedelta(hours=5))

        self.assertNotIn(fresh_id, reaped)
        with self.conn.cursor() as cur:
            cur.execute("SELECT status, finished_at FROM job_run WHERE id=%s", (fresh_id,))
            status, finished_at = cur.fetchone()
        self.assertEqual(status, "running")
        self.assertIsNone(finished_at)

    def test_c10_ac3_a_run_that_finished_cleanly_a_moment_earlier_is_never_reaped(self):
        """ADR-0019 §3: the reaper's CAS guard means a row already moved off
        `running` (by a normal `finish_job_run` completion) is never touched,
        no matter how old its `started_at` is."""
        from datetime import timedelta

        from app.persistence.job_run import finish_job_run, reap_stale_running_runs

        old_but_finished_id = self._insert_running_job_run(age=timedelta(hours=10))
        finish_job_run(self.conn, old_but_finished_id, status="succeeded", stats={"total": 0})

        reaped = reap_stale_running_runs(self.conn, max_age=timedelta(hours=5))

        self.assertNotIn(old_but_finished_id, reaped)
        with self.conn.cursor() as cur:
            cur.execute("SELECT status FROM job_run WHERE id=%s", (old_but_finished_id,))
            (status,) = cur.fetchone()
        self.assertEqual(status, "succeeded", "a cleanly-finished run must never flip back to failed")

    def test_c10_ac3_overlapping_reap_calls_do_not_double_write(self):
        """Two back-to-back reap calls (simulating overlapping invocations)
        -- the second finds nothing left to reap; no error, no double stats
        write."""
        from datetime import timedelta

        from app.persistence.job_run import reap_stale_running_runs

        stale_id = self._insert_running_job_run(age=timedelta(hours=10))

        first = reap_stale_running_runs(self.conn, max_age=timedelta(hours=5))
        second = reap_stale_running_runs(self.conn, max_age=timedelta(hours=5))

        self.assertIn(stale_id, first)
        self.assertNotIn(stale_id, second)
        self.assertEqual(second, [])

    # ---- BC7 AC3: start_job_run/run_job thread `grain` (ADR-0031 SS2) ------

    def test_bc7_ac3_start_job_run_writes_grain_day_and_grain_month(self):
        from app.persistence.job_run import start_job_run

        day_period = date(2026, 7, 20)
        day_run_id = start_job_run(
            self.conn, trigger="scheduled", triggered_by=None, period=day_period, grain="day",
        )
        month_run_id = start_job_run(
            self.conn, trigger="scheduled", triggered_by=None, period=self.PERIOD,
        )  # grain omitted -> defaults to "month", matching the DB column default

        with self.conn.cursor() as cur:
            cur.execute("SELECT grain, period FROM job_run WHERE id=%s", (day_run_id,))
            day_grain, day_row_period = cur.fetchone()
            cur.execute("SELECT grain, period FROM job_run WHERE id=%s", (month_run_id,))
            month_grain, month_row_period = cur.fetchone()

        self.assertEqual(day_grain, "day")
        self.assertEqual(day_row_period, day_period)
        self.assertEqual(month_grain, "month")
        self.assertEqual(month_row_period, self.PERIOD)

    def test_bc7_ac3_start_job_run_rejects_grain_month_with_a_non_month_start_period(self):
        """Python-side mirror of the DB's own
        `job_run_period_grain_conditional` CHECK -- fails loudly BEFORE the
        INSERT, matching this codebase's established "fail in Python first"
        discipline."""
        from app.persistence.job_run import start_job_run

        with self.assertRaises(ValueError):
            start_job_run(
                self.conn, trigger="scheduled", triggered_by=None,
                period=date(2026, 7, 15), grain="month",
            )

    def test_bc7_ac3_run_job_writes_grain_day_for_a_day_run(self):
        from app.persistence.job_run import run_job

        day_period = date(2026, 7, 20)
        result = run_job(
            self.conn, trigger="scheduled", triggered_by=None, period=day_period,
            produce_records=lambda period, run_id: [], grain="day",
        )
        self.assertEqual(result.status, "succeeded")
        with self.conn.cursor() as cur:
            cur.execute("SELECT grain, period FROM job_run WHERE id=%s", (result.run_id,))
            grain, period = cur.fetchone()
        self.assertEqual(grain, "day")
        self.assertEqual(period, day_period)

    # ---- BC7 AC4: per-grain reaper sizing (ADR-0031 SS5) -------------------

    def test_bc7_ac4_day_grain_row_reaped_past_its_own_shorter_bound_month_row_untouched(self):
        """A `grain='day'` row past its OWN (tighter) bound is reaped, while
        a `grain='month'` row of the SAME age is NOT (it has a much longer
        bound) -- proven with explicit `day_max_age`/`month_max_age`
        overrides (deterministic; no dependency on the real 1h/5h env
        defaults or wall-clock waits)."""
        from datetime import timedelta

        from app.persistence.job_run import reap_stale_running_runs

        age = timedelta(hours=2)  # older than a 1h day bound, younger than a 5h month bound
        day_id = self._insert_running_job_run(
            age=age, grain="day", period=date(2026, 7, 20),
        )
        month_id = self._insert_running_job_run(age=age, grain="month")

        reaped = reap_stale_running_runs(
            self.conn, day_max_age=timedelta(hours=1), month_max_age=timedelta(hours=5),
        )

        self.assertIn(day_id, reaped, "a day-grain row past its own 1h bound must be reaped")
        self.assertNotIn(
            month_id, reaped, "a month-grain row well within its own 5h bound must NOT be reaped",
        )
        with self.conn.cursor() as cur:
            cur.execute("SELECT status FROM job_run WHERE id=%s", (day_id,))
            (day_status,) = cur.fetchone()
            cur.execute("SELECT status FROM job_run WHERE id=%s", (month_id,))
            (month_status,) = cur.fetchone()
        self.assertEqual(day_status, "failed")
        self.assertEqual(month_status, "running")

    def test_bc7_ac4_month_grain_row_reaped_past_its_own_longer_bound(self):
        """The symmetric case: a `grain='month'` row IS reaped once it
        exceeds ITS OWN (longer) bound."""
        from datetime import timedelta

        from app.persistence.job_run import reap_stale_running_runs

        month_id = self._insert_running_job_run(age=timedelta(hours=6), grain="month")

        reaped = reap_stale_running_runs(
            self.conn, day_max_age=timedelta(hours=1), month_max_age=timedelta(hours=5),
        )

        self.assertIn(month_id, reaped)
        with self.conn.cursor() as cur:
            cur.execute("SELECT status FROM job_run WHERE id=%s", (month_id,))
            (status,) = cur.fetchone()
        self.assertEqual(status, "failed")

    def test_bc7_ac4_default_getters_size_day_at_1h_and_month_at_5h(self):
        """Confirms the PRODUCTION default bounds (no override at all) match
        ADR-0031 SS5's stated 1h/5h sizing -- proven via the real
        `worker.config` getters `reap_stale_running_runs` falls back to
        when neither `max_age` nor the per-grain override is supplied."""
        from datetime import timedelta

        from app.persistence.job_run import (
            get_day_grain_max_run_age,
            get_max_run_age,
            reap_stale_running_runs,
        )

        self.assertEqual(get_day_grain_max_run_age(), timedelta(hours=1.0))
        self.assertEqual(get_max_run_age(), timedelta(hours=5.0))

        # A day row 90 minutes old is reaped by the REAL default (1h); a
        # month row of the identical age is not (real default 5h) -- proves
        # the per-grain CASE wiring, not just the getters in isolation.
        day_id = self._insert_running_job_run(
            age=timedelta(minutes=90), grain="day", period=date(2026, 7, 20),
        )
        month_id = self._insert_running_job_run(age=timedelta(minutes=90), grain="month")

        reaped = reap_stale_running_runs(self.conn)

        self.assertIn(day_id, reaped)
        self.assertNotIn(month_id, reaped)

    def test_bc7_ac4_explicit_max_age_override_still_applies_uniformly_to_both_grains(self):
        """Pre-BC7 backward compatibility: an explicit `max_age=` override
        (every existing caller/test's own convention) applies UNIFORMLY,
        regardless of a row's own grain -- never silently only affecting
        one grain."""
        from datetime import timedelta

        from app.persistence.job_run import reap_stale_running_runs

        day_id = self._insert_running_job_run(
            age=timedelta(hours=10), grain="day", period=date(2026, 7, 20),
        )
        month_id = self._insert_running_job_run(age=timedelta(hours=10), grain="month")

        reaped = reap_stale_running_runs(self.conn, max_age=timedelta(hours=5))

        self.assertIn(day_id, reaped)
        self.assertIn(month_id, reaped)

    # ---- C11: finish_job_run compare-and-set (ADR-0019 SS1/SS2/SS3/SS4) ----

    def test_c11_ac1_ac2_finish_job_run_cas_is_a_noop_and_returns_false_once_row_is_terminal(self):
        """AC1/AC2: finish_job_run's UPDATE is guarded `WHERE id=%s AND
        status='running'`. Once a row is already terminal (by ANY writer,
        not just the reaper), a second finish_job_run call matches zero
        rows: it must return False (the affected-row-count read this call
        acts on) and must not touch the row's status/stats/finished_at."""
        from app.persistence.job_run import finish_job_run, start_job_run

        run_id = start_job_run(self.conn, trigger="manual", triggered_by=None, period=self.PERIOD)
        first_applied = finish_job_run(self.conn, run_id, status="failed", stats={"error": "boom"})
        self.assertTrue(first_applied, "the FIRST terminal write on a running row must apply")

        with self.conn.cursor() as cur:
            cur.execute("SELECT status, finished_at, stats FROM job_run WHERE id=%s", (run_id,))
            status_before, finished_at_before, stats_before = cur.fetchone()
        self.assertEqual(status_before, "failed")

        second_applied = finish_job_run(self.conn, run_id, status="succeeded", stats={"total": 99})

        self.assertFalse(second_applied, "a terminal update on an already-terminal row must be a no-op")
        with self.conn.cursor() as cur:
            cur.execute("SELECT status, finished_at, stats FROM job_run WHERE id=%s", (run_id,))
            status_after, finished_at_after, stats_after = cur.fetchone()
        self.assertEqual(status_after, "failed", "no-op CAS must not flip status to the second call's value")
        self.assertEqual(finished_at_after, finished_at_before, "no-op CAS must not touch finished_at")
        self.assertEqual(stats_after, stats_before, "no-op CAS must not merge/touch stats")
        self.assertNotIn("total", stats_after, "the lost-race call's stats must never land")

    def test_c11_ac3_ac4_ac5_reaped_run_then_late_completion_stays_failed_not_flapped_to_succeeded(self):
        """AC3/AC4/AC5 -- the literal race this ticket exists to close: seed
        a running row, reap it (C10, exercising the SAME reaper this run
        would race against in production), then call finish_job_run on it
        exactly as the ORIGINAL run would when its real work finishes for
        real afterwards. The row must render a SINGLE STABLE terminal
        status ('failed', with the reap reason) -- never flap to
        'succeeded'. No schema change: this only reads `cursor.rowcount`
        and existing `status`/`stats` columns (AC4)."""
        from datetime import timedelta

        from app.persistence.job_run import (
            REAP_REASON,
            finish_job_run,
            reap_stale_running_runs,
        )

        run_id = self._insert_running_job_run(age=timedelta(hours=10))

        # C10's reaper reconciles the stale-but-actually-still-alive row
        # to 'failed' first, exactly as it would in production.
        reaped = reap_stale_running_runs(self.conn, max_age=timedelta(hours=5))
        self.assertIn(run_id, reaped)
        with self.conn.cursor() as cur:
            cur.execute("SELECT status, finished_at, stats FROM job_run WHERE id=%s", (run_id,))
            reaped_status, reaped_finished_at, reaped_stats = cur.fetchone()
        self.assertEqual(reaped_status, "failed")
        self.assertEqual(reaped_stats["reap_reason"], REAP_REASON)

        # The original run's real work now finishes "for real" and calls
        # finish_job_run exactly as run_job's own success path does.
        applied = finish_job_run(
            self.conn, run_id, status="succeeded",
            stats={"total": 5, "computed": 5, "blocked": 0},
        )

        self.assertFalse(applied, "the late completion must lose the CAS race (zero rows updated)")
        with self.conn.cursor() as cur:
            cur.execute("SELECT status, finished_at, stats FROM job_run WHERE id=%s", (run_id,))
            final_status, final_finished_at, final_stats = cur.fetchone()
        self.assertEqual(
            final_status, "failed",
            "first terminal writer (the reaper) wins -- must NOT flap to 'succeeded'",
        )
        self.assertEqual(final_stats["reap_reason"], REAP_REASON, "the reap reason must stand as terminal truth")
        self.assertEqual(final_finished_at, reaped_finished_at, "the reaper's finished_at must not be overwritten")
        self.assertNotIn("computed", final_stats, "the late run's own stats must never merge into the row")

    def test_c11_ac2_run_job_surfaces_a_reaped_mid_flight_completion_as_lost_race_not_succeeded(self):
        """AC2, exercised through the REAL production call path (`run_job`,
        the sole non-test caller of `finish_job_run`): a run reaped WHILE
        its own `produce_records` step is still executing must not have
        its eventual `run_job` return value claim `status="succeeded"` --
        `finish_job_run` lost the CAS race, so `run_job` must surface a
        distinct, non-succeeded `RunResult.status` (never a silent
        success for a write that was actually discarded)."""
        from datetime import timedelta

        from app.persistence.job_run import LOST_RACE_STATUS, reap_stale_running_runs, run_job

        def produce_and_get_reaped_mid_flight(period, run_id):
            # Simulate C10's reaper reconciling THIS run's own row while it
            # is still "in flight" (a negative max_age makes the freshly
            # `started_at`-stamped row already match the staleness
            # predicate, standing in for a real MAX_RUN_AGE elapsing while
            # this call is still executing on the worker).
            reaped = reap_stale_running_runs(self.conn, max_age=timedelta(seconds=-30))
            self.assertIn(run_id, reaped, "the fixture must actually reap this run's own row")
            return self._sample_records(period, run_id)

        result = run_job(
            self.conn,
            trigger="scheduled",
            triggered_by=None,
            period=self.PERIOD,
            produce_records=produce_and_get_reaped_mid_flight,
        )

        self.assertEqual(
            result.status, LOST_RACE_STATUS,
            "run_job must not report 'succeeded' for a terminal write that lost the CAS race",
        )
        self.assertNotEqual(result.status, "succeeded")

        with self.conn.cursor() as cur:
            cur.execute("SELECT status, stats FROM job_run WHERE id=%s", (result.run_id,))
            db_status, db_stats = cur.fetchone()
        self.assertEqual(db_status, "failed", "the reaper's status must stand -- no flap to 'succeeded'")
        self.assertEqual(db_stats["reap_reason"], "presumed-crashed")

        # ADR-0019's documented accepted trade-off: the run's real cost_fact
        # writes still land even though its job_run status was reaped out
        # from under it -- the *data* is correct even though the *status*
        # is a false negative.
        self.assertEqual(self._row_count(self.PERIOD), 5, "cost_fact writes must still have committed")


@unittest.skipUnless(
    DB_AVAILABLE, "APP_DATABASE_URL not set/reachable; skipping live-DB T15 tests"
)
class LiveDbT13OrchestratorIntegrationTests(unittest.TestCase):
    """T15 AC1/AC2/AC3 exercised through the REAL T13 orchestrator boundary
    (app.compute.orchestrator.run_orchestrator), not a hand-authored
    CostFactRecord stand-in.

    This closes a specific gap a prior qa-engineer review flagged: "zero
    test or code path that ever calls run_job() with run_orchestrator()'s
    real output ... R3's literal 'run the job twice' has never actually been
    exercised end-to-end, only against a synthetic double."

    T9 (llm_cost) and T12 (vendor_saas) run for real here; their own
    source-adapter dependencies (Langfuse/Sonic/Fathom/Notion, owned by T7)
    are faked at the same seam tests/test_orchestrator.py's "TestRealWiring*"
    classes already use -- but T14's manual-bill gate
    (app.compute.manual_totals.resolve_category_total) is READ from this
    live database, not monkeypatched, so the Blocked<->Computed transition
    genuinely round-trips through real SQL, exactly like T14's own offline
    entry path would produce.

    What this test does NOT claim: infra_storage/infra_shared/data_pipeline
    (T10/T11) remain honestly Blocked for every org in every run below,
    because no compute module for them exists in this repo -- that is T13's
    own documented, in-scope-but-incomplete state (see
    app/compute/orchestrator.py's module docstring), not something T15 can
    resolve. tasks.md's "BLOCKED (transitively via T13 -> T2)" status for
    this ticket is a real, unresolved product-owner-decision dependency
    (T2), not a claim this test tries to falsify.
    """

    PERIOD = date(2026, 9, 1)  # distinct period: isolates this class's rows from other LiveDbTests
    ORG_IDS = ["101", "102"]

    @classmethod
    def setUpClass(cls):
        from app.db.migrate import run_migrations

        run_migrations(dsn=DSN)

    def setUp(self):
        from app.db.connection import get_connection

        self.conn = get_connection(DSN)
        self._clean()

    def tearDown(self):
        self._clean()
        self.conn.close()

    def _clean(self):
        with self.conn.cursor() as cur:
            cur.execute("DELETE FROM cost_fact WHERE period = %s", (self.PERIOD,))
            # C14/ADR-0022 AC2a: `_produce` below now forwards the REAL
            # run_id run_job/start_job_run generated (previously hardcoded
            # None), so run_orchestrator's C6 AC6 persistence path genuinely
            # fires here and writes real unattributed_llm rows referencing
            # job_run.id (unattributed_llm.run_id BIGINT NOT NULL REFERENCES
            # job_run(id), no ON DELETE CASCADE) -- unlike before this fix,
            # when that branch was always a no-op. Must delete the
            # dependent row first or job_run's delete below hits a
            # ForeignKeyViolation.
            cur.execute("DELETE FROM unattributed_llm WHERE period = %s", (self.PERIOD,))
            # BC6: `run_orchestrator` now ALSO persists BC5's per-(vendor,
            # model) breakdown (`llm_model_cost_line`, `run_id BIGINT
            # REFERENCES job_run (id)`) -- this class's llm cell genuinely
            # computes now (real anthropic/openai/langfuse fakes wired
            # through `_produce`), so this table gets real rows referencing
            # this class's own job_run rows for the first time. Must delete
            # them here too, for the same FK-ordering reason as
            # unattributed_llm above, or job_run's delete below raises
            # ForeignKeyViolation on `llm_model_cost_line_run_id_fkey`.
            cur.execute("DELETE FROM llm_model_cost_line WHERE period = %s", (self.PERIOD,))
            # Informational-org (65/780) wiring ticket: `run_orchestrator`
            # now ALSO persists org 65/780's own informational figures
            # (`internal_org_cost_fact`, `run_id BIGINT REFERENCES job_run
            # (id)`, no ON DELETE CASCADE) for the same real orchestrated
            # runs this class exercises -- same FK-ordering reason as
            # unattributed_llm/llm_model_cost_line above.
            cur.execute("DELETE FROM internal_org_cost_fact WHERE period = %s", (self.PERIOD,))
            cur.execute("DELETE FROM job_run WHERE period = %s", (self.PERIOD,))
            cur.execute("DELETE FROM manual_bill_total WHERE period = %s", (self.PERIOD,))
        self.conn.commit()

    def _insert_manual_bill_total(self, vendor_slice, amount):
        """Mirrors exactly what T14's offline entry path writes -- a real
        row in the real manual_bill_total table, read back by T12's real
        resolve_category_total call inside run_orchestrator below."""
        with self.conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO manual_bill_total
                    (cost_type, vendor_slice, period, amount_usd, entered_by, source)
                VALUES ('vendor_saas', %s, %s, %s, 'qa-integration-test', 'test-fixture')
                """,
                (vendor_slice, self.PERIOD, amount),
            )
        self.conn.commit()

    def _produce(self, period, run_id):
        """The exact `produce_records` callable T15's run_job expects in
        production (C14/ADR-0022 AC2/AC2a): `run_job` calls this as
        `produce_records(period, run_id)`, strictly AFTER `start_job_run`
        has committed `job_run.period` to `period` and generated the real
        `run_id` -- both forwarded into `run_orchestrator` unchanged below.

        Before C14, this helper hardcoded `run_id=None` (there was no real
        run_id reachable at the point the old zero-arg closure had to be
        built -- C6's AC6 unattributed/data-quality-note persistence,
        gated on `run_id is not None`, therefore always took its no-op
        branch through this exact seam). It now receives and forwards the
        REAL run_id `run_job`/`start_job_run` generated, closing that gap:
        see `test_ac3_job_run_records_real_orchestrator_stats_including_still_blocked_categories`
        below and this ticket's completion report for the before/after
        evidence."""
        # Recorded for test_c14_ac2a_real_run_id_reaches_run_orchestrator_not_hardcoded_none below.
        self._last_seen_period = period
        self._last_seen_run_id = run_id
        from app.compute.orchestrator import run_orchestrator
        from tests.test_orchestrator import (
            _FakeFathomSource,
            _FakeLangfuseVendorShare,
            _FakeNotionSource,
            _FakeSonicDB,
            _FakeVendorProvider,
            _anthropic_report,
            _openai_report,
        )

        sonic_db = _FakeSonicDB(
            meeting_to_org={"m1": "101"},
            org_to_notion_db={"101": "db101", "102": "db102"},
        )
        fathom = _FakeFathomSource(words_by_meeting={"m1": 100})
        notion = _FakeNotionSource(words_by_db={"db101": 50, "db102": 50})
        # BC6: llm is now wired to BC1/BC2's real per-vendor providers x
        # BC4's LangfuseVendorShareSource, not a raw `langfuse=` adapter --
        # org "101" gets the whole Anthropic real total (its session is the
        # only recorded Langfuse activity); OpenAI has no real spend this
        # period (a real, reconciling $0.00 report -- zero-denominator
        # branch, Computed $0.00 for every org, ADR-0012 precedent).
        result = run_orchestrator(
            in_scope_org_ids=self.ORG_IDS, period=period, run_id=run_id,
            anthropic_provider=_FakeVendorProvider(report=_anthropic_report("5.00", day=period)),
            openai_provider=_FakeVendorProvider(report=_openai_report("0.00", day=period)),
            langfuse_vendor_share=_FakeLangfuseVendorShare({"anthropic": {"s1": 5.00}, "openai": {}}),
            session_org_resolver=lambda ids: {"s1": "101"},
            conn=self.conn, sonic_db=sonic_db, fathom_source=fathom, notion_source=notion,
        )
        return result.records

    def test_c14_ac2a_real_run_id_reaches_run_orchestrator_not_hardcoded_none(self):
        """C14 AC2a, exercised at THIS exact seam: this test class's own
        `_produce` helper is the one C14's tasks.md text names directly as
        "confirmed dead": before this fix it hardcoded `run_id=None` when
        calling `run_orchestrator`, because no real run_id was reachable at
        the point the old zero-arg `produce_records` closure had to be
        built. `run_job` now calls `produce_records(period, run_id)` only
        AFTER `start_job_run` has generated the real id, so `_produce`
        receives and forwards a genuine, non-None run_id that matches
        `job_run.id` -- proven here by recording what `_produce` actually
        received and comparing it against `result.run_id`."""
        from app.persistence.job_run import run_job

        result = run_job(
            self.conn, trigger="manual", triggered_by="qa@example.com", period=self.PERIOD,
            produce_records=self._produce,
        )
        self.assertIsNotNone(self._last_seen_run_id, "run_orchestrator never received a run_id at all")
        self.assertEqual(
            self._last_seen_run_id, result.run_id,
            "run_orchestrator must receive the SAME real run_id job_run.id holds, not None/a guess",
        )
        self.assertEqual(self._last_seen_period, self.PERIOD)

        with self.conn.cursor() as cur:
            cur.execute("SELECT id, period FROM job_run WHERE id = %s", (result.run_id,))
            job_run_id, job_run_period = cur.fetchone()
        self.assertEqual(job_run_id, result.run_id)
        self.assertEqual(job_run_period, self.PERIOD)

    def test_ac1_run_job_with_real_orchestrator_output_twice_does_not_grow_row_count(self):
        from app.persistence.job_run import run_job

        self._insert_manual_bill_total("fathom", Decimal("20.00"))  # notion bill left absent on purpose

        result_1 = run_job(
            self.conn, trigger="scheduled", triggered_by=None, period=self.PERIOD,
            produce_records=self._produce,
        )
        with self.conn.cursor() as cur:
            cur.execute("SELECT count(*) FROM cost_fact WHERE period = %s", (self.PERIOD,))
            (count_after_1,) = cur.fetchone()

        # BC6 (ADR-0033 SS1): llm is now TWO slices per org (openai,
        # anthropic), never one NULL-slice row. Spec 004 added two more
        # cells/org independently: T3 (this ticket) widened vendor_saas to
        # 4 slices (+customer_io), and T2 (landed concurrently) added the
        # 2-slice vendor_usage category. Full grid for 2 orgs x
        # (llm{openai,anthropic}, infra_storage, infra_shared, data_pipeline,
        # vendor_usage{parallel_ai,e2b}, vendor_saas{fathom,notion,hubspot,
        # customer_io}) = 2 x 11 = 22.
        self.assertEqual(count_after_1, 22)
        self.assertEqual(result_1.status, "succeeded")

        result_2 = run_job(
            self.conn, trigger="scheduled", triggered_by=None, period=self.PERIOD,
            produce_records=self._produce,
        )
        with self.conn.cursor() as cur:
            cur.execute("SELECT count(*) FROM cost_fact WHERE period = %s", (self.PERIOD,))
            (count_after_2,) = cur.fetchone()

        self.assertEqual(
            count_after_2, count_after_1,
            "row count grew re-running run_job against REAL run_orchestrator() output",
        )
        self.assertEqual(result_2.stats["inserted"], 0)
        self.assertEqual(result_2.stats["updated"], 22)

        # Confirms notion genuinely landed Blocked through the REAL T14 gate
        # (no manual_bill_total row for notion this period) -- not skipped
        # or faked.
        with self.conn.cursor() as cur:
            cur.execute(
                "SELECT state, blocked_reason FROM cost_fact "
                "WHERE cost_type='vendor_saas' AND vendor_slice='notion' "
                "AND org_id=101 AND period=%s",
                (self.PERIOD,),
            )
            state, reason = cur.fetchone()
        self.assertEqual(state, "blocked")
        self.assertIn("manual_bill_total", reason)

    def test_ac2_manual_total_arriving_between_runs_flips_real_blocked_vendor_cell_to_computed(self):
        """R3/T15 AC2's literal 'a Blocked cell flips to Computed once its
        manual total arrives', exercised end-to-end: run 1 has no notion
        bill (real Blocked, via T14's live-DB gate, inside the real T13
        orchestrator); a manual_bill_total row is then inserted exactly as
        T14's offline path would; run 2 -- same orchestrator wiring, same
        run_job -- now sees it and flips the SAME cost_fact row in place."""
        from app.persistence.job_run import run_job

        self._insert_manual_bill_total("fathom", Decimal("20.00"))

        run_job(
            self.conn, trigger="scheduled", triggered_by=None, period=self.PERIOD,
            produce_records=self._produce,
        )
        with self.conn.cursor() as cur:
            cur.execute(
                "SELECT state FROM cost_fact WHERE cost_type='vendor_saas' "
                "AND vendor_slice='notion' AND org_id=101 AND period=%s",
                (self.PERIOD,),
            )
            (state_before,) = cur.fetchone()
        self.assertEqual(state_before, "blocked")

        self._insert_manual_bill_total("notion", Decimal("10.00"))  # the total "arrives"

        run_job(
            self.conn, trigger="scheduled", triggered_by=None, period=self.PERIOD,
            produce_records=self._produce,
        )
        with self.conn.cursor() as cur:
            cur.execute("SELECT count(*) FROM cost_fact WHERE period = %s", (self.PERIOD,))
            (row_count,) = cur.fetchone()
            cur.execute(
                "SELECT state, amount_usd, blocked_reason FROM cost_fact "
                "WHERE cost_type='vendor_saas' AND vendor_slice='notion' "
                "AND org_id=101 AND period=%s",
                (self.PERIOD,),
            )
            state_after, amount_after, reason_after = cur.fetchone()

        self.assertEqual(
            row_count, 22, "flip must update in place through the real T13 boundary, no duplicate row"
        )
        self.assertEqual(state_after, "computed")
        self.assertIsNotNone(amount_after)
        self.assertIsNone(reason_after)

    def test_ac3_job_run_records_real_orchestrator_stats_including_still_blocked_categories(self):
        from app.persistence.job_run import run_job

        self._insert_manual_bill_total("fathom", Decimal("20.00"))
        self._insert_manual_bill_total("notion", Decimal("10.00"))

        result = run_job(
            self.conn, trigger="manual", triggered_by="qa@example.com", period=self.PERIOD,
            produce_records=self._produce,
        )
        with self.conn.cursor() as cur:
            cur.execute(
                "SELECT trigger, triggered_by, status FROM job_run WHERE id = %s", (result.run_id,),
            )
            trigger, triggered_by, status = cur.fetchone()
        self.assertEqual(trigger, "manual")
        self.assertEqual(triggered_by, "qa@example.com")
        self.assertEqual(status, "succeeded")
        # BC6: llm is now 2 slices per org (openai, anthropic), both
        # Computed (real providers/Langfuse fake wired in `_produce`) --
        # total is 22 (spec 004: T3 -- this ticket -- added customer_io as a
        # 4th vendor_saas slice; T2, landed concurrently, added the 2-slice
        # vendor_usage category), not the pre-spec-004 16.
        self.assertEqual(result.stats["total"], 22)
        # infra_storage/infra_shared/data_pipeline (T10/T11, no compute
        # module in this repo) + hubspot (its denominator is incomplete
        # because of that) + customer_io (no manual bill entered for it in
        # this test) stay honestly Blocked for both orgs = (3 + 1 + 1) x 2 =
        # 10. llm{2 slices} + fathom + notion + vendor_usage{parallel_ai,e2b}
        # (this test's `tests.test_orchestrator._FakeSonicDB` DOES implement
        # both new Sonic methods -- real zero usage, Computed $0.00, not
        # Blocked) are Computed for both orgs = 6 x 2 = 12.
        self.assertEqual(result.stats["blocked"], 10)
        self.assertEqual(result.stats["computed"], 12)


if __name__ == "__main__":
    unittest.main()
