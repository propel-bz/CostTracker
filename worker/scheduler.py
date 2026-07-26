"""T16 -- Scheduler: 6-hour cadence + on-demand enqueue + concurrency guard.

Traces: R1, R13 (spec.md); Component C1, Non-Approach "no pg_cron", OQ-R3-1
(design.md). Depends on T15 (app.persistence.job_run.run_job) for the
persistence half of a run, and optionally on T13's orchestrator
(app.compute.orchestrator.run_orchestrator) as a `produce_records` callable.

Scope note, read before relying on this module in production
--------------------------------------------------------------------------
This module owns exactly what plan.md's C1 assigns it: cadence (AC1),
staying off Sonic-prod's `cron`/`pg_cron` (AC2), one shared enqueue path for
both the scheduled job and an on-demand caller such as T20 (AC3), and a
defined (not racy) behaviour when two triggers overlap (AC4). It does NOT
assemble a full production run: which orgs are in scope (T8, tasks.md
"not started"), the real Sonic/Langfuse/Fathom/Notion connections (T7), and
the allocation math itself (T13, `app.compute.orchestrator`) are all
injected as a `produce_records` callable -- exactly the same seam
`app.persistence.job_run.run_job` and `app.compute.orchestrator.run_orchestrator`
already establish and document ("produce_records stands in for a completed
T13 orchestrator run in production"; "This is what a future scheduler/CLI
entry point (T16/T20) calls"). `default_produce_records_factory` below wires
`run_orchestrator` in for callers who already have those dependencies handy
(e.g. an ops entry point / future T8 caller); it is a convenience, not a
claim that T16 assembles Sonic credentials or org-scope resolution itself.

AC4 / OQ-R3-1 status
--------------------------------------------------------------------------
design.md marks OQ-R3-1 "Not specified" and it is NOT inside T3's four
decided open questions (T3 only covers OQ-R7-2, OQ-R2-1/R8-1, OQ-R11-1/2,
OQ-R18-1) -- confirmed by grep against design.md's own "T3 -- Decision
Record" section. No ticket currently owns ratifying prevent/queue/last-
write-wins as a *product* decision. Rather than leave AC4 as an literal
undefined race (which the AC explicitly forbids) or silently invent a
product ruling I have no authority to make (same posture tasks.md already
establishes for T1/T2/T3's gates), this module implements a concrete,
conservative technical default -- **prevent**: a Postgres session-level
advisory lock (`pg_try_advisory_lock`), scoped to the app-owned datastore
(never Sonic prod, so AC2 still holds), held for the duration of a run. A
second trigger arriving while a run is in progress does not queue and does
not race; it returns immediately with a distinct, well-defined
`EnqueueOutcome(status="skipped_concurrent")` rather than starting a second
concurrent write. This is proposed as the OQ-R3-1 answer (see
specs/001-sonic-cost-dashboard/design.md's OQ-R3-1 entry, updated alongside
this ticket) using the same "drafted, pending product-owner sign-off"
posture as T3's four decision blocks -- it is a real, working, tested
guard, not a placeholder, but it is not yet a ratified product decision.

C8 additions (ADR-0017/0018 out-of-band dispatch; ADR-0022 period threading)
--------------------------------------------------------------------------
C8 owns cadence + dispatch + the single-run single-flight primitive; it
explicitly does NOT own the *sweep* (the set of periods a scheduled tick
recomputes -- C13's job) and does NOT own the HTTP route itself (W3's job).
What C8 adds on top of the pre-existing `enqueue_run`/`RecomputeScheduler`
(already correct per C14/ADR-0022 -- `period` and `run_id` both thread
through to `produce_records(period, run_id)` and to `job_run`/`cost_fact`
identically):

  - `try_acquire_recompute_lock` / `release_recompute_lock` (AC3): the two
    advisory-lock primitives, made public/top-level (were previously
    private helpers nested only in `enqueue_run`'s own call graph) so a
    FUTURE C13 sweep can hoist ONE lock-hold across many `run_job(period=X)`
    calls without re-entering `enqueue_run`'s own per-call acquire/release.
    `run_job` itself (imported above from `app.persistence.job_run`) was
    already lock-free and period-parameterized post-C14 -- it needed no
    change to be usable this way; only the lock primitives needed exposing.
  - `RecomputeScheduler.dispatch_refresh` (AC5): the OUT-OF-BAND dispatch
    seam a future W3 `POST /api/refresh` handler calls -- submits
    `enqueue_run` to a dedicated background executor and returns
    immediately, never inline on a caller/request thread, never via a
    `queued` DB state (AC6). `trigger_now` (pre-existing, synchronous) is
    UNCHANGED and remains correct for scheduler/CLI callers that may block
    (AC7) -- `dispatch_refresh` is a new, additive seam, not a
    reimplementation of `trigger_now`.
  - `worker.rate_limit` (AC4): a pluggable `RateLimiter` protocol
    `dispatch_refresh` consults before submitting -- defaults to
    `NoRateLimiter` (no caller today is unauthenticated; W3 does not exist
    yet) so this is a clean extension point, not a fully wired HTTP-layer
    limit.
  - No Sonic-prod `cron`/`pg_cron` write (AC2): unchanged from the original
    AC2 guarantee below -- re-verified for this ticket's own audit trail by
    `tests/test_scheduler.py::PureTests::test_no_sonic_cron_or_pg_cron_anywhere_in_this_module`
    extended to also scan `worker/rate_limit.py` and this module's new
    dispatch code; the only SQL either module issues is the advisory-lock
    pair plus whatever `run_job` issues, all against `conn_factory`'s
    connection (app-owned datastore, never Sonic prod). Trivially true here
    since neither `RecomputeScheduler` nor the rate-limit seam import the
    Sonic connection module or read the Sonic prod credential at all --
    confirmed by the test above (which greps the live source for those two
    exact identifiers), not merely asserted in this paragraph.

C13 additions (ADR-0021/0022/0023 trailing-window sweep)
--------------------------------------------------------------------------
C13 closes RK-STALE-PRIOR-PERIOD: before this ticket, `_run_scheduled` and
`trigger_now` both called `enqueue_run(...)` with no `period`, so a
`manual_bill_total` entered for a closed prior month was NEVER reflected --
that month's cells stayed stale-Blocked forever. What C13 adds:

  - `sweep_periods` / `validate_period_within_window` (AC5): the SHARED,
    pure period-window definition -- the trailing `RECOMPUTE_BACKFILL_
    MONTHS` (`worker.config.get_recompute_backfill_months`, default 2)
    closed months plus the current month, oldest -> newest. A FUTURE W3
    `POST /api/refresh` handler must import and reuse these, not define its
    own bound, so the sweep and the refresh endpoint never independently
    drift (plan.md Addendum's explicit warning).
  - `run_sweep` (AC1/AC2): a scheduled tick's new implementation -- ONE
    sweep-level `try_acquire_recompute_lock`/`release_recompute_lock_
    swallowing_errors` hold (C12 AC1's helper, reused not reinvented) around
    a loop of N single-period `run_job(period=X)` calls, one per
    `sweep_periods()` entry, each its own `job_run` row (C14/ADR-0022's
    seam) -- never a multi-period `job_run`. `enqueue_run` itself is
    UNCHANGED and remains the correct path for a single-period caller
    (`trigger_now`, `dispatch_refresh`, the finops CLI).
  - `_run_scheduled` now calls `run_sweep` instead of `enqueue_run` (the
    only call-site change) -- `trigger_now`/`dispatch_refresh` are
    untouched (C8 AC7).

BC7 UPDATE (specs/003-daily-granularity-and-llm-vendor-split/tasks.md;
plan.md C9; ADR-0031 SS2/SS3/SS4/SS5/SS6; Dependencies item 9) -- the dual
cadence C13 flagged is now ACTIVATED, not just theoretically supported
--------------------------------------------------------------------------
BC6 (`app.compute.orchestrator`) already added a `categories` subset
parameter to `run_orchestrator`/`build_default_cells`, but explicitly did
NOT update this module's own `_run_scheduled` call site -- its own
completion report flagged that `categories=None` still means "all five
categories in one combined run" and that nothing here yet calls
`run_orchestrator` twice, once per grain, at the right cadence. This is
that activation:

  - `sweep_days`/`validate_day_within_window` (ADR-0031 SS6): the DAY
    analogue of `sweep_periods`/`validate_period_within_window`, resolving
    `worker.config.get_daily_recompute_backfill_days()` (default 2) fresh
    on every call, same discipline as the month-grain pair.
  - `run_daily_sweep` (ADR-0031 SS1): the DAY analogue of `run_sweep` --
    same shape (own lock/conn, own reap-at-start, N single-period
    `job_run(grain='day')` rows under one hold), but standalone: NOT what
    `_run_scheduled` calls (see its own docstring for why two independently
    self-locking sweeps cannot provide ADR-0031 SS3's "one lock spans the
    whole tick").
  - `_run_period_batch` (NEW, private): the per-period `run_job` loop
    `run_sweep` used to own inline, factored out so `run_sweep`,
    `run_daily_sweep`, AND `_run_scheduled`'s own dual-cadence hold can all
    share the identical loop/abort/log behavior, parametrized only by
    `grain` and a log label. `run_sweep`'s own observable contract
    (signature, `SweepOutcome` statuses, its own `release_recompute_lock_
    swallowing_errors(conn` call staying literally inline in ITS OWN
    function body) is unchanged.
  - `RecomputeScheduler` gains two OPTIONAL constructor params,
    `daily_produce_records_factory`/`monthly_produce_records_factory`, each
    defaulting to the pre-existing `produce_records_factory` when omitted
    (so every existing caller/test that only ever passed the single legacy
    factory is unaffected -- both sweeps just use that same factory, as
    before). A real production wiring (`app/web/refresh.py::
    build_production_scheduler`) supplies two DIFFERENT factories: one
    restricted to `categories={"llm","infra_storage","infra_shared",
    "data_pipeline"}` (the daily sweep), one to `categories={"vendor_
    saas"}` (the monthly sweep) -- this is the actual per-tick category
    split ADR-0031 requires.
  - `_run_scheduled` (ADR-0031 SS3): now runs BOTH sweeps -- daily first,
    then monthly -- under a SINGLE `RECOMPUTE_ADVISORY_LOCK_KEY` acquired
    ONCE, on ONE connection, reaping ONCE at the start. Returns a new
    `DualSweepOutcome(daily=..., monthly=...)` rather than a single
    `SweepOutcome` (a tick is two sweeps now, not one). `trigger_now`/
    `dispatch_refresh`'s MONTH-grain path are UNCHANGED (still single
    `enqueue_run` calls via `self._produce_records_factory`, the legacy
    combined wiring); `dispatch_refresh` additionally accepts an optional
    `grain` (day analogue of the month-grain window-bound check `app/web/
    refresh.py` already performs for its caller, ADR-0021 SS3).
  - `app.persistence.job_run.start_job_run`/`run_job` now accept `grain`
    (BF2's migration 0012 already added the column; nothing wrote it until
    this ticket) -- threaded through every call site in this module.
"""
from __future__ import annotations

