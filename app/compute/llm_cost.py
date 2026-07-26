"""BC4 (part 2/2) -- LLM compute: rewritten from "Langfuse's own totalCost
sum is the dollar source" to "each vendor's real Admin Cost API total is the
dollar source, split across in-scope orgs by that org's Langfuse-measured
SHARE of that vendor's usage" (ADR-0032/ADR-0033 SS1/SS3).

Traces: R9-R14, R17, R18, R19 (specs/003-daily-granularity-and-llm-vendor-
split/spec.md); plan.md Component C6; ADR-0032, ADR-0033 SS1/SS3
(specs/001-sonic-cost-dashboard/adr/). Depends on BF1/BF2 (already landed),
BC1 (`app.compute.anthropic_cost`), BC2 (`app.compute.openai_cost`), and this
ticket's own new `app.compute.langfuse_vendor_share.LangfuseVendorShareSource`
(the DG-LLM-A2-gated proxy-share source).

WHAT CHANGED FROM THE PRE-BC4 VERSION OF THIS FILE, AND WHY
--------------------------------------------------------------------------
The pre-BC4 `compute_llm_cost_facts` took Langfuse's own `sum(totalCost)` per
session as REAL money, summed it per org (`resolve_org_costs`), and wrote a
single NULL-vendor-slice `llm` row per org per MONTH. That whole mechanism is
REMOVED here (`resolve_org_costs`, `fetch_session_costs_with_rechunk_note`,
the ROW_CAP/rechunk machinery, and `_month_bounds` are all gone -- grep
confirms no other module called them; `app.compute.orchestrator
._llm_cell_producer` is the only real caller, and BC6, not this ticket,
rewires it) -- ADR-0032 F-1 established that Langfuse's dollar figure was
always just its OWN internal pricing-table ESTIMATE of what a session cost,
never the vendor's actual bill. `compute_llm_cost_facts` now:

  1. Fetches each vendor's REAL day total from BC1/BC2's own day-report
     providers, independent of Langfuse (R9/R10). A vendor's Admin API being
     down Blocks only that vendor's slice (R12) -- the other vendor and the
     per-model breakdown (see point 2) are entirely unaffected.
  2. Emits that vendor's per-model breakdown (`llm_model_cost_line` rows, via
     the returned `model_lines_by_vendor` sink -- BC5's job to persist) taken
     DIRECTLY from BC1/BC2's own `by_model` data, with NO proxy math applied
     -- the model split is vendor-wide, not per-org (OQ-A4), and is
     Langfuse-INDEPENDENT: it is populated whenever the vendor's own Admin
     API call succeeded, even on a day Langfuse itself is fully down (see
     "LANGFUSE-INDEPENDENT MODEL BREAKDOWN" below -- a deliberate design
     call, flagged, not silently assumed).
  3. Queries `LangfuseVendorShareSource` (this ticket's other new module) for
     that day's per-(sessionId, vendor) proxy cost, mapping each session to
     an org via the EXISTING `SonicDB.get_session_org_map` resolver (R20,
     unchanged -- no new Sonic query/connection).
  4. Splits each vendor's REAL total across in-scope orgs by that org's share
     of the vendor's total in-scope-plus-unattributed Langfuse-measured cost
     (R11) -- see "THE DENOMINATOR CHOICE" below for the one genuine
     ambiguity in the ticket text this module had to resolve, and why.
  5. Langfuse itself being absent/unreachable (or the Sonic session->org join
     failing) Blocks EVERY vendor's slice for the day (R13) -- never an
     even-split fallback (SC5) -- regardless of whether a vendor's own real
     total was obtained (point 1 and point 5 are independent failure axes).

THE DENOMINATOR CHOICE (flagged explicitly -- a genuine spec ambiguity, not
silently resolved either way)
--------------------------------------------------------------------------
BC4 AC2's literal text defines an org's Langfuse V-share as "that org's
summed Langfuse cost for vendor V's sessions / total Langfuse cost ACROSS
ALL IN-SCOPE ORGS for vendor V's sessions that day" -- read most literally,
the denominator is a sum over ORGS only, excluding unattributed (no-org)
sessions entirely. Read that way, 100% of a vendor's real total is
distributed across in-scope orgs every day, with nothing left over for
`unattributed_llm` to ever carry a nonzero figure from this multiplication.

But R14's own test (spec.md) requires: "confirm that vendor's unattributed
figure reflects it and NO IN-SCOPE ORG'S SHARE SILENTLY ABSORBS IT." Under
the narrow (orgs-only) denominator, removing unattributed sessions' cost from
the denominator does exactly what R14 forbids: it makes every in-scope org's
share --- and therefore its dollar figure --- LARGER than it would be if the
unattributed activity were accounted for, i.e. the orgs collectively absorb
the unattributed slice by the denominator simply ignoring it. That is a
silent absorption, just expressed through arithmetic rather than a fallback
branch.

This module therefore computes the ORG-SHARE denominator over BOTH in-scope
orgs' Langfuse cost AND the unattributed (no-org) Langfuse cost for that
vendor/day (excluded-org sessions -- R18 -- are dropped from this
denominator entirely, before either reading applies). `unattributed_llm[V]`
is that same vendor's real total times the unattributed bucket's share of
that SAME combined denominator -- i.e. unattributed is treated as one more
share of the same pie, never redistributed into any org's row. This makes
`sum(org llm[V] for in-scope orgs) + unattributed_llm[V] == V's real Admin
total` the exact reconciliation identity (up to rounding) -- not
`sum(org llm[V]) == V's real Admin total` alone whenever a nonzero
unattributed slice exists that day.

**Flagged for qa-engineer/architect, not silently decided:** this means a
literal reading of tasks.md AV1's future SC4 check ("sum of in-scope orgs'
llm[vendor] == vendor's real Admin total") will NOT hold exactly on any day
with nonzero unattributed Langfuse activity for that vendor, by design --
R14's own test is the one this module was built to satisfy on days where the
two pull in different directions. If R14's reading above turns out to be
wrong, this is the one call in this module to revisit first.

ZERO-DENOMINATOR (Blocked, per-vendor -- R13-style; NOT an ADR-0012
extension. Corrected after a live qa-engineer defect report; see below)
--------------------------------------------------------------------------
If the combined denominator above is genuinely `0` (Langfuse recorded no
cost at all for vendor V's models that day, across every in-scope org AND
the unattributed bucket) while V's real Admin total is NONZERO, this
module BLOCKS that vendor's slice for the day (per-vendor, R12-style --
the sibling vendor is unaffected if its own denominator is nonzero). It
does NOT fall back to a Computed-$0.00/even-split substitute.

**History/correction:** an earlier version of this module extended
ADR-0012's storage/shared-infra/data-pipeline/vendor_saas "Computed $0.00
for every org" precedent to `llm` by analogy, reasoning that ADR-0012
doesn't name `llm` (it predates ADR-0032) so this was "an extension, not a
silent assumption -- flagged for qa-engineer/architect to confirm." QA
live-reproduced against real production data that this rendered a
FABRICATED $0.00 for a vendor with a real, nonzero Admin API bill on 2 of 5
sampled real days (e.g. OpenAI: $2.2518 on 2026-07-19, $4.6109 on
2026-07-18, with zero Langfuse-traced OpenAI sessions system-wide that
day) -- exactly the silent-$0-for-real-money defect this project exists to
prevent. Unlike ADR-0012's governed categories (where the sponsor
explicitly, knowingly accepted the Computed-$0.00 tradeoff for v1 as a
recorded exception -- ADR-0012 decision point 3 -- specifically because
those pools have no other honest fallback), `llm` already has an
established Blocked precedent for "no honest proxy signal to split a
known-nonzero real total by" one level up: R13 ("Langfuse absent/
unreachable Blocks every vendor's slice, never an even-split"). A Langfuse
PRESENT-but-zero signal for one vendor is the identical underlying
condition (a real total with no proxy signal to divide it by) at R12's
per-vendor grain instead of R13's whole-run grain -- so it Blocks, by the
same reasoning R13 already applies, rather than borrowing ADR-0012's
separately-negotiated tradeoff that was never actually granted to `llm`
(ADR-0012 does not name `llm`, and no equivalent sponsor sign-off exists
for choosing Computed-$0.00 over Blocked here).

A vendor whose real Admin total is ALSO genuinely `$0.00` that day is
UNAFFECTED by this fix: a real $0 bill reconciling to $0.00 per-org figures
is not a fabrication (ADR-0012 decision point 2's reasoning, never in
dispute), so that sub-case still renders Computed $0.00 with
`pct_of_llm=None` (see `test_pct_of_llm_is_none_when_the_combined_
denominator_is_zero`, tests/test_llm_cost.py).

**Known identical pattern elsewhere, deliberately NOT touched by this
fix:** the structurally identical `share = value / total; if total == 0:
share = 0` -> Computed-$0.00-for-every-org shape also exists in
`app.compute.vendor_saas` and `app.compute.storage_shared_infra` (and
`app.compute.data_pipeline`'s row-count-share analogue) for THEIR OWN
proxy pools. Those are explicitly governed and sponsor-ratified by
ADR-0012 (`specs/001-sonic-cost-dashboard/adr/0012-zero-proxy-pool-with-
nonzero-bill-is-blocked.md`, status: accepted, ratified 2026-07-18) as a
deliberate, recorded v1 tradeoff -- "stays Computed $0.00 for v1 ...
flagged for next-sprint reconsideration" -- not a bug, and out of this
fix's scope. This fix touches `llm_cost.py` only; if ADR-0012 itself is
reopened next sprint, that is a separate, larger decision than this
`llm`-specific correction.

"DAY HASN'T CLOSED YET" PROVISIONAL LANGFUSE ESTIMATE (narrow fallback, added
post-BC4; not part of the original BC4 ticket)
--------------------------------------------------------------------------
Anthropic's Admin Cost Report API structurally cannot report on the current,
still-open UTC day (confirmed live 2026-07-22; see `app.compute.
anthropic_cost.AnthropicCostSource.day_report`'s pre-network-call guard and
its own `VendorDataNotYetAvailableError`). Blocking that vendor's WHOLE
`llm` slice for today for a permanent-for-today, perfectly-understood
limitation (as opposed to a transient/unknown failure) would throw away a
signal we already have: Langfuse's own per-session `totalCost` for that
vendor's models today.

This is a DELIBERATELY NARROW fallback, scoped to exactly one exception
type (`anthropic_cost.VendorDataNotYetAvailableError`, checked in Step 1
BEFORE the generic `_EXPECTED_VENDOR_ERRORS` tuple) -- NOT triggered by a
missing credential, a real network/HTTP error, an actual outage, rate
limiting, or a reconciliation failure, all of which keep raising the plain
`VendorReportError` and keep Blocking exactly as R12 already specifies (see
tests/test_llm_cost.py's side-by-side "genuine VendorReportError still
blocks" vs "VendorDataNotYetAvailableError triggers the provisional
estimate" tests). Widening this to any broader exception would silently
reintroduce the "vendor real-total x Langfuse silent substitute"
anti-pattern R11's own test explicitly forbids.

When this narrow signal fires for a vendor+day, AND Langfuse itself is
reachable (R13 still applies first -- Langfuse absent/unreachable Blocks
this vendor exactly like every other vendor, even one that hit this narrow
path, since there is no proxy signal at all without Langfuse):

  - Each in-scope org's dollar figure for that vendor/day is Langfuse's OWN
    summed `totalCost` for that org's sessions -- taken DIRECTLY, not
    multiplied by any real total (there IS no real total yet). This is
    exactly the pre-BC4 "Langfuse's own estimate is the dollar figure"
    mechanism BC4 spent its whole effort demoting to a proxy-share input --
    reintroduced here ONLY for this one narrow, permanent-for-today case,
    tagged with a distinct `method='langfuse_estimate_provisional'` /
    `proxy_metric='langfuse_totalcost_estimate'` (never
    `admin_total_times_langfuse_share`) so it is never rendered or treated
    identically to a reconciled real-Admin-API total.
  - `proxy_share` is left `None` on these rows: there is no "share of a real
    total" to record, since Langfuse's own dollar figure IS the estimate,
    not a fraction multiplied by anything.
  - Unattributed sessions for that vendor/day still get an explicit
    `unattributed_llm` figure (Langfuse's own summed cost for sessions with
    no resolvable org), never silently folded into any org's row -- same
    `_split_by_org` helper, same R18 excluded-org-drop behavior, applied
    here with no real-total multiplication afterward. `pct_of_llm` is left
    `None` on this row too (no real total to compute a percentage of).
  - **Known plumbing gap, flagged, not silently worked around:** unlike
    `cost_fact`, the `unattributed_llm` table has no `method` column, so
    there is no queryable per-row way to mark THAT row as provisional. This
    module records a `data_quality_note` (merged into `job_run.stats`, the
    existing RK6-style mechanism) stating the estimate is provisional for
    that vendor/day -- this is the only place the provisional nature of the
    unattributed figure is recorded; it is not visible on the
    `unattributed_llm` row itself. If a queryable per-row marker is needed,
    that requires a migration (out of this fix's scope) -- flagged for
    architect/qa-engineer, not silently decided either way.
  - Per-(vendor, model) breakdown (`llm_model_cost_line`) is DELIBERATELY
    SKIPPED for this vendor/day (an empty list, exactly like any other day
    this vendor's own Admin API call failed) rather than fabricated from
    Langfuse's own per-model rows. `LLMModelCostLine.VALID_METHODS`
    (`app.persistence.llm_model_cost_line`) only admits
    `admin_api_model`/`admin_api_lineitem_besteffort` -- both real-Admin-API-
    sourced, high/best-effort confidence labels; inventing a third,
    lower-confidence method value there would require its own migration
    (widening that table's `method` CHECK) and is out of this fix's narrow
    scope. Skipping avoids presenting a false-confidence per-model split
    for a total that is itself only a provisional estimate.
  - This is self-correcting, not a standing state: tomorrow, this same day
    is no longer "today" -- `AnthropicCostSource.day_report`'s guard no
    longer fires, the normal daily sweep's recompute-in-place re-runs this
    same (vendor, day) with the REAL Admin API total, and the existing
    idempotent `cost_fact`/`unattributed_llm` upserts overwrite the
    provisional row in place (no new mechanism needed for this -- it is the
    same upsert-on-(org, cost_type, vendor_slice, period) key every other
    day-to-date recompute already relies on).

LANGFUSE-INDEPENDENT MODEL BREAKDOWN (flagged design call)
--------------------------------------------------------------------------
R15/R16's per-model breakdown comes entirely from a vendor's own Admin API
response (`aggregate_by_model`/verbatim line-item text) -- it has no
Langfuse dependency at all. This module populates `model_lines_by_vendor`
for a vendor whenever that vendor's OWN day-report call succeeded, REGARDLESS
of whether Langfuse (and therefore that vendor's per-org split) is currently
blocked. No acceptance criterion states this explicitly either way; keeping
good, real, Langfuse-independent data out of the dashboard on a Langfuse
outage day would be a silent, avoidable information loss this module's
whole purpose is to prevent, so this was decided (not left undecided) in
favor of keeping it -- flagged here for qa-engineer to confirm the intent.

R20 evidence (import audit): this module imports `app.compute.anthropic_cost`
and `app.compute.openai_cost` (for their `VendorReportError` classes only --
both already R20-audited as Sonic-connection-free), `app.compute.
langfuse_vendor_share` (this ticket's other new module -- talks to Langfuse's
HTTP API only, no Sonic import at all), `app.compute.org_scope.
R5_EXCLUDED_ORG_IDS` (a plain frozenset constant, no Sonic import),
`app.persistence.llm_model_cost_line.LLMModelCostLine` (a dataclass, no
Sonic import), and `sonic_source_adapters.MissingCredentialError`/
`LangfuseSource` (the existing, already-audited adapter contract). The
session->org join is injected via `session_org_resolver` (production callers
pass the existing Sonic session-org resolver method, unchanged) -- this
module never imports the Sonic prod connection module, its connection-
opening function, the Sonic database env-var names, or the raw Postgres
driver package itself (R20/AC6; see tests/test_llm_cost.py::
TestAC6SessionOrgResolverOnly's import-audit test for the same grep-plus-AST
proof `azure_infra_cost.py`'s own AC7 test class uses -- this docstring
deliberately does not spell the forbidden names out, so it cannot trip its
own grep).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Callable, Dict, Iterable, List, Optional, Tuple

from sonic_source_adapters import MissingCredentialError

import app.compute.anthropic_cost as anthropic_cost
import app.compute.openai_cost as openai_cost
from app.compute.langfuse_vendor_share import LangfuseDayVendorShare, LangfuseVendorShareSource

# R18/T8: single canonical source for the two R5-excluded orgs' numeric ids
# -- this module is in the exact same position as vendor_saas.py/
# storage_shared_infra.py/data_pipeline.py (see app.compute.org_scope's own
# module docstring's "KNOWN RESIDUAL GAP" section): it only ever sees a
# numeric org_id (from the injected `session_org_resolver`, never a
# `domain`), with no live `sonic_db` connection available at this call site
# to resolve one, so this is the same documented, production-only secondary
# filter those three modules already reuse -- never a newly-hardcoded 65/780.
from app.compute.org_scope import R5_EXCLUDED_ORG_IDS as EXCLUDED_ORG_IDS
from app.persistence.llm_model_cost_line import LLMModelCostLine

VENDOR_OPENAI = "openai"
VENDOR_ANTHROPIC = "anthropic"

# Matches CATEGORY_SLICES['llm'] order (app/compute/orchestrator.py) --
# deterministic output ordering only, order carries no semantic weight.
VENDORS: Tuple[str, ...] = (VENDOR_OPENAI, VENDOR_ANTHROPIC)

METHOD_ADMIN_TOTAL_TIMES_LANGFUSE_SHARE = "admin_total_times_langfuse_share"
PROXY_METRIC_LANGFUSE_SESSION_COST_SHARE = "langfuse_session_cost_share"

# "Day hasn't closed yet" provisional-estimate path (see module docstring
# addendum below, and `app.compute.anthropic_cost.
# VendorDataNotYetAvailableError`'s own docstring for the full narrow-scope
# rationale). Distinct method/proxy_metric labels from the normal real-total
# x Langfuse-share path above, so a `cost_fact` row computed this way is
# NEVER visually or programmatically indistinguishable from a reconciled
# real-Admin-API total.
METHOD_LANGFUSE_ESTIMATE_PROVISIONAL = "langfuse_estimate_provisional"
PROXY_METRIC_LANGFUSE_ESTIMATE_PROVISIONAL = "langfuse_totalcost_estimate"

# --------------------------------------------------------------------------
# Internal-org (65/780) INFORMATIONAL figures -- additive, option (a) design
# (see this ticket's completion report / app.compute.internal_org_cost's
# module docstring): these are NEVER part of the customer-facing split above
# (`EXCLUDED_ORG_IDS` is still applied to `scoped_orgs`/every `cost_facts`
# row exactly as before -- this section adds a SEPARATE, clearly-labelled
# result field, never mixed into `cost_facts`/`unattributed`). Each
# excluded org's OWN informational llm[vendor] figure is that vendor's SAME
# real Admin API total, times that org's OWN Langfuse session-cost share of
# an EXTENDED denominator (the existing customer-facing denominator PLUS
# this org's own Langfuse session cost) -- the customer-facing denominator
# and every customer org's amount are computed identically to before this
# section existed and do not change.
METHOD_ADMIN_TOTAL_TIMES_LANGFUSE_SHARE_INFORMATIONAL = "admin_total_times_langfuse_share_informational"
METHOD_LANGFUSE_ESTIMATE_PROVISIONAL_INFORMATIONAL = "langfuse_estimate_provisional_informational"

AMOUNT_QUANT = Decimal("0.01")
SHARE_QUANT = Decimal("0.000001")

# BC1/BC2's own report-failure exceptions are STRUCTURALLY DISTINCT classes
# (each module defines its own `VendorReportError`, not a shared type) --
# per this ticket's own instruction, caught here as an explicit tuple rather
# than assuming they are the same object.
_EXPECTED_VENDOR_ERRORS = (
    MissingCredentialError,
    anthropic_cost.VendorReportError,
    openai_cost.VendorReportError,
)

# The narrow "day hasn't closed yet" signal (see module docstring addendum
# below). MUST be caught BEFORE `_EXPECTED_VENDOR_ERRORS` above in the loop
# that fetches each vendor's real day report -- `VendorDataNotYetAvailableError`
# IS-A `anthropic_cost.VendorReportError`, so an `except _EXPECTED_VENDOR_ERRORS`
# clause checked first would silently swallow it into the generic Blocked
# path, reintroducing exactly the "any broad exception triggers the
# fallback" anti-pattern this ticket forbids. A tuple (not a single class)
# so a future OpenAI-side analogue (see anthropic_cost.
# VendorDataNotYetAvailableError's own docstring -- not needed today, per
# this session's live probe) can be added here without restructuring the
# call site.
_NOT_YET_AVAILABLE_ERRORS = (anthropic_cost.VendorDataNotYetAvailableError,)


# --------------------------------------------------------------------------
# Result shapes -- mirror cost_fact / unattributed_llm / llm_model_cost_line
# columns closely enough that callers (BC6's orchestrator wiring) can persist
# them close to 1:1.
# --------------------------------------------------------------------------

@dataclass(frozen=True)
class LLMCostFact:
    """One (org, vendor, day) computed-or-blocked outcome (R2/R12). `vendor`
    is NEW versus the pre-BC4 shape: `llm` cost_fact rows are now ALWAYS
    vendor-sliced (ADR-0033 SS1), never a NULL-slice aggregate row -- BC6's
    orchestrator wiring is expected to set `CostFactRecord.vendor_slice =
    f.vendor` for each fact this function returns.
    """

    org_id: str
    vendor: str  # "openai" | "anthropic"
    period: date  # a calendar day (R1) -- no longer necessarily month-start
    state: str  # "computed" | "blocked"
    amount_usd: Optional[Decimal]  # NULL iff state == "blocked"
    blocked_reason: Optional[str]  # NULL iff state == "computed"
    method: Optional[str] = None
    run_id: Optional[int] = None
    proxy_metric: Optional[str] = None  # PROXY_METRIC_LANGFUSE_SESSION_COST_SHARE when computed
    proxy_share: Optional[Decimal] = None  # this org's share of the combined denominator (R11)


@dataclass(frozen=True)
class UnattributedLLM:
    """One (vendor, day) unattributed row (R14; ADR-0033 SS3). `vendor` is
    now REQUIRED (BF2's migration 0012 added `unattributed_llm.vendor` and
    the `(period, vendor)` unique index this writer targets) -- exactly one
    row per vendor per day, always present (never `None`), whether Computed
    or Blocked.
    """

    period: date
    vendor: str
    amount_usd: Optional[Decimal]  # NULL iff state == "blocked"
    pct_of_llm: Optional[Decimal]  # None when the combined denominator is $0, or when blocked
    run_id: Optional[int] = None
    state: str = "computed"
    blocked_reason: Optional[str] = None


@dataclass(frozen=True)
class LLMComputeResult:
    cost_facts: List[LLMCostFact]
    # Exactly one row per vendor (len == len(VENDORS) == 2), always present.
    unattributed: List[UnattributedLLM]
    # BC5 sink (AC5): {"openai": [...], "anthropic": [...]} -- BC6's
    # orchestrator wiring persists this via `persist_llm_model_lines` below
    # (which itself calls `app.persistence.llm_model_cost_line.
    # replace_period_vendor_lines`) inside the SAME transaction as the
    # cost_fact writes.
    model_lines_by_vendor: Dict[str, List[LLMModelCostLine]]
    data_quality_note: Optional[str]
    # Vendors whose slice was Blocked this day (R12/R13) -- empty iff both
    # vendors computed. Replaces the pre-BC4 single `blocked: bool`, which
    # could not express "one vendor blocked, the other computed" (R12's
    # whole point).
    blocked_vendors: Tuple[str, ...] = ()
    # Informational-only figures for the two R5-excluded orgs (65/780) -- see
    # the "Internal-org (65/780) INFORMATIONAL figures" section above this
    # class. NEVER part of `cost_facts`/`unattributed` and NEVER written to
    # `cost_fact` (a separate table -- `internal_org_cost_fact` -- is the
    # persistence target; see `app.persistence.internal_org_cost_fact`).
    # Empty unless the caller passed `compute_informational=True`.
    informational_facts: List[LLMCostFact] = field(default_factory=list)


# --------------------------------------------------------------------------
# The core per-vendor join (R11/R14/R18).
# --------------------------------------------------------------------------

def _split_by_org(
    session_costs: Dict[str, float], session_to_org: Dict[str, str], scoped_orgs: Iterable[str],
) -> Tuple[Dict[str, float], float]:
    """sessionId -> org_id, for ONE vendor's session-cost map. Mirrors the
    pre-BC4 `resolve_org_costs`'s exact contract (an unresolved session
    accumulates into the returned unattributed total -- never folded into
    any org, never dropped), plus R18: a session that resolves to a REAL org
    id that is not in `scoped_orgs` (e.g. 65/780, or any org outside
    `in_scope_org_ids`) is dropped entirely -- not counted anywhere, and
    specifically NOT added to unattributed, because it DID resolve to a real
    (just out-of-scope) org.
    """
    scoped = set(scoped_orgs)
    org_costs: Dict[str, float] = {}
    unattributed = 0.0
    for session_id, cost in session_costs.items():
        org_id = session_to_org.get(session_id)
        if org_id is None:
            unattributed += cost
        elif org_id in scoped:
            org_costs[org_id] = org_costs.get(org_id, 0.0) + cost
        # else: resolved to a real, out-of-scope org (R18) -- dropped, not unattributed.
    return org_costs, unattributed


def _blocked_facts(
    scoped_orgs: Iterable[str], vendor: str, period: date, reason: str, run_id: Optional[int],
) -> List[LLMCostFact]:
    return [
        LLMCostFact(
            org_id=oid, vendor=vendor, period=period, state="blocked",
            amount_usd=None, blocked_reason=reason, method=None, run_id=run_id,
        )
        for oid in scoped_orgs
    ]


def _blocked_unattributed(
    vendor: str, period: date, reason: str, run_id: Optional[int],
) -> UnattributedLLM:
    return UnattributedLLM(
        period=period, vendor=vendor, amount_usd=None, pct_of_llm=None,
        run_id=run_id, state="blocked", blocked_reason=reason,
    )


# --------------------------------------------------------------------------
# Orchestration entry point (BC4 AC2-AC6).
# --------------------------------------------------------------------------

def compute_llm_cost_facts(
    *,
    in_scope_org_ids: List[str],
    period: date,
    run_id: Optional[int],
    vendor_day_report_fns: Dict[str, Callable[[date], object]],
    langfuse_vendor_share: Optional[LangfuseVendorShareSource],
    session_org_resolver: Callable[[List[str]], Dict[str, str]],
    compute_informational: bool = False,
    informational_org_ids: Optional[Iterable[str]] = None,
) -> LLMComputeResult:
    """Implements BC4 AC2-AC6.

    `period` is now a calendar DAY (R1) -- llm is one of the four daily
    categories, no longer month-grain.

    `vendor_day_report_fns` decouples this function from BC1/BC2's slightly
    different provider method names (`AnthropicDayReportProvider.day_report`
    vs `OpenAIDayReportProvider.day_report_for`) -- callers (BC6) pass
    `{"anthropic": anthropic_provider.day_report, "openai":
    openai_provider.day_report_for}`. Each callable is invoked at most once
    per vendor per call (this function performs no memoization itself --
    that is BC1/BC2's own per-run providers' job).

    `langfuse_vendor_share=None` signals "Langfuse credentials absent"
    (mirrors the pre-BC4 `langfuse=None` convention exactly) -- callers must
    construct `LangfuseVendorShareSource` (wrapping a `LangfuseSource`)
    themselves so a missing credential is a caller-visible decision at
    construction time, never something this function silently probes for.

    `session_org_resolver` is injected (production callers pass
    `SonicDB(...).get_session_org_map`, unchanged) so this module never
    imports `SonicDB`/the Sonic connection helper itself (R20/AC6).

    `compute_informational=True` (default `False`, fully backward compatible --
    every existing caller/test is unaffected) additionally populates
    `LLMComputeResult.informational_facts` with org 65/780's own "what would
    this org cost" informational figures (see the "Internal-org (65/780)
    INFORMATIONAL figures" module-docstring section above). `scoped_orgs`
    (the customer-facing set) and every `cost_facts`/`unattributed` row are
    computed EXACTLY as when this flag is `False` -- the flag only adds a
    separate computation on top, it never changes the pre-existing one.
    `informational_org_ids` defaults to `EXCLUDED_ORG_IDS` (org 65/780).
    """
    scoped_orgs = sorted({str(oid) for oid in in_scope_org_ids if str(oid) not in EXCLUDED_ORG_IDS})
    informational_orgs = sorted(
        {str(oid) for oid in (informational_org_ids if informational_org_ids is not None else EXCLUDED_ORG_IDS)}
    )

    # Step 1 (R9/R10/R12): each vendor's real day total, independent of
    # Langfuse. A vendor's own Admin API failure Blocks ONLY that vendor's
    # slice -- the other vendor's report call below is entirely unaffected.
    vendor_reports: Dict[str, object] = {}
    vendor_block_reasons: Dict[str, str] = {}
    # Vendors that hit the narrow "day hasn't closed yet" signal (see module
    # docstring's PROVISIONAL LANGFUSE ESTIMATE section) -- checked BEFORE
    # the generic `_EXPECTED_VENDOR_ERRORS` tuple below, since
    # `VendorDataNotYetAvailableError` IS-A `VendorReportError` and would
    # otherwise be silently swallowed into the ordinary Blocked path.
    vendor_not_yet_available: Dict[str, Exception] = {}
    for vendor in VENDORS:
        fn = vendor_day_report_fns[vendor]
        try:
            vendor_reports[vendor] = fn(period)
        except _NOT_YET_AVAILABLE_ERRORS as exc:
            vendor_not_yet_available[vendor] = exc
        except _EXPECTED_VENDOR_ERRORS as exc:
            vendor_block_reasons[vendor] = (
                f"{vendor} Admin Cost API unavailable for {period.isoformat()}: "
                f"{type(exc).__name__}: {exc}"
            )
        except Exception as exc:  # noqa: BLE001 -- isolate this vendor only (R12), never crash the run
            vendor_block_reasons[vendor] = (
                f"{vendor} day report failed unexpectedly for {period.isoformat()}: "
                f"{type(exc).__name__}: {exc}"
            )

    # Step 2 (R15/R16/R17): per-model breakdown, Langfuse-INDEPENDENT -- see
    # module docstring's "LANGFUSE-INDEPENDENT MODEL BREAKDOWN" section.
    model_lines_by_vendor: Dict[str, List[LLMModelCostLine]] = {}
    for vendor in VENDORS:
        report = vendor_reports.get(vendor)
        if report is None:
            model_lines_by_vendor[vendor] = []
            continue
        model_lines_by_vendor[vendor] = [
            LLMModelCostLine(model=entry[0], amount_usd=entry[1], method=entry[2])
            for entry in report.by_model
        ]

    # Step 3 (R13): Langfuse's own status, independent of step 1 above -- a
    # vendor's real total can be perfectly known while there is still no
    # proxy share to divide it by.
    langfuse_day: Optional[LangfuseDayVendorShare] = None
    langfuse_blocked_reason: Optional[str] = None
    data_quality_notes: List[str] = []

    if langfuse_vendor_share is None:
        langfuse_blocked_reason = (
            "LANGFUSE_HOST/LANGFUSE_PUBLIC_KEY/LANGFUSE_SECRET_KEY not fully set -- cannot "
            f"compute any vendor's per-org llm proxy share for {period.isoformat()} (R13)."
        )
    else:
        try:
            langfuse_day = langfuse_vendor_share.day_session_vendor_costs(period)
        except Exception as exc:  # noqa: BLE001 -- Langfuse unreachable/failed (R13)
            langfuse_blocked_reason = (
                f"Langfuse unreachable or query failed for {period.isoformat()}: "
                f"{type(exc).__name__}: {exc}"
            )

    session_to_org: Dict[str, str] = {}
    if langfuse_day is not None:
        all_session_ids = sorted(
            set(langfuse_day.costs_for(VENDOR_OPENAI)) | set(langfuse_day.costs_for(VENDOR_ANTHROPIC))
        )
        try:
            session_to_org = session_org_resolver(all_session_ids) if all_session_ids else {}
        except Exception as exc:  # noqa: BLE001 -- Sonic join failure also blocks every vendor (R13-equivalent)
            langfuse_day = None
            langfuse_blocked_reason = (
                f"Sonic session->org resolution failed for {period.isoformat()}: "
                f"{type(exc).__name__}: {exc}"
            )

    if langfuse_day is not None and langfuse_day.note:
        data_quality_notes.append(langfuse_day.note)

    # Step 4 (R11/R14/R18): per-vendor cost_fact rows + unattributed rows.
    cost_facts: List[LLMCostFact] = []
    unattributed_rows: List[UnattributedLLM] = []
    blocked_vendors: List[str] = []
    informational_facts: List[LLMCostFact] = []

    for vendor in VENDORS:
        if vendor in vendor_block_reasons:
            reason = vendor_block_reasons[vendor]
            blocked_vendors.append(vendor)
            cost_facts += _blocked_facts(scoped_orgs, vendor, period, reason, run_id)
            unattributed_rows.append(_blocked_unattributed(vendor, period, reason, run_id))
            if compute_informational:
                informational_facts += _blocked_facts(informational_orgs, vendor, period, reason, run_id)
            continue

        if langfuse_day is None:
            # R13 still applies FIRST, even for a vendor that hit the narrow
            # "day hasn't closed yet" signal: there is no proxy signal at all
            # without Langfuse, so this vendor Blocks exactly like every
            # other vendor -- never an even-split, never a fabricated
            # estimate with no data behind it.
            reason = langfuse_blocked_reason
            blocked_vendors.append(vendor)
            cost_facts += _blocked_facts(scoped_orgs, vendor, period, reason, run_id)
            unattributed_rows.append(_blocked_unattributed(vendor, period, reason, run_id))
            if compute_informational:
                informational_facts += _blocked_facts(informational_orgs, vendor, period, reason, run_id)
            continue

        if vendor in vendor_not_yet_available:
            # PROVISIONAL LANGFUSE ESTIMATE (see module docstring section of
            # the same name): the narrow fallback, distinct from both the
            # normal real-total x share path below and from every Blocked
            # path above. NOT a "vendor real-total x Langfuse silent
            # substitute" -- there is no real total yet at all; Langfuse's
            # own per-session totalCost sum IS the (clearly labeled)
            # estimate.
            not_yet_exc = vendor_not_yet_available[vendor]
            vendor_session_costs = langfuse_day.costs_for(vendor)
            org_costs, unattributed_amount = _split_by_org(vendor_session_costs, session_to_org, scoped_orgs)

            for oid in scoped_orgs:
                amount = Decimal(str(org_costs.get(oid, 0.0))).quantize(AMOUNT_QUANT, rounding=ROUND_HALF_UP)
                cost_facts.append(LLMCostFact(
                    org_id=oid, vendor=vendor, period=period, state="computed",
                    amount_usd=amount, method=METHOD_LANGFUSE_ESTIMATE_PROVISIONAL,
                    blocked_reason=None, run_id=run_id,
                    proxy_metric=PROXY_METRIC_LANGFUSE_ESTIMATE_PROVISIONAL,
                    proxy_share=None,
                ))
            unattributed_amt = Decimal(str(unattributed_amount)).quantize(AMOUNT_QUANT, rounding=ROUND_HALF_UP)
            unattributed_rows.append(UnattributedLLM(
                period=period, vendor=vendor, amount_usd=unattributed_amt, pct_of_llm=None,
                run_id=run_id, state="computed", blocked_reason=None,
            ))
            if compute_informational:
                # Same narrow provisional path as the customer orgs above: no
                # real total exists yet, so this org's OWN Langfuse totalCost
                # sum IS its (clearly labelled) estimate, taken directly --
                # never multiplied by anything.
                informational_org_costs, _ = _split_by_org(vendor_session_costs, session_to_org, informational_orgs)
                for oid in informational_orgs:
                    info_amount = Decimal(str(informational_org_costs.get(oid, 0.0))).quantize(
                        AMOUNT_QUANT, rounding=ROUND_HALF_UP
                    )
                    informational_facts.append(LLMCostFact(
                        org_id=oid, vendor=vendor, period=period, state="computed",
                        amount_usd=info_amount, method=METHOD_LANGFUSE_ESTIMATE_PROVISIONAL_INFORMATIONAL,
                        blocked_reason=None, run_id=run_id,
                        proxy_metric=PROXY_METRIC_LANGFUSE_ESTIMATE_PROVISIONAL,
                        proxy_share=None,
                    ))
            data_quality_notes.append(
                f"{period.isoformat()}: {vendor}'s llm figures are a PROVISIONAL ESTIMATE from "
                "Langfuse's own totalCost sum (Langfuse's internal pricing-table estimate), NOT "
                f"{vendor}'s reconciled Admin API real total -- {type(not_yet_exc).__name__}: "
                f"{not_yet_exc}. Will be replaced automatically once this day closes and the real "
                "Admin API total becomes available (tomorrow's recompute-in-place tick)."
            )
            # Model breakdown deliberately skipped for this vendor/day -- see
            # module docstring's PROVISIONAL LANGFUSE ESTIMATE section.
            continue

        report = vendor_reports[vendor]
        vendor_session_costs = langfuse_day.costs_for(vendor)
        org_costs, unattributed_amount = _split_by_org(vendor_session_costs, session_to_org, scoped_orgs)
        denom = sum(org_costs.get(oid, 0.0) for oid in scoped_orgs) + unattributed_amount
        real_total = report.total_usd

        # Informational (org 65/780) -- computed from the SAME
        # `vendor_session_costs`/`session_to_org` inputs via the SAME
        # `_split_by_org` helper, just against `informational_orgs` instead
        # of `scoped_orgs` (R18's own drop-not-unattributed semantics apply
        # here identically -- an informational org's session is simply this
        # org's own signal now, not dropped). NEVER used to change `denom`,
        # `org_costs`, or any customer-facing row above/below.
        informational_org_costs: Dict[str, float] = {}
        if compute_informational:
            informational_org_costs, _ = _split_by_org(vendor_session_costs, session_to_org, informational_orgs)

        if denom > 0:
            # (#10, 2026-07-26 audit) share/denominator division happens in
            # Decimal, not float: raw inputs (org_costs/denom) are float
            # proxy signals from Langfuse, so Decimal(str(...)) conversion at
            # the boundary is unavoidable, but the DIVISION itself must be
            # Decimal/Decimal -- never float/float with the float RESULT
            # wrapped in Decimal(str(...)) afterward, which bakes float
            # division's own rounding into what money math treats as exact.
            denom_dec = Decimal(str(denom))
            for oid in scoped_orgs:
                share = Decimal(str(org_costs.get(oid, 0.0))) / denom_dec
                amount = (real_total * share).quantize(AMOUNT_QUANT, rounding=ROUND_HALF_UP)
                cost_facts.append(LLMCostFact(
                    org_id=oid, vendor=vendor, period=period, state="computed",
                    amount_usd=amount, method=METHOD_ADMIN_TOTAL_TIMES_LANGFUSE_SHARE,
                    blocked_reason=None, run_id=run_id,
                    proxy_metric=PROXY_METRIC_LANGFUSE_SESSION_COST_SHARE,
                    proxy_share=share.quantize(SHARE_QUANT, rounding=ROUND_HALF_UP),
                ))
            unattributed_share = Decimal(str(unattributed_amount)) / denom_dec
            unattributed_amt = (
                real_total * unattributed_share
            ).quantize(AMOUNT_QUANT, rounding=ROUND_HALF_UP)
            unattributed_rows.append(UnattributedLLM(
                period=period, vendor=vendor, amount_usd=unattributed_amt,
                pct_of_llm=unattributed_share.quantize(
                    Decimal("0.000001"), rounding=ROUND_HALF_UP
                ),
                run_id=run_id, state="computed", blocked_reason=None,
            ))
            if compute_informational:
                # THE DENOMINATOR CHOICE (informational half, see this
                # section's own module-docstring extension): the rate applied
                # to each informational org's own session cost is `real_total
                # / (denom + sum(informational orgs' own session cost))` --
                # an EXTENDED denominator, never the customer-facing `denom`
                # alone. This is deliberately NOT the same rate customer orgs
                # were just split by above (`real_total / denom`) -- see
                # module docstring: informational figures are additive/
                # informational (option (a)), not a redistribution of the
                # real customer-facing split.
                extended_denom = denom + sum(informational_org_costs.values())
                extended_denom_dec = Decimal(str(extended_denom))
                for oid in informational_orgs:
                    info_share = (
                        Decimal(str(informational_org_costs.get(oid, 0.0))) / extended_denom_dec
                    ) if extended_denom > 0 else Decimal("0")
                    info_amount = (real_total * info_share).quantize(AMOUNT_QUANT, rounding=ROUND_HALF_UP)
                    informational_facts.append(LLMCostFact(
                        org_id=oid, vendor=vendor, period=period, state="computed",
                        amount_usd=info_amount, method=METHOD_ADMIN_TOTAL_TIMES_LANGFUSE_SHARE_INFORMATIONAL,
                        blocked_reason=None, run_id=run_id,
                        proxy_metric=PROXY_METRIC_LANGFUSE_SESSION_COST_SHARE,
                        proxy_share=info_share.quantize(SHARE_QUANT, rounding=ROUND_HALF_UP),
                    ))
        elif real_total != 0:
            # FIX (post-qa-engineer live-reproduction; see module docstring's
            # "ZERO-DENOMINATOR" section): a KNOWN nonzero real Admin total
            # with a genuinely zero Langfuse proxy signal for this vendor is
            # the SAME "no honest way to split this" situation R13 already
            # Blocks for an absent/unreachable Langfuse -- never a silent
            # Computed-$0.00 stand-in for real vendor money. Per-vendor
            # (R12-style): only THIS vendor's slice blocks here; the sibling
            # vendor, if its own denominator is nonzero, is unaffected and
            # takes the `if denom > 0` branch above.
            reason = (
                f"Langfuse reported zero measured cost for {vendor} on {period.isoformat()} "
                f"despite a nonzero real Admin API total (${real_total}) for that vendor -- "
                "no proxy signal to split it by (R13-style; never a silent even-split)."
            )
            blocked_vendors.append(vendor)
            cost_facts += _blocked_facts(scoped_orgs, vendor, period, reason, run_id)
            unattributed_rows.append(_blocked_unattributed(vendor, period, reason, run_id))
            if compute_informational:
                # denom == 0 for customers, but an informational org may
                # still carry its OWN Langfuse signal this vendor/day -- if
                # so, that alone is enough to compute a rate for it (extended
                # denom == sum(informational orgs' own cost) since the
                # customer-side denom contributed 0). Only genuinely blocked
                # (mirroring the customer reason) when there is no signal at
                # all, anywhere, for this vendor/day.
                extended_denom = sum(informational_org_costs.values())
                if extended_denom > 0:
                    extended_denom_dec = Decimal(str(extended_denom))
                    for oid in informational_orgs:
                        info_share = Decimal(str(informational_org_costs.get(oid, 0.0))) / extended_denom_dec
                        info_amount = (real_total * info_share).quantize(
                            AMOUNT_QUANT, rounding=ROUND_HALF_UP
                        )
                        informational_facts.append(LLMCostFact(
                            org_id=oid, vendor=vendor, period=period, state="computed",
                            amount_usd=info_amount, method=METHOD_ADMIN_TOTAL_TIMES_LANGFUSE_SHARE_INFORMATIONAL,
                            blocked_reason=None, run_id=run_id,
                            proxy_metric=PROXY_METRIC_LANGFUSE_SESSION_COST_SHARE,
                            proxy_share=info_share.quantize(SHARE_QUANT, rounding=ROUND_HALF_UP),
                        ))
                else:
                    informational_facts += _blocked_facts(informational_orgs, vendor, period, reason, run_id)
        else:
            # Genuine zero-zero (ADR-0012 decision point 2's same reasoning,
            # never in dispute): the vendor's real Admin total for the day is
            # ALSO $0.00, so there is no real money to misreport. A real $0
            # bill reconciling to $0.00 per-org figures is legitimate,
            # Computed, never Blocked.
            for oid in scoped_orgs:
                cost_facts.append(LLMCostFact(
                    org_id=oid, vendor=vendor, period=period, state="computed",
                    amount_usd=Decimal("0.00"), method=METHOD_ADMIN_TOTAL_TIMES_LANGFUSE_SHARE,
                    blocked_reason=None, run_id=run_id,
                    proxy_metric=PROXY_METRIC_LANGFUSE_SESSION_COST_SHARE, proxy_share=Decimal("0"),
                ))
            unattributed_rows.append(UnattributedLLM(
                period=period, vendor=vendor, amount_usd=Decimal("0.00"), pct_of_llm=None,
                run_id=run_id, state="computed", blocked_reason=None,
            ))
            if compute_informational:
                for oid in informational_orgs:
                    informational_facts.append(LLMCostFact(
                        org_id=oid, vendor=vendor, period=period, state="computed",
                        amount_usd=Decimal("0.00"), method=METHOD_ADMIN_TOTAL_TIMES_LANGFUSE_SHARE_INFORMATIONAL,
                        blocked_reason=None, run_id=run_id,
                        proxy_metric=PROXY_METRIC_LANGFUSE_SESSION_COST_SHARE, proxy_share=Decimal("0"),
                    ))

    return LLMComputeResult(
        cost_facts=cost_facts,
        unattributed=unattributed_rows,
        model_lines_by_vendor=model_lines_by_vendor,
        data_quality_note="; ".join(data_quality_notes) if data_quality_notes else None,
        blocked_vendors=tuple(blocked_vendors),
        informational_facts=informational_facts,
    )


# --------------------------------------------------------------------------
# Persistence (R14/R19; ADR-0033 SS2/SS3). `cost_fact` itself is written
# elsewhere (BC6's orchestrator wiring -> `app.persistence.cost_fact.
# upsert_cost_facts`, the sole writer, ADR-0011) -- the two functions below
# are for `unattributed_llm` and `llm_model_cost_line`, the two aux tables
# this category's producer feeds alongside `cost_fact`.
# --------------------------------------------------------------------------

def upsert_unattributed_llm(conn, row: UnattributedLLM) -> None:
    """Sole writer for `unattributed_llm` (mirrors `cost_fact`'s ADR-0011
    discipline for this table). `row.vendor` is now REQUIRED (BC4/ADR-0033
    SS3) -- this targets the `unattributed_llm_uniq_period_vendor` partial
    unique index (`(period, vendor) WHERE vendor IS NOT NULL`, BF2's
    migration 0012), not the legacy `(period) WHERE vendor IS NULL` arbiter
    the pre-BC4 writer targeted (that arbiter remains valid for any
    historical NULL-vendor row; this writer never touches it, since it never
    constructs a NULL-vendor `UnattributedLLM`). `ON CONFLICT ... DO UPDATE`
    makes this idempotent under the (period, vendor) key (R3): a re-run for
    the same day/vendor UPDATEs the SAME row in place -- never inserts a
    duplicate -- and a re-run after Langfuse/the vendor's Admin API recovers
    flips `state='blocked'` -> `state='computed'` (or vice versa) on that
    SAME row.
    """
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO unattributed_llm
                (period, vendor, amount_usd, pct_of_llm, state, blocked_reason, run_id)
            VALUES
                (%(period)s, %(vendor)s, %(amount_usd)s, %(pct_of_llm)s, %(state)s,
                 %(blocked_reason)s, %(run_id)s)
            ON CONFLICT (period, vendor) WHERE vendor IS NOT NULL DO UPDATE SET
                amount_usd = EXCLUDED.amount_usd,
                pct_of_llm = EXCLUDED.pct_of_llm,
                state = EXCLUDED.state,
                blocked_reason = EXCLUDED.blocked_reason,
                run_id = EXCLUDED.run_id,
                computed_at = now()
            """,
            {
                "period": row.period,
                "vendor": row.vendor,
                "amount_usd": row.amount_usd,
                "pct_of_llm": row.pct_of_llm,
                "state": row.state,
                "blocked_reason": row.blocked_reason,
                "run_id": row.run_id,
            },
        )
    conn.commit()


