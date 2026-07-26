"""tasks.md W2 -- Read API data layer: costs, org-detail, gaps,
allocation-rules, job-status.

This module owns the SQL-reading and shape-building logic behind the five
new `/api/*` routes `app/web/main.py` wires up; the route handlers
themselves stay thin (parse request -> call one function here -> `render`).
Keeping the data-computation in one place per view is this ticket's answer
to AC1's "R18 parity" requirement: there is exactly ONE function that knows
how to build "the costs view's data", and the `/api/costs` handler is its
only caller today. W5 (Totals view UI) does not exist yet in this repo (see
tasks.md's live status table), so there is no second, independently-written
HTML-rendering implementation to compare against for a literal "JSON
matches the already-built HTML" test -- when W5/W6/W7/W8 land, the honest
way to keep them in parity is for their handlers to call these same
functions rather than re-deriving the SQL, and that is documented here as
the intended reuse point. This is a scope call flagged explicitly for
qa-engineer/product-owner, not a silent reinterpretation of AC1 (see this
ticket's completion report).

Contracts this module builds against (see the ADRs cited inline):
  - ADR-0007 -- computed / blocked / not_yet_run are three distinct, never-
    conflated states; a delta with a blocked/not_yet_run operand renders its
    own non-numeric `delta_state`, never computed against an implicit 0.
  - ADR-0004 / ADR-0009 -- `pool_degraded` is carried on every pooled cell
    (storage, shared-infra, data-pipeline, and the two vendor word-count
    pools).
  - ADR-0010 -- the vendor/SaaS composite cell exposes `blocked_slices` and
    `degraded_slices` as separate arrays, never a single combined status.
  - ADR-0012 / ADR-0015 (DG-ZEROBILL-AUDIT, resolved) -- no bill-total /
    measured-pool-total field is added anywhere in this module's output.
  - ADR-0020 (EXTENDED by tasks.md BW1, spec 003, ADR-0031/ADR-0033) -- see
    the "BW1" section immediately below for the amended read-API contract.
    ADR-0020's original month-granular contract is preserved UNCHANGED for
    any caller that does not opt into day grain (e.g. `app/web/refresh.py`'s
    still-monthly `POST /api/refresh` period trigger, ADR-0021/0023 --
    day-grain refresh triggering is BC7's future job, not this one's).
  - ADR-0027 -- the two R5-excluded orgs are matched by Sonic domain, at
    WRITE time (C1/C6, already PASS-verified) -- they structurally never
    appear in `cost_fact`/`org_warehouse_map`. This module never talks to
    Sonic; it only needs to tell "excluded or never-valid" (no row anywhere
    in the app-owned DB) apart from "in-scope, just not computed yet" (a
    recognized org with no rows in the requested range) -- see
    `org_is_known` below.
  - ADR-0016 / ADR-0023 §3 -- `GET /api/job-status` selects the NEWEST
    `job_run` row and renders it per ADR-0016's `succeeded`/`failed`/
    `running` vocabulary.

BW1 (tasks.md, spec 003 R5/R6/R14/R18; plan.md C7; design.md §2/§5, the
ux-designer's resolution of OQ-A5; ADR-0031/ADR-0033) -- mixed-grain read
contract, REWRITING this module's `/api/costs`-family shape:

  - Four categories (`llm`, `infra_storage`, `infra_shared`, `data_pipeline`)
    are now DAY-grain (ADR-0031). `vendor_saas` stays PERMANENTLY month-grain
    (R8, sponsor carve-out, unchanged by this ticket). A single request's
    `from_period`/`to_period` therefore drives TWO independent series, never
    one: a `day_series` for the four, and a `month_series` of every calendar
    month the day range touches, for `vendor_saas` (design.md §2/§5's
    explicit resolution of OQ-A5: vendor_saas's monthly figure is NEVER
    split/interpolated/repeated into a per-day value -- it renders once per
    calendar month it has a row for, always labeled with that month, always
    in a slot structurally distinct from the four daily figures).
  - `parse_period_param` no longer snaps a full `YYYY-MM-DD` value to its
    enclosing month for THIS module's own day-grain range resolution
    (`validate_and_resolve_range` calls it with `snap_to_month=False`) --
    but the parameter DEFAULTS to the OLD snap-to-month behavior
    (`snap_to_month=True`) so `app/web/refresh.py`'s unrelated, still-
    monthly `POST /api/refresh` period trigger (which reuses this exact
    function, ADR-0021/0023) is not silently broken by this ticket: that
    endpoint's `validate_period_within_window` (`worker/scheduler.py`)
    does an EXACT equality check against a list of month-start dates, so an
    un-snapped day value would wrongly 400 a legitimate in-window request.
    This split-by-default is a considered, explicit deviation from a
    literal "the function no longer snaps, period" reading of tasks.md
    AC1 -- flagged in this ticket's completion report as a real
    cross-module conflict discovered while implementing, not invented
    scope creep.
  - `fmt_period(d, grain="month")` renders `YYYY-MM` (default, month grain --
    EVERY pre-existing single-arg call site, e.g. `totals_render.py`/
    `org_render.py`/`gaps_render.py`, keeps working unchanged) or
    `YYYY-MM-DD` (`grain="day"`) for the four daily categories.
  - `_delta_cell` itself is UNCHANGED (it is already grain-agnostic: it only
    ever compares two already-built cells). What changes is which pairs of
    cells get compared: `_daily_deltas` builds day-over-day pairs for the
    four; `_vendor_saas_deltas` builds a SEPARATE month-over-month series
    for vendor_saas from its own per-month fact array -- the two series
    never mix, and vendor_saas never gets a fabricated day-over-day number.
  - `vendor_saas` is returned as an ARRAY of per-month facts
    (`[{"period": "2026-06", "cell": {...}}, ...]`), one entry per calendar
    month the requested range touches, each independently Computed/Blocked/
    Not-yet-run -- never a single value, never day-split/interpolated
    (design.md §5's explicit, load-bearing resolution of OQ-A5).
  - `llm` is returned as a two-slice composite (openai/anthropic) via the
    SAME `_vendor_composite_cell` `vendor_saas` already used for its
    3-vendor case (ADR-0010), generalized to iterate whichever vendor keys
    the caller's `slice_rows` dict actually has -- no signature change, no
    hardcoded vendor list inside the function itself, so it serves both the
    3-vendor `vendor_saas` composite and the 2-vendor `llm` composite
    (ADR-0033 §1).
  - ADR-0033's own Consequences section flags a genuine mixed-shape read:
    pre-cutover `llm` `cost_fact` rows carry `vendor_slice=NULL` (the
    pre-ADR-0033 "llm is a single NULL-slice aggregate" shape) and coexist
    with post-cutover two-slice day rows (the migration's `NOT VALID` CHECK
    deliberately grandfathers them in, never rejecting or modifying them).
    This module treats a NULL-slice historical `llm` row as an EXPLICIT
    `legacy_aggregate` field alongside the two-slice composite -- never
    silently folded into the openai/anthropic sum, never silently dropped.
  - `unattributed_llm` gains the same treatment: `fetch_unattributed_
    response` is now day-grain and keyed per (period, vendor) -- each period
    cell carries `openai`/`anthropic` sub-cells plus an optional
    `legacy_aggregate` sub-cell for a pre-cutover NULL-vendor row.
  - Default display range (design.md §3 / OQ-B5, RESOLVED): trailing 30 days
    (today back 29 days, inclusive) -- `DEFAULT_RANGE_DAYS` below, a
    DIFFERENT tunable from OQ-B4's scheduler-window day count
    (`worker.config.get_daily_recompute_backfill_days`), exactly as
    `DEFAULT_RANGE_MONTHS` and `RECOMPUTE_BACKFILL_MONTHS` were already two
    independent constants pre-BW1. This supersedes ADR-0020 §5's old
    6-month default for THIS module's `/api/costs`-family default (the old
    `DEFAULT_RANGE_MONTHS` constant is removed as part of this rewrite --
    nothing else in this codebase imports it, confirmed by repo-wide grep).
  - Validation (ADR-0020 §3) is PRESERVED, now operating on days instead of
    month-starts: an inverted range, an unparseable value, or a range wholly
    outside retained history still raises `PeriodRangeError` (mapped to an
    explicit `400`), never a silent empty `200`.
  - Scope note (flagged, not silently absorbed): this ticket (BW1) modifies
    ONLY `app/web/costs_api.py`. `app/web/org_render.py` and
    `app/web/totals_render.py` (BW2's ticket) still consume the OLD
    `fetch_costs_response`/`fetch_org_costs_response` shape (a single
    `periods`/`deltas` series spanning all five categories uniformly) and
    are NOT updated here -- per plan.md, this is a REWRITE of the read
    contract, and BW2 is the sibling ticket that updates the render layer to
    match. Both `/totals` and `/orgs/{org_id}` (HTML AND their JSON envelope,
    which also calls through `totals_render.build_totals_payload`/
    `org_render`) are EXPECTED to error against the new shape until BW2
    lands -- this is the tasks.md dependency graph's own designed
    sequencing (`BW2` depends on `BW1`), not an accidental regression this
    ticket introduced. `GET /api/costs` and `GET /api/costs/{org_id}` (which
    return this module's dict directly, with no render-layer intermediary)
    are unaffected by that gap and exercise the new contract directly. See
    this ticket's completion report for concrete evidence.

BW3 (tasks.md, spec 003 R15/R16/R17, R2's job-status consequence; plan.md C8;
design.md §4/§5; ADR-0031 §4) -- three additions on top of BW1/BW2:

  - `_reap_stale_running_job_runs` CLOSES A GAP BC7 explicitly flagged as
    incomplete (see that ticket's tasks.md notes): BC7 made the
    persistence-layer `app.persistence.job_run.reap_stale_running_runs`
    per-grain-aware (`get_day_grain_job_run_max_age_hours()` for
    `grain='day'` rows, `get_job_run_max_age_hours()` for `grain='month'`
    rows) but this module's own deliberate, manually-kept-in-sync
    reimplementation was never updated to match -- so a hung day-run sat
    un-reaped for up to 5h (the month bound) on THIS read path even though
    the worker-side reaper would have caught it at 1h. Fixed here to apply
    the IDENTICAL per-grain `CASE WHEN grain = 'day' THEN ... ELSE ... END`
    SQL `app.persistence.job_run.reap_stale_running_runs` already uses (read
    directly from that module, not re-derived), so both reapers agree on
    exactly which rows are stale regardless of which one runs first.
  - `fetch_job_status_response` gains a grain-aware payload (R2's own
    job-status consequence; design.md §5; ADR-0031 §4): two new keys,
    `last_daily_run` and `last_monthly_run`, each independently selecting
    the newest `job_run` row of that ONE grain (`grain='day'` /
    `grain='month'` respectively) and rendering it through the same
    succeeded/failed/running/no-run-yet vocabulary as the existing top-level
    fields. This is ADDITIVE, not a replacement: the pre-existing top-level
    fields (`status`/`run_id`/`period`/...) are UNCHANGED -- still "the
    newest `job_run` row of either grain" (ADR-0023 §3's original rule,
    W2 AC8, already PASS and relied on by many existing tests that seed
    `job_run` rows without specifying `grain`, which defaults to `'month'`
    at the DB layer). ADR-0031 §4 itself frames a stronger version of this
    ("the single headline IS the newest grain='day' run") -- deliberately
    NOT applied to these legacy top-level fields here, flagged as a
    considered deviation in this ticket's completion report: redefining what
    "newest" means for the pre-existing fields would silently change the
    meaning of an already-shipped, already-QA-verified contract (W2 AC8/AC9,
    W10 AC1-5) several other tickets and their tests pin down -- a bigger
    blast radius than BW3's own AC text requires. AC3's literal test ("two
    lines... never a single newest-wins status that hides the monthly
    sweep's health") is fully satisfied by the widget reading the two NEW
    grain-scoped blocks instead of the legacy fields -- which is, if
    anything, a cleaner realization of "never newest-wins" than merely
    redefining what counts as newest.
  - `fetch_llm_model_breakdown_response` (NEW): the dashboard-wide (never
    per-org, OQ-A4) per-model LLM breakdown `GET /llm-models` / `GET
    /api/llm-models` (app/web/main.py, app/web/llm_model_render.py) render
    -- reads `llm_model_cost_line`, grouped by vendor, over the SAME
    day-range picker contract (`validate_and_resolve_range` + `day_series`)
    the four daily categories already use (no new range logic invented).
    See that function's own docstring for the R17 reconciliation design
    call (why "vendor real total" is computed as the sum of that vendor's
    OWN `llm_model_cost_line` rows, not cross-checked against `cost_fact`).
"""
from __future__ import annotations

import json
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from typing import Dict, Iterator, List, Optional, Sequence, Set, Tuple

from app.db.connection import get_connection
from app.web import charts
from worker.config import get_day_grain_job_run_max_age_hours, get_job_run_max_age_hours