import logging
from concurrent.futures import Executor, Future, ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Callable, List, Optional, Sequence, Tuple

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.interval import IntervalTrigger

from app.db.connection import get_connection
from app.persistence.job_run import (
    LOST_RACE_STATUS,
    VALID_TRIGGERS,
    RunResult,
    reap_stale_running_runs,
    run_job,
)
from app.persistence.records import CostFactRecord
from worker.config import get_daily_recompute_backfill_days, get_recompute_backfill_months
from worker.rate_limit import NoRateLimiter, RateLimiter

logger = logging.getLogger(__name__)

# Fixed, arbitrary-but-stable advisory-lock key for the whole-app
# "current-month recompute" job. Every process that calls `enqueue_run`
# (the 6h scheduler and any on-demand/T20 caller) contends for this exact
# key on the app-owned datastore, so the guard holds across process
# boundaries, not just within one Python process's memory.
RECOMPUTE_ADVISORY_LOCK_KEY = 5_820_231_001

RECOMPUTE_JOB_ID = "current_month_recompute"

DEFAULT_INTERVAL_HOURS = 6  # R1: "every ~6 hours"

# C8 AC5: worker count for `RecomputeScheduler`'s dispatch executor. Kept
# small but > 1 on purpose -- see the constructor's comment for why 1 would
# turn AC3's "coalesced" guarantee into "queued" for back-to-back on-demand
# dispatches. In v1's single-process/singleton-scheduler topology (ADR-0018
# SS3) at most a handful of on-demand refreshes could ever be genuinely
# in-flight at once, so this is intentionally coarse, not tuned capacity
# planning.
DEFAULT_DISPATCH_MAX_WORKERS = 8


def current_period(today: Optional[date] = None) -> date:
    """The 'current month' period (ADR-0003: period = first day of month)."""
    today = today or date.today()
    return today.replace(day=1)


def _shift_months(period: date, delta_months: int) -> date:
    """Shift `period` (assumed already normalized to day=1) by
    `delta_months` whole calendar months, positive or negative, always
    landing back on day=1 of the resulting month. Pure calendar arithmetic,
    no timezone/DST concerns (ADR-0003: period is a calendar month, not a
    timestamp)."""
    zero_based = period.month - 1 + delta_months
    year = period.year + zero_based // 12
    month = zero_based % 12 + 1
    return date(year, month, 1)


# C13 AC5 (ADR-0021 SS2/SS3, ADR-0023 SS1): the SHARED period-window
# definition. `sweep_periods` is what THIS module's own sweep (`run_sweep`
# below) targets; `validate_period_within_window` is what a FUTURE W3
# `POST /api/refresh` handler must call to bound its own optional `period`
# input to the identical window (never a second, independently-drifting
# bound -- plan.md Addendum's explicit warning). Both are pure/no-I/O
# (accept `today`/`backfill_months` overrides for deterministic testing) and
# both resolve `RECOMPUTE_BACKFILL_MONTHS` fresh on every call via
# `worker.config.get_recompute_backfill_months()` rather than caching it at
# import time, so an env/.env override (or a test's monkeypatch) is honored
# without a process restart.


def sweep_periods(
    *, today: Optional[date] = None, backfill_months: Optional[int] = None
) -> List[date]:
    """C13 AC1 (ADR-0021 SS2, ADR-0023 SS1): the ordered list of periods ONE
    scheduled sweep targets -- the trailing `backfill_months` CLOSED months
    immediately preceding the current month, followed by the current month
    itself, oldest -> newest, ENDING on the current month. The
    oldest->newest order (and specifically ending on current) is
    load-bearing for R12's "last run" = the newest `job_run` = the
    current-month run (ADR-0023 SS3) -- never reorder this list.

    `backfill_months` defaults to `worker.config.get_recompute_backfill_
    months()` (RECOMPUTE_BACKFILL_MONTHS). With the default of 2, this
    returns `[M-2, M-1, M]` for current month `M` -- 3 periods, 1 +
    RECOMPUTE_BACKFILL_MONTHS total, never a single multi-period entry.
    """
    n = backfill_months if backfill_months is not None else get_recompute_backfill_months()
    if n < 0:
        raise ValueError(f"backfill_months must be >= 0, got {n}")
    current = current_period(today)
    return [_shift_months(current, -offset) for offset in range(n, -1, -1)]


class PeriodOutsideWindowError(ValueError):
    """C13 AC5 (ADR-0021 SS3): raised by `validate_period_within_window`
    when a caller-supplied `period` falls outside the trailing window the
    sweep itself targets. This is the shared boundary a FUTURE W3
    `POST /api/refresh` handler maps to an explicit `400` (ADR-0020's
    "explicit error, never a silent no-op/empty" discipline) -- built here,
    now, so the sweep (this ticket) and the refresh endpoint (W3, unbuilt)
    read the SAME window definition and can never independently drift."""


def validate_period_within_window(
    period: date, *, today: Optional[date] = None, backfill_months: Optional[int] = None
) -> None:
    """C13 AC5 (ADR-0021 SS3): raise `PeriodOutsideWindowError` if `period`
    is not one of `sweep_periods(today=today, backfill_months=
    backfill_months)` -- i.e. not the current month and not one of the
    trailing `backfill_months` closed months before it. No-op (returns
    `None`) if `period` IS within the window. `period` must already be
    normalized to the first of its month (callers -- the finops CLI's own
    `_parse_period`, a future W3 request-body parser -- own that
    normalization; this performs an exact `in` comparison, it does not
    silently truncate a mid-month date for the caller).
    """
    window = sweep_periods(today=today, backfill_months=backfill_months)
    if period not in window:
        raise PeriodOutsideWindowError(
            f"period {period.isoformat()} is outside the recompute window "
            f"{window[0].isoformat()}..{window[-1].isoformat()}"
        )


# BC7 AC1 (ADR-0031 SS1/SS6): the DAY analogue of `sweep_periods`/
# `validate_period_within_window` immediately above. `sweep_days` is what
# `run_daily_sweep` (below) and `_run_scheduled`'s own daily half target;
# `validate_day_within_window` is what `RecomputeScheduler.dispatch_refresh`
# (BC7 AC5) bounds an on-demand `grain="day"` request's `period` against --
# the SAME shared-definition discipline `sweep_periods`/`validate_period_
# within_window` already established for the month grain, extended to days
# so the two can never independently drift either.


def sweep_days(
    *, today: Optional[date] = None, backfill_days: Optional[int] = None
) -> List[date]:
    """BC7 AC1 (ADR-0031 SS1/SS6): the ordered list of CALENDAR DAYS one
    daily sweep targets -- the trailing `backfill_days` days immediately
    preceding today, followed by today itself, oldest -> newest, ENDING on
    today. Mirrors `sweep_periods`'s exact "ends on the current period"
    contract (R12's "last run" = the newest `job_run` = the freshest day,
    ADR-0031 SS4), applied at day grain.

    `backfill_days` defaults to `worker.config.get_daily_recompute_
    backfill_days()` (DAILY_RECOMPUTE_BACKFILL_DAYS). With the default of
    2, this returns `[D-2, D-1, D]` for today `D` -- 3 days, 1 +
    DAILY_RECOMPUTE_BACKFILL_DAYS total, never a single multi-day entry.
    """
    n = backfill_days if backfill_days is not None else get_daily_recompute_backfill_days()
    if n < 0:
        raise ValueError(f"backfill_days must be >= 0, got {n}")
    current = today or date.today()
    return [current - timedelta(days=offset) for offset in range(n, -1, -1)]


def validate_day_within_window(
    day: date, *, today: Optional[date] = None, backfill_days: Optional[int] = None
) -> None:
    """BC7 AC5 (ADR-0031 SS6): raise `PeriodOutsideWindowError` (the SAME
    exception class the month-grain validator raises -- a caller maps
    either to an explicit 400 identically) if `day` is not one of
    `sweep_days(today=today, backfill_days=backfill_days)`. No-op (returns
    `None`) if `day` IS within the window. Day analogue of
    `validate_period_within_window`."""
    window = sweep_days(today=today, backfill_days=backfill_days)
    if day not in window:
        raise PeriodOutsideWindowError(
            f"day {day.isoformat()} is outside the daily recompute window "
            f"{window[0].isoformat()}..{window[-1].isoformat()}"
        )


