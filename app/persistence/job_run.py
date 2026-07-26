"""job_run recording (T15 AC3, R12) + the run_job wrapper that ties a run's
cost_fact upsert to its job_run lifecycle.

Each run writes exactly one job_run row, transitioning
running -> succeeded | failed, with trigger/triggered_by/period set at
creation and timestamps + stats set at completion.

Transaction design: the "running" row is committed immediately and
independently of the compute/upsert work, so a job_run row exists and is
queryable (R12: "status and last-completion time of the overall job") for
the whole duration of a run, including if the run later fails outright
(e.g. a DB error, or the record-producer raising before it can produce a
valid batch -- not to be confused with T13's *per-cell* isolation, which
turns individual source failures into ordinary Blocked records inside the
batch rather than raising). The cost_fact upserts for that run happen in
their own transaction; if it raises, that transaction is rolled back (no
partial/half-written batch for the period) and the job_run row is then
independently updated to 'failed' with the error captured in `stats`.
BC7 UPDATE (specs/003-daily-granularity-and-llm-vendor-split/tasks.md;
plan.md C9; ADR-0031 SS2/SS5) -- `grain` threaded through + per-grain reaper
--------------------------------------------------------------------------
BF2's migration 0012 already added `job_run.grain TEXT NOT NULL DEFAULT
'month' CHECK (grain IN ('day','month'))` plus the grain-conditional
month-start CHECK -- but nothing in this module actually wrote or read that
column until now. `start_job_run`/`run_job` gain an optional `grain: str =
"month"` parameter (default matches the DB column's own default, so every
pre-BC7 caller -- which never passed `grain=` -- is unaffected): a day-run
(`worker.scheduler.run_daily_sweep`/the dual-cadence tick's daily half)
passes `grain="day"`; the `vendor_saas` monthly sweep keeps `grain="month"`,
unchanged. A light Python-side check (`grain='month'` requires a
month-start `period`) mirrors the DB's own CHECK, failing loudly in Python
before the INSERT rather than relying on the DB to reject it (same
"fail in Python before the DB" discipline `records.py::CostFactRecord
.__post_init__` already established for `cost_fact`).

`reap_stale_running_runs` now sizes `MAX_RUN_AGE` PER ROW'S OWN `grain`
(ADR-0031 SS5): `grain='day'` rows use `worker.config.
get_day_grain_job_run_max_age_hours()` (default 1h); `grain='month'` rows
keep `get_job_run_max_age_hours()` (default 5h, UNCHANGED). An explicit
`max_age=` override (every pre-BC7 caller/test that passes one) is applied
UNIFORMLY to every row regardless of its own grain -- deliberately
preserving the pre-BC7 "one override overrides everything" behavior those
existing tests rely on; `day_max_age=`/`month_max_age=` let a caller
override each bound independently while leaving the other at its own
per-grain default, for tests that need to reap one grain but not the
other.
"""
from __future__ import annotations

import json
import logging
import traceback
from datetime import date, timedelta
from typing import Callable, List, Optional, Sequence

from app.persistence.cost_fact import upsert_cost_facts
from app.persistence.records import CostFactRecord
from worker.config import get_day_grain_job_run_max_age_hours, get_job_run_max_age_hours

VALID_TRIGGERS = ("scheduled", "manual")

# ADR-0031 SS2 (BF2's migration 0012): the two `job_run.grain` values --
# 'day' for the four daily categories, 'month' for the permanently
# month-grain vendor_saas sweep. Mirrors `VALID_TRIGGERS`'s own
# validate-in-Python-before-the-INSERT discipline.
VALID_GRAINS = ("day", "month")

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# C10 (ADR-0018 SS4 / ADR-0023 SS4): zombie-`running` reaper.
# ---------------------------------------------------------------------------