# BW4 (org-name display ticket, revised): this module's long-standing "raw
# SQL only, never app.persistence" convention (see GENUINE_F3_VERIFIED_BY's
# comment below, and tests/test_web_skeleton.py::
# test_web_package_imports_nothing_from_persistence_or_db_layer) is kept
# INTACT here -- the original BW4 pass imported `app.persistence.org_name.
# get_org_names` directly and punched a one-file allowlist exception for it;
# that was reverted in favor of this module's own independent raw-SQL
# implementation of the identical lookup (same query shape/semantics as
# `app.persistence.org_name.get_org_names`: bulk fetch by a list of org_ids
# against the `org_name` table, returning `{str(org_id): name_or_None}`, an
# org_id never synced simply absent from the dict), matching how every other
# table this module reads (`cost_fact`, `azure_cost_line`, `org_warehouse_
# map`, `allocation_rule`, `job_run`) is already handled -- duplicated, not
# imported, per this module's own convention.
def get_org_names(conn, org_ids) -> Dict[str, Optional[str]]:
    """Bulk org_id -> name lookup for the web layer, read directly against
    `org_name` (populated by `app.compute.org_scope.resolve_in_scope_orgs`'s
    orchestrator-driven sync -- see `app/db/migrations/0013_org_name.sql`).

    Returns a dict keyed by org_id as a string, for exactly the org_ids that
    have a row in `org_name`. An org_id with no row at all (never synced) is
    simply absent from the returned dict -- distinct from a synced-but-
    nameless org, which IS present with value `None`. Either way, callers
    (`totals_render.org_display_label`, `org_render.py`, `main.py`) fall back
    to displaying the bare org_id itself when this dict doesn't map it to a
    non-None name."""
    ids = [int(oid) for oid in org_ids]
    if not ids:
        return {}
    with conn.cursor() as cur:
        cur.execute(
            "SELECT org_id, name FROM org_name WHERE org_id = ANY(%s)",
            (ids,),
        )
        return {str(r[0]): r[1] for r in cur.fetchall()}

# psycopg2's `connection` type only for documentation purposes -- avoided as
# a hard import-time dependency (this module also has to stay importable in
# environments without psycopg2 installed, matching tests/test_t15_
# persistence.py's guarded-import pattern), so callers just pass "a DB-API
# connection" and get one back untyped from `connection()` below.

# The exact `verified_by` string F3's real engineering-verification tool
# (app/cli/verify_org_warehouse_map.py) writes on every genuine population
# pass -- INTENTIONALLY duplicated here (not imported from
# app.persistence.org_warehouse_map.GENUINE_F3_VERIFIED_BY) because this
# module deliberately never imports app.persistence/app.db.<anything but
# get_connection> (tests/test_web_skeleton.py::test_web_package_imports_
# nothing_from_persistence_or_db_layer enforces this -- app/web talks to the
# datastore with its own raw SQL, per that test's own docstring, rather than
# adding a second persistence-layer convention). The two constants are kept
# from silently drifting apart by
# tests/test_org_warehouse_map.py::test_costs_api_and_cli_agree_on_the_genuine_f3_verified_by_marker.
GENUINE_F3_VERIFIED_BY = (
    "T4-engineering-verification-script (live Sonic prod pg_namespace + table-count cross-check)"
)


@contextmanager
def connection() -> Iterator[object]:
    """Open one connection to the app-owned datastore (ADR-0001) for the
    duration of a single request, closing it on the way out either way.

    Kept here (not in app/web/main.py) so main.py's own source text never
    needs to import `app.db`/mention `get_connection(` directly -- purely a
    test-heuristic accommodation: tests/test_web_skeleton.py has a combined
    guard that flags a file only if it BOTH does something DB-shaped AND
    names one of the two auth tables by name, so that it doesn't false-
    positive on W1's own AC2/AC5 docstring prose (elsewhere in this
    package) describing what is deliberately NOT read/written. Routing all
    real DB access through this one function keeps that guard meaningful
    (this module intentionally never names either auth table -- see W1
    AC5) without needing to weaken the guard itself.
    """
    conn = get_connection()
    try:
        yield conn
    finally:
        conn.close()

# BW1 / design.md §3 (OQ-B5, resolved): trailing 30 days (today back 29
# days, inclusive) -- a "product-tunable display default, not part of the
# binding contract" (mirroring ADR-0020 §5's own framing of its now-
# superseded 6-month default). Deliberately NOT the same constant as
# `worker.config.get_daily_recompute_backfill_days` (OQ-B4, the scheduler's
# own trailing-recompute-window day count) -- the two must not be conflated,
# exactly as `DEFAULT_RANGE_MONTHS` and `RECOMPUTE_BACKFILL_MONTHS` were
# already two independent constants pre-BW1.
DEFAULT_RANGE_DAYS = 30

# ADR-0020 §3's "wholly outside retained history" floor. No ADR or schema
# pins an exact retention constant (Langfuse/vendor retention windows are an
# operational fact, not a value recorded anywhere in this repo) -- this is a
# deliberately conservative sanity floor ("no plausible data before the app
# or any of its sources could have existed"), not a literal figure any ADR
# states. Flagged as an explicit, documented assumption for qa-engineer /
# product-owner to revisit if a real retention-derived bound is ever wanted.
EARLIEST_SUPPORTED_PERIOD = date(2020, 1, 1)

# BW1/ADR-0031: the categories that are day-grain (renamed from the
# pre-BW1 `NON_VENDOR_COST_TYPES` -- "non-vendor" stopped being an accurate
# description once `llm` also became vendor-sliced, ADR-0033 §1; kept as an
# alias below for defensive backward compatibility, though a repo-wide grep
# found no external importer of the old name).
#
# T4 (specs/004-gap-vendor-cost-sources, plan.md C8): `vendor_usage`
# (Parallel.ai + E2B, ADR-0037) is day-grain, like the other four, and joins
# this tuple -- it rides the SAME day-series/day-over-day delta path, never
# a `vendor_saas`-style month-array.
DAY_GRAIN_COST_TYPES = ("llm", "infra_storage", "infra_shared", "data_pipeline", "vendor_usage")
NON_VENDOR_COST_TYPES = DAY_GRAIN_COST_TYPES  # deprecated alias, BW1

# T4: `customer_io` is `vendor_saas`'s fourth slice (ADR-0038) -- the
# `vendor_saas` composite (`_vendor_composite_cell` below) renders however
# many keys the caller's `slice_rows` dict has, so widening this tuple alone
# is sufficient; no view assumes exactly three (verified by reading every
# `VENDOR_SLICES` iteration site in this module and its downstream renderers
# -- `org_render.py`/`totals_render.py` -- before making this change).
VENDOR_SLICES = ("fathom", "notion", "hubspot", "customer_io")

# BF2/ADR-0033 §1: `llm`'s two vendor slices -- mirrors
# `app.persistence.records.LLM_VENDOR_SLICES` (duplicated, not imported --
# this module never imports app.persistence, see the module docstring).
LLM_VENDOR_SLICES = ("openai", "anthropic")

# T4 (ADR-0037): `vendor_usage`'s two independently-blockable slices --
# mirrors `app.persistence.records.VENDOR_USAGE_SLICES` (duplicated, not
# imported, same convention as `LLM_VENDOR_SLICES` above).
VENDOR_USAGE_SLICES = ("parallel_ai", "e2b")

ALL_COST_TYPES = DAY_GRAIN_COST_TYPES + ("vendor_saas",)

# ADR-0007 §2: these three values are the entire vocabulary; a cell/delta is
# always exactly one of them, never a fourth ad hoc value, never shared.
STATE_COMPUTED = "computed"
STATE_BLOCKED = "blocked"
STATE_NOT_YET_RUN = "not_yet_run"


class PeriodRangeError(ValueError):
    """ADR-0020 §3: raised for an unparseable value, an inverted range
    (`from_period > to_period`), or a range wholly outside retained
    history. The route handler maps this to an explicit `400` -- never a
    silent empty `200`."""


# ---------------------------------------------------------------------------
# ADR-0020 (extended by BW1): period parsing, snapping, range validation.
# ---------------------------------------------------------------------------

def parse_period_param(value: str, *, snap_to_month: bool = True) -> date:
    """Parse a `from_period`/`to_period` (or, via `app/web/refresh.py`, a
    `period`) query value into a `date`.

    Accepts `YYYY-MM` (the documented contract) unconditionally -- always a
    month-start date, regardless of `snap_to_month`.

    Accepts a full `YYYY-MM-DD` day value too. What happens to it depends on
    `snap_to_month`:
      - `snap_to_month=True` (the DEFAULT -- ADR-0020 §2's original rule,
        preserved for backward compatibility): the day snaps DETERMINISTICALLY
        to its enclosing month (`2026-07-15` -> `2026-07-01`). This is the
        behavior every pre-BW1 caller (and `app/web/refresh.py`'s still-
        monthly `POST /api/refresh` period trigger) already depends on and
        continues to get unchanged.
      - `snap_to_month=False` (BW1, spec 003 R5/R6; plan.md C7; ADR-0031):
        the exact day is returned, UNSNAPPED -- this is what
        `validate_and_resolve_range` below uses for the four day-grain
        categories' `from_period`/`to_period`, per tasks.md BW1 AC1's "no
        month-snap" requirement.

    Any other shape raises `PeriodRangeError` (mapped to `400`).
    """
    if not isinstance(value, str) or not value.strip():
        raise PeriodRangeError(f"unparseable period: {value!r}")
    raw = value.strip()
    parts = raw.split("-")
    try:
        if len(parts) == 2:
            year, month = int(parts[0]), int(parts[1])
            return date(year, month, 1)
        if len(parts) == 3:
            year, month, day = int(parts[0]), int(parts[1]), int(parts[2])
            # Construct the FULL date first so an out-of-range day (e.g. the
            # `2026-02-30` a naive `date(year, month, 1)` would silently
            # accept by discarding `day` unvalidated) is rejected, THEN
            # decide whether to snap -- snapping (when requested) never
            # waives validating the day first.
            parsed = date(year, month, day)
            return parsed.replace(day=1) if snap_to_month else parsed
        raise ValueError("wrong number of '-'-separated components")
    except ValueError as exc:
        raise PeriodRangeError(f"unparseable period: {value!r} ({exc})") from exc


def _add_months(d: date, n: int) -> date:
    month_index = (d.year * 12 + (d.month - 1)) + n
    year, month = divmod(month_index, 12)
    return date(year, month + 1, 1)


def month_series(from_period: date, to_period: date) -> List[date]:
    """Inclusive list of month-start dates from `from_period` to `to_period`.
    Caller guarantees `from_period <= to_period` (validated upstream).

    BW1: this is now used to derive `vendor_saas`'s own month-touched series
    -- "every calendar month the `[from, to]` day-range span touches,
    inclusive" (design.md §2/§5) -- by calling this with each endpoint's
    OWN enclosing month-start (`current_month_start(from_day)`/
    `current_month_start(to_day)`), never with the raw day values
    themselves."""
    periods = []
    cur = from_period
    while cur <= to_period:
        periods.append(cur)
        cur = _add_months(cur, 1)
    return periods


def day_series(from_day: date, to_day: date) -> List[date]:
    """BW1 (spec 003 R5; plan.md C7): inclusive list of every calendar DAY
    from `from_day` to `to_day` -- the day-analogue of `month_series` above,
    driving the four day-grain categories (`llm`, `infra_storage`,
    `infra_shared`, `data_pipeline`). Caller guarantees
    `from_day <= to_day` (validated upstream)."""
    days = []
    cur = from_day
    while cur <= to_day:
        days.append(cur)
        cur += timedelta(days=1)
    return days


def current_month_start(today: Optional[date] = None) -> date:
    d = today or date.today()
    return d.replace(day=1)


def resolve_default_range(today: Optional[date] = None) -> Tuple[date, date]:
    """BW1 / design.md §3 (OQ-B5, resolved): trailing 30 days (today back 29
    days, inclusive) -- see `DEFAULT_RANGE_DAYS`'s own docstring for why this
    is a distinct tunable from the scheduler's own backfill-window day
    count. Supersedes the pre-BW1 "last few complete months plus current
    month-to-date" (ADR-0020 §5) default for this module's own
    `/api/costs`-family contract."""
    to_day = today or date.today()
    from_day = to_day - timedelta(days=DEFAULT_RANGE_DAYS - 1)
    return from_day, to_day


def validate_and_resolve_range(
    from_param: Optional[str], to_param: Optional[str], today: Optional[date] = None
) -> Tuple[date, date]:
    """ADR-0020 (extended, BW1): resolve `from_period`/`to_period` query
    params into a validated `(from_day, to_day)` pair of DAY-granular dates
    (not necessarily month-starts -- see the module docstring's BW1 section).

    - Both omitted -> the design.md §3 default range (trailing 30 days).
    - Either supplied -> parsed via `parse_period_param(..., snap_to_month=
      False)`, i.e. a full day value is taken AS-IS, never snapped to its
      enclosing month (BW1 AC1) -- a bare `YYYY-MM` value still resolves to
      that month's first day, exactly as before.
    - `from_period > to_period` -> `PeriodRangeError` (ADR-0020 §3).
    - A range wholly outside retained history -> `PeriodRangeError`
      (ADR-0020 §3).

    Callers derive the two independent series this contract needs FROM this
    single validated `(from_day, to_day)` pair:
      - `day_series(from_day, to_day)` for the four day-grain categories.
      - `month_series(current_month_start(from_day), current_month_start(to_day))`
        for `vendor_saas` (every calendar month the day range touches).
    """
    default_from, default_to = resolve_default_range(today)
    from_day = (
        parse_period_param(from_param, snap_to_month=False) if from_param else default_from
    )
    to_day = parse_period_param(to_param, snap_to_month=False) if to_param else default_to

    if from_day > to_day:
        raise PeriodRangeError(
            f"from_period ({from_day.isoformat()}) is after to_period "
            f"({to_day.isoformat()})"
        )
    if to_day < EARLIEST_SUPPORTED_PERIOD:
        raise PeriodRangeError(
            f"requested range ({from_day.isoformat()}..{to_day.isoformat()}) is "
            f"wholly outside retained history (earliest supported period is "
            f"{EARLIEST_SUPPORTED_PERIOD.isoformat()})"
        )
    return from_day, to_day