@dataclass
class EnqueueOutcome:
    """Well-defined result of one `enqueue_run` call -- AC4's "no undefined
    race": every call resolves to exactly one of these four statuses, never
    an unhandled exception racing against another run's writes.

    C11 follow-up (ADR-0019 SS2): a `"lost_race"` outcome mirrors
    `run_job`'s own `RunResult.status == job_run.LOST_RACE_STATUS` at THIS
    top-level return value, not only nested inside `run_result.status`. This
    run's own work (the `cost_fact` writes) did complete, but its `job_run`
    terminal write lost the compare-and-set race to an earlier terminal
    writer (in v1, only C10's reaper) -- ADR-0019 SS4 first-terminal-writer-
    wins means the reaper's status stands, not this run's. Before this, a
    lost race still returned `status="completed"` here (with the distinct
    status only nested inside `run_result.status`), so any caller checking
    only `EnqueueOutcome.status == "completed"` would silently misreport a
    lost race as full success -- exactly the failure mode ADR-0019 exists to
    eliminate. A caller MUST treat `"lost_race"` as distinct from
    `"completed"`, never as an equivalent success."""

    status: str  # "completed" | "lost_race" | "failed" | "skipped_concurrent"
    run_result: Optional[RunResult] = None
    error: Optional[str] = None


@dataclass
class PeriodRunOutcome:
    """C13 AC1: one single-period `run_job` call's outcome inside a sweep --
    the per-month granularity `SweepOutcome.periods` is a list of.

    status:
      - "succeeded": `run_job` returned without raising AND its own
        `job_run` terminal write actually landed (`result.status ==
        "succeeded"`).
      - "lost_race": `run_job` returned without raising, but its terminal
        write was superseded by an earlier terminal writer (C11/ADR-0019 --
        in v1, only C10's reaper), i.e. `result.status ==
        job_run.LOST_RACE_STATUS`. This period's cost_fact writes DID
        commit, but is deliberately NOT reported as `"succeeded"` here --
        folding a lost race into `"succeeded"` would let `SweepOutcome.
        status`'s own rollup below silently report a fully-clean sweep when
        one period's authoritative terminal write never landed, exactly the
        "silent success on a real problem" the ADR-0019/C10/C11/C12 chain
        exists to eliminate.
      - "failed": `run_job` itself raised (an ordinary per-period failure,
        or -- see `run_sweep`'s own `_connection_is_alive` check -- the
        first sign of a mid-sweep connection loss).

    Never `"skipped_concurrent"` -- that only applies at the whole-sweep
    level, `SweepOutcome.status`, since the lock is held for the entire
    sweep, not re-contended per period."""

    period: date
    status: str  # "succeeded" | "lost_race" | "failed"
    run_result: Optional[RunResult] = None
    error: Optional[str] = None


@dataclass
class SweepOutcome:
    """C13 AC1/AC2: the well-defined result of ONE scheduled sweep --
    `run_sweep`'s return value. Deliberately NOT an `EnqueueOutcome`: a
    sweep is N single-period runs, not one.

    status:
      - "skipped_concurrent": the sweep-level advisory lock was already held
        by another in-flight run (a sweep or a single-run `enqueue_run`
        caller) -- no period was attempted, `periods` is empty. Mirrors
        `EnqueueOutcome`'s identical status for the single-run case (AC2:
        this is what lets a mid-sweep `POST /api/refresh` -- W3, unbuilt --
        resolve to the SAME defined outcome instead of interleaving).
      - "completed": every period in the sweep's window ran AND its own
        `job_run` terminal write actually landed as `"succeeded"` (i.e.
        every `PeriodRunOutcome.status == "succeeded"`, never merely
        "run_job didn't raise").
      - "completed_with_period_failures": the sweep-level lock was held for
        its full intended duration and EVERY period was attempted (the
        connection stayed healthy throughout), but one or more individual
        periods did NOT cleanly land as `"succeeded"` -- either an ordinary
        per-period `run_job` exception (e.g. a producer bug for one
        backfilled month; already its own `failed` `job_run` row) OR a
        `"lost_race"` (C11/ADR-0019: the period's own terminal write was
        superseded by C10's reaper). EITHER WAY this does NOT abort the
        sweep or block later (e.g. current-month) periods from running
        (ADR-0023 SS3: a stale/non-clean OLD backfill month must never
        hijack R12's "last run" headline when the newer current-month run
        succeeded) -- and this status must NEVER be reported as
        `"completed"` just because no exception happened to propagate.
      - "aborted_mid_sweep": a period's `run_job` call failed AND the
        app-datastore connection itself was no longer usable afterward (C12
        AC2's "mid-SWEEP loss") -- the sweep stops immediately rather than
        attempting further periods against a dead connection. The failed
        period's `job_run` row may itself be stuck `status='running'`
        (deferred to C10's reaper, C12 AC2) if even the in-`run_job`
        failure-recording write could not complete. Later periods in the
        window (including, worst case, the current month) are NOT
        attempted this tick -- they will be re-attempted on the NEXT
        scheduled tick since they remain inside the trailing window.
    """

    status: str  # "skipped_concurrent" | "completed" | "completed_with_period_failures" | "aborted_mid_sweep"
    periods: List[PeriodRunOutcome] = field(default_factory=list)


@dataclass
class DualSweepOutcome:
    """BC7 AC2 (ADR-0031 SS3): the well-defined result of ONE scheduled
    TICK, which is now TWO sweeps -- the daily sweep (`grain='day'`,
    `sweep_days`) and the monthly `vendor_saas` sweep (`grain='month'`,
    `sweep_periods`) -- run back-to-back, daily first, under a SINGLE
    continuously-held `RECOMPUTE_ADVISORY_LOCK_KEY` acquisition (see
    `RecomputeScheduler._run_scheduled`'s own docstring for the full
    mechanism). This is `_run_scheduled`'s return value, REPLACING the
    single `SweepOutcome` it used to return pre-BC7 (a tick is two sweeps
    now, not one).

    Deliberately NOT a `SweepOutcome`: day-grain and month-grain freshness
    are DISTINCT questions (ADR-0031 SS4) a caller must check
    independently via `daily`/`monthly`, never blended into one headline
    boolean here -- the grain-aware `GET /api/job-status` headline that
    actually surfaces this distinction to a human is BW3's job (consuming
    `job_run.grain`, which this ticket writes), not this in-process
    introspection type.

    On a busy lock (another run -- a sweep, or a dispatched on-demand
    refresh -- already in flight), BOTH `daily` and `monthly` are set to
    `SweepOutcome(status="skipped_concurrent")`: neither sweep is
    attempted (AC2's own required proof: a mid-tick `POST /api/refresh`
    resolves to `skipped_concurrent`, symmetrically, a mid-refresh
    scheduled tick also resolves this way).

    If the daily half aborts mid-sweep (a genuine app-datastore connection
    loss, C12 AC2), the monthly half is NOT attempted on the same now-dead
    connection (it would fail identically) -- both `daily` and `monthly`
    report `"aborted_mid_sweep"` (`monthly.periods` is empty, since it was
    never started). Both halves remain inside their own next tick's window
    (ADR-0021's self-heal), so nothing here is a permanent loss.
    """

    daily: SweepOutcome
    monthly: SweepOutcome


@dataclass
class DispatchOutcome:
    """C8 AC5: the OUT-OF-BAND dispatch primitive's own return value --
    deliberately NOT an `EnqueueOutcome`. At the instant this is returned
    the run has only been SUBMITTED to the background executor, never
    awaited (ADR-0017: "the dispatch call returns after dispatch, not after
    completion").

    status:
      - "dispatched": accepted for out-of-band execution. `period` is the
        SAME resolved value the background call will pass through to
        `enqueue_run`/`run_job` (ADR-0022) -- computed once, on the caller's
        thread, from a pure/no-I/O call to `current_period()` (or the
        caller-supplied `period`), and then captured by the submitted
        closure -- never two independent reads of "now" that could
        theoretically diverge. `future` resolves to the eventual
        `EnqueueOutcome` (`completed`/`lost_race`/`failed`/`skipped_concurrent`) once
        the background call finishes; a caller MAY wait on it (this
        ticket's tests do, to prove the background call actually ran), but
        W3's real HTTP handler is not required to and should not -- it
        observes completion via `GET /api/job-status` reading `job_run`
        instead (ADR-0017/0018: no `queued` DB state, no second
        observation channel invented here).
      - "rate_limited": refused BEFORE dispatch (the AC4 rate-limiter hook
        returned False for this key) -- no executor submission, no
        connection opened, no advisory-lock attempt at all. `future` is
        None.

    `grain` (BC7 AC5, ADR-0031 SS6): which cadence this dispatch targeted --
    `"month"` (default, UNCHANGED pre-BC7 behavior/window) or `"day"` (NEW:
    `period` bound-checked against `sweep_days` instead of `sweep_periods`).
    Always populated (even on `rate_limited`, so a caller can still report
    which grain was requested even though nothing was dispatched).
    """

    status: str  # "dispatched" | "rate_limited"
    period: Optional[date] = None
    future: Optional[Future] = None
    grain: str = "month"


def try_acquire_recompute_lock(conn) -> bool:
    """Acquire the single-flight advisory lock on `conn`'s session.

    C8 AC3 seam: this (and `release_recompute_lock` below) is the SAME lock
    `enqueue_run` acquires/releases per-call for a single-run caller
    (`POST /api/refresh`, CLI). Both are exposed as public, top-level
    functions -- not nested inside `enqueue_run` -- specifically so a FUTURE
    C13 sweep can call `try_acquire_recompute_lock(conn)` ONCE, loop
    `run_job(conn, period=X, ...)` for each period in the sweep under that
    one hoisted hold (ADR-0023 SS2), and call `release_recompute_lock(conn)`
    once at the end -- without re-entering `enqueue_run`'s own per-call
    acquire/release (which would re-acquire per period and let an
    unauthenticated `POST /api/refresh` interleave mid-sweep, RK-DOS). C8
    does not build that loop (C13's job); this only makes the two primitives
    it needs -- the lock functions and `run_job` itself (imported above,
    callable directly with no lock of its own) -- usable independent of
    `enqueue_run`.
    """
    with conn.cursor() as cur:
        cur.execute("SELECT pg_try_advisory_lock(%s)", (RECOMPUTE_ADVISORY_LOCK_KEY,))
        (acquired,) = cur.fetchone()
    return bool(acquired)


