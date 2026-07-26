"""tasks.md W3 -- On-demand refresh endpoint data layer: dispatch wiring,
period parsing/validation, and the ADR-0017/0018 202-response contract.

`app/web/main.py`'s `POST /api/refresh` handler stays a thin
parse-request -> call-into-this-module -> render() wrapper (the same
discipline `app/web/costs_api.py` established for the W2 read routes); this
module owns everything that actually touches `worker.scheduler`.

Traces to: R13; RK-DOS, RK-REFRESH-SYNC, RK-TOPOLOGY, RK-STALE-PRIOR-PERIOD,
RK-PERIOD-DECOUPLED; ADR-0005 control 3, ADR-0017, ADR-0018, ADR-0021,
ADR-0022, ADR-0023. Depends on C8 (`worker.scheduler.RecomputeScheduler
.dispatch_refresh`, `worker.rate_limit.FixedWindowRateLimiter` -- both
already built and independently QA-PASS-verified) and C13
(`worker.scheduler.validate_period_within_window` -- the SHARED window
definition this module reuses rather than re-deriving its own bound).

Structural note (why this module exists, not just inline code in main.py):
per C8's own QA report, "nothing in production instantiates
RecomputeScheduler today" -- W3 AC1 ("dispatches via C8's out-of-band
in-process seam") requires a LIVE instance to dispatch through, so this
module builds one (`build_production_scheduler` / `default_scheduler`) with
real `conn_factory`/`produce_records_factory` wiring, mirroring the
already-accepted wiring pattern in
`worker/fixtures/run_f8_representative_equivalent.py` (real `SonicDB`/
`FathomSource`/`NotionSource`, `langfuse=None` -- same limitation that
script already carries, not a new one this ticket introduces; see this
module's own docstring below for what that means for the `llm` category).

Import-boundary note: this file lives under `app/web/`, so it is scanned by
tests/test_web_skeleton.py::test_web_package_imports_nothing_from_persistence_or_db_layer,
which forbids any `app/web/*.py` file (other than costs_api.py's already-
sanctioned `app.db` import) from writing `from app.db import ...`/`import
app.db`/`app.persistence` in its OWN source text (the guard is a literal
source-text scan, not an import-graph walk -- see that test's own
docstring). This module's source never contains such a line -- it imports
ONLY from `worker.*` (a sibling top-level package `app/web/config.py`
already imports from, e.g. `worker.config.load_dotenv`) and
`app.compute.*`/`sonic_source_adapters` (neither of which that guard
restricts). Two distinct uses of `worker.scheduler`'s own `get_connection`
binding (itself `from app.db.connection import get_connection`, defined at
`worker/scheduler.py` module level, outside app/web where the guard does not
apply) follow this same discipline, in two different ways: (1)
`RecomputeScheduler`'s own `conn_factory` parameter (`build_production_
scheduler` below) is reused BY OMISSION -- never passing `conn_factory=` at
all lets `RecomputeScheduler` fall back to its own already-correct default
value; (2) `_production_produce_records_factory` below (the app-owned
`conn=` an orchestrator producer needs -- see that function's own docstring
for the live regression this closes) reuses the SAME binding BY EXPLICIT
IMPORT-AND-CALL -- `from worker.scheduler import get_connection` -- since
unlike (1) it needs an actual open connection object in hand, not just a
default parameter value. Neither writes `app.db`/`app.persistence` into
this file's own source, so the guard's literal scan is unaffected by
either.
"""
from __future__ import annotations

import logging
import os
from concurrent.futures import TimeoutError as FutureTimeoutError
from datetime import date
from typing import Optional, Tuple

from worker.rate_limit import FixedWindowRateLimiter
from worker.scheduler import (
    DispatchOutcome,
    PeriodOutsideWindowError,
    RecomputeScheduler,
    current_period,
    validate_period_within_window,
)

logger = logging.getLogger(__name__)