def fmt_period(d: date, grain: str = "month") -> str:
    """BW1 AC1: render the correct grain per category. `grain="month"`
    (the default -- EVERY pre-BW1 call site, and every `vendor_saas` call
    site, keeps working unchanged) renders `YYYY-MM`; `grain="day"` (the
    four day-grain categories) renders `YYYY-MM-DD`."""
    if grain == "day":
        return d.strftime("%Y-%m-%d")
    if grain == "month":
        return d.strftime("%Y-%m")
    raise ValueError(f"unrecognized grain: {grain!r}")  # pragma: no cover -- programmer error


# ---------------------------------------------------------------------------
# cost_fact row fetch + cell/composite/delta shaping.
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class _Row:
    org_id: int
    cost_type: str
    vendor_slice: Optional[str]
    period: date
    state: str
    amount_usd: Optional[Decimal]
    blocked_reason: Optional[str]
    pool_degraded: bool
    # `cost_fact.method` -- fetched for every cost_type (cheap, one extra
    # column) but only ever SURFACED into a returned cell dict for `llm`
    # (see `_llm_cell` below). Never exposed for vendor_saas/infra_storage/
    # infra_shared/data_pipeline today -- those categories' own `method`
    # values (word-count-share/spend-share/byte-share/row-count-share) are
    # not user-facing and touching their existing exact-dict-equality tests
    # is out of this fix's narrow scope (option (a) of the two choices this
    # ticket's author flagged). Default `None` so every pre-existing `_Row(...)`
    # construction site/test (which never passes `method`) keeps working
    # unchanged.
    method: Optional[str] = None


def _fetch_rows(conn, *, org_ids: Optional[Sequence[int]], periods: Sequence[date]) -> List[_Row]:
    if not periods:
        return []
    sql = (
        "SELECT org_id, cost_type, vendor_slice, period, state, amount_usd, "
        "blocked_reason, pool_degraded, method FROM cost_fact WHERE period = ANY(%(periods)s)"
    )
    params = {"periods": list(periods)}
    if org_ids is not None:
        sql += " AND org_id = ANY(%(org_ids)s)"
        params["org_ids"] = list(org_ids)
    with conn.cursor() as cur:
        cur.execute(sql, params)
        rows = cur.fetchall()
    return [
        _Row(
            org_id=r[0], cost_type=r[1], vendor_slice=r[2], period=r[3], state=r[4],
            amount_usd=r[5], blocked_reason=r[6], pool_degraded=r[7], method=r[8],
        )
        for r in rows
    ]


def _cell_from_row(row: Optional[_Row]) -> dict:
    if row is None:
        return {"state": STATE_NOT_YET_RUN}
    if row.state == STATE_BLOCKED:
        return {
            "state": STATE_BLOCKED,
            "blocked_reason": row.blocked_reason,
            "pool_degraded": row.pool_degraded,
        }
    return {
        "state": STATE_COMPUTED,
        "amount_usd": row.amount_usd,
        "pool_degraded": row.pool_degraded,
    }


def _vendor_composite_cell(slice_rows: Dict[str, Optional[_Row]]) -> dict:
    """ADR-0010: a vendor composite cell for one (org, period) -- generalized
    by BW1 (ADR-0033 §1) to serve BOTH `vendor_saas`'s pre-existing 3-vendor
    case (fathom/notion/hubspot) AND `llm`'s new 2-vendor case (openai/
    anthropic), with NO signature change: this function iterates whatever
    vendor keys `slice_rows` itself has (in that dict's own order), never a
    hardcoded module-level vendor list -- so the caller decides which vendor
    family this is by which dict it builds and passes in.

    `slice_rows` maps each vendor to its `_Row` (or None if no `cost_fact`
    row exists yet for that slice this period -- not_yet_run).

    - All slices not_yet_run -> composite not_yet_run.
    - At least one computed -> composite computed, `amount_usd` = sum of the
      COMPUTED slices only (R6: "the org's vendor figure = SUM of whichever
      of the bills are present"); `blocked_slices`/`degraded_slices`
      (ADR-0010) name every vendor in that state, independently -- a vendor
      can be blocked AND a different vendor degraded in the same cell.
    - Otherwise (a mix of blocked/not_yet_run, zero computed) -> composite
      blocked -- there is no real figure to show.
    """
    slices = {}
    blocked_slices: List[str] = []
    degraded_slices: List[str] = []
    not_yet_run_slices: List[str] = []
    computed_total = Decimal("0")
    any_computed = False
    any_present = False

    for vendor in slice_rows:
        row = slice_rows.get(vendor)
        cell = _cell_from_row(row)
        slices[vendor] = cell
        if cell["state"] == STATE_NOT_YET_RUN:
            not_yet_run_slices.append(vendor)
            continue
        any_present = True
        if cell["state"] == STATE_BLOCKED:
            blocked_slices.append(vendor)
        else:  # computed
            any_computed = True
            computed_total += cell["amount_usd"]
        if cell.get("pool_degraded"):
            degraded_slices.append(vendor)

    if not any_present:
        composite_state = STATE_NOT_YET_RUN
    elif any_computed:
        composite_state = STATE_COMPUTED
    else:
        composite_state = STATE_BLOCKED

    result = {
        "state": composite_state,
        # ADR-0010 AC4/tasks.md AC4: always present as SEPARATE arrays, never
        # collapsed into one combined status string, regardless of whether
        # either is currently empty.
        "blocked_slices": blocked_slices,
        "degraded_slices": degraded_slices,
        "not_yet_run_slices": not_yet_run_slices,
        "slices": slices,
    }
    if composite_state == STATE_COMPUTED:
        result["amount_usd"] = computed_total
    elif composite_state == STATE_BLOCKED:
        result["blocked_reason"] = (
            f"vendor/SaaS blocked: {', '.join(blocked_slices)} blocked"
            + (f", {', '.join(not_yet_run_slices)} not yet run" if not_yet_run_slices else "")
        )
    return result


def _llm_cell(rows_by_key: Dict[Tuple[int, str, Optional[str], date], _Row], org_id: int, day: date) -> dict:
    """BW1 (ADR-0033 §1/Consequences): `llm`'s two-slice (openai/anthropic)
    composite for one (org, day), built via the SAME `_vendor_composite_cell`
    `vendor_saas` uses. ALSO handles the mixed-shape read ADR-0033's own
    Consequences section flags explicitly: a pre-cutover `llm` `cost_fact`
    row (vendor_slice IS NULL -- the pre-ADR-0033 single-aggregate shape,
    grandfathered in by migration 0012's `NOT VALID` CHECK) is surfaced as an
    EXPLICIT `legacy_aggregate` field alongside the two-slice composite --
    NEVER silently folded into the openai+anthropic sum (that would double-
    count or misattribute a legacy total that was never vendor-split to
    begin with), and never silently dropped."""
    slice_rows = {vendor: rows_by_key.get((org_id, "llm", vendor, day)) for vendor in LLM_VENDOR_SLICES}
    cell = _vendor_composite_cell(slice_rows)
    # Narrow surfacing of `cost_fact.method` (option (a), flagged in this
    # module's own scope note above `_Row`): a Computed llm slice whose
    # underlying row carries a `method` gets that value copied onto its own
    # `slices[vendor]` sub-cell. Today this only ever fires for
    # `method='langfuse_estimate_provisional'` (the "day hasn't closed yet"
    # fallback, see `app.compute.llm_cost`'s own module docstring) or
    # `method='admin_total_times_langfuse_share'` (the normal reconciled
    # path) -- render layers (`org_render.py`/`totals_render.py`) use this to
    # give the provisional-estimate case its own distinct visual marker,
    # never rendering it identically to a reconciled real-Admin-API total.
    for vendor, row in slice_rows.items():
        if row is not None and row.state == "computed" and row.method:
            cell["slices"][vendor]["method"] = row.method
    legacy_row = rows_by_key.get((org_id, "llm", None, day))
    if legacy_row is not None:
        cell = dict(cell)
        cell["legacy_aggregate"] = _cell_from_row(legacy_row)
    return cell


def _vendor_usage_cell(rows_by_key: Dict[Tuple[int, str, Optional[str], date], _Row], org_id: int, day: date) -> dict:
    """T4 (ADR-0037): `vendor_usage`'s two-slice (parallel_ai/e2b) composite
    for one (org, day), built via the SAME `_vendor_composite_cell` `llm`/
    `vendor_saas` already use -- direct mirror of `_llm_cell` above, minus
    that function's llm-only concerns: `vendor_usage` never has a
    pre-cutover NULL-vendor-slice legacy row (it did not exist before this
    slice split, ADR-0037 §4), and its `cost_fact.method` values
    (`usage_x_published_rate`) never carry the `langfuse_estimate_
    provisional` marker `_llm_cell` surfaces, so neither `legacy_aggregate`
    nor a `method` copy-through applies here."""
    slice_rows = {vendor: rows_by_key.get((org_id, "vendor_usage", vendor, day)) for vendor in VENDOR_USAGE_SLICES}
    return _vendor_composite_cell(slice_rows)


def _delta_cell(earlier: dict, later: dict) -> dict:
    """ADR-0007 §1 / ADR-0020 §4: a period-over-period delta between two
    adjacent-period cells of the SAME (org, category|composite). Grain-
    agnostic (BW1): the caller decides whether "adjacent" means two adjacent
    DAYS (the four day-grain categories, via `_daily_deltas`) or two
    adjacent MONTHS (`vendor_saas`'s own independent series, via
    `_vendor_saas_deltas`) -- this function itself only ever compares two
    already-built cells and has no notion of grain.

    Never coerces a blocked/not_yet_run operand to `0`. If either side is
    non-numeric, `delta_state` reports that condition instead of a
    `delta_usd`: `blocked` takes priority over `not_yet_run` when the two
    periods disagree (a blocked operand reflects an attempted-but-failed
    computation, which is the more actionable of the two non-numeric
    states) -- an explicit, documented tie-break, since no ADR states one.
    """
    states = {earlier["state"], later["state"]}
    if states == {STATE_COMPUTED}:
        return {"delta_state": STATE_COMPUTED, "delta_usd": later["amount_usd"] - earlier["amount_usd"]}
    if STATE_BLOCKED in states:
        return {"delta_state": STATE_BLOCKED}
    return {"delta_state": STATE_NOT_YET_RUN}


def _build_org_daily_categories(
    rows_by_key: Dict[Tuple[int, str, Optional[str], date], _Row], org_id: int, day: date
) -> dict:
    """BW1 (extended by T4): the day-grain categories' cells for one (org,
    day) -- `vendor_saas` is deliberately NOT a key here (design.md §2/§5:
    it is never present in the same per-day dict as these, never day-split).
    `llm` and `vendor_usage` are both two-slice vendor composites (rows keyed
    by a non-NULL `vendor_slice`); every other day-grain category is a
    single-slice cell keyed by a NULL `vendor_slice`."""
    categories = {}
    for cost_type in DAY_GRAIN_COST_TYPES:
        if cost_type == "llm":
            categories["llm"] = _llm_cell(rows_by_key, org_id, day)
        elif cost_type == "vendor_usage":
            categories["vendor_usage"] = _vendor_usage_cell(rows_by_key, org_id, day)
        else:
            row = rows_by_key.get((org_id, cost_type, None, day))
            categories[cost_type] = _cell_from_row(row)
    return categories


def _index_rows(rows: Sequence[_Row]) -> Dict[Tuple[int, str, Optional[str], date], _Row]:
    return {(r.org_id, r.cost_type, r.vendor_slice, r.period): r for r in rows}


# ---------------------------------------------------------------------------
# Range-total aggregation (frontend-developer addition, 2026-07-23): a real
# SUM across every day in the selected [from_period, to_period] range, for
# each of the four day-grain categories, ADDITIVE to the existing single-day
# `matrix_period` figure `totals_render.py` already showed (that figure --
# "day-to-date" -- stays exactly as-is; this is a second, independent number).
#
# Honesty semantics (mirrors org_render.compute_kpis's "N of M categories
# computed" partial-total convention, applied here to "N of M DAYS computed"
# for one category/vendor-slice instead): a day only contributes to the sum
# if that (org, category[, vendor]) was genuinely `state='computed'` for that
# day. Every day is independently classified computed/blocked/not_yet_run and
# counted -- a range total is NEVER presented as complete unless every day in
# range was computed; if any day was blocked or not-yet-run, the caller
# (`totals_render.py`) is handed the exact counts needed to say so explicitly
# ("21 of 23 days computed, 2 blocked"), never a silently-partial sum
# dressed up as the whole range.
# ---------------------------------------------------------------------------

_EMPTY_RANGE_AGG = {
    "days_total": 0, "days_computed": 0, "days_blocked": 0, "days_not_yet_run": 0,
    "amount_usd": Decimal("0"), "is_partial": False, "pool_degraded_any": False,
}


def _range_total_single_slice(day_cells: Dict[date, dict], cost_type: str, days: Sequence[date]) -> dict:
    """Range-sum for one of the three single-slice daily categories
    (`infra_storage`/`infra_shared`/`data_pipeline`) -- `llm` uses
    `_range_total_llm` below instead (it needs a per-vendor breakdown, R11/
    ADR-0033 §1). Sums `amount_usd` ONLY across days genuinely
    `state='computed'` for this (org, cost_type); every other day is counted
    into `days_blocked`/`days_not_yet_run`, never silently folded into the
    sum or treated as `$0`."""
    days_blocked = 0
    days_not_yet_run = 0
    computed_amounts: List[Decimal] = []
    pool_degraded_any = False
    for d in days:
        cell = day_cells[d][cost_type]
        if cell["state"] == STATE_COMPUTED:
            computed_amounts.append(cell["amount_usd"])
            if cell.get("pool_degraded"):
                pool_degraded_any = True
        elif cell["state"] == STATE_BLOCKED:
            days_blocked += 1
        else:
            days_not_yet_run += 1
    return {
        "days_total": len(days),
        "days_computed": len(computed_amounts),
        "days_blocked": days_blocked,
        "days_not_yet_run": days_not_yet_run,
        "amount_usd": sum(computed_amounts, Decimal("0")),
        "is_partial": bool(days_blocked or days_not_yet_run),
        "pool_degraded_any": pool_degraded_any,
    }