def release_recompute_lock(conn) -> None:
    """Release the lock acquired by `try_acquire_recompute_lock` on the same
    `conn`. See that function's docstring -- this pair is the hoistable half
    of the C8 AC3 seam."""
    with conn.cursor() as cur:
        cur.execute("SELECT pg_advisory_unlock(%s)", (RECOMPUTE_ADVISORY_LOCK_KEY,))
        cur.fetchone()


def release_recompute_lock_swallowing_errors(conn, *, context: str) -> None:
    """C12 AC1/RK-DBLOST: call `release_recompute_lock(conn)` and
    swallow-and-log any exception it raises, instead of letting it propagate.

    Why this exists: a raise inside a `finally` block REPLACES whatever the
    enclosing `try`/`except` was already returning (or raising). Before this
    helper, `enqueue_run`'s own `finally: release_recompute_lock(conn)` could
    -- on a mid-run app-datastore connection loss -- itself raise (the same
    dead connection that made `run_job`/`conn.rollback()` fail also fails
    `pg_advisory_unlock`), silently turning an already-decided, correctly
    logged `EnqueueOutcome(status="failed")` return into an unhandled
    exception. That broke `enqueue_run`'s AC4 "every call resolves to a
    defined outcome" invariant. This helper restores it: the release is
    still attempted (best-effort), but a failure is logged and swallowed, so
    the caller's own `finally` block can never mask the run outcome.

    This is written generically -- takes any `conn` plus a `context` label
    for the log line -- specifically so it is NOT reinvented per call site.
    `enqueue_run` below is the first caller (the existing per-call lock
    release); the FUTURE C13 sweep-level lock-hold `finally` (ADR-0023 SS2,
    releasing the lock ONCE after N `run_job(period=X)` calls) must call
    THIS SAME helper for its own single release, not reimplement its own
    swallow-and-log try/except (plan Addendum handoff #7, C12 AC1).

    Lock-safety note (C12 AC3): swallowing here does not leak the advisory
    lock. It is a session-level Postgres lock that auto-releases the instant
    the holding connection closes (or the backend dies) regardless of
    whether this explicit unlock call itself succeeded -- `conn.close()` in
    `enqueue_run`'s outer `finally` still runs unconditionally after this
    returns. The visible symptom of a run that never got to release
    normally (a `job_run` row stuck in `running`) is C10's reaper's job, not
    this helper's.
    """
    try:
        release_recompute_lock(conn)
    except Exception:  # noqa: BLE001 - must never mask/replace the caller's outcome
        logger.exception(
            "scheduler.recompute_lock.release_failed context=%s -- swallowed; the "
            "advisory lock still auto-releases when the connection closes",
            context,
        )


def enqueue_run(
    *,
    trigger: str,
    triggered_by: Optional[str] = None,
    period: Optional[date] = None,
    grain: str = "month",
    produce_records: Callable[[date, int], Sequence[CostFactRecord]],
    conn_factory: Callable[[], object] = get_connection,
) -> EnqueueOutcome:
    """The single enqueue path (AC3): both the 6h scheduled job and any
    on-demand caller (T20's `POST /api/refresh`) call this exact function,
    differing only in `trigger`/`triggered_by`.

    BC7 (ADR-0031 SS2): `grain` defaults to `"month"` (matching the DB
    column's own default, and every pre-BC7 caller's implicit behavior),
    threaded straight through to `run_job`. `RecomputeScheduler.
    dispatch_refresh`'s new `grain="day"` on-demand path (BC7 AC5) is the
    one caller that passes `grain="day"` here; `trigger_now` and the
    `grain="month"` (default) `dispatch_refresh` path are unaffected.

    C14/ADR-0022 (fixes RK-PERIOD-DECOUPLED; full mechanism documented on
    `app.persistence.job_run.run_job`, the sole caller of `produce_records`):
    `period` is resolved to a single value here and passed through
    UNMODIFIED as `run_job`'s own `period` argument -- `produce_records`
    itself is never called from this function; only `run_job` calls it, as
    `produce_records(period, run_id)`, after the real `run_id` exists.

    Concurrency guard (AC4): acquires a session-level Postgres advisory lock
    on the app-owned datastore (`conn_factory`, defaulting to
    `app.db.connection.get_connection` -- never Sonic prod, AC2) before
    doing any work. If the lock is already held by another in-flight run,
    this returns `status="skipped_concurrent"` immediately without touching
    `job_run`/`cost_fact` -- a defined outcome, not a race. Never uses
    Sonic's `cron` schema or `pg_cron` (AC2): the only SQL this module issues
    is `pg_try_advisory_lock`/`pg_advisory_unlock`/whatever `run_job` issues,
    all against the app-owned datastore.

    C10 AC2 (ADR-0018 SS4): immediately after acquiring the advisory lock
    (i.e. once this call is actually the one proceeding, not the one that
    gets `skipped_concurrent`), this calls `reap_stale_running_runs(conn)`
    -- the "next run's startup sweep" reconciliation trigger point (the
    other, `app.web.costs_api.fetch_job_status_response`'s read-time check,
    covers the case where no new run has started yet). A `skipped_
    concurrent` call deliberately does NOT reap: the lock being held means
    another run IS genuinely in flight right now, so there is no stale
    orphaned row for THIS call to find from its own vantage point (a truly
    zombie row has no live holder, so a fresh call's `try_acquire_
    recompute_lock` always succeeds against it). Swallow-and-log on failure
    (matching this function's own C12/RK-DBLOST posture for the
    lock-release `finally` below): the reaper is best-effort reconciliation,
    never allowed to turn into a novel reason this call fails to return a
    defined `EnqueueOutcome`.
    """
    if trigger not in VALID_TRIGGERS:
        raise ValueError(f"invalid trigger: {trigger!r}, must be one of {VALID_TRIGGERS}")
    period = period or current_period()

    conn = conn_factory()
    try:
        if not try_acquire_recompute_lock(conn):
            logger.info(
                "scheduler.enqueue_run.skipped_concurrent trigger=%s triggered_by=%s period=%s",
                trigger, triggered_by, period,
            )
            return EnqueueOutcome(status="skipped_concurrent")
        try:
            try:
                reap_stale_running_runs(conn)
            except Exception:  # noqa: BLE001 - best-effort reconciliation, must never block a run
                logger.exception("scheduler.enqueue_run.reap_stale_running_runs_failed")
            result = run_job(
                conn, trigger=trigger, triggered_by=triggered_by, period=period,
                produce_records=produce_records, grain=grain,
            )
            # C11 (ADR-0019 SS2): `run_job` returning without raising no
            # longer implies its OWN job_run terminal write actually landed
            # -- `result.status` may be `job_run.LOST_RACE_STATUS` if C10's
            # reaper won the compare-and-set first. That distinction is
            # surfaced at BOTH layers: `result` (nested, unchanged) AND this
            # function's own `EnqueueOutcome.status` (the top-level value any
            # real caller -- a web route, the CLI -- would actually check),
            # via a dedicated `"lost_race"` status, never folded into
            # `"completed"` (see `EnqueueOutcome`'s own docstring for why).
            if result.status == LOST_RACE_STATUS:
                logger.warning(
                    "scheduler.enqueue_run.completed_lost_race trigger=%s triggered_by=%s "
                    "period=%s run_id=%s run_result_status=%s -- this run's work finished but "
                    "its job_run terminal write was superseded by an earlier terminal writer "
                    "(e.g. C10's reaper); ADR-0019 SS4 first-terminal-writer-wins means that "
                    "earlier status stands, not this run's own outcome",
                    trigger, triggered_by, period, result.run_id, result.status,
                )
                return EnqueueOutcome(status="lost_race", run_result=result)
            logger.info(
                "scheduler.enqueue_run.completed trigger=%s triggered_by=%s period=%s run_id=%s",
                trigger, triggered_by, period, result.run_id,
            )
            return EnqueueOutcome(status="completed", run_result=result)
        except Exception as exc:  # noqa: BLE001 - run_job already recorded job_run='failed'
            logger.exception(
                "scheduler.enqueue_run.failed trigger=%s triggered_by=%s period=%s",
                trigger, triggered_by, period,
            )
            return EnqueueOutcome(status="failed", error=f"{type(exc).__name__}: {exc}")
        finally:
            # C12/RK-DBLOST: must swallow-and-log, never let a lock-release
            # failure (e.g. the same dead connection that just made run_job
            # fail) replace the `return` immediately above -- see
            # `release_recompute_lock_swallowing_errors`'s docstring.
            release_recompute_lock_swallowing_errors(conn, context="enqueue_run")
    finally:
        conn.close()