# ADR-0018 SS4: the reaper's explicit terminal reason, distinct from an
# ordinary in-run exception's `error` stats key (C7/`run_job`'s own
# `except Exception` path) -- this row was never observed to fail by any
# process that was still alive to record it; it was inferred stale from
# `started_at` age alone. `app/web/costs_api.py`'s own read-time reap
# duplicates this exact string (see that module's comment) -- keep them in
# sync if this ever changes.
REAP_REASON = "presumed-crashed"

# ---------------------------------------------------------------------------
# C11 (ADR-0019 SS1/SS2/SS4): finish_job_run compare-and-set outcomes.
# ---------------------------------------------------------------------------

# RunResult.status for a run whose real work (cost_fact upserts) completed,
# but whose OWN job_run terminal write lost the compare-and-set race in
# `finish_job_run` because another terminal writer (in v1, only C10's
# reaper) already moved the row off `status='running'` first. Distinct from
# `"succeeded"` and `"failed"` on purpose (ADR-0019 SS2: "a zero-row
# terminal update is surfaced as a distinct, non-succeeded outcome ... never
# a silent success") -- a caller checking `== "succeeded"` must NOT treat
# this as a normal completion.
LOST_RACE_STATUS = "lost_race"


def get_max_run_age() -> timedelta:
    """Resolve the MONTH-grain MAX_RUN_AGE (C10 AC1) as a `timedelta`,
    delegating the actual env/`.env`-configurable hours value to
    `worker.config.get_job_run_max_age_hours` -- the one place both this
    worker-side reaper and `app/web/costs_api.py`'s web-side read-time reap
    agree on the same staleness bound without either importing the other's
    layer (see that function's own docstring for why it lives in
    `worker.config`). UNCHANGED by BC7 -- this remains the `grain='month'`
    bound (5h default); see `get_day_grain_max_run_age` for the new
    `grain='day'` sibling (ADR-0031 SS5).
    """
    return timedelta(hours=get_job_run_max_age_hours())


def get_day_grain_max_run_age() -> timedelta:
    """BC7 (ADR-0031 SS5): the DAY-grain analogue of `get_max_run_age` --
    delegates to `worker.config.get_day_grain_job_run_max_age_hours` (1h
    default). A day-grain run's worst-case duration (a handful of vendor/
    Langfuse calls, or one single-day Azure scan, plan RK-D1) is far
    shorter than a `vendor_saas` monthly run's Notion crawl, so `grain=
    'day'` rows are reaped on a much tighter bound than `grain='month'`
    rows -- see `reap_stale_running_runs` below, which applies this
    PER ROW'S OWN grain, not as a blanket replacement for `get_max_run_age`.
    """
    return timedelta(hours=get_day_grain_job_run_max_age_hours())