def _range_total_llm(day_cells: Dict[date, dict], days: Sequence[date]) -> dict:
    """Range-sum for `llm`, per vendor slice (R11/ADR-0033 §1: openai and
    anthropic are summed INDEPENDENTLY across the range, never blended) --
    the range-grain analogue of `_llm_cell`'s per-day two-slice composite.

    Each vendor slice's `computed_methods` carries that vendor's `cost_fact.
    method` value for every day this range summed into `amount_usd` (in day
    order) -- deliberately raw/uninterpreted here (this module never assigns
    meaning to a specific method string beyond passing it through, matching
    `_llm_cell`'s own narrow "copy `method` verbatim" surfacing); `totals_
    render.py` (which already owns `METHOD_LANGFUSE_ESTIMATE_PROVISIONAL`)
    counts how many of those are the provisional-estimate marker and renders
    "includes N day(s) of provisional estimate" (BC8/ADR-0035's fallback,
    extended here to a range instead of a single day)."""
    slices: Dict[str, dict] = {}
    for vendor in LLM_VENDOR_SLICES:
        days_blocked = 0
        days_not_yet_run = 0
        computed_amounts: List[Decimal] = []
        computed_methods: List[Optional[str]] = []
        for d in days:
            slice_cell = (day_cells[d]["llm"].get("slices") or {}).get(vendor, {"state": STATE_NOT_YET_RUN})
            if slice_cell["state"] == STATE_COMPUTED:
                computed_amounts.append(slice_cell["amount_usd"])
                computed_methods.append(slice_cell.get("method"))
            elif slice_cell["state"] == STATE_BLOCKED:
                days_blocked += 1
            else:
                days_not_yet_run += 1
        slices[vendor] = {
            "days_total": len(days),
            "days_computed": len(computed_amounts),
            "days_blocked": days_blocked,
            "days_not_yet_run": days_not_yet_run,
            "amount_usd": sum(computed_amounts, Decimal("0")),
            "is_partial": bool(days_blocked or days_not_yet_run),
            "computed_methods": computed_methods,
        }
    return {"slices": slices}


def _range_total_vendor_usage(day_cells: Dict[date, dict], days: Sequence[date]) -> dict:
    """T4: range-sum for `vendor_usage`, per slice (R11-style: parallel_ai
    and e2b are summed INDEPENDENTLY across the range, never blended) --
    the range-grain analogue of `_vendor_usage_cell`'s per-day two-slice
    composite, direct structural mirror of `_range_total_llm` above minus
    that function's `computed_methods` tracking (`vendor_usage` rows never
    carry the `langfuse_estimate_provisional` marker that's the only reason
    `_range_total_llm` threads `method` through)."""
    slices: Dict[str, dict] = {}
    for vendor in VENDOR_USAGE_SLICES:
        days_blocked = 0
        days_not_yet_run = 0
        computed_amounts: List[Decimal] = []
        for d in days:
            slice_cell = (day_cells[d]["vendor_usage"].get("slices") or {}).get(
                vendor, {"state": STATE_NOT_YET_RUN}
            )
            if slice_cell["state"] == STATE_COMPUTED:
                computed_amounts.append(slice_cell["amount_usd"])
            elif slice_cell["state"] == STATE_BLOCKED:
                days_blocked += 1
            else:
                days_not_yet_run += 1
        slices[vendor] = {
            "days_total": len(days),
            "days_computed": len(computed_amounts),
            "days_blocked": days_blocked,
            "days_not_yet_run": days_not_yet_run,
            "amount_usd": sum(computed_amounts, Decimal("0")),
            "is_partial": bool(days_blocked or days_not_yet_run),
        }
    return {"slices": slices}


def _range_totals_for_org(day_cells: Dict[date, dict], days: Sequence[date]) -> dict:
    """The full per-org range-total payload: the single-slice categories
    plus `llm`'s and `vendor_usage`'s own per-vendor breakdowns. `vendor_saas`
    is deliberately NOT a key here -- it is unaffected by this addition (it
    already has its own correct, never-day-split month-grain handling, see
    `_vendor_saas_month_facts`), so a caller must not look for it under this
    key."""
    result = {
        ct: _range_total_single_slice(day_cells, ct, days)
        for ct in DAY_GRAIN_COST_TYPES if ct not in ("llm", "vendor_usage")
    }
    result["llm"] = _range_total_llm(day_cells, days)
    result["vendor_usage"] = _range_total_vendor_usage(day_cells, days)
    return result


def _daily_deltas(day_cells: Dict[date, dict], days: Sequence[date]) -> List[dict]:
    """BW1 AC2: day-over-day deltas for the four day-grain categories only
    -- `vendor_saas` is never a key in `day_cells`' per-day dicts, so it can
    never leak a fabricated day delta here by construction."""
    deltas = []
    for earlier_day, later_day in zip(days, days[1:]):
        earlier = day_cells[earlier_day]
        later = day_cells[later_day]
        cat_deltas = {ct: _delta_cell(earlier[ct], later[ct]) for ct in DAY_GRAIN_COST_TYPES}
        deltas.append(
            {
                "from_period": fmt_period(earlier_day, "day"),
                "to_period": fmt_period(later_day, "day"),
                "categories": cat_deltas,
            }
        )
    return deltas


def _vendor_saas_month_facts(
    rows_by_key: Dict[Tuple[int, str, Optional[str], date], _Row], org_id: int, months: Sequence[date]
) -> List[dict]:
    """BW1 AC3 / design.md §2/§5 (OQ-A5): `vendor_saas` as an ARRAY of
    per-month facts, one entry per calendar month `months` names, each
    independently Computed/Blocked/Not-yet-run -- never a single value,
    never interpolated to a day."""
    facts = []
    for month in months:
        slice_rows = {vendor: rows_by_key.get((org_id, "vendor_saas", vendor, month)) for vendor in VENDOR_SLICES}
        facts.append({"period": fmt_period(month), "cell": _vendor_composite_cell(slice_rows)})
    return facts


def _vendor_saas_deltas(month_facts: Sequence[dict]) -> List[dict]:
    """BW1 AC2: `vendor_saas`'s OWN month-over-month delta series, completely
    independent of `_daily_deltas` above -- built from adjacent entries in
    `month_facts` (BW1 AC3's per-month fact array), never from the day
    series."""
    deltas = []
    for earlier, later in zip(month_facts, month_facts[1:]):
        deltas.append(
            {
                "from_period": earlier["period"],
                "to_period": later["period"],
                "delta": _delta_cell(earlier["cell"], later["cell"]),
            }
        )
    return deltas


# ---------------------------------------------------------------------------
# Org existence / scope (ADR-0027, AC3, design.md OQ-R5-2).
# ---------------------------------------------------------------------------

def _org_warehouse_map_org_ids(conn) -> Set[int]:
    """`active` rows ONLY where `verified_by` matches F3's real verification
    tool's exact marker (`GENUINE_F3_VERIFIED_BY`) -- defense-in-depth
    against a non-F3 writer (a test fixture, an ad-hoc script) inserting an
    `active=true` row that would otherwise render on the live dashboard as
    if it were a genuine, evidenced org->warehouse-schema mapping. See
    app/persistence/org_warehouse_map.py's docstring for the incident this
    closes: `verified_by='test-suite'` rows for real org_ids leaking onto
    `/totals` via exactly this function."""
    with conn.cursor() as cur:
        cur.execute(
            "SELECT DISTINCT org_id FROM org_warehouse_map WHERE active AND verified_by = %s",
            (GENUINE_F3_VERIFIED_BY,),
        )
        return {r[0] for r in cur.fetchall()}


def _cost_fact_org_ids(conn, *, periods: Optional[Sequence[date]] = None) -> Set[int]:
    with conn.cursor() as cur:
        if periods is not None:
            cur.execute("SELECT DISTINCT org_id FROM cost_fact WHERE period = ANY(%s)", (list(periods),))
        else:
            cur.execute("SELECT DISTINCT org_id FROM cost_fact")
        return {r[0] for r in cur.fetchall()}


def known_org_ids_in_range(conn, periods: Sequence[date]) -> List[int]:
    """The org set `/api/costs` (no org_id) enumerates: every org
    `org_warehouse_map` (F3) recognizes as in-scope, UNION every org_id that
    actually has a `cost_fact` row in the requested range.

    BW1: `periods` may be a MIXED list of day-grain dates (the four
    categories) and month-start dates (`vendor_saas`) -- this function is
    grain-agnostic by construction (a raw `period = ANY(...)` match), so
    callers pass the union of both series without needing a second version
    of this function.

    Union, not `org_warehouse_map` alone: `org_warehouse_map` only exists to
    gate the three warehouse-schema-dependent categories (RK3) -- an
    in-scope org can have real, legitimate `llm` cost_fact rows (Langfuse-
    session-based, no warehouse schema involved) before F3's population job
    has ever run for it. Relying on `org_warehouse_map` alone would silently
    drop that org's real data from this listing, which is exactly the class
    of bug this project exists to eliminate. The two R5-excluded orgs never
    appear in either source (C1/C6, PASS-verified, ADR-0027 domain-based
    exclusion applied at WRITE time), so this union never reintroduces them.
    """
    return sorted(_org_warehouse_map_org_ids(conn) | _cost_fact_org_ids(conn, periods=periods))


def org_is_known(conn, org_id: int) -> bool:
    """`/api/costs/{org_id}` existence check (AC3 / design.md OQ-R5-2): true
    iff `org_id` is recognized by EITHER `org_warehouse_map` (F3's in-scope
    registry, restricted to rows genuinely written by F3's verification tool
    -- see `_org_warehouse_map_org_ids`) OR has ANY `cost_fact` row ever (not
    just in a requested range) -- see `known_org_ids_in_range`'s docstring
    for why the OR matters. False for both a genuinely excluded org
    (ADR-0027: never written to either table) and a never-valid org id --
    deliberately the SAME code path for both, so the route handler cannot
    distinguish them (design.md OQ-R5-2's recommendation, adopted as the
    tasks.md AC3 contract)."""
    with conn.cursor() as cur:
        cur.execute(
            "SELECT EXISTS(SELECT 1 FROM org_warehouse_map WHERE org_id = %s AND active AND verified_by = %s) "
            "OR EXISTS(SELECT 1 FROM cost_fact WHERE org_id = %s)",
            (org_id, GENUINE_F3_VERIFIED_BY, org_id),
        )
        (known,) = cur.fetchone()
    return bool(known)


# ---------------------------------------------------------------------------
# Public response builders -- one per `/api/*` route.
# ---------------------------------------------------------------------------

def fetch_costs_response(conn, *, from_param: Optional[str], to_param: Optional[str]) -> dict:
    """`GET /api/costs` (R7, R5/R6/R14/R18; BW1 REWRITE -- see module
    docstring). Two independent series drive this response:
      - `day_periods` (`day_series`) for the four day-grain categories.
      - `vendor_saas_periods` (`month_series` of every month the day range
        touches) for `vendor_saas`, returned as its own per-month fact array
        (BW1 AC3, design.md §5) -- NEVER folded into `day_periods`, NEVER
        day-split.
    """
    from_day, to_day = validate_and_resolve_range(from_param, to_param)
    days = day_series(from_day, to_day)
    months = month_series(current_month_start(from_day), current_month_start(to_day))
    scope_periods = list(days) + list(months)
    org_ids = known_org_ids_in_range(conn, scope_periods)
    # `org_ids` (even empty) is always passed explicitly here -- unlike
    # `fetch_org_costs_response`'s single-org lookup, there is no "no
    # filter" case for the multi-org listing; an empty `known_org_ids_in_
    # range` result correctly yields an empty `orgs` list below, not "every
    # org that ever existed".
    rows = _fetch_rows(conn, org_ids=org_ids, periods=scope_periods)
    rows_by_key = _index_rows(rows)
    # BW4: ONE bulk lookup for every org_id in this response (never one query
    # per org) -- an org_id absent from `org_names` (never synced) or synced
    # with a NULL name both fall through `.get(...)` to None below, which
    # `org_render.py`/`totals_render.py`/`main.py` render as the honest
    # "Org {id}" fallback (never a fabricated name).
    org_names = get_org_names(conn, org_ids)

    orgs = []
    for org_id in org_ids:
        day_cells = {d: _build_org_daily_categories(rows_by_key, org_id, d) for d in days}
        vendor_saas_facts = _vendor_saas_month_facts(rows_by_key, org_id, months)
        orgs.append(
            {
                "org_id": str(org_id),
                "org_name": org_names.get(str(org_id)),
                "daily": {fmt_period(d, "day"): day_cells[d] for d in days},
                "daily_deltas": _daily_deltas(day_cells, days),
                "vendor_saas": vendor_saas_facts,
                "vendor_saas_deltas": _vendor_saas_deltas(vendor_saas_facts),
                # frontend-developer addition (2026-07-23): the genuine
                # range-sum across every day in [from_period, to_period],
                # ADDITIVE to `daily`'s existing single-day figures -- see
                # `_range_totals_for_org`'s own docstring for the honesty
                # semantics (never a silent partial sum).
                "range_totals": _range_totals_for_org(day_cells, days),
            }
        )

    return {
        "from_period": fmt_period(from_day, "day"),
        "to_period": fmt_period(to_day, "day"),
        "day_periods": [fmt_period(d, "day") for d in days],
        "vendor_saas_periods": [fmt_period(m) for m in months],
        "orgs": orgs,
    }


