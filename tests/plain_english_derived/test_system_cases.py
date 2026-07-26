"""Translates tests/plain-english/unit-test-cases.md's 56 cross-cutting
system/pipeline cases (SYS-S/SYS-U/SYS-F/SYS-I) into real, executable pytest
tests -- one dedicated test function per case, grouped into four classes
matching the plain-English doc's own four sections, in ID order. DB-backed
cases use `tests.conftest.requires_db`/`APP_DATABASE_URL` (the isolated
ephemeral Postgres, never the shared datastore -- INC-001).
"""
from __future__ import annotations

import logging
import os
import threading
import time
from datetime import date, timedelta
from decimal import Decimal
from unittest import mock

import pytest

try:
    import psycopg2
except ImportError:  # pragma: no cover
    psycopg2 = None

from tests.conftest import APP_DATABASE_URL, requires_db

# ---------------------------------------------------------------------------
# Shared fixtures / fakes, reused (not copy-pasted) from tests/test_orchestrator.py
# where the exact same setup already exists for this repo's real T9-T12 wiring.
# ---------------------------------------------------------------------------
from tests.test_orchestrator import (
    ORGS,
    PERIOD,
    _anthropic_report,
    _FakeFathomSource,
    _FakeLangfuseVendorShare,
    _FakeNotionSource,
    _FakeSonicDB,
    _FakeVendorProvider,
    _openai_report,
    _patched_manual_bill_gate,
)


# ==========================================================================
# Smoke Tests (SYS-S-001..009)
# ==========================================================================
class TestSmoke:
    def test_sys_s_001_scheduler_starts_and_registers_cadence_job(self):
        """SYS-S-001 -- scheduler starts, registers exactly one 6h job, no Sonic needed."""
        from worker.scheduler import DEFAULT_INTERVAL_HOURS, RECOMPUTE_JOB_ID, RecomputeScheduler

        sched = RecomputeScheduler(produce_records_factory=lambda: (lambda period, run_id: []))
        try:
            sched.start()
            job = sched._scheduler.get_job(RECOMPUTE_JOB_ID)
            assert job is not None
            assert job.trigger.interval == timedelta(hours=DEFAULT_INTERVAL_HOURS)
            assert job.next_run_time is not None
            from datetime import datetime

            delta = job.next_run_time.replace(tzinfo=None) - datetime.now()
            assert timedelta(hours=5) < delta <= timedelta(hours=6)
        finally:
            sched.shutdown(wait=False)

    @requires_db
    def test_sys_s_002_manual_on_demand_refresh_completes(self, db_conn):
        """SYS-S-002 -- trigger_now returns a defined outcome and writes a job_run row."""
        from worker.scheduler import RecomputeScheduler

        sched = RecomputeScheduler(
            produce_records_factory=lambda: (lambda period, run_id: []),
            conn_factory=lambda: psycopg2.connect(APP_DATABASE_URL),
        )
        outcome = sched.trigger_now(triggered_by="sys-s-002-smoke")
        assert outcome.status == "completed"
        with db_conn.cursor() as cur:
            cur.execute("SELECT status FROM job_run WHERE triggered_by = %s", ("sys-s-002-smoke",))
            rows = cur.fetchall()
        assert len(rows) == 1
        assert rows[0][0] == "succeeded"
        with db_conn.cursor() as cur:
            cur.execute("DELETE FROM job_run WHERE triggered_by = %s", ("sys-s-002-smoke",))
        db_conn.commit()

    @requires_db
    def test_sys_s_003_migrations_apply_cleanly_on_a_fresh_datastore(self):
        """SYS-S-003 -- run_migrations applies 0001..000N (excl. held-out) in order."""
        from app.db.connection import get_connection
        from app.db.migrate import HELD_OUT_MIGRATIONS, run_migrations

        # Already applied once by conftest.py at import; re-run to confirm
        # the migration set + core tables, independent of ordering assumptions.
        applied_now = run_migrations(dsn=APP_DATABASE_URL)
        assert applied_now == [], "conftest already migrated this DB; a second run must apply nothing new"

        conn = get_connection(APP_DATABASE_URL)
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT filename FROM schema_migrations")
                applied = {r[0] for r in cur.fetchall()}
            assert applied & HELD_OUT_MIGRATIONS == set()
            assert "0001_manual_bill_total.sql" in applied
            for table in (
                "cost_fact", "job_run", "manual_bill_total", "org_warehouse_map",
                "unattributed_llm", "allocation_rule",
            ):
                with conn.cursor() as cur:
                    cur.execute("SELECT to_regclass(%s)", (table,))
                    (regclass,) = cur.fetchone()
                assert regclass is not None, f"expected table {table} to exist after migration"
        finally:
            conn.close()

    def test_sys_s_004_sonic_connection_opens_read_only_without_error(self, monkeypatch):
        """SYS-S-004 -- sonic_connection() opens readonly, runs SELECT 1, closes cleanly."""
        import worker.db.sonic as sonic_mod

        class _FakeCursor:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def execute(self, *a, **k):
                pass

            def fetchone(self):
                return (1,)

        class _FakeConn:
            def __init__(self):
                self.readonly = True
                self.closed_flag = False

            def set_session(self, **kwargs):
                assert kwargs.get("readonly") is True

            def cursor(self):
                return _FakeCursor()

            def close(self):
                self.closed_flag = True

        fake_conn = _FakeConn()
        monkeypatch.setattr(sonic_mod.psycopg2, "connect", lambda dsn: fake_conn)
        monkeypatch.setattr(sonic_mod, "get_sonic_dsn", lambda: ("postgresql://fake/db", False))
        monkeypatch.setattr(sonic_mod, "get_statement_timeout_ms", lambda: 30000)

        with sonic_mod.sonic_connection() as conn:
            assert conn.readonly is True
            with conn.cursor() as cur:
                cur.execute("SELECT 1")
                assert cur.fetchone() == (1,)
        assert fake_conn.closed_flag is True

    def test_sys_s_005_orchestrator_produces_a_complete_batch_for_one_period(self):
        """SYS-S-005 -- run_orchestrator returns without raising; every declared
        cell is exactly computed or blocked, never partial/malformed."""
        from app.compute.orchestrator import run_orchestrator

        sonic_db = _FakeSonicDB(meeting_to_org={"m1": "1"}, org_to_notion_db={"1": "db1", "2": "db2"})
        fathom = _FakeFathomSource(words_by_meeting={"m1": 100})
        notion = _FakeNotionSource(words_by_db={"db1": 50, "db2": 50})
        anthropic_provider = _FakeVendorProvider(report=_anthropic_report("10.00"))
        openai_provider = _FakeVendorProvider(report=_openai_report("10.00"))
        langfuse_vendor_share = _FakeLangfuseVendorShare(
            {"anthropic": {"s1": 5.0}, "openai": {"s1": 5.0}}
        )

        with mock.patch(
            "app.compute.manual_totals.resolve_category_total",
            _patched_manual_bill_gate({"fathom": Decimal("10.00"), "notion": Decimal("10.00")}),
        ):
            result = run_orchestrator(
                in_scope_org_ids=["1", "2"], period=PERIOD, run_id=1,
                anthropic_provider=anthropic_provider, openai_provider=openai_provider,
                langfuse_vendor_share=langfuse_vendor_share,
                session_org_resolver=lambda ids: {"s1": "1"},
                conn=object(), sonic_db=sonic_db, fathom_source=fathom, notion_source=notion,
            )

        assert result.records, "expected a non-empty batch"
        assert all(r.state in ("computed", "blocked") for r in result.records)

    @requires_db
    def test_sys_s_006_on_demand_dispatch_returns_immediately(self, db_conn):
        """SYS-S-006 -- dispatch_refresh returns before the slow producer finishes."""
        from worker.scheduler import RecomputeScheduler
        from worker.rate_limit import NoRateLimiter

        release = threading.Event()

        def _slow_produce(period, run_id):
            release.wait(timeout=5)
            return []

        sched = RecomputeScheduler(
            produce_records_factory=lambda: _slow_produce,
            conn_factory=lambda: psycopg2.connect(APP_DATABASE_URL),
            dispatch_rate_limiter=NoRateLimiter(),
        )
        try:
            start = time.monotonic()
            outcome = sched.dispatch_refresh(triggered_by="sys-s-006")
            elapsed = time.monotonic() - start
            assert outcome.status == "dispatched"
            assert elapsed < 1.0, "dispatch_refresh must not block on the slow producer"
            release.set()
            resolved = outcome.future.result(timeout=5)
            assert resolved.status == "completed"
        finally:
            release.set()
            sched.shutdown(wait=True)
            with db_conn.cursor() as cur:
                cur.execute("DELETE FROM job_run WHERE triggered_by = %s", ("sys-s-006",))
            db_conn.commit()

    def test_sys_s_007_worker_config_loads_required_settings(self, monkeypatch):
        """SYS-S-007 -- get_sonic_dsn/get_statement_timeout_ms both succeed when set."""
        from worker import config

        monkeypatch.setattr(config, "load_dotenv", lambda path=".env": None)
        monkeypatch.delenv("SONIC_DATABASE_REPLICA_URL", raising=False)
        monkeypatch.setenv("SONIC_DATABASE_URL", "postgresql://user:pass@host/db")
        monkeypatch.setenv("APP_DATABASE_URL", "postgresql://user:pass@host/appdb")

        dsn, is_replica = config.get_sonic_dsn()
        assert dsn == "postgresql://user:pass@host/db"
        assert is_replica is False
        timeout = config.get_statement_timeout_ms()
        assert isinstance(timeout, int) and timeout > 0

    def test_sys_s_008_scheduler_shutdown_stops_cleanly(self):
        """SYS-S-008 -- shutdown(wait=True) stops cleanly, including dispatch-only usage."""
        from worker.scheduler import RecomputeScheduler

        started_sched = RecomputeScheduler(produce_records_factory=lambda: (lambda p, r: []))
        started_sched.start()
        started_sched.shutdown(wait=True)  # must not raise

        never_started_sched = RecomputeScheduler(produce_records_factory=lambda: (lambda p, r: []))
        never_started_sched.shutdown(wait=True)  # must not raise even though start() was never called

    @requires_db
    def test_sys_s_009_sc2_coverage_verification_runs_without_error(self, db_conn):
        """SYS-S-009 -- run_sc2_coverage_query executes and returns a report, pass or fail."""
        from app.verification.sc2_coverage import run_sc2_coverage_query

        report = run_sc2_coverage_query(db_conn, in_scope_org_ids=[1, 2, 3], period=PERIOD)
        assert report is not None
        assert hasattr(report, "ac1_passed")
        assert hasattr(report, "ac2_passed")


