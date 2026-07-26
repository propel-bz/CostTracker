"""Tests for T16: scheduler 6h cadence + on-demand enqueue + concurrency guard.

Three groups:
  - PureTests: no database, always run (interval config, trigger validation,
    period resolution, AC2's "never touches Sonic/pg_cron" static check).
  - SharedPathTests: no database, proves AC3 (scheduled cadence and
    on-demand trigger_now both funnel through the exact same `enqueue_run`
    function) using a monkeypatched spy.
  - LiveDbTests (skipped unless APP_DATABASE_URL is set and reachable):
    exercises the real advisory-lock concurrency guard and job_run writes
    against a real Postgres, per T16 AC1/AC3/AC4's stated tests.

Run against a disposable Postgres, e.g.:
    docker run --rm -d --name t16-test-db -e POSTGRES_PASSWORD=test \\
        -e POSTGRES_DB=t16_test -p 5548:5432 postgres:16
    APP_DATABASE_URL=postgresql://postgres:test@localhost:5548/t16_test \\
        python -m unittest tests.test_scheduler -v
"""
from __future__ import annotations

import os
import threading
import time
import unittest
from datetime import date, timedelta
from decimal import Decimal

try:
    import psycopg2
except ImportError:  # pragma: no cover
    psycopg2 = None

from apscheduler.triggers.interval import IntervalTrigger

import worker.scheduler as scheduler_mod
from app.persistence.records import CostFactRecord
from worker.scheduler import (
    DEFAULT_INTERVAL_HOURS,
    RECOMPUTE_JOB_ID,
    EnqueueOutcome,
    RecomputeScheduler,
    current_period,
    enqueue_run,
)

DSN = os.environ.get("APP_DATABASE_URL")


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


class _FakeSweepCursor:
    """Minimal cursor double: understands just enough of `run_sweep`'s own
    lock/reap/release SQL (never `run_job`'s real SQL -- callers that use
    this always monkeypatch `run_job` itself) to drive it end-to-end with
    no real database."""

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        return False

    def execute(self, sql, params=None):
        self._sql = sql

    def fetchone(self):
        if "pg_try_advisory_lock" in self._sql:
            return (True,)
        return None

    def fetchall(self):
        return []  # reap_stale_running_runs: no stale `running` rows


class _FakeSweepConn:
    """A fake connection sufficient to drive `run_sweep`'s own advisory-lock
    acquire/reap/release SQL for real (via `_FakeSweepCursor`), while
    `run_job` itself is monkeypatched out -- so these pure sweep-SHAPE tests
    (which run_job call, in what order, with what period) need no real
    database. Never used together with the real, unpatched `run_job`."""

    def __init__(self):
        self.closed = False

    def cursor(self):
        return _FakeSweepCursor()

    def commit(self):
        pass

    def rollback(self):
        pass

    def close(self):
        self.closed = True