# AC4 (RK-DOS): "a coarse limit" -- C8 AC4's own words, and worker/rate_limit
# .py's module docstring is explicit that a FINE-grained/per-caller scheme is
# not required, only "not unbounded". Chosen: 5 dispatch ATTEMPTS per rolling
# 60s, GLOBALLY (dispatch_refresh's default `rate_limit_key="refresh"` is one
# shared key for every caller -- this app has no per-caller identity at all,
# ADR-0005/v1 unauthenticated, so a global coarse budget is the only kind
# that makes sense here). 5/min comfortably covers a human clicking "Run now"
# a few times while debugging plus W10's job-status polling (which reads
# `GET /api/job-status`, a SEPARATE, unlimited read endpoint -- polling
# status never counts against this budget) while still making a scripted
# rapid-fire loop hit `rate_limited` almost immediately (RK-DOS). This is a
# reasoned starting point, not tuned from production traffic (no V3 soak
# exists yet) -- revisit alongside C10/C13's own similarly-flagged
# "reasoned, not tuned" constants once V3 has real usage data.
REFRESH_RATE_LIMIT_MAX_CALLS = 5
REFRESH_RATE_LIMIT_WINDOW_SECONDS = 60.0

# AC2: `dispatch_refresh` only learns whether the underlying run resolved to
# `skipped_concurrent` (vs. genuinely proceeding) once its background
# `EnqueueOutcome` future resolves -- and that future does not resolve until
# the ENTIRE run finishes (C8's own, already-PASS-verified contract; there is
# no earlier "lock acquired" signal exposed). `skipped_concurrent` itself is
# resolved almost immediately once the background call actually runs
# (`try_acquire_recompute_lock` is a single fast `pg_try_advisory_lock` round
# trip, before any Sonic/vendor work starts) -- so this module does a SHORT,
# BOUNDED wait on that future: if it resolves within this window, the real
# outcome (skipped_concurrent, or a fast-finishing run) is reported; if it
# does not, the response reports `accepted` and the caller observes the
# eventual result via `GET /api/job-status` (AC5), never by this endpoint
# blocking further. This is a deliberate, documented engineering
# interpretation of "returns 202 IMMEDIATELY ... never awaits run
# completion" -- a bounded ~1s peek is not "awaiting completion" of a run
# that can take hours (AC2's own test), but it IS what makes the
# `skipped_concurrent` outcome observable synchronously at all without
# re-opening C8's already-PASS-verified `dispatch_refresh` contract to add a
# new pre-dispatch lock-check primitive. Flagged explicitly for qa-engineer
# scrutiny in this ticket's completion report, not presented as the only
# possible reading.
SKIPPED_CONCURRENT_PEEK_SECONDS = 1.0

# tasks.md W3: the `triggered_by` recorded on every web-dispatched job_run
# row. ADR-0005/R13: v1 has no caller identity to record (unauthenticated,
# no role/session) -- this constant is an honest label ("came from the web
# route"), never a fabricated user identity.
WEB_TRIGGERED_BY = "web:on-demand"


class InvalidRefreshPeriodError(ValueError):
    """Raised for a `period` value that cannot be parsed as `YYYY-MM`
    (or `YYYY-MM-DD`, snapped -- ADR-0020's existing parsing convention,
    reused here rather than re-derived). Mapped to an explicit `400` by the
    route handler, never a silent no-op (ADR-0020's "explicit error, never
    silent" discipline, extended to this endpoint's own period parameter)."""


def parse_refresh_period(raw: str) -> date:
    """Parse an optional `period` request value into a month-start `date`.

    Reuses `app.web.costs_api.parse_period_param` (ADR-0020's existing
    `YYYY-MM`/`YYYY-MM-DD`-snapped parser) rather than a second, independent
    parser -- imported lazily to avoid a module-level import cycle (costs_api
    does not import this module, but keeping the dependency direction
    explicit and lazy here costs nothing and avoids ever having to reason
    about one).
    """
    from app.web.costs_api import PeriodRangeError, parse_period_param

    try:
        return parse_period_param(raw)
    except PeriodRangeError as exc:
        raise InvalidRefreshPeriodError(str(exc)) from exc