def reap_stale_running_runs(
    conn,
    *,
    max_age: Optional[timedelta] = None,
    day_max_age: Optional[timedelta] = None,
    month_max_age: Optional[timedelta] = None,
) -> List[int]:
    """C10 AC1/AC2/AC3: reconcile every `job_run` row still `status='running'`
    whose `started_at` is older than ITS OWN GRAIN'S max age to
    `status='failed'`, with an explicit `REAP_REASON` ("presumed-crashed")
    recorded in `stats`.

    BC7 (ADR-0031 SS5): a `grain='day'` row's own bound is
    `get_day_grain_max_run_age()` (1h default); a `grain='month'` row's own
    bound is `get_max_run_age()` (5h default, UNCHANGED) -- both resolved
    fresh on every call (not cached), same discipline as every other
    env-backed getter in this codebase. `max_age`, if supplied, OVERRIDES
    BOTH bounds UNIFORMLY regardless of a row's own grain -- this is the
    pre-BC7 contract every existing caller/test already relies on (an
    explicit override is a deliberate "reap everything past this exact age,
    regardless of grain" instruction -- e.g. a test forcing a negative age
    to reap one specific run's own still-in-flight row right now).
    `day_max_age=`/`month_max_age=` let a caller override EACH grain's
    bound independently while leaving the other at its own per-grain
    default (used by this ticket's own day-vs-month reaper tests, so a test
    can tighten just the day bound, or just the month bound, without
    affecting the other).

    Why this exists (AC1's context): `run_job`'s own `except Exception`
    (above) only fires for a failure the SAME process observes -- a hard
    process death (OOM-kill, host reboot, `kill -9`) mid-run raises no
    handler, so nothing ever calls `finish_job_run` for that row and it
    stays `status='running'` forever, even though the session advisory lock
    it held auto-released (worker/scheduler.py's `try_acquire_recompute_
    lock`/`release_recompute_lock`) the instant its connection died. This
    reconciles the orphaned row itself, independent of the lock.

    Call sites (AC2 -- "next run's startup sweep AND/OR job-status
    read-time staleness rule"): `worker.scheduler.enqueue_run` calls this at
    the START of every run (the "startup sweep" trigger point), and
    `app.web.costs_api.fetch_job_status_response` calls this before its own
    SELECT (the "read-time staleness rule" trigger point) -- BOTH, so a
    stale `running` row is reconciled by whichever happens first, and is
    NEVER reported "in progress" by the job-status read path regardless of
    whether another run has started since it went stale.

    AC3 (ADR-0019 SS3 compare-and-set): the write is ONE UPDATE scoped to
    `WHERE status='running' AND started_at < now() - max_age` -- the same
    guard tasks.md's own per-row template (`... WHERE id=%s AND
    status='running' AND started_at < now() - MAX_RUN_AGE`) describes,
    applied here to every currently-matching row in a single statement
    rather than looped one id at a time (equivalent CAS semantics: still a
    `status='running'`-gated write, still atomic, with no reap-then-write
    gap between rows since Postgres evaluates and applies the `UPDATE`'s
    `WHERE` per row within one statement/transaction). Two overlapping
    calls to this function (e.g. a concurrent `enqueue_run` startup call
    racing a concurrent `fetch_job_status_response` read call) cannot
    double-write the same row: whichever transaction's UPDATE commits first
    flips that row's `status` off `'running'`, so the second call's
    `WHERE status='running'` predicate no longer matches it. A run that
    finishes cleanly (`finish_job_run`) a moment before this runs is never
    reaped for the identical reason -- its row is no longer
    `status='running'` by the time this UPDATE executes.

    Returns the list of reaped `job_run.id`s (empty if none were stale).
    Never raises on an empty result -- a healthy system spends most of its
    life reaping zero rows; this is routine reconciliation, not an error
    condition.
    """
    resolved_day_max_age = (
        max_age if max_age is not None
        else (day_max_age if day_max_age is not None else get_day_grain_max_run_age())
    )
    resolved_month_max_age = (
        max_age if max_age is not None
        else (month_max_age if month_max_age is not None else get_max_run_age())
    )
    reap_stats = {
        "reap_reason": REAP_REASON,
        "error": (
            f"{REAP_REASON}: job_run.status was still 'running' after exceeding "
            f"MAX_RUN_AGE (day={resolved_day_max_age}, month={resolved_month_max_age})"
        ),
    }
    with conn.cursor() as cur:
        cur.execute(
            """
            UPDATE job_run
            SET status = 'failed',
                finished_at = now(),
                stats = COALESCE(stats, '{}'::jsonb) || %(stats)s::jsonb
            WHERE status = 'running'
              AND started_at < now() - (
                  CASE WHEN grain = 'day' THEN %(day_max_age)s ELSE %(month_max_age)s END
              )
            RETURNING id
            """,
            {
                "stats": json.dumps(reap_stats),
                "day_max_age": resolved_day_max_age,
                "month_max_age": resolved_month_max_age,
            },
        )
        reaped_ids = [row[0] for row in cur.fetchall()]
    conn.commit()
    if reaped_ids:
        logger.warning(
            "job_run.reaper.reaped ids=%s day_max_age=%s month_max_age=%s reason=%s",
            reaped_ids, resolved_day_max_age, resolved_month_max_age, REAP_REASON,
        )
    return reaped_ids