def _connection_is_alive(conn) -> bool:
    """C13 AC2/C12 AC2: a best-effort liveness probe used ONLY inside
    `run_sweep`'s per-period except-branch, to distinguish an ORDINARY
    single-period `run_job` failure (the connection is still healthy --
    `run_job`'s own `conn.rollback()` succeeded and it already recorded its
    own `job_run.status='failed'` row -- safe to continue the sweep to the
    next period) from a genuine mid-SWEEP app-datastore connection loss
    (C12 AC2 -- the connection itself is dead, so every subsequent
    `run_job(period=X)` call on it would fail identically; continuing would
    just burn through the remaining periods each independently
    rediscovering the same dead connection instead of stopping once).

    Issues one trivial `SELECT 1` on `conn` and returns whether it
    succeeded. Never raises itself -- ANY probe failure (the connection
    raising, or `conn.cursor()` itself raising on an already-dead
    connection) is treated as "not alive", the conservative direction (a
    false "not alive" reading just aborts the sweep a period early, which
    is always safe; a false "alive" reading would incorrectly keep
    attempting further periods on a dead connection, which this is designed
    to avoid).
    """
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT 1")
            cur.fetchone()
        return True
    except Exception:  # noqa: BLE001 - any probe failure means "treat as dead"
        return False


def _run_period_batch(
    conn,
    *,
    periods: Sequence[date],
    trigger: str,
    triggered_by: Optional[str],
    produce_records_factory: Callable[[], Callable[[date, int], Sequence[CostFactRecord]]],
    grain: str,
    log_label: str,
) -> Tuple[List[PeriodRunOutcome], bool]:
    """BC7 (factored out of `run_sweep`'s own pre-BC7 inline loop, no
    behavior change): run `periods`, in order, as single-period `run_job(
    ..., grain=grain)` calls against the ALREADY-OPEN `conn`. Deliberately
    does NOT acquire/release the advisory lock and does NOT open/close a
    connection itself -- the caller owns both, for exactly as long as it
    needs to hold them:

      - `run_sweep`/`run_daily_sweep` each hold their OWN single-sweep lock
        around exactly one call to this helper (standalone-usable, one
        grain at a time).
      - `RecomputeScheduler._run_scheduled` (BC7 AC2, ADR-0031 SS3) holds
        ONE lock across TWO calls to this helper -- daily periods, then
        monthly periods -- so the whole tick is atomic against a
        concurrent `POST /api/refresh`.

    `grain` is threaded straight into `run_job` (BC7 AC3); `log_label`
    keeps each caller's log lines attributable (`scheduler.run_sweep.*`,
    `scheduler.run_daily_sweep.*`, `scheduler.run_scheduled.daily.*`, ...)
    without duplicating this loop's logic three times.

    Returns `(outcomes, aborted_mid_sweep)`. `aborted_mid_sweep=True` means
    a period's `run_job` call raised AND the connection was no longer alive
    afterward (C12 AC2) -- the caller must stop immediately: not attempt
    the remaining periods in THIS batch, and (for `_run_scheduled`'s
    dual-cadence caller specifically) not attempt the OTHER sweep either,
    since the same dead connection would fail identically.

    ISOLATION FIX (2026-07-22, live-crash report): `produce_records_factory()`
    itself -- not just the `run_job(...)` call it feeds -- is now inside this
    loop's own try/except. Before this fix, `produce_records_factory()` was
    called OUTSIDE the try block, so any exception it raised (e.g. a real
    `SonicDB()` construction failure -- `psycopg2.OperationalError: could not
    translate host name ... to address`, live-reproduced against a sponsor's
    multi-day backfill run, from the Sonic connection helper this module
    itself never imports or calls -- see `sonic_source_adapters.py`'s
    `SonicDB` for that call chain) propagated straight out of this function, out of
    `run_daily_sweep`/`run_sweep`/`_run_scheduled`, and crashed the whole
    process -- abandoning every remaining period in the window, not just the
    one that failed. This violates R4's per-category/per-day isolation
    invariant one layer above where `run_cells`'s own per-cell isolation
    lives: a factory-construction failure happens BEFORE any `CellSpec`
    producer is even built, so `run_cells` never gets a chance to catch it.

    A factory-construction failure for one period is now treated exactly
    like a `run_job` failure for that period: recorded as a `failed`
    `PeriodRunOutcome` (not a per-cell Blocked `cost_fact` row -- there is no
    `job_run` row for this period at all, since `run_job` was never invoked;
    see this ticket's completion report for why a per-org Blocked row is not
    achievable at this failure point without an already-resolved org list),
    logged, and the loop continues to the NEXT period -- UNLESS the
    app-datastore `conn` itself is no longer alive (the same `_connection_is_
    alive` check already used for a `run_job` failure), in which case this
    still aborts the batch exactly as before. A Sonic-only outage never
    touches `conn` (the app-owned datastore connection), so `_connection_is_
    alive(conn)` correctly reads True and the sweep proceeds to the next
    period.
    """
    outcomes: List[PeriodRunOutcome] = []
    for target_period in periods:
        try:
            produce_records = produce_records_factory()
            result = run_job(
                conn, trigger=trigger, triggered_by=triggered_by, period=target_period,
                produce_records=produce_records, grain=grain,
            )
            # C11 (ADR-0019 SS2): `run_job` returning without raising does
            # NOT guarantee its own job_run terminal write actually landed
            # -- C10's reaper may have won the CAS first, in which case
            # `result.status` is `job_run.LOST_RACE_STATUS`, never
            # `"succeeded"`. A lost race here must NOT be silently folded
            # into `PeriodRunOutcome(status="succeeded")`, or the caller's
            # own `all(o.status == "succeeded" ...)` rollup would report a
            # fully-clean batch even though this period's real terminal
            # write never landed -- exactly the "silent success on a real
            # problem" this whole ADR-0019/C10/C11/C12 chain exists to
            # eliminate.
            if result.status == "succeeded":
                period_status = "succeeded"
                logger.info(
                    "scheduler.%s.period_completed trigger=%s period=%s run_id=%s",
                    log_label, trigger, target_period, result.run_id,
                )
            else:
                period_status = "lost_race"
                logger.warning(
                    "scheduler.%s.period_completed_lost_race trigger=%s period=%s "
                    "run_id=%s run_result_status=%s",
                    log_label, trigger, target_period, result.run_id, result.status,
                )
            outcomes.append(
                PeriodRunOutcome(period=target_period, status=period_status, run_result=result)
            )
        except Exception as exc:  # noqa: BLE001 - covers both produce_records_factory() (no job_run
            # row exists yet) and run_job() (which already tried to record job_run='failed') raising --
            # see this loop's own docstring's "ISOLATION FIX" section for why both must share one
            # try/except.
            logger.exception(
                "scheduler.%s.period_failed trigger=%s period=%s", log_label, trigger, target_period,
            )
            outcomes.append(
                PeriodRunOutcome(
                    period=target_period, status="failed", error=f"{type(exc).__name__}: {exc}",
                )
            )
            if not _connection_is_alive(conn):
                remaining = list(periods)[len(outcomes):]
                logger.error(
                    "scheduler.%s.aborted_mid_sweep trigger=%s failed_period=%s "
                    "remaining_periods=%s -- app-datastore connection lost mid-sweep "
                    "(C12 AC2); the failed period's job_run row may be left "
                    "status='running' for C10's reaper, and remaining periods are not "
                    "attempted this tick -- they stay inside next tick's window",
                    log_label, trigger, target_period, remaining,
                )
                return outcomes, True
            # Connection still healthy: this period's own failure is
            # already its own recorded job_run row -- continue the batch so
            # one bad backfilled period never blocks later (e.g.
            # current/most-recent, last in order) periods from running, and
            # never hijacks R12's "last run" headline (ADR-0023 SS3).
    return outcomes, False