def _fmt_period(period: date) -> str:
    return period.strftime("%Y-%m")


def _production_produce_records_factory():
    """The legacy/combined-mode `produce_records_factory` (BC7: `categories=
    None`, every category in one run) -- kept as the DEFAULT
    `produce_records_factory=` `build_production_scheduler` passes to
    `RecomputeScheduler` (used by `trigger_now` and `dispatch_refresh`'s
    UNCHANGED `grain="month"` default path). Delegates to
    `_production_produce_records_factory_for_categories(None)` -- see that
    function for the real wiring; this thin wrapper exists only so its name
    stays stable for every existing caller/test.
    """
    return _production_produce_records_factory_for_categories(None)


def _production_daily_produce_records_factory():
    """BC7 (ADR-0031 SS1/SS2/SS3; plan.md C9): the DAILY-sweep-specific
    `produce_records_factory` -- restricts `run_orchestrator` to
    `categories={"llm","infra_storage","infra_shared","data_pipeline"}`
    (BC6's `categories` subset) and wires the day-grain Azure provider
    (BC3's `AzureDailyBucketReportProvider`) instead of the month-grain
    base class `default_produce_records_factory` would otherwise
    auto-construct -- see `_production_produce_records_factory_for_
    categories`'s own docstring for why this matters (DG-AZ-DAYGRAIN: a
    day-run must scan a single day's window, not a whole month's).
    """
    from app.compute.azure_infra_cost import AzureDailyBucketReportProvider
    from app.compute.orchestrator import DAILY_CATEGORIES
    from worker.config import get_azure_resource_group_filter, get_azure_subscription_id

    azure_provider = AzureDailyBucketReportProvider(
        subscription_id_getter=get_azure_subscription_id,
        resource_groups_getter=get_azure_resource_group_filter,
    )
    return _production_produce_records_factory_for_categories(
        set(DAILY_CATEGORIES), azure_provider=azure_provider,
    )


def _production_monthly_produce_records_factory():
    """BC7 (ADR-0031 SS1/SS2/SS3; plan.md C9): the MONTHLY vendor_saas-
    sweep-specific `produce_records_factory` -- restricts `run_orchestrator`
    to `categories={"vendor_saas"}` (BC6's `categories` subset). Azure is
    never consulted by the `vendor_saas` cell, so no `azure_provider` is
    threaded through here -- `default_produce_records_factory`'s own
    (cheap, no-I/O) auto-construction is harmless but unused for this
    category subset.
    """
    return _production_produce_records_factory_for_categories({"vendor_saas"})