def persist_llm_model_lines(
    conn, run_id: Optional[int], period: date, model_lines_by_vendor: Dict[str, List[LLMModelCostLine]],
) -> Dict[str, dict]:
    """BC4 AC5 -> BC5 integration point: calls `app.persistence.
    llm_model_cost_line.replace_period_vendor_lines` once per vendor, inside
    the caller's transaction (never commits itself -- mirrors that
    function's own "caller controls the transaction boundary" contract, and
    `_persist_azure_detail`'s identical posture in
    `app.compute.orchestrator`). A vendor with an empty line list (that
    vendor's slice Blocked this day, or a genuinely empty breakdown) still
    calls `replace_period_vendor_lines` with `[]` -- this correctly clears
    any STALE rows a previous, now-superseded run left for that (period,
    vendor), matching how a Blocked `cost_fact` upsert replaces a prior
    Computed row for the same key rather than leaving it looking valid.

    Intended caller: BC6's rewritten orchestrator wiring, exactly like
    `_persist_llm_unattributed_and_note`/`_persist_azure_detail` already call
    their own persistence helpers -- isolated (caught, `conn.rollback()`,
    recorded into `cell_errors`) at that call site, not inside this function.

    Returns `{vendor: {"deleted": n, "inserted": n}}` for observability,
    matching `replace_period_vendor_lines`'s own return convention.
    """
    from app.persistence.llm_model_cost_line import replace_period_vendor_lines

    stats: Dict[str, dict] = {}
    for vendor, lines in model_lines_by_vendor.items():
        stats[vendor] = replace_period_vendor_lines(conn, run_id, period, vendor, lines)
    return stats


