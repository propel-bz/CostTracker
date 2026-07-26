"""AC1 -- the live Azure cost source, its line->bucket classifier, and a
per-run memoizing provider.

Traces: R2, R3, R4, R7, R8, R9, R12 (specs/002-azure-live-cost-source/spec.md);
plan.md Component C1, D2, D3, D4; ADR-0030
(specs/001-sonic-cost-dashboard/adr/0030-azure-live-source-carveout-and-pool-
degraded-numerator-extension.md). Carries decision gates DG-AZ-MAP,
DG-AZ-AIRBYTE, DG-AZ-R3 (specs/002-azure-live-cost-source/tasks.md) -- all
ratified by the sponsor 2026-07-20; the defaults below are the ratified
defaults, implemented as-is, not re-derived.

Placement rationale (plan.md C1): this is a category producer's INPUT SOURCE,
tightly coupled to the compute layer -- `app/compute/` is where category
producers live (`vendor_saas.py` similarly contains both its source-join and
its compute). It is deliberately NOT forced into `sonic_source_adapters.py`'s
per-org proxy base: this is a new shape (a per-resource, multi-bucket
aggregate), not a per-org value.

It calls `poc_azure_cost_usage.build_live_report` AS-IS -- no reimplementation
of that script's pricing/discovery/four-state-honesty logic (plan.md Explicit
Non-Approach: "Rejected: reimplementing/modifying poc_azure_cost_usage.py's
pricing, discovery, or honesty logic"). Its entire job is: call
`build_live_report` once per run, then map -> exclude -> aggregate the
resulting `UsageCostLine` list into three bucket subtotals (`BucketBillState`)
plus a per-resource detail list (`AzureLineDetail`), mirroring the POC's own
`UsageCostReport.known_total` semantics (R4).

THE DefaultAzureCredential EMPTY-STRING LANDMINE -- read before touching
`AzureInfraCostSource.build()`
--------------------------------------------------------------------------
`poc_azure_cost_usage.py`'s own `main()` (~line 2890) works around a real,
live-confirmed (2026-07-20) `azure-identity` bug: `DefaultAzureCredential()`
raises `ValueError("client_id should be the id of a Microsoft Entra
application")` as soon as `AZURE_CLIENT_ID` is *present* in the environment at
all, even as an empty string -- which is exactly what AF1's optional getters
(`get_azure_tenant_id` / `get_azure_client_id` / `get_azure_client_secret`)
return when the service-principal trio is unset (the documented "leave blank
to rely on `az login`" case), and exactly what a `.env` file's
`AZURE_CLIENT_ID=` line produces via `load_dotenv()`'s `setdefault()`
semantics.

Read directly (not assumed): `build_live_report` itself does **not** contain
this workaround. It goes straight to `AzureAuth()` -> `AzureAuth._cred()` ->
`DefaultAzureCredential()` with no environment handling of its own -- the
`os.environ.pop()` fix lives *only* inside the POC's `main()` CLI entrypoint
(lines ~2900-2903), which this module never calls. Since this module is a
second, non-CLI caller of `build_live_report`, it must replicate the same
*effective* behavior itself: `AzureInfraCostSource.build()` pops
`AZURE_TENANT_ID` / `AZURE_CLIENT_ID` / `AZURE_CLIENT_SECRET` from
`os.environ` whenever they're blank, immediately before calling
`build_live_report` -- mirroring `main()`'s fix verbatim, scoped the same way
(only these three vars, only when blank).

R12 import-safety note (stated, not assumed -- see the module-level grep
evidence in the AC1 completion report; also exercised by
tests/test_azure_infra_cost.py's own import-audit tests): this module never
imports the Sonic prod connection module, its connection-opening function,
the Sonic database-URL env-var name, or the raw Postgres driver package --
see tests/test_azure_infra_cost.py::TestAC7ImportSafetyAudit for the exact
forbidden-name list this claim is checked against. It reuses
`sonic_source_adapters.MissingCredentialError` for the R7 contract; that
import is safe because, in `sonic_source_adapters.py`, the import of the
Sonic connection opener is a function-local import inside `SonicDB.__init__`
(verified by reading that file), not a module-level import -- so importing
`MissingCredentialError` from that module does not transitively load the
Sonic connection helper.

BC3 UPDATE (spec 003, specs/003-daily-granularity-and-llm-vendor-split/) --
day-grain extension, DG-AZ-DAYGRAIN Option 5a
--------------------------------------------------------------------------
Traces: R1, R2, R4 (spec 003); plan.md C5, F-2, RK-D1; ADR-0031 SS1/SS2/SS7,
ADR-0033 SS4. Adds `AzureDailyBucketReportProvider`, a per-DAY sibling of
`AzureBucketReportProvider` below, for the three Azure-fed daily categories
(`infra_storage`/`infra_shared`/`data_pipeline`). It is a pure ADDITION: the
month-grain `AzureBucketReportProvider` class is untouched, byte-for-byte,
and any existing month-grain caller keeps working exactly as before (checked
before this change -- the sole production construction site is
`worker/scheduler.py::produce_records_factory`'s `_produce` closure, which
constructs `AzureBucketReportProvider` directly for the existing monthly
`run_sweep`/`run_orchestrator` path; `app/compute/orchestrator.py` itself
only ever consumes an injected `azure_provider=` parameter, never constructs
one. Neither file needed to change for this ticket -- wiring
`AzureDailyBucketReportProvider` into a day-grain sweep is BC6/BC7's job,
not BC3's).

Option 5a (the ratified default per plan.md C5; DG-AZ-DAYGRAIN's ratification
of *this being trusted* is separate from and does not block *building* it,
per tasks.md BC3): call the same `poc_azure_cost_usage.build_live_report`,
narrowing its window to a single day instead of a whole month. That requires
`build_live_report` to accept a `YYYY-MM-DD` period string alongside its
existing `YYYY-MM` one -- a narrow, additive, period-MATH-ONLY edit to
`poc_azure_cost_usage.py` (`day_bounds`/`period_bounds`, new functions;
`month_bounds`/`PERIOD_RE`/every fetch_*/calc_*/pricing/discovery/honesty
function are all byte-for-byte unchanged), made under the same narrow
POC-edit permission spec 002's Dependencies item 9 already established and
AC5's execution-strategy change already exercised (both scoped strictly to
"how the window/loop is expressed", never to pricing/discovery/honesty
logic). `classify_and_aggregate` itself needed NO change at all: it already
operates on whatever `UsageCostReport.lines` came back, regardless of what
window produced them, so the four-state honesty model (computed/approximate/
assumed/unavailable) and the `pool_degraded` numerator extension (ADR-0030)
apply unchanged at day grain (R4/ADR-0030) -- this is a genuine consequence
of AC1's original design (a per-resource, multi-state aggregator), not
something newly re-verified line-by-line for this ticket.

A live single-day verification run against the real Azure subscription this
session (Option 5a, whole-subscription, no RG filter) confirmed this in
practice: 42.2s wall-clock, 168 resource lines, method mix `{computed: 56,
approximate: 65, assumed: 22, unavailable: 25}` -- the same method-mix shape
prior month-grain live runs produced (see AC5's own tasks.md entry, "168
lines" recorded there too), and the day total was ~7.5% off a whole-month-
total/days-in-month baseline -- normal day-to-day variance, not a collapse
to zero or a blowup, and consistent with per-day proration of monthly retail
rates working correctly at day grain (DG-AZ-DAYGRAIN's required check; see
tests/test_azure_infra_cost.py::TestBC3DailyBucketReportProvider and
tests/test_poc_azure_cost_usage_period_bounds.py for the reproducible,
mocked/fixture form of the same shape this ticket's automated suite checks).
Also confirmed: narrowing the query window does NOT make the scan faster --
a day-scan and a month-scan take essentially the same wall-clock time
(~40-50s either way, RK-D1), because cost is dominated by per-resource ARM/
Monitor/Retail-Price discovery fan-out, not by window length -- so
`AZURE_BUILD_TIMEOUT_SECONDS` (120s, unchanged) already comfortably bounds a
single day-window call exactly as it bounds a month-window one; no new
timeout tuning was needed for day grain.
"""