def fetch_org_costs_response(
    conn, org_id_raw: str, *, from_param: Optional[str], to_param: Optional[str]
) -> Optional[dict]:
    """`GET /api/costs/{org_id}` (R8, R5/R6/R14/R18; BW1 REWRITE -- see
    module docstring).

    Returns None when `org_id_raw` is not a well-formed integer, an
    excluded org, or a never-valid org id -- the route handler renders the
    SAME `404` response class for all three (AC3), so a caller cannot
    distinguish "excluded" from "never existed" from "malformed" by
    response shape.

    `current_day`/`current_day_categories` (the four daily categories' most
    recent day in range) and `current_month`/`current_month_vendor_saas`
    (vendor_saas's most recent touched month) are surfaced as two SEPARATE,
    distinctly-labeled fields -- never blended into one "current period"
    summary (design.md §2's grain-mixing finding: a viewer must never be
    able to read a day figure and a month figure as if they were the same
    kind of number).
    """
    try:
        org_id = int(org_id_raw)
    except (TypeError, ValueError):
        return None
    if not org_is_known(conn, org_id):
        return None

    from_day, to_day = validate_and_resolve_range(from_param, to_param)
    days = day_series(from_day, to_day)
    months = month_series(current_month_start(from_day), current_month_start(to_day))
    rows = _fetch_rows(conn, org_ids=[org_id], periods=list(days) + list(months))
    rows_by_key = _index_rows(rows)

    day_cells = {d: _build_org_daily_categories(rows_by_key, org_id, d) for d in days}
    vendor_saas_facts = _vendor_saas_month_facts(rows_by_key, org_id, months)
    # BW4: single-org bulk lookup (still one `get_org_names` call, just with
    # a one-element `org_ids` list) -- same fallback contract as above.
    org_name = get_org_names(conn, [org_id]).get(str(org_id))

    return {
        "org_id": str(org_id),
        "org_name": org_name,
        "from_period": fmt_period(from_day, "day"),
        "to_period": fmt_period(to_day, "day"),
        "day_periods": [fmt_period(d, "day") for d in days],
        "vendor_saas_periods": [fmt_period(m) for m in months],
        "current_day": fmt_period(to_day, "day"),
        "current_day_categories": day_cells[to_day],
        "current_month": fmt_period(months[-1]) if months else None,
        "current_month_vendor_saas": (
            vendor_saas_facts[-1]["cell"] if vendor_saas_facts else {"state": STATE_NOT_YET_RUN}
        ),
        "daily": {fmt_period(d, "day"): day_cells[d] for d in days},
        "daily_deltas": _daily_deltas(day_cells, days),
        "vendor_saas": vendor_saas_facts,
        "vendor_saas_deltas": _vendor_saas_deltas(vendor_saas_facts),
    }


# ---------------------------------------------------------------------------
# frontend-developer addition (2026-07-23) -- `/internal-orgs`: Propel's own
# two internal orgs' (65 trypropelai, 780 propelbz) INFORMATIONAL cost
# figures, read from `internal_org_cost_fact` (a table a concurrently-run
# compute+persistence ticket built -- see that migration's own header,
# `app/db/migrations/0014_internal_org_cost_fact.sql`, for why this is a
# wholly SEPARATE table from `cost_fact`, never unioned with it, never
# feeding any customer-facing total anywhere in this module).
#
# This section reuses every mixed-grain read-contract primitive BW1 already
# built above (`validate_and_resolve_range`/`day_series`/`month_series`/
# `fmt_period`/`current_month_start`) and every cell/composite/delta shaper
# (`_cell_from_row` via the SAME `_Row` dataclass, `_vendor_composite_cell`,
# `_llm_cell`, `_build_org_daily_categories`, `_index_rows`, `_daily_deltas`,
# `_vendor_saas_month_facts`, `_vendor_saas_deltas`) UNCHANGED -- this is the
# same module, so reusing these already-private, already-QA-verified
# functions directly is the established convention here (unlike a downstream
# render module, which only ever imports this module's PUBLIC surface).
#
# `internal_org_cost_fact` has no `pool_degraded` column at all (the
# migration's own header explains why: no sibling-cell pool concept applies
# to a standalone informational row) -- every `_Row` built from this table
# hardcodes `pool_degraded=False`, which `_cell_from_row`/`_vendor_composite_
# cell` already treat as falsy/inert (never trips a degraded marker) without
# needing a second, informational-only variant of either function.
# ---------------------------------------------------------------------------

# Mirrors `app.persistence.internal_org_cost_fact.VALID_ORG_IDS` -- duplicated,
# not imported (this module never imports app.persistence, see module
# docstring). These two ids are the entire, hardcoded scope of this feature;
# nothing here ever queries "whichever orgs this table happens to contain".
INTERNAL_ORG_IDS: Tuple[int, ...] = (65, 780)


def _fetch_internal_org_rows(conn, *, periods: Sequence[date]) -> List[_Row]:
    """Reads `internal_org_cost_fact` directly (raw SQL, this module's own
    independent query -- never `app.persistence.internal_org_cost_fact`),
    restricted to `INTERNAL_ORG_IDS` always (this feature's entire scope,
    regardless of what else the table might ever contain) and the requested
    `periods`. Returns the table's rows reshaped into the SAME `_Row`
    dataclass `cost_fact`'s own `_fetch_rows` uses, with `pool_degraded`
    hardcoded `False` (see module-section docstring above for why that is
    correct, not a lossy simplification)."""
    if not periods:
        return []
    sql = (
        "SELECT org_id, cost_type, vendor_slice, period, state, amount_usd, "
        "blocked_reason, method FROM internal_org_cost_fact "
        "WHERE org_id = ANY(%(org_ids)s) AND period = ANY(%(periods)s)"
    )
    params = {"org_ids": list(INTERNAL_ORG_IDS), "periods": list(periods)}
    with conn.cursor() as cur:
        cur.execute(sql, params)
        rows = cur.fetchall()
    return [
        _Row(
            org_id=r[0], cost_type=r[1], vendor_slice=r[2], period=r[3], state=r[4],
            amount_usd=r[5], blocked_reason=r[6], pool_degraded=False, method=r[7],
        )
        for r in rows
    ]


def fetch_internal_org_costs_response(conn, *, from_param: Optional[str], to_param: Optional[str]) -> dict:
    """`GET /internal-orgs` (+ its `GET /api/internal-orgs` JSON mirror) data
    source. Same mixed-grain shape as `fetch_costs_response` above (day-grain
    `daily`/`daily_deltas` for the four daily categories, month-grain
    `vendor_saas`/`vendor_saas_deltas` array) -- but for EXACTLY
    `INTERNAL_ORG_IDS` (65, 780), always, regardless of whether either org
    has any row yet: unlike `fetch_costs_response`'s org-list (which is
    derived FROM what data exists), this feature's two orgs are a fixed,
    hardcoded scope, so an empty table still returns both orgs with every
    cell honestly `not_yet_run` -- never an empty `orgs` list, and never an
    error, for the "wiring ticket hasn't populated this table yet" case.

    `org_name` is looked up via the SAME `get_org_names` bulk lookup every
    other view uses -- honest about the fact that org 65/780 are R5-excluded
    from the customer-facing org-list resolution `org_name` syncs from, so
    they may well have NO synced name; that falls back to the same bare
    "Org {id}" display every other view already uses for an unsynced org,
    never a fabricated name."""
    from_day, to_day = validate_and_resolve_range(from_param, to_param)
    days = day_series(from_day, to_day)
    months = month_series(current_month_start(from_day), current_month_start(to_day))
    rows = _fetch_internal_org_rows(conn, periods=list(days) + list(months))
    rows_by_key = _index_rows(rows)
    org_names = get_org_names(conn, INTERNAL_ORG_IDS)

    orgs = []
    for org_id in INTERNAL_ORG_IDS:
        day_cells = {d: _build_org_daily_categories(rows_by_key, org_id, d) for d in days}
        vendor_saas_facts = _vendor_saas_month_facts(rows_by_key, org_id, months)
        orgs.append(
            {
                "org_id": str(org_id),
                "org_name": org_names.get(str(org_id)),
                "daily": {fmt_period(d, "day"): day_cells[d] for d in days},
                "daily_deltas": _daily_deltas(day_cells, days),
                "vendor_saas": vendor_saas_facts,
                "vendor_saas_deltas": _vendor_saas_deltas(vendor_saas_facts),
            }
        )

    return {
        "from_period": fmt_period(from_day, "day"),
        "to_period": fmt_period(to_day, "day"),
        "day_periods": [fmt_period(d, "day") for d in days],
        "vendor_saas_periods": [fmt_period(m) for m in months],
        "orgs": orgs,
    }


# ---------------------------------------------------------------------------
# tasks.md AW1 (specs/002-azure-live-cost-source) -- reads `azure_cost_line`
# for the per-resource detail behind a degraded Azure-sourced bucket (R6),
# raw SQL only -- this module never imports `app.persistence` (see the
# module docstring's "app/web talks to the datastore with its own raw SQL"
# note; tests/test_web_skeleton.py::
# test_web_package_imports_nothing_from_persistence_or_db_layer enforces
# this for the whole package, not just this function). `azure_cost_line`'s
# shape (run_id, period, bucket, resource_name, resource_group,
# resource_type, category, method, amount_usd, note, computed_at) is defined
# by `app/db/migrations/0011_azure_cost_line.sql` (AF2) and populated by
# `app/persistence/azure_cost_line.py::replace_period_lines` (AC2) --
# neither is touched or imported here. BW1 note: `azure_cost_line.period` is
# now day-grain (BF2 migration 0012 dropped its month-start CHECK) -- this
# query is period-agnostic (no grain assumption baked in), so it is
# unaffected by that change.
# ---------------------------------------------------------------------------

_AZURE_UNAVAILABLE_LINES_SQL = (
    "SELECT period, bucket, resource_name, resource_group, resource_type, category, note "
    "FROM azure_cost_line WHERE method = 'unavailable' AND bucket IS NOT NULL "
    "ORDER BY period, bucket, resource_name"
)


def _fetch_azure_detail_by_bucket(conn) -> List[dict]:
    """AW1 AC1 (R6/R5, spec 002; plan.md C6): every currently `unavailable`
    (excluded) Azure resource line that landed in one of the three
    Azure-sourced buckets, grouped once per `(bucket, period)` -- never once
    per org (design.md R5 "Edge -- count is a property of the group, not the
    org": every in-scope org sharing a bucket/period has the identical
    excluded-line list).

    `bucket IS NOT NULL` deliberately excludes R3-excluded audit-only lines
    (`bucket IS NULL`, DG-AZ-R3): those are never summed into any bucket's
    total, so they can never be the cause of a bucket's `pool_degraded` flag
    and are out of this gaps-view ticket's scope (they remain queryable in
    `azure_cost_line` directly for audit, per AC2's own contract).

    No period filter, matching `fetch_gaps_response`'s own pre-existing
    `cost_fact` queries below (also unfiltered -- "every currently
    blocked/degraded row", W2, already PASS) -- this keeps AC7's "always
    re-queried, never cached" contract for the WHOLE `/gaps` view, not just
    the part W2 already built.
    """
    with conn.cursor() as cur:
        cur.execute(_AZURE_UNAVAILABLE_LINES_SQL)
        rows = cur.fetchall()

    groups: Dict[Tuple[str, date], List[dict]] = {}
    for period, bucket, resource_name, resource_group, resource_type, category, note in rows:
        groups.setdefault((bucket, period), []).append(
            {
                "resource_name": resource_name,
                "resource_group": resource_group,
                "resource_type": resource_type,
                "category": category,
                "method": "unavailable",
                "note": note,
            }
        )

    return [
        {
            "cost_type": bucket,
            "period": fmt_period(period),
            "excluded_line_count": len(lines),
            "lines": lines,
        }
        for (bucket, period), lines in sorted(groups.items(), key=lambda kv: (kv[0][1], kv[0][0]))
    ]


def fetch_gaps_response(conn) -> dict:
    """`GET /api/gaps` (R9, AC1/4): every currently blocked `cost_fact` row,
    grouped by `blocked_reason`, plus every currently `pool_degraded` row --
    R9's stated test ("seeding known blocked states shows all, none silently
    missing") and ADR-0004 §2's "gaps view is the pool_degraded surfacing
    mechanism".

    BW1 note: this query is grain-agnostic (no assumption that `period` is a
    month-start baked in anywhere) and already selects `vendor_slice` as a
    raw, un-interpreted column, so `llm`'s new two-slice rows (ADR-0033 §1)
    surface here exactly like `vendor_saas`'s slices always have, with no
    code change required.

    AW1 AC1 (specs/002-azure-live-cost-source, R6/R5): also attaches
    `azure_detail_by_bucket` -- the per-resource Azure detail behind a
    degraded Azure-sourced bucket, read via `_fetch_azure_detail_by_bucket`
    above (raw SQL, never an `app.persistence` import). This is JSON-parity
    by construction: it is a field on THIS function's own return value, read
    by both the `/gaps` HTML route and the `/api/gaps` JSON route (see
    `app/web/main.py`) -- never something baked into `gaps_render.py`'s
    markup only.
    """
    with conn.cursor() as cur:
        cur.execute(
            "SELECT org_id, cost_type, vendor_slice, period, blocked_reason "
            "FROM cost_fact WHERE state = 'blocked' ORDER BY blocked_reason, period, org_id"
        )
        blocked_rows = cur.fetchall()
        cur.execute(
            "SELECT org_id, cost_type, vendor_slice, period FROM cost_fact "
            "WHERE pool_degraded ORDER BY period, cost_type, org_id"
        )
        degraded_rows = cur.fetchall()

    groups: Dict[str, List[dict]] = {}
    for org_id, cost_type, vendor_slice, period, blocked_reason in blocked_rows:
        entry = {
            "org_id": str(org_id),
            "cost_type": cost_type,
            "vendor_slice": vendor_slice,
            "period": fmt_period(period),
        }
        groups.setdefault(blocked_reason, []).append(entry)

    degraded = [
        {
            "org_id": str(org_id),
            "cost_type": cost_type,
            "vendor_slice": vendor_slice,
            "period": fmt_period(period),
        }
        for org_id, cost_type, vendor_slice, period in degraded_rows
    ]

    return {
        "blocked_count": len(blocked_rows),
        "pool_degraded_count": len(degraded_rows),
        "blocked_by_reason": [
            {"reason": reason, "count": len(entries), "entries": entries}
            for reason, entries in sorted(groups.items(), key=lambda kv: kv[0] or "")
        ],
        "pool_degraded": degraded,
        "azure_detail_by_bucket": _fetch_azure_detail_by_bucket(conn),
    }