class PeriodMismatchError(AssertionError):
    """C14 AC3 (ADR-0022 §3): raised by `_assert_records_match_period` when a
    produced `CostFactRecord`'s `period` does not equal the run's own
    `job_run.period`. This is the same class of hard invariant as
    `app.compute.orchestrator._assert_full_coverage` -- a producer/wiring
    bug, never an expected per-cell outcome -- so it must never reach
    `cost_fact` persistence silently. Subclasses `AssertionError` so it is
    caught by `run_job`'s own broad `except Exception` (marking the run
    'failed' with the mismatch recorded in `job_run.stats`) exactly like any
    other run-level failure, rather than crashing uncaught.
    """


def _assert_records_match_period(records: Sequence[CostFactRecord], period: date) -> None:
    """C14 AC3 (ADR-0022 §3): every record `produce_records` returns must
    carry the SAME period as this run's `job_run.period` -- the single
    resolved target period (C14 AC1/AC2) that was threaded into
    `produce_records(period, run_id)` in the first place. A mismatch means a
    producer ignored/overrode the period it was given, which is exactly the
    silent-stale-cell failure mode ADR-0022 exists to make impossible; this
    raises BEFORE `upsert_cost_facts` runs, so no mismatched row is ever
    written to `cost_fact`.
    """
    mismatched = [
        (r.org_id, r.cost_type, r.vendor_slice, r.period) for r in records if r.period != period
    ]
    if mismatched:
        raise PeriodMismatchError(
            f"C14 AC3: {len(mismatched)} of {len(records)} produced record(s) do not match "
            f"this run's period {period!r}: {mismatched[:5]}"
            f"{'...' if len(mismatched) > 5 else ''}"
        )