from __future__ import annotations

import os
import threading
import time
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Callable, Dict, List, Optional, Tuple

import requests

import poc_azure_cost_usage as _poc
from poc_azure_cost_usage import (
    RT_AKS,
    RT_COGNITIVE_ACCOUNT,
    RT_CONTAINERAPP,
    RT_LOG_ANALYTICS_WORKSPACE,
    RT_POSTGRES_FLEXIBLE,
    RT_REDIS,
    RT_REDIS_ENTERPRISE,
    RT_SERVERFARM,
    RT_SITE,
    RT_STATIC_SITE,
    RT_STORAGE_ACCOUNT,
    RT_VM,
    RT_VMSS,
    RT_VMSS_VM,
    UsageCostLine,
    UsageCostReport,
)
from sonic_source_adapters import MissingCredentialError  # reuse the adapter contract, R7
from worker.config import MissingAzureCredentialError  # AF1's required-getter raise; NOT Sonic-flavored

# The POC hardcodes this resource type as a bare string literal at its one call
# site (`fetch_databricks_dbu_usage`) rather than exporting a named `RT_*`
# constant the way every other category does -- so this module defines its own
# local constant instead of importing one that doesn't exist.
RT_DATABRICKS = "Microsoft.Databricks/workspaces"

BUCKETS: Tuple[str, str, str] = ("infra_storage", "infra_shared", "data_pipeline")

# Optional service-principal trio (AF1's get_azure_tenant_id/client_id/
# client_secret) -- see module docstring's "empty-string landmine" section.
_SERVICE_PRINCIPAL_ENV_VARS: Tuple[str, str, str] = (
    "AZURE_TENANT_ID",
    "AZURE_CLIENT_ID",
    "AZURE_CLIENT_SECRET",
)


class UnmappedAzureLineError(Exception):
    """A priced (non-`unavailable`) line whose `resource_type` is neither
    mapped to a bucket nor R3-excluded. Never silently dropped (RK-AZ-1) --
    raised so the three buckets Block loudly rather than a total silently
    shrinking."""


class AzureReportError(Exception):
    """`build_live_report` itself failed (auth/API/HTTP/network), or the whole
    report came back with zero resource lines for a subscription expected to
    run hundreds (D4's discovery-anomaly reconciliation). Distinct from
    `MissingCredentialError`: this is a real source error, not an absent
    credential."""