def fetch_allocation_rules_response(conn) -> dict:
    """`GET /api/allocation-rules` (R10, AC1/5): every ACTIVE allocation_rule
    row. DG-ZEROBILL-AUDIT (ADR-0015, resolved): deliberately no bill-total /
    measured-pool-total field anywhere in this response."""
    with conn.cursor() as cur:
        cur.execute(
            "SELECT cost_type, vendor_slice, method_name, description FROM allocation_rule "
            "WHERE active ORDER BY cost_type, vendor_slice NULLS FIRST"
        )
        rows = cur.fetchall()
    return {
        "rules": [
            {
                "cost_type": cost_type,
                "vendor_slice": vendor_slice,
                "method_name": method_name,
                "description": description,
            }
            for cost_type, vendor_slice, method_name, description in rows
        ]
    }


# ---------------------------------------------------------------------------
# tasks.md W8 -- the real, read-only `/allocation-rules` view (R10; RK4;
# ADR-0015 / DG-ZEROBILL-AUDIT resolved). Reuses `fetch_allocation_rules_response`
# above verbatim -- no second SQL statement, no re-derived query.
# ---------------------------------------------------------------------------

ALLOCATION_RULE_CATEGORY_LABELS = {
    "llm": "LLM",
    "infra_storage": "Storage",
    "infra_shared": "Shared Infra",
    "data_pipeline": "Data Pipeline",
    "vendor_saas": "Vendor / SaaS",
}
ALLOCATION_RULE_CATEGORY_ORDER = (
    "llm", "infra_storage", "infra_shared", "data_pipeline", "vendor_saas",
)


def _allocation_rule_row_html(rule: dict) -> str:
    """One `<li>` per active row (W8 AC1/AC2). `kind` ("direct" vs "pooled")
    is derived textually from `method_name` -- F6 (QA-PASS) already seeds
    "direct (...)" for the llm row and "pooled, ..." for the other four
    rows, so this reads that existing plain-language distinction rather
    than hardcoding a second classification of which category is direct.
    `provisional` (RK4/AC2) is likewise read from the seeded
    method_name/description text (no dedicated schema flag exists for it --
    see 0005_allocation_rule.sql) and rendered as an explicit, visible
    caveat, not merely implied."""
    method_name = rule["method_name"] or ""
    description = rule.get("description") or ""
    vendor_slice = rule.get("vendor_slice")
    slice_attr = f' data-vendor-slice="{vendor_slice}"' if vendor_slice else ""
    is_direct = method_name.strip().lower().startswith("direct")
    kind = "direct" if is_direct else "pooled"
    kind_label = "Direct" if is_direct else "Pooled / manual"
    provisional = "PROVISIONAL" in method_name.upper() or "PROVISIONAL" in description.upper()
    # Design-refresh pass: reuses `theme.py`'s shared `.pill` component (the
    # SAME class `totals_render.py`'s own "chip pill provisional" qualifier
    # already renders for this identical concept -- a provisional,
    # unbenchmarked proxy) instead of a page-private `.caveat.provisional-
    # proxy` span, so "provisional" reads with the same color/shape
    # everywhere on the dashboard, not a third, independently-styled surface.
    caveat_html = (
        '<span class="pill expected">Provisional, unbenchmarked proxy '
        "-- not a validated allocation key.</span>"
        if provisional else ""
    )
    slice_label = f"{vendor_slice.capitalize()}: " if vendor_slice else ""
    return (
        f'<li class="allocation-rule-row" data-cost-type="{rule["cost_type"]}" '
        f'data-kind="{kind}"{slice_attr} '
        f'data-provisional="{"true" if provisional else "false"}">'
        f'<span class="kind-badge">{kind_label}</span> '
        f"<strong>{slice_label}{method_name}</strong>"
        f"<p>{description}</p>"
        f"{caveat_html}"
        "</li>"
    )


# ---------------------------------------------------------------------------
# Design-refresh pass -- scoped, theme-token-driven CSS for this page only,
# mirroring `totals_render.py`/`org_render.py`/`llm_model_render.py`'s own
# per-page `<style>` convention. Before this pass, `/allocation-rules` was one
# of the two remaining real (non-stub) views that never imported `theme` at
# all and rendered as unstyled default-browser HTML.
# ---------------------------------------------------------------------------

_ALLOCATION_RULES_STYLE_HTML = """<style>
.allocation-rules-report { color:var(--ink); font-size:14px; max-width:92ch; }
.allocation-rules-report * { box-sizing:border-box; }
.allocation-rules-report .allocation-rules-note { color:var(--ink-2); font-size:13.5px; max-width:88ch;
  background:var(--surface-2); border:1px solid var(--border); border-radius:var(--radius-control); padding:10px 14px;
  margin:0 0 16px; }
.allocation-rules-report .allocation-rule-category { background:var(--surface); border:1px solid var(--border);
  border-radius:var(--radius-card); box-shadow:var(--shadow-card); padding:14px 18px; margin:0 0 14px; }
.allocation-rules-report .allocation-rule-category h3 { margin:0 0 8px; font-size:16px; }
.allocation-rules-report ul.allocation-rule-list { list-style:none; margin:0; padding:0; }
.allocation-rules-report .allocation-rule-row { padding:10px 0; border-top:1px solid var(--border); }
.allocation-rules-report .allocation-rule-row:first-child { border-top:0; }
.allocation-rules-report .allocation-rule-row p { color:var(--ink-2); font-size:12.5px; margin:4px 0 0;
  max-width:80ch; }
.allocation-rules-report .allocation-rule-row-empty { color:var(--muted); font-style:italic; font-size:13px;
  padding:8px 0; }
.allocation-rules-report .kind-badge { display:inline-block; font-size:10.5px; font-weight:600;
  text-transform:uppercase; letter-spacing:0.04em; color:var(--muted); background:var(--surface-2);
  border:1px solid var(--border); border-radius:4px; padding:1px 6px; margin-right:8px; }
.allocation-rules-report .pill { margin-top:6px; }
</style>"""


def render_allocation_rules_body_html(data: dict) -> str:
    """The `/allocation-rules` view's HTML body (W8 AC1-AC4): a read-only,
    plain-language listing of every ACTIVE `allocation_rule` row, grouped
    by the five categories (`vendor_saas` expands to its 3 slices -- 7 rows
    total). Takes the SAME `data` dict `fetch_allocation_rules_response`
    returns (not a second, independently-shaped structure), so this HTML
    can never show a field the JSON API (`GET /api/allocation-rules`)
    doesn't also carry, and can never show a bill-total / measured-pool-
    total figure -- there is structurally nothing here to render one from
    (AC4 / DG-ZEROBILL-AUDIT, ADR-0015 resolved).

    AC3: no `<form>`, `<button>`, `<input>`, or submitting link anywhere in
    this markup -- purely descriptive text and `<li>`/`<span>`/`<p>`
    elements.

    Design-refresh pass: this page's own `_ALLOCATION_RULES_STYLE_HTML`
    styles it (so it is no longer unstyled default-browser HTML) -- the
    shared `theme.THEME_STYLE_BLOCKS` dark-by-default token palette +
    shared `.pill` component (also used by `totals_render.py`/
    `org_render.py`/`llm_model_render.py`) is now injected once, globally,
    by `main._shell_html` (Ticket 2), not re-imported here.
    """
    by_category: Dict[str, list] = {}
    for rule in data["rules"]:
        by_category.setdefault(rule["cost_type"], []).append(rule)

    sections = []
    for cost_type in ALLOCATION_RULE_CATEGORY_ORDER:
        rules = by_category.get(cost_type, [])
        label = ALLOCATION_RULE_CATEGORY_LABELS[cost_type]
        if not rules:
            # Honest "no data yet" for a category with no active rule row,
            # never a fabricated method (same discipline as every other
            # view's not_yet_run/blocked handling).
            rows_html = '<li class="allocation-rule-row-empty">No active method on record.</li>'
        else:
            rows_html = "".join(_allocation_rule_row_html(rule) for rule in rules)
        sections.append(
            f'<section class="allocation-rule-category" data-cost-type="{cost_type}">'
            f"<h3>{label}</h3>"
            f'<ul class="allocation-rule-list">{rows_html}</ul>'
            "</section>"
        )
    return (
        _ALLOCATION_RULES_STYLE_HTML
        + '<div class="allocation-rules-report">'
        + '<p class="allocation-rules-note">Read-only: this page states each '
          "category's CURRENT allocation method in plain language. There is "
          "no control here to edit, submit, or override a method.</p>"
        + "".join(sections)
        + "</div>"
    )


# ---------------------------------------------------------------------------
# tasks.md W9 -- `GET /api/unattributed` + the real `/unattributed` view
# (R11/R14; ADR-0007 §3; DG-R11-PCT resolved; ADR-0033 §3). BW1 REWRITE:
# `unattributed_llm` is now day-grain (it only ever holds `llm`, one of the
# four daily categories, BF2 migration 0012 dropped its month-start CHECK)
# and gains a `vendor` dimension (ADR-0033 §3) -- one row per (day, vendor)
# going forward. Same ADR-0020 range contract as `/api/costs` (reuses
# `validate_and_resolve_range`/`day_series` rather than a second,
# drift-prone copy).
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class _UnattributedRow:
    period: date
    state: str
    amount_usd: Optional[Decimal]  # NULL iff state == "blocked" (F7/C9, 0009)
    pct_of_llm: Optional[Decimal]  # NULL iff blocked, OR iff computed with a
    # genuinely $0 total-LLM denominator this period (DG-R11-PCT, ADR-0007
    # §3) -- the two NULL cases are disambiguated by `state`, never conflated.
    blocked_reason: Optional[str]  # NULL iff state == "computed"
    # BW1/ADR-0033 §3: NULL iff a pre-cutover legacy aggregate row. Placed
    # LAST with a default so every pre-BW1 keyword-only construction of this
    # dataclass (tests/test_costs_api.py's own `_row` helper included) keeps
    # working unchanged -- only `_fetch_unattributed_rows` (below) ever
    # actually passes a real `vendor` value.
    vendor: Optional[str] = None


def _fetch_unattributed_rows(
    conn, periods: Sequence[date]
) -> Dict[Tuple[date, Optional[str]], _UnattributedRow]:
    if not periods:
        return {}
    with conn.cursor() as cur:
        cur.execute(
            "SELECT period, vendor, state, amount_usd, pct_of_llm, blocked_reason "
            "FROM unattributed_llm WHERE period = ANY(%(periods)s)",
            {"periods": list(periods)},
        )
        rows = cur.fetchall()
    return {
        (r[0], r[1]): _UnattributedRow(
            period=r[0], vendor=r[1], state=r[2], amount_usd=r[3], pct_of_llm=r[4], blocked_reason=r[5]
        )
        for r in rows
    }


def _unattributed_cell_from_row(row: Optional[_UnattributedRow]) -> dict:
    """W9 AC1-4: one `/api/unattributed` per-(period, vendor) cell.

    Deliberately carries ONLY the three ADR-0007 states (computed/blocked/
    not_yet_run) plus raw `$`/`%` -- NO severity/SLA-threshold field
    anywhere on this cell, ever (AC1; R11's test -- the UI renders a plain
    value, no color-coded severity). Three genuinely distinct conditions,
    never conflated with one another:

      - No row at all this (period, vendor) -> `not_yet_run` (never
        computed -- distinct from both cases below).
      - `state == 'blocked'` (C9's Langfuse-outage write path) -> the
        persisted `blocked_reason` is surfaced here, never silently
        dropped, never rendered as a fake `$0` (AC3). No `amount_usd`/
        `pct_of_llm` key at all on a blocked cell -- there is no real
        figure to show.
      - `state == 'computed'` -> a real number. `amount_usd`/`pct_of_llm`
        can legitimately BOTH be a genuine `0`/`Decimal("0")` (AC2: 100%
        attribution -- the ONE place in this app a literal `$0.00` is the
        honest rendering, distinct from ADR-0012's Computed-$0 exception
        elsewhere) -- OR `pct_of_llm` can be `None` while `amount_usd` is
        still a real (possibly zero) number: that is DG-R11-PCT (ADR-0007
        §3, RESOLVED) -- total LLM spend for the period is itself
        genuinely `$0`, the unattributed/total ratio is UNDEFINED, and it
        renders as an explicit `null`, NEVER a fabricated `"0%"` (AC4).
    """
    if row is None:
        return {"state": STATE_NOT_YET_RUN}
    if row.state == STATE_BLOCKED:
        return {
            "state": STATE_BLOCKED,
            "blocked_reason": row.blocked_reason,
        }
    return {
        "state": STATE_COMPUTED,
        "amount_usd": row.amount_usd,
        # `None` is passed through as-is (renders JSON `null`) -- ADR-0007
        # §3 / DG-R11-PCT: never coerced to a fabricated numeric `0`.
        "pct_of_llm": row.pct_of_llm,
    }


