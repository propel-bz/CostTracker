"""T13 -- Orchestrator: per-cell isolation + computed-or-blocked invariant.

Traces: R2, R4 (spec.md); Component C3, ADR-0004 (plan.md). Depends on (per
tasks.md): T9, T10, T11, T12.

READ THIS BEFORE RELYING ON THIS MODULE IN PRODUCTION
--------------------------------------------------------------------------
tasks.md marks T13 "BLOCKED (transitively via T10/T11 -> T2)". That is
correct and not resolved by this change: T10 (storage/shared-infra pool)
and T11 (data-pipeline pool) cannot apply ADR-0004's denominator-honesty
ruling until the product-owner picks show-but-flag vs. block-whole-pool
(ADR-0004 status is still "proposed" as of this implementation -- see
specs/001-sonic-cost-dashboard/adr/0004-blocked-state-and-shared-pool-denominator-honesty.md).
No storage/shared-infra/data-pipeline pool math existed anywhere in this
repository at the time this module's design was fixed and verified
end-to-end (verified by grep for infra_storage/infra_shared/data_pipeline
compute logic outside record-shape validation and the manual-bill gate);
this module does not add any.

CONCURRENT-MODIFICATION NOTE (flagged, not silently absorbed): this repo is
not a git repository and this task ran with no per-ticket worktree
isolation (`git status` fails at the repo root). During this ticket's
implementation, `app/compute/storage_shared_infra.py` and
`app/compute/data_pipeline.py` were created mid-session by what appears to
be other concurrently-running developer actors (T10/T11), and were still
being edited (one import-error mid-write observed) as of this module's
completion. This module deliberately does NOT integrate them: their
interface, correctness, and stability cannot be verified from here without
re-opening and re-verifying work that belongs to T10/T11, and wiring live,
moving-target code into an already-tested T13 deliverable at completion
time is exactly the kind of last-minute, unverified change this project's
discipline exists to prevent. See the completion report for the full
finding; qa-engineer should treat "T10/T11 compute modules exist in this
repo" as true as of the time it reviews this code, and "T13 wires them in"
as false -- T13 still only wires in T9/T12 plus the honest placeholder.

What this module DOES do, and why that is still real, in-scope T13 work:
T13's four acceptance criteria are properties of the ORCHESTRATOR's
per-cell isolation mechanism (exactly-one-of-computed-or-blocked coverage,
failure containment, independent per-cause Blocked cells, measured-zero-
vs-blocked-NULL fidelity) -- not properties of T10/T11's specific pool
arithmetic. Two of this ticket's four hard dependencies, T9 (LLM,
app/compute/llm_cost.py) and T12 (vendor/SaaS, app/compute/vendor_saas.py),
already exist in this repository as real, independently-tested compute
modules, despite tasks.md's status field for both still reading "not
started" as of this writing -- that status field is stale relative to the
actual repo state (flagged in the completion report, not silently treated
as if tasks.md were rewritten). `run_cells` below is a real, generic
per-cell isolation engine; `build_default_cells` wires T9's and T12's real
producers into it, and registers T10/T11's two absent categories as an
explicit, honestly-labeled "not yet implemented" failure (see
`NotYetImplementedCategory`) that flows through the exact same isolation
path as any other producer failure -- it is not a fabricated figure, not a
silently-omitted cell, and not disguised as T10/T11 being complete.

This is a deliberate, flagged scoping choice, not a silent reinterpretation
of plan.md: plan.md's C3 says the orchestrator "computes the shared-pool
ratios... enforc[ing] the denominator-honesty rule from ADR-0004" -- this
module does NOT attempt that for infra_storage/infra_shared/data_pipeline,
because doing so would require inventing the T2 ruling myself. Instead it
blocks those three categories honestly, for every in-scope org, with a
reason that names the true cause. qa-engineer should treat "T13 fully
implements T10/T11's pool logic" as NOT true; "T13's isolation invariant is
real and independently exercised, including against T9/T12's real code" as
the actual, narrower claim this module supports.

C4 UPDATE (2026-07-19) -- READ THIS, IT SUPERSEDES THE "T10/T11 BOTH
PLACEHOLDER" FRAMING ABOVE FOR data_pipeline SPECIFICALLY
--------------------------------------------------------------------------
The paragraphs above describe a state that predates ADR-0004/ADR-0011/
ADR-0012 all reaching `accepted` (re-verified live immediately before this
change: all three are `accepted`, no open sub-decision remains -- see
adr/0004, adr/0011, adr/0012). Per ADR-0011 (`accepted`, RK-ORCH-UNWIRED),
`app/compute/data_pipeline.py`'s real, already-tested T11 producer
(`compute_data_pipeline_for_period`) is now wired into `build_default_cells`
below, replacing its `NotYetImplementedCategory` placeholder -- this is C4's
scope. `storage_shared_infra.py` (infra_storage/infra_shared, T10) remains
the honest placeholder described above; wiring it in is C3's scope, a
separate ticket, not done by this change. So as of C4: `infra_storage` and
`infra_shared` are still genuinely NOT wired (Blocked for every org via
`NotYetImplementedCategory`, honestly); `data_pipeline` IS wired to real
row-count-share math and will Computed/Block per-org based on real inputs
(manual total presence, `org_warehouse_map`, `reporting_ingestion_runs`
presence) exactly like `llm`/`vendor_saas` already do. Do not read the
"T10/T11 both placeholder" prose above as still describing data_pipeline.

C3 UPDATE (2026-07-19) -- SUPERSEDES THE "T10/T11 BOTH PLACEHOLDER" FRAMING
FOR infra_storage/infra_shared TOO; THE MODULE-LEVEL PROSE ABOVE IS NOW
ENTIRELY HISTORICAL
--------------------------------------------------------------------------
Re-verified live immediately before this change, per this ticket's own
instructions: ADR-0004 (`accepted`, "show-but-flag" ratified), ADR-0011
(`accepted`, RK-ORCH-UNWIRED), and ADR-0012 (`accepted`, DG-ZERO-BILL
RESOLVED -- the `total == 0` branch stays Computed-$0.00, NOT changed to
Block) all hold, and the `NotYetImplementedCategory` placeholder for
`infra_storage`/`infra_shared` was confirmed still present (re-verifying
the claim, not assuming it) immediately before this edit. Per ADR-0011
Decision #1, `app/compute/storage_shared_infra.py`'s real, already-tested
T10 producer (`compute_storage_and_shared_infra`) is now wired into
`build_default_cells` below, replacing BOTH remaining
`NotYetImplementedCategory` placeholders -- this is C3's scope. As of C3,
ALL FIVE categories (`llm`, `infra_storage`, `infra_shared`,
`data_pipeline`, `vendor_saas`) are wired to real producers; no
`NotYetImplementedCategory` placeholder remains registered in
`build_default_cells`. `infra_storage`/`infra_shared` will Computed/Block
per-org based on real inputs (manual total presence -- F5, `org_warehouse_
map`'s active-mapping state deciding measurability, never `get_storage_
bytes`'s own degrade-to-0 return -- F3/RK3) exactly like `data_pipeline`/
`llm`/`vendor_saas` already do, including ADR-0004 `pool_degraded`
denominator-honesty and ADR-0012's Computed-$0.00 zero-pool-total
numerator. `NotYetImplementedCategory` and `_not_implemented_producer`
are retained in this module as a documented, no-longer-invoked mechanism
(see their own docstrings) rather than deleted, since removing a still-
imported public name is a larger, unrelated change than this ticket's
scope; they are simply never reached by any registered `CellSpec` producer
as of this change.

T8 NOTE (added by T8, In-scope org resolution + R5 exclusion)
--------------------------------------------------------------------------
Until this change, `run_orchestrator`/`build_default_cells` only ever
*accepted* `in_scope_org_ids` as a caller-supplied parameter -- nothing in
the live code path produced it (qa-engineer's T8 retry-1 finding).
`run_orchestrator`'s `in_scope_org_ids` is now optional: when omitted (and
`sonic_db` is supplied), it is resolved live via the real T8 producer,
`app.compute.org_scope.resolve_in_scope_org_ids(sonic_db)` -- `sonic
.organisation WHERE active = true` MINUS the two R5-excluded orgs, matched
by DOMAIN per ADR-0027 (`trypropelai`/`propelbz`, NOT a hardcoded numeric
org_id -- see `app.compute.org_scope`'s own module docstring for the full
ADR-0027 correction), built on T7's real `SonicDB.get_all_orgs()`. An
explicitly-supplied `in_scope_org_ids` is still honored completely
unchanged (every existing call site in this module's own tests,
`worker/scheduler.py`, etc. keeps behaving exactly as before) -- this is
additive, not a behavior change for any existing caller.

C6 UPDATE (2026-07-19) -- AC6 (unattributed/data-quality-note persistence)
and AC7 (period-parametricity, re-verified) closed
--------------------------------------------------------------------------
Re-verified live before this change, per this ticket's own instructions:
AC2 (all five producers wired, zero `NotYetImplementedCategory` remains
registered) and AC5 (non-vendor cells run before vendor cells, feeding
`compute_allocated_so_far_excl_vendor` real upstream output) were both
already true, built by C3/C4/C5 and independently QA-verified -- this
change does not touch either mechanism, only confirms them (see this
ticket's completion report for the re-verification evidence).

Two real gaps closed by this change:

  - AC6: `_llm_cell_producer` computed a full `LLMComputeResult` (cost
    facts + `unattributed` + `data_quality_note`) but only ever returned
    the cost facts -- `result.unattributed` and `result.data_quality_note`
    were silently dropped on the floor in every real orchestrated run
    (`app.compute.llm_cost.persist_llm_compute_result` existed, built for
    exactly this, but had zero callers anywhere in the repo). `run_orchestrator`
    now captures the full `LLMComputeResult` via an internal sink threaded
    through `build_default_cells`'s llm `CellSpec`, and -- when a real `conn`
    is supplied -- persists the `unattributed_llm` row and the RK6 note using
    `llm_cost.py`'s own `upsert_unattributed_llm`/`persist_llm_data_quality_note`
    functions, NOT the full `persist_llm_compute_result`: that convenience
    function also calls `upsert_llm_cost_facts`, which would INSERT INTO
    `cost_fact` directly a SECOND time for rows this orchestrator's caller
    (`app.persistence.cost_fact.upsert_cost_facts`) already persists from
    `OrchestratorResult.records` -- a double-write ADR-0011's sole-writer
    rule forbids. See `_persist_llm_unattributed_and_note`'s own docstring
    for the full detail, including a KNOWN, NOT-THIS-TICKET'S-TO-FIX ordering
    caveat around `finish_job_run` (C7 AC4's job, not C6's) that limits how
    durable the persisted note is in the full `run_job` path today.
  - AC7: `run_orchestrator(period=...)` was already period-parametric (no
    `date.today()`/hard-coded-current-month anywhere in this module -- grep
    confirms), and every `CostFactRecord` this module produces already
    carries the caller's `period` argument. This was true before this
    change and is unchanged by it; what was missing was a REAL TEST proving
    it against a period that is not the current month (the existing test
    suite's `PERIOD = date(2026, 7, 1)` constant happens to coincide with
    this project's current in-fiction month, so it never actually proved
    "not hard-coded"). See `TestRunOrchestratorEndToEnd::
    test_run_orchestrator_honors_an_arbitrary_prior_month_period_not_hardcoded_to_current_month`
    in tests/test_orchestrator.py.

C7 UPDATE (2026-07-19) -- the two loose ends the paragraph above flagged as
"not this ticket's/C6's job" are now closed, not still open
--------------------------------------------------------------------------
The "KNOWN, NOT-THIS-TICKET'S-TO-FIX ordering caveat around finish_job_run"
referenced above is fixed: `app.persistence.job_run.finish_job_run` now
MERGES `stats` (jsonb `||`) instead of replacing it wholesale (C7 AC4), so
the RK6 note `_persist_llm_unattributed_and_note` writes mid-run survives
the later `finish_job_run` call in the real `run_job` path. Separately,
`app.compute.llm_cost.persist_llm_compute_result` (the convenience wrapper
this docstring's AC6 paragraph names as intentionally NOT used, because it
also called `upsert_llm_cost_facts` -- a second direct `INSERT INTO
cost_fact`) has been REMOVED (C7 AC3, RK-DUP-UPSERT): it had zero real
callers anywhere in this repo, same as the three module-level `upsert_*`
writers ADR-0011 names directly. `_persist_llm_unattributed_and_note`'s own
docstring, immediately below, has been updated to match; this note exists so
the AC6 paragraph above (left as C6 originally wrote it, not rewritten) is
not read as still describing an open gap.

AC4 UPDATE (specs/002-azure-live-cost-source/tasks.md; plan.md C3, I1-I4) --
Azure provider + detail sink wired in
--------------------------------------------------------------------------
`build_default_cells`/`run_orchestrator` gain optional `azure_provider`
(an `app.compute.azure_infra_cost.AzureBucketReportProvider`) and
`azure_detail_sink` (a mutable dict, mirroring `llm_result_sink` exactly)
parameters. When `azure_provider` is supplied, `_storage_shared_infra_cell_
producer`/`_data_pipeline_cell_producer` obtain their `BucketBillState` from
`azure_provider.bill_state_for(period, cost_type)` instead of falling
through to the manual `_bill_state_for` path each compute module still
retains (DG-AZ-OVERRIDE: retained-but-unwired) -- and do NOT catch a raise
from that call themselves: `run_cells`'s pre-existing per-cell isolation
(unchanged since T13) converts an uncaught `MissingCredentialError`/
`AzureReportError`/`UnmappedAzureLineError` into Blocked cells for exactly
the calling producer's own owned cells (R7), the identical mechanism a
missing `FATHOM_API_KEY`/`NOTION_API_KEY` already rides. Because all three
Azure-fed producers share ONE provider instance, and
`AzureBucketReportProvider` memoizes its single `build_live_report` call
across every `bill_state_for`/`resource_detail` call for a period (AC1),
`build_live_report` still runs at most once per orchestrator run despite
three independent callers (R1 efficiency) -- this falls out of AC1's own
memoization, not new logic here.

On a successful report, the Azure-fed producers populate
`azure_detail_sink["azure_lines"]` with `AzureBucketReportProvider.
resource_detail(period)`'s result (idempotent across all three producers --
same underlying report). `run_orchestrator`, when given a real `conn`,
persists that list via `app.persistence.azure_cost_line.replace_period_
lines` (AC2) inside the run's own transaction -- isolated EXACTLY like
`_persist_llm_unattributed_and_note` immediately below (caught, `conn.
rollback()`, recorded into `cell_errors["azure_detail_persistence"]`, never
raised out of `run_orchestrator`, never touching the already-produced
`CostFactRecord`s for any category). See `_persist_azure_detail`'s own
docstring for a verified (not merely assumed) note on how this interacts
with the LLM persistence step immediately above: `upsert_unattributed_llm`/
`persist_llm_data_quality_note` each call `conn.commit()` internally, so
that step's writes are already durable, independent transactions by the
time it returns -- a LATER Azure-detail failure's `conn.rollback()` only
ever discards Azure's OWN pending (uncommitted) `DELETE`+`INSERT` attempt,
never the LLM step's already-committed writes. Confirmed against a real
Postgres instance while building this ticket, not left as an unverified
assumption -- see the regression test this ticket's completion report
cites for the concrete proof.

`worker/scheduler.py::default_produce_records_factory` constructs a fresh
`AzureBucketReportProvider` (from `worker.config`'s own getters) per call
and threads it through as `azure_provider=` unless the caller already
supplied one -- see that function's own docstring.

BC6 UPDATE (specs/003-daily-granularity-and-llm-vendor-split/tasks.md;
plan.md C10; ADR-0031, ADR-0032, ADR-0033) -- category subset per grain +
real llm wiring + cross-grain HubSpot denominator
--------------------------------------------------------------------------
This closes the exact bug BF2's own completion report flagged and CATEGORY_
SLICES's docstring above (now historical) warned about: until this change,
`_llm_cell_producer` still called the OLD pre-BC4 `compute_llm_cost_facts`
signature (`langfuse=`, a month-string `period`, a NULL `vendor_slice`) --
BF2's migration 0012 + `records.py` already required every `llm`
`CostFactRecord` to carry `vendor_slice IN ('openai','anthropic')`, so ANY
real orchestrated run that actually executed the `llm` cell raised
`CostFactValidationError` UNCAUGHT (via `_blocked_fallback`'s own second,
invalid construction attempt) instead of producing an isolated Blocked
cell. Three real changes close this:

1. **BREAKING CHANGE, not a silent shim:** `build_default_cells`/
   `run_orchestrator`'s `langfuse=` parameter is REMOVED (compute_llm_cost_
   facts no longer accepts it either -- BC4 rewrote that function's entire
   signature). Replaced by three params mirroring BC1/BC2/BC4's own real
   shapes: `anthropic_provider` (an `app.compute.anthropic_cost.
   AnthropicDayReportProvider`), `openai_provider` (an `app.compute.
   openai_cost.OpenAIDayReportProvider`), and `langfuse_vendor_share` (an
   `app.compute.langfuse_vendor_share.LangfuseVendorShareSource`, or `None`
   to signal "Langfuse credentials absent" -- the same convention the old
   `langfuse=None` used). Every caller across this repo that passed
   `langfuse=` (this module's own tests, `app/web/refresh.py`'s production
   wiring, `worker/fixtures/run_f8_representative_equivalent.py`) is updated
   accordingly as part of this same ticket -- see this ticket's completion
   report for the full list. `_llm_cell_producer` now builds a
   `vendor_day_report_fns` dict from the two providers (a provider that is
   `None` -- not configured for this run -- degrades to a callable that
   raises `MissingCredentialError` when invoked, so that vendor's slice
   Blocks via `compute_llm_cost_facts`'s own existing per-vendor isolation,
   R12, rather than crashing this producer's construction). The `llm`
   `CellSpec` itself now declares `vendor_slices=("openai","anthropic")` --
   matching `CATEGORY_SLICES['llm']` for the first time -- and
   `_llm_cell_producer` emits one real `CostFactRecord` per (org, vendor)
   with `vendor_slice=f.vendor`, `proxy_metric`/`proxy_share` threaded
   through, closing the RK-D5 gap CATEGORY_SLICES's own docstring above
   flagged.

2. **`categories` subset (AC1).** `build_default_cells`/`run_orchestrator`
   both gain a `categories: Optional[Iterable[str]] = None` parameter.
   `None` (the default) preserves the exact prior behavior -- every category
   this function already knew about, all wired together in one run, which
   remains valid for any caller not yet split into day/month sweeps (BC7's
   job, not this ticket's -- `worker/scheduler.py`'s one current production
   call site is NOT updated to split day/month here, since ADR-0031's dual-
   cadence sweep is C9/BC7's own scope). When supplied, `run_orchestrator`
   only builds/runs cells for that subset: a day-run passes `categories=
   {"llm","infra_storage","infra_shared","data_pipeline"}` and produces
   ZERO `vendor_saas` records (the `vendor_saas` `CellSpec` is never
   constructed, let alone run); a month-run passes `categories={"vendor_
   saas"}` and produces ZERO records for the other four (symmetric). This
   is enforced by construction (an un-requested category's `CellSpec` is
   simply never in the list `run_cells` iterates), not by a post-hoc filter
   -- so `_assert_full_coverage` (unchanged) validates coverage over
   exactly the requested subset, per AC1's own text.

3. **Cross-grain HubSpot denominator (AC3).** `compute_allocated_so_far_
   excl_vendor` (unchanged, above) still serves the case where the four
   daily categories and `vendor_saas` are requested TOGETHER in one run
   (the `categories=None` legacy/combined mode) -- it derives the
   denominator from THIS run's own same-period non-vendor output, exactly
   as before. But a genuine "pure month-run" (`categories={"vendor_saas"}`,
   no daily categories in the same run -- the shape BC7's future monthly
   sweep will actually use) has no same-run non-vendor output to derive
   HubSpot's denominator from at all, because the four categories are day-
   grain and computed by a SEPARATE run. `run_orchestrator` detects this
   shape (`"vendor_saas" in categories and no daily category also in
   categories`) and instead calls the new `compute_allocated_so_far_excl_
   vendor_for_month` (below `compute_allocated_so_far_excl_vendor`, this
   module), which reads the four categories' ALREADY-PERSISTED `cost_fact`
   rows for every calendar day in the target month (via the caller's own
   `conn` -- a deliberate, narrow exception to "producers only ever return
   records, orchestrator never itself reads cost_fact", justified by this
   being a genuine cross-grain denominator read with no other honest source)
   and sums them per org, treating an org as unmeasurable (`None`) for the
   WHOLE month if ANY single day in that month is missing a row, or has one
   Blocked, for any of the four (llm counting as present-and-computed for a
   day only when BOTH its openai/anthropic slices are Computed that day) --
   the day-grain restatement of the pre-existing "`None` if any of the four
   is not Computed" rule. See that function's own docstring for a flagged,
   real consequence of this reading (a still-in-progress current month
   reads as unmeasurable for every org until it closes and every day has
   been backfilled by the daily sweep -- the same honesty ADR-0013 already
   accepted for HubSpot once at launch, now recurring monthly).

4. **Per-(vendor, model) breakdown persistence (AC4).** `run_orchestrator`,
   given a real `conn`, now also persists `llm_compute_result.model_lines_
   by_vendor` via `app.compute.llm_cost.persist_llm_model_lines` (BC5's
   `replace_period_vendor_lines` under the hood) -- isolated EXACTLY like
   `_persist_llm_unattributed_and_note`/`_persist_azure_detail` immediately
   below/above (caught, `conn.rollback()`, recorded into `cell_errors[
   "llm_model_cost_line_persistence"]`, never raised out of this function,
   never touching the already-produced `CostFactRecord`s). See `_persist_
   llm_model_lines`'s own docstring for why it shares `_persist_azure_
   detail`'s "skip the write when `run_id is None`" posture even though
   `llm_model_cost_line.run_id` is a nullable FK (same reasoning: an
   orphaned detail snapshot untraceable to any `job_run` is not useful).

5. **ADR-0022 invariant, asserted directly in this module too (AC5).**
   `app.persistence.job_run._assert_records_match_period` already enforces
   "every produced record's period == this run's period" one layer up, in
   the real `run_job` path -- but `run_orchestrator` is ALSO a supported,
   directly-callable entry point independent of `run_job` (this module's
   own C6/C7 history above; most of this module's own tests call it this
   way). `_assert_single_grain_period` (below) re-asserts the identical
   invariant directly here, so a standalone caller gets the same hard
   guarantee, not just callers who happen to go through `run_job`.

Azure's day-grain wiring (the other half of AC2, "the three infra cells
wired to BC3's day-grain Azure provider on the day path") needed NO code
change here at all: `azure_provider` was already a plain, duck-typed
parameter (see the AC4 UPDATE section above), and `app.compute.
azure_infra_cost.AzureDailyBucketReportProvider` (BC3) is a drop-in,
same-interface subclass of `AzureBucketReportProvider` (`bill_state_for`/
`resource_detail` inherited unchanged, only the cache/report key narrows
from a month to a day) -- a caller wanting day-grain Azure simply
constructs and passes THAT class as `azure_provider=` instead of the
month-grain base class. Confirmed by reading `azure_infra_cost.py`
directly, not assumed; no change was needed or made to any Azure-related
code in this module for this ticket.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from typing import Callable, Dict, Iterable, List, Optional, Sequence, Tuple

from app.persistence.records import CostFactRecord

# Which vendor_slice values each cost_type owns. `(None,)` means the single
# non-vendor row for that cost_type; vendor_saas owns three independent
# slices (R6's per-vendor independence mechanism).
#
# BF2 UPDATE (spec 003, ADR-0033 SS1): `llm` changes from `(None,)` to
# `('openai', 'anthropic')` -- llm is now ALWAYS per-vendor-sliced, never a
# NULL-slice aggregate row, mirroring vendor_saas's own per-vendor slice
# mechanism (R12's independent-blocking test rides the exact same
# `_vendor_composite_cell` machinery vendor_saas already uses). Mirrored in
# `app/persistence/records.py`'s `LLM_VENDOR_SLICES` (duplicated, not
# imported, so persistence does not depend on compute).
#
# RK-D5 RESOLVED BY BC6 (historical note, kept for context -- NOT still an
# open gap): BF2's own completion report flagged that this dict was ahead of
# the wiring -- `build_default_cells`'s `llm` `CellSpec` still declared
# `vendor_slices=(None,)` and `_llm_cell_producer` still emitted NULL-slice
# `CostFactRecord`s, so any real orchestrated run touching `llm` raised
# `CostFactValidationError` UNCAUGHT (via `_blocked_fallback`'s own second,
# invalid construction attempt -- verified empirically at the time, see
# BF2's completion report for the exact reproduction). BC6 closes this: the
# `llm` `CellSpec` below now declares `vendor_slices=("openai","anthropic")`,
# matching this dict, and `_llm_cell_producer` emits one real `CostFactRecord`
# per (org, vendor) via BC1/BC2/BC4's real producers -- see this module's own
# "BC6 UPDATE" docstring section above for the full wiring.
CATEGORY_SLICES: Dict[str, Tuple[Optional[str], ...]] = {
    "llm": ("openai", "anthropic"),
    "infra_storage": (None,),
    "infra_shared": (None,),
    "data_pipeline": (None,),
    "vendor_saas": ("fathom", "notion", "hubspot", "customer_io"),
    # T2 (specs/004-gap-vendor-cost-sources, ADR-0037 SS1): the new
    # `vendor_usage` cost_type -- Parallel.ai + E2B direct usage x published
    # rate, day-grain, two independently-blockable slices (R9/R10). See
    # `app.compute.vendor_usage.compute_vendor_usage_slices`.
    "vendor_usage": ("parallel_ai", "e2b"),
}

# BC6 AC1: the two recognized category groupings -- the four day-grain
# categories (ADR-0031) and vendor_saas's permanent month-grain carve-out.
# `run_orchestrator`/`build_default_cells`'s `categories=` parameter is
# validated against their union; `run_orchestrator` uses these two constants
# to decide whether a given `categories` request is a "pure month-run"
# (vendor_saas only -- see `compute_allocated_so_far_excl_vendor_for_month`)
# or the legacy/combined shape (categories=None, or an explicit mix).
#
# T2 (spec 004): `vendor_usage` is day-grain (rides the SAME daily sweep as
# the original four, ADR-0037 SS1/I1) -- added here, which flows into
# `ALL_CATEGORIES` automatically. It deliberately does NOT feed
# `compute_allocated_so_far_excl_vendor[_for_month]` (ADR-0039) -- those two
# functions are NOT modified by this ticket.
DAILY_CATEGORIES: Tuple[str, ...] = ("llm", "infra_storage", "infra_shared", "data_pipeline", "vendor_usage")
ALL_CATEGORIES: Tuple[str, ...] = DAILY_CATEGORIES + ("vendor_saas",)


class NotYetImplementedCategory(Exception):
    """Historical: was raised by the placeholder producer previously
    registered for `infra_storage`/`infra_shared` (T10) and `data_pipeline`
    (T11) before each was wired to its real compute module (`data_pipeline`
    as of C4/ADR-0011; `infra_storage`/`infra_shared` as of C3/ADR-0011 --
    see the module docstring's "C4 UPDATE" and "C3 UPDATE" notes). As of C3,
    no `CellSpec` registered by `build_default_cells` uses this placeholder
    any more -- all five categories are wired to real producers. Retained
    (not deleted) since it is a still-imported public name (see
    `tests/test_orchestrator.py`) and `_not_implemented_producer` below
    remains available as the documented mechanism a future not-yet-built
    category could reuse. If reached, it would still be caught by the
    orchestrator's ordinary per-cell isolation path exactly like any other
    producer failure -- a distinct exception type (rather than a bare
    RuntimeError) so the resulting blocked_reason names the real cause
    instead of reading like an unexplained crash.
    """


# --------------------------------------------------------------------------
# Core isolation engine -- generic, no dependency on any specific T9-T12
# producer. Exercised directly against fake/injected producers in
# tests/test_orchestrator.py to prove the mechanism itself (AC1-AC4)
# independent of whichever real compute modules exist today.
# --------------------------------------------------------------------------

@dataclass(frozen=True)
class CellSpec:
    """One named unit of orchestration work. `cost_type`/`vendor_slices`
    declare exactly which cost_fact cells this producer owns, so that on
    failure the orchestrator knows precisely which cells to mark Blocked
    (AC1/AC2) without guessing or leaving a gap."""

    name: str
    cost_type: str
    vendor_slices: Tuple[Optional[str], ...]
    producer: Callable[[], List[CostFactRecord]]


@dataclass
class OrchestratorResult:
    records: List[CostFactRecord]
    # cell name -> error message, threaded into job_run.stats (T15) so a
    # cell failure is visible in run history without being a per-connector
    # ingestion dashboard (that is explicitly rejected -- plan.md Non-Approach,
    # R12/T27).
    cell_errors: Dict[str, str]
    # C6 AC6: the LLM cell's non-cost_fact outputs (C2's unattributed_llm
    # figure(s), RK6's data-quality note), surfaced here so a caller with a
    # real `conn` (i.e. `run_orchestrator`) can persist them -- see
    # `_persist_llm_unattributed_and_note`. `None` whenever the llm cell
    # itself failed/Blocked (nothing to persist) or `run_orchestrator` was
    # never invoked (e.g. `run_cells` called directly against fake CellSpecs
    # in tests, which never populate these).
    #
    # BC4/BC6 UPDATE: `llm_unattributed` is now a `List[UnattributedLLM]`
    # (BC4's `LLMComputeResult.unattributed`), not a single object -- ALWAYS
    # exactly one row per vendor (`len == 2`, one for `openai`, one for
    # `anthropic`) when populated, per BC4's own docstring, never a single
    # combined figure (R14's per-vendor independence extends to
    # `unattributed_llm` too). A caller wanting one vendor's figure should
    # filter/index by `.vendor`.
    llm_unattributed: Optional[list] = None
    llm_data_quality_note: Optional[str] = None


def _blocked_fallback(
    cell: CellSpec, in_scope_org_ids: Sequence[str], period: date, reason: str,
) -> List[CostFactRecord]:
    return [
        CostFactRecord(
            org_id=int(oid), cost_type=cell.cost_type, vendor_slice=slice_,
            period=period, state="blocked", blocked_reason=reason,
        )
        for oid in in_scope_org_ids
        for slice_ in cell.vendor_slices
    ]


def run_cells(
    cells: Sequence[CellSpec],
    *,
    in_scope_org_ids: Sequence[str],
    period: date,
) -> OrchestratorResult:
    """AC1/AC2/AC3: run every registered cell. Any exception a producer
    raises is caught here and converted into a Blocked record for exactly
    the cells that producer owns -- never for any other cell -- and the
    loop continues (AC2: "the run still completes and every other cell
    reports normally"). Two producers failing for overlapping org sets
    (e.g. two different categories both blocked for the same org) each
    contribute their own independently-reasoned Blocked row; nothing here
    merges failures into a single collapsed status (AC3).

    This function itself never raises for an individual producer's
    failure. It DOES raise (via `_assert_full_coverage`) if the resulting
    batch fails the computed-or-blocked coverage invariant -- that is a bug
    in a producer or in this wiring, not an expected per-cell failure mode,
    and must not silently reach persistence (AC1, enforced as a hard
    invariant rather than merely tested externally).
    """
    records: List[CostFactRecord] = []
    cell_errors: Dict[str, str] = {}

    for cell in cells:
        try:
            cell_records = cell.producer()
        except Exception as exc:  # noqa: BLE001 -- deliberately broad: AC2's isolation boundary
            cell_errors[cell.name] = f"{type(exc).__name__}: {exc}"
            cell_records = _blocked_fallback(
                cell, in_scope_org_ids, period,
                reason=f"{cell.name} producer failed: {type(exc).__name__}: {exc}",
            )
        records.extend(cell_records)

    _assert_full_coverage(records, cells, in_scope_org_ids, period)
    return OrchestratorResult(records=records, cell_errors=cell_errors)


def _assert_full_coverage(
    records: Sequence[CostFactRecord],
    cells: Sequence[CellSpec],
    in_scope_org_ids: Sequence[str],
    period: date,
) -> None:
    """AC1 enforced as a hard invariant: every declared (org, cost_type,
    vendor_slice) combination across all registered cells must appear in
    the output EXACTLY once. A coverage gap, a duplicate, or a row nobody
    declared is exactly the neither/both-fabricated failure mode this
    ticket exists to prevent, and must never reach persistence undetected
    -- so this raises rather than silently passing a malformed batch on to
    T15's upsert.
    """
    expected = {
        (int(oid), cell.cost_type, slice_)
        for cell in cells
        for oid in in_scope_org_ids
        for slice_ in cell.vendor_slices
    }
    seen: Dict[Tuple[int, str, Optional[str]], int] = {}
    for r in records:
        key = (r.org_id, r.cost_type, r.vendor_slice)
        seen[key] = seen.get(key, 0) + 1

    missing = expected - set(seen.keys())
    duplicated = {k: n for k, n in seen.items() if n > 1}
    unexpected = set(seen.keys()) - expected
    if missing or duplicated or unexpected:
        raise AssertionError(
            f"AC1 coverage invariant violated for period {period}: "
            f"missing={sorted(missing)} duplicated={duplicated} unexpected={sorted(unexpected)}"
        )


def _assert_single_grain_period(records: Sequence[CostFactRecord], period: date) -> None:
    """BC6 AC5 (ADR-0022): every record `run_orchestrator` produces --
    across whichever `categories` subset was actually requested -- must
    carry the exact same `period` this run targeted. Mirrors `_assert_full_
    coverage`'s own "hard invariant, raise rather than silently pass a
    malformed batch" posture, and duplicates (does not replace)
    `app.persistence.job_run._assert_records_match_period`'s identical
    check one layer up in the real `run_job` path -- duplicated here because
    `run_orchestrator` is ALSO a supported, directly-callable entry point
    independent of `run_job` (see this module's own C6/C7 history above;
    most of this module's own tests call it this way), so a caller that
    never goes through `run_job` at all still gets this invariant enforced.
    """
    mismatched = [r for r in records if r.period != period]
    if mismatched:
        first = mismatched[0]
        raise AssertionError(
            f"ADR-0022 invariant violated for period {period.isoformat()}: "
            f"{len(mismatched)} of {len(records)} record(s) carry a different period "
            f"(e.g. org_id={first.org_id} cost_type={first.cost_type} "
            f"period={first.period.isoformat()})"
        )


# --------------------------------------------------------------------------
# Production wiring -- registers T9's and T12's REAL producers, and T10/T11's
# honest placeholder, as CellSpecs. This is what a future scheduler/CLI
# entry point (T16/T20) calls; it is deliberately separate from `run_cells`
# so tests can exercise the isolation mechanism against fakes without any of
# this wiring (see tests/test_orchestrator.py).
# --------------------------------------------------------------------------

def _missing_llm_provider_fn(vendor_label: str) -> Callable[[date], object]:
    """BC6: stands in for an un-supplied `anthropic_provider`/`openai_
    provider` inside `vendor_day_report_fns` -- a callable that raises
    `MissingCredentialError` when actually INVOKED (not at construction time)
    so `compute_llm_cost_facts`'s own per-vendor try/except (R12) Blocks
    exactly that vendor's slice, honestly, the same way a real provider with
    a genuinely-missing Admin API key would. Never silently fabricates a
    figure for the un-configured vendor, and never prevents the OTHER
    vendor (whose provider may be present) from computing normally."""

    def _raise(_day: date) -> object:
        from sonic_source_adapters import MissingCredentialError

        raise MissingCredentialError(
            f"{vendor_label} day-report provider not configured for this run -- refusing to "
            "fabricate a figure (R12; mirrors a genuinely-absent Admin API key)."
        )

    return _raise


def _llm_cell_producer(
    *, in_scope_org_ids, period: date, run_id,
    anthropic_provider=None, openai_provider=None, langfuse_vendor_share=None,
    session_org_resolver=None,
    result_sink: Optional[Dict[str, object]] = None,
) -> List[CostFactRecord]:
    """C6 AC6 (unchanged): `result_sink`, when supplied, receives the FULL
    `LLMComputeResult` (under key `"llm_compute_result"`) alongside this
    function's normal `List[CostFactRecord]` return -- so a caller
    (`run_orchestrator`) can persist `result.unattributed`/`result.
    data_quality_note`/`result.model_lines_by_vendor` without calling
    `compute_llm_cost_facts` (and therefore Langfuse/the vendor Admin APIs) a
    second time.

    BC6 REWRITE: wires BC1's `AnthropicDayReportProvider.day_report` and
    BC2's `OpenAIDayReportProvider.day_report_for` (deliberately different
    method names -- see `app.compute.llm_cost`'s own module docstring) into
    the `vendor_day_report_fns` dict the rewritten `compute_llm_cost_facts`
    (BC4) expects, and passes `langfuse_vendor_share` straight through
    unwrapped (an already-constructed `LangfuseVendorShareSource`, or `None`
    to signal "Langfuse credentials absent" -- the caller's job to
    construct, per that module's own docstring, never this producer's). A
    provider that is `None` (not supplied for this run) degrades to
    `_missing_llm_provider_fn`, above, so that vendor's slice Blocks via
    `compute_llm_cost_facts`'s own existing per-vendor isolation (R12)
    rather than raising `AttributeError` on `None.day_report(...)`.
    `period` is passed straight through as the `date` it already is (BC4's
    `compute_llm_cost_facts` is day-grain, R1) -- no `strftime("%Y-%m")`
    conversion any more; that was the OLD, pre-BC4 month-string contract.
    """
    from app.compute.llm_cost import compute_llm_cost_facts

    vendor_day_report_fns = {
        "anthropic": (
            anthropic_provider.day_report if anthropic_provider is not None
            else _missing_llm_provider_fn("anthropic")
        ),
        "openai": (
            openai_provider.day_report_for if openai_provider is not None
            else _missing_llm_provider_fn("openai")
        ),
    }
    resolver = session_org_resolver or (lambda ids: {})

    result = compute_llm_cost_facts(
        in_scope_org_ids=list(in_scope_org_ids),
        period=period,
        run_id=run_id,
        vendor_day_report_fns=vendor_day_report_fns,
        langfuse_vendor_share=langfuse_vendor_share,
        session_org_resolver=resolver,
        # Informational-org wiring ticket: org 65/780's own "what would this
        # org cost" figures are computed HERE, for free, as part of this SAME
        # call -- `compute_llm_cost_facts`'s own `compute_informational=True`
        # path reuses the exact `vendor_reports`/`langfuse_day`/
        # `session_to_org` this call already fetched for the customer-facing
        # rows above; it does not invoke `vendor_day_report_fns`/Langfuse a
        # second time. See `app.compute.llm_cost`'s own docstring/code for
        # the reuse. `run_orchestrator` reads `result.informational_facts`
        # back out via `result_sink["llm_compute_result"]` (unchanged
        # mechanism) and persists them to `internal_org_cost_fact`,
        # isolated exactly like the other llm side-writes.
        compute_informational=True,
    )
    if result_sink is not None:
        result_sink["llm_compute_result"] = result
    return [
        CostFactRecord(
            org_id=int(f.org_id), cost_type="llm", vendor_slice=f.vendor, period=f.period,
            state=f.state, amount_usd=f.amount_usd, method=f.method,
            blocked_reason=f.blocked_reason, proxy_metric=f.proxy_metric, proxy_share=f.proxy_share,
        )
        for f in result.cost_facts
    ]


def _not_implemented_producer(cost_type: str, ticket: str) -> Callable[[], List[CostFactRecord]]:
    def _raise() -> List[CostFactRecord]:
        raise NotYetImplementedCategory(
            f"{cost_type} compute is not implemented in this repository -- "
            f"{ticket}'s pool logic is BLOCKED pending the ADR-0004/T2 product-owner "
            "ruling on show-but-flag vs. block-whole-pool denominator handling "
            "(see specs/001-sonic-cost-dashboard/tasks.md and adr/0004-...). "
            "Blocking every in-scope org's cell honestly rather than fabricating "
            "a figure or silently omitting the cell."
        )

    return _raise


def _vendor_saas_cell_producer(
    *, conn, sonic_db, fathom_source, notion_source, period: date, in_scope_org_ids,
    org_allocated_so_far_excl_vendor, run_id, pool_ruling: str,
    informational_result_sink: Optional[Dict[str, object]] = None,
) -> List[CostFactRecord]:
    from app.compute.vendor_saas import compute_vendor_saas_slices

    rows = compute_vendor_saas_slices(
        conn, sonic_db, fathom_source, notion_source, period, list(in_scope_org_ids),
        org_allocated_so_far_excl_vendor, run_id, pool_ruling=pool_ruling,
        result_sink=informational_result_sink,
    )
    return [
        CostFactRecord(
            org_id=int(r.org_id), cost_type="vendor_saas", vendor_slice=r.vendor_slice,
            period=r.period, state=r.state, amount_usd=r.amount_usd, method=r.method,
            proxy_metric=r.proxy_metric, proxy_share=r.proxy_share,
            blocked_reason=r.blocked_reason, pool_degraded=r.pool_degraded,
        )
        for r in rows
    ]


def _vendor_usage_cell_producer(
    *, sonic_db, period: date, in_scope_org_ids, run_id,
) -> List[CostFactRecord]:
    """T2 (specs/004-gap-vendor-cost-sources, ADR-0037): wires
    `app.compute.vendor_usage.compute_vendor_usage_slices` in the same
    producer-returns-records shape as `_data_pipeline_cell_producer` (the
    simplest existing example -- no `conn`, no `azure_provider`, no
    `pool_ruling`, none of which apply to direct usage x published rate,
    F-1). This function itself never writes to `cost_fact`; the
    orchestrator's caller (`app.persistence.cost_fact.upsert_cost_facts`) is
    the sole writer (ADR-0011 SS2)."""
    from app.compute.vendor_usage import compute_vendor_usage_slices

    rows = compute_vendor_usage_slices(sonic_db, period, list(in_scope_org_ids), run_id)
    return [
        CostFactRecord(
            org_id=int(r.org_id), cost_type="vendor_usage", vendor_slice=r.vendor_slice,
            period=r.period, state=r.state, amount_usd=r.amount_usd, method=r.method,
            proxy_metric=r.proxy_metric, proxy_share=r.proxy_share,
            blocked_reason=r.blocked_reason, pool_degraded=r.pool_degraded,
        )
        for r in rows
    ]


def _maybe_record_azure_detail(azure_provider, period: date, azure_detail_sink) -> None:
    """AC4 (specs/002-azure-live-cost-source/tasks.md) criterion 3: mirrors
    `_llm_cell_producer`'s `result_sink` mechanism -- populates
    `azure_detail_sink["azure_lines"]` with `AzureBucketReportProvider.
    resource_detail(period)`'s already-memoized result (AC1: this never
    triggers a second `build_live_report` call; it reads the exact cached
    report the calling producer's own `bill_state_for` call(s) just
    succeeded against).

    Only ever called AFTER a producer's own `bill_state_for` call(s) have
    already succeeded, so a raise here would be an unexpected, not the R7
    credential/report-failure path a producer is otherwise deliberately
    left uncaught against. Idempotent across all three Azure-fed producers
    (same underlying report per period) -- safe to call from every one of
    them that reaches this point, not just the first; each just overwrites
    `azure_detail_sink["azure_lines"]` with the identical list."""
    if azure_detail_sink is not None:
        azure_detail_sink["azure_lines"] = azure_provider.resource_detail(period)


def _storage_shared_infra_cell_producer(
    *, cost_type: str, conn, sonic_db, period: date, in_scope_org_ids, run_id, pool_ruling: str,
    azure_provider=None, azure_detail_sink: Optional[Dict[str, object]] = None,
    informational_result_sink: Optional[Dict[str, object]] = None,
) -> List[CostFactRecord]:
    """C3/ADR-0011: wires T10's real `compute_storage_and_shared_infra`
    (byte-share) in exactly the same producer-returns-records shape as
    `_llm_cell_producer`/`_data_pipeline_cell_producer`/
    `_vendor_saas_cell_producer` -- this function itself never writes to
    `cost_fact`; the orchestrator's caller (persistence's `run_job`/upsert
    boundary) is the sole writer (ADR-0011 §2).

    `compute_storage_and_shared_infra` computes BOTH `infra_storage` and
    `infra_shared` in one call (they share the same measured-bytes
    denominator, per the module's own docstring: "shared-infra uses the
    same byte ratio x its own bill"), so this producer is registered twice
    -- once per `cost_type` -- and each invocation filters the shared
    result down to only the rows its own `CellSpec` declared coverage for.
    This keeps `infra_storage` and `infra_shared` independently addressable
    cells (AC3's "two independent failures render as two independent
    Blocked cells" concern, and the per-cell `cell_errors` reporting),
    matching the CellSpec-per-cost_type shape every other category in this
    module already uses, at the cost of resolving the storage-bytes
    denominator twice per run (an accepted, minor inefficiency -- see this
    ticket's completion report -- not a correctness issue, since both calls
    read the same `org_warehouse_map`/`SonicDB.get_storage_bytes` inputs
    for the same period).

    AC4 (002/tasks.md): when `azure_provider` is supplied, this producer
    obtains BOTH buckets' `BucketBillState` from
    `azure_provider.bill_state_for(period, "infra_storage" | "infra_shared")`
    -- NOT from the manual path -- and passes them straight through to
    `compute_storage_and_shared_infra`'s injected `storage_bill_state=`/
    `shared_bill_state=` (AC3). A raise from either `bill_state_for` call is
    deliberately left UNCAUGHT here: it propagates out of this producer, and
    `run_cells`'s existing isolation converts it into a Blocked cell for
    exactly this `CellSpec`'s own `cost_type` (R7) -- this producer is
    registered once per cost_type, so a credential/report failure blocks
    `infra_storage` and `infra_shared` independently, each with its own
    reason, exactly like every other per-cell failure in this module."""
    from app.compute.storage_shared_infra import compute_storage_and_shared_infra

    storage_bill_state = None
    shared_bill_state = None
    if azure_provider is not None:
        storage_bill_state = azure_provider.bill_state_for(period, "infra_storage")
        shared_bill_state = azure_provider.bill_state_for(period, "infra_shared")
        _maybe_record_azure_detail(azure_provider, period, azure_detail_sink)

    rows = compute_storage_and_shared_infra(
        conn, sonic_db, period, list(in_scope_org_ids), run_id, pool_ruling=pool_ruling,
        storage_bill_state=storage_bill_state, shared_bill_state=shared_bill_state,
        result_sink=informational_result_sink,
    )
    return [
        CostFactRecord(
            org_id=int(r.org_id), cost_type=r.cost_type, period=r.period, state=r.state,
            amount_usd=r.amount_usd, method=r.method, proxy_metric=r.proxy_metric,
            proxy_share=r.proxy_share, blocked_reason=r.blocked_reason,
            pool_degraded=r.pool_degraded,
        )
        for r in rows if r.cost_type == cost_type
    ]


def _data_pipeline_cell_producer(
    *, conn, sonic_db, period: date, in_scope_org_ids, run_id, pool_ruling: str,
    azure_provider=None, azure_detail_sink: Optional[Dict[str, object]] = None,
    informational_result_sink: Optional[Dict[str, object]] = None,
) -> List[CostFactRecord]:
    """C4/ADR-0011: wires T11's real `compute_data_pipeline_for_period`
    (row-count-share) in exactly the same producer-returns-records shape as
    `_llm_cell_producer`/`_vendor_saas_cell_producer` -- this function itself
    never writes to `cost_fact`; the orchestrator's caller (T15's
    `run_job`/`upsert_cost_facts`) is the sole writer (ADR-0011 §2).

    AC4 (002/tasks.md): when `azure_provider` is supplied, this producer
    obtains `data_pipeline`'s `BucketBillState` from
    `azure_provider.bill_state_for(period, "data_pipeline")` -- NOT from the
    manual path -- and passes it through to `compute_data_pipeline_for_
    period`'s injected `pipeline_bill_state=` (AC3). A raise from that call
    is deliberately left UNCAUGHT here, for the same R7 reason
    `_storage_shared_infra_cell_producer` documents: `run_cells`'s existing
    isolation converts it into a Blocked cell for exactly this `CellSpec`'s
    own `data_pipeline` cost_type."""
    from app.compute.data_pipeline import compute_data_pipeline_for_period

    pipeline_bill_state = None
    if azure_provider is not None:
        pipeline_bill_state = azure_provider.bill_state_for(period, "data_pipeline")
        _maybe_record_azure_detail(azure_provider, period, azure_detail_sink)

    facts = compute_data_pipeline_for_period(
        conn, sonic_db, period, list(in_scope_org_ids), run_id, pool_ruling=pool_ruling,
        pipeline_bill_state=pipeline_bill_state,
        result_sink=informational_result_sink,
    )
    return [
        CostFactRecord(
            org_id=int(f.org_id), cost_type="data_pipeline", period=f.period, state=f.state,
            amount_usd=f.amount_usd, method=f.method, proxy_metric=f.proxy_metric,
            proxy_share=f.proxy_share, blocked_reason=f.blocked_reason,
            pool_degraded=f.pool_degraded,
        )
        for f in facts
    ]


def _persist_llm_unattributed_and_note(conn, run_id: Optional[int], llm_compute_result) -> None:
    """C6 AC6: durably persist C2's `unattributed_llm` row and RK6's
    data-quality note for a real orchestrated run, using `llm_cost.py`'s
    already-built persistence functions -- deliberately NOT the convenience
    `persist_llm_compute_result`, because that function ALSO calls
    `upsert_llm_cost_facts`, which would `INSERT INTO cost_fact` directly a
    SECOND time for the same llm rows this orchestrator's caller
    (`app.persistence.cost_fact.upsert_cost_facts`) already persists from
    `OrchestratorResult.records` -- a double-write ADR-0011's sole-writer
    rule (and C7 AC3's future "INSERT INTO cost_fact in exactly one module"
    check) forbids. Only the two NON-cost_fact side effects run here.

    A no-op (returns immediately, writes nothing) when `run_id is None`:
    `unattributed_llm.run_id` is `BIGINT NOT NULL REFERENCES job_run (id)`
    (0004_unattributed_llm.sql) -- there is no valid row to write without a
    real job_run id, and `run_orchestrator` is a supported, tested standalone
    entry point (no job_run row exists yet) independent of `run_job`, so this
    must degrade honestly rather than attempt a doomed NOT-NULL-violating
    INSERT (which would poison the caller's transaction for everything after
    it on the same `conn` -- discovered via the real regression this
    guard fixes, see this ticket's completion report).

    Raises on failure (a bad/absent `conn`, a genuine DB error, etc.) -- the
    caller (`run_orchestrator`) is responsible for catching this, ROLLING
    BACK `conn` (a failed statement leaves a Postgres transaction unusable
    until rolled back -- otherwise every subsequent statement on the same
    connection, including `run_job`'s own `upsert_cost_facts`/
    `finish_job_run` calls, fails with `InFailedSqlTransaction`), and
    recording the error, exactly like any other producer failure, rather
    than letting a persistence bug crash the whole run or corrupt unrelated
    writes later in it.

    ORDERING CAVEAT, FIXED BY C7 AC4 (kept here for context, not because it
    is still open): when this executes inside
    `app.persistence.job_run.run_job`'s `produce_records(period, run_id)`
    step (the real production path, C14/ADR-0022), `finish_job_run` runs
    AFTER this function returns.
    Before C7, `finish_job_run` REPLACED `job_run.stats` wholesale, which
    would have silently dropped the note this function just wrote. As of C7
    AC4, `app.persistence.job_run.finish_job_run` MERGES `stats` (a jsonb
    `||`, same pattern `persist_llm_data_quality_note` already used) instead
    of clobbering it, so the note written here survives regardless of
    whether a caller also folds it into the stats dict passed to
    `finish_job_run` (`merge_llm_data_quality_note` remains available as a
    second, equally-safe integration point, not the only safe one anymore).
    The `unattributed_llm` row itself was never subject to any clobber: it
    is a separate table `finish_job_run` never touches, and is durable as
    soon as this function returns.
    """
    if run_id is None:
        return

    from app.compute.llm_cost import persist_llm_data_quality_note, upsert_unattributed_llm

    # BC6 FIX: `llm_compute_result.unattributed` is BC4's `List[
    # UnattributedLLM]` -- one row per vendor (always 2, one per `openai`/
    # `anthropic`), never a single combined row. The OLD code here called
    # `upsert_unattributed_llm(conn, llm_compute_result.unattributed)` --
    # passing the WHOLE LIST where `upsert_unattributed_llm(conn, row:
    # UnattributedLLM)` expects ONE row -- which would raise/mis-write the
    # instant a real per-vendor `LLMComputeResult` reached this function.
    # Iterate and persist each vendor's row independently instead (R14: each
    # vendor's unattributed figure is independently Computed/Blocked, so each
    # gets its own upsert call, exactly like the per-vendor cost_fact slices
    # above it).
    if llm_compute_result.unattributed:
        for row in llm_compute_result.unattributed:
            upsert_unattributed_llm(conn, row)
    if llm_compute_result.data_quality_note:
        persist_llm_data_quality_note(conn, run_id, llm_compute_result.data_quality_note)


def _persist_llm_model_lines(
    conn, run_id: Optional[int], period: date, model_lines_by_vendor: Dict[str, list],
) -> None:
    """BC6 AC4: durably persist BC4's per-(vendor, model) breakdown
    (`llm_compute_result.model_lines_by_vendor`) via BC5's `app.compute.
    llm_cost.persist_llm_model_lines` (itself a thin per-vendor loop over
    `app.persistence.llm_model_cost_line.replace_period_vendor_lines`),
    isolated EXACTLY like `_persist_llm_unattributed_and_note`/`_persist_
    azure_detail` -- caught, `conn.rollback()`ed, and recorded into
    `cell_errors["llm_model_cost_line_persistence"]` at the call site in
    `run_orchestrator`, never raised out of this function's caller, and
    never touching the already-produced/already-isolated llm `CostFactRecord`s
    (those are persisted separately, by `run_orchestrator`'s own caller, from
    `OrchestratorResult.records`).

    A no-op (writes nothing) when `run_id is None`, mirroring `_persist_
    azure_detail`'s posture (NOT `_persist_llm_unattributed_and_note`'s
    reason, though the effect is the same): `llm_model_cost_line.run_id` is
    a NULLABLE FK (like `azure_cost_line.run_id`, unlike `unattributed_llm.
    run_id`'s NOT NULL), so writing a NULL-run_id row would not itself
    violate any constraint -- but it would persist a per-model detail
    snapshot this run could never be traced back to via `job_run`, so this
    degrades honestly (skips the write) rather than persist an orphaned
    detail snapshot, exactly the same call `_persist_azure_detail` already
    makes for the identical reason.

    Raises on failure -- the caller is responsible for catching this,
    rolling back `conn`, and recording the error, exactly like the other two
    persistence helpers in this module.
    """
    if run_id is None:
        return

    from app.compute.llm_cost import persist_llm_model_lines

    persist_llm_model_lines(conn, run_id, period, model_lines_by_vendor)


def _persist_azure_detail(conn, run_id: Optional[int], period: date, azure_lines) -> None:
    """AC4 (specs/002-azure-live-cost-source/tasks.md) criterion 3: durably
    persist AC1's per-resource Azure line detail for this run via AC2's
    `replace_period_lines`, mirroring `_persist_llm_unattributed_and_note`
    immediately above -- same isolation contract, deliberately not a
    reinvented mechanism:

    A no-op (writes nothing) when `run_id is None`: `run_orchestrator` is a
    supported standalone entry point independent of `run_job` (no real
    `job_run` row exists yet in that case). `azure_cost_line.run_id` is a
    NULLABLE FK (unlike `unattributed_llm.run_id`'s `NOT NULL`), so writing
    a NULL-run_id row would not itself violate any constraint -- but it
    would persist an audit snapshot this run could never be traced back to
    via `job_run`, so this degrades honestly (skips the write) rather than
    persist an orphaned detail snapshot, matching
    `_persist_llm_unattributed_and_note`'s own posture even though the
    underlying reason (nullable vs. NOT NULL FK) differs.

    Raises on failure -- the caller (`run_orchestrator`) is responsible for
    catching this, ROLLING BACK `conn`, and recording the error into
    `cell_errors["azure_detail_persistence"]`, exactly like
    `_persist_llm_unattributed_and_note`'s own contract, rather than letting
    a persistence bug crash the whole run or poison the connection for
    every statement that runs on it afterward (including `run_job`'s own
    subsequent `upsert_cost_facts`/`finish_job_run` calls, when this
    executes inside the real `produce_records(period, run_id)` step).

    Interaction with the LLM persistence step immediately above this
    function's call site (verified against a real Postgres instance while
    building this ticket, not assumed): `upsert_unattributed_llm` and
    `persist_llm_data_quality_note` (called from `_persist_llm_unattributed_
    and_note`) each issue their OWN `conn.commit()` internally, so that
    step's writes are already durable, independent transactions by the time
    it returns -- a LATER failure in THIS function does not, and cannot,
    roll back anything the LLM step already wrote. `replace_period_lines`
    (AC2) itself never commits (matching `upsert_cost_facts`'s own "caller
    controls the transaction boundary" contract), so a failure here only
    ever discards THIS call's own pending, not-yet-committed `DELETE`+
    `INSERT` attempt on `azure_cost_line` -- never `cost_fact` (which is
    written later, by `run_job`, outside this function entirely) and never
    the already-committed LLM-side writes. This is a real, tested property
    of the current code (not a documented risk to work around) -- see this
    ticket's completion report and its regression test for the concrete
    proof against a live database.
    """
    if run_id is None:
        return

    from app.persistence.azure_cost_line import replace_period_lines

    replace_period_lines(conn, run_id, period, azure_lines)


# --------------------------------------------------------------------------
# Informational-org (65/780) wiring -- follow-up ticket to
# `app.compute.internal_org_cost`'s own module docstring, which built these
# compute/persist entry points but deliberately did NOT wire them into this
# module's automatic scheduled path (see that module's own "SCOPE" section).
# This section closes that gap: it invokes each category's informational
# compute function using the SAME already-fetched real-bill/vendor-report
# data the customer-facing cell producer above already resolved this run
# (via the `*_result_sink`/`llm_result_sink` mechanisms threaded through
# `build_default_cells`/`_llm_cell_producer` etc.), and persists the result
# via `upsert_internal_org_cost_facts`, isolated EXACTLY like
# `_persist_llm_unattributed_and_note`/`_persist_azure_detail` above (caught,
# `conn.rollback()`, recorded into `cell_errors`, never raised out of
# `run_orchestrator`, never touching the already-produced customer-facing
# `CostFactRecord`s for any category).
# --------------------------------------------------------------------------

def _informational_org_ids() -> Tuple[str, ...]:
    from app.compute.org_scope import R5_EXCLUDED_ORG_IDS

    return tuple(sorted(R5_EXCLUDED_ORG_IDS, key=int))


def _informational_blocked_records(
    cost_type: str, vendor_slices: Tuple[Optional[str], ...], period: date, reason: str,
):
    """Builds Blocked `InternalOrgCostFactRecord`s for org 65/780, for use
    when the customer-facing cell that same category's informational figure
    piggybacks on itself failed this run (a real vendor/credential/manual-
    bill failure, recorded in `cell_errors`) -- per this ticket's own
    instruction, the informational figure must reflect the SAME Blocked
    state/reason as the customer-facing failure it rides on, never a
    silently different state."""
    from app.persistence.internal_org_cost_fact import InternalOrgCostFactRecord

    return [
        InternalOrgCostFactRecord(
            org_id=int(oid), cost_type=cost_type, vendor_slice=slice_, period=period,
            state="blocked", blocked_reason=reason,
        )
        for oid in _informational_org_ids()
        for slice_ in vendor_slices
    ]


def _persist_informational_records(conn, run_id: Optional[int], records) -> None:
    """Persists org 65/780's informational records via
    `app.persistence.internal_org_cost_fact.upsert_internal_org_cost_facts`.

    A no-op (writes nothing) when `run_id is None` or `records` is empty --
    mirroring `_persist_azure_detail`'s/`_persist_llm_model_lines`'s posture
    (`internal_org_cost_fact.run_id` is a NULLABLE FK, like theirs, so a
    NULL-run_id row would not violate any constraint, but it would persist a
    figure this run could never be traced back to via `job_run`; degrades
    honestly rather than write an orphaned row). Raises on failure -- the
    caller is responsible for catching this, rolling back `conn`, and
    recording the error, exactly like the other persistence helpers here.
    """
    if run_id is None or not records:
        return

    from app.persistence.internal_org_cost_fact import upsert_internal_org_cost_facts

    upsert_internal_org_cost_facts(conn, run_id, records)


def _compute_informational_allocated_so_far(
    informational_records: Sequence[object],
) -> Dict[str, Optional[Decimal]]:
    """Informational analogue of `compute_allocated_so_far_excl_vendor`,
    over org 65/780's OWN `InternalOrgCostFactRecord`s (llm + infra_storage +
    infra_shared + data_pipeline) produced THIS SAME run -- used as
    `compute_vendor_saas_informational_records`'s `informational_allocated_
    so_far` input for the "combined" (categories=None / mixed) run shape,
    where all five categories' informational figures are available from
    this one run's own output. `None` for an org if any of the four is not
    `state == 'computed'` for it (llm requires BOTH vendor slices computed),
    mirroring `compute_allocated_so_far_excl_vendor`'s identical rule for
    the customer-facing side."""
    non_vendor_types = ("infra_storage", "infra_shared", "data_pipeline")
    org_ids = _informational_org_ids()
    by_org: Dict[str, Dict[str, list]] = {oid: {} for oid in org_ids}
    for r in informational_records:
        if r.cost_type == "llm":
            by_org.setdefault(str(r.org_id), {}).setdefault("llm", []).append(r)
        elif r.cost_type in non_vendor_types:
            by_org.setdefault(str(r.org_id), {}).setdefault(r.cost_type, []).append(r)

    result: Dict[str, Optional[Decimal]] = {}
    for oid in org_ids:
        rows_by_type = by_org.get(oid, {})
        llm_rows = rows_by_type.get("llm", [])
        if len(llm_rows) != 2 or any(t not in rows_by_type for t in non_vendor_types):
            result[oid] = None
            continue
        all_rows = llm_rows + [r for t in non_vendor_types for r in rows_by_type[t]]
        if any(r.state != "computed" for r in all_rows):
            result[oid] = None
            continue
        result[oid] = sum((r.amount_usd or Decimal("0")) for r in all_rows)
    return result


def _read_internal_org_cost_fact_rows_for_month(
    conn, month_start: date, next_month_start: date, org_ids: Sequence[int],
) -> List[Tuple[int, str, date, str, Optional[Decimal]]]:
    """Cross-grain informational analogue of `_read_daily_cost_fact_rows_for_
    month`, reading `internal_org_cost_fact` (org 65/780's own table) instead
    of `cost_fact` -- for the exact same "pure month-run" reason that
    function exists (see `compute_informational_allocated_so_far_for_month`
    below). Read-only."""
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT org_id, cost_type, period, state, amount_usd
            FROM internal_org_cost_fact
            WHERE cost_type IN ('llm', 'infra_storage', 'infra_shared', 'data_pipeline')
              AND period >= %(month_start)s AND period < %(next_month_start)s
              AND org_id = ANY(%(org_ids)s)
            """,
            {
                "month_start": month_start,
                "next_month_start": next_month_start,
                "org_ids": list(org_ids),
            },
        )
        return cur.fetchall()


def compute_informational_allocated_so_far_for_month(
    conn, period: date, *, today: Optional[date] = None,
) -> Dict[str, Optional[Decimal]]:
    """Cross-grain informational analogue of `compute_allocated_so_far_excl_
    vendor_for_month` -- used as `compute_vendor_saas_informational_records`'s
    `informational_allocated_so_far` input for a genuine "pure month-run"
    (`categories={"vendor_saas"}` alone, no daily category in this same run):
    there is no same-run informational output for the four daily categories
    to derive org 65/780's own already-allocated total from (the daily
    categories' informational rows were written by a SEPARATE, day-grain
    run), so this reads THAT SEPARATE run's already-persisted
    `internal_org_cost_fact` rows for every elapsed calendar day in `period`'s
    month instead, mirroring `compute_allocated_so_far_excl_vendor_for_month`'s
    exact month-to-date/measurability rules one-for-one, over org 65/780's
    own table instead of `cost_fact`."""
    today = today or date.today()
    org_ids = _informational_org_ids()
    month_start, next_month_start = _month_bounds(period)

    rows = _read_internal_org_cost_fact_rows_for_month(
        conn, month_start, next_month_start, [int(oid) for oid in org_ids]
    )

    by_org_day: Dict[str, Dict[date, Dict[str, object]]] = {}
    for org_id, cost_type, row_period, state, amount_usd in rows:
        day_bucket = by_org_day.setdefault(str(org_id), {}).setdefault(row_period, {})
        if cost_type == "llm":
            day_bucket.setdefault("llm_slices", []).append((state, amount_usd))
        else:
            day_bucket[cost_type] = (state, amount_usd)

    month_end = next_month_start - timedelta(days=1)
    upper_bound = min(month_end, today)
    all_days: List[date] = []
    day = month_start
    while day <= upper_bound:
        all_days.append(day)
        day += timedelta(days=1)

    result: Dict[str, Optional[Decimal]] = {}
    for oid in org_ids:
        org_days = by_org_day.get(oid, {})
        total = Decimal("0")
        measurable = True
        for day in all_days:
            day_data = org_days.get(day)
            if day_data is None:
                measurable = False
                break
            llm_slices = day_data.get("llm_slices", [])
            if len(llm_slices) != 2 or any(state != "computed" for state, _amt in llm_slices):
                measurable = False
                break
            day_total = sum((amt or Decimal("0")) for _state, amt in llm_slices)
            for cat in ("infra_storage", "infra_shared", "data_pipeline"):
                entry = day_data.get(cat)
                if entry is None or entry[0] != "computed":
                    measurable = False
                    break
                day_total += entry[1] or Decimal("0")
            if not measurable:
                break
            total += day_total
        result[oid] = total if measurable else None
    return result


def compute_allocated_so_far_excl_vendor(
    records: Sequence[CostFactRecord], in_scope_org_ids: Sequence[str],
) -> Dict[str, Optional[Decimal]]:
    """Builds HubSpot's spend-share denominator input exactly per
    app.compute.vendor_saas.compute_hubspot_slice's documented contract: an
    org's "already-allocated spend" is the sum of llm + infra_storage +
    infra_shared + data_pipeline, and is `None` (not 0) if ANY of those four
    is not yet Computed for that org -- so an org with an incomplete
    upstream allocation is correctly treated as unmeasurable for the
    HubSpot pool (per T12's own docstring), not silently allocated $0.

    BC6 FIX (ADR-0033 SS1): `llm` is now ALWAYS two records per org (one per
    `vendor_slice in ('openai','anthropic')`, never a single NULL-slice
    row) -- the OLD `by_org[org][cost_type] = r` shape silently overwrote
    one vendor's record with the other's, undercounting `llm` by whichever
    slice happened to be assigned last. `llm`'s two slices are now
    aggregated explicitly: BOTH must be `state == "computed"` for `llm` to
    count as complete for that org that period (a single Blocked vendor
    slice makes the WHOLE org unmeasurable for this denominator, never a
    silent partial/one-vendor-only sum), and their amounts are summed.
    """
    non_vendor_types = ("llm", "infra_storage", "infra_shared", "data_pipeline")
    by_org: Dict[str, Dict[str, List[CostFactRecord]]] = {str(oid): {} for oid in in_scope_org_ids}
    for r in records:
        if r.cost_type in non_vendor_types:
            by_org.setdefault(str(r.org_id), {}).setdefault(r.cost_type, []).append(r)

    result: Dict[str, Optional[Decimal]] = {}
    for oid in in_scope_org_ids:
        rows_by_type = by_org.get(str(oid), {})
        llm_rows = rows_by_type.get("llm", [])
        if len(rows_by_type) != len(non_vendor_types) or len(llm_rows) != 2:
            result[str(oid)] = None
            continue
        all_rows = [r for rs in rows_by_type.values() for r in rs]
        if any(r.state != "computed" for r in all_rows):
            result[str(oid)] = None
            continue
        result[str(oid)] = sum((r.amount_usd or Decimal("0")) for r in all_rows)
    return result


def _month_bounds(period: date) -> Tuple[date, date]:
    """[month_start, next_month_start) for the calendar month `period` falls
    in -- used by `compute_allocated_so_far_excl_vendor_for_month` to bound
    its cross-grain `cost_fact` read to exactly the target month's days."""
    month_start = period.replace(day=1)
    if month_start.month == 12:
        next_month_start = date(month_start.year + 1, 1, 1)
    else:
        next_month_start = date(month_start.year, month_start.month + 1, 1)
    return month_start, next_month_start


def _read_daily_cost_fact_rows_for_month(
    conn, month_start: date, next_month_start: date, org_ids: Sequence[int],
) -> List[Tuple[int, str, date, str, Optional[Decimal]]]:
    """BC6 AC3: the one direct `cost_fact` READ this module performs --
    every other function here only ever returns/consumes `CostFactRecord`s a
    producer built, never queries the table itself. Justified as a genuine
    cross-grain exception (see `compute_allocated_so_far_excl_vendor_for_
    month`'s own docstring): a pure month-run has no other honest source for
    the four daily categories' already-persisted history. Read-only; never
    writes (ADR-0011's sole-cost_fact-writer rule governs INSERT/UPDATE, not
    a plain SELECT)."""
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT org_id, cost_type, period, state, amount_usd
            FROM cost_fact
            WHERE cost_type IN ('llm', 'infra_storage', 'infra_shared', 'data_pipeline')
              AND period >= %(month_start)s AND period < %(next_month_start)s
              AND org_id = ANY(%(org_ids)s)
            """,
            {
                "month_start": month_start,
                "next_month_start": next_month_start,
                "org_ids": list(org_ids),
            },
        )
        return cur.fetchall()


def compute_allocated_so_far_excl_vendor_for_month(
    conn, period: date, in_scope_org_ids: Sequence[str], *, today: Optional[date] = None,
) -> Dict[str, Optional[Decimal]]:
    """BC6 AC3 -- the CROSS-GRAIN restatement of `compute_allocated_so_far_
    excl_vendor` (above) for a "pure month-run": a run whose `categories`
    request is `{"vendor_saas"}` alone, with none of the four daily
    categories computed in that SAME run (the shape ADR-0031's dual-cadence
    design actually produces -- the four are computed by a separate,
    day-grain run). There is no same-run non-vendor output to derive
    HubSpot's spend-share denominator from in that shape, so this reads the
    four categories' ALREADY-PERSISTED `cost_fact` rows for every ELAPSED
    calendar day in `period`'s month (via the caller's own `conn`) and sums
    them per org -- the day-grain restatement of the exact same "None if any
    of the four is not Computed" rule `compute_allocated_so_far_excl_vendor`
    already encodes, extended over a month-to-date span of day rows instead
    of one run's in-memory batch.

    MONTH-TO-DATE FIX (post-BC6, explicit sponsor product decision following
    qa-engineer's AV1 review): the original BC6 AC3 build enumerated EVERY
    calendar day in the target month, including days that had not happened
    yet -- since a still-in-progress month always has future days with no
    row by definition, every org read as unmeasurable for HubSpot's share for
    most of every month, until it fully closed (see git history for the
    original docstring's own "KNOWN, FLAGGED CONSEQUENCE" section, which
    flagged exactly this and explicitly deferred the decision). The sponsor
    has since decided this must read month-to-date instead: the enumerated
    days are bounded to `min(last day of target month, today)` -- so only
    days that have actually occurred (through `today`) need a Computed row;
    future days within the same month are no longer required. A month whose
    end has already passed relative to `today` is unaffected: `min(month_end,
    today) == month_end`, so every one of its days is still required, exactly
    as before. This is a deliberate, narrow deviation from tasks.md's own AC3
    text ("over the whole target month") -- tasks.md/plan.md should be
    updated to reflect the amended reading; not done here (out of a
    backend-developer ticket's scope to edit spec docs).

    Measurability rule (UNCHANGED except for which days are enumerated): an
    org is unmeasurable (`None`) for the month if ANY elapsed calendar day
    (today or earlier, within the target month) is missing a row for any of
    the four categories, or has one Blocked, for that org. `llm` counts as
    present-and-computed for a day only when BOTH its `openai` and
    `anthropic` `cost_fact` rows exist for that day and are `state ==
    'computed'` (ADR-0033 SS1's two-slice shape) -- a single Blocked vendor
    slice on any one elapsed day makes that day, and therefore the whole
    month, unmeasurable for that org; never a partial/one-vendor-only sum
    silently substituted. A day strictly AFTER `today` is simply not
    enumerated at all -- its absence (or a Blocked state, if the daily sweep
    somehow already wrote one) has no bearing on measurability.

    `today` follows this module's/`worker/scheduler.py`'s existing
    `today: Optional[date] = None` convention (see `sweep_periods`/
    `sweep_days`): `None` (the default, and what every real caller uses)
    resolves to `date.today()` at call time; an explicit override exists
    purely for deterministic tests, exactly like `sweep_days(today=...)`.
    """
    today = today or date.today()
    scoped = sorted({str(oid) for oid in in_scope_org_ids}, key=int)
    month_start, next_month_start = _month_bounds(period)
    org_ids_int = [int(oid) for oid in scoped]

    rows = _read_daily_cost_fact_rows_for_month(conn, month_start, next_month_start, org_ids_int)

    by_org_day: Dict[str, Dict[date, Dict[str, object]]] = {}
    for org_id, cost_type, row_period, state, amount_usd in rows:
        day_bucket = by_org_day.setdefault(str(org_id), {}).setdefault(row_period, {})
        if cost_type == "llm":
            day_bucket.setdefault("llm_slices", []).append((state, amount_usd))
        else:
            day_bucket[cost_type] = (state, amount_usd)

    # Month-to-date bound: only days from month_start through
    # min(month_end, today) are REQUIRED. A month whose last day is already
    # <= today (i.e. has closed, or closes today) still requires every one
    # of its days -- unchanged from the original "whole month" behavior.
    month_end = next_month_start - timedelta(days=1)
    upper_bound = min(month_end, today)
    all_days: List[date] = []
    day = month_start
    while day <= upper_bound:
        all_days.append(day)
        day += timedelta(days=1)

    result: Dict[str, Optional[Decimal]] = {}
    for oid in scoped:
        org_days = by_org_day.get(oid, {})
        total = Decimal("0")
        measurable = True
        for day in all_days:
            day_data = org_days.get(day)
            if day_data is None:
                measurable = False
                break
            llm_slices = day_data.get("llm_slices", [])
            if len(llm_slices) != 2 or any(state != "computed" for state, _amt in llm_slices):
                measurable = False
                break
            day_total = sum((amt or Decimal("0")) for _state, amt in llm_slices)
            for cat in ("infra_storage", "infra_shared", "data_pipeline"):
                entry = day_data.get(cat)
                if entry is None or entry[0] != "computed":
                    measurable = False
                    break
                day_total += entry[1] or Decimal("0")
            if not measurable:
                break
            total += day_total
        result[oid] = total if measurable else None
    return result


def build_default_cells(
    *,
    in_scope_org_ids: Sequence[str],
    period: date,
    run_id: Optional[int],
    anthropic_provider=None,
    openai_provider=None,
    langfuse_vendor_share=None,
    session_org_resolver: Optional[Callable[[List[str]], Dict[str, str]]] = None,
    conn=None,
    sonic_db=None,
    fathom_source=None,
    notion_source=None,
    org_allocated_so_far_excl_vendor: Optional[Dict[str, Optional[Decimal]]] = None,
    pool_ruling: str = "show_but_flag",
    llm_result_sink: Optional[Dict[str, object]] = None,
    azure_provider=None,
    azure_detail_sink: Optional[Dict[str, object]] = None,
    categories: Optional[Iterable[str]] = None,
    storage_shared_informational_sink: Optional[Dict[str, object]] = None,
    data_pipeline_informational_sink: Optional[Dict[str, object]] = None,
    vendor_saas_informational_sink: Optional[Dict[str, object]] = None,
) -> List[CellSpec]:
    """Wires this repo's real T9 (llm_cost), T10 (storage_shared_infra,
    C3/ADR-0011), T11 (data_pipeline, C4/ADR-0011), and T12 (vendor_saas)
    compute modules into CellSpecs -- no `NotYetImplementedCategory`
    placeholder remains registered for any of the five categories as of C3.
    `org_allocated_so_far_excl_vendor` should normally be produced by
    `compute_allocated_so_far_excl_vendor` (same-run) or `compute_allocated_
    so_far_excl_vendor_for_month` (cross-grain, BC6) over the non-vendor
    cells' own output (see `run_orchestrator`); it defaults to "every org
    unmeasurable" if not supplied, which is also the honest answer whenever
    any of the four non-vendor categories is not Computed for an org.
    `llm_result_sink` (C6 AC6) is an optional mutable dict passed straight
    through to the llm cell's producer (`_llm_cell_producer`) so a caller
    can recover the full `LLMComputeResult` (unattributed/data_quality_note/
    model_lines_by_vendor) alongside the ordinary `CostFactRecord` list --
    see `run_orchestrator`.

    BC6: `langfuse=` is REMOVED (see this module's own "BC6 UPDATE" docstring
    section above) -- replaced by `anthropic_provider` (BC1's
    `AnthropicDayReportProvider`), `openai_provider` (BC2's
    `OpenAIDayReportProvider`), and `langfuse_vendor_share` (BC4's
    `LangfuseVendorShareSource`, or `None` for "Langfuse credentials
    absent"), passed straight through to `_llm_cell_producer`.

    `categories` (BC6 AC1): an optional subset of `ALL_CATEGORIES`. `None`
    (the default) returns all five `CellSpec`s, preserving the exact prior
    behavior. When supplied, only the `CellSpec`s whose `cost_type` is in
    the requested set are returned -- an un-requested category's producer
    closure is never even constructed, let alone run, so a day-run
    (`categories={"llm","infra_storage","infra_shared","data_pipeline"}`)
    and a month-run (`categories={"vendor_saas"}`) each get exactly the
    cells their grain owns, nothing more.

    `azure_provider` (AC4, specs/002-azure-live-cost-source/tasks.md; an
    `app.compute.azure_infra_cost.AzureBucketReportProvider` OR its BC3
    day-grain sibling `AzureDailyBucketReportProvider` -- both share the
    same `bill_state_for`/`resource_detail` interface, so either is a valid,
    unmodified drop-in here) and `azure_detail_sink` (a mutable dict,
    mirroring `llm_result_sink`) are passed straight through to the
    `infra_storage`/`infra_shared`/`data_pipeline` `CellSpec`s only --
    `llm`/`vendor_saas` never consult Azure. When `azure_provider` is `None`
    (the default), those three producers fall back to the pre-existing
    manual `_bill_state_for` path inside their own compute modules, unchanged
    (DG-AZ-OVERRIDE).
    """
    session_org_resolver = session_org_resolver or (lambda ids: {})
    allocated = (
        org_allocated_so_far_excl_vendor
        if org_allocated_so_far_excl_vendor is not None
        else {str(oid): None for oid in in_scope_org_ids}
    )

    cells = [
        CellSpec(
            name="llm", cost_type="llm", vendor_slices=("openai", "anthropic"),
            producer=lambda: _llm_cell_producer(
                in_scope_org_ids=in_scope_org_ids, period=period, run_id=run_id,
                anthropic_provider=anthropic_provider, openai_provider=openai_provider,
                langfuse_vendor_share=langfuse_vendor_share,
                session_org_resolver=session_org_resolver,
                result_sink=llm_result_sink,
            ),
        ),
        CellSpec(
            name="infra_storage", cost_type="infra_storage", vendor_slices=(None,),
            producer=lambda: _storage_shared_infra_cell_producer(
                cost_type="infra_storage", conn=conn, sonic_db=sonic_db, period=period,
                in_scope_org_ids=in_scope_org_ids, run_id=run_id, pool_ruling=pool_ruling,
                azure_provider=azure_provider, azure_detail_sink=azure_detail_sink,
                informational_result_sink=storage_shared_informational_sink,
            ),
        ),
        CellSpec(
            name="infra_shared", cost_type="infra_shared", vendor_slices=(None,),
            producer=lambda: _storage_shared_infra_cell_producer(
                cost_type="infra_shared", conn=conn, sonic_db=sonic_db, period=period,
                in_scope_org_ids=in_scope_org_ids, run_id=run_id, pool_ruling=pool_ruling,
                azure_provider=azure_provider, azure_detail_sink=azure_detail_sink,
                informational_result_sink=storage_shared_informational_sink,
            ),
        ),
        CellSpec(
            name="data_pipeline", cost_type="data_pipeline", vendor_slices=(None,),
            producer=lambda: _data_pipeline_cell_producer(
                conn=conn, sonic_db=sonic_db, period=period,
                in_scope_org_ids=in_scope_org_ids, run_id=run_id, pool_ruling=pool_ruling,
                azure_provider=azure_provider, azure_detail_sink=azure_detail_sink,
                informational_result_sink=data_pipeline_informational_sink,
            ),
        ),
        CellSpec(
            name="vendor_saas", cost_type="vendor_saas",
            vendor_slices=("fathom", "notion", "hubspot", "customer_io"),
            producer=lambda: _vendor_saas_cell_producer(
                conn=conn, sonic_db=sonic_db, fathom_source=fathom_source,
                notion_source=notion_source, period=period,
                in_scope_org_ids=in_scope_org_ids,
                org_allocated_so_far_excl_vendor=allocated, run_id=run_id,
                pool_ruling=pool_ruling,
                informational_result_sink=vendor_saas_informational_sink,
            ),
        ),
        # T2 (specs/004-gap-vendor-cost-sources, ADR-0037 SS1/C6): Parallel.ai
        # + E2B, day-grain. Threads the already-present sonic_db/period/
        # in_scope_org_ids/run_id -- no new params needed. Filtered in/out by
        # `categories` exactly like every other cell below.
        CellSpec(
            name="vendor_usage", cost_type="vendor_usage",
            vendor_slices=("parallel_ai", "e2b"),
            producer=lambda: _vendor_usage_cell_producer(
                sonic_db=sonic_db, period=period, in_scope_org_ids=in_scope_org_ids, run_id=run_id,
            ),
        ),
    ]

    if categories is None:
        return cells

    wanted = set(categories)
    unknown = wanted - set(ALL_CATEGORIES)
    if unknown:
        raise ValueError(f"build_default_cells: unknown categories requested: {sorted(unknown)}")
    return [c for c in cells if c.cost_type in wanted]


def run_orchestrator(
    *,
    in_scope_org_ids: Optional[Sequence[str]] = None,
    period: date,
    run_id: Optional[int] = None,
    categories: Optional[Iterable[str]] = None,
    anthropic_provider=None,
    openai_provider=None,
    langfuse_vendor_share=None,
    session_org_resolver: Optional[Callable[[List[str]], Dict[str, str]]] = None,
    conn=None,
    sonic_db=None,
    fathom_source=None,
    notion_source=None,
    pool_ruling: str = "show_but_flag",
    azure_provider=None,
    azure_detail_sink: Optional[Dict[str, object]] = None,
    today: Optional[date] = None,
) -> OrchestratorResult:
    """Top-level T13 entry point over this repo's currently-real producers.

    `today` (post-BC6 month-to-date fix): threaded ONLY into the cross-grain
    `compute_allocated_so_far_excl_vendor_for_month` call below (the ONLY
    place in this function that has any notion of "today" at all) --
    `None` (the default, and what every real caller uses) resolves to
    `date.today()` inside that function, matching this module's/`worker/
    scheduler.py`'s existing `today: Optional[date] = None` convention
    (`sweep_periods`/`sweep_days`); an explicit override exists purely for
    deterministic tests.

    BC6 (`categories`, AC1): an optional subset of `ALL_CATEGORIES`. `None`
    (the default) preserves the exact prior behavior -- every category is
    computed together in this one run, deriving HubSpot's denominator from
    THIS run's own same-period non-vendor output (`compute_allocated_so_far_
    excl_vendor`, the "legacy/combined" shape below). This remains valid and
    is NOT removed: `worker/scheduler.py`'s one current production call site
    is not yet split into day/month sweeps (that split is BC7's job, C9,
    ADR-0031 SS3 -- out of this ticket's scope), so it keeps using this
    default. When `categories` IS supplied, this function builds/runs cells
    for ONLY that subset -- a day-run (`categories={"llm","infra_storage",
    "infra_shared","data_pipeline"}`) produces ZERO `vendor_saas` records; a
    month-run (`categories={"vendor_saas"}`) produces ZERO records for the
    other four (proven by `tests/test_orchestrator.py`'s
    `TestBC6CategorySubset`). A month-run in this second shape has no
    same-run non-vendor output to derive HubSpot's denominator from, so it
    is instead derived via the CROSS-GRAIN `compute_allocated_so_far_excl_
    vendor_for_month` (AC3, above) over the whole target month's
    already-persisted daily `cost_fact` rows (requires a real `conn`; falls
    back to "every org unmeasurable" if `conn` is `None`, matching this
    module's usual degrade-honestly posture elsewhere).

    Suitable as the basis for the `produce_records` callable T15/C14's
    `run_job` expects (`Callable[[date, int], Sequence[CostFactRecord]]`,
    invoked as `produce_records(period, run_id)` -- see
    `app.persistence.job_run.run_job` and `worker.scheduler
    .default_produce_records_factory`, e.g. `produce_records=lambda period,
    run_id: run_orchestrator(period=period, run_id=run_id, ...).records`).

    AC4 (specs/002-azure-live-cost-source/tasks.md; plan.md C3, I1-I4):
    `azure_provider` (an `app.compute.azure_infra_cost.
    AzureBucketReportProvider`), when supplied, is threaded through to
    `build_default_cells` so the `infra_storage`/`infra_shared`/
    `data_pipeline` producers source their pool numerator from Azure instead
    of the manual path (see those producers' own docstrings for the R7
    isolation contract). `azure_detail_sink`, if supplied, is the SAME dict
    a caller can inspect afterward to see AC1's per-resource `AzureLineDetail`
    list under key `"azure_lines"` (populated on a successful report); if
    omitted, an internal dict is used instead (mirroring `llm_result_sink`'s
    own always-internal-unless-inspectable-via-return-value pattern, except
    `azure_detail_sink` is itself the parameter this function exposes so a
    caller/test can observe it directly, per this ticket's own acceptance
    criteria). When a real `conn` is supplied and the sink was populated,
    this function persists that detail via `app.persistence.azure_cost_line.
    replace_period_lines` (AC2), isolated exactly like `_persist_llm_
    unattributed_and_note`'s own contract below -- see `_persist_azure_
    detail`'s docstring for the full mechanism, including its verified
    (not assumed) interaction with the LLM persistence step just above it.

    T8: `in_scope_org_ids` is optional. When omitted, it is resolved live
    from `sonic_db` via `app.compute.org_scope.resolve_in_scope_org_ids` --
    the real AC1 producer (`sonic.organisation WHERE active` minus the two
    R5-excluded orgs, matched by DOMAIN per ADR-0027, not a hardcoded
    numeric org_id). Raises `ValueError` up front if both are omitted,
    rather than silently proceeding with an empty/undefined org set.

    C6 AC6: when a real `conn` is supplied, this function also persists C2's
    `unattributed_llm` row and RK6's data-quality note (captured from the
    llm cell's real `LLMComputeResult`, not recomputed) via
    `_persist_llm_unattributed_and_note` -- previously `result.unattributed`/
    `result.data_quality_note` were silently dropped after `_llm_cell_producer`
    flattened them away into bare `CostFactRecord`s. A failure in that
    specific persistence step is caught here and recorded into
    `cell_errors["llm_unattributed_persistence"]`, exactly like any other
    per-cell failure -- it does NOT flip the already-correct llm cost_fact
    records (returned separately, already run through `run_cells`'s own
    isolation) to Blocked, and does not raise out of this function.
    """
    persistence_cell_errors: Dict[str, str] = {}
    if in_scope_org_ids is None:
        if sonic_db is None:
            raise ValueError(
                "run_orchestrator: supply in_scope_org_ids explicitly, or supply "
                "sonic_db so the in-scope org list can be resolved live (T8: "
                "app.compute.org_scope.resolve_in_scope_org_ids)."
            )
        from app.compute.org_scope import resolve_in_scope_orgs

        in_scope_orgs = resolve_in_scope_orgs(sonic_db)
        in_scope_org_ids = sorted({str(o["org_id"]) for o in in_scope_orgs}, key=int)

        # Org-name gap closure: persist each in-scope org's `name` (now
        # selected by SonicDB.get_all_orgs(), previously never cached
        # anywhere in the app's own datastore) as a side effect of THIS SAME
        # get_all_orgs() read -- a natural side effect of the regular sync
        # every real production run already performs, not a new standalone
        # job. Isolated exactly like `_persist_llm_unattributed_and_note`
        # etc. below (caught, conn.rollback(), recorded into
        # persistence_cell_errors, never raised out of this function, never
        # affecting in_scope_org_ids or any already-produced CostFactRecord).
        if conn is not None:
            try:
                from app.persistence.org_name import upsert_org_names

                upsert_org_names(conn, in_scope_orgs)
            except Exception as exc:  # noqa: BLE001 -- isolated exactly like a producer failure
                persistence_cell_errors["org_name_sync"] = f"{type(exc).__name__}: {exc}"
                try:
                    conn.rollback()
                except Exception:  # noqa: BLE001 -- conn may already be closed/unusable; best-effort
                    pass

    active_categories = set(categories) if categories is not None else set(ALL_CATEGORIES)
    unknown = active_categories - set(ALL_CATEGORIES)
    if unknown:
        raise ValueError(f"run_orchestrator: unknown categories requested: {sorted(unknown)}")

    include_vendor_saas = "vendor_saas" in active_categories
    included_daily = active_categories & set(DAILY_CATEGORIES)
    # BC6 AC3: a "pure month-run" -- vendor_saas requested with NONE of the
    # four daily categories in this SAME run -- has no same-run non-vendor
    # output to derive HubSpot's denominator from, by construction (that is
    # the whole point of the dual-cadence split, ADR-0031). Fall back to the
    # CROSS-GRAIN read over the whole target month's already-persisted daily
    # rows instead.
    cross_grain_month_run = include_vendor_saas and not included_daily

    if azure_detail_sink is None:
        azure_detail_sink = {}

    llm_result_sink: Dict[str, object] = {}
    # Informational-org (65/780) wiring: these three sinks mirror
    # `llm_result_sink`/`azure_detail_sink`'s own mechanism -- each daily
    # producer that succeeds populates its sink with the SAME already-fetched
    # real-bill/measurement data it used for the customer-facing computation
    # above, so the informational-compute block below (right after `partial`
    # is produced) never re-fetches anything live for that data.
    storage_shared_informational_sink: Dict[str, object] = {}
    data_pipeline_informational_sink: Dict[str, object] = {}
    vendor_saas_informational_sink: Dict[str, object] = {}
    daily_cells = build_default_cells(
        in_scope_org_ids=in_scope_org_ids, period=period, run_id=run_id,
        anthropic_provider=anthropic_provider, openai_provider=openai_provider,
        langfuse_vendor_share=langfuse_vendor_share, session_org_resolver=session_org_resolver,
        conn=conn, sonic_db=sonic_db, fathom_source=fathom_source, notion_source=notion_source,
        pool_ruling=pool_ruling, llm_result_sink=llm_result_sink,
        azure_provider=azure_provider, azure_detail_sink=azure_detail_sink,
        categories=included_daily,
        storage_shared_informational_sink=storage_shared_informational_sink,
        data_pipeline_informational_sink=data_pipeline_informational_sink,
    )
    partial = run_cells(daily_cells, in_scope_org_ids=in_scope_org_ids, period=period)

    llm_compute_result = llm_result_sink.get("llm_compute_result")

    # Informational-org (65/780) wiring (backend ticket following up on
    # `app.compute.internal_org_cost`'s own "SCOPE" section): llm,
    # infra_storage, infra_shared, and data_pipeline get their informational
    # figure computed on the SAME daily cadence as their customer-facing
    # figure, piggybacking on the SAME real-bill/vendor-report data that
    # cell's producer already fetched this run (never a second live call --
    # see each `*_result_sink` above and `app.compute.internal_org_cost`'s
    # own module docstring for exactly which upstream data each category
    # reuses). Each block below is isolated EXACTLY like
    # `_persist_llm_unattributed_and_note`/`_persist_azure_detail` (caught,
    # `conn.rollback()`, recorded into `cell_errors`, never raised out of
    # this function, never touching the already-produced customer-facing
    # `CostFactRecord`s for any category, never a new member of
    # `_assert_full_coverage`'s/`_assert_single_grain_period`'s in-scope org
    # set). When the customer-facing cell itself failed this run (recorded in
    # `partial.cell_errors`), the informational figure reflects the SAME
    # Blocked reason -- the same underlying real-bill/credential failure
    # applies to both, never a silently different state.
    informational_daily_records: List[object] = []

    if "llm" in included_daily:
        if "llm" in partial.cell_errors:
            llm_informational_records = _informational_blocked_records(
                "llm", ("openai", "anthropic"), period, partial.cell_errors["llm"],
            )
        elif llm_compute_result is not None:
            from app.compute.internal_org_cost import llm_informational_records_from_result

            llm_informational_records = llm_informational_records_from_result(llm_compute_result)
        else:
            llm_informational_records = []
        informational_daily_records += llm_informational_records
        try:
            _persist_informational_records(conn, run_id, llm_informational_records)
        except Exception as exc:  # noqa: BLE001 -- isolated exactly like every other side-write
            persistence_cell_errors["informational_llm_persistence"] = f"{type(exc).__name__}: {exc}"
            try:
                conn.rollback()
            except Exception:  # noqa: BLE001 -- conn may already be closed/unusable; best-effort
                pass

    if {"infra_storage", "infra_shared"} <= included_daily:
        storage_shared_error = (
            partial.cell_errors.get("infra_storage") or partial.cell_errors.get("infra_shared")
        )
        if storage_shared_error:
            storage_shared_informational_records = (
                _informational_blocked_records("infra_storage", (None,), period, storage_shared_error)
                + _informational_blocked_records("infra_shared", (None,), period, storage_shared_error)
            )
        elif conn is not None and sonic_db is not None and storage_shared_informational_sink:
            from app.compute.internal_org_cost import compute_storage_shared_infra_informational_records

            storage_shared_informational_records = compute_storage_shared_infra_informational_records(
                conn, sonic_db, period,
                customer_metric_by_org=storage_shared_informational_sink.get("metric_by_org") or {},
                storage_bill_state=storage_shared_informational_sink["storage_bill_state"],
                shared_bill_state=storage_shared_informational_sink["shared_bill_state"],
                run_id=run_id,
            )
        else:
            storage_shared_informational_records = []
        informational_daily_records += storage_shared_informational_records
        try:
            _persist_informational_records(conn, run_id, storage_shared_informational_records)
        except Exception as exc:  # noqa: BLE001 -- isolated exactly like every other side-write
            persistence_cell_errors["informational_storage_shared_infra_persistence"] = (
                f"{type(exc).__name__}: {exc}"
            )
            try:
                conn.rollback()
            except Exception:  # noqa: BLE001 -- conn may already be closed/unusable; best-effort
                pass

    if "data_pipeline" in included_daily:
        data_pipeline_error = partial.cell_errors.get("data_pipeline")
        if data_pipeline_error:
            data_pipeline_informational_records = _informational_blocked_records(
                "data_pipeline", (None,), period, data_pipeline_error,
            )
        elif conn is not None and sonic_db is not None and data_pipeline_informational_sink:
            from app.compute.internal_org_cost import compute_data_pipeline_informational_records

            data_pipeline_informational_records = compute_data_pipeline_informational_records(
                conn, sonic_db, period, period.strftime("%Y-%m"),
                customer_measured=data_pipeline_informational_sink.get("measured") or {},
                bill_state=data_pipeline_informational_sink["bill_state"],
                run_id=run_id,
            )
        else:
            data_pipeline_informational_records = []
        informational_daily_records += data_pipeline_informational_records
        try:
            _persist_informational_records(conn, run_id, data_pipeline_informational_records)
        except Exception as exc:  # noqa: BLE001 -- isolated exactly like every other side-write
            persistence_cell_errors["informational_data_pipeline_persistence"] = f"{type(exc).__name__}: {exc}"
            try:
                conn.rollback()
            except Exception:  # noqa: BLE001 -- conn may already be closed/unusable; best-effort
                pass

    if not include_vendor_saas:
        allocated: Dict[str, Optional[Decimal]] = {str(oid): None for oid in in_scope_org_ids}
    elif cross_grain_month_run:
        allocated = (
            compute_allocated_so_far_excl_vendor_for_month(conn, period, in_scope_org_ids, today=today)
            if conn is not None
            else {str(oid): None for oid in in_scope_org_ids}
        )
    else:
        allocated = compute_allocated_so_far_excl_vendor(partial.records, in_scope_org_ids)

    vendor_cells = build_default_cells(
        in_scope_org_ids=in_scope_org_ids, period=period, run_id=run_id,
        anthropic_provider=anthropic_provider, openai_provider=openai_provider,
        langfuse_vendor_share=langfuse_vendor_share, session_org_resolver=session_org_resolver,
        conn=conn, sonic_db=sonic_db, fathom_source=fathom_source, notion_source=notion_source,
        org_allocated_so_far_excl_vendor=allocated, pool_ruling=pool_ruling,
        categories=({"vendor_saas"} if include_vendor_saas else set()),
        vendor_saas_informational_sink=vendor_saas_informational_sink,
    )
    vendor_result = run_cells(vendor_cells, in_scope_org_ids=in_scope_org_ids, period=period)

    # Informational-org (65/780) wiring: vendor_saas gets its informational
    # figure on the MONTHLY sweep, same cadence as its customer-facing
    # figure -- mirrors the daily block above, isolated identically.
    if include_vendor_saas:
        if cross_grain_month_run:
            informational_allocated_so_far = (
                compute_informational_allocated_so_far_for_month(conn, period, today=today)
                if conn is not None
                else {oid: None for oid in _informational_org_ids()}
            )
        else:
            informational_allocated_so_far = _compute_informational_allocated_so_far(
                informational_daily_records
            )

        vendor_saas_error = vendor_result.cell_errors.get("vendor_saas")
        if vendor_saas_error:
            vendor_saas_informational_records = _informational_blocked_records(
                "vendor_saas", ("fathom", "notion", "hubspot"), period, vendor_saas_error,
            )
        elif conn is not None and sonic_db is not None and vendor_saas_informational_sink:
            from app.compute.internal_org_cost import compute_vendor_saas_informational_records

            customer_hubspot_allocated_total = sum(
                (v for v in allocated.values() if v is not None), Decimal("0")
            )
            vendor_saas_informational_records = compute_vendor_saas_informational_records(
                sonic_db, fathom_source, notion_source, period, period.strftime("%Y-%m"),
                customer_fathom_words=vendor_saas_informational_sink.get("fathom_words") or {},
                customer_notion_words=vendor_saas_informational_sink.get("notion_words") or {},
                fathom_bill_state=vendor_saas_informational_sink["fathom_bill_state"],
                notion_bill_state=vendor_saas_informational_sink["notion_bill_state"],
                hubspot_bill_state=vendor_saas_informational_sink["hubspot_bill_state"],
                informational_allocated_so_far=informational_allocated_so_far,
                customer_hubspot_allocated_total=customer_hubspot_allocated_total,
                run_id=run_id,
            )
        else:
            vendor_saas_informational_records = []
        try:
            _persist_informational_records(conn, run_id, vendor_saas_informational_records)
        except Exception as exc:  # noqa: BLE001 -- isolated exactly like every other side-write
            persistence_cell_errors["informational_vendor_saas_persistence"] = f"{type(exc).__name__}: {exc}"
            try:
                conn.rollback()
            except Exception:  # noqa: BLE001 -- conn may already be closed/unusable; best-effort
                pass

    all_records = partial.records + vendor_result.records
    _assert_single_grain_period(all_records, period)

    llm_unattributed = getattr(llm_compute_result, "unattributed", None)
    llm_data_quality_note = getattr(llm_compute_result, "data_quality_note", None)
    if llm_compute_result is not None and conn is not None:
        try:
            _persist_llm_unattributed_and_note(conn, run_id, llm_compute_result)
        except Exception as exc:  # noqa: BLE001 -- isolated exactly like a producer failure
            persistence_cell_errors["llm_unattributed_persistence"] = f"{type(exc).__name__}: {exc}"
            try:
                conn.rollback()
            except Exception:  # noqa: BLE001 -- conn may already be closed/unusable; best-effort
                pass

    # BC6 AC4: persist BC4's per-(vendor, model) breakdown the same way the
    # LLM side effect just above is persisted -- isolated identically
    # (caught, conn.rollback(), recorded into cell_errors, never raised out
    # of this function, never touching the already-produced CostFactRecords
    # for any category). See `_persist_llm_model_lines`'s own docstring.
    if llm_compute_result is not None and conn is not None:
        try:
            _persist_llm_model_lines(conn, run_id, period, llm_compute_result.model_lines_by_vendor)
        except Exception as exc:  # noqa: BLE001 -- isolated exactly like a producer failure
            persistence_cell_errors["llm_model_cost_line_persistence"] = f"{type(exc).__name__}: {exc}"
            try:
                conn.rollback()
            except Exception:  # noqa: BLE001 -- conn may already be closed/unusable; best-effort
                pass

    # AC4 (specs/002-azure-live-cost-source/tasks.md) criterion 3: persist
    # AC1's per-resource Azure detail the same way the LLM side effects just
    # above are persisted -- isolated identically (caught, conn.rollback(),
    # recorded into cell_errors, never raised out of this function, never
    # touching the already-produced CostFactRecords for any category). See
    # `_persist_azure_detail`'s own docstring for how this interacts with
    # (and does NOT undo) the LLM persistence step just above -- verified,
    # not assumed.
    azure_lines = azure_detail_sink.get("azure_lines")
    if azure_lines is not None and conn is not None:
        try:
            _persist_azure_detail(conn, run_id, period, azure_lines)
        except Exception as exc:  # noqa: BLE001 -- isolated exactly like a producer failure
            persistence_cell_errors["azure_detail_persistence"] = f"{type(exc).__name__}: {exc}"
            try:
                conn.rollback()
            except Exception:  # noqa: BLE001 -- conn may already be closed/unusable; best-effort
                pass

    return OrchestratorResult(
        records=all_records,
        cell_errors={**partial.cell_errors, **vendor_result.cell_errors, **persistence_cell_errors},
        llm_unattributed=llm_unattributed,
        llm_data_quality_note=llm_data_quality_note,
    )