@dataclass(frozen=True)
class AzureLineDetail:
    """One priced (or R3-excluded) Azure resource line, for R6 per-resource
    audit persistence (AC2's job, not this module's)."""

    bucket: Optional[str]  # bucket name, or None for an R3-excluded (OpenAI/Agents) line
    resource_name: str
    resource_group: str
    resource_type: str
    category: str
    method: str  # "computed" | "approximate" | "assumed" | "unavailable"
    amount_usd: Optional[Decimal]  # None iff method == "unavailable" (mirrors the POC's None)
    note: str


@dataclass(frozen=True)
class BucketBillState:
    """The pool numerator handed to the compute modules (AC3) in place of the
    manual 2-tuple. Every state this module itself produces has
    `outcome == "computed"` (an `outcome == "blocked"` bucket is never
    *returned* here -- a genuine failure is *raised* as `MissingCredentialError`
    / `AzureReportError` instead, per AC6, so a caller can tell "the numerator
    computed, possibly degraded" apart from "the numerator could not be
    obtained at all" without inspecting a string)."""

    outcome: str  # "computed" | "blocked"
    amount_usd: Optional[Decimal]  # sum of non-unavailable lines; None iff blocked
    numerator_degraded: bool  # True iff >=1 unavailable line was excluded (R5)
    excluded_line_count: int
    note: Optional[str]  # blocked reason, or the degraded caveat text

    def __post_init__(self) -> None:
        """Invariant enforcement, mirroring `CostFactRow`/`DataPipelineCostFact`'s
        own `__post_init__` CHECK-style validation (app/compute/vendor_saas.py,
        app/compute/data_pipeline.py) so a malformed `BucketBillState` fails
        loudly at construction with a clear `ValueError`, never deep inside
        `_compute_pool` with an opaque `TypeError` (qa-engineer finding against
        AC3's consumption of this dataclass -- `Decimal(None)` previously
        surfaced as `TypeError: conversion from NoneType to Decimal is not
        supported`, far from the actual defect).

        Unlike `CostFactRow`/`DataPipelineCostFact`, this is deliberately NOT a
        fully symmetric `is_blocked == bool(note)` check: `note` does double
        duty here (the blocked reason, OR a computed-but-degraded bucket's
        caveat text, per ADR-0030) -- a `note` is required when blocked, but a
        `note` is NOT forbidden when computed (a degraded-but-computed bucket
        legitimately carries one; see `_degraded_note`)."""
        if self.outcome not in ("computed", "blocked"):
            raise ValueError(f"unknown BucketBillState outcome: {self.outcome!r}")
        is_blocked = self.outcome == "blocked"
        # Mirrors cost_fact_blocked_amount_null CHECK's shape (0003_cost_fact.sql:
        # `(state = 'blocked') = (amount_usd IS NULL)`): a blocked bucket carries
        # no amount; a computed bucket always carries one (even Computed-$0.00, D3).
        if is_blocked != (self.amount_usd is None):
            raise ValueError(
                "BucketBillState invariant violated (blocked <=> amount_usd is None): "
                f"outcome={self.outcome!r} amount_usd={self.amount_usd!r}"
            )
        # Mirrors cost_fact_blocked_reason_null CHECK's blocked-side requirement only
        # (see docstring above for why this is one-directional, not symmetric).
        if is_blocked and not self.note:
            raise ValueError(
                "BucketBillState invariant violated: outcome='blocked' requires a "
                f"non-empty note (reason), got note={self.note!r}"
            )
        # R4/R5 internal consistency (not literally a cost_fact CHECK, but the same
        # fail-loud spirit): numerator_degraded must agree with excluded_line_count,
        # so a hand-built double can't silently claim "degraded" with zero excluded
        # lines (or vice versa).
        if self.numerator_degraded != (self.excluded_line_count > 0):
            raise ValueError(
                "BucketBillState invariant violated: numerator_degraded must equal "
                f"(excluded_line_count > 0); got numerator_degraded={self.numerator_degraded!r} "
                f"excluded_line_count={self.excluded_line_count!r}"
            )

    @classmethod
    def from_manual(cls, manual_bill_state: Tuple[str, object]) -> "BucketBillState":
        """AC3 (`app.compute.storage_shared_infra` / `app.compute.data_pipeline`) adapter:
        bridges the pre-existing manual-total 2-tuple shape (`_bill_state_for`'s /
        `manual_totals.resolve_category_total`'s `("computed", Decimal)` /
        `("blocked", reason: str)` return value) into this dataclass, so the pool-compute
        engine (`_compute_pool` / `compute_data_pipeline_cost_facts`) can consume the manual
        path and the injected Azure path through one shape (plan.md C4: "`_compute_pool` reads
        `bill_state` as a `BucketBillState` (a `BucketBillState.from_manual(2tuple)` adapter
        keeps the manual/test path working with `numerator_degraded=False`)").

        Always `numerator_degraded=False` and `excluded_line_count=0`: the manual monthly-total
        path has no per-resource-line honesty concept to degrade -- R5/ADR-0030's numerator
        extension is an Azure-sourced-numerator-only concept. `outcome` is validated strictly
        (never silently coerced) so a malformed manual outcome still surfaces as a `ValueError`,
        matching the pre-existing validation the two callers performed on the raw tuple."""
        outcome, value = manual_bill_state
        if outcome not in ("computed", "blocked"):
            raise ValueError(f"unexpected manual bill_state outcome: {outcome!r}")
        if outcome == "blocked":
            return cls(
                outcome="blocked", amount_usd=None, numerator_degraded=False,
                excluded_line_count=0, note=str(value),
            )
        return cls(
            outcome="computed", amount_usd=Decimal(value), numerator_degraded=False,
            excluded_line_count=0, note=None,
        )