def _unattributed_period_cell(
    rows_by_key: Dict[Tuple[date, Optional[str]], _UnattributedRow], day: date
) -> dict:
    """BW1/ADR-0033 §3: one day's unattributed cell, split per-(period,
    vendor) -- `openai`/`anthropic` are ALWAYS present keys (not_yet_run if
    no row exists for that vendor yet); `legacy_aggregate` is present ONLY
    when a pre-cutover NULL-vendor row exists for this exact day, mirroring
    `_llm_cell`'s identical treatment of legacy `cost_fact` rows -- an
    explicit, distinct field, never silently split across the two vendors
    it was never actually attributed to."""
    cell = {vendor: _unattributed_cell_from_row(rows_by_key.get((day, vendor))) for vendor in LLM_VENDOR_SLICES}
    legacy_row = rows_by_key.get((day, None))
    if legacy_row is not None:
        cell["legacy_aggregate"] = _unattributed_cell_from_row(legacy_row)
    return cell


def fetch_unattributed_response(conn, *, from_param: Optional[str], to_param: Optional[str]) -> dict:
    """`GET /api/unattributed` (R11/R14, W9 AC1-4; BW1 REWRITE: day-grain +
    per-(period, vendor) -- ADR-0033 §3).

    The SAME function backs both the JSON API and the real `/unattributed`
    HTML view (W1 AC1 / W2's "one shared data function per view"
    precedent) -- `app/web/main.py`'s two route handlers each call this and
    nothing else, so they cannot drift apart (R18 parity).
    """
    from_day, to_day = validate_and_resolve_range(from_param, to_param)
    days = day_series(from_day, to_day)
    rows_by_key = _fetch_unattributed_rows(conn, days)

    period_cells = {fmt_period(d, "day"): _unattributed_period_cell(rows_by_key, d) for d in days}

    return {
        "from_period": fmt_period(from_day, "day"),
        "to_period": fmt_period(to_day, "day"),
        "periods": [fmt_period(d, "day") for d in days],
        "unattributed": period_cells,
    }


# ---------------------------------------------------------------------------
# Design-refresh pass -- scoped, theme-token-driven CSS for this page only,
# mirroring the other real pages' per-page `<style>` convention. Deliberately
# carries NO color rule for `.state`/severity of any kind (see
# `render_unattributed_body_html`'s own docstring below -- W9 AC1 forbids
# color-coded severity on this specific page, a constraint this design-
# refresh pass preserves rather than overrides) -- only layout/typography/
# the dark-by-default background this page never had before.
# ---------------------------------------------------------------------------

_UNATTRIBUTED_STYLE_HTML = """<style>
.unattributed-report { color:var(--ink); font-size:14px; max-width:96ch; }
.unattributed-report * { box-sizing:border-box; }
.unattributed-report .unattributed-note { color:var(--ink-2); font-size:13.5px; max-width:88ch;
  background:var(--surface-2); border:1px solid var(--border); border-radius:var(--radius-control); padding:10px 14px;
  margin:0 0 16px; }
.unattributed-report table { border-collapse:collapse; width:100%; font-size:13px;
  background:var(--surface); border:1px solid var(--border); border-radius:var(--radius-card);
  box-shadow:var(--shadow-card); overflow:hidden; }
.unattributed-report table th, .unattributed-report table td {
  padding:10px 14px; border-bottom:1px solid var(--border); text-align:left; }
.unattributed-report table thead th { color:var(--muted); font-size:11px;
  text-transform:uppercase; letter-spacing:0.04em; font-weight:600; background:var(--surface-2); }
.unattributed-report table tbody tr:last-child td { border-bottom:0; }
.unattributed-report table td.num, .unattributed-report table th.num {
  text-align:right; font-family:var(--font-mono); font-variant-numeric:tabular-nums; }
.unattributed-report .legend { display:flex; flex-wrap:wrap; gap:12px; margin-bottom:12px; font-size:12px; color:var(--ink-2); }
.unattributed-report .legend .swatch { width:10px; height:10px; border-radius:2px; display:inline-block; margin-right:5px; vertical-align:-1px; }
.unattributed-report .legend .swatch.hatched { background:repeating-linear-gradient(45deg,var(--muted),var(--muted) 2px,transparent 2px,transparent 5px); border:1px solid var(--muted); }
.unattributed-report .chart-card { background:var(--surface); border:1px solid var(--border); border-radius:var(--radius-card); box-shadow:var(--shadow-card); padding:16px 16px 8px; margin:0 0 16px; }
.unattributed-report .scroll-x { overflow-x:auto; }
.unattributed-report svg text { font-family:var(--font-mono); }
.unattributed-report .axis-label { fill:var(--muted); font-size:10px; }
.unattributed-report .gridline { stroke:var(--grid); stroke-width:1; }
.unattributed-report .baseline { stroke:var(--muted); stroke-width:1; }
.unattributed-report .hatch-bg { fill:var(--surface-2); }
.unattributed-report .hatch-line { stroke:var(--muted); stroke-width:2; }
.unattributed-report .seg-degraded { stroke:var(--warning); stroke-width:1.5; stroke-dasharray:2,2; }
.unattributed-report .seg-blocked { stroke:var(--muted); stroke-width:1; stroke-dasharray:3,2; }
.unattributed-report details.table-toggle { margin-top:8px; }
.unattributed-report details.table-toggle summary { cursor:pointer; font-size:12px; color:var(--ink-2); font-weight:600; width:fit-content; }
.unattributed-report table.data-table td.blocked-cell { color:var(--expected); font-style:italic; }
.unattributed-report table.data-table td.not-yet-run-cell { color:var(--muted); font-style:italic; }
.unattributed-report .chart-empty { color:var(--ink-2); font-style:italic; margin:0 0 16px; }
</style>"""


def render_unattributed_body_html(data: dict) -> str:
    """The `/unattributed` view's HTML body (W9 AC1; BW1: per-(period,
    vendor)): a plain table, one row per (period, vendor) -- plus an extra
    row for a period's `legacy_aggregate`, when present -- naming its
    ADR-0007 state and -- when computed -- its raw `$`/`%` only. Deliberately
    NO CSS class naming a severity/urgency tier, NO color styling, NO
    threshold/SLA comparison anywhere in this markup (AC1's "plain value, no
    color-coded severity" requirement) -- the only thing distinguishing rows
    is the plain-text state word itself.

    Takes the SAME `data` dict `fetch_unattributed_response` returns (not a
    second, independently-shaped structure), so the HTML can never show
    something the JSON API doesn't also carry.

    Design-refresh pass: the shared `theme.THEME_STYLE_BLOCKS` token palette
    (dark-by-default background/typography every other real page already
    has) is now injected once, globally, by `main._shell_html` (Ticket 2),
    not re-emitted here; this page's own `_UNATTRIBUTED_STYLE_HTML` still
    right-aligns/tabular-nums-formats the `$`/`%` column via a plain `.num`
    class -- deliberately NOT the shared `.pill`/severity-color component
    (that would reintroduce the color-coded severity AC1 explicitly forbids
    on this one page; see this ticket's completion report for why `/gaps`
    and `/allocation-rules` get pills but this page does not).
    """
    def _detail(cell: dict) -> str:
        state = cell["state"]
        if state == STATE_NOT_YET_RUN:
            return "not yet run"
        if state == STATE_BLOCKED:
            return f"blocked -- {cell['blocked_reason']}"
        amount = cell["amount_usd"]
        pct = cell["pct_of_llm"]
        # AC4/DG-R11-PCT: an undefined (zero-denominator) ratio renders the
        # explicit word "n/a" -- never a fabricated "0%". AC2: a REAL zero
        # ratio (a Decimal, not None) renders as an ordinary computed
        # "0.00%", indistinguishable in kind from any other computed
        # percentage.
        pct_text = "n/a" if pct is None else f"{(Decimal(pct) * 100):.2f}%"
        return f"${Decimal(amount):.2f} / {pct_text}"

    def _detail_td_class(cell: dict) -> str:
        # Only a genuinely computed $/% figure gets the mono/tabular-nums
        # treatment -- "not yet run"/"blocked -- <reason>" stay plain body
        # text (no numeric alignment claim to make about prose).
        return "num" if cell["state"] == STATE_COMPUTED else ""

    rows_html = []
    for period in data["periods"]:
        cell = data["unattributed"][period]
        for vendor in LLM_VENDOR_SLICES:
            vendor_cell = cell[vendor]
            rows_html.append(
                f"<tr><td>{period}</td><td>{vendor}</td>"
                f'<td>{vendor_cell["state"]}</td>'
                f'<td class="{_detail_td_class(vendor_cell)}">{_detail(vendor_cell)}</td></tr>'
            )
        if "legacy_aggregate" in cell:
            legacy_cell = cell["legacy_aggregate"]
            rows_html.append(
                f"<tr><td>{period}</td><td>aggregate (pre-vendor-split)</td>"
                f'<td>{legacy_cell["state"]}</td>'
                f'<td class="{_detail_td_class(legacy_cell)}">{_detail(legacy_cell)}</td></tr>'
            )
    table = (
        "<table><thead><tr><th>Period</th><th>Vendor</th><th>State</th>"
        '<th class="num">Unattributed $ / %</th></tr></thead>'
        f"<tbody>{''.join(rows_html)}</tbody></table>"
    )
    # Per-day stacked chart of the two fixed vendor slices (`legacy_aggregate`
    # is excluded -- it's not a fixed series slot, only `openai`/`anthropic`
    # get a chart series; the legacy-aggregate row, when present, still shows
    # in the plain table below unchanged). Same shared helper `/orgs/{id}`
    # uses (BW2) -- no new chart-rendering logic here, no severity/SLA color:
    # the two `var(--c-llm)`/`var(--c-vendor)` swatches distinguish vendor
    # IDENTITY only, matching this helper's existing, already-shipped use.
    daily = {
        period: {vendor: data["unattributed"][period][vendor] for vendor in LLM_VENDOR_SLICES}
        for period in data["periods"]
    }
    chart = charts.render_stacked_day_chart_html(
        data["periods"],
        daily,
        series=[
            ("openai", "OpenAI", "--c-llm"),
            ("anthropic", "Anthropic", "--c-vendor"),
        ],
        attr_name="vendor",
        empty_message="No vendor has run yet for any day in this range.",
    )
    return (
        _UNATTRIBUTED_STYLE_HTML
        + '<div class="unattributed-report">'
        + '<p class="unattributed-note">Unattributed LLM spend for the selected '
          "range, per vendor (R14) -- raw $ and % only, no severity/SLA "
          'color-coding (R11). A "aggregate (pre-vendor-split)" row appears '
          "only for a period that still carries a pre-cutover, "
          "not-yet-vendor-split legacy figure (ADR-0033) -- never silently "
          "merged into either vendor's own figure.</p>"
        + chart
        + table
        + "</div>"
    )


# ---------------------------------------------------------------------------
# BW3 AC1 (spec 003 R15/R16/R17; plan.md C8; design.md §4, OQ-A4) --
# dashboard-wide (never per-org) per-(vendor, model) LLM breakdown, read
# straight off `llm_model_cost_line` (BC5's already-built writer). Rendered
# by `app/web/llm_model_render.py`, wired at `GET /llm-models` / `GET
# /api/llm-models` (app/web/main.py).
# ---------------------------------------------------------------------------

def _sum_llm_model_lines(conn, periods: Sequence[date]) -> Dict[str, List[dict]]:
    """Per-(vendor, model) sums off `llm_model_cost_line` for `periods`
    (every day the requested range touches), grouped by vendor.

    Dashboard-wide by construction (OQ-A4, design.md §4): `llm_model_
    cost_line` has no `org_id` column at all (ADR-0033 §2 -- the per-model
    split is a vendor-wide fact, not an org-scoped one), so there is no org
    filter/exclusion to apply here -- R18's org-exclusion is entirely an
    upstream (per-org `cost_fact`/`unattributed_llm`) concern, one level
    above this table.
    """
    by_vendor: Dict[str, List[dict]] = {vendor: [] for vendor in LLM_VENDOR_SLICES}
    if not periods:
        return by_vendor
    with conn.cursor() as cur:
        cur.execute(
            "SELECT vendor, model, method, SUM(amount_usd) AS amount_usd "
            "FROM llm_model_cost_line WHERE period = ANY(%(periods)s) "
            "GROUP BY vendor, model, method ORDER BY vendor, amount_usd DESC",
            {"periods": list(periods)},
        )
        rows = cur.fetchall()
    for vendor, model, method, amount in rows:
        by_vendor.setdefault(vendor, []).append(
            {"model": model, "method": method, "amount_usd": amount}
        )
    return by_vendor