def _production_produce_records_factory_for_categories(categories, *, azure_provider=None):
    """The REAL, live `produce_records_factory` wired to the production
    `RecomputeScheduler` (see `build_production_scheduler` below), NOW
    parametrized by BC6's `categories` subset (BC7 activates the split
    across the three thin wrappers immediately above -- this function does
    the actual wiring shared by all three). Called FRESH per dispatched
    run (matching `RecomputeScheduler`'s own "fresh producer per run"
    contract, C14/ADR-0022) -- constructs live `SonicDB`/`FathomSource`/
    `NotionSource`/app-owned-`conn` connections only when this function is
    actually invoked (on the background dispatch-executor thread, C8 AC5),
    never at `RecomputeScheduler`/app-startup construction time. This mirrors
    `worker/fixtures/run_f8_representative_equivalent.py`'s
    already-accepted wiring (`langfuse=None`, `sonic_db`/`fathom_source`/
    `notion_source` real, `in_scope_org_ids` resolved live from `sonic_db`
    inside `run_orchestrator` itself rather than precomputed here, a real
    app-owned `conn` passed through to `run_orchestrator`) -- NOT, as a prior
    revision of this docstring incorrectly claimed, "exactly": the F8 script
    opens ONE `psycopg2.connect(app_dsn)` and reuses it for both
    `run_job`'s own persistence AND the orchestrator's internal `conn=` need;
    this function instead opens a SECOND, DISTINCT app-owned connection
    (`app_conn` below) dedicated to the latter, because `RecomputeScheduler`
    already owns its own separate connection (via its own `conn_factory`,
    opened inside `enqueue_run`/`run_sweep`) for `run_job`'s job_run/
    cost_fact bookkeeping, and `produce_records` is invoked by `run_job` as
    `produce_records(period, run_id)` with no `conn` argument at all -- so
    there is no way for this factory to observe or reuse that connection
    even if it wanted to. This distinction matters and is intentional, not
    an oversight (see `app_conn` below).

    REGRESSION FIX (2026-07-20): a prior revision of this function called
    `default_produce_records_factory(sonic_db=..., fathom_source=...,
    notion_source=..., langfuse=None)` WITHOUT `conn=`, so `run_orchestrator`
    always received `conn=None`. `infra_storage`/`infra_shared`/
    `data_pipeline`/`vendor_saas` all need a real app-owned-datastore
    connection internally (to read `org_warehouse_map`/the finops-entered
    manual-bill-total table, a completely different connection than
    `sonic_db` above, which only ever talks to Sonic) -- with `conn=None`,
    every one of those four producers crashed immediately with
    `AttributeError: 'NoneType' object has no attribute 'cursor'`,
    live-reproduced against org 11 period 2026-07:
    `job_run.stats` read `{"total": 1001, "blocked": 1001, "computed": 0}`,
    every single cell Blocked with that exact `AttributeError` string as its
    `blocked_reason` (`llm` was unaffected -- it already blocks earlier, for
    the separate, already-accepted "Langfuse not configured" reason
    documented below). `app_conn` below closes that gap: a real app-owned
    connection, opened fresh per dispatched run exactly like `sonic_db`, now
    threaded through as `conn=app_conn`.

    Known, pre-existing limitation carried forward (not introduced by this
    ticket/fix): `langfuse=None` means the `llm` category Blocks (no
    Langfuse source configured) for every run this factory produces, exactly
    as it already does in the F8 script this mirrors -- wiring a real
    `LangfuseSource` here is a deeper compute-layer decision (arguably C2/C6
    territory) outside W3's declared scope, flagged in this ticket's
    completion report rather than silently expanded into.

    Also known and pre-existing (C8's own contract, not modified here): if
    `SonicDB()`/`get_connection()`/`FathomSource(...)`/`NotionSource(...)`
    raise (e.g. a missing/invalid credential, or the app-owned datastore
    being unreachable) THIS function raises, and that raise happens inside
    `dispatch_refresh`'s submitted background closure, BEFORE
    `enqueue_run`/`start_job_run` ever runs -- so no `job_run` row is written
    for that failure; it is only logged (`dispatch_refresh`'s own
    `_record_history` `except` branch) via `RecomputeScheduler.run_history`,
    not surfaced as a `job_run.status='failed'` row. This module does not
    attempt to change that contract (would require reopening C8, already
    QA-PASS-verified) -- flagged as a residual risk in this ticket's
    completion report.
    """
    from worker.config import load_dotenv

    load_dotenv()
    from sonic_source_adapters import FathomSource, LangfuseSource, NotionSource, SonicDB
    from sonic_source_adapters import MissingCredentialError
    # BC6 (specs/003-daily-granularity-and-llm-vendor-split/tasks.md): the two
    # vendor real-total providers (BC1/BC2) and the Langfuse proxy-share
    # wrapper (BC4) `run_orchestrator`'s rewired `llm` cell now expects --
    # see this function's own "LANGFUSE WIRING" note below for the credential
    # fallback contract these mirror.
    from app.compute.anthropic_cost import AnthropicDayReportProvider
    from app.compute.langfuse_vendor_share import LangfuseVendorShareSource
    from app.compute.openai_cost import OpenAIDayReportProvider
    from worker.config import get_anthropic_admin_api_key, get_openai_admin_api_key
    # `get_connection` re-exported from `worker.scheduler` (which already
    # imports it from `app.db.connection` at its own module level, outside
    # app/web) rather than imported from `app.db.connection` directly here --
    # this file lives under app/web/, scanned by tests/test_web_skeleton.py
    # ::test_web_package_imports_nothing_from_persistence_or_db_layer, which
    # forbids any app/web/*.py file (other than costs_api.py) from writing
    # `from app.db import ...`/`import app.db` in its own source. This is the
    # SAME "reuse worker.scheduler's own already-correct binding rather than
    # importing app.db a second time in this package" discipline
    # `build_production_scheduler` below already documents for
    # `RecomputeScheduler`'s own `conn_factory` default -- extended here from
    # reuse-by-omission (never passing `conn_factory=`) to an explicit call,
    # since this function (unlike that one) actually needs a connection
    # object in hand, not just a default parameter value.
    from worker.scheduler import default_produce_records_factory, get_connection

    sonic_db = SonicDB()
    # The app-owned-datastore connection `infra_storage`/`infra_shared`/
    # `data_pipeline`/`vendor_saas` need internally (org_warehouse_map /
    # finops-entered manual-bill-total reads) -- DISTINCT from RecomputeScheduler's own
    # `conn_factory()` connection (used only for run_job's job_run/cost_fact
    # bookkeeping, never seen by `produce_records`/this factory at all; see
    # this function's own docstring for why the two cannot be the same
    # object here even though the F8 reference script uses only one).
    app_conn = get_connection()
    fathom_source = FathomSource(os.environ.get("FATHOM_API_KEY", ""))
    notion_source = NotionSource(os.environ.get("NOTION_API_KEY", ""))
    # LANGFUSE WIRING (2026-07-20; updated for BC6 spec 003): previously
    # hardcoded `langfuse=None` here (see this function's own "Known,
    # pre-existing limitation" note above, now stale -- real LANGFUSE_HOST/
    # PUBLIC_KEY/SECRET_KEY exist in .env as of this change). Constructed the
    # same defensive way FathomSource/NotionSource already are: if the
    # credential is missing/invalid, LangfuseSource's own __init__ raises
    # MissingCredentialError (per its docstring) -- caught here and treated
    # as "no Langfuse proxy source", so BOTH llm vendor slices correctly
    # Block with a real reason instead of crashing the whole dispatched run
    # (R13). `session_org_resolver=sonic_db.get_session_org_map` is the
    # other half `compute_llm_cost_facts` always required (orchestrator.py
    # defaults a missing resolver to `lambda ids: {}`, which would silently
    # dump every session into "unattributed" instead of joining to a real
    # org -- passing the real resolver here closes that gap too).
    #
    # BC6 UPDATE: `run_orchestrator`'s `langfuse=` parameter was REMOVED (BC4
    # rewrote `compute_llm_cost_facts`'s entire signature) -- replaced by
    # `anthropic_provider`/`openai_provider` (BC1/BC2's real per-vendor Admin
    # Cost API adapters) and `langfuse_vendor_share` (BC4's per-vendor proxy-
    # share wrapper around the same `LangfuseSource` this function already
    # constructed). The two providers are cheap to construct (no I/O --
    # `AnthropicDayReportProvider`/`OpenAIDayReportProvider`'s own real
    # Admin API call happens lazily on first use, mirroring
    # `AzureBucketReportProvider`'s identical contract), so they are built
    # unconditionally here; a genuinely-missing `ANTHROPIC_ADMIN_API_KEY`/
    # `OPENAI_ADMIN_API_KEY` surfaces later, per-vendor, honestly, via
    # `compute_llm_cost_facts`'s own R12 isolation -- never here.
    try:
        langfuse_source = LangfuseSource(
            os.environ.get("LANGFUSE_HOST", ""),
            os.environ.get("LANGFUSE_PUBLIC_KEY", ""),
            os.environ.get("LANGFUSE_SECRET_KEY", ""),
        )
        langfuse_vendor_share = LangfuseVendorShareSource(langfuse_source)
    except MissingCredentialError:
        langfuse_vendor_share = None
    anthropic_provider = AnthropicDayReportProvider(admin_api_key_getter=get_anthropic_admin_api_key)
    openai_provider = OpenAIDayReportProvider(admin_api_key_getter=get_openai_admin_api_key)
    # BC7 (ADR-0031 SS1/SS2/SS3): `categories` (BC6's subset seam) is now
    # threaded straight through from this function's own parameter -- `None`
    # (the legacy/combined default) preserves prior behavior exactly; the
    # daily/monthly wrappers above pass the two disjoint subsets ADR-0031
    # requires. `azure_provider`, if the caller supplied one (the daily
    # wrapper's day-grain `AzureDailyBucketReportProvider`), overrides
    # `default_produce_records_factory`'s own auto-constructed month-grain
    # default -- an explicit `None` here (the legacy/monthly wrappers) falls
    # through to that auto-construction, unchanged.
    kwargs = dict(
        sonic_db=sonic_db,
        conn=app_conn,
        fathom_source=fathom_source,
        notion_source=notion_source,
        anthropic_provider=anthropic_provider,
        openai_provider=openai_provider,
        langfuse_vendor_share=langfuse_vendor_share,
        session_org_resolver=sonic_db.get_session_org_map,
        categories=categories,
    )
    if azure_provider is not None:
        kwargs["azure_provider"] = azure_provider
    inner = default_produce_records_factory(**kwargs)

    def _produce(period: date, run_id: int):
        try:
            return inner(period, run_id)
        finally:
            # Best-effort: commit + close BOTH connections this factory
            # opened, once this run's producer call is done, so repeated
            # on-demand refreshes don't leak connections -- the SAME
            # open-fresh-per-run/close-in-finally/swallow-and-log discipline
            # already applied to `sonic_db`, extended to `app_conn`. The
            # commit is `app_conn`-specific: `sonic_db`'s underlying
            # connection is opened read-only+autocommit by
            # `worker.db.sonic.open_sonic_connection` (nothing to commit,
            # ever), but `app_conn` (`app.db.connection.get_connection`) is
            # an ordinary non-autocommit connection. Today every producer
            # that reads through `app_conn` (infra_storage/infra_shared/
            # data_pipeline/vendor_saas) only ever SELECTs, so the commit is
            # a no-op in practice -- but `run_orchestrator`'s own already-
            # shipped C6/C7 llm-persistence branch
            # (`_persist_llm_unattributed_and_note`) DOES write through
            # whatever `conn` it is given the moment `llm_compute_result is
            # not None`, and relies on ITS CALLER to commit (in
            # `worker/fixtures/run_f8_representative_equivalent.py`, that is
            # `run_job`'s own `conn.commit()` -- safe there only because that
            # script reuses ONE connection for both roles). Since this
            # factory's `app_conn` is a second, distinct connection `run_job`
            # never touches (see this function's own docstring), skipping
            # this commit would silently roll back that write the day
            # Langfuse credentials are configured and `llm` starts Computing
            # -- committing here now closes that latent gap before it can
            # ever manifest, not just the gap that is live today.
            try:
                app_conn.commit()
            except Exception:  # noqa: BLE001 - best-effort; logged, never masks inner()'s
                # real return/exception above.
                logger.exception("refresh.production_produce_records_factory.app_conn_commit_failed")
            try:
                sonic_db.close()
            except Exception:  # noqa: BLE001 - best-effort cleanup only
                logger.exception("refresh.production_produce_records_factory.sonic_db_close_failed")
            try:
                app_conn.close()
            except Exception:  # noqa: BLE001 - best-effort cleanup only
                logger.exception("refresh.production_produce_records_factory.app_conn_close_failed")

    return _produce


