"""CostFactRecord: the C4 persistence-layer contract for one computed-or-
blocked cell.

T13 dependency note: T13 ("Orchestrator: per-cell isolation + computed-or-
blocked invariant") was status "not started" / "BLOCKED (transitively via
T10/T11 -> T2)" in tasks.md when this ticket (T15) was implemented -- no
orchestrator exists yet to call this module. T15's scope is persistence
only: given a batch of `CostFactRecord` produced by *something* (in
production, a completed T13 run) for one run/period, upsert them
idempotently and record the run (T15 AC1-AC3). This module fixes the shape
of that input so T13 has a concrete target to produce records against; it
implements no allocation, blocking-decision, or pool-ratio logic itself --
that is T9-T13's job.

Validation here mirrors cost_fact's column CHECK constraints exactly (see
app/db/migrations/0003_cost_fact.sql, generalized by
app/db/migrations/0012_daily_grain_and_llm_vendor_model.sql -- BF2, spec 003
R1/R7/R8/R14, ADR-0031 SS1/SS2/SS7, ADR-0033 SS1/SS4 -- plus
app/db/migrations/0002_job_run.sql for the job_run row every record's run_id
ultimately references) so a malformed record is rejected in Python, before
ever reaching the database.

BF2 UPDATE (spec 003, ADR-0031/ADR-0033): the old hardcoded "period must be
the first of the month" + "vendor_slice set iff cost_type == 'vendor_saas'"
rules were a single-grain, single-vendor-family special case that predates
daily grain / the LLM per-vendor split. Both are now generalized:
  - grain is keyed by cost_type, not blanket: `vendor_saas` remains
    permanently month-grain (R8, sponsor carve-out, ADR-0031 SS1); the four
    daily categories (llm, infra_storage, infra_shared, data_pipeline) admit
    any calendar day, which also includes month-start -- so pre-cutover
    month-start history for those four remains valid unmodified (R7).
  - vendor_slice/cost_type match is now a three-way split instead of a
    two-way XOR: vendor_saas <=> slice in {fathom,notion,hubspot}; llm <=>
    slice in {openai,anthropic} (ADR-0033 SS1 -- llm is now ALWAYS
    per-vendor-sliced, never a NULL-slice aggregate row); every other
    cost_type <=> slice is None. `CATEGORY_SLICES['llm']` in
    app/compute/orchestrator.py changes from `(None,)` to
    `('openai','anthropic')` to match (BF2 AC4).
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Optional

VALID_COST_TYPES = ("llm", "infra_storage", "infra_shared", "data_pipeline", "vendor_saas", "vendor_usage")

# BF2/ADR-0033 SS1 + spec 004/ADR-0037 SS4/ADR-0038 SS3: the vendor_slice
# value domain widens to admit the two LLM vendors alongside the three
# original vendor_saas vendors, plus the three gap-vendor slices
# (`customer_io` -- a fourth vendor_saas slice; `parallel_ai`/`e2b` -- the
# new vendor_usage cost_type) -- this tuple alone is only the first line of
# defense (a raw value-domain check, mirroring cost_fact's own
# `cost_fact_vendor_slice_check`). Which cost_type may/must carry which
# slice is enforced separately below (mirroring
# `cost_fact_vendor_slice_matches_cost_type`).
VALID_VENDOR_SLICES = (
    "fathom", "notion", "hubspot", "openai", "anthropic",
    "customer_io", "parallel_ai", "e2b",
)

# ADR-0033 SS1/SS4 (BF2) + ADR-0037 SS4/ADR-0038 SS3 (spec 004): cost_type ->
# the vendor_slice values it may carry. vendor_saas, llm, and now
# vendor_usage are the only vendor-sliced cost_types; every other cost_type
# must carry vendor_slice=None. This is the same split `CATEGORY_SLICES` in
# app/compute/orchestrator.py encodes; duplicated here (not imported)
# because the persistence layer must not depend on the compute layer.
VENDOR_SAAS_SLICES = ("fathom", "notion", "hubspot", "customer_io")
LLM_VENDOR_SLICES = ("openai", "anthropic")
# ADR-0037 SS4: vendor_usage's two independently-blockable slices --
# Parallel.ai (usage x published rate) and E2B (uptime x published rate).
# Neither rides a manual bill or a proxy-share denominator (F-1); see
# app/compute/vendor_usage.py (T2).
VENDOR_USAGE_SLICES = ("parallel_ai", "e2b")

VALID_STATES = ("computed", "blocked")


class CostFactValidationError(ValueError):
    pass


@dataclass(frozen=True)
class CostFactRecord:
    """One computed-or-blocked outcome for (org_id, cost_type, vendor_slice, period).

    Exactly one of (amount_usd, blocked_reason) is populated, governed by
    `state` -- this is R2's "computed XOR blocked, never neither, never
    both, never a fabricated $0.00" invariant, enforced here in Python and
    again by the database CHECK constraint as a second line of defense.
    """

    org_id: int
    cost_type: str
    period: date
    state: str
    vendor_slice: Optional[str] = None
    amount_usd: Optional[Decimal] = None
    method: Optional[str] = None
    proxy_metric: Optional[str] = None
    proxy_share: Optional[Decimal] = None
    blocked_reason: Optional[str] = None
    pool_degraded: bool = False

    def __post_init__(self) -> None:
        if self.cost_type not in VALID_COST_TYPES:
            raise CostFactValidationError(f"invalid cost_type: {self.cost_type!r}")
        if self.vendor_slice is not None and self.vendor_slice not in VALID_VENDOR_SLICES:
            raise CostFactValidationError(f"invalid vendor_slice: {self.vendor_slice!r}")

        # ADR-0033 SS1/SS4 (BF2): vendor_slice/cost_type match, generalized
        # from the old two-way XOR (only vendor_saas carries a slice) to a
        # three-way split -- vendor_saas <=> {fathom,notion,hubspot}; llm <=>
        # {openai,anthropic} (llm is now ALWAYS per-vendor-sliced, never a
        # NULL-slice aggregate row); every other cost_type <=> slice is None.
        if self.cost_type == "vendor_saas":
            if self.vendor_slice not in VENDOR_SAAS_SLICES:
                raise CostFactValidationError(
                    f"vendor_saas requires vendor_slice in {VENDOR_SAAS_SLICES}, "
                    f"got {self.vendor_slice!r}"
                )
        elif self.cost_type == "llm":
            if self.vendor_slice not in LLM_VENDOR_SLICES:
                raise CostFactValidationError(
                    f"llm requires vendor_slice in {LLM_VENDOR_SLICES}, got {self.vendor_slice!r}"
                )
        elif self.cost_type == "vendor_usage":
            # ADR-0037 SS4 (spec 004): vendor_usage is ALWAYS per-slice, like
            # llm -- mirrors the llm branch immediately above.
            if self.vendor_slice not in VENDOR_USAGE_SLICES:
                raise CostFactValidationError(
                    f"vendor_usage requires vendor_slice in {VENDOR_USAGE_SLICES}, "
                    f"got {self.vendor_slice!r}"
                )
        elif self.vendor_slice is not None:
            raise CostFactValidationError(
                f"{self.cost_type!r} must not carry a vendor_slice, got {self.vendor_slice!r}"
            )

        # ADR-0031 SS1/SS2/SS7 (BF2): grain-by-cost_type, replacing the old
        # blanket month-start assertion. vendor_saas is permanently
        # month-grain (R8, sponsor carve-out); the four daily categories
        # (llm, infra_storage, infra_shared, data_pipeline) admit any
        # calendar day -- which also includes month-start, so pre-cutover
        # month-start history for those four remains valid, unmodified (R7).
        if self.cost_type == "vendor_saas" and self.period != self.period.replace(day=1):
            raise CostFactValidationError(
                "vendor_saas period must be the first day of the month "
                f"(ADR-0003/ADR-0031 SS1): {self.period}"
            )

        if self.state not in VALID_STATES:
            raise CostFactValidationError(f"invalid state: {self.state!r}")
        if self.state == "blocked":
            if self.amount_usd is not None:
                raise CostFactValidationError("a blocked record must not carry amount_usd")
            if not self.blocked_reason:
                raise CostFactValidationError("a blocked record must carry a blocked_reason")
        else:  # computed
            if self.amount_usd is None:
                raise CostFactValidationError("a computed record must carry amount_usd")
            if self.blocked_reason:
                raise CostFactValidationError("a computed record must not carry a blocked_reason")