def fetch_llm_model_breakdown_response(
    conn, *, from_param: Optional[str], to_param: Optional[str]
) -> dict:
    """`GET /llm-models` / `GET /api/llm-models` (BW3 AC1; R15/R16/R17).

    Driven by the SAME day-range picker/validation contract the four daily
    categories already use (`validate_and_resolve_range` + `day_series`,
    BW1) -- no new range-parsing logic invented for this view; an invalid
    range raises the SAME `PeriodRangeError` (mapped to an explicit `400` by
    the route, exactly like `/totals`/`/unattributed`).

    Shape:
      {
        "from_period": "YYYY-MM-DD", "to_period": "YYYY-MM-DD",
        "vendors": [
          {"vendor": "openai", "has_data": bool,
           "vendor_total_usd": Decimal,
           "models": [{"model": str, "method": str, "amount_usd": Decimal}, ...]},
          {"vendor": "anthropic", ...},
        ],
        "overall_llm_total_usd": Decimal,
      }

    R17 RECONCILIATION DESIGN CALL (flagged explicitly, not a silent
    invention): each vendor's `vendor_total_usd` is computed as the SUM of
    that SAME vendor's OWN `llm_model_cost_line` rows for the range --
    it is NOT independently re-fetched from a second oracle. This is
    intentional, not a shortcut: BC1 AC3 / BC2 AC3 both already assert
    `sum(by_model amounts) == total_usd` (within rounding) at the moment a
    vendor's real Admin API total is first computed, and BC5's writer
    persists exactly that already-reconciled breakdown (see
    app/persistence/llm_model_cost_line.py's own module docstring: "SUM(lines)
    == that vendor's cost_fact slice total for the day == the vendor's real
    Admin total" is the invariant the UPSTREAM caller holds, not this read
    path). So this sum IS the vendor's real total, definitionally, and
    rendering it as "vendor real total" plus "sum of the rows below" is
    showing the SAME already-reconciled figure twice, at two levels of
    detail -- exactly what design.md §4's own worked mockup depicts (a
    vendor-total line immediately followed by per-model rows that foot to
    it), not a fabricated second source.

    A genuinely INDEPENDENT cross-check against `cost_fact`'s per-org `llm`
    slices (summed across all in-scope orgs + `unattributed_llm`) was
    deliberately NOT added: `cost_fact` rows are Langfuse-GATED (R13 blocks
    EVERY vendor's slice, for every org, on a Langfuse/proxy outage), while
    `llm_model_cost_line` is explicitly Langfuse-INDEPENDENT by design
    (app.compute.llm_cost's own "LANGFUSE-INDEPENDENT MODEL BREAKDOWN"
    section -- persisted whenever a vendor's OWN Admin API call succeeded,
    even on a day Langfuse itself was fully down). Cross-checking the two
    would produce a FALSE-looking mismatch on exactly that day (model
    breakdown present, `cost_fact` all-Blocked), not a true one -- flagged
    here, and in this ticket's completion report, as a considered scope
    boundary for qa-engineer/product-owner to revisit, not an oversight.
    """
    from_day, to_day = validate_and_resolve_range(from_param, to_param)
    days = day_series(from_day, to_day)
    by_vendor_rows = _sum_llm_model_lines(conn, days)

    vendors_out: List[dict] = []
    overall_total = Decimal("0")
    for vendor in LLM_VENDOR_SLICES:
        models = by_vendor_rows.get(vendor, [])
        vendor_total = sum((m["amount_usd"] for m in models), Decimal("0"))
        overall_total += vendor_total
        vendors_out.append({
            "vendor": vendor,
            "has_data": bool(models),
            "vendor_total_usd": vendor_total,
            "models": models,
        })

    return {
        "from_period": fmt_period(from_day, grain="day"),
        "to_period": fmt_period(to_day, grain="day"),
        "vendors": vendors_out,
        "overall_llm_total_usd": overall_total,
    }


def _reap_stale_running_job_runs(conn) -> List[int]:
    """C10 AC1/AC2/AC3 (ADR-0018 SS4 / ADR-0019 SS3 / ADR-0023 SS4): the
    "job-status read-time staleness rule" reconciliation trigger point --
    reconciles every `job_run` row still `status='running'` whose
    `started_at` is older than ITS OWN GRAIN'S max age to `status='failed'`,
    with an explicit "presumed-crashed" reason recorded in `stats`.

    This is a DELIBERATE, self-contained REIMPLEMENTATION of the identical
    compare-and-set UPDATE `app.persistence.job_run.reap_stale_running_runs`
    issues (that function is `worker.scheduler.enqueue_run`'s own
    "startup sweep" trigger point) -- NOT a shared import, because this
    package is forbidden from importing `app.persistence`
    (tests/test_web_skeleton.py::
    test_web_package_imports_nothing_from_persistence_or_db_layer enforces
    that this module talks to the datastore with its own raw SQL, matching
    its established convention, never a second persistence-layer
    dependency).

    BW3 fix (gap BC7 explicitly flagged, tasks.md): BC7 made the
    persistence-layer twin per-GRAIN-aware (`grain='day'` rows reaped at
    `get_day_grain_job_run_max_age_hours()`, default 1h; `grain='month'`
    rows at `get_job_run_max_age_hours()`, default 5h, UNCHANGED) but never
    updated this reimplementation to match, so a hung day-run sat un-reaped
    for up to 5h on THIS read path even though the worker-side reaper would
    have caught it at 1h. The `CASE WHEN grain = 'day' THEN ... ELSE ... END`
    predicate below is copied VERBATIM (same shape, same two config getters)
    from `app.persistence.job_run.reap_stale_running_runs` -- read directly
    from that module, not re-derived -- so both reapers agree on exactly
    which rows are stale regardless of which one runs first (AC3: whichever
    transaction's UPDATE commits first flips the row's `status` off
    `'running'`, so the other call's identical predicate simply no longer
    matches it -- no double-write, no race). Unlike the persistence-layer
    twin, this call site has no override parameters (`max_age=`/
    `day_max_age=`/`month_max_age=`) -- it always resolves both bounds fresh
    from the two config getters, matching this function's own pre-existing
    (no-override) contract.

    Returns the list of reaped `job_run.id`s (empty if none were stale).
    """
    day_max_age = timedelta(hours=get_day_grain_job_run_max_age_hours())
    month_max_age = timedelta(hours=get_job_run_max_age_hours())
    reap_stats = {
        "reap_reason": "presumed-crashed",
        "error": (
            f"presumed-crashed: job_run.status was still 'running' after exceeding "
            f"MAX_RUN_AGE (day={day_max_age}, month={month_max_age})"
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
            {"stats": json.dumps(reap_stats), "day_max_age": day_max_age, "month_max_age": month_max_age},
        )
        reaped_ids = [row[0] for row in cur.fetchall()]
    conn.commit()
    return reaped_ids


_GRAIN_STATUS_LABELS = {
    "day": "Daily categories",
    "month": "Vendor/SaaS (monthly)",
}


def _grain_job_status_block(conn, grain: str, c14_status_pass: bool) -> dict:
    """BW3 AC3 (spec 003 R2's job-status consequence; design.md §5; ADR-0031
    §4): the newest `job_run` row of exactly ONE grain (`'day'` or
    `'month'`), rendered through the SAME succeeded/failed/running/
    no-run-yet vocabulary `fetch_job_status_response`'s own top-level fields
    already use -- so a grain-scoped line never invents a fifth state or a
    different wording convention.

    ADR-0031 §4's own worked example names this block's two labels
    literally ("Daily categories: last run …" / "Vendor/SaaS (monthly): last
    run …") -- `message` is built WITH that label prefix baked in here, in
    the data layer, so `app/web/main.py`'s rendering renders it verbatim
    (R18 parity -- no separate wording invented in the render layer, same
    discipline this module's existing top-level `message` field already
    established).

    Assumes `_reap_stale_running_job_runs(conn)` already ran earlier in this
    same request (true for both call sites in this module) -- a `running`
    row past its own grain's MAX_RUN_AGE is therefore never rendered "in
    progress" here either.
    """
    label = _GRAIN_STATUS_LABELS[grain]
    with conn.cursor() as cur:
        cur.execute(
            "SELECT id, trigger, triggered_by, period, status, started_at, finished_at "
            "FROM job_run WHERE grain = %(grain)s ORDER BY started_at DESC LIMIT 1",
            {"grain": grain},
        )
        row = cur.fetchone()

    if row is None:
        return {
            "grain": grain,
            "status": "no_run_yet",
            "run_id": None,
            "trigger": None,
            "triggered_by": None,
            "period": None,
            "started_at": None,
            "finished_at": None,
            "period_trustworthy": False,
            "message": f"{label}: no run has completed yet.",
        }

    run_id, trigger, triggered_by, period, status, started_at, finished_at = row

    if status == "succeeded":
        message = f"{label}: last run completed at {finished_at.isoformat()}."
    elif status == "failed":
        message = f"{label}: last run failed at {finished_at.isoformat()}. See the cost-gaps view for detail."
    else:  # running
        message = f"{label}: a run is currently in progress (started {started_at.isoformat()})."

    return {
        "grain": grain,
        "status": status,
        "run_id": run_id,
        "trigger": trigger,
        "triggered_by": triggered_by,
        "period": fmt_period(period, grain=grain),
        "period_trustworthy": bool(c14_status_pass),
        "started_at": started_at.isoformat(),
        "finished_at": finished_at.isoformat() if finished_at else None,
        "message": message,
    }


def fetch_job_status_response(conn, c14_status_pass: bool = False) -> dict:
    """`GET /api/job-status` (R12, AC1/8/9).

    AC8 / ADR-0023 §3: selects the NEWEST `job_run` row (`ORDER BY
    started_at DESC LIMIT 1`) -- built against the CURRENT reality of one
    `job_run` per trigger (C13's multi-row-per-sweep is not built yet, per
    tasks.md's live status at the time this ticket was built; C10's reaper
    IS built -- see `_reap_stale_running_job_runs` below), but written
    against the "newest job_run" query pattern so it is forward-compatible
    once a scheduled tick starts writing N rows per sweep.

    AC9 / ADR-0022: `job_run.period` is only a fully trustworthy label of
    "this month was actually recomputed" once C14 lands (the seam that
    threads one resolved period into BOTH `job_run.period` and every
    produced `cost_fact.period`). `c14_status_pass` is passed in explicitly
    by the caller (never inferred from this module) reflecting tasks.md's
    OWN recorded C14 status at deploy/request time -- when False (the
    default, matching this ticket's build-time reality), the response
    carries `period_trustworthy: false` and the rendered `message` never
    claims a month was recomputed on the strength of a succeeded `job_run`
    alone; it states only the run's own status and timestamp.

    C10 AC2 (ADR-0018 SS4): `_reap_stale_running_job_runs(conn)` runs FIRST,
    before the SELECT below, so a `running` row whose `started_at` is
    already older than MAX_RUN_AGE is never rendered "in progress" here
    even if no new run has started since it went stale (the other
    reconciliation trigger point, `worker.scheduler.enqueue_run`'s own
    startup-of-run call). This is the SAME `conn` this request already
    opened (`app.web.costs_api.connection()`), so the reap's own commit and
    this SELECT observe a single consistent request-scoped connection, not
    two independent ones.
    """
    _reap_stale_running_job_runs(conn)
    with conn.cursor() as cur:
        cur.execute(
            "SELECT id, trigger, triggered_by, period, status, started_at, finished_at, grain "
            "FROM job_run ORDER BY started_at DESC LIMIT 1"
        )
        row = cur.fetchone()

    # BW3: grain-scoped blocks, computed regardless of whether the
    # newest-overall row above exists -- these are two INDEPENDENT selections
    # (newest `grain='day'` row, newest `grain='month'` row), so either can
    # be populated even when the other (or the newest-overall row) is not.
    grain_blocks = {
        "last_daily_run": _grain_job_status_block(conn, "day", c14_status_pass),
        "last_monthly_run": _grain_job_status_block(conn, "month", c14_status_pass),
    }

    if row is None:
        # design.md R12 "Empty" state -- no ADR gives this copy, so this is
        # an honest, minimal placeholder (OQ-R12-1, open), not a fabricated
        # success/failure.
        return {
            "status": "no_run_yet",
            "run_id": None,
            "trigger": None,
            "period": None,
            "started_at": None,
            "finished_at": None,
            "period_trustworthy": False,
            "message": "No run has completed yet.",
            **grain_blocks,
        }

    run_id, trigger, triggered_by, period, status, started_at, finished_at, grain = row

    # ADR-0016: explicit, unambiguous copy per status -- never blank, never
    # a stale success standing in for a failed/never-finished latest run.
    if status == "succeeded":
        # R12/design.md: "last-completion time" is the run's FINISH time,
        # not its start -- `finished_at`, never `started_at` (a succeeded
        # row always has a `finished_at`; only `running` rows can have one
        # of `None`).
        message = f"Last run completed at {finished_at.isoformat()}."
    elif status == "failed":
        # R12/design.md: parallel to the succeeded branch above -- "failed
        # at" is the run's FINISH time (the moment it terminated), not its
        # start -- `finished_at`, never `started_at`. A failed row ALWAYS
        # has `finished_at` set: both the natural-failure path
        # (`finish_job_run`) and the reaper path
        # (`_reap_stale_running_job_runs` above) write `finished_at=now()`
        # at the moment of the terminal write, so there is no None-handling
        # obstacle here (unlike the running branch below, which legitimately
        # has no `finished_at` yet and correctly cites `started_at`).
        message = f"Last run failed at {finished_at.isoformat()}. See the cost-gaps view for detail."
    else:  # running
        message = f"A run is currently in progress (started {started_at.isoformat()})."

    return {
        "status": status,
        "run_id": run_id,
        "trigger": trigger,
        "triggered_by": triggered_by,
        # AC9: rendered honestly as raw data either way; `period_trustworthy`
        # is the explicit signal a consumer must check before treating this
        # as proof month `period` was actually recomputed.
        #
        # BW3 fix: formatted per THIS ROW'S OWN grain (was unconditionally
        # `fmt_period(period)` i.e. always month-grain -- a latent mislabel
        # for a `grain='day'` row, e.g. rendering 2026-07-15 as "2026-07",
        # never exercised until BC7 started actually writing `grain='day'`
        # rows). Every pre-BW3 caller/test seeds `grain='month'` (the DB
        # default) so this is unchanged for them.
        "period": fmt_period(period, grain=grain),
        "period_trustworthy": bool(c14_status_pass),
        "started_at": started_at.isoformat(),
        "finished_at": finished_at.isoformat() if finished_at else None,
        "message": message,
        **grain_blocks,
    }