# --------------------------------------------------------------------------
# RK6-style data-quality note persistence (job_run.stats) -- UNCHANGED from
# the pre-BC4 module: this mechanism is generic (a plain string merged into
# job_run.stats.data_quality_notes) and has no vendor/day-grain coupling to
# rewrite. See the pre-BC4 history of this file for the C7 AC4 fix
# (`finish_job_run` merges rather than clobbers `stats`) this still relies
# on.
# --------------------------------------------------------------------------

def merge_llm_data_quality_note(stats: Dict, *, data_quality_note: Optional[str]) -> Dict:
    """Pure helper -- does not touch the DB, does not mutate `stats`.
    Returns a NEW dict equal to `stats` plus (if `data_quality_note` is
    truthy) an entry appended to a `data_quality_notes` list, so multiple
    categories' notes (llm; any future category) can coexist in one
    job_run.stats payload without overwriting each other. No-op (returns
    `stats` unchanged, structurally) when there is no note to record.
    """
    if not data_quality_note:
        return dict(stats)
    result = dict(stats)
    notes = list(result.get("data_quality_notes", []))
    notes.append({"category": "llm", "note": data_quality_note})
    result["data_quality_notes"] = notes
    return result


def persist_llm_data_quality_note(conn, run_id: int, data_quality_note: Optional[str]) -> None:
    """Direct DB persistence of the RK6-style note into an existing job_run
    row's `stats` jsonb column, merging so any other keys already present
    (e.g. `upsert_cost_facts`'s own counts) are preserved, not clobbered.
    No-op if `data_quality_note` is falsy.
    """
    if not data_quality_note:
        return
    import json

    with conn.cursor() as cur:
        cur.execute(
            """
            UPDATE job_run
            SET stats = COALESCE(stats, '{}'::jsonb) || %(patch)s::jsonb
            WHERE id = %(run_id)s
            """,
            {
                "run_id": run_id,
                "patch": json.dumps(
                    {"data_quality_notes": [{"category": "llm", "note": data_quality_note}]}
                ),
            },
        )
    conn.commit()