class PureTests(unittest.TestCase):
    def test_current_period_defaults_to_first_of_this_month(self):
        self.assertEqual(current_period(date(2026, 7, 18)), date(2026, 7, 1))
        self.assertEqual(current_period(date(2026, 12, 31)), date(2026, 12, 1))

    def test_invalid_trigger_rejected_before_touching_db(self):
        calls = []

        def _conn_factory():
            calls.append("called")
            raise AssertionError("conn_factory must not be called for an invalid trigger")

        with self.assertRaises(ValueError):
            enqueue_run(
                trigger="cron",  # not "scheduled"/"manual" -- AC2 spirit: no cron-flavoured trigger
                produce_records=lambda period, run_id: [],
                conn_factory=_conn_factory,
            )
        self.assertEqual(calls, [])

    def test_default_cadence_is_six_hours(self):
        # AC1: "every ~6 hours". Verified against APScheduler's own trigger
        # object, not re-implemented interval math.
        self.assertEqual(DEFAULT_INTERVAL_HOURS, 6)
        trig = IntervalTrigger(hours=DEFAULT_INTERVAL_HOURS)
        self.assertEqual(trig.interval, timedelta(hours=6))

    def test_recompute_scheduler_registers_a_six_hour_interval_job(self):
        sched = RecomputeScheduler(produce_records_factory=lambda: (lambda period, run_id: []))
        sched.start()
        try:
            job = sched._scheduler.get_job(RECOMPUTE_JOB_ID)
            self.assertIsNotNone(job)
            self.assertEqual(job.trigger.interval, timedelta(hours=6))
            # Next unattended fire is scheduled ~6h out with no human step in between.
            delta = job.next_run_time.replace(tzinfo=None) - __import__("datetime").datetime.now()
            self.assertLess(abs(delta - timedelta(hours=6)), timedelta(seconds=5))
        finally:
            sched.shutdown(wait=False)

    def test_no_sonic_cron_or_pg_cron_anywhere_in_this_module(self):
        # AC2: scheduling uses no Sonic-prod `cron` schema / `pg_cron`. The
        # module docstring *names* pg_cron/cron only in prose explaining why
        # it is NOT used (matching plan.md's Non-Approach wording) -- what
        # actually matters is that no executable statement invokes it, and
        # that this module never touches Sonic prod at all.
        import inspect

        src = inspect.getsource(scheduler_mod)
        self.assertNotIn("cron.schedule", src)
        self.assertNotIn("pg_cron.schedule", src)
        self.assertNotIn("worker.db.sonic", src)
        self.assertNotIn("SONIC_DATABASE_URL", src)
        # The only SQL this module issues is the advisory lock pair, both
        # against conn_factory's connection (app-owned datastore, default
        # app.db.connection.get_connection -- never Sonic prod).
        self.assertIn("pg_try_advisory_lock", src)
        self.assertIn("pg_advisory_unlock", src)
        self.assertIs(
            scheduler_mod.get_connection, scheduler_mod.enqueue_run.__kwdefaults__["conn_factory"]
        )

    def test_c8_ac2_dispatch_and_rate_limit_seams_also_touch_no_sonic_cron_or_pg_cron(self):
        # C8's own audit trail (AC2): the NEW dispatch/rate-limit code this
        # ticket adds is re-checked the same way as the pre-existing AC2
        # guarantee above -- not assumed to inherit it for free.
        import inspect

        import worker.rate_limit as rate_limit_mod

        src = inspect.getsource(scheduler_mod)
        self.assertIn("dispatch_refresh", src)
        self.assertIn("ThreadPoolExecutor", src)
        self.assertNotIn("cron.schedule", src)
        self.assertNotIn("pg_cron.schedule", src)
        self.assertNotIn("worker.db.sonic", src)
        self.assertNotIn("SONIC_DATABASE_URL", src)

        rl_src = inspect.getsource(rate_limit_mod)
        self.assertNotIn("cron", rl_src.lower())
        self.assertNotIn("sonic", rl_src.lower())
        self.assertNotIn("SONIC_DATABASE_URL", rl_src)

    # --- C12 AC1/RK-DBLOST: swallow-and-log lock release --------------------

    def test_c12_ac1_release_recompute_lock_swallowing_errors_swallows_and_logs(self):
        """The generic helper must never let a lock-release failure
        propagate -- proven directly against the helper (no real DB, no
        `enqueue_run`), so the FUTURE C13 sweep-level `finally` reusing this
        exact helper inherits the same guarantee rather than reinventing
        its own swallow-and-log try/except (plan Addendum handoff #7)."""

        class _BoomOnCursor:
            def cursor(self):
                raise RuntimeError("simulated dead connection: cursor() failed")

        with self.assertLogs(scheduler_mod.__name__, level="ERROR") as cm:
            # Must not raise.
            scheduler_mod.release_recompute_lock_swallowing_errors(
                _BoomOnCursor(), context="unit-test"
            )
        self.assertTrue(
            any("release_failed" in line and "context=unit-test" in line for line in cm.output),
            f"expected a swallowed-release log line, got: {cm.output}",
        )

    def test_c12_ac1_a_healthy_release_still_actually_releases_via_the_wrapper(self):
        """The swallow-and-log wrapper must not turn into a no-op that skips
        the real release on the happy path -- it should call through to
        `release_recompute_lock` and only swallow if THAT raises."""
        calls = []

        class _FakeCursor:
            def __enter__(self):
                return self

            def __exit__(self, *exc_info):
                return False

            def execute(self, *a, **k):
                calls.append(a)

            def fetchone(self):
                return (None,)

        class _FakeConn:
            def cursor(self):
                return _FakeCursor()

        scheduler_mod.release_recompute_lock_swallowing_errors(_FakeConn(), context="unit-test")
        self.assertEqual(len(calls), 1)
        self.assertIn("pg_advisory_unlock", calls[0][0])

    def test_c12_ac2_mid_run_conn_loss_returns_failed_outcome_not_an_unhandled_raise(self):
        """C12 AC2 (RK-DBLOST), pure/no-DB reproduction of the defect: when
        `run_job` raises (simulating the mid-run app-DB connection loss --
        `run_job` itself wraps `conn.rollback()`, which is where a dead
        connection actually surfaces) AND the subsequent lock-release ALSO
        raises on the same dead connection, `enqueue_run` must still resolve
        to a defined `EnqueueOutcome(status="failed")`, matching AC4's
        pre-existing "no undefined race/raise" invariant this bug broke --
        never an unhandled exception escaping this call. Also asserts
        `conn.close()` still runs (AC3: no leaked lock).

        Fake connection is PHASE-labeled, not raw-call-count-based: C10's
        `reap_stale_running_runs(conn)` (landed concurrently with this
        ticket) now makes its own genuine `conn.cursor()` call BETWEEN the
        acquire and the release, inside `enqueue_run` -- counted fresh
        against the live source (`worker/scheduler.py::enqueue_run` and
        `app/persistence/job_run.py::reap_stale_running_runs`): exactly one
        `cursor()` call each for acquire, reap, and release, in that order.
        The fake lets acquire and reap SUCCEED normally (reap's own
        failure-swallowing is C10's separate concern, not what this test
        is about) and only makes the RELEASE-phase `cursor()` call raise,
        so this test exercises `release_recompute_lock_swallowing_errors`
        specifically -- the C12 mechanism it names -- instead of
        incidentally piggybacking on reap's unrelated swallow path (which
        is what a raw "raise on every call after the first" counter would
        do, whether or not that happened to still pass).
        """

        class _FakeAcquireCursor:
            def __enter__(self):
                return self

            def __exit__(self, *exc_info):
                return False

            def execute(self, *a, **k):
                pass

            def fetchone(self):
                return (True,)  # lock acquired

        class _FakeReapCursor:
            def __enter__(self):
                return self

            def __exit__(self, *exc_info):
                return False

            def execute(self, *a, **k):
                pass

            def fetchall(self):
                return []  # no stale `running` rows for the reaper to find

        class _FakeConnAcquireReapThenBoomOnRelease:
            def __init__(self):
                self.closed = False
                self.phases_seen: list = []
                self._phase = "acquire"

            def cursor(self):
                self.phases_seen.append(self._phase)
                if self._phase == "acquire":
                    self._phase = "reap"
                    return _FakeAcquireCursor()
                if self._phase == "reap":
                    self._phase = "release"
                    return _FakeReapCursor()
                # Release phase: the dead-connection failure this test
                # exists to exercise -- release_recompute_lock's OWN
                # cursor() call fails, not reap's or acquire's.
                raise RuntimeError("simulated dead connection: release failed")

            def commit(self):
                pass  # reap_stale_running_runs commits after its `with` block

            def close(self):
                self.closed = True

        fake_conn = _FakeConnAcquireReapThenBoomOnRelease()
        real_run_job = scheduler_mod.run_job

        def _boom_run_job(*args, **kwargs):
            raise RuntimeError("simulated: app-datastore connection lost mid-run")

        scheduler_mod.run_job = _boom_run_job
        try:
            outcome = enqueue_run(
                trigger="manual",
                triggered_by="c12-pure-test",
                produce_records=lambda period, run_id: [],
                conn_factory=lambda: fake_conn,
            )
        finally:
            scheduler_mod.run_job = real_run_job

        self.assertEqual(outcome.status, "failed")
        self.assertIn("simulated: app-datastore connection lost mid-run", outcome.error)
        self.assertTrue(
            fake_conn.closed,
            "conn.close() must still run even though run_job AND the lock release both raised",
        )
        self.assertEqual(
            fake_conn.phases_seen,
            ["acquire", "reap", "release"],
            "fake conn must see exactly acquire -> reap -> release cursor() calls, in that "
            "order -- proving the RuntimeError this test asserts gets swallowed is "
            "release_recompute_lock's own failure, not a miscounted/coincidental call site",
        )

    def test_c12_ac2_ac4_mid_sweep_loss_blocked_on_c13(self):
        """C13 AC9 (ADR-0028): un-skips this test -- `run_sweep` now exists,
        so C12 AC2/AC4's mid-SWEEP clause ("a mid-SWEEP loss aborts the
        sweep with a defined outcome, does not leave the advisory lock
        held ... and the incomplete month's row is left for C10's reaper")
        is directly testable. Fast, DB-free fake-connection reproduction,
        mirroring `test_c12_ac2_mid_run_conn_loss_returns_failed_outcome_
        not_an_unhandled_raise`'s own style above, applied to `run_sweep`
        instead of `enqueue_run` -- paired with a REAL `pg_terminate_
        backend` LiveDbTests version below
        (`test_c13_ac9_live_mid_sweep_connection_kill_aborts_and_leaves_lock_free`).

        Sequence: period[0]'s (fake, monkeypatched) `run_job` call succeeds;
        period[1]'s raises (simulating the app-datastore connection dying
        mid-sweep); the post-failure liveness probe `run_sweep` issues on
        the SAME connection ALSO fails (the connection really is dead, not
        just an ordinary per-period producer bug) -- proving the sweep
        aborts rather than ploughing into a third period on a broken
        connection, and that the final sweep-level lock-release attempt
        (also against the dead connection) is swallowed-and-logged via
        C12's OWN helper, not a reimplementation.
        """

        class _AcquireCursor:
            def __enter__(self):
                return self

            def __exit__(self, *exc_info):
                return False

            def execute(self, *a, **k):
                pass

            def fetchone(self):
                return (True,)  # lock acquired

        class _ReapCursor:
            def __enter__(self):
                return self

            def __exit__(self, *exc_info):
                return False

            def execute(self, *a, **k):
                pass

            def fetchall(self):
                return []  # no stale `running` rows

        class _FakeConnAliveThenDiesMidSweep:
            def __init__(self):
                self.closed = False
                self._phase = "acquire"
                self.phases_seen: list = []

            def cursor(self):
                self.phases_seen.append(self._phase)
                if self._phase == "acquire":
                    self._phase = "reap"
                    return _AcquireCursor()
                if self._phase == "reap":
                    self._phase = "dead"
                    return _ReapCursor()
                # "dead" phase: BOTH the post-failure liveness probe and the
                # final sweep-level release attempt hit a genuinely broken
                # cursor() -- the exact double failure C12's mid-run test
                # exercises for enqueue_run, applied here to run_sweep.
                raise RuntimeError("simulated dead connection: cursor() failed")

            def commit(self):
                pass

            def close(self):
                self.closed = True

        periods = scheduler_mod.sweep_periods(today=date(2026, 7, 19), backfill_months=1)
        self.assertEqual(len(periods), 2)  # [2026-06-01, 2026-07-01]

        call_count = {"n": 0}

        def _run_job_first_ok_second_dies(
            conn, *, trigger, triggered_by, period, produce_records, grain="month"
        ):
            call_count["n"] += 1
            if call_count["n"] == 1:
                return scheduler_mod.RunResult(run_id=1, status="succeeded", stats={})
            raise RuntimeError("simulated: app-datastore connection lost mid-sweep")

        fake_conn = _FakeConnAliveThenDiesMidSweep()
        real_run_job = scheduler_mod.run_job
        scheduler_mod.run_job = _run_job_first_ok_second_dies
        try:
            with self.assertLogs(scheduler_mod.__name__, level="ERROR") as cm:
                outcome = scheduler_mod.run_sweep(
                    trigger="scheduled",
                    produce_records_factory=lambda: (lambda p, r: []),
                    conn_factory=lambda: fake_conn,
                    today=date(2026, 7, 19),
                    backfill_months=1,
                )
        finally:
            scheduler_mod.run_job = real_run_job

        self.assertEqual(outcome.status, "aborted_mid_sweep")
        self.assertEqual(len(outcome.periods), 2)
        self.assertEqual(outcome.periods[0].status, "succeeded")
        self.assertEqual(outcome.periods[0].period, periods[0])
        self.assertEqual(outcome.periods[1].status, "failed")
        self.assertEqual(outcome.periods[1].period, periods[1])
        self.assertIn(
            "simulated: app-datastore connection lost mid-sweep", outcome.periods[1].error
        )

        # C12 AC1 (not reinvented): the sweep-level release failure on this
        # same dead connection is swallowed-and-logged via
        # release_recompute_lock_swallowing_errors, never masking the
        # aborted_mid_sweep outcome above.
        self.assertTrue(
            any(
                "release_failed" in line and "context=run_sweep" in line for line in cm.output
            ),
            f"expected the swallowed sweep-level release log line, got: {cm.output}",
        )
        # C12 AC3: conn.close() still runs unconditionally (the session-
        # level advisory lock auto-releases on connection close regardless
        # of whether the explicit unlock call itself succeeded).
        self.assertTrue(fake_conn.closed)

    def test_c13_run_sweep_continues_past_a_healthy_conn_per_period_failure(self):
        """The COMPLEMENT of the mid-sweep-abort test above: if a period's
        `run_job` call raises but the connection is STILL genuinely usable
        afterward (an ordinary per-period producer bug, not a connection
        loss), the sweep must NOT abort -- it continues to the remaining
        periods and ends 'completed_with_period_failures', not
        'aborted_mid_sweep'. This is what keeps one bad backfilled month
        from blocking the current month (last in order) from running
        (ADR-0023 SS3)."""
        periods = scheduler_mod.sweep_periods(today=date(2026, 7, 19), backfill_months=1)
        self.assertEqual(len(periods), 2)

        call_count = {"n": 0}

        def _run_job_first_fails_second_ok(
            conn, *, trigger, triggered_by, period, produce_records, grain="month"
        ):
            call_count["n"] += 1
            if call_count["n"] == 1:
                raise RuntimeError("simulated: ordinary per-period producer bug, conn still fine")
            return scheduler_mod.RunResult(run_id=2, status="succeeded", stats={})

        real_run_job = scheduler_mod.run_job
        scheduler_mod.run_job = _run_job_first_fails_second_ok
        try:
            outcome = scheduler_mod.run_sweep(
                trigger="scheduled",
                produce_records_factory=lambda: (lambda p, r: []),
                conn_factory=lambda: _FakeSweepConn(),  # cursor() never dies -- always healthy
                today=date(2026, 7, 19),
                backfill_months=1,
            )
        finally:
            scheduler_mod.run_job = real_run_job

        self.assertEqual(outcome.status, "completed_with_period_failures")
        self.assertEqual(len(outcome.periods), 2)
        self.assertEqual(outcome.periods[0].status, "failed")
        self.assertEqual(outcome.periods[0].period, periods[0])
        self.assertEqual(outcome.periods[1].status, "succeeded")
        self.assertEqual(outcome.periods[1].period, periods[1])

    def test_c13_ac2_run_sweep_skipped_concurrent_when_lock_already_held_touches_no_period(self):
        """AC2: the sweep-level lock is a SINGLE try -- if it's already
        held (e.g. by another in-flight sweep or a single-run `enqueue_run`
        caller), `run_sweep` returns `skipped_concurrent` immediately and
        calls `run_job` for NO period at all -- the same 'defined outcome,
        not a race' guarantee `enqueue_run` already provides for the
        single-run case, at the sweep level."""

        class _LockBusyCursor(_FakeSweepCursor):
            def fetchone(self):
                if "pg_try_advisory_lock" in self._sql:
                    return (False,)
                return None

        class _LockBusyConn(_FakeSweepConn):
            def cursor(self):
                return _LockBusyCursor()

        calls = []

        def _run_job_must_not_be_called(*a, **k):
            calls.append(1)
            raise AssertionError("run_job must not be called when the sweep-level lock is busy")

        real_run_job = scheduler_mod.run_job
        scheduler_mod.run_job = _run_job_must_not_be_called
        try:
            outcome = scheduler_mod.run_sweep(
                trigger="scheduled",
                produce_records_factory=lambda: (lambda p, r: []),
                conn_factory=lambda: _LockBusyConn(),
            )
        finally:
            scheduler_mod.run_job = real_run_job

        self.assertEqual(outcome.status, "skipped_concurrent")
        self.assertEqual(outcome.periods, [])
        self.assertEqual(calls, [])

    def test_c13_ac2_run_sweep_source_reuses_c12s_swallow_and_log_release_helper(self):
        """AC2: 'The sweep-level lock finally swallow-and-logs release
        failures (C12 AC1)' -- structurally verified against the live
        source, the same style this file already uses for AC2's Sonic/
        cron absence checks: `run_sweep` must call `release_recompute_
        lock_swallowing_errors` (C12's existing helper), not define its own
        second swallow-and-log try/except around `release_recompute_lock`."""
        import inspect

        src = inspect.getsource(scheduler_mod.run_sweep)
        self.assertIn("release_recompute_lock_swallowing_errors(conn", src)
        # Not a second, parallel bare try/except around release_recompute_lock
        # -- release_recompute_lock itself (without the swallowing wrapper)
        # must not appear as a direct call in run_sweep's own body.
        self.assertNotIn("release_recompute_lock(conn)", src)

    # --- C13 AC1/AC5: shared period-window helper ---------------------------

    def test_c13_ac1_sweep_periods_default_width_oldest_to_newest_ends_on_current(self):
        periods = scheduler_mod.sweep_periods(today=date(2026, 7, 19))
        self.assertEqual(
            periods, [date(2026, 5, 1), date(2026, 6, 1), date(2026, 7, 1)]
        )  # default RECOMPUTE_BACKFILL_MONTHS=2 -> 1+2=3 periods
        self.assertEqual(periods, sorted(periods))
        self.assertEqual(periods[-1], date(2026, 7, 1), "must end on the current month")

    def test_c13_ac1_sweep_periods_honors_explicit_backfill_months(self):
        self.assertEqual(
            scheduler_mod.sweep_periods(today=date(2026, 7, 19), backfill_months=0),
            [date(2026, 7, 1)],
        )
        self.assertEqual(
            scheduler_mod.sweep_periods(today=date(2026, 1, 15), backfill_months=1),
            [date(2025, 12, 1), date(2026, 1, 1)],
            "must correctly cross a year boundary",
        )
        self.assertEqual(
            len(scheduler_mod.sweep_periods(today=date(2026, 7, 19), backfill_months=5)), 6
        )

    def test_c13_ac1_sweep_periods_rejects_negative_backfill_months(self):
        with self.assertRaises(ValueError):
            scheduler_mod.sweep_periods(today=date(2026, 7, 19), backfill_months=-1)

    def test_c13_ac5_sweep_periods_reads_recompute_backfill_months_env_override(self):
        """AC5: RECOMPUTE_BACKFILL_MONTHS is resolved fresh (not cached at
        import time) via worker.config.get_recompute_backfill_months."""
        import worker.config as config_mod

        real_load_dotenv = config_mod.load_dotenv
        config_mod.load_dotenv = lambda path=".env": None
        try:
            os.environ["RECOMPUTE_BACKFILL_MONTHS"] = "1"
            try:
                periods = scheduler_mod.sweep_periods(today=date(2026, 7, 19))
            finally:
                del os.environ["RECOMPUTE_BACKFILL_MONTHS"]
        finally:
            config_mod.load_dotenv = real_load_dotenv

        self.assertEqual(periods, [date(2026, 6, 1), date(2026, 7, 1)])

    def test_c13_ac5_validate_period_within_window_accepts_every_sweep_period(self):
        today = date(2026, 7, 19)
        for p in scheduler_mod.sweep_periods(today=today):
            scheduler_mod.validate_period_within_window(p, today=today)  # must not raise

    def test_c13_ac5_validate_period_within_window_rejects_a_too_old_period(self):
        today = date(2026, 7, 19)
        too_old = date(2026, 4, 1)  # one month older than the default window's start
        self.assertNotIn(too_old, scheduler_mod.sweep_periods(today=today))
        with self.assertRaises(scheduler_mod.PeriodOutsideWindowError):
            scheduler_mod.validate_period_within_window(too_old, today=today)

    def test_c13_ac5_validate_period_within_window_rejects_a_future_period(self):
        today = date(2026, 7, 19)
        future = date(2026, 8, 1)
        with self.assertRaises(scheduler_mod.PeriodOutsideWindowError):
            scheduler_mod.validate_period_within_window(future, today=today)

    def test_c13_ac5_sweep_and_validate_never_independently_drift(self):
        """The sweep's own window and the validator's own window are LITERALLY
        the same function call (`sweep_periods`) -- not two independently
        maintained bounds that could silently diverge (plan.md Addendum's
        explicit warning, AC5)."""
        today = date(2026, 3, 1)
        window = scheduler_mod.sweep_periods(today=today, backfill_months=3)
        for candidate in [date(2025, 11, 1), date(2025, 12, 1), date(2026, 1, 1),
                           date(2026, 2, 1), date(2026, 3, 1), date(2026, 4, 1)]:
            raises = candidate not in window
            if raises:
                with self.assertRaises(scheduler_mod.PeriodOutsideWindowError):
                    scheduler_mod.validate_period_within_window(
                        candidate, today=today, backfill_months=3
                    )
            else:
                scheduler_mod.validate_period_within_window(
                    candidate, today=today, backfill_months=3
                )  # must not raise