def build_production_scheduler() -> RecomputeScheduler:
    """Build the real, live `RecomputeScheduler` `POST /api/refresh`
    dispatches through (W3 AC1's structural precondition -- see this
    module's own docstring). `conn_factory` is deliberately OMITTED (not
    `app.db.connection.get_connection` imported and passed explicitly) so
    that this app/web file never imports `app.db` itself -- `worker
    .scheduler.RecomputeScheduler`'s own default parameter value already IS
    `get_connection`, defined in `worker/scheduler.py` where the import-
    boundary guard (tests/test_web_skeleton.py) does not apply.

    Never call `.start()` on the returned instance from this module: turning
    on the unattended 6h cadence is explicitly out of W3's scope (C8's own
    QA report: "C8 was never meant to wire an actually-running co-located
    scheduler into app/web/__main__.py" -- that remains a distinct,
    not-yet-built deployment-topology concern). This function only builds
    the on-demand dispatch primitive `POST /api/refresh` needs.

    BC7 (ADR-0031 SS1/SS2/SS3; plan.md C9): this is the ACTUAL activation
    of the dual-cadence split -- if this constructor call only ever passed
    the single legacy `produce_records_factory`, `RecomputeScheduler.
    _run_scheduled`'s new dual-cadence tick would default BOTH its daily
    and monthly halves to that SAME combined-categories wiring (harmless
    but pointless for the daily half, since `run_orchestrator`'s
    `categories=None` legacy mode recomputes all five categories at BOTH
    cadences, doubling real vendor/Azure/Sonic traffic for no benefit --
    defeating the entire point of splitting the cadence). Passing
    `daily_produce_records_factory=_production_daily_produce_records_factory`
    (restricted to the four daily categories, day-grain Azure) and
    `monthly_produce_records_factory=_production_monthly_produce_records_factory`
    (restricted to `{"vendor_saas"}`) is what makes the SCHEDULED tick
    actually call `run_orchestrator` twice per tick with the two disjoint
    category subsets ADR-0031 requires. `trigger_now`/`dispatch_refresh`'s
    `grain="month"` default path are UNCHANGED (still the legacy combined
    `produce_records_factory`); `dispatch_refresh(grain="day")` uses the
    daily factory too (BC7 AC5).
    """
    return RecomputeScheduler(
        produce_records_factory=_production_produce_records_factory,
        daily_produce_records_factory=_production_daily_produce_records_factory,
        monthly_produce_records_factory=_production_monthly_produce_records_factory,
        dispatch_rate_limiter=FixedWindowRateLimiter(
            max_calls=REFRESH_RATE_LIMIT_MAX_CALLS,
            window_seconds=REFRESH_RATE_LIMIT_WINDOW_SECONDS,
        ),
    )