def run_sweep(
    *,
    trigger: str,
    triggered_by: Optional[str] = None,
    produce_records_factory: Callable[[], Callable[[date, int], Sequence[CostFactRecord]]],
    conn_factory: Callable[[], object] = get_connection,
    today: Optional[date] = None,
    backfill_months: Optional[int] = None,
) -> SweepOutcome:
    """C13 AC1/AC2 (ADR-0021/0022/0023): run ONE logical MONTHLY sweep --
    the trailing-window list of periods `sweep_periods(today=today,
    backfill_months=backfill_months)` resolves, oldest -> newest ending on
    the current month -- as N distinct single-period `job_run(grain=
    'month')` rows, ALL under ONE sweep-level advisory-lock hold (acquired
    ONCE here, released ONCE in this function's own `finally`, via the SAME
    `release_recompute_lock_swallowing_errors` helper `enqueue_run` uses --
    C12 AC1, not reinvented here). Calls `app.persistence.job_run.run_job`
    DIRECTLY per period (via the shared `_run_period_batch` core loop --
    BC7 factored this out, no behavior change) -- it deliberately does NOT
    call `enqueue_run` (which would re-acquire/release the lock per period
    and let an unauthenticated `POST /api/refresh`, W3, interleave
    mid-sweep -- RK-DOS, ADR-0023 SS2).

    BC7 (ADR-0031 SS1): this function's own contract, signature, and
    `SweepOutcome` statuses are UNCHANGED -- it remains the correct,
    standalone MONTHLY (`vendor_saas`) sweep, callable independent of the
    NEW `run_daily_sweep` (day analogue) and independent of
    `RecomputeScheduler._run_scheduled`'s own dual-cadence tick (which does
    NOT call this function -- see that method's own docstring for why two
    independently-locking sweeps cannot provide ADR-0031 SS3's "one lock
    spans the whole tick").

    `produce_records_factory` is called FRESH once per period (matching
    `RecomputeScheduler`'s own existing "fresh producer per run" contract,
    C14/ADR-0022) -- a caller who wants a piece of per-period state (e.g.
    F4's vendor word-count cache/adapter instances) to persist ACROSS
    periods and across sweeps must capture that state OUTSIDE this factory
    (the same pattern `default_produce_records_factory`'s `orchestrator_
    kwargs` already establishes for a real production wiring), not inside
    it.

    Mirrors `enqueue_run`'s own structure closely on purpose (single-flight
    acquire, startup reap, C11/ADR-0019 lost-race log distinction) so the
    two code paths stay recognizably parallel; the loop and the mid-sweep
    abort decision (`_connection_is_alive`) are the only genuinely new
    control flow.

    C13 AC7 (latent dependency, ADR-0021 Consequences, I2): re-computing a
    backfilled month M's LLM cost needs Langfuse to still be serving
    month-M metrics. If Langfuse's retention window is shorter than
    `RECOMPUTE_BACKFILL_MONTHS`, a re-run MAY honestly flip a previously-
    Computed LLM cell to Blocked for that month -- this is an ordinary,
    expected PER-CELL Blocked outcome (R4, ADR-0007), produced entirely
    inside `produce_records`/the orchestrator's own per-cell isolation, NOT
    a whole-run/whole-sweep failure this function needs to detect or
    special-case. Nothing here treats it as one; it is surfaced only as a
    reason to keep the backfill window modest (confirmed during V3, not by
    this ticket).
    """
    if trigger not in VALID_TRIGGERS:
        raise ValueError(f"invalid trigger: {trigger!r}, must be one of {VALID_TRIGGERS}")

    periods = sweep_periods(today=today, backfill_months=backfill_months)

    conn = conn_factory()
    try:
        if not try_acquire_recompute_lock(conn):
            logger.info(
                "scheduler.run_sweep.skipped_concurrent trigger=%s triggered_by=%s periods=%s",
                trigger, triggered_by, periods,
            )
            return SweepOutcome(status="skipped_concurrent")
        try:
            try:
                reap_stale_running_runs(conn)
            except Exception:  # noqa: BLE001 - best-effort reconciliation, must never block the sweep
                logger.exception("scheduler.run_sweep.reap_stale_running_runs_failed")

            outcomes, aborted = _run_period_batch(
                conn, periods=periods, trigger=trigger, triggered_by=triggered_by,
                produce_records_factory=produce_records_factory, grain="month",
                log_label="run_sweep",
            )
            if aborted:
                return SweepOutcome(status="aborted_mid_sweep", periods=outcomes)

            all_succeeded = all(o.status == "succeeded" for o in outcomes)
            status = "completed" if all_succeeded else "completed_with_period_failures"
            logger.info(
                "scheduler.run_sweep.%s trigger=%s triggered_by=%s periods=%s",
                status, trigger, triggered_by, periods,
            )
            return SweepOutcome(status=status, periods=outcomes)
        finally:
            # C12 AC1/AC2 (ADR-0023 SS2): the sweep-level lock `finally`
            # calls the SAME swallow-and-log helper `enqueue_run` uses for
            # its own per-call release -- not a reimplementation (plan
            # Addendum handoff #7). Released exactly ONCE here, regardless
            # of how many periods ran/failed above.
            release_recompute_lock_swallowing_errors(conn, context="run_sweep")
    finally:
        conn.close()


def run_daily_sweep(
    *,
    trigger: str,
    triggered_by: Optional[str] = None,
    produce_records_factory: Callable[[], Callable[[date, int], Sequence[CostFactRecord]]],
    conn_factory: Callable[[], object] = get_connection,
    today: Optional[date] = None,
    backfill_days: Optional[int] = None,
) -> SweepOutcome:
    """BC7 AC1 (ADR-0031 SS1/SS3/SS6): the DAY-grain analogue of `run_sweep`
    -- runs `sweep_days(today=today, backfill_days=backfill_days)`'s
    trailing window of DAYS as N distinct single-period `job_run(grain=
    'day')` rows, ALL under ONE sweep-level advisory-lock hold acquired on
    `conn_factory()`'s own connection. Mirrors `run_sweep`'s exact shape
    (own lock acquire/release, own reap-at-start, the SAME shared
    `_run_period_batch` core loop, the SAME `SweepOutcome` status
    vocabulary) -- a fully-formed, correctly-behaving STANDALONE entry
    point for any caller wanting JUST the daily sweep (an ops/CLI tool, or
    a test).

    `RecomputeScheduler._run_scheduled`'s own per-tick dual-cadence path
    (BC7 AC2, ADR-0031 SS3) does NOT call this function: ADR-0031 SS3
    requires ONE lock hold spanning BOTH the daily and monthly sweep in the
    SAME tick, which two independently-self-locking calls (this function,
    then `run_sweep`) cannot provide -- between this function's own
    `finally: release_recompute_lock_swallowing_errors` and `run_sweep`'s
    own `try_acquire_recompute_lock`, the lock would be briefly NOT held at
    all, violating "keeps the whole tick atomic against an unauthenticated
    POST /api/refresh". `_run_scheduled` instead drives `_run_period_batch`
    directly, twice, on ONE connection, under ONE lock hold -- see that
    method's own docstring.
    """
    if trigger not in VALID_TRIGGERS:
        raise ValueError(f"invalid trigger: {trigger!r}, must be one of {VALID_TRIGGERS}")

    periods = sweep_days(today=today, backfill_days=backfill_days)

    conn = conn_factory()
    try:
        if not try_acquire_recompute_lock(conn):
            logger.info(
                "scheduler.run_daily_sweep.skipped_concurrent trigger=%s triggered_by=%s periods=%s",
                trigger, triggered_by, periods,
            )
            return SweepOutcome(status="skipped_concurrent")
        try:
            try:
                reap_stale_running_runs(conn)
            except Exception:  # noqa: BLE001 - best-effort reconciliation, must never block the sweep
                logger.exception("scheduler.run_daily_sweep.reap_stale_running_runs_failed")

            outcomes, aborted = _run_period_batch(
                conn, periods=periods, trigger=trigger, triggered_by=triggered_by,
                produce_records_factory=produce_records_factory, grain="day",
                log_label="run_daily_sweep",
            )
            if aborted:
                return SweepOutcome(status="aborted_mid_sweep", periods=outcomes)

            all_succeeded = all(o.status == "succeeded" for o in outcomes)
            status = "completed" if all_succeeded else "completed_with_period_failures"
            logger.info(
                "scheduler.run_daily_sweep.%s trigger=%s triggered_by=%s periods=%s",
                status, trigger, triggered_by, periods,
            )
            return SweepOutcome(status=status, periods=outcomes)
        finally:
            release_recompute_lock_swallowing_errors(conn, context="run_daily_sweep")
    finally:
        conn.close()


def default_produce_records_factory(
    **orchestrator_kwargs,
) -> Callable[[date, int], List[CostFactRecord]]:
    """Convenience wiring to T13's real orchestrator (app.compute.orchestrator
    .run_orchestrator), for callers who already have its dependencies
    (in_scope_org_ids, sonic_db, langfuse, fathom/notion sources, ...) --
    see that module's own scope note for what it does and does not cover.
    As of C3/C4 (ADR-0011), all five categories (llm, infra_storage,
    infra_shared, data_pipeline, vendor_saas) are wired to real producers;
    no category is unconditionally Blocked by a NotYetImplementedCategory
    placeholder any more -- each Computes or Blocks per-org based on real
    inputs (manual totals, org_warehouse_map, credentials, etc). NOT used by default:
    RecomputeScheduler requires an explicit `produce_records_factory` so a
    caller never accidentally runs this against unconfigured dependencies.

    C14/ADR-0022 (fixes RK-PERIOD-DECOUPLED, AC2/AC2a): this no longer bakes
    a `period` (or a `run_id`) into a closure at construction time. The
    returned callable is `(period, run_id) -> List[CostFactRecord]`; `period`
    and `run_id` are supplied fresh on every call by `run_job`, strictly
    after `start_job_run` has resolved the real `job_run.period` and
    generated the real `run_id` -- never a caller-guessed value baked in
    ahead of time. `orchestrator_kwargs` must NOT include `period` or
    `run_id`: either key raises a `TypeError` ("got multiple values for
    keyword argument") from the `run_orchestrator(...)` call below, a loud
    construction-time-adjacent failure rather than a silent stale/overridden
    period -- the same discipline ADR-0022 §3's assertion enforces one layer
    up, applied here at the wiring boundary too.

    AC4 (specs/002-azure-live-cost-source/tasks.md; plan.md C3, I1-I4): this
    factory also supplies a fresh `app.compute.azure_infra_cost.
    AzureBucketReportProvider` per call, constructed from `worker.config`'s
    own `get_azure_subscription_id`/`get_azure_resource_group_filter`
    getters, UNLESS the caller already passed their own `azure_provider=` in
    `orchestrator_kwargs` (e.g. a test double or a fake `report_builder`) --
    an explicitly-supplied value always wins, including an explicit
    `azure_provider=None` to disable Azure wiring entirely for that call.
    Because `RecomputeScheduler`/`run_sweep` already call
    `produce_records_factory()` FRESH once per run/period (the pre-existing
    "fresh producer per run" contract this module's own docstring
    describes), constructing the provider HERE -- inside this factory call,
    not inside the returned `_produce` closure -- is sufficient to give
    Azure a fresh, per-run memoizing provider too: Azure therefore
    participates on the exact same `run_sweep` 6-hour tick as every other
    category, with no separate schedule/cron/timer (R1) -- this module adds
    no new `add_job`/`IntervalTrigger`/`BackgroundScheduler` for it.
    Construction itself is cheap and does no I/O (`AzureBucketReportProvider`'s
    own AC1 contract) -- `get_azure_subscription_id()` is only actually
    invoked lazily on the first `bill_state_for()`/`resource_detail()` call
    inside a real orchestrated run, so a missing `AZURE_SUBSCRIPTION_ID`
    never breaks factory construction itself, only surfaces (via R7's
    per-cell isolation, unchanged) when the Azure-fed cells actually run.
    """
    from app.compute.orchestrator import run_orchestrator

    kwargs = dict(orchestrator_kwargs)
    if "azure_provider" not in kwargs:
        from app.compute.azure_infra_cost import AzureBucketReportProvider
        from worker.config import get_azure_resource_group_filter, get_azure_subscription_id

        kwargs["azure_provider"] = AzureBucketReportProvider(
            subscription_id_getter=get_azure_subscription_id,
            resource_groups_getter=get_azure_resource_group_filter,
        )

    def _produce(period: date, run_id: int) -> List[CostFactRecord]:
        return run_orchestrator(period=period, run_id=run_id, **kwargs).records

    return _produce