def _scrub_blank_service_principal_env_vars() -> None:
    """Replicates `poc_azure_cost_usage.py::main()`'s own `os.environ.pop()`
    workaround (see module docstring) so a blank service-principal trio
    (AF1's documented "leave blank to use `az login`" case) doesn't trip
    `DefaultAzureCredential`'s empty-string-`AZURE_CLIENT_ID` `ValueError`.
    A var already genuinely unset is a no-op `pop(..., None)`; a var holding a
    real (non-blank) value is left untouched."""
    for var in _SERVICE_PRINCIPAL_ENV_VARS:
        if not os.environ.get(var):
            os.environ.pop(var, None)


def classify_line(resource_type: str, category: str, resource_group: str) -> Optional[str]:
    """Return one of `BUCKETS`, or `None` if the line is R3-excluded (Azure
    OpenAI / AI Foundry Agents-API). Raise `UnmappedAzureLineError` for a
    priced line of an unrecognized `resource_type` (RK-AZ-1: never a silent
    drop).

    Order (corrected post-AC1-review; see "R3-vs-Airbyte ordering" note
    below -- this is a deliberate DEVIATION from plan.md C1's literally
    stated step order, not the plan's original text):
      1. R3 exclusion (`Microsoft.CognitiveServices/accounts` -> `None`).
         Checked FIRST, ahead of the Airbyte resource-group override.
      2. Airbyte resource-group-name override (DG-AZ-AIRBYTE, ratified): RG
         `airbyte` or `MC_airbyte*` -> `data_pipeline`, regardless of
         resource_type, for anything R3 didn't already exclude.
      3. Resource-type rules (DG-AZ-MAP, ratified), PostgreSQL split by a
         category substring.
      4. Anything else -> `UnmappedAzureLineError`.

    R3-vs-Airbyte ordering (qa-engineer finding, applied here): plan.md C1's
    literal algorithm text checked the Airbyte RG override *before* the R3
    exclusion, which meant `classify_line(RT_COGNITIVE_ACCOUNT, ..., "airbyte")`
    would have returned `"data_pipeline"` instead of `None` -- the opposite of
    DG-AZ-R3's ratified intent (sponsor-confirmed FULL exclusion of Azure
    OpenAI/Agents-API spend from every bucket, specifically to avoid
    double-counting against the Langfuse-sourced `llm` category; DG-AZ-R3
    calls this "the largest scope risk in this feature"). No resource is
    currently known to be both `Microsoft.CognitiveServices/accounts` and
    inside RG `airbyte`/`MC_airbyte*` (this is a defensive/future-proofing
    fix, not a change to any presently-observed classification), but the
    literal order was a live correctness bug against R3's own stated "excluded
    from ALL buckets" invariant. R3 now wins unconditionally, regardless of
    resource group; the Airbyte/n8n resource-group override logic is
    otherwise unchanged for everything R3 doesn't claim first.
    """
    if resource_type == RT_COGNITIVE_ACCOUNT:
        return None  # R3 exclude -- never summed into any bucket (DG-AZ-R3, ratified); wins first

    rg = (resource_group or "").lower()
    if rg == "airbyte" or rg.startswith("mc_airbyte"):
        return "data_pipeline"

    if resource_type == RT_POSTGRES_FLEXIBLE:
        cat = category.lower()
        if "storage" in cat:
            return "infra_storage"
        if "compute" in cat:
            return "infra_shared"
        raise UnmappedAzureLineError(
            f"PostgreSQL Flexible Server line with category {category!r} matches neither "
            f"'storage' nor 'compute' (resource_group={resource_group!r}) -- the POC is "
            "documented to emit only those two suffixes for this type; refusing to silently "
            "drop an unrecognized third one."
        )

    if resource_type == RT_STORAGE_ACCOUNT:
        return "infra_storage"

    if resource_type in (
        RT_REDIS,
        RT_REDIS_ENTERPRISE,
        RT_SERVERFARM,
        RT_SITE,
        RT_CONTAINERAPP,
        RT_VM,
        RT_VMSS,
        RT_VMSS_VM,
        RT_AKS,
        RT_STATIC_SITE,  # F-A / DG-AZ-MAP: not in R2's table, ratified -> infra_shared
        RT_LOG_ANALYTICS_WORKSPACE,  # F-A / DG-AZ-MAP: not in R2's table, ratified -> infra_shared
    ):
        return "infra_shared"

    if resource_type == RT_DATABRICKS:
        return "data_pipeline"

    # NOTE: the R3 exclusion (Microsoft.CognitiveServices/accounts -> None) is
    # handled at the TOP of this function, ahead of the Airbyte RG override --
    # see the docstring's "R3-vs-Airbyte ordering" note. It is intentionally
    # not re-checked here.

    raise UnmappedAzureLineError(
        f"No bucket mapping for resource_type={resource_type!r} category={category!r} "
        f"resource_group={resource_group!r} -- an unrecognized priced line is never silently "
        "dropped (RK-AZ-1); this Azure category needs a classify_line rule before it can be "
        "priced into any bucket."
    )