class BC7PureTests(unittest.TestCase):
    """BC7 (specs/003-daily-granularity-and-llm-vendor-split/tasks.md; plan.md
    C9; ADR-0031 SS1/SS2/SS3/SS5/SS6): the day-grain sweep window, the
    per-tick dual-cadence lock hold, and `dispatch_refresh`'s new day-window
    bound-check -- all pure/no-DB (`run_job` itself is monkeypatched, exactly
    like the pre-existing `SharedPathTests`/`PureTests` style in this file)."""

    # ---- AC1: sweep_days is the day analogue of sweep_periods ------------

    def test_ac1_sweep_days_default_width_oldest_to_newest_ends_on_today(self):
        days = scheduler_mod.sweep_days(today=date(2026, 7, 22))
        self.assertEqual(
            days, [date(2026, 7, 20), date(2026, 7, 21), date(2026, 7, 22)]
        )  # default DAILY_RECOMPUTE_BACKFILL_DAYS=2 -> 1+2=3 days
        self.assertEqual(days, sorted(days))
        self.assertEqual(days[-1], date(2026, 7, 22), "must end on today")

    def test_ac1_sweep_days_honors_explicit_backfill_days(self):
        self.assertEqual(
            scheduler_mod.sweep_days(today=date(2026, 7, 22), backfill_days=0),
            [date(2026, 7, 22)],
        )
        self.assertEqual(
            scheduler_mod.sweep_days(today=date(2026, 1, 2), backfill_days=3),
            [date(2025, 12, 30), date(2025, 12, 31), date(2026, 1, 1), date(2026, 1, 2)],
            "must correctly cross a year boundary",
        )

    def test_ac1_sweep_days_rejects_negative_backfill_days(self):
        with self.assertRaises(ValueError):
            scheduler_mod.sweep_days(today=date(2026, 7, 22), backfill_days=-1)

    def test_ac1_sweep_days_reads_daily_recompute_backfill_days_env_override(self):
        import worker.config as config_mod

        real_load_dotenv = config_mod.load_dotenv
        config_mod.load_dotenv = lambda path=".env": None
        try:
            os.environ["DAILY_RECOMPUTE_BACKFILL_DAYS"] = "1"
            try:
                days = scheduler_mod.sweep_days(today=date(2026, 7, 22))
            finally:
                del os.environ["DAILY_RECOMPUTE_BACKFILL_DAYS"]
        finally:
            config_mod.load_dotenv = real_load_dotenv

        self.assertEqual(days, [date(2026, 7, 21), date(2026, 7, 22)])

    # ---- AC5: validate_day_within_window, the day analogue -----------------

    def test_ac5_validate_day_within_window_accepts_every_sweep_day(self):
        today = date(2026, 7, 22)
        for d in scheduler_mod.sweep_days(today=today):
            scheduler_mod.validate_day_within_window(d, today=today)  # must not raise

    def test_ac5_validate_day_within_window_rejects_a_too_old_day(self):
        today = date(2026, 7, 22)
        too_old = date(2026, 7, 1)
        self.assertNotIn(too_old, scheduler_mod.sweep_days(today=today))
        with self.assertRaises(scheduler_mod.PeriodOutsideWindowError):
            scheduler_mod.validate_day_within_window(too_old, today=today)

    def test_ac5_validate_day_within_window_rejects_a_future_day(self):
        today = date(2026, 7, 22)
        future = date(2026, 7, 23)
        with self.assertRaises(scheduler_mod.PeriodOutsideWindowError):
            scheduler_mod.validate_day_within_window(future, today=today)

    # ---- AC1: run_daily_sweep runs each day as grain='day' ------------------

    def test_ac1_run_daily_sweep_runs_each_day_as_grain_day_single_period_job_run(self):
        periods_seen = []

        def _spy_run_job(conn, *, trigger, triggered_by, period, produce_records, grain="month"):
            periods_seen.append((period, grain))
            return scheduler_mod.RunResult(run_id=len(periods_seen), status="succeeded", stats={})

        real_run_job = scheduler_mod.run_job
        scheduler_mod.run_job = _spy_run_job
        try:
            outcome = scheduler_mod.run_daily_sweep(
                trigger="scheduled",
                produce_records_factory=lambda: (lambda p, r: []),
                conn_factory=lambda: _FakeSweepConn(),
                today=date(2026, 7, 22),
            )
        finally:
            scheduler_mod.run_job = real_run_job

        self.assertEqual(outcome.status, "completed")
        expected_days = scheduler_mod.sweep_days(today=date(2026, 7, 22))
        self.assertEqual(periods_seen, [(d, "day") for d in expected_days])

    def test_isolation_fix_a_sonic_connection_failure_at_factory_build_time_does_not_crash_the_sweep(self):
        """Live-crash regression test (2026-07-22): a sponsor's multi-day
        backfill via `RecomputeScheduler._run_scheduled()` crashed the whole
        script with an unhandled `psycopg2.OperationalError: could not
        translate host name "proddashboarddatabase.postgres.database.azure.com"
        to address` -- raised by `SonicDB()` construction inside
        `app.web.refresh._production_produce_records_factory_for_categories`,
        i.e. inside `produce_records_factory()`, called once per day by
        `_run_period_batch`'s loop (the shared core `run_daily_sweep`,
        `run_sweep`, and `_run_scheduled` all use).

        Before the fix, `produce_records_factory()` was called OUTSIDE this
        loop's try/except -- so day N's Sonic DNS failure propagated straight
        out of `run_daily_sweep`/the whole process, and days N+1..last in the
        window were never attempted at all. This test reproduces that exact
        shape with a real `psycopg2.OperationalError` (not a generic stand-in
        exception) raised from the FACTORY call itself (never from inside
        `run_job`), over a 3-day window, and asserts every other day still
        runs: day 2 fails, but days 1 and 3 both still complete."""
        import psycopg2

        periods = scheduler_mod.sweep_days(today=date(2026, 7, 22), backfill_days=2)
        self.assertEqual(len(periods), 3)

        call_count = {"n": 0}

        def _factory_dies_on_second_day():
            call_count["n"] += 1
            if call_count["n"] == 2:
                raise psycopg2.OperationalError(
                    'could not translate host name '
                    '"proddashboarddatabase.postgres.database.azure.com" to address: '
                    'Temporary failure in name resolution'
                )
            return lambda period, run_id: []

        def _spy_run_job(conn, *, trigger, triggered_by, period, produce_records, grain="month"):
            return scheduler_mod.RunResult(run_id=1, status="succeeded", stats={})

        real_run_job = scheduler_mod.run_job
        scheduler_mod.run_job = _spy_run_job
        try:
            # Must not raise -- this is the exact call shape (via
            # run_daily_sweep, which _run_scheduled's daily half also drives
            # through _run_period_batch) that crashed the sponsor's terminal.
            outcome = scheduler_mod.run_daily_sweep(
                trigger="scheduled",
                produce_records_factory=_factory_dies_on_second_day,
                conn_factory=lambda: _FakeSweepConn(),  # app datastore conn -- never touched by Sonic
                today=date(2026, 7, 22),
                backfill_days=2,
            )
        finally:
            scheduler_mod.run_job = real_run_job

        self.assertEqual(outcome.status, "completed_with_period_failures")
        self.assertEqual(len(outcome.periods), 3)
        self.assertEqual(outcome.periods[0].status, "succeeded")
        self.assertEqual(outcome.periods[0].period, periods[0])
        self.assertEqual(outcome.periods[1].status, "failed")
        self.assertEqual(outcome.periods[1].period, periods[1])
        self.assertIn("OperationalError", outcome.periods[1].error)
        self.assertIn("name resolution", outcome.periods[1].error)
        # The day AFTER the failed one was still attempted -- the whole
        # point of this fix (part 3 of the isolation gap).
        self.assertEqual(outcome.periods[2].status, "succeeded")
        self.assertEqual(outcome.periods[2].period, periods[2])
        self.assertEqual(call_count["n"], 3)

    # ---- AC2: _run_scheduled holds ONE lock across BOTH sweeps -------------

    def test_ac2_run_scheduled_holds_the_lock_across_both_the_daily_and_monthly_sweep(self):
        """Proves the lock is genuinely held CONTINUOUSLY across both
        halves of one tick -- not released-and-reacquired between them --
        by asserting a second, independent connection cannot acquire it at
        ANY point during `_run_scheduled`'s own run_job calls, daily OR
        monthly."""
        lock_states_seen = []

        class _RealLockFakeConn(_FakeSweepConn):
            """Delegates the advisory-lock SQL to a REAL, session-scoped
            in-memory flag shared across every connection this test opens,
            so a second 'connection' genuinely observes the first one's
            held lock -- unlike `_FakeSweepCursor`, which always reports
            lock-acquired regardless of caller."""

        held = {"by": None}

        class _SharedLockCursor:
            def __init__(self, owner_id):
                self._owner_id = owner_id

            def __enter__(self):
                return self

            def __exit__(self, *exc_info):
                return False

            def execute(self, sql, params=None):
                self._sql = sql

            def fetchone(self):
                if "pg_try_advisory_lock" in self._sql:
                    if held["by"] is None:
                        held["by"] = self._owner_id
                        return (True,)
                    return (held["by"] == self._owner_id,)
                if "pg_advisory_unlock" in self._sql:
                    if held["by"] == self._owner_id:
                        held["by"] = None
                    return (True,)
                return None

            def fetchall(self):
                return []

        class _SharedLockConn:
            def __init__(self, owner_id):
                self._owner_id = owner_id
                self.closed = False

            def cursor(self):
                return _SharedLockCursor(self._owner_id)

            def commit(self):
                pass

            def close(self):
                self.closed = True

        def _spy_run_job(conn, *, trigger, triggered_by, period, produce_records, grain="month"):
            # While THIS run_job call is "in flight", probe with a SECOND,
            # independent connection -- it must NEVER acquire the lock.
            probe = _SharedLockConn(owner_id="probe")
            acquired = scheduler_mod.try_acquire_recompute_lock(probe)
            lock_states_seen.append((grain, period, acquired))
            return scheduler_mod.RunResult(run_id=1, status="succeeded", stats={})

        real_run_job = scheduler_mod.run_job
        scheduler_mod.run_job = _spy_run_job
        try:
            sched = RecomputeScheduler(
                produce_records_factory=lambda: (lambda period, run_id: []),
                conn_factory=lambda: _SharedLockConn(owner_id="tick"),
            )
            sched._run_scheduled()
        finally:
            scheduler_mod.run_job = real_run_job

        self.assertGreater(len(lock_states_seen), 1)
        self.assertTrue(
            all(acquired is False for _, _, acquired in lock_states_seen),
            f"a second connection acquired the lock mid-tick (daily or monthly half): "
            f"{lock_states_seen}",
        )
        # After the tick, the lock is free again -- released exactly once.
        probe = _SharedLockConn(owner_id="post-tick-probe")
        self.assertTrue(scheduler_mod.try_acquire_recompute_lock(probe))

    def test_ac2_a_busy_lock_skips_both_sweeps_with_no_period_attempted(self):
        calls = []

        def _run_job_must_not_be_called(*a, **k):
            calls.append(1)
            raise AssertionError("run_job must not be called when the tick-level lock is busy")

        class _LockBusyCursor(_FakeSweepCursor):
            def fetchone(self):
                if "pg_try_advisory_lock" in self._sql:
                    return (False,)
                return None

        class _LockBusyConn(_FakeSweepConn):
            def cursor(self):
                return _LockBusyCursor()

        real_run_job = scheduler_mod.run_job
        scheduler_mod.run_job = _run_job_must_not_be_called
        try:
            sched = RecomputeScheduler(
                produce_records_factory=lambda: (lambda period, run_id: []),
                conn_factory=lambda: _LockBusyConn(),
            )
            dual_outcome = sched._run_scheduled()
        finally:
            scheduler_mod.run_job = real_run_job

        self.assertEqual(dual_outcome.daily.status, "skipped_concurrent")
        self.assertEqual(dual_outcome.monthly.status, "skipped_concurrent")
        self.assertEqual(calls, [])

    # ---- AC5: dispatch_refresh accepts grain and bounds a day period -------

    def test_ac5_dispatch_refresh_day_grain_rejects_an_out_of_window_day(self):
        sched = RecomputeScheduler(
            produce_records_factory=lambda: (lambda period, run_id: []),
        )
        try:
            with self.assertRaises(scheduler_mod.PeriodOutsideWindowError):
                sched.dispatch_refresh(
                    triggered_by="qa@example.com", grain="day", period=date(2020, 1, 1),
                )
        finally:
            sched.shutdown(wait=True)

    def test_ac5_dispatch_refresh_day_grain_accepts_an_in_window_day_and_uses_daily_factory(self):
        calls = []

        def _daily_factory():
            def _produce(period, run_id):
                calls.append(("daily", period))
                return []
            return _produce

        def _monthly_factory():
            def _produce(period, run_id):
                calls.append(("monthly", period))
                return []
            return _produce

        real_run_job = scheduler_mod.run_job

        def _spy_run_job(conn, *, trigger, triggered_by, period, produce_records, grain="month"):
            produce_records(period, 1)
            return scheduler_mod.RunResult(run_id=1, status="succeeded", stats={})

        scheduler_mod.run_job = _spy_run_job
        try:
            sched = RecomputeScheduler(
                produce_records_factory=lambda: (lambda p, r: calls.append(("legacy", p)) or []),
                daily_produce_records_factory=_daily_factory,
                monthly_produce_records_factory=_monthly_factory,
                conn_factory=lambda: _FakeSweepConn(),
            )
            today = date.today()
            outcome = sched.dispatch_refresh(
                triggered_by="qa@example.com", grain="day", period=today,
            )
            outcome.future.result(timeout=5)
        finally:
            scheduler_mod.run_job = real_run_job
            sched.shutdown(wait=True)

        self.assertEqual(outcome.status, "dispatched")
        self.assertEqual(outcome.grain, "day")
        self.assertEqual(outcome.period, today)
        self.assertEqual(calls, [("daily", today)], "grain='day' must use the DAILY factory, not the legacy one")

    def test_ac5_dispatch_refresh_month_grain_default_is_unchanged_no_window_check_here(self):
        """The `grain="month"` (default) path performs NO bound-check inside
        `dispatch_refresh` itself -- that remains the CALLER's job (e.g.
        `app/web/refresh.py`), exactly as before this ticket. An
        out-of-window month period is accepted here without raising."""
        real_run_job = scheduler_mod.run_job
        scheduler_mod.run_job = lambda conn, **kwargs: scheduler_mod.RunResult(
            run_id=1, status="succeeded", stats={}
        )
        try:
            sched = RecomputeScheduler(
                produce_records_factory=lambda: (lambda p, r: []),
                conn_factory=lambda: _FakeSweepConn(),
            )
            far_past_month = date(2000, 1, 1)
            outcome = sched.dispatch_refresh(triggered_by="qa@example.com", period=far_past_month)
            outcome.future.result(timeout=5)
        finally:
            scheduler_mod.run_job = real_run_job
            sched.shutdown(wait=True)

        self.assertEqual(outcome.status, "dispatched")
        self.assertEqual(outcome.grain, "month")
        self.assertEqual(outcome.period, far_past_month)