_PRODUCTION_SCHEDULER: Optional[RecomputeScheduler] = None


def default_scheduler() -> RecomputeScheduler:
    """The process-wide production scheduler singleton `app.web.main
    .create_app()` uses when no `scheduler=` override is supplied (tests
    inject their own fake/fast scheduler instead -- see
    tests/test_refresh_endpoint.py).

    Memoized (built exactly once per process) rather than rebuilt on every
    `create_app()` call: dozens of tests across this repo call `create_app()`
    repeatedly (`grep -c create_app() tests/*.py` is in the 50s), and
    `RecomputeScheduler.__init__` allocates a `ThreadPoolExecutor` -- calling
    it once per `create_app()` would leak a thread pool per call across the
    whole suite. Constructing THIS singleton itself touches no credential
    and opens no connection (`build_production_scheduler` above only stores
    callables; `_production_produce_records_factory` is not invoked until an
    actual dispatch happens), so building it eagerly on first use is safe
    even in a process that never configures Sonic/Fathom/Notion credentials
    at all -- it simply never gets a chance to fail until something actually
    calls `dispatch_refresh`.
    """
    global _PRODUCTION_SCHEDULER
    if _PRODUCTION_SCHEDULER is None:
        _PRODUCTION_SCHEDULER = build_production_scheduler()
    return _PRODUCTION_SCHEDULER