def _amount_to_decimal(amount: float) -> Decimal:
    """POC amounts are floats; the persisted/aggregated shape is Decimal
    (matching AF2's `NUMERIC(14, 4)` and `CostFactRecord`'s own Decimal
    convention). Round through `str()` first so a summed total doesn't carry
    binary-float noise (e.g. `12.340000000000002`)."""
    return Decimal(str(round(amount, 4)))


def _degraded_note(excluded_line_count: int) -> str:
    plural = "line" if excluded_line_count == 1 else "lines"
    return (
        f"{excluded_line_count} unavailable Azure resource {plural} excluded from this total -- "
        "the shown amount may understate real spend (R5; ADR-0030 s.3-4)."
    )


def classify_and_aggregate(
    report: UsageCostReport,
) -> Tuple[Dict[str, BucketBillState], List[AzureLineDetail]]:
    """The R2/R3/R4 aggregation algorithm (plan.md C1, steps 2-5), run once
    per `UsageCostReport`. Returns (bucket_states keyed by `BUCKETS`,
    per-resource detail list incl. R3-excluded lines with `bucket=None`).

    Raises `AzureReportError` if the *whole* report has zero lines -- D4's
    reconciliation: a subscription known to run hundreds of resources
    returning nothing is a discovery failure, not a genuine all-zero bill
    (distinct from a single bucket legitimately having zero lines while
    others don't, which stays Computed-$0 per ADR-0012/D4).
    """
    if not report.lines:
        raise AzureReportError(
            "build_live_report returned zero resource lines for a subscription expected to run "
            "hundreds of resources -- treated as a discovery failure (D4), not a genuine "
            "all-zero bill."
        )

    lines_by_bucket: Dict[str, List[UsageCostLine]] = {bucket: [] for bucket in BUCKETS}
    details: List[AzureLineDetail] = []

    for line in report.lines:
        bucket = classify_line(line.resource_type, line.category, line.resource_group)
        amount_dec = _amount_to_decimal(line.amount_usd) if line.amount_usd is not None else None
        details.append(
            AzureLineDetail(
                bucket=bucket,
                resource_name=line.resource_name,
                resource_group=line.resource_group,
                resource_type=line.resource_type,
                category=line.category,
                method=line.method,
                amount_usd=amount_dec,
                note=line.note,
            )
        )
        if bucket is not None:
            lines_by_bucket[bucket].append(line)

    bucket_states: Dict[str, BucketBillState] = {}
    for bucket in BUCKETS:
        bucket_lines = lines_by_bucket[bucket]
        known_lines = [l for l in bucket_lines if l.method != "unavailable"]
        excluded_line_count = sum(1 for l in bucket_lines if l.method == "unavailable")
        total = sum((_amount_to_decimal(l.amount_usd) for l in known_lines), Decimal("0"))
        numerator_degraded = excluded_line_count > 0
        bucket_states[bucket] = BucketBillState(
            outcome="computed",
            amount_usd=total,
            numerator_degraded=numerator_degraded,
            excluded_line_count=excluded_line_count,
            note=_degraded_note(excluded_line_count) if numerator_degraded else None,
        )

    return bucket_states, details


# AC4 QA regression fix (2026-07-20, specs/002-azure-live-cost-source
# /tasks.md): `poc_azure_cost_usage.build_live_report` issues real, live HTTP
# calls (ARM/Monitor/Retail Prices) with no timeout anywhere in that chain --
# confirmed live in this environment: a genuine network stall hangs
# indefinitely (25s+, no return, no exception; see
# tests/test_azure_infra_cost.py::TestAzureBuildTimeoutGuard for the bounded,
# fast reproduction of the same failure mode with a fake stand-in). R7's
# per-cell isolation (app.compute.orchestrator.run_cells) only works when a
# producer RAISES -- it has no mechanism to isolate a producer that simply
# never returns -- so an unbounded hang here can stall an entire scheduled
# 6h tick (worker/scheduler.py) or an on-demand refresh dispatch
# (app/web/refresh.py) indefinitely, tying up a background-executor slot and
# the single-flight recompute advisory lock -- a far bigger blast radius
# than "one category renders Blocked." Per this feature's own Explicit
# Non-Approach ("Rejected: reimplementing/modifying poc_azure_cost_usage
# .py's ... logic"), the bound is applied HERE, at this module's own call
# site -- never inside the POC -- so it protects BOTH real callers (which
# both reach this exact method via AzureBucketReportProvider.bill_state_for/
# resource_detail) without either caller needing its own guard.
#
# Sensible, not-yet-production-tuned starting point (RK-AZ-4: a full
# subscription scan is ~238 resources across many ARM/Monitor/Retail calls,
# so this must be generous enough for a genuinely slow-but-working scan, not
# just a few seconds) -- re-tune from real V3 soak timing data; no code
# change beyond this constant is required to do so. Deliberately a plain
# module constant, not a new worker.config env-var getter: this fix is
# scoped to this module alone, per the ticket that added it.
AZURE_BUILD_TIMEOUT_SECONDS = 120.0