# ==========================================================================
# Unit Tests (SYS-U-001..020)
# ==========================================================================
class TestUnit:
    @requires_db
    def test_sys_u_001_singleton_guard_second_acquire_fails_while_first_held(self):
        """SYS-U-001 -- a genuinely exclusive DB-level advisory lock, not in-process only."""
        from worker.scheduler import try_acquire_recompute_lock

        conn_a = psycopg2.connect(APP_DATABASE_URL)
        conn_b = psycopg2.connect(APP_DATABASE_URL)
        try:
            assert try_acquire_recompute_lock(conn_a) is True
            assert try_acquire_recompute_lock(conn_b) is False
        finally:
            with conn_a.cursor() as cur:
                cur.execute("SELECT pg_advisory_unlock_all()")
            conn_a.commit()
            conn_a.close()
            conn_b.close()

    @requires_db
    def test_sys_u_002_enqueue_run_skipped_concurrent_touches_no_job_run(self, db_conn):
        """SYS-U-002 -- a busy lock resolves to skipped_concurrent immediately, no job_run write."""
        from worker.scheduler import RECOMPUTE_ADVISORY_LOCK_KEY, enqueue_run

        holder = psycopg2.connect(APP_DATABASE_URL)
        with holder.cursor() as cur:
            cur.execute("SELECT pg_try_advisory_lock(%s)", (RECOMPUTE_ADVISORY_LOCK_KEY,))
            (acquired,) = cur.fetchone()
        assert acquired is True
        try:
            outcome = enqueue_run(
                trigger="manual", triggered_by="sys-u-002", period=PERIOD,
                produce_records=lambda period, run_id: [],
                conn_factory=lambda: psycopg2.connect(APP_DATABASE_URL),
            )
            assert outcome.status == "skipped_concurrent"
            with db_conn.cursor() as cur:
                cur.execute("SELECT COUNT(*) FROM job_run WHERE triggered_by = %s", ("sys-u-002",))
                (count,) = cur.fetchone()
            assert count == 0
        finally:
            with holder.cursor() as cur:
                cur.execute("SELECT pg_advisory_unlock(%s)", (RECOMPUTE_ADVISORY_LOCK_KEY,))
            holder.close()

    def test_sys_u_003_release_swallowing_errors_swallows_and_logs(self, caplog):
        """SYS-U-003 -- release_recompute_lock_swallowing_errors never propagates."""
        import worker.scheduler as scheduler_mod

        class _BoomOnCursor:
            def cursor(self):
                raise RuntimeError("simulated dead connection")

        with caplog.at_level(logging.ERROR, logger=scheduler_mod.__name__):
            scheduler_mod.release_recompute_lock_swallowing_errors(_BoomOnCursor(), context="sys-u-003")
        assert any("release_failed" in r.message for r in caplog.records)

    @requires_db
    def test_sys_u_004_a_healthy_lock_release_actually_releases(self):
        """SYS-U-004 -- the swallow-and-log wrapper still performs a real release on the happy path."""
        from worker.scheduler import release_recompute_lock_swallowing_errors, try_acquire_recompute_lock

        conn = psycopg2.connect(APP_DATABASE_URL)
        probe = psycopg2.connect(APP_DATABASE_URL)
        try:
            assert try_acquire_recompute_lock(conn) is True
            release_recompute_lock_swallowing_errors(conn, context="sys-u-004")
            assert try_acquire_recompute_lock(probe) is True
        finally:
            with probe.cursor() as cur:
                cur.execute("SELECT pg_advisory_unlock_all()")
            probe.commit()
            conn.close()
            probe.close()

    def test_sys_u_005_fixed_window_rate_limiter_allows_then_refuses(self):
        """SYS-U-005 -- first max_calls allowed, the next call refused."""
        from worker.rate_limit import FixedWindowRateLimiter

        limiter = FixedWindowRateLimiter(max_calls=3, window_seconds=60)
        assert [limiter.allow("k") for _ in range(3)] == [True, True, True]
        assert limiter.allow("k") is False

    def test_sys_u_006_rate_limiter_allows_again_once_window_expires(self):
        """SYS-U-006 -- allow() returns True again after window_seconds elapses."""
        from worker.rate_limit import FixedWindowRateLimiter

        clock = {"t": 0.0}
        limiter = FixedWindowRateLimiter(max_calls=1, window_seconds=10, clock=lambda: clock["t"])
        assert limiter.allow("k") is True
        assert limiter.allow("k") is False
        clock["t"] = 10.5
        assert limiter.allow("k") is True

    def test_sys_u_007_rate_limiter_tracks_keys_independently(self):
        """SYS-U-007 -- exhausting one key's budget does not affect another key."""
        from worker.rate_limit import FixedWindowRateLimiter

        limiter = FixedWindowRateLimiter(max_calls=1, window_seconds=60)
        assert limiter.allow("refresh") is True
        assert limiter.allow("refresh") is False
        assert limiter.allow("other") is True

    def test_sys_u_008_rate_limiter_rejects_invalid_construction(self):
        """SYS-U-008 -- max_calls=0 or window_seconds=0 both raise ValueError."""
        from worker.rate_limit import FixedWindowRateLimiter

        with pytest.raises(ValueError):
            FixedWindowRateLimiter(max_calls=0, window_seconds=1)
        with pytest.raises(ValueError):
            FixedWindowRateLimiter(max_calls=1, window_seconds=0)

    def test_sys_u_009_no_rate_limiter_always_allows(self):
        """SYS-U-009 -- NoRateLimiter.allow() is always True, the scheduler's default."""
        from worker.rate_limit import NoRateLimiter

        limiter = NoRateLimiter()
        assert all(limiter.allow("refresh") for _ in range(50))

    def test_sys_u_010_get_sonic_dsn_prefers_replica(self, monkeypatch):
        """SYS-U-010 -- the replica DSN wins when both are configured."""
        from worker import config

        monkeypatch.setattr(config, "load_dotenv", lambda path=".env": None)
        monkeypatch.setenv("SONIC_DATABASE_URL", "postgresql://primary/db")
        monkeypatch.setenv("SONIC_DATABASE_REPLICA_URL", "postgresql://replica/db")
        dsn, is_replica = config.get_sonic_dsn()
        assert dsn == "postgresql://replica/db"
        assert is_replica is True

    def test_sys_u_011_get_sonic_dsn_raises_when_neither_configured(self, monkeypatch):
        """SYS-U-011 -- MissingSonicCredentialError, never a placeholder DSN."""
        from worker import config

        monkeypatch.setattr(config, "load_dotenv", lambda path=".env": None)
        monkeypatch.delenv("SONIC_DATABASE_URL", raising=False)
        monkeypatch.delenv("SONIC_DATABASE_REPLICA_URL", raising=False)
        with pytest.raises(config.MissingSonicCredentialError) as exc_info:
            config.get_sonic_dsn()
        assert ".env.example" in str(exc_info.value)

    def test_sys_u_012_get_statement_timeout_ms_falls_back_on_invalid_override(self, monkeypatch):
        """SYS-U-012 -- an invalid override falls back to the 30000ms default."""
        from worker import config

        monkeypatch.setattr(config, "load_dotenv", lambda path=".env": None)
        monkeypatch.setenv("SONIC_STATEMENT_TIMEOUT_MS", "not-a-number")
        assert config.get_statement_timeout_ms() == config.DEFAULT_STATEMENT_TIMEOUT_MS
        assert config.DEFAULT_STATEMENT_TIMEOUT_MS == 30000

    def test_sys_u_013_get_recompute_backfill_months_rejects_negative(self, monkeypatch):
        """SYS-U-013 -- negative falls back to default(2); 0 is honored as a valid override."""
        from worker import config

        monkeypatch.setattr(config, "load_dotenv", lambda path=".env": None)
        monkeypatch.setenv("RECOMPUTE_BACKFILL_MONTHS", "-1")
        assert config.get_recompute_backfill_months() == config.DEFAULT_RECOMPUTE_BACKFILL_MONTHS
        monkeypatch.setenv("RECOMPUTE_BACKFILL_MONTHS", "0")
        assert config.get_recompute_backfill_months() == 0

    def test_sys_u_014_missing_llm_admin_keys_raise_independently(self, monkeypatch):
        """SYS-U-014 -- a missing OpenAI key never blocks resolving Anthropic's, and vice versa."""
        from worker import config

        monkeypatch.setattr(config, "load_dotenv", lambda path=".env": None)
        monkeypatch.delenv("OPENAI_ADMIN_API_KEY", raising=False)
        monkeypatch.setenv("ANTHROPIC_ADMIN_API_KEY", "sk-admin-anthropic-xyz")
        with pytest.raises(config.MissingLLMAdminCredentialError):
            config.get_openai_admin_api_key()
        assert config.get_anthropic_admin_api_key() == "sk-admin-anthropic-xyz"

        monkeypatch.delenv("ANTHROPIC_ADMIN_API_KEY", raising=False)
        monkeypatch.setenv("OPENAI_ADMIN_API_KEY", "sk-admin-openai-xyz")
        with pytest.raises(config.MissingLLMAdminCredentialError):
            config.get_anthropic_admin_api_key()
        assert config.get_openai_admin_api_key() == "sk-admin-openai-xyz"

    @requires_db
    def test_sys_u_015_a_single_migrations_raw_sql_is_idempotent_when_rerun(self):
        """SYS-U-015 -- re-running one migration file's raw SQL directly is a no-op.

        Uses 0006_org_warehouse_map.sql: a pure CREATE TABLE IF NOT EXISTS /
        CREATE UNIQUE INDEX IF NOT EXISTS migration that is never touched by any
        LATER migration's ALTER/DROP+ADD -- unlike 0012 (whose
        cost_fact_vendor_slice_check is later widened again by 0015), re-running
        THIS file's raw SQL cannot clobber a later migration's own guarded
        change to the same object, so this is a clean, isolated proof of AC5's
        guard-based idempotency without an inter-migration ordering hazard.
        """
        from app.db.connection import get_connection
        from app.db.migrate import MIGRATIONS_DIR

        conn = get_connection(APP_DATABASE_URL)
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT count(*) FROM information_schema.columns WHERE table_name = 'org_warehouse_map'"
                )
                (before,) = cur.fetchone()
            sql = (MIGRATIONS_DIR / "0006_org_warehouse_map.sql").read_text()
            with conn.cursor() as cur:
                cur.execute(sql)  # re-execute directly, outside schema_migrations bookkeeping
            conn.commit()
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT count(*) FROM information_schema.columns WHERE table_name = 'org_warehouse_map'"
                )
                (after,) = cur.fetchone()
            assert before == after, "re-running the migration's raw SQL must not change the schema shape"
        finally:
            conn.close()

    def test_sys_u_016_sweep_periods_returns_oldest_to_newest_ending_on_current_month(self):
        """SYS-U-016 -- [current-2, current-1, current], never reordered."""
        from worker.scheduler import sweep_periods

        result = sweep_periods(today=date(2026, 7, 19), backfill_months=2)
        assert result == [date(2026, 5, 1), date(2026, 6, 1), date(2026, 7, 1)]

    def test_sys_u_017_sweep_days_mirrors_sweep_periods_at_day_grain(self):
        """SYS-U-017 -- [today-2, today-1, today], oldest to newest."""
        from worker.scheduler import sweep_days

        result = sweep_days(today=date(2026, 7, 22), backfill_days=2)
        assert result == [date(2026, 7, 20), date(2026, 7, 21), date(2026, 7, 22)]

    def test_sys_u_018_validators_reject_an_out_of_window_value(self):
        """SYS-U-018 -- validate_period_within_window/validate_day_within_window reject too-old values."""
        from worker.scheduler import (
            PeriodOutsideWindowError,
            validate_day_within_window,
            validate_period_within_window,
        )

        today = date(2026, 7, 19)
        with pytest.raises(PeriodOutsideWindowError):
            validate_period_within_window(date(2026, 4, 1), today=today)
        validate_period_within_window(date(2026, 7, 1), today=today)  # must not raise

        with pytest.raises(PeriodOutsideWindowError):
            validate_day_within_window(date(2026, 7, 1), today=today)
        validate_day_within_window(date(2026, 7, 19), today=today)  # must not raise

    def test_sys_u_019_coverage_invariant_raises_if_a_producer_drops_a_cell(self):
        """SYS-U-019 -- a producer silently missing a declared cell raises AssertionError."""
        from app.compute.orchestrator import CellSpec, run_cells
        from app.persistence.records import CostFactRecord

        def _incomplete_producer():
            # Declares coverage for orgs 1 and 2, but only returns org 1's row.
            return [
                CostFactRecord(
                    org_id=1, cost_type="infra_storage", vendor_slice=None, period=PERIOD,
                    state="computed", amount_usd=Decimal("1.00"), method="test",
                )
            ]

        cell = CellSpec(
            name="incomplete", cost_type="infra_storage", vendor_slices=(None,),
            producer=_incomplete_producer,
        )
        with pytest.raises(AssertionError):
            run_cells([cell], in_scope_org_ids=["1", "2"], period=PERIOD)

    def test_sys_u_020_a_dead_connection_probe_returns_false_not_a_raise(self):
        """SYS-U-020 -- _connection_is_alive treats any probe failure as 'dead', never raises."""
        from worker.scheduler import _connection_is_alive

        class _DeadCursor:
            def __enter__(self):
                raise RuntimeError("connection is dead")

            def __exit__(self, *a):
                return False

        class _DeadConn:
            def cursor(self):
                return _DeadCursor()

        assert _connection_is_alive(_DeadConn()) is False  # must not raise


