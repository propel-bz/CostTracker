"""tasks.md W3 -- On-demand refresh endpoint + "Run now" control.

Covers W3's five acceptance criteria:
  AC1 -- `POST /api/refresh` is callable by anyone (no role check), dispatches
         via C8's out-of-band seam (`RecomputeScheduler.dispatch_refresh`),
         and targets a SINGLE period (a one-run sweep).
  AC2 -- returns HTTP 202 immediately with exactly one of `accepted`/
         `skipped_concurrent`/`rate_limited`, never awaiting run completion;
         a refresh arriving while the lock is held returns `skipped_concurrent`.
  AC3 -- an optional `period` (YYYY-MM) is validated against C13's shared
         `validate_period_within_window`; older-than-window -> 400; inside
         window -> 202 with that period; no period -> current month.
  AC4 -- a coarse `FixedWindowRateLimiter` + C8's single-flight guard
         coalesce/refuse rapid-fire triggers.
  AC5 -- the "Run now" control is fire-and-forget: no synchronous success
         banner; state is surfaced via job-status polling.

Two groups, mirroring tests/test_scheduler.py's / tests/test_job_status_view
.py's established split:
  - Pure tests (no database, always run): exercise app.web.refresh's own
    functions directly against FAKE scheduler doubles (never touching
    worker.scheduler's real advisory-lock/job_run machinery), and the real
    HTTP route via FastAPI's TestClient with `create_app(scheduler=<fake>)`
    injected -- so these never need Sonic/Fathom/Notion/a real Postgres.
  - Live-DB tests (skipped unless APP_DATABASE_URL is set/reachable):
    exercise a REAL `worker.scheduler.RecomputeScheduler` (real advisory
    lock, real `job_run` writes) with a FAST/SLOW fake `produce_records`
    (never touching Sonic/Fathom/Notion -- this is a real-lock, fake-compute
    integration test, the same convention tests/test_scheduler.py's
    `LiveDbTests` already established), proving the actual dispatch/period/
    concurrency contract end-to-end.

Shared-DB hygiene (F8's own documented concurrency hazard -- see
worker/DEPLOYMENT.md / tasks.md F8's QA report): unlike
tests/test_scheduler.py's LiveDbTests (which does a blanket `DELETE FROM
job_run`/`cost_fact` in setUp), these live tests never touch a row this
file didn't itself create -- every write goes through a distinct
`triggered_by` tag this file owns, and cleanup is scoped to the EXACT
`run_id`s captured back from each call, never a table-wide DELETE. This is a
deliberately more conservative convention than the precedent, chosen
because this ticket's own tests exercise the shared GLOBAL advisory lock
(`RECOMPUTE_ADVISORY_LOCK_KEY`) directly -- a blanket cleanup here would risk
clobbering a concurrently-running agent's in-flight row.
"""
from __future__ import annotations

import os
import threading
import time
import unittest
from concurrent.futures import Future
from datetime import timedelta

import pytest

try:
    import psycopg2
except ImportError:  # pragma: no cover
    psycopg2 = None

from fastapi.testclient import TestClient