class SharedPathTests(unittest.TestCase):
    """C13 (ADR-0021/0022/0023): pre-C13, the scheduled cadence and an
    on-demand caller (T20) shared one enqueue path (`enqueue_run` itself).
    Post-C13, `_run_scheduled` is a SWEEP (`run_sweep`, AC1/AC2) and no
    longer calls `enqueue_run` at all (it would re-acquire the lock per
    period, ADR-0023 SS2); `trigger_now` is UNCHANGED (C8 AC7) and still
    calls `enqueue_run`. What both paths still genuinely share is C14's
    single-source-of-truth persistence seam, `app.persistence.job_run.
    run_job` -- proven here by spying on THAT symbol instead.

    BC7 UPDATE (ADR-0031 SS1/SS2/SS3): `_run_scheduled` is now a DUAL-
    CADENCE tick (daily sweep then monthly sweep, one lock) returning a
    `DualSweepOutcome`, not a single `SweepOutcome` -- the two tests below
    that exercise `_run_scheduled` directly are updated accordingly (this
    is the exact, deliberate behavior change BC7's own acceptance criteria
    require, not an incidental test-suite drift)."""

    def test_run_scheduled_sweeps_via_run_job_trigger_now_still_uses_enqueue_run(self):
        run_job_calls = []
        real_run_job = scheduler_mod.run_job

        def _spy_run_job(conn, *, trigger, triggered_by, period, produce_records, grain="month"):
            run_job_calls.append((trigger, period, grain))
            return scheduler_mod.RunResult(run_id=len(run_job_calls), status="succeeded", stats={})

        enqueue_run_calls = []
        real_enqueue_run = scheduler_mod.enqueue_run

        def _spy_enqueue_run(**kwargs):
            enqueue_run_calls.append(kwargs["trigger"])
            return real_enqueue_run(**kwargs)

        scheduler_mod.run_job = _spy_run_job
        scheduler_mod.enqueue_run = _spy_enqueue_run
        try:
            sched = RecomputeScheduler(
                produce_records_factory=lambda: (lambda period, run_id: []),
                scheduled_triggered_by=None,
                conn_factory=lambda: _FakeSweepConn(),
            )
            dual_outcome = sched._run_scheduled()
        finally:
            scheduler_mod.run_job = real_run_job
            scheduler_mod.enqueue_run = real_enqueue_run

        # _run_scheduled: N run_job calls, ALL trigger="scheduled", NO
        # enqueue_run call at all (it bypasses enqueue_run's own per-call
        # lock entirely -- ADR-0023 SS2). BC7: now spans BOTH grains.
        self.assertGreater(len(run_job_calls), 1, "a tick must be more than one run_job call")
        self.assertTrue(all(t == "scheduled" for t, _, _ in run_job_calls))
        self.assertEqual(enqueue_run_calls, [])
        self.assertIn(dual_outcome.daily.status, ("completed", "completed_with_period_failures"))
        self.assertIn(dual_outcome.monthly.status, ("completed", "completed_with_period_failures"))
        # BC7 AC3: day-run job_run rows are grain='day', vendor_saas rows grain='month'.
        grains_seen = {g for _, _, g in run_job_calls}
        self.assertEqual(grains_seen, {"day", "month"})

        # trigger_now: still exactly one enqueue_run call, which itself
        # calls the SAME run_job symbol underneath (C14's seam) -- proven
        # by the real (non-DB) LiveDbTests coverage elsewhere; here we only
        # need trigger_now to still be an enqueue_run caller.
        real_run_job2 = scheduler_mod.run_job
        scheduler_mod.run_job = _spy_run_job
        try:
            sched2 = RecomputeScheduler(
                produce_records_factory=lambda: (lambda period, run_id: []),
                conn_factory=lambda: _FakeSweepConn(),
            )
            sched2.trigger_now(triggered_by="finops-admin@example.com")
        finally:
            scheduler_mod.run_job = real_run_job2

        self.assertIs(
            scheduler_mod.RecomputeScheduler.trigger_now.__globals__["enqueue_run"],
            real_enqueue_run,
        )

    def test_c13_ac1_scheduled_run_targets_the_sweep_window_oldest_to_newest(self):
        """AC1, extended by BC7 AC2: a scheduled tick's run_job calls must
        be for EXACTLY `sweep_days()`'s periods (grain='day') FOLLOWED BY
        EXACTLY `sweep_periods()`'s periods (grain='month'), each in its
        own exact oldest -> newest order -- not just "more than one", and
        not some other set/order (ADR-0031 SS3: daily sweep runs first)."""
        periods_seen = []
        real_run_job = scheduler_mod.run_job

        def _spy_run_job(conn, *, trigger, triggered_by, period, produce_records, grain="month"):
            periods_seen.append((period, grain))
            return scheduler_mod.RunResult(run_id=len(periods_seen), status="succeeded", stats={})

        scheduler_mod.run_job = _spy_run_job
        try:
            sched = RecomputeScheduler(
                produce_records_factory=lambda: (lambda period, run_id: []),
                conn_factory=lambda: _FakeSweepConn(),
            )
            sched._run_scheduled()
        finally:
            scheduler_mod.run_job = real_run_job

        daily_periods_seen = [p for p, g in periods_seen if g == "day"]
        monthly_periods_seen = [p for p, g in periods_seen if g == "month"]

        self.assertEqual(daily_periods_seen, scheduler_mod.sweep_days())
        self.assertEqual(monthly_periods_seen, scheduler_mod.sweep_periods())
        self.assertEqual(daily_periods_seen, sorted(daily_periods_seen), "must be oldest -> newest")
        self.assertEqual(monthly_periods_seen, sorted(monthly_periods_seen), "must be oldest -> newest")
        self.assertEqual(daily_periods_seen[-1], date.today(), "daily sweep must end on today")
        self.assertEqual(
            monthly_periods_seen[-1], scheduler_mod.current_period(), "must end on current month"
        )
        self.assertEqual(
            [g for _, g in periods_seen],
            ["day"] * len(daily_periods_seen) + ["month"] * len(monthly_periods_seen),
            "the daily sweep must run to completion BEFORE the monthly sweep starts (ADR-0031 SS3)",
        )


class DispatchPureTests(unittest.TestCase):
    """C8 AC4/AC5: `RecomputeScheduler.dispatch_refresh`'s rate-limit hook,
    exercised without any database -- a refusal must short-circuit before
    ANY DB connection or producer construction is attempted."""

    def test_rate_limited_call_never_touches_conn_factory_or_produce_records_factory(self):
        class _AlwaysRefuse:
            def allow(self, key):
                return False

        def _conn_factory_must_not_be_called():
            raise AssertionError("conn_factory must not be called when rate-limited")

        def _produce_records_factory_must_not_be_called():
            raise AssertionError("produce_records_factory must not be called when rate-limited")

        sched = RecomputeScheduler(
            produce_records_factory=_produce_records_factory_must_not_be_called,
            conn_factory=_conn_factory_must_not_be_called,
            dispatch_rate_limiter=_AlwaysRefuse(),
        )
        try:
            outcome = sched.dispatch_refresh(triggered_by="qa@example.com")
        finally:
            sched.shutdown(wait=True)

        self.assertEqual(outcome.status, "rate_limited")
        self.assertIsNone(outcome.future)
        self.assertIsNone(outcome.period)

    def test_per_call_rate_limiter_overrides_the_constructor_default(self):
        class _AlwaysAllow:
            def allow(self, key):
                return True

        class _AlwaysRefuse:
            def allow(self, key):
                return False

        calls = []
        sched = RecomputeScheduler(
            produce_records_factory=lambda: (lambda period, run_id: calls.append((period, run_id)) or []),
            conn_factory=lambda: (_ for _ in ()).throw(AssertionError("no DB in this pure test")),
            dispatch_rate_limiter=_AlwaysAllow(),
        )
        try:
            outcome = sched.dispatch_refresh(triggered_by="qa@example.com", rate_limiter=_AlwaysRefuse())
        finally:
            sched.shutdown(wait=True)

        self.assertEqual(outcome.status, "rate_limited")

    def test_default_rate_limiter_is_no_rate_limiter_when_unconfigured(self):
        from worker.rate_limit import NoRateLimiter

        sched = RecomputeScheduler(produce_records_factory=lambda: (lambda period, run_id: []))
        try:
            self.assertIsInstance(sched._dispatch_rate_limiter, NoRateLimiter)
        finally:
            sched.shutdown(wait=True)


class DefaultProduceRecordsFactoryAzureWiringTests(unittest.TestCase):
    """AC4 criterion 4 (specs/002-azure-live-cost-source/tasks.md):
    `default_produce_records_factory` supplies a fresh `AzureBucketReportProvider`
    per run, constructed from `worker.config`'s own getters -- Azure
    participates on the exact same `run_sweep`/`RecomputeScheduler` 6-hour
    tick as every other category, no separate schedule/cron/timer. Pure/
    no-DB: `app.compute.orchestrator.run_orchestrator` itself is
    monkeypatched out so these tests only prove the WIRING (what gets
    passed to it), matching this file's own SharedPathTests style -- the
    orchestrator's OWN Azure-wiring behavior is exercised directly in
    tests/test_orchestrator.py::TestAC4AzureOrchestratorWiring.
    """

    def _patch_run_orchestrator(self, fake):
        import app.compute.orchestrator as orchestrator_mod

        real = orchestrator_mod.run_orchestrator
        orchestrator_mod.run_orchestrator = fake
        return real

    def _unpatch_run_orchestrator(self, real):
        import app.compute.orchestrator as orchestrator_mod

        orchestrator_mod.run_orchestrator = real

    def test_default_produce_records_factory_passes_a_real_azure_bucket_report_provider(self):
        from app.compute.azure_infra_cost import AzureBucketReportProvider
        from app.compute.orchestrator import OrchestratorResult

        captured = {}

        def _fake_run_orchestrator(**kwargs):
            captured["kwargs"] = kwargs
            return OrchestratorResult(records=[], cell_errors={})

        real = self._patch_run_orchestrator(_fake_run_orchestrator)
        try:
            produce = scheduler_mod.default_produce_records_factory(in_scope_org_ids=["1"])
            produce(date(2026, 7, 1), 1)
        finally:
            self._unpatch_run_orchestrator(real)

        self.assertIn("azure_provider", captured["kwargs"])
        self.assertIsInstance(captured["kwargs"]["azure_provider"], AzureBucketReportProvider)

    def test_a_fresh_provider_is_constructed_per_factory_call_not_reused(self):
        from app.compute.orchestrator import OrchestratorResult

        captured = []

        def _fake_run_orchestrator(**kwargs):
            captured.append(kwargs["azure_provider"])
            return OrchestratorResult(records=[], cell_errors={})

        real = self._patch_run_orchestrator(_fake_run_orchestrator)
        try:
            scheduler_mod.default_produce_records_factory(in_scope_org_ids=["1"])(date(2026, 7, 1), 1)
            scheduler_mod.default_produce_records_factory(in_scope_org_ids=["1"])(date(2026, 8, 1), 2)
        finally:
            self._unpatch_run_orchestrator(real)

        self.assertEqual(len(captured), 2)
        self.assertIsNot(
            captured[0], captured[1],
            "each factory call must build its OWN provider -- matching the pre-existing "
            "'fresh producer per run' contract this module's own docstring describes -- "
            "not reuse a single provider across runs (which would keep memoizing a stale report).",
        )

    def test_caller_supplied_azure_provider_overrides_the_auto_constructed_default(self):
        from app.compute.orchestrator import OrchestratorResult

        sentinel = object()
        captured = {}

        def _fake_run_orchestrator(**kwargs):
            captured["azure_provider"] = kwargs.get("azure_provider")
            return OrchestratorResult(records=[], cell_errors={})

        real = self._patch_run_orchestrator(_fake_run_orchestrator)
        try:
            produce = scheduler_mod.default_produce_records_factory(
                in_scope_org_ids=["1"], azure_provider=sentinel,
            )
            produce(date(2026, 7, 1), 1)
        finally:
            self._unpatch_run_orchestrator(real)

        self.assertIs(captured["azure_provider"], sentinel)

    def test_explicit_none_azure_provider_disables_azure_wiring_for_that_call(self):
        """A caller can explicitly pass azure_provider=None to opt out of
        Azure wiring entirely for a given call -- distinct from simply
        omitting the kwarg (which auto-constructs a real provider)."""
        from app.compute.orchestrator import OrchestratorResult

        captured = {}

        def _fake_run_orchestrator(**kwargs):
            captured["kwargs"] = kwargs
            return OrchestratorResult(records=[], cell_errors={})

        real = self._patch_run_orchestrator(_fake_run_orchestrator)
        try:
            produce = scheduler_mod.default_produce_records_factory(
                in_scope_org_ids=["1"], azure_provider=None,
            )
            produce(date(2026, 7, 1), 1)
        finally:
            self._unpatch_run_orchestrator(real)

        self.assertIn("azure_provider", captured["kwargs"])
        self.assertIsNone(captured["kwargs"]["azure_provider"])

    def test_azure_provider_reads_from_worker_config_getters_not_a_placeholder(self):
        """Constructed from worker.config's own get_azure_subscription_id /
        get_azure_resource_group_filter -- proven by observing the SAME
        MissingCredentialError the real getter chain raises when
        AZURE_SUBSCRIPTION_ID is unset, surfacing through the constructed
        provider's own bill_state_for call (AC1's normalization contract) --
        not some other/placeholder getter that would never raise."""
        import os

        import worker.config as config_mod
        from app.compute.azure_infra_cost import MissingCredentialError
        from app.compute.orchestrator import OrchestratorResult

        real_load_dotenv = config_mod.load_dotenv
        config_mod.load_dotenv = lambda path=".env": None
        had_env = "AZURE_SUBSCRIPTION_ID" in os.environ
        old_value = os.environ.pop("AZURE_SUBSCRIPTION_ID", None)

        captured = {}

        def _fake_run_orchestrator(**kwargs):
            captured["provider"] = kwargs["azure_provider"]
            return OrchestratorResult(records=[], cell_errors={})

        real = self._patch_run_orchestrator(_fake_run_orchestrator)
        try:
            produce = scheduler_mod.default_produce_records_factory(in_scope_org_ids=["1"])
            produce(date(2026, 7, 1), 1)
            # Must assert on the credential-absent behavior BEFORE restoring
            # AZURE_SUBSCRIPTION_ID below -- this sandbox's real .env carries
            # a genuine, live-hittable subscription id (confirmed while
            # writing this test: an earlier version of this test asserted
            # AFTER the restore and made a real, hanging Azure API call
            # instead of raising). Restoring first would silently turn this
            # into a live-network test.
            with self.assertRaises(MissingCredentialError):
                captured["provider"].bill_state_for(date(2026, 7, 1), "infra_storage")
        finally:
            self._unpatch_run_orchestrator(real)
            config_mod.load_dotenv = real_load_dotenv
            if had_env:
                os.environ["AZURE_SUBSCRIPTION_ID"] = old_value

    def test_default_produce_records_factory_adds_no_new_schedule_or_timer(self):
        """AC4 criterion 4: Azure rides the EXISTING run_sweep/RecomputeScheduler
        6h cadence -- no new APScheduler job, IntervalTrigger, or timer is
        added anywhere in this function for Azure specifically (R1: no
        separate schedule/cron). Checks for the executable CALL forms only
        (mirroring PureTests's own cron/pg_cron check style): the function's
        own docstring legitimately *names* IntervalTrigger/add_job/
        BackgroundScheduler in prose explaining why they're absent, which is
        not the same as actually invoking them."""
        import inspect

        src = inspect.getsource(scheduler_mod.default_produce_records_factory)
        self.assertNotIn("IntervalTrigger(", src)
        self.assertNotIn(".add_job(", src)
        self.assertNotIn("BackgroundScheduler(", src)