class RecomputeScheduler:
    """App-local scheduler (AC1/AC2): wraps APScheduler's BackgroundScheduler
    with an interval trigger, entirely in-process -- no Sonic-prod `cron`
    schema, no `pg_cron`, nothing written to Sonic prod for scheduling at
    all (AC2). `produce_records_factory` is called fresh for every run (both
    scheduled and on-demand) so each run picks up current data/config rather
    than reusing a stale closure.

    C14/ADR-0022: `produce_records_factory` is `Callable[[], Callable[[date,
    int], Sequence[CostFactRecord]]]` -- calling it still yields a fresh
    producer per run (unchanged), but that producer itself no longer has a
    period (or run_id) baked in; it is invoked as `produce_records(period,
    run_id)` only inside `run_job`, after the real period/run_id for that run
    are resolved (AC2/AC2a). `trigger_now` below resolves no `period` itself
    -- `enqueue_run` resolves it (current month by default) and `run_job` is
    the sole caller of the producer, so `RecomputeScheduler` never has an
    opportunity to bake one in at construction time.

    C13 (ADR-0021/0022/0023): `_run_scheduled` below is now a SWEEP, not a
    single `enqueue_run` call -- see `run_sweep`'s own docstring for the
    full mechanism. `trigger_now` (AC7 of C8: "the existing synchronous
    enqueue_run/trigger_now behavior remains correct for the SCHEDULER/
    worker caller") is UNCHANGED -- it remains a single-period,
    current-month-by-default (or explicit `period=`) caller of
    `enqueue_run`, exactly as before.

    BC7 (ADR-0031 SS1/SS2/SS3): `_run_scheduled`'s single sweep is REPLACED
    by TWO sweeps under one lock (see that method's own docstring).
    `daily_produce_records_factory`/`monthly_produce_records_factory` are
    NEW, OPTIONAL constructor params for this: each defaults to
    `produce_records_factory` (the pre-existing, legacy single factory)
    when omitted, so every existing caller/test that only ever passed the
    one legacy factory is completely unaffected -- both sweeps just use
    that same factory, exactly as `_run_scheduled` behaved pre-BC7 (modulo
    now also running a daily window). A real production wiring
    (`app/web/refresh.py::build_production_scheduler`) supplies two
    DIFFERENT factories, each restricted via `app.compute.orchestrator`'s
    `categories` subset (BC6) to the categories its own grain owns -- THAT
    is the actual per-tick category split ADR-0031 requires; this class
    only provides the seam. `dispatch_refresh` gains an optional `grain`
    (BC7 AC5) but its `grain="month"` DEFAULT path is UNCHANGED (still a
    single `enqueue_run` call via `self._produce_records_factory`, the
    legacy combined wiring, with NO new bound-check here -- the month
    window check for that path is, as before, the CALLER's job, e.g.
    `app/web/refresh.py::handle_refresh_request`); `grain="day"` is the new
    addition (see that method's own docstring).
    """

    def __init__(
        self,
        *,
        produce_records_factory: Callable[[], Callable[[date, int], Sequence[CostFactRecord]]],
        daily_produce_records_factory: Optional[
            Callable[[], Callable[[date, int], Sequence[CostFactRecord]]]
        ] = None,
        monthly_produce_records_factory: Optional[
            Callable[[], Callable[[date, int], Sequence[CostFactRecord]]]
        ] = None,
        conn_factory: Callable[[], object] = get_connection,
        interval_hours: float = DEFAULT_INTERVAL_HOURS,
        scheduled_triggered_by: Optional[str] = None,
        dispatch_rate_limiter: Optional[RateLimiter] = None,
        dispatch_max_workers: int = DEFAULT_DISPATCH_MAX_WORKERS,
    ) -> None:
        self._produce_records_factory = produce_records_factory
        # BC7 (ADR-0031 SS1/SS3): each of these defaults to the legacy
        # single factory when the caller doesn't supply a grain-specific
        # one -- see this class's own docstring.
        self._daily_produce_records_factory = (
            daily_produce_records_factory
            if daily_produce_records_factory is not None
            else produce_records_factory
        )
        self._monthly_produce_records_factory = (
            monthly_produce_records_factory
            if monthly_produce_records_factory is not None
            else produce_records_factory
        )
        self._conn_factory = conn_factory
        self._interval_hours = interval_hours
        self._scheduled_triggered_by = scheduled_triggered_by
        self._scheduler = BackgroundScheduler()
        # C13/BC7: `_run_scheduled` now appends a `DualSweepOutcome` (one
        # scheduled TICK is now two sweeps); `trigger_now`/`dispatch_refresh`
        # still append an `EnqueueOutcome` (unchanged, single-period
        # callers) -- this list is a heterogeneous introspection log, not a
        # single-type contract.
        self.run_history: List[EnqueueOutcome | SweepOutcome | DualSweepOutcome] = []  # introspection for tests/ops

        # C8 AC5 (ADR-0017/0018 dispatch seam): a dedicated background
        # executor for `dispatch_refresh`, separate from APScheduler's own
        # internal executor (which drives `_run_scheduled`). `max_workers`
        # is deliberately > 1 (see DEFAULT_DISPATCH_MAX_WORKERS docstring
        # below): AC3's "mid-run trigger is COALESCED, not queued
        # unboundedly" is enforced by the DB advisory lock INSIDE
        # `enqueue_run`, not by this executor's queue depth -- a
        # single-worker executor would instead silently *serialize* (queue)
        # a second dispatch behind a slow first one and run it for real
        # once the first releases the lock, which is queueing, not
        # coalescing.
        self._dispatch_executor: Executor = ThreadPoolExecutor(
            max_workers=dispatch_max_workers, thread_name_prefix="recompute-dispatch"
        )
        self._dispatch_rate_limiter: RateLimiter = dispatch_rate_limiter or NoRateLimiter()

    def _run_scheduled(self) -> DualSweepOutcome:
        """BC7 AC2 (ADR-0031 SS3, plan.md C9; Dependencies item 9): a
        scheduled tick now runs TWO sweeps -- the DAILY sweep first
        (`sweep_days()`'s window, `grain='day'`,
        `self._daily_produce_records_factory`), then the MONTHLY
        `vendor_saas` sweep (`sweep_periods()`'s window, `grain='month'`,
        `self._monthly_produce_records_factory`) -- under ONE
        `RECOMPUTE_ADVISORY_LOCK_KEY` acquisition, held CONTINUOUSLY across
        BOTH. This REPLACES the single `run_sweep()` call this method used
        to make pre-BC7 (C13's behavior; `run_sweep`/`run_daily_sweep`
        remain correct, independently callable, single-grain entry points
        for any OTHER caller -- see each of their own docstrings for why
        neither is called FROM here).

        Why not just call `run_daily_sweep()` then `run_sweep()`
        sequentially: each of those functions acquires and releases its
        OWN lock on its OWN connection. Composed back-to-back, the lock
        would be released after the daily half and only re-acquired for
        the monthly half -- a real (if narrow) gap where the tick is NOT
        atomic, violating ADR-0031 SS3's "keeps the whole TICK atomic
        against an unauthenticated POST /api/refresh, both grains". Instead
        this method opens ONE connection, acquires the lock ONCE, reaps
        ONCE (the reaper's own per-grain CASE logic already reconciles
        stale rows of EITHER grain in that one call -- a second reap before
        the monthly half would be redundant, not more correct), then drives
        the shared `_run_period_batch` core loop directly, twice, before
        releasing the lock ONCE via `release_recompute_lock_swallowing_
        errors` (C12 AC1, not reinvented here) and closing the connection.

        Returns a `DualSweepOutcome(daily=..., monthly=...)` -- see that
        dataclass's own docstring for its exact status contract, including
        the `skipped_concurrent` (lock busy: neither half attempted) and
        the mid-daily-sweep-connection-loss (`aborted_mid_sweep` on BOTH
        halves; the monthly half is never attempted on a dead connection)
        cases.
        """
        daily_periods = sweep_days()
        monthly_periods = sweep_periods()

        conn = self._conn_factory()
        try:
            if not try_acquire_recompute_lock(conn):
                logger.info(
                    "scheduler.run_scheduled.skipped_concurrent triggered_by=%s",
                    self._scheduled_triggered_by,
                )
                skipped = SweepOutcome(status="skipped_concurrent")
                outcome = DualSweepOutcome(daily=skipped, monthly=skipped)
                self.run_history.append(outcome)
                return outcome
            try:
                try:
                    reap_stale_running_runs(conn)
                except Exception:  # noqa: BLE001 - best-effort reconciliation, must never block the tick
                    logger.exception("scheduler.run_scheduled.reap_stale_running_runs_failed")

                daily_outcomes, daily_aborted = _run_period_batch(
                    conn, periods=daily_periods, trigger="scheduled",
                    triggered_by=self._scheduled_triggered_by,
                    produce_records_factory=self._daily_produce_records_factory,
                    grain="day", log_label="run_scheduled.daily",
                )
                if daily_aborted:
                    # ADR-0031 SS3: a dead connection kills the WHOLE tick,
                    # not just the daily half -- the monthly sweep would
                    # fail identically on the same broken connection.
                    daily_outcome = SweepOutcome(status="aborted_mid_sweep", periods=daily_outcomes)
                    monthly_outcome = SweepOutcome(status="aborted_mid_sweep", periods=[])
                    outcome = DualSweepOutcome(daily=daily_outcome, monthly=monthly_outcome)
                    self.run_history.append(outcome)
                    return outcome

                daily_all_ok = all(o.status == "succeeded" for o in daily_outcomes)
                daily_outcome = SweepOutcome(
                    status="completed" if daily_all_ok else "completed_with_period_failures",
                    periods=daily_outcomes,
                )

                monthly_outcomes, monthly_aborted = _run_period_batch(
                    conn, periods=monthly_periods, trigger="scheduled",
                    triggered_by=self._scheduled_triggered_by,
                    produce_records_factory=self._monthly_produce_records_factory,
                    grain="month", log_label="run_scheduled.monthly",
                )
                if monthly_aborted:
                    monthly_outcome = SweepOutcome(status="aborted_mid_sweep", periods=monthly_outcomes)
                else:
                    monthly_all_ok = all(o.status == "succeeded" for o in monthly_outcomes)
                    monthly_outcome = SweepOutcome(
                        status="completed" if monthly_all_ok else "completed_with_period_failures",
                        periods=monthly_outcomes,
                    )

                outcome = DualSweepOutcome(daily=daily_outcome, monthly=monthly_outcome)
                self.run_history.append(outcome)
                return outcome
            finally:
                # C12 AC1 (ADR-0023 SS2, extended to the dual-cadence tick):
                # released exactly ONCE here, after BOTH sweeps, via the
                # SAME swallow-and-log helper every other lock-holder in
                # this module uses.
                release_recompute_lock_swallowing_errors(conn, context="run_scheduled")
        finally:
            conn.close()

    def start(self) -> None:
        """Begin the unattended ~6h cadence (AC1). `max_instances=1` is an
        in-process belt-and-braces on top of the cross-process advisory-lock
        guard in `enqueue_run` (AC4) -- the DB lock is the real guarantee,
        this just avoids APScheduler ever queueing a second in-process fire
        behind a slow one.
        """
        self._scheduler.add_job(
            self._run_scheduled,
            trigger=IntervalTrigger(hours=self._interval_hours),
            id=RECOMPUTE_JOB_ID,
            max_instances=1,
            coalesce=True,
            replace_existing=True,
        )
        self._scheduler.start()

    def trigger_now(self, *, triggered_by: str) -> EnqueueOutcome:
        """SYNCHRONOUS on-demand path (AC7): the exact same `enqueue_run`
        function `_run_scheduled` calls above, parameterized with
        `trigger="manual"` -- not a second, divergent code path. This
        BLOCKS the calling thread until the run completes (a run can take
        the multi-hour Notion crawl, RK7) -- correct and unchanged for a
        SCHEDULER/worker-side or CLI caller that is allowed to block (T20,
        ops tooling).

        C8/ADR-0017/0018: a future WEB caller (W3's `POST /api/refresh`
        handler) must NOT call this method inline on a request thread --
        that would hold an HTTP connection open for the run's full
        duration, exactly RK-REFRESH-SYNC. W3 calls `dispatch_refresh`
        below instead, which submits this same `enqueue_run` path to a
        background executor and returns immediately. This method's own
        synchronous contract is intentionally untouched by that addition.
        """
        outcome = enqueue_run(
            trigger="manual",
            triggered_by=triggered_by,
            produce_records=self._produce_records_factory(),
            conn_factory=self._conn_factory,
        )
        self.run_history.append(outcome)
        return outcome

    def dispatch_refresh(
        self,
        *,
        triggered_by: Optional[str] = None,
        period: Optional[date] = None,
        grain: str = "month",
        rate_limiter: Optional[RateLimiter] = None,
        rate_limit_key: str = "refresh",
    ) -> DispatchOutcome:
        """OUT-OF-BAND on-demand dispatch (C8 AC5, ADR-0017/0018): returns
        immediately after SUBMITTING a run to this scheduler's dedicated
        background executor -- never runs `enqueue_run` inline on the
        calling thread, and never awaits completion before returning. This
        is the primitive a FUTURE W3 `POST /api/refresh` handler calls
        (build not included here -- C8 owns the primitive, W3 owns the HTTP
        route); it is equally usable today by tests/ops tooling that want
        the out-of-band behaviour without an HTTP layer.

        BC7 AC5 (ADR-0031 SS6): `grain` selects which of the two cadences
        this on-demand dispatch targets.
          - `"month"` (default): UNCHANGED pre-BC7 behavior in every
            respect -- `period` defaults to `current_period()`, produced
            via `self._produce_records_factory` (the legacy/combined
            wiring), and this method itself performs NO window bound-check
            (that remains the CALLER's job, e.g. `app/web/refresh.py::
            handle_refresh_request`'s existing `validate_period_within_
            window` call made BEFORE this method is even invoked).
          - `"day"` (NEW): `period` defaults to today (`date.today()`),
            produced via `self._daily_produce_records_factory`, and bound-
            checked HERE against `sweep_days(...)` via `validate_day_
            within_window` -- the day analogue of `validate_period_within_
            window` -- raising `PeriodOutsideWindowError` for a day outside
            the trailing daily-recompute window (mapped by a caller to an
            explicit 400, identically to the existing month case).

        Sequencing, all on THIS method's own (caller) thread, before any
        submission:
          1. `grain` validated, then (for `grain="day"` only) the day-window
             bound-check runs -- BEFORE the rate-limit check, so an
             out-of-window day is rejected synchronously without consuming
             any rate-limit budget or touching the DB/executor at all.
          2. AC4 rate-limit hook: `rate_limiter.allow(rate_limit_key)` (the
             per-call override if supplied, else this scheduler's
             `dispatch_rate_limiter`, else `NoRateLimiter` -- always
             allows). A refusal returns `DispatchOutcome(status=
             "rate_limited", grain=grain)` immediately: no executor
             submission, no DB connection, no advisory-lock attempt.
          3. `period` resolution: the caller's `period`, or the grain's own
             default (`current_period()` for month, `date.today()` for
             day) if omitted. Resolved exactly ONCE here and captured by
             the submitted closure below -- the SAME value is both
             returned to the caller (so a future W3 response can report
             the period actually targeted, ADR-0022) and passed through to
             `enqueue_run`/`run_job` on the background thread. Never two
             independent reads of "now".

        Everything else -- the grain-appropriate `produce_records_factory()`
        call (builds this run's producer closure), `self._conn_factory()`
        (opens the app-owned-datastore connection), the advisory-lock
        acquire/release, and the `enqueue_run`/`run_job` call itself --
        happens INSIDE the closure submitted to `self._dispatch_executor`,
        i.e. on a background executor thread, never on the caller's
        thread. This is what makes "the advisory lock is held by the
        WORKER-SIDE run's connection, never a client-facing request
        connection" (AC5) true by construction, not by convention: a
        client-facing caller's thread never opens the connection that
        acquires the lock.
        """
        if grain not in ("day", "month"):
            raise ValueError(f"grain must be 'day' or 'month', got {grain!r}")

        if grain == "day":
            resolved_period = period or date.today()
            validate_day_within_window(resolved_period)
        else:
            resolved_period = period or current_period()

        limiter = rate_limiter if rate_limiter is not None else self._dispatch_rate_limiter
        if not limiter.allow(rate_limit_key):
            logger.info(
                "scheduler.dispatch_refresh.rate_limited triggered_by=%s rate_limit_key=%s grain=%s",
                triggered_by, rate_limit_key, grain,
            )
            return DispatchOutcome(status="rate_limited", grain=grain)

        produce_records_factory = (
            self._daily_produce_records_factory if grain == "day" else self._produce_records_factory
        )

        def _run_out_of_band() -> EnqueueOutcome:
            return enqueue_run(
                trigger="manual",
                triggered_by=triggered_by,
                period=resolved_period,
                grain=grain,
                produce_records=produce_records_factory(),
                conn_factory=self._conn_factory,
            )

        future = self._dispatch_executor.submit(_run_out_of_band)

        def _record_history(fut: "Future") -> None:
            # enqueue_run itself never lets an exception escape (it converts
            # every failure into EnqueueOutcome(status="failed")); this is a
            # defensive backstop only, so a truly unexpected exception (e.g.
            # a bug in produce_records_factory() construction itself, which
            # runs inside the closure above, before enqueue_run's own
            # try/except) is logged instead of silently vanishing into an
            # unobserved Future.
            try:
                self.run_history.append(fut.result())
            except Exception:  # noqa: BLE001 - last-resort observability only
                logger.exception("scheduler.dispatch_refresh.background_run_raised_unexpectedly")

        future.add_done_callback(_record_history)
        logger.info(
            "scheduler.dispatch_refresh.dispatched triggered_by=%s period=%s grain=%s",
            triggered_by, resolved_period, grain,
        )
        return DispatchOutcome(status="dispatched", period=resolved_period, future=future, grain=grain)

    def shutdown(self, wait: bool = True) -> None:
        """Shut down BOTH the APScheduler cadence timer (if `start()` was
        ever called) and the C8 AC5 dispatch executor.

        `dispatch_refresh` is usable without ever calling `start()` (a pure
        on-demand dispatcher, e.g. a test or an ops tool that never wants
        the 6h cadence) -- APScheduler's own `.shutdown()` raises
        `SchedulerNotRunningError` if `.start()` was never called, so guard
        on `self._scheduler.state` rather than assume `start()` preceded
        this call. The dispatch executor has no such precondition and is
        always safe to shut down.
        """
        from apscheduler.schedulers.base import STATE_STOPPED

        if self._scheduler.state != STATE_STOPPED:
            self._scheduler.shutdown(wait=wait)
        self._dispatch_executor.shutdown(wait=wait)

    @property
    def next_run_time(self):
        job = self._scheduler.get_job(RECOMPUTE_JOB_ID)
        return job.next_run_time if job else None