from app.web import refresh as refresh_wiring
from app.web.main import create_app
from app.web.routes import route_table
from worker.rate_limit import FixedWindowRateLimiter
from worker.scheduler import (
    DispatchOutcome,
    EnqueueOutcome,
    RecomputeScheduler,
    RunResult,
    current_period,
    sweep_periods,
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
TRIGGERED_BY = "w3-test-refresh-endpoint"


# ---------------------------------------------------------------------------
# Fake scheduler doubles for pure tests.
# ---------------------------------------------------------------------------


class _RecordingScheduler:
    """Records every dispatch_refresh() call and returns a pre-programmed
    DispatchOutcome -- never touches worker.scheduler's real advisory lock/
    job_run machinery, no database at all."""

    def __init__(self, outcome_factory):
        self.calls = []
        self._outcome_factory = outcome_factory

    def dispatch_refresh(self, *, triggered_by=None, period=None, rate_limiter=None, rate_limit_key="refresh"):
        self.calls.append({"triggered_by": triggered_by, "period": period})
        return self._outcome_factory(period)


def _resolved_future(outcome) -> Future:
    fut: Future = Future()
    fut.set_result(outcome)
    return fut


class _RealRateLimiterFakeScheduler:
    """Wires a REAL `worker.rate_limit.FixedWindowRateLimiter` (AC4) in
    front of an otherwise entirely fake, no-DB dispatch -- proves the route
    genuinely enforces the rate limiter's decision without needing a real
    RecomputeScheduler/database."""

    def __init__(self, limiter: FixedWindowRateLimiter):
        self._limiter = limiter
        self.dispatched_periods = []

    def dispatch_refresh(self, *, triggered_by=None, period=None, rate_limiter=None, rate_limit_key="refresh"):
        limiter = rate_limiter if rate_limiter is not None else self._limiter
        if not limiter.allow(rate_limit_key):
            return DispatchOutcome(status="rate_limited")
        resolved = period or current_period()
        self.dispatched_periods.append(resolved)
        run_id = len(self.dispatched_periods)
        outcome = EnqueueOutcome(status="completed", run_result=RunResult(run_id=run_id, status="succeeded", stats={}))
        return DispatchOutcome(status="dispatched", period=resolved, future=_resolved_future(outcome))


# ---------------------------------------------------------------------------
# AC3 -- period parsing/validation (pure, via handle_refresh_request).
# ---------------------------------------------------------------------------


def test_ac3_no_period_dispatches_none_and_defaults_to_current_month_in_the_response():
    sched = _RecordingScheduler(lambda period: DispatchOutcome(
        status="dispatched", period=period or current_period(), future=_resolved_future(
            EnqueueOutcome(status="completed", run_result=RunResult(run_id=1, status="succeeded", stats={}))
        ),
    ))
    status_code, body = refresh_wiring.handle_refresh_request(sched, period_raw=None)
    assert status_code == 202
    assert body["status"] == "accepted"
    assert body["period"] == current_period().strftime("%Y-%m")
    assert len(sched.calls) == 1
    assert sched.calls[0]["period"] is None  # AC3: current-month default resolved downstream, not here


def test_ac3_blank_period_string_also_defaults_to_current_month():
    sched = _RecordingScheduler(lambda period: DispatchOutcome(
        status="dispatched", period=period or current_period(), future=_resolved_future(
            EnqueueOutcome(status="completed", run_result=RunResult(run_id=1, status="succeeded", stats={}))
        ),
    ))
    status_code, _ = refresh_wiring.handle_refresh_request(sched, period_raw="   ")
    assert status_code == 202
    assert sched.calls[0]["period"] is None


def test_ac3_unparseable_period_returns_400_and_never_dispatches():
    sched = _RecordingScheduler(lambda period: (_ for _ in ()).throw(AssertionError("must not dispatch")))
    status_code, body = refresh_wiring.handle_refresh_request(sched, period_raw="not-a-period")
    assert status_code == 400
    assert body["error"] == "invalid_period"
    assert sched.calls == []


def test_ac3_period_older_than_window_returns_400_and_never_dispatches():
    too_old = sweep_periods()[0] - timedelta(days=32)  # one month before the window's own oldest
    too_old_str = too_old.replace(day=1).strftime("%Y-%m")
    sched = _RecordingScheduler(lambda period: (_ for _ in ()).throw(AssertionError("must not dispatch")))
    status_code, body = refresh_wiring.handle_refresh_request(sched, period_raw=too_old_str)
    assert status_code == 400
    assert body["error"] == "period_outside_window"
    assert sched.calls == []


def test_ac3_period_inside_window_dispatches_with_that_exact_period():
    window = sweep_periods()
    target = window[0]  # the oldest in-window backfill month
    target_str = target.strftime("%Y-%m")
    sched = _RecordingScheduler(lambda period: DispatchOutcome(
        status="dispatched", period=period, future=_resolved_future(
            EnqueueOutcome(status="completed", run_result=RunResult(run_id=7, status="succeeded", stats={}))
        ),
    ))
    status_code, body = refresh_wiring.handle_refresh_request(sched, period_raw=target_str)
    assert status_code == 202
    assert body["status"] == "accepted"
    assert body["period"] == target_str
    assert body["run_id"] == 7
    assert sched.calls[0]["period"] == target


# ---------------------------------------------------------------------------
# AC2 -- exactly one of accepted/skipped_concurrent/rate_limited; the
# bounded peek that detects a fast skipped_concurrent outcome without
# awaiting run completion.
# ---------------------------------------------------------------------------


def test_ac2_rate_limited_outcome_surfaces_as_202_rate_limited_never_dispatched_further():
    sched = _RecordingScheduler(lambda period: DispatchOutcome(status="rate_limited"))
    status_code, body = refresh_wiring.handle_refresh_request(sched, period_raw=None)
    assert status_code == 202
    assert body["status"] == "rate_limited"
    assert body["run_id"] is None


def test_ac2_peek_detects_skipped_concurrent_when_future_resolves_within_the_window():
    sched = _RecordingScheduler(lambda period: DispatchOutcome(
        status="dispatched", period=period or current_period(),
        future=_resolved_future(EnqueueOutcome(status="skipped_concurrent")),
    ))
    status_code, body = refresh_wiring.handle_refresh_request(sched, period_raw=None)
    assert status_code == 202
    assert body["status"] == "skipped_concurrent"


def test_ac2_peek_times_out_and_reports_accepted_without_blocking_for_a_slow_future():
    """Mirrors C8's own AC5 test pattern (test_scheduler.py
    ::test_c8_ac5_dispatch_refresh_returns_before_completion...): a future
    that will not resolve for a long time must not make this endpoint's own
    logic block anywhere near that long."""
    never_resolves: Future = Future()  # deliberately never .set_result()'d
    sched = _RecordingScheduler(lambda period: DispatchOutcome(
        status="dispatched", period=period or current_period(), future=never_resolves,
    ))
    started = time.monotonic()
    body = refresh_wiring.dispatch_and_summarize(sched, period=None, peek_seconds=0.2)
    elapsed = time.monotonic() - started
    assert body["status"] == "accepted"
    assert body["run_id"] is None
    assert elapsed < 2.0, f"peek must be bounded, took {elapsed}s"


def test_ac2_fast_finishing_run_surfaces_its_real_run_id_still_as_accepted():
    sched = _RecordingScheduler(lambda period: DispatchOutcome(
        status="dispatched", period=period or current_period(), future=_resolved_future(
            EnqueueOutcome(status="completed", run_result=RunResult(run_id=42, status="succeeded", stats={}))
        ),
    ))
    body = refresh_wiring.dispatch_and_summarize(sched, period=None)
    assert body["status"] == "accepted"
    assert body["run_id"] == 42


# ---------------------------------------------------------------------------
# AC4 -- real FixedWindowRateLimiter wiring, no database required.
# ---------------------------------------------------------------------------


def test_ac4_real_fixed_window_rate_limiter_refuses_after_max_calls():
    limiter = FixedWindowRateLimiter(max_calls=2, window_seconds=60.0)
    sched = _RealRateLimiterFakeScheduler(limiter)
    outcomes = [
        refresh_wiring.handle_refresh_request(sched, period_raw=None)[1]["status"] for _ in range(3)
    ]
    assert outcomes == ["accepted", "accepted", "rate_limited"]
    assert len(sched.dispatched_periods) == 2


def test_ac4_build_production_scheduler_wires_a_real_fixed_window_rate_limiter():
    sched = refresh_wiring.build_production_scheduler()
    try:
        assert isinstance(sched._dispatch_rate_limiter, FixedWindowRateLimiter)
        assert sched._dispatch_rate_limiter._max_calls == refresh_wiring.REFRESH_RATE_LIMIT_MAX_CALLS
        assert sched._dispatch_rate_limiter._window_seconds == refresh_wiring.REFRESH_RATE_LIMIT_WINDOW_SECONDS
    finally:
        sched.shutdown(wait=True)


def test_default_scheduler_is_a_memoized_singleton_not_rebuilt_per_call():
    first = refresh_wiring.default_scheduler()
    second = refresh_wiring.default_scheduler()
    assert first is second


# ---------------------------------------------------------------------------
# AC1/AC2/AC5 -- the real HTTP route, with a fake scheduler injected (no DB).
# ---------------------------------------------------------------------------


def test_ac1_route_is_reachable_with_zero_credentials_no_role_check():
    sched = _RecordingScheduler(lambda period: DispatchOutcome(
        status="dispatched", period=period or current_period(), future=_resolved_future(
            EnqueueOutcome(status="completed", run_result=RunResult(run_id=1, status="succeeded", stats={}))
        ),
    ))
    client = TestClient(create_app(scheduler=sched))
    resp = client.post("/api/refresh")
    assert resp.status_code == 202
    assert resp.status_code not in (401, 403)
    body = resp.json()
    assert body["status"] == "accepted"
    assert "period" in body


def test_ac1_route_accepts_period_via_query_param():
    target = sweep_periods()[0]
    sched = _RecordingScheduler(lambda period: DispatchOutcome(
        status="dispatched", period=period, future=_resolved_future(
            EnqueueOutcome(status="completed", run_result=RunResult(run_id=1, status="succeeded", stats={}))
        ),
    ))
    client = TestClient(create_app(scheduler=sched))
    resp = client.post(f"/api/refresh?period={target.strftime('%Y-%m')}")
    assert resp.status_code == 202
    assert resp.json()["period"] == target.strftime("%Y-%m")
    assert sched.calls[0]["period"] == target


def test_ac1_route_accepts_period_via_json_body():
    target = sweep_periods()[0]
    sched = _RecordingScheduler(lambda period: DispatchOutcome(
        status="dispatched", period=period, future=_resolved_future(
            EnqueueOutcome(status="completed", run_result=RunResult(run_id=1, status="succeeded", stats={}))
        ),
    ))
    client = TestClient(create_app(scheduler=sched))
    resp = client.post("/api/refresh", json={"period": target.strftime("%Y-%m")})
    assert resp.status_code == 202
    assert resp.json()["period"] == target.strftime("%Y-%m")
    assert sched.calls[0]["period"] == target


def test_ac1_route_with_empty_body_still_works():
    sched = _RecordingScheduler(lambda period: DispatchOutcome(
        status="dispatched", period=period or current_period(), future=_resolved_future(
            EnqueueOutcome(status="completed", run_result=RunResult(run_id=1, status="succeeded", stats={}))
        ),
    ))
    client = TestClient(create_app(scheduler=sched))
    resp = client.post("/api/refresh", content=b"")
    assert resp.status_code == 202


def test_ac1_route_with_malformed_json_body_falls_back_to_current_month_not_a_500():
    sched = _RecordingScheduler(lambda period: DispatchOutcome(
        status="dispatched", period=period or current_period(), future=_resolved_future(
            EnqueueOutcome(status="completed", run_result=RunResult(run_id=1, status="succeeded", stats={}))
        ),
    ))
    client = TestClient(create_app(scheduler=sched))
    resp = client.post(
        "/api/refresh", content=b"{not valid json", headers={"Content-Type": "application/json"}
    )
    assert resp.status_code == 202
    assert sched.calls[0]["period"] is None


def test_ac3_route_returns_400_for_a_period_older_than_the_window():
    too_old = sweep_periods()[0] - timedelta(days=32)
    sched = _RecordingScheduler(lambda period: (_ for _ in ()).throw(AssertionError("must not dispatch")))
    client = TestClient(create_app(scheduler=sched))
    resp = client.post(f"/api/refresh?period={too_old.replace(day=1).strftime('%Y-%m')}")
    assert resp.status_code == 400
    assert resp.json()["error"] == "period_outside_window"


def test_ac1_route_table_lists_post_api_refresh_and_no_other_write_route():
    sched = _RecordingScheduler(lambda period: DispatchOutcome(status="rate_limited"))
    table = route_table(create_app(scheduler=sched))
    write_routes = [r for r in table if {"POST", "PUT", "PATCH"} & set(r.methods)]
    assert [(r.path, r.methods) for r in write_routes] == [("/api/refresh", ("POST",))]


def test_ac5_run_now_control_present_with_no_synchronous_success_or_failure_text():
    sched = _RecordingScheduler(lambda period: DispatchOutcome(status="rate_limited"))
    client = TestClient(create_app(scheduler=sched))
    resp = client.get("/", headers={"Accept": "text/html"})
    assert resp.status_code == 200
    assert 'id="run-now-button"' in resp.text
    assert "/api/refresh" in resp.text
    # AC5: fire-and-forget -- no claim of success/failure baked into the
    # server-rendered page itself (the only text is the neutral "requested"
    # message, added client-side on click, never server-rendered here).
    lowered = resp.text.lower()
    assert "refresh succeeded" not in lowered
    assert "refresh failed" not in lowered
    assert "recompute succeeded" not in lowered


def test_ac5_no_month_picker_affordance_is_offered():
    """This ticket's own deliberate scope call (see completion report): no
    "recompute a specific month" UI affordance is offered at all, which
    trivially satisfies AC5's "if offered, must be window-bounded" clause.
    Pinned here so a future addition is a conscious, reviewed change."""
    sched = _RecordingScheduler(lambda period: DispatchOutcome(status="rate_limited"))
    client = TestClient(create_app(scheduler=sched))
    resp = client.get("/", headers={"Accept": "text/html"})
    assert "<select" not in resp.text


# ---------------------------------------------------------------------------
# Live-DB tests: a REAL RecomputeScheduler (real advisory lock, real job_run
# writes) with a fake/no-op produce_records -- never touches Sonic/Fathom/
# Notion. Skipped unless APP_DATABASE_URL is set/reachable.
# ---------------------------------------------------------------------------


@pytest.mark.skipif(not DB_AVAILABLE, reason="APP_DATABASE_URL not set/reachable")
class RefreshEndpointLiveTests(unittest.TestCase):
    def setUp(self):
        from app.db.connection import get_connection
        from app.db.migrate import run_migrations

        run_migrations(dsn=DSN)
        self._conn_factory = lambda: get_connection(DSN)
        self._created_run_ids: list = []
        # Best-effort: this key is GLOBAL and shared with any concurrently
        # running agent's own scheduler tests (documented shared-DB hazard,
        # F8) -- never force-unlock it (would break a genuinely concurrent
        # holder's guarantee); only ever acquire/release our own.

    def tearDown(self):
        if not self._created_run_ids:
            return
        conn = self._conn_factory()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "DELETE FROM job_run WHERE id = ANY(%s)", (self._created_run_ids,)
                )
            conn.commit()
        finally:
            conn.close()

    def _job_run_row(self, run_id):
        conn = self._conn_factory()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT trigger, triggered_by, period, status FROM job_run WHERE id = %s", (run_id,)
                )
                return cur.fetchone()
        finally:
            conn.close()

    def _scheduler(self, produce_records):
        return RecomputeScheduler(
            produce_records_factory=lambda: produce_records,
            conn_factory=self._conn_factory,
        )

    # --- AC1/AC3c: no period -> current month, real dispatch, real job_run row.

    def test_live_ac1_ac3c_no_period_dispatches_current_month_and_writes_a_job_run_row(self):
        sched = self._scheduler(lambda period, run_id: [])
        try:
            body = refresh_wiring.dispatch_and_summarize(
                sched, period=None, triggered_by=TRIGGERED_BY, peek_seconds=5.0,
            )
        finally:
            sched.shutdown(wait=True)

        self.assertEqual(body["status"], "accepted")
        self.assertEqual(body["period"], current_period().strftime("%Y-%m"))
        self.assertIsNotNone(body["run_id"], "a fast fake run should resolve within the 5s peek")
        self._created_run_ids.append(body["run_id"])

        row = self._job_run_row(body["run_id"])
        self.assertEqual(row, ("manual", TRIGGERED_BY, current_period(), "succeeded"))

    # --- AC3a/AC3b: inside-window period dispatches for that exact period;
    # older-than-window is a 400 that writes nothing at all.

    def test_live_ac3a_period_inside_window_dispatches_and_writes_facts_for_that_period(self):
        target = sweep_periods()[0]
        from app.persistence.records import CostFactRecord

        w3_test_org_id = 999_999_901  # sentinel, extremely unlikely to collide with a real org

        def _produce(period, run_id):
            self.assertEqual(period, target)
            return [
                CostFactRecord(
                    org_id=w3_test_org_id, cost_type="infra_storage", vendor_slice=None,
                    period=period, state="blocked",
                    amount_usd=None, blocked_reason="w3 refresh-endpoint test fixture",
                )
            ]

        sched = self._scheduler(_produce)
        try:
            body = refresh_wiring.dispatch_and_summarize(
                sched, period=target, triggered_by=TRIGGERED_BY, peek_seconds=5.0,
            )
        finally:
            sched.shutdown(wait=True)

        self.assertEqual(body["status"], "accepted")
        self.assertEqual(body["period"], target.strftime("%Y-%m"))
        self.assertIsNotNone(body["run_id"])
        self._created_run_ids.append(body["run_id"])
        row = self._job_run_row(body["run_id"])
        self.assertEqual(row, ("manual", TRIGGERED_BY, target, "succeeded"))

        conn = self._conn_factory()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT org_id, state, period FROM cost_fact WHERE run_id = %s", (body["run_id"],)
                )
                rows = cur.fetchall()
        finally:
            conn.close()
        self.assertEqual(rows, [(w3_test_org_id, "blocked", target)])
        # Clean up the cost_fact row this test wrote (scoped to this exact
        # run_id, never a table-wide DELETE).
        conn = self._conn_factory()
        try:
            with conn.cursor() as cur:
                cur.execute("DELETE FROM cost_fact WHERE run_id = %s", (body["run_id"],))
            conn.commit()
        finally:
            conn.close()

    def test_live_ac3b_period_older_than_window_returns_400_and_writes_nothing(self):
        too_old = sweep_periods()[0] - timedelta(days=32)
        too_old = too_old.replace(day=1)
        sched = self._scheduler(lambda period, run_id: (_ for _ in ()).throw(
            AssertionError("must not dispatch for an out-of-window period")
        ))
        try:
            status_code, body = refresh_wiring.handle_refresh_request(
                sched, period_raw=too_old.strftime("%Y-%m"), triggered_by=TRIGGERED_BY,
            )
        finally:
            sched.shutdown(wait=True)
        self.assertEqual(status_code, 400)
        self.assertEqual(body["error"], "period_outside_window")

        conn = self._conn_factory()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT count(*) FROM job_run WHERE triggered_by = %s AND period = %s",
                    (TRIGGERED_BY, too_old),
                )
                (count,) = cur.fetchone()
        finally:
            conn.close()
        self.assertEqual(count, 0, "an out-of-window refresh must never write a job_run row")

    # --- AC2: the endpoint returns promptly even for a run whose duration
    # exceeds any HTTP-client/proxy timeout (mirrors C8's own AC5 test).

    def test_live_ac2_endpoint_returns_promptly_for_a_slow_dispatched_job(self):
        release = threading.Event()
        started = threading.Event()

        def _slow_produce(period, run_id):
            started.set()
            release.wait(timeout=15)
            return []

        sched = self._scheduler(_slow_produce)
        try:
            t0 = time.monotonic()
            body = refresh_wiring.dispatch_and_summarize(
                sched, period=None, triggered_by=TRIGGERED_BY, peek_seconds=0.3,
            )
            elapsed = time.monotonic() - t0
            self.assertLess(elapsed, 5.0, f"endpoint must return promptly, took {elapsed}s")
            self.assertEqual(body["status"], "accepted")
            self.assertIsNone(body["run_id"], "still running -- run_id not knowable synchronously")
            self.assertTrue(started.wait(timeout=15), "background run never started")
        finally:
            release.set()
            sched.shutdown(wait=True)

        conn = self._conn_factory()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT id FROM job_run WHERE triggered_by = %s ORDER BY id DESC LIMIT 1",
                    (TRIGGERED_BY,),
                )
                row = cur.fetchone()
        finally:
            conn.close()
        if row:
            self._created_run_ids.append(row[0])

    def test_live_ac2_real_http_route_returns_promptly_for_a_slow_dispatched_job(self):
        """Same scenario as the test directly above, but through the ACTUAL
        FastAPI route (TestClient -> POST /api/refresh) with a REAL
        RecomputeScheduler injected via create_app(scheduler=...) -- not
        just the underlying dispatch_and_summarize function -- and using
        this module's real default SKIPPED_CONCURRENT_PEEK_SECONDS (no
        peek_seconds override), the exact plumbing app/web/main.py's route
        actually uses in production."""
        release = threading.Event()
        started = threading.Event()

        def _slow_produce(period, run_id):
            started.set()
            release.wait(timeout=15)
            return []

        sched = self._scheduler(_slow_produce)
        client = TestClient(create_app(scheduler=sched))
        try:
            t0 = time.monotonic()
            resp = client.post("/api/refresh")
            elapsed = time.monotonic() - t0
            self.assertLess(elapsed, 5.0, f"HTTP route must return promptly, took {elapsed}s")
            self.assertEqual(resp.status_code, 202)
            body = resp.json()
            self.assertEqual(body["status"], "accepted")
            self.assertTrue(started.wait(timeout=15), "background run never started")
        finally:
            release.set()
            sched.shutdown(wait=True)

        conn = self._conn_factory()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT id FROM job_run WHERE triggered_by = %s ORDER BY id DESC LIMIT 1",
                    (refresh_wiring.WEB_TRIGGERED_BY,),
                )
                row = cur.fetchone()
        finally:
            conn.close()
        if row:
            self._created_run_ids.append(row[0])

    # --- AC2: a refresh arriving while a run already holds the lock returns
    # skipped_concurrent (mirrors C13 AC2's "mid-sweep refresh" scenario at
    # this ticket's own layer, using a single held run as the lock holder).

    def test_live_ac2_refresh_while_lock_is_held_returns_skipped_concurrent(self):
        first_started = threading.Event()
        release = threading.Event()

        def _slow_produce(period, run_id):
            first_started.set()
            release.wait(timeout=15)
            return []

        holder_sched = self._scheduler(_slow_produce)
        second_sched = self._scheduler(lambda period, run_id: [])
        try:
            first = holder_sched.dispatch_refresh(triggered_by=f"{TRIGGERED_BY}-holder", period=current_period())
            self.assertTrue(first_started.wait(timeout=15), "holder run never started")

            body = refresh_wiring.dispatch_and_summarize(
                second_sched, period=current_period(), triggered_by=f"{TRIGGERED_BY}-second",
                peek_seconds=5.0,
            )
            self.assertEqual(body["status"], "skipped_concurrent")
        finally:
            release.set()
            first_result = first.future.result(timeout=15)
            holder_sched.shutdown(wait=True)
            second_sched.shutdown(wait=True)

        self.assertEqual(first_result.status, "completed")
        conn = self._conn_factory()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT id FROM job_run WHERE triggered_by = %s", (f"{TRIGGERED_BY}-holder",)
                )
                rows = cur.fetchall()
        finally:
            conn.close()
        self._created_run_ids.extend(r[0] for r in rows)
        self.assertEqual(len(rows), 1, "the holder's own run must have written exactly one job_run row")