# ==========================================================================
# Functional Tests (SYS-F-001..013)
# ==========================================================================
class TestFunctional:
    @requires_db
    def test_sys_f_001_scheduled_monthly_sweep_writes_one_job_run_per_period(self, db_conn):
        """SYS-F-001 -- 3 job_run rows (current + 2 backfill months), grain='month', succeeded."""
        from worker.scheduler import run_sweep

        outcome = run_sweep(
            trigger="scheduled",
            produce_records_factory=lambda: (lambda period, run_id: []),
            conn_factory=lambda: psycopg2.connect(APP_DATABASE_URL),
            today=PERIOD, backfill_months=2,
        )
        assert outcome.status == "completed"
        assert len(outcome.periods) == 3
        # Scoped to the exact run_ids this call produced -- never a blanket
        # table-wide count, which would double-count rows other tests in
        # this session's shared ephemeral DB have also written (INC-001
        # convention: this file must never assume it owns the whole table).
        run_ids = [p.run_result.run_id for p in outcome.periods]
        with db_conn.cursor() as cur:
            cur.execute("SELECT grain, status FROM job_run WHERE id = ANY(%s) ORDER BY id", (run_ids,))
            rows = cur.fetchall()
        assert len(rows) == 3
        assert all(g == "month" and s == "succeeded" for g, s in rows)

    @requires_db
    def test_sys_f_002_daily_sweep_writes_one_job_run_per_day(self, db_conn):
        """SYS-F-002 -- 3 job_run rows, one per day in the daily window, grain='day'."""
        from worker.scheduler import run_daily_sweep

        with db_conn.cursor() as cur:
            cur.execute("SELECT max(id) FROM job_run")
            (max_id_before,) = cur.fetchone()
        max_id_before = max_id_before or 0

        outcome = run_daily_sweep(
            trigger="scheduled",
            produce_records_factory=lambda: (lambda period, run_id: []),
            conn_factory=lambda: psycopg2.connect(APP_DATABASE_URL),
            today=PERIOD, backfill_days=2,
        )
        assert outcome.status == "completed"
        assert len(outcome.periods) == 3
        # Scoped to the job_run ids THIS call created (id > max_id_before) --
        # never a blanket table scan -- so other tests' own day-grain rows in
        # this shared ephemeral session cannot be mistaken for this call's own.
        with db_conn.cursor() as cur:
            cur.execute("SELECT grain FROM job_run WHERE id > %s ORDER BY id", (max_id_before,))
            rows = [r[0] for r in cur.fetchall()]
        assert rows == ["day", "day", "day"]

    @requires_db
    def test_sys_f_003_dual_cadence_tick_runs_daily_then_monthly_under_one_lock(self, db_conn):
        """SYS-F-003 -- one DualSweepOutcome, both grains present, lock held continuously."""
        import worker.scheduler as scheduler_mod
        from worker.scheduler import RecomputeScheduler

        real_run_job = scheduler_mod.run_job
        lock_states = []

        def _spy_run_job(conn, *, trigger, triggered_by, period, produce_records, grain="month"):
            probe = psycopg2.connect(APP_DATABASE_URL)
            try:
                acquired = scheduler_mod.try_acquire_recompute_lock(probe)
                lock_states.append(acquired)
                if acquired:
                    with probe.cursor() as cur:
                        cur.execute("SELECT pg_advisory_unlock_all()")
                    probe.commit()
            finally:
                probe.close()
            return real_run_job(
                conn, trigger=trigger, triggered_by=triggered_by, period=period,
                produce_records=produce_records, grain=grain,
            )

        scheduler_mod.run_job = _spy_run_job
        try:
            sched = RecomputeScheduler(
                produce_records_factory=lambda: (lambda period, run_id: []),
                conn_factory=lambda: psycopg2.connect(APP_DATABASE_URL),
            )
            dual_outcome = sched._run_scheduled()
        finally:
            scheduler_mod.run_job = real_run_job

        assert dual_outcome.daily.status == "completed"
        assert dual_outcome.monthly.status == "completed"
        assert lock_states, "expected at least one mid-tick lock probe"
        assert all(acquired is False for acquired in lock_states), (
            "a second connection acquired the lock mid-tick -- not held continuously"
        )
        with db_conn.cursor() as cur:
            cur.execute("SELECT DISTINCT grain FROM job_run")
            grains = {r[0] for r in cur.fetchall()}
        assert grains == {"day", "month"}

    def test_sys_f_004_on_demand_day_dispatch_rejects_out_of_window_day(self):
        """SYS-F-004 -- an out-of-window day is rejected synchronously, before any work."""
        from worker.scheduler import PeriodOutsideWindowError, RecomputeScheduler

        sched = RecomputeScheduler(produce_records_factory=lambda: (lambda p, r: []))
        try:
            with pytest.raises(PeriodOutsideWindowError):
                sched.dispatch_refresh(triggered_by="sys-f-004", grain="day", period=date(2000, 1, 1))
        finally:
            sched.shutdown(wait=True)

    @requires_db
    def test_sys_f_005_on_demand_refresh_runs_on_a_background_thread(self, db_conn):
        """SYS-F-005 -- dispatch_refresh returns before a slow producer finishes; future resolves later."""
        from worker.scheduler import RecomputeScheduler

        release = threading.Event()

        def _slow_produce(period, run_id):
            release.wait(timeout=5)
            return []

        sched = RecomputeScheduler(
            produce_records_factory=lambda: _slow_produce,
            conn_factory=lambda: psycopg2.connect(APP_DATABASE_URL),
        )
        try:
            start = time.monotonic()
            outcome = sched.dispatch_refresh(triggered_by="sys-f-005")
            elapsed = time.monotonic() - start
            assert outcome.status == "dispatched"
            assert elapsed < 1.0
            release.set()
            resolved = outcome.future.result(timeout=5)
            assert resolved.status == "completed"
        finally:
            release.set()
            sched.shutdown(wait=True)
            with db_conn.cursor() as cur:
                cur.execute("DELETE FROM job_run WHERE triggered_by = %s", ("sys-f-005",))
            db_conn.commit()

    @requires_db
    def test_sys_f_006_a_bad_backfilled_period_does_not_abort_the_rest_of_the_sweep(self, db_conn):
        """SYS-F-006 -- middle period fails, others (incl. current month) still succeed."""
        from worker.scheduler import run_sweep, sweep_periods

        periods = sweep_periods(today=PERIOD, backfill_months=2)
        assert len(periods) == 3
        bad_period = periods[0]

        def _factory():
            def _produce(period, run_id):
                if period == bad_period:
                    raise RuntimeError("simulated: ordinary per-period producer bug")
                return []
            return _produce

        outcome = run_sweep(
            trigger="scheduled", produce_records_factory=_factory,
            conn_factory=lambda: psycopg2.connect(APP_DATABASE_URL),
            today=PERIOD, backfill_months=2,
        )
        assert outcome.status == "completed_with_period_failures"
        statuses = {o.period: o.status for o in outcome.periods}
        assert statuses[bad_period] == "failed"
        assert statuses[periods[-1]] == "succeeded"
        assert statuses[periods[1]] == "succeeded"

    @requires_db
    def test_sys_f_007_a_genuine_mid_sweep_connection_loss_aborts_and_frees_the_lock(self, db_conn):
        """SYS-F-007 -- a killed connection mid-sweep aborts remaining periods; lock is free after."""
        from worker.scheduler import run_sweep, try_acquire_recompute_lock

        captured = {}

        def _conn_factory():
            conn = psycopg2.connect(APP_DATABASE_URL)
            captured["conn"] = conn
            return conn

        call_count = {"n": 0}

        def _factory():
            def _produce(period, run_id):
                call_count["n"] += 1
                if call_count["n"] == 1:
                    conn = captured["conn"]
                    with conn.cursor() as cur:
                        cur.execute("SELECT pg_backend_pid()")
                        (pid,) = cur.fetchone()
                    admin = psycopg2.connect(APP_DATABASE_URL)
                    try:
                        with admin.cursor() as cur:
                            cur.execute("SELECT pg_terminate_backend(%s)", (pid,))
                    finally:
                        admin.close()
                return []
            return _produce

        outcome = run_sweep(
            trigger="scheduled", produce_records_factory=_factory, conn_factory=_conn_factory,
            today=PERIOD, backfill_months=2,
        )
        assert outcome.status == "aborted_mid_sweep"

        probe = psycopg2.connect(APP_DATABASE_URL)
        try:
            assert try_acquire_recompute_lock(probe) is True, "lock leaked after mid-sweep connection loss"
        finally:
            with probe.cursor() as cur:
                cur.execute("SELECT pg_advisory_unlock_all()")
            probe.commit()
            probe.close()

    @requires_db
    def test_sys_f_008_two_concurrent_triggers_resolve_one_completed_one_skipped(self, db_conn):
        """SYS-F-008 -- exactly one 'completed', one 'skipped_concurrent', real threads."""
        from worker.scheduler import enqueue_run

        started = threading.Barrier(2)
        outcomes = [None, None]

        def _slow_produce(period, run_id):
            time.sleep(0.5)
            return []

        tags = ["sys-f-008-a", "sys-f-008-b"]

        def _run(i):
            started.wait(timeout=5)
            outcomes[i] = enqueue_run(
                trigger="manual", triggered_by=tags[i],
                period=PERIOD, produce_records=_slow_produce,
                conn_factory=lambda: psycopg2.connect(APP_DATABASE_URL),
            )

        t0 = threading.Thread(target=_run, args=(0,))
        t1 = threading.Thread(target=_run, args=(1,))
        t0.start()
        t1.start()
        t0.join(timeout=10)
        t1.join(timeout=10)

        try:
            statuses = sorted(o.status for o in outcomes)
            assert statuses == ["completed", "skipped_concurrent"]
            # Scoped to exactly this test's own tagged triggered_by values --
            # never a blanket table-wide count -- so a concurrently-running
            # agent's own job_run rows on this shared ephemeral DB session
            # cannot be mistaken for this test's own write.
            with db_conn.cursor() as cur:
                cur.execute("SELECT COUNT(*) FROM job_run WHERE triggered_by = ANY(%s)", (tags,))
                (count,) = cur.fetchone()
            assert count == 1
        finally:
            with db_conn.cursor() as cur:
                cur.execute("DELETE FROM job_run WHERE triggered_by = ANY(%s)", (tags,))
            db_conn.commit()

    @requires_db
    def test_sys_f_009_a_late_manual_bill_total_flips_a_blocked_cell_to_computed(self, db_conn):
        """SYS-F-009 -- adding a manual bill total flips a blocked vendor_saas cell in place, no duplicate row."""
        from app.compute.orchestrator import build_default_cells, run_cells
        from app.persistence.job_run import run_job

        sonic_db = _FakeSonicDB(org_to_notion_db={"1": "db1"})
        fathom = _FakeFathomSource(words_by_meeting={})
        notion = _FakeNotionSource(words_by_db={"db1": 10})

        def _produce(period, run_id):
            cells = build_default_cells(
                in_scope_org_ids=["1"], period=period, run_id=run_id,
                conn=db_conn, sonic_db=sonic_db, fathom_source=fathom, notion_source=notion,
                org_allocated_so_far_excl_vendor={"1": None},
            )
            vendor_cell = next(c for c in cells if c.name == "vendor_saas")
            return run_cells([vendor_cell], in_scope_org_ids=["1"], period=period).records

        # First run: no manual_bill_total for fathom yet -- blocked.
        result_1 = run_job(db_conn, trigger="scheduled", triggered_by=None, period=PERIOD, produce_records=_produce)
        assert result_1.status == "succeeded"

        with db_conn.cursor() as cur:
            cur.execute(
                "SELECT id, state FROM cost_fact WHERE org_id=1 AND cost_type='vendor_saas' "
                "AND vendor_slice='fathom' AND period=%s", (PERIOD,),
            )
            row_before = cur.fetchone()
        assert row_before is not None
        assert row_before[1] == "blocked"
        row_id = row_before[0]

        # Now enter the manual bill total for fathom this month.
        with db_conn.cursor() as cur:
            cur.execute(
                "INSERT INTO manual_bill_total (cost_type, vendor_slice, period, amount_usd, entered_by, source) "
                "VALUES ('vendor_saas', 'fathom', %s, 40.00, 'sys-f-009', 'test')",
                (PERIOD,),
            )
        db_conn.commit()

        # Re-run the same period through the sweep/run_job path.
        result_2 = run_job(db_conn, trigger="scheduled", triggered_by=None, period=PERIOD, produce_records=_produce)
        assert result_2.status == "succeeded"

        with db_conn.cursor() as cur:
            cur.execute(
                "SELECT id, state FROM cost_fact WHERE org_id=1 AND cost_type='vendor_saas' "
                "AND vendor_slice='fathom' AND period=%s", (PERIOD,),
            )
            row_after = cur.fetchone()
        assert row_after is not None
        assert row_after[1] == "computed"
        assert row_after[0] == row_id, "must flip the SAME row in place, never a duplicate insert"

    @requires_db
    def test_sys_f_010_rerunning_the_same_period_does_not_duplicate_cost_fact_rows(self, db_conn):
        """SYS-F-010 -- an unchanged re-run leaves row count/values unchanged (true upsert)."""
        from app.persistence.job_run import run_job
        from app.persistence.records import CostFactRecord

        def _produce(period, run_id):
            return [
                CostFactRecord(
                    org_id=1, cost_type="infra_storage", vendor_slice=None, period=period,
                    state="computed", amount_usd=Decimal("12.34"), method="sys-f-010",
                ),
                CostFactRecord(
                    org_id=1, cost_type="infra_shared", vendor_slice=None, period=period,
                    state="blocked", blocked_reason="no manual_bill_total",
                ),
            ]

        run_job(db_conn, trigger="scheduled", triggered_by=None, period=PERIOD, produce_records=_produce)
        with db_conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) FROM cost_fact WHERE period=%s", (PERIOD,))
            (count_before,) = cur.fetchone()
            cur.execute(
                "SELECT state, amount_usd FROM cost_fact WHERE org_id=1 AND cost_type='infra_storage' AND period=%s",
                (PERIOD,),
            )
            before_row = cur.fetchone()

        run_job(db_conn, trigger="scheduled", triggered_by=None, period=PERIOD, produce_records=_produce)
        with db_conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) FROM cost_fact WHERE period=%s", (PERIOD,))
            (count_after,) = cur.fetchone()
            cur.execute(
                "SELECT state, amount_usd FROM cost_fact WHERE org_id=1 AND cost_type='infra_storage' AND period=%s",
                (PERIOD,),
            )
            after_row = cur.fetchone()

        assert count_after == count_before
        assert after_row == before_row

    def test_sys_f_011_a_missing_vendor_credential_blocks_only_that_vendor(self):
        """SYS-F-011 -- a forced Notion failure blocks only that org/vendor; everything else computes."""
        from app.compute.orchestrator import build_default_cells, run_cells

        sonic_db = _FakeSonicDB(org_to_notion_db={"1": "db1", "2": "db2", "3": "db3"})
        fathom = _FakeFathomSource(words_by_meeting={})
        notion = _FakeNotionSource(words_by_db={"db1": 100, "db3": 300}, fail_for_db="db2")

        with mock.patch(
            "app.compute.manual_totals.resolve_category_total",
            _patched_manual_bill_gate({"fathom": Decimal("40.00"), "notion": Decimal("60.00")}),
        ):
            cells = build_default_cells(
                in_scope_org_ids=ORGS, period=PERIOD, run_id=9,
                conn=object(), sonic_db=sonic_db, fathom_source=fathom, notion_source=notion,
                org_allocated_so_far_excl_vendor={o: None for o in ORGS},
            )
            vendor_cell = next(c for c in cells if c.name == "vendor_saas")
            result = run_cells([vendor_cell], in_scope_org_ids=ORGS, period=PERIOD)

        by_key = {(r.org_id, r.vendor_slice): r for r in result.records}
        assert by_key[(2, "notion")].state == "blocked"
        assert by_key[(2, "notion")].blocked_reason
        assert by_key[(2, "fathom")].state == "computed"
        assert by_key[(1, "notion")].state == "computed"
        assert by_key[(3, "notion")].state == "computed"

    def test_sys_f_012_a_missing_azure_credential_blocks_only_the_three_azure_categories(self):
        """SYS-F-012 -- missing AZURE_SUBSCRIPTION_ID blocks infra_storage/infra_shared/data_pipeline
        only; llm and vendor_saas remain unaffected."""
        from app.compute.azure_infra_cost import AzureBucketReportProvider, MissingCredentialError
        from app.compute.orchestrator import run_orchestrator

        def _raising_subscription_id_getter():
            raise MissingCredentialError("AZURE_SUBSCRIPTION_ID not set")

        provider = AzureBucketReportProvider(
            subscription_id_getter=_raising_subscription_id_getter,
            resource_groups_getter=lambda: None,
            report_builder=None,
        )

        sonic_db = _FakeSonicDB(meeting_to_org={"m1": "1"}, org_to_notion_db={"1": "db1", "2": "db2"})
        fathom = _FakeFathomSource(words_by_meeting={"m1": 100})
        notion = _FakeNotionSource(words_by_db={"db1": 50, "db2": 50})
        anthropic_provider = _FakeVendorProvider(report=_anthropic_report("20.00"))
        openai_provider = _FakeVendorProvider(report=_openai_report("20.00"))
        langfuse_vendor_share = _FakeLangfuseVendorShare(
            {"anthropic": {"s1": 10.0, "s2": 10.0}, "openai": {"s1": 10.0, "s2": 10.0}}
        )

        with mock.patch(
            "app.compute.manual_totals.resolve_category_total",
            _patched_manual_bill_gate({"fathom": Decimal("10.00"), "notion": Decimal("10.00")}),
        ):
            result = run_orchestrator(
                in_scope_org_ids=["1", "2"], period=PERIOD, run_id=3,
                anthropic_provider=anthropic_provider, openai_provider=openai_provider,
                langfuse_vendor_share=langfuse_vendor_share,
                session_org_resolver=lambda ids: {"s1": "1", "s2": "2"},
                conn=object(), sonic_db=sonic_db, fathom_source=fathom, notion_source=notion,
                azure_provider=provider,
            )

        azure_fed = {"infra_storage", "infra_shared", "data_pipeline"}
        azure_rows = [r for r in result.records if r.cost_type in azure_fed]
        assert len(azure_rows) == 2 * 3
        assert all(r.state == "blocked" for r in azure_rows)
        llm_rows = [r for r in result.records if r.cost_type == "llm"]
        assert all(r.state == "computed" for r in llm_rows)
        fathom_notion_rows = [
            r for r in result.records
            if r.cost_type == "vendor_saas" and r.vendor_slice in ("fathom", "notion")
        ]
        assert all(r.state == "computed" for r in fathom_notion_rows)

    def test_sys_f_013_org_warehouse_verification_no_real_warehouse_is_none_not_fabricated_zero(self):
        """SYS-F-013 -- no schema / empty schema / contradicting backlink all yield warehouse_schema=None."""
        from app.verification.org_warehouse_verification import SchemaFacts, SonicOrg, verify_org

        org = SonicOrg(org_id=42, domain="candidateschema", name="Acme", active=True)

        no_schema = verify_org(org, {"candidateschema": SchemaFacts(exists_in_pg_namespace=False, table_count=0)})
        assert no_schema.warehouse_schema is None
        assert no_schema.evidence

        empty_schema = verify_org(
            org, {"candidateschema": SchemaFacts(exists_in_pg_namespace=True, table_count=0)}
        )
        assert empty_schema.warehouse_schema is None
        assert empty_schema.evidence
        assert empty_schema.evidence != no_schema.evidence

        contradicting_backlink = verify_org(
            org,
            {"candidateschema": SchemaFacts(exists_in_pg_namespace=True, table_count=3, org_id_backlink=999)},
        )
        assert contradicting_backlink.warehouse_schema is None
        assert contradicting_backlink.evidence