@unittest.skipUnless(
    DB_AVAILABLE, "APP_DATABASE_URL not set/reachable; skipping live-DB T16 tests"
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
            # AC4 (specs/002-azure-live-cost-source/tasks.md) fix: also
            # clear unattributed_llm/azure_cost_line BEFORE job_run --
            # both carry an FK to job_run.id, and this ticket's own
            # tests/test_orchestrator.py now exercises real conn/run_id
            # paths that populate both tables against this SAME shared
            # standing app-datastore. A plain `DELETE FROM job_run` (this
            # class's pre-existing behavior) fails with a
            # ForeignKeyViolation if either table still references a
            # leftover job_run row from a DIFFERENT test module's run in
            # the same DB (observed while building this ticket -- running
            # tests/test_orchestrator.py then tests/test_scheduler.py in one
            # pytest session left exactly this dangling reference). Deleting
            # child rows first, in FK-safe order, fixes this without
            # widening this fixture's blast radius to an unscoped TRUNCATE.
            cur.execute("DELETE FROM unattributed_llm")
            cur.execute("DELETE FROM azure_cost_line")
            cur.execute("DELETE FROM job_run")
            cur.execute("SELECT pg_advisory_unlock_all()")
        self.conn.commit()

    def tearDown(self):
        with self.conn.cursor() as cur:
            cur.execute("SELECT pg_advisory_unlock_all()")
            # C13's own tests write manual_bill_total rows (setUp above does
            # not touch this table -- it isn't cost_fact/job_run); scope the
            # cleanup to this file's own tagged rows only, never a blanket
            # DELETE, so it cannot clobber a concurrently-running agent's
            # unrelated manual_bill_total fixtures on this shared DB.
            cur.execute(
                "DELETE FROM manual_bill_total WHERE entered_by = %s", ("c13-test-scheduler",)
            )
        self.conn.commit()
        self.conn.close()

    def _job_run_rows(self):
        with self.conn.cursor() as cur:
            cur.execute("SELECT trigger, triggered_by, status FROM job_run ORDER BY id")
            return cur.fetchall()

    def _conn_factory(self):
        from app.db.connection import get_connection

        return get_connection(DSN)

    # --- AC3: same enqueue path, scheduled vs on-demand -------------------

    def test_scheduled_trigger_writes_job_run_row(self):
        outcome = enqueue_run(
            trigger="scheduled", period=self.PERIOD, produce_records=lambda period, run_id: [],
            conn_factory=self._conn_factory,
        )
        self.assertEqual(outcome.status, "completed")
        rows = self._job_run_rows()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0], ("scheduled", None, "succeeded"))

    def test_on_demand_trigger_uses_identical_path_with_manual_trigger(self):
        outcome = enqueue_run(
            trigger="manual", triggered_by="finops-admin@example.com", period=self.PERIOD,
            produce_records=lambda period, run_id: [], conn_factory=self._conn_factory,
        )
        self.assertEqual(outcome.status, "completed")
        rows = self._job_run_rows()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0], ("manual", "finops-admin@example.com", "succeeded"))

    def test_recompute_scheduler_trigger_now_is_the_t20_path(self):
        sched = RecomputeScheduler(
            produce_records_factory=lambda: (lambda period, run_id: []), conn_factory=self._conn_factory,
        )
        outcome = sched.trigger_now(triggered_by="finops-admin@example.com")
        self.assertEqual(outcome.status, "completed")
        rows = self._job_run_rows()
        self.assertEqual(rows[0][:2], ("manual", "finops-admin@example.com"))

    # --- AC4: concurrency guard, no undefined race -------------------------

    def test_concurrent_trigger_while_a_run_is_in_progress_is_prevented_not_racy(self):
        # Simulate "a run is already in progress" by holding the exact
        # advisory lock enqueue_run contends for, on a separate live
        # connection -- this is the same mechanism a real overlapping
        # scheduled+on-demand run would hit.
        holder_conn = psycopg2.connect(DSN)
        with holder_conn.cursor() as cur:
            cur.execute(
                "SELECT pg_try_advisory_lock(%s)",
                (scheduler_mod.RECOMPUTE_ADVISORY_LOCK_KEY,),
            )
            (acquired,) = cur.fetchone()
        self.assertTrue(acquired, "test setup: could not acquire the lock to simulate an in-progress run")

        try:
            outcome = enqueue_run(
                trigger="manual", triggered_by="finops-admin@example.com", period=self.PERIOD,
                produce_records=lambda period, run_id: [], conn_factory=self._conn_factory,
            )
            self.assertEqual(outcome.status, "skipped_concurrent")
            # No job_run row written for the skipped attempt -- a defined
            # no-op, not a partial/racy write.
            self.assertEqual(self._job_run_rows(), [])
        finally:
            with holder_conn.cursor() as cur:
                cur.execute("SELECT pg_advisory_unlock(%s)", (scheduler_mod.RECOMPUTE_ADVISORY_LOCK_KEY,))
            holder_conn.close()

    def test_lock_is_released_after_a_run_so_the_next_trigger_is_not_starved(self):
        first = enqueue_run(
            trigger="scheduled", period=self.PERIOD, produce_records=lambda period, run_id: [],
            conn_factory=self._conn_factory,
        )
        second = enqueue_run(
            trigger="manual", triggered_by="finops-admin@example.com", period=self.PERIOD,
            produce_records=lambda period, run_id: [], conn_factory=self._conn_factory,
        )
        self.assertEqual(first.status, "completed")
        self.assertEqual(second.status, "completed")
        self.assertEqual(len(self._job_run_rows()), 2)

    def test_two_true_concurrent_callers_one_wins_one_is_defined_not_racy(self):
        # Real (not simulated) race: two threads call enqueue_run at the
        # same time, each on its own connection. Exactly one must complete
        # and write job_run; the other must resolve to skipped_concurrent --
        # never both writing, never an unhandled exception.
        # Both threads call enqueue_run at (as close to) the same instant as
        # the barrier can arrange; whichever wins the DB advisory lock then
        # sleeps inside produce_records, holding the lock long enough that
        # the loser's near-simultaneous lock attempt deterministically fails
        # rather than racing on timing.
        started = threading.Barrier(2)
        outcomes = [None, None]

        def _slow_produce_records(period, run_id):
            time.sleep(0.5)
            return []

        def _run(i):
            started.wait(timeout=5)
            outcomes[i] = enqueue_run(
                trigger="scheduled" if i == 0 else "manual",
                triggered_by=None if i == 0 else "finops-admin@example.com",
                period=self.PERIOD,
                produce_records=_slow_produce_records,
                conn_factory=self._conn_factory,
            )

        t0 = threading.Thread(target=_run, args=(0,))
        t1 = threading.Thread(target=_run, args=(1,))
        t0.start()
        t1.start()
        t0.join(timeout=10)
        t1.join(timeout=10)

        statuses = sorted(o.status for o in outcomes)
        self.assertEqual(statuses, ["completed", "skipped_concurrent"])
        self.assertEqual(len(self._job_run_rows()), 1)

    def test_a_failed_run_still_releases_the_lock(self):
        def _boom(period, run_id):
            raise RuntimeError("simulated produce_records failure")

        outcome = enqueue_run(
            trigger="scheduled", period=self.PERIOD, produce_records=_boom,
            conn_factory=self._conn_factory,
        )
        self.assertEqual(outcome.status, "failed")
        rows = self._job_run_rows()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0][2], "failed")

        # Lock released even on failure -- the next trigger is not starved.
        second = enqueue_run(
            trigger="manual", triggered_by="finops-admin@example.com", period=self.PERIOD,
            produce_records=lambda period, run_id: [], conn_factory=self._conn_factory,
        )
        self.assertEqual(second.status, "completed")

    # --- C11 follow-up (ADR-0019 SS2): the top-level `EnqueueOutcome`, not
    # just the nested `RunResult`, must surface a reaped-mid-flight run as a
    # distinct, non-"completed" outcome. -----------------------------------

    def test_c11_followup_enqueue_run_surfaces_lost_race_at_the_outcome_level_not_completed(self):
        """A run reaped mid-flight by C10 that then finishes must NOT
        resolve to `EnqueueOutcome(status="completed")` -- that would
        silently misreport a lost compare-and-set race as full success to
        any real caller (a web route, the CLI) that only checks
        `EnqueueOutcome.status`, never the nested `run_result.status`. Mirrors
        tests/test_t15_persistence.py::
        test_c11_ac2_run_job_surfaces_a_reaped_mid_flight_completion_as_lost_race_not_succeeded
        one layer up, through `enqueue_run` instead of `run_job` directly."""
        from datetime import timedelta

        from app.persistence.job_run import LOST_RACE_STATUS, reap_stale_running_runs

        captured_conn = {}

        def _conn_factory():
            conn = self._conn_factory()
            captured_conn["conn"] = conn
            return conn

        def _produce_and_get_reaped_mid_flight(period, run_id):
            # Simulate C10's reaper reconciling THIS run's own row while it
            # is still "in flight" -- a negative max_age makes the freshly
            # `started_at`-stamped row already match the staleness
            # predicate, standing in for a real MAX_RUN_AGE elapsing while
            # this call is still executing on the worker. Reaps on the SAME
            # connection `enqueue_run` opened for this call (captured above)
            # -- representative of the real race, where the reaper's own
            # terminal write and this run's eventual terminal write contend
            # for the same `job_run` row via `finish_job_run`'s CAS.
            reaped = reap_stale_running_runs(captured_conn["conn"], max_age=timedelta(seconds=-30))
            self.assertIn(run_id, reaped, "test setup: must actually reap this run's own row")
            return []

        outcome = enqueue_run(
            trigger="scheduled", period=self.PERIOD,
            produce_records=_produce_and_get_reaped_mid_flight,
            conn_factory=_conn_factory,
        )

        self.assertEqual(
            outcome.status, "lost_race",
            "a run reaped mid-flight then completing must surface as "
            "EnqueueOutcome(status='lost_race') at the TOP level, never 'completed'",
        )
        self.assertNotEqual(outcome.status, "completed")
        self.assertIsNotNone(outcome.run_result)
        self.assertEqual(outcome.run_result.status, LOST_RACE_STATUS)

        rows = self._job_run_rows()
        self.assertEqual(len(rows), 1)
        self.assertEqual(
            rows[0][2], "failed",
            "first terminal writer (the reaper) wins -- the row must stand 'failed', not flap "
            "to 'succeeded', and EnqueueOutcome must not paper over that with status='completed'",
        )

    # --- C12 AC2/AC3/AC4 (RK-DBLOST): mid-run app-DB connection loss must
    # return a defined outcome, never an unhandled raise, and never leak the
    # advisory lock. -----------------------------------------------------

    def test_c12_mid_run_app_db_connection_loss_returns_failed_outcome_no_leaked_lock(self):
        """Kills the REAL Postgres backend `enqueue_run`'s own connection is
        using, partway through the run, via `pg_terminate_backend` issued
        from a second admin connection -- not a mock. This makes BOTH
        `run_job`'s `conn.rollback()` (in its except block) AND
        `enqueue_run`'s own `release_recompute_lock(conn)` (in its finally)
        genuinely raise on the now-dead connection -- the exact double
        failure this ticket's Context describes. Pre-fix this propagated an
        unhandled `psycopg2.InterfaceError` out of `enqueue_run`; post-fix it
        must resolve to `EnqueueOutcome(status="failed")` with the advisory
        lock not left held."""
        captured = {}

        def _conn_factory():
            conn = psycopg2.connect(DSN)
            captured["conn"] = conn
            return conn

        def _produce_records(period, run_id):
            # Runs on the SAME connection enqueue_run/run_job are using (the
            # one captured by _conn_factory above) -- find its own backend
            # pid, then kill that backend from an independent connection.
            conn = captured["conn"]
            with conn.cursor() as cur:
                cur.execute("SELECT pg_backend_pid()")
                (pid,) = cur.fetchone()
            admin = psycopg2.connect(DSN)
            try:
                with admin.cursor() as cur:
                    cur.execute("SELECT pg_terminate_backend(%s)", (pid,))
                    (terminated,) = cur.fetchone()
                self.assertTrue(terminated, "test setup: pg_terminate_backend did not succeed")
            finally:
                admin.close()
            return []

        outcome = enqueue_run(
            trigger="manual", triggered_by="c12-mid-run-db-loss-test", period=self.PERIOD,
            produce_records=_produce_records, conn_factory=_conn_factory,
        )

        # AC2/AC4: a defined failed outcome, never an unhandled exception
        # (if the pre-fix bug had reproduced, this call itself would have
        # raised and the test would error out before reaching this line).
        self.assertEqual(outcome.status, "failed")
        self.assertIsNotNone(outcome.error)

        # AC3: the advisory lock must not be left held -- a fresh connection
        # must be able to acquire it immediately.
        probe = psycopg2.connect(DSN)
        try:
            self.assertTrue(
                scheduler_mod.try_acquire_recompute_lock(probe),
                "advisory lock still held after a mid-run connection loss -- leaked",
            )
            scheduler_mod.release_recompute_lock(probe)
        finally:
            probe.close()

    # --- C14/ADR-0022: run-target-period (and run_id) single source of
    # truth -- the specific enqueue_run(period=M) -> cost_fact.period=M /
    # job_run.period=M chain no prior test covered (AC4). ------------------

    def test_c14_enqueue_run_period_reaches_both_job_run_and_cost_fact(self):
        """AC1/AC2: enqueue_run(period=M) must resolve exactly ONE period
        value and thread it into BOTH job_run.period AND every produced
        cost_fact row's period -- never two independently-supplied values
        that happen to match. Deliberately uses a period far from
        `current_period()` (today is 2026-07-19 per this project's fixed
        in-fiction date) so a producer that (pre-fix) ignored the period
        argument it was handed and silently computed 'today' instead would
        be caught by this assertion, not hidden by a coincidental match."""
        captured = {}
        target_period = date(2025, 3, 1)  # far from current_period(); not a coincidental match

        def _produce(period, run_id):
            captured["period"] = period
            captured["run_id"] = run_id
            return [
                CostFactRecord(
                    org_id=1, cost_type="llm", vendor_slice="openai", period=period, state="computed",
                    amount_usd=Decimal("1.23"), method="c14-e2e-test",
                )
            ]

        outcome = enqueue_run(
            trigger="manual", triggered_by="qa@example.com", period=target_period,
            produce_records=_produce, conn_factory=self._conn_factory,
        )
        self.assertEqual(outcome.status, "completed")

        with self.conn.cursor() as cur:
            cur.execute("SELECT period FROM job_run WHERE id = %s", (outcome.run_result.run_id,))
            (job_run_period,) = cur.fetchone()
            cur.execute(
                "SELECT period FROM cost_fact WHERE org_id = 1 AND cost_type = 'llm'"
            )
            cost_fact_periods = [row[0] for row in cur.fetchall()]

        self.assertEqual(job_run_period, target_period, "job_run.period must equal the resolved period")
        self.assertEqual(
            cost_fact_periods, [target_period],
            "cost_fact.period must equal the SAME resolved period as job_run.period, "
            "not an independently-defaulted value",
        )
        # AC2: the producer was actually called with the resolved period, not
        # some other value it computed on its own.
        self.assertEqual(captured["period"], target_period)

    def test_c14_ac2a_produce_records_receives_the_real_run_id_not_none(self):
        """AC2a: `run_id` has the identical decoupling problem `period` had.
        Before this fix, no real call site could ever hand `produce_records`
        a genuine run_id, because the real id is only generated by
        `start_job_run` (inside `run_job`), strictly AFTER any caller-built
        `produce_records` closure already existed. This asserts the producer
        now receives the SAME run_id that landed in job_run.id -- a real,
        non-None, non-placeholder integer -- not the `run_id=None` every
        real call path was stuck with previously."""
        captured_run_ids = []

        def _produce(period, run_id):
            captured_run_ids.append(run_id)
            return []

        outcome = enqueue_run(
            trigger="scheduled", period=self.PERIOD, produce_records=_produce,
            conn_factory=self._conn_factory,
        )
        self.assertEqual(outcome.status, "completed")
        self.assertEqual(len(captured_run_ids), 1)
        self.assertIsNotNone(captured_run_ids[0])
        self.assertEqual(captured_run_ids[0], outcome.run_result.run_id)

    def test_c14_ac3_producer_period_mismatch_raises_before_any_cost_fact_write(self):
        """AC3: a producer that returns a record for a DIFFERENT period than
        the run's own resolved/job_run.period must raise before touching
        cost_fact -- the same "computed-or-blocked coverage" discipline
        `orchestrator._assert_full_coverage` already enforces, applied here
        to period identity. The run is recorded as job_run.status='failed'
        (an ordinary run-level failure, same path as any other producer
        exception), and zero cost_fact rows are written for the mismatched
        record."""
        wrong_period = date(2020, 1, 1)

        def _produce_wrong_period(period, run_id):
            return [
                CostFactRecord(
                    org_id=1, cost_type="llm", vendor_slice="openai", period=wrong_period, state="computed",
                    amount_usd=Decimal("9.99"), method="c14-mismatch-test",
                )
            ]

        outcome = enqueue_run(
            trigger="manual", triggered_by="qa@example.com", period=self.PERIOD,
            produce_records=_produce_wrong_period, conn_factory=self._conn_factory,
        )
        self.assertEqual(outcome.status, "failed")
        self.assertIn("PeriodMismatchError", outcome.error)

        rows = self._job_run_rows()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0][2], "failed")

        with self.conn.cursor() as cur:
            cur.execute(
                "SELECT count(*) FROM cost_fact WHERE period IN (%s, %s)",
                (self.PERIOD, wrong_period),
            )
            (n,) = cur.fetchone()
        self.assertEqual(n, 0, "a period-mismatched record must never reach cost_fact")

    # --- C8 AC3: run_job + the (now public) lock primitives are usable
    # independent of enqueue_run's own per-call lock, so a FUTURE C13 sweep
    # can hoist ONE lock-hold across many single-period run_job calls. -----

    def test_c8_ac3_run_job_and_lock_primitives_support_a_hoisted_multi_period_loop(self):
        """Builds (without claiming to BE) the shape of loop C13 will add:
        acquire the advisory lock ONCE, call run_job(period=X) directly
        (bypassing enqueue_run entirely) for several periods, release once.
        Proves both that this compiles/works end-to-end AND that the lock
        genuinely stays held across the whole loop (a second connection
        cannot acquire it mid-loop) -- not merely that the functions are
        importable."""
        periods = [date(2026, 5, 1), date(2026, 6, 1), date(2026, 7, 1)]
        conn = self._conn_factory()
        try:
            self.assertTrue(
                scheduler_mod.try_acquire_recompute_lock(conn),
                "test setup: could not acquire the lock to start the hoisted-lock loop",
            )
            results = []
            results.append(
                scheduler_mod.run_job(
                    conn, trigger="scheduled", triggered_by=None, period=periods[0],
                    produce_records=lambda period, run_id: [],
                )
            )

            # Prove the lock is genuinely HELD across the loop, not
            # re-acquired per call: a second, independent connection must
            # NOT be able to acquire it while the "sweep" is mid-loop.
            other = self._conn_factory()
            try:
                self.assertFalse(
                    scheduler_mod.try_acquire_recompute_lock(other),
                    "a second connection acquired the lock mid-loop -- it was not genuinely "
                    "hoisted/held across the run_job calls",
                )
            finally:
                other.close()

            for p in periods[1:]:
                results.append(
                    scheduler_mod.run_job(
                        conn, trigger="scheduled", triggered_by=None, period=p,
                        produce_records=lambda period, run_id: [],
                    )
                )
            scheduler_mod.release_recompute_lock(conn)
        finally:
            conn.close()

        self.assertEqual(len(results), 3)
        self.assertTrue(all(r.status == "succeeded" for r in results))
        with self.conn.cursor() as cur:
            cur.execute("SELECT period FROM job_run ORDER BY period")
            written_periods = [row[0] for row in cur.fetchall()]
        self.assertEqual(written_periods, periods)

        # And the lock is available again afterwards -- release actually ran.
        probe = self._conn_factory()
        try:
            self.assertTrue(scheduler_mod.try_acquire_recompute_lock(probe))
            scheduler_mod.release_recompute_lock(probe)
        finally:
            probe.close()

    # --- C8 AC5: out-of-band dispatch -- returns after dispatch (not after
    # completion), never runs inline on the caller's thread, the advisory
    # lock/connection is opened on the WORKER-side (background) thread. ----

    def test_c8_ac5_dispatch_refresh_returns_before_completion_and_runs_off_caller_thread(self):
        caller_thread_id = threading.get_ident()
        started = threading.Event()
        release = threading.Event()
        captured = {"conn_factory_thread_ids": []}

        def _slow_produce(period, run_id):
            captured["produce_thread_id"] = threading.get_ident()
            started.set()
            got_release = release.wait(timeout=5)
            if not got_release:
                raise AssertionError("background run never received the release signal")
            return []

        def _spy_conn_factory():
            captured["conn_factory_thread_ids"].append(threading.get_ident())
            return self._conn_factory()

        sched = RecomputeScheduler(
            produce_records_factory=lambda: _slow_produce,
            conn_factory=_spy_conn_factory,
        )
        try:
            outcome = sched.dispatch_refresh(triggered_by="qa@example.com", period=self.PERIOD)
            self.assertEqual(outcome.status, "dispatched")
            self.assertEqual(outcome.period, self.PERIOD)
            self.assertIsNotNone(outcome.future)

            # Deterministic (no sleep/timing race) proof this call returned
            # BEFORE the background run completed: at this point the
            # background call is still blocked inside produce_records on
            # `release`, which we have not set yet -- so the future cannot
            # possibly be done, and reaching this line at all proves
            # dispatch_refresh did not itself block waiting for it.
            self.assertFalse(outcome.future.done())

            self.assertTrue(started.wait(timeout=5), "background run never started")
            self.assertNotEqual(
                captured["produce_thread_id"], caller_thread_id,
                "produce_records ran on the caller's own thread, not off-thread",
            )
            self.assertTrue(
                captured["conn_factory_thread_ids"]
                and all(tid != caller_thread_id for tid in captured["conn_factory_thread_ids"]),
                "conn_factory (and therefore the advisory-lock connection) was opened on the "
                "caller's thread instead of the background executor thread",
            )

            release.set()
            result = outcome.future.result(timeout=5)
            self.assertEqual(result.status, "completed")
        finally:
            sched.shutdown(wait=True)

        rows = self._job_run_rows()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0], ("manual", "qa@example.com", "succeeded"))

    def test_c8_ac3_ac5_two_dispatches_while_first_still_running_are_coalesced_not_serially_queued(
        self,
    ):
        """A second dispatch arriving while the first's background run still
        holds the advisory lock must resolve to skipped_concurrent once it
        actually runs -- not be silently delayed behind the first in the
        executor's own work queue and then execute for real once the first
        has already released the lock (that would be queueing, the exact
        thing AC3 forbids, not coalescing).

        Synchronized entirely via in-process events, deliberately NOT by
        polling the DB for the lock's external state (an earlier version of
        this test did that and was genuinely flaky on a loaded/shared test
        DB -- see git history/prior revision if resurrecting this pattern):
        `produce_records` is only ever called by `run_job` AFTER
        `enqueue_run` has already successfully acquired the advisory lock,
        so "first_started" being set is itself a hard, causal proof the
        lock is held -- no external observation/timing race needed.
        """
        first_started = threading.Event()
        release = threading.Event()

        def _slow_produce(period, run_id):
            first_started.set()
            release.wait(timeout=15)
            return []

        sched = RecomputeScheduler(
            produce_records_factory=lambda: _slow_produce, conn_factory=self._conn_factory,
        )
        try:
            first = sched.dispatch_refresh(triggered_by="a@example.com", period=self.PERIOD)
            self.assertTrue(
                first_started.wait(timeout=15), "first dispatch's background run never started"
            )

            second = sched.dispatch_refresh(triggered_by="b@example.com", period=self.PERIOD)

            # Do NOT release the first (still holding the lock) until the
            # second's own coalescing decision has already happened: a
            # lock-acquisition attempt is fast/non-blocking
            # (pg_try_advisory_lock), so whenever the second's background
            # thread actually gets scheduled to run, `release` being still
            # unset guarantees the first has not yet freed the lock --
            # deterministic regardless of how delayed thread scheduling is
            # under a loaded test process.
            second_result = second.future.result(timeout=15)
            release.set()
            first_result = first.future.result(timeout=15)
        finally:
            sched.shutdown(wait=True)

        statuses = sorted([first_result.status, second_result.status])
        self.assertEqual(statuses, ["completed", "skipped_concurrent"])
        self.assertEqual(len(self._job_run_rows()), 1)

    # --- C13: trailing-window sweep (ADR-0021/0022/0023) -------------------

    def test_c13_ac1_sweep_writes_one_distinct_job_run_row_per_period_oldest_to_newest(self):
        """AC1: a scheduled tick is N single-period job_run rows -- never a
        multi-period job_run -- oldest -> newest, ending on the current
        month."""
        today = date(2026, 7, 19)
        expected_periods = scheduler_mod.sweep_periods(today=today, backfill_months=2)
        self.assertEqual(len(expected_periods), 3)

        outcome = scheduler_mod.run_sweep(
            trigger="scheduled",
            produce_records_factory=lambda: (lambda period, run_id: []),
            conn_factory=self._conn_factory,
            today=today,
            backfill_months=2,
        )

        self.assertEqual(outcome.status, "completed")
        self.assertEqual([o.period for o in outcome.periods], expected_periods)

        with self.conn.cursor() as cur:
            cur.execute("SELECT trigger, period, status FROM job_run ORDER BY id")
            rows = cur.fetchall()
        self.assertEqual(
            len(rows), 3, "one job_run row per period -- never a multi-period job_run"
        )
        self.assertEqual(
            [r[1] for r in rows], expected_periods, "must be oldest -> newest, ending on current"
        )
        self.assertTrue(all(r[0] == "scheduled" for r in rows))
        self.assertTrue(all(r[2] == "succeeded" for r in rows))

    def test_c13_ac2_sweep_lock_is_held_for_the_whole_sweep_and_supports_a_mid_sweep_refresh_check(
        self,
    ):
        """AC2: the sweep-level lock is acquired ONCE and held across ALL N
        run_job calls -- proven by a second connection failing to acquire
        it mid-loop -- and released ONCE at the end. Also proves the
        forward-looking consequence AC2 calls out: a mid-sweep
        `POST /api/refresh` (unbuilt, W3) -- represented here by a real
        `enqueue_run` call on an independent connection, the EXACT
        mechanism a future refresh endpoint dispatches through -- returns
        `skipped_concurrent` rather than interleaving with the sweep."""
        continue_event = threading.Event()
        mid_sweep_seen = threading.Event()
        call_state = {"n": 0}

        def _producer_factory():
            def _produce(period, run_id):
                call_state["n"] += 1
                if call_state["n"] == 2:
                    mid_sweep_seen.set()
                    got_release = continue_event.wait(timeout=15)
                    if not got_release:
                        raise AssertionError("sweep thread never received the release signal")
                return []

            return _produce

        result_holder = {}
        thread_done = threading.Event()

        def _run_sweep_in_thread():
            result_holder["outcome"] = scheduler_mod.run_sweep(
                trigger="scheduled",
                produce_records_factory=_producer_factory,
                conn_factory=self._conn_factory,
                today=date(2026, 7, 19),
                backfill_months=1,
            )
            thread_done.set()

        t = threading.Thread(target=_run_sweep_in_thread)
        t.start()
        try:
            self.assertTrue(
                mid_sweep_seen.wait(timeout=15), "sweep never reached its second period"
            )

            # AC2: a second connection cannot acquire the sweep-level lock
            # while the sweep is mid-loop.
            other = self._conn_factory()
            try:
                self.assertFalse(
                    scheduler_mod.try_acquire_recompute_lock(other),
                    "a second connection acquired the sweep-level lock mid-loop -- not "
                    "genuinely hoisted/held across the whole sweep",
                )
            finally:
                other.close()

            # AC2's forward-looking consequence: a mid-sweep refresh call
            # (enqueue_run -- the exact mechanism a future POST /api/refresh
            # dispatches through, C8 AC5) is coalesced, not interleaved.
            refresh_outcome = enqueue_run(
                trigger="manual",
                triggered_by="mid-sweep-refresh-probe",
                period=date(2026, 7, 1),
                produce_records=lambda period, run_id: [],
                conn_factory=self._conn_factory,
            )
            self.assertEqual(refresh_outcome.status, "skipped_concurrent")
        finally:
            continue_event.set()
            t.join(timeout=20)

        self.assertTrue(thread_done.is_set(), "sweep thread never finished")
        outcome = result_holder["outcome"]
        self.assertEqual(outcome.status, "completed")
        self.assertEqual(len(outcome.periods), 2)

        # And the lock is available again afterwards -- release actually ran.
        probe = self._conn_factory()
        try:
            self.assertTrue(scheduler_mod.try_acquire_recompute_lock(probe))
            scheduler_mod.release_recompute_lock(probe)
        finally:
            probe.close()

    def test_c13_ac3_late_manual_bill_total_for_last_month_flips_blocked_to_computed_on_next_scheduled_tick(
        self,
    ):
        """AC3, the primary behavior test: a manual_bill_total entered via
        F5's real CLI upsert path for LAST month (a closed period) flips
        that month's affected cost_fact cells Blocked -> Computed on the
        NEXT scheduled tick, with NO human issuing any "target period"
        command -- AND that month's own job_run.period matches its flipped
        cost_fact.period (ADR-0022). Asserts BOTH the pre-fix stale-Blocked
        state (still reachable through the UNCHANGED single-period
        `enqueue_run` path, proving the bug is real) AND the post-fix flip
        (via the new sweep, `run_sweep`)."""
        from app.cli.manual_bill_total import upsert_manual_bill_total
        from app.compute.manual_totals import resolve_category_total

        today = date(2026, 7, 19)
        current = scheduler_mod.current_period(today)
        last_month = scheduler_mod.sweep_periods(today=today, backfill_months=1)[0]
        self.assertLess(last_month, current)

        org_id, cost_type = 4242, "infra_storage"

        def _manual_gated_producer_factory():
            def _produce(period, run_id):
                state, value = resolve_category_total(self.conn, cost_type, None, period)
                if state == "computed":
                    return [
                        CostFactRecord(
                            org_id=org_id, cost_type=cost_type, period=period, state="computed",
                            amount_usd=value, method="c13-ac3-test",
                        )
                    ]
                return [
                    CostFactRecord(
                        org_id=org_id, cost_type=cost_type, period=period, state="blocked",
                        blocked_reason=value,
                    )
                ]

            return _produce

        # 1. The ORIGINAL run for last_month, before the bill existed (a
        #    real single-period run targeting that month directly, exactly
        #    what an earlier tick/CLI trigger would have produced): Blocked.
        pre_bill_outcome = enqueue_run(
            trigger="scheduled", period=last_month,
            produce_records=_manual_gated_producer_factory(),
            conn_factory=self._conn_factory,
        )
        self.assertEqual(pre_bill_outcome.status, "completed")
        with self.conn.cursor() as cur:
            cur.execute(
                "SELECT state, blocked_reason FROM cost_fact "
                "WHERE org_id=%s AND cost_type=%s AND period=%s",
                (org_id, cost_type, last_month),
            )
            stale_row = cur.fetchone()
        self.assertEqual(stale_row[0], "blocked")

        # 2. The bill arrives late, via F5's real CLI upsert path.
        upsert_manual_bill_total(
            self.conn, cost_type=cost_type, vendor_slice=None, period=last_month,
            amount_usd=Decimal("777.00"), entered_by="c13-test-scheduler",
            source="c13 AC3 test late bill",
        )

        # 3. PRE-FIX demonstration: the OLD current-month-only path
        #    (enqueue_run with no period, exactly what _run_scheduled used
        #    to call before this ticket) does NOT touch last_month at all --
        #    it stays stale Blocked, proving the bug this ticket fixes is
        #    real and still reachable through the unchanged single-run path.
        old_path_outcome = enqueue_run(
            trigger="scheduled",
            produce_records=_manual_gated_producer_factory(),
            conn_factory=self._conn_factory,
        )
        self.assertEqual(old_path_outcome.status, "completed")
        with self.conn.cursor() as cur:
            cur.execute(
                "SELECT state, blocked_reason FROM cost_fact "
                "WHERE org_id=%s AND cost_type=%s AND period=%s",
                (org_id, cost_type, last_month),
            )
            still_stale_row = cur.fetchone()
        self.assertEqual(
            still_stale_row, stale_row,
            "the OLD current-month-only path must NOT reflect a bill entered for a closed month",
        )

        # 4. POST-FIX: the NEW scheduled sweep -- no human targets
        #    last_month -- flips it to Computed.
        sweep_outcome = scheduler_mod.run_sweep(
            trigger="scheduled", produce_records_factory=_manual_gated_producer_factory,
            conn_factory=self._conn_factory, today=today, backfill_months=1,
        )
        self.assertEqual(sweep_outcome.status, "completed")

        with self.conn.cursor() as cur:
            cur.execute(
                "SELECT state, amount_usd, run_id FROM cost_fact "
                "WHERE org_id=%s AND cost_type=%s AND period=%s",
                (org_id, cost_type, last_month),
            )
            flipped_row = cur.fetchone()
        self.assertEqual(flipped_row[0], "computed")
        self.assertEqual(flipped_row[1], Decimal("777.00"))

        # job_run.period for the run that touched last_month must equal
        # last_month, AND must be the SAME job_run the flipped cost_fact
        # row itself references (not merely "some run succeeded").
        with self.conn.cursor() as cur:
            cur.execute("SELECT period FROM job_run WHERE id = %s", (flipped_row[2],))
            job_run_period = cur.fetchone()[0]
        self.assertEqual(job_run_period, last_month)

        last_month_period_outcome = next(
            o for o in sweep_outcome.periods if o.period == last_month
        )
        self.assertEqual(last_month_period_outcome.run_result.run_id, flipped_row[2])

    def test_c13_ac4_sweep_idempotency_blocked_stays_blocked_computed_stays_computed_no_duplication(
        self,
    ):
        """AC4: re-running a closed month whose bill is STILL absent
        re-writes the SAME Blocked row (no duplication); re-running a
        Computed month re-writes an identical row (no duplication) -- proven
        via C7's xmax=0 upsert stats (inserted vs updated) across TWO
        consecutive sweeps (simulating two scheduled ticks with nothing
        changed in between)."""
        today = date(2026, 7, 19)
        prev_month, current = scheduler_mod.sweep_periods(today=today, backfill_months=1)
        org_id = 4343

        def _producer_factory():
            def _produce(period, run_id):
                if period == prev_month:
                    return [
                        CostFactRecord(
                            org_id=org_id, cost_type="infra_storage", period=period,
                            state="blocked",
                            blocked_reason=(
                                f"no manual_bill_total entered for infra_storage / "
                                f"{period.isoformat()}"
                            ),
                        )
                    ]
                return [
                    CostFactRecord(
                        org_id=org_id, cost_type="infra_storage", period=period, state="computed",
                        amount_usd=Decimal("100.00"), method="c13-ac4-test",
                    )
                ]

            return _produce

        first = scheduler_mod.run_sweep(
            trigger="scheduled", produce_records_factory=_producer_factory,
            conn_factory=self._conn_factory, today=today, backfill_months=1,
        )
        self.assertEqual(first.status, "completed")
        self.assertEqual(len(first.periods), 2)
        for o in first.periods:
            self.assertEqual(o.run_result.stats["inserted"], 1)
            self.assertEqual(o.run_result.stats["updated"], 0)

        with self.conn.cursor() as cur:
            cur.execute(
                "SELECT period, state, blocked_reason, amount_usd FROM cost_fact "
                "WHERE org_id=%s ORDER BY period",
                (org_id,),
            )
            rows_after_first = cur.fetchall()
        self.assertEqual(len(rows_after_first), 2)

        second = scheduler_mod.run_sweep(
            trigger="scheduled", produce_records_factory=_producer_factory,
            conn_factory=self._conn_factory, today=today, backfill_months=1,
        )
        self.assertEqual(second.status, "completed")
        self.assertEqual(len(second.periods), 2)
        for o in second.periods:
            # C7's xmax=0 upsert: the second sweep hits the SAME
            # (org, cost_type, period) unique key -- an UPDATE, never a
            # second INSERT.
            self.assertEqual(o.run_result.stats["inserted"], 0)
            self.assertEqual(o.run_result.stats["updated"], 1)

        with self.conn.cursor() as cur:
            cur.execute(
                "SELECT period, state, blocked_reason, amount_usd FROM cost_fact "
                "WHERE org_id=%s ORDER BY period",
                (org_id,),
            )
            rows_after_second = cur.fetchall()
        self.assertEqual(
            rows_after_second, rows_after_first, "no duplication -- identical rows re-written"
        )
        self.assertEqual(len(rows_after_second), 2, "no duplicate rows created by the second sweep")

        # Each sweep is still 2 DISTINCT job_run rows (AC1: idempotent at
        # the cost_fact level is NOT the same as collapsed job_run rows --
        # every run is still its own row).
        with self.conn.cursor() as cur:
            cur.execute("SELECT count(*) FROM job_run")
            (job_run_count,) = cur.fetchone()
        self.assertEqual(job_run_count, 4)

    def test_c13_ac8_f4_vendor_cache_is_genuinely_hit_on_a_backfilled_month_re_run(self):
        """AC8: F4's per-period vendor word-count cache must be genuinely
        HIT on a backfilled-month re-run -- checked the SAME way F4's own
        QA report did (mocking requests.get/post, asserting call counts do
        NOT increase on a same-period re-run), exercised THROUGH C13's
        sweep/run_job path (not just at the bare adapter level, which F4
        already covers), across TWO consecutive sweeps that share the SAME
        cache/adapter instance (matching the real production wiring
        pattern: adapter instances are constructed ONCE outside
        produce_records_factory and captured by closure -- not rebuilt
        fresh per call, mirroring `default_produce_records_factory`'s
        `orchestrator_kwargs` convention)."""
        from unittest.mock import MagicMock, patch

        from sonic_source_adapters import InMemoryVendorWordcountCache, NotionSource

        today = date(2026, 7, 19)
        org_id = 4444

        shared_cache = InMemoryVendorWordcountCache()
        notion_source = NotionSource("fake-notion-key", cache=shared_cache)

        def _producer_factory():
            def _produce(period, run_id):
                words = notion_source.word_count_for_database(
                    "db-c13-ac8", period=period.strftime("%Y-%m")
                )
                return [
                    CostFactRecord(
                        org_id=org_id, cost_type="data_pipeline", period=period, state="computed",
                        amount_usd=Decimal(words), method="c13-ac8-test",
                    )
                ]

            return _produce

        def _get_side_effect(url, **kwargs):
            if "/databases/" in url:
                return MagicMock(json=lambda: {"data_sources": [{"id": "ds-1"}]})
            return MagicMock(
                json=lambda: {
                    "results": [
                        {
                            "type": "paragraph", "has_children": False,
                            "paragraph": {
                                "rich_text": [{"plain_text": w} for w in ["alpha", "beta", "gamma"]]
                            },
                        }
                    ],
                    "has_more": False,
                }
            )

        with patch("requests.post") as mock_post, patch("requests.get") as mock_get:
            mock_get.side_effect = _get_side_effect
            mock_post.return_value.json.return_value = {
                "results": [{"id": "page-1"}], "has_more": False,
            }

            first = scheduler_mod.run_sweep(
                trigger="scheduled", produce_records_factory=_producer_factory,
                conn_factory=self._conn_factory, today=today, backfill_months=1,
            )
            self.assertEqual(first.status, "completed")
            get_calls_after_first = mock_get.call_count
            post_calls_after_first = mock_post.call_count
            self.assertGreater(
                get_calls_after_first, 0, "first sweep must genuinely crawl both periods"
            )

            # Second sweep, SAME window (same "today") -- both periods are a
            # genuine cache HIT; no additional crawl calls.
            second = scheduler_mod.run_sweep(
                trigger="scheduled", produce_records_factory=_producer_factory,
                conn_factory=self._conn_factory, today=today, backfill_months=1,
            )
            self.assertEqual(second.status, "completed")
            self.assertEqual(
                mock_get.call_count, get_calls_after_first,
                "cache HIT expected on the backfilled-month re-run -- no additional crawl GETs",
            )
            self.assertEqual(
                mock_post.call_count, post_calls_after_first,
                "cache HIT expected on the backfilled-month re-run -- no additional crawl POSTs",
            )

        with self.conn.cursor() as cur:
            cur.execute(
                "SELECT amount_usd FROM cost_fact WHERE org_id=%s ORDER BY period", (org_id,)
            )
            amounts = [r[0] for r in cur.fetchall()]
        self.assertEqual(
            amounts, [Decimal(3), Decimal(3)], "both periods computed the same cached word count"
        )

    def test_c13_ac9_live_mid_sweep_connection_kill_aborts_and_leaves_lock_free(self):
        """C13 AC9 (ADR-0028): the LIVE-DB companion to the PureTests
        fake-connection mid-sweep reproduction (`test_c12_ac2_ac4_mid_
        sweep_loss_blocked_on_c13`, un-skipped above) -- kills the REAL
        Postgres backend `run_sweep`'s own connection is using, partway
        through the sweep (after the first period succeeds, during the
        second of three), via `pg_terminate_backend` issued from a second
        admin connection -- the same real-kill mechanism C12's own
        mid-run live test uses. Asserts: the sweep resolves to a defined
        `aborted_mid_sweep` outcome (never an unhandled raise); the first
        (already-completed) period's `job_run` row is `succeeded`; the
        killed period's `job_run` row is left `status='running'` for C10's
        reaper (its own in-run failure-recording write could not complete
        on the dead connection -- C12 AC2's exact clause); the third
        (current-month) period is never attempted this tick; and the
        advisory lock is NOT left held (Postgres auto-releases it when the
        killed backend dies)."""
        today = date(2026, 7, 19)
        periods = scheduler_mod.sweep_periods(today=today, backfill_months=2)
        self.assertEqual(len(periods), 3)

        captured = {}

        def _conn_factory():
            conn = psycopg2.connect(DSN)
            captured["conn"] = conn
            return conn

        call_state = {"n": 0}

        def _producer_factory():
            def _produce(period, run_id):
                call_state["n"] += 1
                if call_state["n"] == 2:
                    conn = captured["conn"]
                    with conn.cursor() as cur:
                        cur.execute("SELECT pg_backend_pid()")
                        (pid,) = cur.fetchone()
                    admin = psycopg2.connect(DSN)
                    try:
                        with admin.cursor() as cur:
                            cur.execute("SELECT pg_terminate_backend(%s)", (pid,))
                            (terminated,) = cur.fetchone()
                        self.assertTrue(
                            terminated, "test setup: pg_terminate_backend did not succeed"
                        )
                    finally:
                        admin.close()
                return []

            return _produce

        outcome = scheduler_mod.run_sweep(
            trigger="scheduled", produce_records_factory=_producer_factory,
            conn_factory=_conn_factory, today=today, backfill_months=2,
        )

        self.assertEqual(outcome.status, "aborted_mid_sweep")
        self.assertEqual(len(outcome.periods), 2, "third period must not be attempted this tick")
        self.assertEqual(outcome.periods[0].status, "succeeded")
        self.assertEqual(outcome.periods[0].period, periods[0])
        self.assertEqual(outcome.periods[1].status, "failed")
        self.assertEqual(outcome.periods[1].period, periods[1])

        with self.conn.cursor() as cur:
            cur.execute("SELECT period, status FROM job_run ORDER BY id")
            rows = cur.fetchall()
        self.assertIn((periods[0], "succeeded"), rows)
        self.assertIn((periods[1], "running"), rows)
        self.assertNotIn(periods[2], [r[0] for r in rows])
        self.assertEqual(len(rows), 2)

        # C12 AC3: the advisory lock is not left held -- Postgres itself
        # auto-released it when the killed backend died, so a fresh
        # connection acquires it immediately.
        probe = psycopg2.connect(DSN)
        try:
            self.assertTrue(
                scheduler_mod.try_acquire_recompute_lock(probe),
                "advisory lock still held after a mid-sweep connection loss -- leaked",
            )
            scheduler_mod.release_recompute_lock(probe)
        finally:
            probe.close()

    def test_c13_period_run_outcome_surfaces_a_lost_race_period_not_succeeded_c11_ac2(self):
        """C11 AC2, threaded through C13's OWN sweep aggregation (flagged by
        C11's independent QA review of this file mid-development): a period
        whose `job_run` row gets reaped by C10's reaper WHILE its own
        `produce_records` is still executing (the exact deterministic
        `max_age=timedelta(seconds=-30)` technique
        `tests/test_t15_persistence.py::
        test_c11_ac2_run_job_surfaces_a_reaped_mid_flight_completion_as_lost_race_not_succeeded`
        already establishes) must surface as `PeriodRunOutcome.status ==
        "lost_race"`, NEVER `"succeeded"` -- and the whole sweep's own
        `SweepOutcome.status` must NOT be reported as the fully-clean
        `"completed"` just because `run_job` itself never raised an
        exception for that period."""
        from datetime import timedelta

        from app.persistence.job_run import LOST_RACE_STATUS, reap_stale_running_runs

        today = date(2026, 7, 19)
        periods = scheduler_mod.sweep_periods(today=today, backfill_months=1)
        self.assertEqual(len(periods), 2)

        captured = {}

        def _conn_factory():
            conn = self._conn_factory()
            captured["conn"] = conn
            return conn

        call_state = {"n": 0}

        def _producer_factory():
            def _produce(period, run_id):
                call_state["n"] += 1
                if call_state["n"] == 2:
                    # Force THIS period's own job_run row to be reaped WHILE
                    # this call is still executing -- standing in for C10's
                    # reaper genuinely winning the CAS race against an
                    # in-flight sweep period (same technique C11's own AC2
                    # test uses, applied here through run_sweep instead of
                    # a bare run_job call).
                    reaped = reap_stale_running_runs(
                        captured["conn"], max_age=timedelta(seconds=-30)
                    )
                    self.assertIn(
                        run_id, reaped, "fixture must actually reap this period's own row"
                    )
                return []

            return _produce

        outcome = scheduler_mod.run_sweep(
            trigger="scheduled", produce_records_factory=_producer_factory,
            conn_factory=_conn_factory, today=today, backfill_months=1,
        )

        # The whole-sweep rollup must NOT silently report "completed" -- one
        # period's real terminal write never landed as the authoritative one.
        self.assertEqual(outcome.status, "completed_with_period_failures")
        self.assertEqual(len(outcome.periods), 2)
        self.assertEqual(outcome.periods[0].status, "succeeded")
        self.assertEqual(outcome.periods[1].status, "lost_race")
        self.assertNotEqual(outcome.periods[1].status, "succeeded")
        self.assertEqual(outcome.periods[1].run_result.status, LOST_RACE_STATUS)

        # The reaper's 'failed'/presumed-crashed status stands on the row --
        # never flapped back to 'succeeded' by this run's own late write
        # (ADR-0019 SS4 first-terminal-writer-wins).
        with self.conn.cursor() as cur:
            cur.execute(
                "SELECT status FROM job_run WHERE id=%s", (outcome.periods[1].run_result.run_id,)
            )
            (db_status,) = cur.fetchone()
        self.assertEqual(db_status, "failed")

    # --- BC7 AC2 (ADR-0031 SS3): the dual-cadence tick holds ONE REAL
    # Postgres advisory lock across BOTH halves -- proven against the live
    # DB (not a fake), the strongest evidence for this ticket's single
    # highest-risk acceptance criterion. -----------------------------------

    def test_bc7_ac2_mid_tick_refresh_sees_skipped_concurrent_during_the_daily_half(self):
        """Starts `_run_scheduled()` (the real dual-cadence tick) on a
        background thread, with a `produce_records_factory` that blocks
        (via a `threading.Event`) on the FIRST daily-sweep period so the
        tick is provably still inside its DAILY half when the main thread
        probes -- then, from the main thread, calls `enqueue_run` (the
        exact function `POST /api/refresh` -> `dispatch_refresh` ->
        `enqueue_run` uses) against the SAME real database and asserts it
        resolves to `skipped_concurrent`, never racing/succeeding."""
        entered_daily_period = threading.Event()
        release_daily_period = threading.Event()

        def _daily_factory():
            def _produce(period, run_id):
                entered_daily_period.set()
                release_daily_period.wait(timeout=10)
                return []
            return _produce

        sched = RecomputeScheduler(
            produce_records_factory=lambda: (lambda p, r: []),
            daily_produce_records_factory=_daily_factory,
            monthly_produce_records_factory=lambda: (lambda p, r: []),
            conn_factory=self._conn_factory,
        )

        tick_thread = threading.Thread(target=sched._run_scheduled)
        tick_thread.start()
        try:
            self.assertTrue(
                entered_daily_period.wait(timeout=10),
                "test setup: the tick never reached its daily-sweep producer call",
            )

            # Mid-tick "POST /api/refresh" equivalent: a genuinely SEPARATE
            # connection contending for the SAME RECOMPUTE_ADVISORY_LOCK_KEY.
            mid_tick_outcome = enqueue_run(
                trigger="manual", triggered_by="qa@example.com", period=self.PERIOD,
                produce_records=lambda period, run_id: [], conn_factory=self._conn_factory,
            )
            self.assertEqual(
                mid_tick_outcome.status, "skipped_concurrent",
                "a refresh mid-tick (during the DAILY half) must be coalesced, never race",
            )
        finally:
            release_daily_period.set()
            tick_thread.join(timeout=15)

        # After the tick fully completes, the lock is free again.
        probe = self._conn_factory()
        try:
            self.assertTrue(scheduler_mod.try_acquire_recompute_lock(probe))
            scheduler_mod.release_recompute_lock(probe)
        finally:
            probe.close()

    def test_bc7_ac2_mid_tick_refresh_sees_skipped_concurrent_during_the_monthly_half(self):
        """The symmetric case: blocks on the FIRST monthly-sweep period
        instead (proving the SAME single lock hold still covers the
        monthly half, not just the daily one)."""
        entered_monthly_period = threading.Event()
        release_monthly_period = threading.Event()

        def _monthly_factory():
            def _produce(period, run_id):
                entered_monthly_period.set()
                release_monthly_period.wait(timeout=10)
                return []
            return _produce

        sched = RecomputeScheduler(
            produce_records_factory=lambda: (lambda p, r: []),
            daily_produce_records_factory=lambda: (lambda p, r: []),
            monthly_produce_records_factory=_monthly_factory,
            conn_factory=self._conn_factory,
        )

        tick_thread = threading.Thread(target=sched._run_scheduled)
        tick_thread.start()
        try:
            self.assertTrue(
                entered_monthly_period.wait(timeout=10),
                "test setup: the tick never reached its monthly-sweep producer call",
            )

            mid_tick_outcome = enqueue_run(
                trigger="manual", triggered_by="qa@example.com", period=self.PERIOD,
                produce_records=lambda period, run_id: [], conn_factory=self._conn_factory,
            )
            self.assertEqual(
                mid_tick_outcome.status, "skipped_concurrent",
                "a refresh mid-tick (during the MONTHLY half) must be coalesced, never race",
            )
        finally:
            release_monthly_period.set()
            tick_thread.join(timeout=15)

        probe = self._conn_factory()
        try:
            self.assertTrue(scheduler_mod.try_acquire_recompute_lock(probe))
            scheduler_mod.release_recompute_lock(probe)
        finally:
            probe.close()

    def test_bc7_ac3_dual_cadence_tick_writes_grain_day_and_grain_month_job_run_rows(self):
        """End-to-end, against the real DB: a real `_run_scheduled()` tick
        writes `job_run.grain='day'` rows for the daily sweep's periods
        and `job_run.grain='month'` rows (month-start) for the monthly
        sweep's periods -- BC7 AC3's literal test, against real Postgres,
        not a mock."""
        sched = RecomputeScheduler(
            produce_records_factory=lambda: (lambda p, r: []),
            conn_factory=self._conn_factory,
        )
        dual_outcome = sched._run_scheduled()
        self.assertEqual(dual_outcome.daily.status, "completed")
        self.assertEqual(dual_outcome.monthly.status, "completed")

        with self.conn.cursor() as cur:
            cur.execute("SELECT grain, period FROM job_run ORDER BY id")
            rows = cur.fetchall()

        day_rows = [(g, p) for g, p in rows if g == "day"]
        month_rows = [(g, p) for g, p in rows if g == "month"]
        self.assertEqual(len(day_rows), len(scheduler_mod.sweep_days()))
        self.assertEqual(len(month_rows), len(scheduler_mod.sweep_periods()))
        self.assertTrue(all(p == p.replace(day=1) for _, p in month_rows), "every month row must be month-start")
        self.assertTrue(
            any(p != p.replace(day=1) for _, p in day_rows) or len(day_rows) == 1,
            "at least one day row should be a non-month-start day (unless the window happens to be 1 day)",
        )