# AUDIT_2026-07-26.md finding #9 fix: "Azure adapter has zero retry logic ...
# One transient error blocks the whole month's Azure numbers." Same placement
# rule as `AZURE_BUILD_TIMEOUT_SECONDS` immediately above -- per this feature's
# Explicit Non-Approach ("Rejected: reimplementing/modifying poc_azure_cost_
# usage.py's ... logic"), the retry lives HERE, at this wrapper's own call
# site, never inside the POC. It wraps the ENTIRE `build_live_report()` call
# (all of its internal ARM/Monitor/Retail-Prices HTTP calls, ~238 resources'
# worth of fan-out per the timeout-guard comment above) -- there is no way to
# retry just the one failed HTTP call without reaching into the POC, which
# this feature explicitly rejects. A retry after a transient failure therefore
# re-runs the whole build from scratch; this coarseness is an accepted
# trade-off, not something papered over.
#
# Retries ONLY on genuinely transient failures (`requests.exceptions.
# ConnectionError`/`Timeout`, or `HTTPError` with status 429 or 5xx) -- see
# `_is_transient_azure_error` below. Anything else (a `ValueError`,
# `AzureAuthError`, a non-429 4xx `HTTPError`, `UnmappedAzureLineError`, ...)
# is a permanent/config/logic error and is re-raised immediately, unchanged
# from this method's pre-fix, no-retry behavior.
#
# 3 total attempts / short exponential backoff (2s, 4s -- i.e. base 2.0s,
# doubled each retry) is deliberately small: the whole retry sequence
# (attempts + sleeps) runs INSIDE the thread already bounded by
# `AZURE_BUILD_TIMEOUT_SECONDS` (120s) via `worker.join(timeout=...)` in
# `build()` below, and each attempt can itself take up to ~40-50s on a real
# subscription scan (RK-D1, see the day-grain verification note in this
# module's docstring) -- so this budget must leave room for at least one full
# attempt to actually complete, not just for the backoff sleeps. 2s+4s=6s of
# sleep, plus up to 3 attempts, stays comfortably inside a 120s budget for a
# genuine transient blip without risking starving the outer timeout on its
# own. Re-tune from real soak data exactly like `AZURE_BUILD_TIMEOUT_SECONDS`
# -- no code change beyond these constants is required to do so.
AZURE_BUILD_MAX_ATTEMPTS = 3
AZURE_BUILD_RETRY_BACKOFF_BASE_SECONDS = 2.0


def _is_transient_azure_error(exc: BaseException) -> bool:
    """True only for the transient failure modes this fix is scoped to (see
    `AZURE_BUILD_MAX_ATTEMPTS`'s comment above): a connection error, a
    timeout, or an HTTP error whose response status is 429 or 5xx. Anything
    else (including a 4xx `HTTPError` other than 429) is treated as
    permanent/non-retryable."""
    if isinstance(exc, (requests.exceptions.ConnectionError, requests.exceptions.Timeout)):
        return True
    if isinstance(exc, requests.exceptions.HTTPError):
        response = exc.response
        status_code = getattr(response, "status_code", None)
        if status_code is None:
            return False
        return status_code == 429 or 500 <= status_code < 600
    return False