def start_job_run(
    conn, *, trigger: str, triggered_by: Optional[str], period: date, grain: str = "month",
) -> int:
    """Insert a job_run row with status='running' and commit it immediately.

    BC7 (ADR-0031 SS2): `grain` defaults to `"month"` -- the DB column's own
    `DEFAULT 'month'` (BF2's migration 0012), so every pre-BC7 caller (which
    never passed `grain=`) is unaffected. A day-run passes `grain="day"`.
    Validated in Python, mirroring the DB's own grain-conditional CHECK
    (`job_run_period_grain_conditional`), so a wiring bug fails loudly here
    -- before the INSERT -- rather than surfacing only as a DB constraint
    violation one layer down.
    """
    if trigger not in VALID_TRIGGERS:
        raise ValueError(f"invalid trigger: {trigger!r}, must be one of {VALID_TRIGGERS}")
    if grain not in VALID_GRAINS:
        raise ValueError(f"invalid grain: {grain!r}, must be one of {VALID_GRAINS}")
    if grain == "month" and period != period.replace(day=1):
        raise ValueError(
            f"grain='month' requires a month-start period, got {period!r} "
            "(ADR-0031 SS2: vendor_saas stays permanently month-grain)"
        )
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO job_run (trigger, triggered_by, period, grain, status, started_at)
            VALUES (%(trigger)s, %(triggered_by)s, %(period)s, %(grain)s, 'running', now())
            RETURNING id
            """,
            {"trigger": trigger, "triggered_by": triggered_by, "period": period, "grain": grain},
        )
        (run_id,) = cur.fetchone()
    conn.commit()
    return run_id


def finish_job_run(conn, run_id: int, *, status: str, stats: dict) -> bool:
    """Transition a job_run row to a terminal status and commit.

    C7 AC4: MERGES `stats` into whatever is already on the row rather than
    replacing it wholesale. Before this fix, `stats = %(stats)s` clobbered
    any key written earlier in the same run (e.g. C2/RK6's data-quality note,
    written mid-run by `app.compute.llm_cost.persist_llm_data_quality_note`
    via `app.compute.orchestrator._persist_llm_unattributed_and_note`, which
    runs inside `run_job`'s `produce_records(period, run_id)` step, strictly BEFORE this
    function's own call at the end of `run_job`) -- silently losing it the
    instant a real orchestrated run reached this line. Uses the same
    `COALESCE(stats, '{}'::jsonb) || %(stats)s::jsonb` shallow-merge SQL
    pattern `persist_llm_data_quality_note` already established elsewhere in
    this codebase: keys present only in the existing row (e.g.
    `data_quality_notes`) survive; keys this call supplies (e.g. `total`/
    `inserted`/`updated`/`computed`/`blocked` from `upsert_cost_facts`, or
    `error`/`traceback` on a failed run) win on conflict, exactly like a
    normal terminal write. See tests/test_llm_cost.py::
    test_finish_job_run_merges_the_note_instead_of_clobbering_it_c7_ac4.

    C11 (ADR-0019 SS1/SS2): the `UPDATE` is a compare-and-set guarded
    `WHERE id=%(run_id)s AND status='running'`. If C10's reaper (or any
    other process) already moved this row off `status='running'` -- e.g.
    reconciled it to `failed`/`presumed-crashed` because it exceeded
    `MAX_RUN_AGE` while this run was still alive on the worker -- this
    `UPDATE` matches zero rows: it is a no-op that CANNOT resurrect or
    flap a row that already has a terminal status. `cursor.rowcount` is
    the affected-row-count read this call acts on (ADR-0019 SS1/SS4 "no
    schema change; guards are WHERE predicates + affected-row-count reads
    on existing columns").

    Returns `True` if the CAS applied (this call was the first terminal
    writer for this run_id) or `False` if it was a lost-race no-op (some
    other terminal writer -- in v1, only C10's reaper -- already won).
    Callers MUST act on this return value rather than assume success
    (ADR-0019 SS2): `run_job` below is the one real caller and surfaces a
    `False` return as a distinct, non-`succeeded` `RunResult.status`
    rather than silently reporting `"succeeded"` for a write that never
    landed. A `False` return is logged here unconditionally so the lost
    race is visible even if a future caller forgets to check it.
    """
    if status not in ("succeeded", "failed"):
        raise ValueError(f"invalid terminal status: {status!r}")
    with conn.cursor() as cur:
        cur.execute(
            """
            UPDATE job_run
            SET status = %(status)s, finished_at = now(),
                stats = COALESCE(stats, '{}'::jsonb) || %(stats)s::jsonb
            WHERE id = %(run_id)s AND status = 'running'
            """,
            {"status": status, "stats": json.dumps(stats), "run_id": run_id},
        )
        applied = cur.rowcount > 0
    conn.commit()
    if not applied:
        logger.warning(
            "job_run.finish_job_run.lost_race run_id=%s attempted_status=%s -- row was "
            "already moved off status='running' by another terminal writer (e.g. C10's "
            "reaper) before this UPDATE ran; ADR-0019 SS4 first-terminal-writer-wins means "
            "the existing terminal status/stats stand and this call's %s/stats were "
            "discarded, not applied",
            run_id, status, status,
        )
    return applied


def run_job(
    conn,
    *,
    trigger: str,
    triggered_by: Optional[str],
    period: date,
    produce_records: Callable[[date, int], Sequence[CostFactRecord]],
    grain: str = "month",
) -> "RunResult":
    """Run one full persistence cycle: start job_run, upsert
    produce_records(period, run_id)'s output, finish job_run
    succeeded|failed. Returns the run id and stats.

    BC7 (ADR-0031 SS2/SS3): `grain` (default `"month"`, matching the DB
    column's own default and every pre-BC7 caller's implicit behavior) is
    threaded straight through to `start_job_run` -- see that function's own
    docstring. `worker.scheduler.run_daily_sweep`/the dual-cadence tick's
    daily half call this with `grain="day"`; the `vendor_saas` monthly
    sweep (`run_sweep`) keeps `grain="month"`, unchanged.

    C14/ADR-0022 (fixes RK-PERIOD-DECOUPLED): `produce_records` is invoked
    as `produce_records(period, run_id)`, called ONLY here, strictly AFTER
    `start_job_run` above has both (a) committed `job_run.period` to this
    exact `period` value and (b) generated the real `run_id` -- never before.
    This is the single source of truth this run's period and run_id: the
    same `period` value that set `job_run.period` is the one every producer
    call receives, and `run_id` is never a caller-guessed/placeholder value
    (previously always `None` on every real call path, since no caller could
    construct `produce_records` before `start_job_run` had run -- see this
    ticket's completion report). `_assert_records_match_period` then verifies
    every returned record actually honored the `period` it was given before
    any `cost_fact` write happens (AC3): a producer that ignores/overrides
    its `period` argument fails loudly here rather than silently writing a
    stale/mismatched cell.

    `produce_records` stands in for a completed T13 orchestrator run in
    production; here it is whatever callable (real or test double) the
    caller supplies -- T15 does not implement or assume any particular
    compute/orchestration logic.

    C11 (ADR-0019 SS2): `finish_job_run`'s own terminal write is now a
    compare-and-set that can be a no-op if C10's reaper already reconciled
    this `run_id` to `failed` (presumed-crashed) while this call was still
    executing. Both branches below act on `finish_job_run`'s return value
    instead of assuming the write applied. The success branch is the one
    ADR-0019 SS2 calls out explicitly: a lost race there returns
    `RunResult(status=LOST_RACE_STATUS, ...)`, NEVER `status="succeeded"`
    for a write that was actually discarded -- the reaper's `failed`/
    `presumed-crashed` status is left standing on the row (first terminal
    writer wins, ADR-0019 SS4). The failure branch re-raises the ORIGINAL
    exception regardless of whether its own `finish_job_run(status="failed")`
    call also lost the race (that path already yields a non-`succeeded`
    outcome one layer up via the raise, so no new RunResult status is
    needed there) -- a lost race on the failure branch is still logged (by
    `finish_job_run` itself) for observability, never silently swallowed.
    """
    run_id = start_job_run(
        conn, trigger=trigger, triggered_by=triggered_by, period=period, grain=grain,
    )
    try:
        records = produce_records(period, run_id)
        _assert_records_match_period(records, period)
        stats = upsert_cost_facts(conn, run_id, records)
        conn.commit()
    except Exception as exc:  # noqa: BLE001 - run-level failure, must still record job_run
        conn.rollback()
        error_stats = {"error": f"{type(exc).__name__}: {exc}", "traceback": traceback.format_exc()}
        finish_job_run(conn, run_id, status="failed", stats=error_stats)
        raise
    else:
        applied = finish_job_run(conn, run_id, status="succeeded", stats=stats)
        if not applied:
            logger.warning(
                "job_run.run_job.lost_race_on_success run_id=%s period=%s trigger=%s -- this "
                "run's cost_fact writes committed, but its job_run terminal write was "
                "superseded by an earlier terminal writer (C10's reaper); reporting "
                "RunResult.status=%s, never 'succeeded', per ADR-0019 SS2/SS4",
                run_id, period, trigger, LOST_RACE_STATUS,
            )
            return RunResult(run_id=run_id, status=LOST_RACE_STATUS, stats=stats)
        return RunResult(run_id=run_id, status="succeeded", stats=stats)


class RunResult:
    def __init__(self, run_id: int, status: str, stats: dict) -> None:
        self.run_id = run_id
        self.status = status
        self.stats = stats

    def __repr__(self) -> str:  # pragma: no cover - debug convenience only
        return f"RunResult(run_id={self.run_id}, status={self.status!r}, stats={self.stats})"