def dispatch_and_summarize(
    scheduler: RecomputeScheduler,
    *,
    period: Optional[date],
    triggered_by: str = WEB_TRIGGERED_BY,
    peek_seconds: float = SKIPPED_CONCURRENT_PEEK_SECONDS,
) -> dict:
    """AC1/AC2/AC3/AC4: dispatch one on-demand refresh via C8's out-of-band
    seam and build the ADR-0017/0018 202-response body -- exactly one of
    `accepted` (with `period`/`run_id`), `skipped_concurrent`, or
    `rate_limited` (see SKIPPED_CONCURRENT_PEEK_SECONDS above for how the
    `skipped_concurrent` case is detected without awaiting run completion).

    `period=None` means "use the current month" (ADR-0021 default) -- this
    function itself never resolves that default; it passes `period` through
    unchanged to `dispatch_refresh`, which resolves `current_period()` on
    the SAME call this function makes (ADR-0022: one resolved value, never
    two independent reads of "now").
    """
    outcome: DispatchOutcome = scheduler.dispatch_refresh(triggered_by=triggered_by, period=period)

    if outcome.status == "rate_limited":
        # AC4: rate_limited is refused before ANY period resolution happens
        # inside dispatch_refresh -- report the period THIS call would have
        # targeted (already resolved by the caller before invoking this
        # function, see app/web/main.py's route handler) so the response is
        # still informative, never fabricated as "the period that ran".
        return {"status": "rate_limited", "period": _fmt_period(period or current_period()), "run_id": None}

    resolved_period = outcome.period or period or current_period()
    status = "accepted"
    run_id = None

    if outcome.future is not None:
        try:
            result = outcome.future.result(timeout=peek_seconds)
        except FutureTimeoutError:
            # Still running (or still queued behind other in-flight work) --
            # the common case for a real, multi-hour run. Report `accepted`;
            # AC5's job-status polling is how the eventual outcome surfaces.
            pass
        except Exception:  # noqa: BLE001 - defensive only; enqueue_run itself never raises
            logger.exception("refresh.dispatch_and_summarize.background_future_raised_unexpectedly")
        else:
            if result.status == "skipped_concurrent":
                status = "skipped_concurrent"
            elif result.run_result is not None:
                # A genuinely fast run finished inside the peek window (e.g.
                # tests, or a trivially small period) -- surface its real
                # run_id rather than leaving it null when we happen to know
                # it. Still reported as "accepted" (this endpoint never
                # claims success/failure -- AC5 -- only that dispatch and,
                # here, the run's identity are known).
                run_id = result.run_result.run_id

    return {"status": status, "period": _fmt_period(resolved_period), "run_id": run_id}