class AzureInfraCostSource:
    """Thin, pure-live wrapper around `poc_azure_cost_usage.build_live_report`.
    Mirrors `sonic_source_adapters`'s adapters: construction requires a
    genuine, non-empty subscription id (R7) -- never silently proceeds with a
    guessed/placeholder one."""

    def __init__(self, subscription_id: str, resource_groups: Optional[List[str]] = None):
        if not subscription_id:
            raise MissingCredentialError(
                "AZURE_SUBSCRIPTION_ID not set -- refusing to construct an Azure cost source "
                "without a genuine subscription id (R7; mirrors sonic_source_adapters.py's "
                "pure-live adapter contract -- see FathomSource/NotionSource)."
            )
        self.subscription_id = subscription_id
        self.resource_groups = resource_groups  # None => whole subscription (R8)

    def build(self, period_ym: str) -> UsageCostReport:
        """Calls `poc_azure_cost_usage.build_live_report` AS-IS, bounded by
        `AZURE_BUILD_TIMEOUT_SECONDS` (see that constant's own comment,
        immediately above this class, for why the bound lives here). See the
        module docstring for why the service-principal env scrub happens
        here, immediately before that call.

        Runs the real call on a dedicated, single-use DAEMON worker thread
        and waits at most `AZURE_BUILD_TIMEOUT_SECONDS` for it (`Thread.join
        (timeout=...)`, not a `ThreadPoolExecutor`/`Future` -- see the
        DEVIATION note below for why). A timeout raises `AzureReportError`
        (the same "real source failure, never a silent drop" contract this
        module already uses for an unreachable/erroring Azure API) instead
        of blocking this call -- and therefore the whole orchestrator run --
        forever; `run_cells`'s existing per-cell isolation then converts
        that raise into a Blocked cell for exactly the three Azure-fed
        categories, same as any other `AzureReportError`. Any OTHER
        exception `build_live_report` itself raises (before a timeout) is
        re-raised completely unwrapped, identical to this method's
        pre-fix behavior -- this fix changes nothing about the non-timeout
        path.

        DEVIATION from this fix's original suggested approach (flagged, not
        silently swapped in): the fix was first implemented with
        `concurrent.futures.ThreadPoolExecutor().submit(...).result(timeout=
        ...)`, then verified end-to-end against this environment's real,
        live Azure credentials pointed at a genuinely stalled call. That
        verification found a SECOND real bug in the originally-suggested
        approach: `ThreadPoolExecutor` worker threads are not daemon threads,
        and `concurrent.futures.thread` registers an `atexit` hook that
        JOINS EVERY THREAD ANY `ThreadPoolExecutor` EVER SPAWNED before the
        interpreter is allowed to exit -- so although the CALL correctly
        raised `AzureReportError` after the timeout, the WORKER PROCESS
        itself then hung at shutdown waiting for the still-stuck network
        thread, indefinitely. A bounded call inside a process that can no
        longer exit cleanly is not the fix R7 needs. Switching to a plain
        `threading.Thread(daemon=True)` closes that gap: daemon threads are
        never joined at interpreter exit, so a still-stalled Azure call can
        no longer block process shutdown, while the CALLER-facing contract
        (bounded wait, `AzureReportError` on timeout) is identical either
        way. This bounds the CALLER's wait; it does NOT and cannot forcibly
        kill the underlying network call -- Python has no supported way to
        cancel a thread blocked on a C-level socket read, daemon or not, and
        that stuck thread may keep consuming a thread slot in the background
        until the stalled call itself eventually resolves or the process
        exits. That residual limitation is accepted: the property R7's
        isolation mechanism actually needs -- "a bounded, LOUD failure
        instead of an indefinite, silent hang, without also wedging the
        process" -- is what this delivers.

        AUDIT_2026-07-26.md finding #9 fix: the `_run` closure below also
        retries the ENTIRE `build_live_report(...)` call up to
        `AZURE_BUILD_MAX_ATTEMPTS` times, with a short exponential backoff
        (`AZURE_BUILD_RETRY_BACKOFF_BASE_SECONDS`), but ONLY when the raised
        exception is a genuinely transient one per `_is_transient_azure_error`
        (connection error, timeout, or HTTP 429/5xx) -- see that constant's
        own comment for why a retry re-runs the whole build, not just one
        HTTP call, and why the attempt/backoff budget is sized the way it is.
        A non-transient exception (or the final transient failure once
        attempts are exhausted) is re-raised completely unwrapped, exactly
        like this method's pre-retry, pre-fix behavior -- this fix changes
        nothing about that contract. The retry loop runs entirely inside this
        same daemon thread, so it remains subject to the SAME outer
        `AZURE_BUILD_TIMEOUT_SECONDS` bound via `worker.join(timeout=...)`
        below; if the outer timeout fires mid-retry, today's existing
        timeout-guard behavior (raise `AzureReportError`, leave the daemon
        thread to die on its own) applies unchanged -- there is no separate
        early-cancellation mechanism for a retry in progress.
        """
        _scrub_blank_service_principal_env_vars()
        outcome: Dict[str, object] = {}

        def _run() -> None:
            for attempt in range(1, AZURE_BUILD_MAX_ATTEMPTS + 1):
                try:
                    outcome["report"] = _poc.build_live_report(
                        self.subscription_id, period_ym, self.resource_groups
                    )
                    return
                except BaseException as exc:  # noqa: BLE001 -- forward whatever build_live_report raised, unwrapped
                    if not _is_transient_azure_error(exc) or attempt == AZURE_BUILD_MAX_ATTEMPTS:
                        outcome["error"] = exc
                        return
                    time.sleep(AZURE_BUILD_RETRY_BACKOFF_BASE_SECONDS * (2 ** (attempt - 1)))

        worker = threading.Thread(target=_run, name="azure-build-timeout-guard", daemon=True)
        worker.start()
        worker.join(timeout=AZURE_BUILD_TIMEOUT_SECONDS)

        if worker.is_alive():
            raise AzureReportError(
                f"Azure report build exceeded {AZURE_BUILD_TIMEOUT_SECONDS:.0f}s -- "
                "treating as unavailable rather than hanging indefinitely (R7-style: a "
                "real, isolated source failure via run_cells's existing per-cell "
                "mechanism, never a silent drop)."
            )
        if "error" in outcome:
            raise outcome["error"]  # type: ignore[misc] -- unwrapped, identical to the pre-fix path
        return outcome["report"]  # type: ignore[return-value]