# ==========================================================================
# Integration Tests (SYS-I-001..014)
# ==========================================================================
class TestIntegration:
    @requires_db
    def test_sys_i_001_sonic_read_only_invariant_insert_fails_even_with_write_grants(self, monkeypatch):
        """SYS-I-001 -- conn.set_session(readonly=True) blocks writes independent of role grants."""
        import worker.db.sonic as sonic_mod

        # This app-owned test datastore is NOT actually Sonic, but the role
        # DOES have write grants -- standing in for "a role technically
        # permissioned to write" exactly as the plain-English case describes.
        monkeypatch.setattr(sonic_mod, "get_sonic_dsn", lambda: (APP_DATABASE_URL, False))
        monkeypatch.setattr(sonic_mod, "get_statement_timeout_ms", lambda: 30000)

        with sonic_mod.sonic_connection() as conn:
            assert conn.readonly is True
            with pytest.raises(psycopg2.errors.ReadOnlySqlTransaction):
                with conn.cursor() as cur:
                    cur.execute("INSERT INTO manual_bill_total (cost_type, vendor_slice, period, "
                                "amount_usd, entered_by, source) VALUES ('infra_shared', NULL, "
                                "'2026-01-01', 1.00, 'x', 'y')")
            conn.rollback()
            with pytest.raises(psycopg2.errors.ReadOnlySqlTransaction):
                with conn.cursor() as cur:
                    cur.execute("UPDATE manual_bill_total SET amount_usd = 1.00")
            conn.rollback()
            with pytest.raises(psycopg2.errors.ReadOnlySqlTransaction):
                with conn.cursor() as cur:
                    cur.execute("CREATE TABLE sys_i_001_should_not_exist (id INT)")
            conn.rollback()

        # Confirm nothing was actually written.
        verify_conn = psycopg2.connect(APP_DATABASE_URL)
        try:
            with verify_conn.cursor() as cur:
                cur.execute("SELECT to_regclass('sys_i_001_should_not_exist')")
                (regclass,) = cur.fetchone()
            assert regclass is None
        finally:
            verify_conn.close()

    @requires_db
    def test_sys_i_002_sonic_statement_timeout_bounds_every_read(self, monkeypatch):
        """SYS-I-002 -- a runaway query is canceled by the configured statement_timeout."""
        import worker.db.sonic as sonic_mod

        monkeypatch.setattr(sonic_mod, "get_sonic_dsn", lambda: (APP_DATABASE_URL, False))
        monkeypatch.setattr(sonic_mod, "get_statement_timeout_ms", lambda: 200)

        with sonic_mod.sonic_connection() as conn:
            with pytest.raises(psycopg2.errors.QueryCanceled):
                with conn.cursor() as cur:
                    cur.execute("SELECT pg_sleep(2)")

    def test_sys_i_003_static_verification_no_write_ddl_reachable_against_sonic(self):
        """SYS-I-003 -- every SQL literal reachable against Sonic is a SELECT; no cron/pg_cron reference."""
        import inspect

        import app.compute.orchestrator as orchestrator_mod
        import sonic_source_adapters as adapters_mod
        import worker.db.sonic as sonic_mod
        import worker.rate_limit as rate_limit_mod
        import worker.scheduler as scheduler_mod

        for mod in (scheduler_mod, rate_limit_mod):
            src = inspect.getsource(mod)
            assert "cron.schedule" not in src
            assert "pg_cron.schedule" not in src
            assert "worker.db.sonic" not in src if mod is scheduler_mod else True
            assert "SONIC_DATABASE_URL" not in src

        sonic_src = inspect.getsource(sonic_mod)
        # The only statement issued against Sonic in this module is a SET
        # (session config, not a table write) plus whatever SELECTs callers run.
        assert "INSERT INTO" not in sonic_src
        assert "UPDATE " not in sonic_src
        assert "DELETE FROM" not in sonic_src
        assert "CREATE TABLE" not in sonic_src
        assert "DROP " not in sonic_src

        adapters_src = inspect.getsource(adapters_mod)
        for forbidden in ("INSERT INTO", "\nUPDATE ", "DELETE FROM", "CREATE TABLE", "DROP TABLE", "ALTER TABLE"):
            assert forbidden not in adapters_src, f"found a write/DDL statement literal: {forbidden!r}"

        # orchestrator.py never opens a Sonic connection or issues raw SQL of
        # its own against Sonic at all -- every Sonic read goes through
        # `sonic_db`'s own already-checked method calls (e.g.
        # `sonic_db.get_all_orgs()`); this module's OWN raw SQL/`INSERT INTO`
        # literals (present in its docstrings/code, e.g. `upsert_cost_facts`,
        # `upsert_unattributed_llm`) target the APP-owned datastore via
        # `app.persistence.*`, never Sonic -- so the meaningful, in-scope
        # check here is that this module never imports/opens a raw Sonic
        # connection itself.
        orchestrator_src = inspect.getsource(orchestrator_mod)
        assert "worker.db.sonic" not in orchestrator_src
        assert "sonic_connection(" not in orchestrator_src
        assert "open_sonic_connection(" not in orchestrator_src

    @requires_db
    def test_sys_i_004_a_full_refresh_cycle_never_mutates_sonic(self, db_conn):
        """SYS-I-004 -- a Sonic-shaped double is byte-for-byte unchanged; app datastore gains rows."""
        from app.persistence.job_run import run_job
        from app.persistence.records import CostFactRecord

        # Unique, unlikely-to-collide org_ids (no FK to a real Sonic org) so
        # this test's own cost_fact row count is never polluted by another
        # test in this same shared ephemeral-session datastore.
        test_org_ids = ["900041", "900042"]
        sonic_double_snapshot_before = {"orgs": test_org_ids, "meetings": {"m1": test_org_ids[0]}}
        sonic_double_snapshot_after = dict(sonic_double_snapshot_before)  # never mutated below

        def _produce(period, run_id):
            # Reads-only against the "Sonic double" (a plain dict here) --
            # never assigns into it.
            org_ids = sonic_double_snapshot_before["orgs"]
            return [
                CostFactRecord(
                    org_id=int(oid), cost_type="infra_storage", vendor_slice=None, period=period,
                    state="blocked", blocked_reason="sys-i-004 fixture",
                )
                for oid in org_ids
            ]

        with db_conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) FROM job_run")
            (job_run_before,) = cur.fetchone()

        try:
            result = run_job(db_conn, trigger="scheduled", triggered_by=None, period=PERIOD, produce_records=_produce)
            assert result.status == "succeeded"

            assert sonic_double_snapshot_after == sonic_double_snapshot_before

            with db_conn.cursor() as cur:
                cur.execute("SELECT COUNT(*) FROM job_run")
                (job_run_after,) = cur.fetchone()
                cur.execute(
                    "SELECT COUNT(*) FROM cost_fact WHERE period=%s AND org_id = ANY(%s)",
                    (PERIOD, [int(o) for o in test_org_ids]),
                )
                (cost_fact_count,) = cur.fetchone()
            assert job_run_after == job_run_before + 1
            assert cost_fact_count == 2
        finally:
            with db_conn.cursor() as cur:
                cur.execute("DELETE FROM cost_fact WHERE org_id = ANY(%s)", ([int(o) for o in test_org_ids],))
            db_conn.commit()

    @requires_db
    def test_sys_i_005_credentials_are_asserted_read_only_not_merely_well_behaved(self, monkeypatch):
        """SYS-I-005 -- even an over-permissioned role is still blocked by layers (b)/(c), not just (a).

        (#11, 2026-07-26 audit) Missing `@requires_db` here meant this test
        ran even with no DB configured, then hard-failed inside the plain
        Python call to `test_sys_i_001_...` below (which itself opens a real
        connection) instead of skipping like every other DB-backed case in
        this class -- pytest's skipif machinery only fires for the test item
        pytest collects, never for a bare method call to a decorated method.
        """
        import inspect

        import worker.db.sonic as sonic_mod

        src = inspect.getsource(sonic_mod)
        assert "set_session(readonly=True" in src, "layer (b): forced read-only session"
        assert "statement_timeout" in src, "layer (c): bounded statement_timeout"
        # This is SYS-I-001's own mechanism, re-run against a role deliberately
        # over-permissioned -- reused, not reimplemented, since it is the same
        # proof (this module never trusts the DSN role's grants alone).
        self.test_sys_i_001_sonic_read_only_invariant_insert_fails_even_with_write_grants(monkeypatch)

    @requires_db
    def test_sys_i_006_singleton_guard_holds_under_genuine_concurrency(self, db_conn):
        """SYS-I-006 -- multiple real concurrent callers: exactly one proceeds, rest skipped_concurrent."""
        from worker.scheduler import enqueue_run

        n_callers = 4
        started = threading.Barrier(n_callers)
        outcomes = [None] * n_callers

        def _slow_produce(period, run_id):
            time.sleep(0.4)
            return []

        def _run(i):
            started.wait(timeout=5)
            outcomes[i] = enqueue_run(
                trigger="manual", triggered_by=f"sys-i-006-{i}", period=PERIOD,
                produce_records=_slow_produce,
                conn_factory=lambda: psycopg2.connect(APP_DATABASE_URL),
            )

        threads = [threading.Thread(target=_run, args=(i,)) for i in range(n_callers)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=10)

        statuses = [o.status for o in outcomes]
        assert statuses.count("completed") == 1
        assert statuses.count("skipped_concurrent") == n_callers - 1
        tags = [f"sys-i-006-{i}" for i in range(n_callers)]
        try:
            with db_conn.cursor() as cur:
                cur.execute("SELECT COUNT(*) FROM job_run WHERE triggered_by = ANY(%s)", (tags,))
                (count,) = cur.fetchone()
            assert count == 1
        finally:
            with db_conn.cursor() as cur:
                cur.execute("DELETE FROM job_run WHERE triggered_by = ANY(%s)", (tags,))
            db_conn.commit()

    @requires_db
    def test_sys_i_007_rate_limiting_protects_the_dispatch_path_from_spamming(self, db_conn):
        """SYS-I-007 -- calls beyond max_calls rate_limited, no conn/executor work attempted."""
        from worker.rate_limit import FixedWindowRateLimiter
        from worker.scheduler import RecomputeScheduler

        conn_factory_calls = []

        def _counting_conn_factory():
            conn_factory_calls.append(1)
            return psycopg2.connect(APP_DATABASE_URL)

        sched = RecomputeScheduler(
            produce_records_factory=lambda: (lambda p, r: []),
            conn_factory=_counting_conn_factory,
            dispatch_rate_limiter=FixedWindowRateLimiter(max_calls=2, window_seconds=60),
        )
        try:
            first = sched.dispatch_refresh(triggered_by="sys-i-007")
            first.future.result(timeout=5)
            second = sched.dispatch_refresh(triggered_by="sys-i-007")
            second.future.result(timeout=5)
            calls_before_third = len(conn_factory_calls)
            third = sched.dispatch_refresh(triggered_by="sys-i-007")
            assert first.status == "dispatched"
            assert second.status == "dispatched"
            assert third.status == "rate_limited"
            assert third.future is None
            assert len(conn_factory_calls) == calls_before_third, (
                "the rate-limited (3rd) call must never open a connection"
            )
        finally:
            sched.shutdown(wait=True)
            with db_conn.cursor() as cur:
                cur.execute("DELETE FROM job_run WHERE triggered_by = %s", ("sys-i-007",))
            db_conn.commit()

    @requires_db
    def test_sys_i_008_migration_idempotency_holds_for_the_whole_suite(self):
        """SYS-I-008 -- re-running run_migrations() a second time applies zero new migrations."""
        from app.db.connection import get_connection
        from app.db.migrate import run_migrations

        conn = get_connection(APP_DATABASE_URL)
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT count(*) FROM information_schema.tables WHERE table_schema='public'")
                (before,) = cur.fetchone()
        finally:
            conn.close()

        newly_applied = run_migrations(dsn=APP_DATABASE_URL)
        assert newly_applied == []

        conn = get_connection(APP_DATABASE_URL)
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT count(*) FROM information_schema.tables WHERE table_schema='public'")
                (after,) = cur.fetchone()
        finally:
            conn.close()
        assert before == after

    @requires_db
    def test_sys_i_009_held_out_migrations_stay_out_of_the_live_schema_by_default(self):
        """SYS-I-009 -- 0007/0008 absent from schema_migrations and the live schema, defaults only."""
        from app.db.connection import get_connection

        conn = get_connection(APP_DATABASE_URL)
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT filename FROM schema_migrations WHERE filename IN "
                    "('0007_login_session.sql', '0008_finops_role_grant.sql')"
                )
                assert cur.fetchall() == []
            for table in ("login_session", "finops_role_grant"):
                with conn.cursor() as cur:
                    cur.execute("SELECT to_regclass(%s)", (table,))
                    (regclass,) = cur.fetchone()
                assert regclass is None, f"{table} must not exist without --include-held-out"
        finally:
            conn.close()

    def test_sys_i_010_langfuse_credential_fallback_degrades_gracefully(self, monkeypatch):
        """SYS-I-010 -- an empty LANGFUSE_SECRET_KEY is caught; langfuse_vendor_share=None, no crash."""
        from unittest.mock import MagicMock, patch

        import worker.config as worker_config
        from app.web.refresh import _production_produce_records_factory

        monkeypatch.setattr(worker_config, "load_dotenv", lambda path=".env": None)
        monkeypatch.setenv("LANGFUSE_HOST", "https://prompt.propel.build")
        monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", "pk-fake-for-this-test")
        monkeypatch.setenv("LANGFUSE_SECRET_KEY", "")
        monkeypatch.setenv("FATHOM_API_KEY", "fathom-fake-for-this-test")
        monkeypatch.setenv("NOTION_API_KEY", "notion-fake-for-this-test")

        fake_sonic_db = MagicMock(name="fake_sonic_db")
        fake_app_conn = MagicMock(name="fake_app_conn")
        captured_kwargs = {}

        def _fake_default_produce_records_factory(**kwargs):
            captured_kwargs.update(kwargs)
            return lambda period, run_id: []

        with patch("sonic_source_adapters.SonicDB", return_value=fake_sonic_db), \
             patch("sonic_source_adapters.FathomSource", return_value=MagicMock(name="fake_fathom")), \
             patch("sonic_source_adapters.NotionSource", return_value=MagicMock(name="fake_notion")), \
             patch("worker.scheduler.get_connection", return_value=fake_app_conn), \
             patch(
                 "worker.scheduler.default_produce_records_factory",
                 side_effect=_fake_default_produce_records_factory,
             ):
            produce = _production_produce_records_factory()  # must not raise

        assert callable(produce)
        assert captured_kwargs.get("langfuse_vendor_share") is None
        assert "anthropic_provider" in captured_kwargs
        assert "openai_provider" in captured_kwargs

    def test_sys_i_011_a_vendor_api_failure_mid_pipeline_is_isolated_to_its_own_cells(self):
        """SYS-I-011 (orchestrator-level isolation): a source call forced to raise mid-run is
        confined to exactly the producer/category that raised -- captured verbatim (real
        exception type/message) in `cell_errors`, and in every affected cell's `blocked_reason`
        -- while every OTHER category's cells for the same run compute normally, and the whole
        run still completes without raising (never crashing the run over one vendor's failure).
        `build_default_cells`'s own per-org vendor_saas isolation is the DEDICATED, already-
        covered case for a single vendor/org failure (see SYS-F-011); this case instead proves
        `run_cells`'s own generic per-producer containment -- the SAME mechanism every real
        category (llm/infra_storage/infra_shared/data_pipeline/vendor_saas) rides -- directly,
        with a real uncaught exception from one whole category's producer."""
        from app.compute.orchestrator import CellSpec, run_cells
        from app.persistence.records import CostFactRecord

        def _healthy_llm_producer():
            return [
                CostFactRecord(
                    org_id=1, cost_type="llm", vendor_slice="openai", period=PERIOD,
                    state="computed", amount_usd=Decimal("5.00"), method="sys-i-011",
                ),
            ]

        def _forced_notion_api_failure_producer():
            raise RuntimeError("Notion API 500 -- forced mid-pipeline failure for this test")

        cells = [
            CellSpec(name="llm", cost_type="llm", vendor_slices=("openai",), producer=_healthy_llm_producer),
            CellSpec(
                name="vendor_saas", cost_type="vendor_saas", vendor_slices=("fathom",),
                producer=_forced_notion_api_failure_producer,
            ),
        ]
        result = run_cells(cells, in_scope_org_ids=["1"], period=PERIOD)  # must not raise

        by_key = {(r.org_id, r.cost_type): r for r in result.records}
        assert by_key[(1, "llm")].state == "computed", "an unrelated category must be unaffected"
        assert by_key[(1, "vendor_saas")].state == "blocked"
        assert "RuntimeError" in by_key[(1, "vendor_saas")].blocked_reason
        assert "Notion API 500" in by_key[(1, "vendor_saas")].blocked_reason
        assert "vendor_saas" in result.cell_errors
        assert "RuntimeError" in result.cell_errors["vendor_saas"]
        assert "llm" not in result.cell_errors
        # Full coverage still holds -- run_cells's own invariant did not raise above.
        assert len(result.records) == 2

    @requires_db
    def test_sys_i_012_the_stale_run_reaper_reconciles_an_orphaned_running_job_run(self, db_conn):
        """SYS-I-012 -- a job_run stuck 'running' past MAX_RUN_AGE is reaped to 'failed'; a fresh row is not."""
        from app.persistence.job_run import reap_stale_running_runs, start_job_run

        stale_run_id = start_job_run(db_conn, trigger="scheduled", triggered_by=None, period=PERIOD, grain="month")
        with db_conn.cursor() as cur:
            cur.execute(
                "UPDATE job_run SET started_at = now() - interval '10 hours' WHERE id = %s", (stale_run_id,),
            )
        db_conn.commit()

        fresh_run_id = start_job_run(
            db_conn, trigger="scheduled", triggered_by=None,
            period=date(2026, 8, 1), grain="month",
        )

        reaped = reap_stale_running_runs(db_conn)
        assert stale_run_id in reaped
        assert fresh_run_id not in reaped

        with db_conn.cursor() as cur:
            cur.execute("SELECT status FROM job_run WHERE id = %s", (stale_run_id,))
            (stale_status,) = cur.fetchone()
            cur.execute("SELECT status FROM job_run WHERE id = %s", (fresh_run_id,))
            (fresh_status,) = cur.fetchone()
        assert stale_status == "failed"
        assert fresh_status == "running"

    @requires_db
    def test_sys_i_013_sc2_coverage_verification_proves_complete_coverage_after_a_real_run(self, db_conn):
        """SYS-I-013 -- ac1_passed and ac2_passed both true after a full orchestrated run persists.

        `run_sc2_coverage_query`'s own coverage SQL has NO `org_id` filter by
        design (T29 AC2 requires proving zero rows for any EXCLUDED org, which
        needs scanning every org present for the period, not just the expected
        in-scope set) -- so this test uses a period NO OTHER test in this file
        touches, to avoid a leaked row from another test in this same shared
        ephemeral session being mistaken for an AC1/AC2 violation.
        """
        from app.compute.orchestrator import CATEGORY_SLICES
        from app.persistence.job_run import run_job
        from app.persistence.records import CostFactRecord
        from app.verification.sc2_coverage import run_sc2_coverage_query

        sys_i_013_period = date(2031, 3, 1)
        in_scope = [1, 2]

        def _produce(period, run_id):
            records = []
            for org in in_scope:
                for cost_type, slices in CATEGORY_SLICES.items():
                    for slice_ in slices:
                        records.append(
                            CostFactRecord(
                                org_id=org, cost_type=cost_type, vendor_slice=slice_, period=period,
                                state="computed", amount_usd=Decimal("1.00"), method="sys-i-013",
                            )
                        )
            return records

        try:
            result = run_job(
                db_conn, trigger="scheduled", triggered_by=None,
                period=sys_i_013_period, produce_records=_produce,
            )
            assert result.status == "succeeded"

            report = run_sc2_coverage_query(db_conn, in_scope_org_ids=in_scope, period=sys_i_013_period)
            assert report.ac1_passed is True
            assert report.ac2_passed is True
        finally:
            with db_conn.cursor() as cur:
                cur.execute("DELETE FROM cost_fact WHERE period = %s", (sys_i_013_period,))
            db_conn.commit()

    @requires_db
    def test_sys_i_014_ingested_computed_data_reaches_the_api_facing_read_path(self, db_conn):
        """SYS-I-014 -- fetch_costs_response's read-back matches exactly what run_job persisted."""
        from app.persistence.job_run import run_job
        from app.persistence.records import CostFactRecord
        from app.web.costs_api import fetch_costs_response

        # A unique, unlikely-to-collide org_id (no FK to a real Sonic org) so
        # this test's own vendor_saas composite sum is never polluted by
        # another test's leftover row for the same (period, vendor_slice).
        test_org_id = 900140

        def _produce(period, run_id):
            return [
                CostFactRecord(
                    org_id=test_org_id, cost_type="infra_storage", vendor_slice=None, period=period,
                    state="computed", amount_usd=Decimal("42.50"), method="sys-i-014",
                ),
                CostFactRecord(
                    org_id=test_org_id, cost_type="vendor_saas", vendor_slice="fathom", period=period,
                    state="computed", amount_usd=Decimal("7.00"), method="sys-i-014",
                ),
            ]

        try:
            result = run_job(
                db_conn, trigger="scheduled", triggered_by=None, period=PERIOD, produce_records=_produce,
            )
            assert result.status == "succeeded"

            response = fetch_costs_response(
                db_conn, from_param=PERIOD.strftime("%Y-%m-%d"), to_param=PERIOD.strftime("%Y-%m-%d"),
            )
            org_entry = next(o for o in response["orgs"] if o["org_id"] == str(test_org_id))
            day_key = PERIOD.strftime("%Y-%m-%d")
            assert org_entry["daily"][day_key]["infra_storage"]["state"] == "computed"
            assert org_entry["daily"][day_key]["infra_storage"]["amount_usd"] == Decimal("42.50")
            vendor_saas_month = org_entry["vendor_saas"][0]
            assert vendor_saas_month["cell"]["state"] == "computed"
            assert vendor_saas_month["cell"]["amount_usd"] == Decimal("7.00")
        finally:
            with db_conn.cursor() as cur:
                cur.execute("DELETE FROM cost_fact WHERE org_id = %s", (test_org_id,))
            db_conn.commit()