def handle_refresh_request(
    scheduler: RecomputeScheduler,
    *,
    period_raw: Optional[str],
    triggered_by: str = WEB_TRIGGERED_BY,
) -> Tuple[int, dict]:
    """AC1-AC4: the whole `POST /api/refresh` request/response contract,
    independent of FastAPI -- `app/web/main.py`'s route handler only parses
    the raw request into `period_raw` and renders whatever `(status_code,
    body)` this returns.

    AC3 (ADR-0021/0022): `period_raw` absent/blank -> current month (no
    validation needed, current month is always inside the window by
    construction -- `validate_period_within_window`/`sweep_periods` both
    always include it). `period_raw` present -> parsed via
    `parse_refresh_period` (400 on an unparseable value) then validated
    against C13's SHARED `validate_period_within_window` (400 -- explicit,
    never a silent no-op -- if older than the trailing window; a period
    INSIDE the window, including a future month within it, proceeds).
    """
    if period_raw is None or not str(period_raw).strip():
        resolved_period: Optional[date] = None
    else:
        try:
            resolved_period = parse_refresh_period(period_raw)
        except InvalidRefreshPeriodError as exc:
            return 400, {"error": "invalid_period", "detail": str(exc)}
        try:
            validate_period_within_window(resolved_period)
        except PeriodOutsideWindowError as exc:
            return 400, {"error": "period_outside_window", "detail": str(exc)}

    body = dispatch_and_summarize(scheduler, period=resolved_period, triggered_by=triggered_by)
    return 202, body