class AzureBucketReportProvider:
    """Per-run, memoizing wrapper. Cheap to construct (no I/O). The single
    `build_live_report` call happens lazily on first `bill_state_for()` /
    `resource_detail()` and is cached (success OR failure) for the life of
    this instance -- callers (AC4) are expected to construct a fresh provider
    per orchestrator run, which is what makes "one Azure hit per run" hold.

    Failure contract (AC6): only `MissingCredentialError` and
    `AzureReportError` are the *expected* failure modes and are cached +
    re-raised as-is on every subsequent call for the same period (no re-hit).
    `UnmappedAzureLineError` (a classify_line mapping bug, not a report
    failure) is also cached + re-raised as its own distinct type rather than
    folded into `AzureReportError`, so it stays informative; any other,
    truly-unforeseen exception is normalized to `AzureReportError` so a
    caller never has to guard against an open-ended exception surface.
    """

    def __init__(
        self,
        *,
        subscription_id_getter: Callable[[], str],
        resource_groups_getter: Callable[[], Optional[List[str]]],
        report_builder: Optional[Callable[[str, str, Optional[List[str]]], UsageCostReport]] = None,
    ) -> None:
        self._subscription_id_getter = subscription_id_getter
        self._resource_groups_getter = resource_groups_getter
        self._report_builder = report_builder
        # period_ym -> (bucket_states, details) on success, or the cached exception instance.
        self._cache: Dict[str, object] = {}

    @staticmethod
    def _period_ym(period: date) -> str:
        return period.strftime("%Y-%m")

    def _ensure_built(
        self, period: date
    ) -> Tuple[Dict[str, BucketBillState], List[AzureLineDetail]]:
        period_ym = self._period_ym(period)
        if period_ym in self._cache:
            cached = self._cache[period_ym]
            if isinstance(cached, BaseException):
                raise cached
            return cached  # type: ignore[return-value]

        try:
            try:
                subscription_id = self._subscription_id_getter()
            except MissingAzureCredentialError as exc:
                # AF1's get_azure_subscription_id raises its own (worker.config-flavored)
                # error on absence; normalize to the sonic-flavored contract R7 specifies.
                raise MissingCredentialError(str(exc)) from exc

            resource_groups = self._resource_groups_getter()
            # Constructed unconditionally (even when report_builder is injected for a test
            # double) so the R7 credential gate always runs, exactly as it would in production.
            source = AzureInfraCostSource(subscription_id, resource_groups)
            if self._report_builder is not None:
                report = self._report_builder(subscription_id, period_ym, resource_groups)
            else:
                report = source.build(period_ym)
            result = classify_and_aggregate(report)
        except MissingCredentialError as exc:
            self._cache[period_ym] = exc
            raise
        except UnmappedAzureLineError as exc:
            self._cache[period_ym] = exc
            raise
        except AzureReportError as exc:
            self._cache[period_ym] = exc
            raise
        except Exception as exc:  # noqa: BLE001 -- deliberately broad, see class docstring
            wrapped = AzureReportError(f"Azure report build failed: {type(exc).__name__}: {exc}")
            self._cache[period_ym] = wrapped
            raise wrapped from exc

        self._cache[period_ym] = result
        return result

    def bill_state_for(self, period: date, bucket: str) -> BucketBillState:
        if bucket not in BUCKETS:
            raise ValueError(f"bucket must be one of {BUCKETS}, got {bucket!r}")
        bucket_states, _details = self._ensure_built(period)
        return bucket_states[bucket]

    def resource_detail(self, period: date) -> List[AzureLineDetail]:
        _bucket_states, details = self._ensure_built(period)
        return details


class AzureDailyBucketReportProvider(AzureBucketReportProvider):
    """BC3 (spec 003) -- the day-grain sibling of `AzureBucketReportProvider`.

    Identical construction, memoization, and failure-caching contract as the
    base class (see its docstring: one `build_live_report` hit per cache
    key, cached success OR failure, `bill_state_for`/`resource_detail`
    inherited unchanged). The ONLY behavioral difference is the cache/period
    key this class hands to `poc_azure_cost_usage.build_live_report`: a
    calendar DAY (`YYYY-MM-DD`, via `period_bounds`'s new day branch) instead
    of a calendar MONTH (`YYYY-MM`, via `month_bounds`) -- so a `date`
    passed to `bill_state_for`/`resource_detail` scopes the underlying scan
    to that single day's `[day, day+1)` window (DG-AZ-DAYGRAIN Option 5a),
    rather than collapsing every day in the same month onto one shared
    month-wide cache entry the way the base class deliberately does.

    Overriding `_period_ym` (a `@staticmethod` the base class's own
    `_ensure_built` resolves via `self._period_ym(...)`, so this override is
    picked up polymorphically with no other change needed) is the entire
    diff from the base class. The name `_period_ym` is inherited verbatim
    from the base class and predates day-grain support -- it now returns a
    day string here, not a year-month one; kept as-is rather than renamed to
    avoid touching the base class's (already-tested, month-grain-only)
    internals for this ticket's narrow scope.

    Every other property this class exposes is inherited, unmodified, from
    the base class: `classify_and_aggregate`'s four-state honesty
    (computed/approximate/assumed/unavailable) and the `pool_degraded`
    numerator extension (ADR-0030) apply exactly the same way, because that
    aggregation logic has no month-vs-day branch of its own -- it operates
    on whatever `UsageCostReport.lines` the (now day-scoped) `build_live_report`
    call returned (R4/ADR-0030, unchanged at day grain)."""

    @staticmethod
    def _period_ym(period: date) -> str:
        return period.strftime("%Y-%m-%d")
