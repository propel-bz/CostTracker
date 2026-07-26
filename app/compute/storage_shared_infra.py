"""T10 -- Storage + shared-infra pool compute with denominator honesty.

Traces: R2, R5, R6 (spec.md); Component C3, RK2/RK3, ADR-0004 (plan.md).

*** STATUS NOTE -- read before wiring this into anything. ***
tasks.md's own T10 entry reads "Status: BLOCKED (T2)", and T2 AC3 states verbatim: "T10 (and the
pool logic in T11/T12) does not merge until this ruling is recorded." As of this implementation,
re-confirmed by re-reading both files immediately before writing this module:
  - `specs/001-sonic-cost-dashboard/tasks.md` T2 = "Status: not started".
  - `specs/001-sonic-cost-dashboard/adr/0004-blocked-state-and-shared-pool-denominator-honesty.md`
    = "Status: proposed -- the 'degrade vs. block-whole-pool' choice REQUIRES a product-owner
    ruling", with an explicit unresolved "Open sub-decision" section.
No product-owner ruling exists. A developer/QA agent has no authority to ratify a decision-gate
ticket on the product-owner's behalf (tasks.md itself makes this point for T3: "a developer actor
has no authority to ratify a decision-gate ticket on product-owner's behalf"). This module is
therefore implemented and tested, but NOT a claim that T10's AC4 (or T2's gate) is satisfied --
see the completion report handed to qa-engineer.

This module follows the precedent T12 (`app.compute.vendor_saas`) already established for the
identical conflict (HubSpot's spend-share pool is *also* T2-gated, per T12's AC4, and T12 was
built before T2 resolved): `pool_ruling` is an explicit, required, swappable strategy parameter,
defaulted to ADR-0004's *architect-recommended* "show-but-flag" purely so this module is
exercisable/testable now -- never a silent stand-in for the actual product-owner ruling. AC4 is
verified here against BOTH strategies (forcing one org unmeasurable and checking siblings under
each), because no single ruling exists yet to verify against.

Depends on (all present and independently tested in this repo at time of writing):
  - T4 (`app.persistence.org_warehouse_map.get_active_mapping`) decides AC3 (blocked vs.
    measured) -- NEVER `SonicDB.get_storage_bytes`'s own return value, because that call
    degrades a nonexistent schema to a genuine `0` (by its own docstring: "A schema that doesn't
    exist degrades naturally to 0 here... this is a genuine, correct zero"). Using it as the
    block signal would silently conflate "no schema" with "zero bytes" -- exactly the PoC bug
    this project exists to kill, one level down. Only `org_warehouse_map`'s active-mapping state
    decides measurability here.
  - T5 (`app/db/migrations/0003_cost_fact.sql`) -- `cost_fact` shape/CHECKs mirrored below.
  - T7 (`sonic_source_adapters.SonicDB.get_storage_bytes`, `pg_total_relation_size`).
  - T14 (`app.compute.manual_totals.resolve_category_total`) -- the monthly-total presence gate
    (AC2); this module only re-words the blocked reason to match AC2's literal phrasing
    ("monthly total not supplied"), it does not re-decide presence/absence.

*** ADDENDUM (002/AC3, specs/002-azure-live-cost-source/tasks.md; plan.md C4; ADR-0030) ***
The STATUS NOTE above is historical: ADR-0004 was later ratified `accepted` (sponsor, "show-but-
flag" -- see `app.compute.data_pipeline`'s own updated STATUS NOTE for the ratification record)
and this module is live, wired into `app.compute.orchestrator`. Left verbatim here rather than
rewritten, to avoid touching text unrelated to this addendum's own change.

002/AC3 adds: `compute_storage_and_shared_infra` accepts optional `storage_bill_state=` /
`shared_bill_state=` (an injected `app.compute.azure_infra_cost.BucketBillState` per bucket, e.g.
the Azure-sourced numerator -- wired by 002/AC4, not this module). When supplied, it is used IN
PLACE OF the internal manual `_bill_state_for` call for that bucket; when omitted (the default),
the manual path runs unchanged (DG-AZ-OVERRIDE: retained-but-unwired, not deleted). `_compute_pool`
normalizes both the manual 2-tuple and an injected `BucketBillState` to one shape via
`BucketBillState.from_manual`, and now sets `degraded = bool(unmeasurable_ids) or
bill_state.numerator_degraded` -- an incomplete Azure numerator (>=1 `unavailable` line excluded)
flags `pool_degraded=true` for every in-scope computed org in the bucket, independently of the
pre-existing denominator trigger (R5; ADR-0030 s.3). The per-org byte-share arithmetic itself is
unchanged -- see tests/test_storage_shared_infra.py's `TestAC3*` classes.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Callable, Dict, Iterable, List, Optional, Tuple, Union

# R5: excluded from every cost figure and every shared-pool numerator/denominator.
# T8: single canonical source -- previously redeclared independently here (one
# of six duplicated EXCLUDED_ORG_IDS constants qa-engineer flagged); now
# imported from app.compute.org_scope so there is exactly one literal (65,
# 780) in the codebase (sonic_source_adapters.R5_EXCLUDED_ORG_IDS).
from app.compute.org_scope import R5_EXCLUDED_ORG_IDS as EXCLUDED_ORG_IDS

# AC3 (specs/002-azure-live-cost-source/tasks.md; plan.md C4; ADR-0030): the
# injected per-bucket numerator shape. `BucketBillState.from_manual` adapts
# the pre-existing manual 2-tuple (`_bill_state_for`'s return value) into
# this shape so `_compute_pool` has exactly one bill_state shape to read,
# regardless of whether it came from the manual path or an injected Azure
# `AzureBucketReportProvider.bill_state_for(...)` call (wired by AC4, not
# this module -- this module only accepts the already-built BucketBillState).
from app.compute.azure_infra_cost import BucketBillState

# The manual `_bill_state_for` path still returns this 2-tuple shape
# (unchanged, per DG-AZ-OVERRIDE -- retained-but-unwired, not deleted); the
# injected Azure path instead supplies a real `BucketBillState` directly.
ManualBillState = Tuple[str, object]

COST_TYPES = ("infra_storage", "infra_shared")

# ADR-0004 (T2) sub-decision -- status "proposed", NOT accepted as of this implementation.
# See module docstring: explicit, swappable strategies, never a silent stand-in for the
# product-owner ruling.
POOL_RULING_SHOW_BUT_FLAG = "show_but_flag"  # ADR-0004's architect recommendation
POOL_RULING_BLOCK_WHOLE_POOL = "block_whole_pool"
_VALID_POOL_RULINGS = (POOL_RULING_SHOW_BUT_FLAG, POOL_RULING_BLOCK_WHOLE_POOL)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _share_and_amount(value: Decimal, total: Decimal, bill_usd: Decimal) -> Tuple[Decimal, Decimal]:
    """Pure byte-share arithmetic (AC1), extracted so
    `app.compute.internal_org_cost`'s org 65/780 informational figures can reuse the EXACT
    same formula `_compute_pool` below applies to customer orgs, rather than re-deriving it.
    Behavior-preserving extraction -- `_compute_pool` is rewired to call this, unchanged output
    (verified by this module's existing tests, which pin these exact quantization semantics)."""
    share = (value / total) if total else Decimal("0")
    amount = (share * bill_usd).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return share.quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP), amount


@dataclass
class CostFactRow:
    """Mirrors `cost_fact` (app/db/migrations/0003_cost_fact.sql) exactly, scoped to
    cost_type in {'infra_storage', 'infra_shared'} (vendor_slice always NULL for these two,
    per the `cost_fact_vendor_slice_matches_cost_type` CHECK)."""

    org_id: str
    cost_type: str
    period: date
    state: str
    amount_usd: Optional[Decimal]
    method: Optional[str]
    proxy_metric: Optional[str]
    proxy_share: Optional[Decimal]
    blocked_reason: Optional[str]
    pool_degraded: bool
    run_id: Optional[int]
    computed_at: str
    vendor_slice: Optional[str] = None

    def __post_init__(self) -> None:
        if self.cost_type not in COST_TYPES:
            raise ValueError(f"unknown cost_type {self.cost_type!r}, expected one of {COST_TYPES}")
        if self.vendor_slice is not None:
            raise ValueError(
                "CHECK cost_fact_vendor_slice_matches_cost_type violated: vendor_slice must be "
                f"NULL for cost_type={self.cost_type!r}, got {self.vendor_slice!r}"
            )
        if self.state not in ("computed", "blocked"):
            raise ValueError(f"unknown state {self.state!r}")
        is_blocked = self.state == "blocked"
        if is_blocked != (self.amount_usd is None):
            raise ValueError(
                "CHECK cost_fact_blocked_amount_null violated: "
                f"org={self.org_id} cost_type={self.cost_type} state={self.state!r} "
                f"amount_usd={self.amount_usd!r}"
            )
        if is_blocked != bool(self.blocked_reason):
            raise ValueError(
                "CHECK cost_fact_blocked_reason_null violated: "
                f"org={self.org_id} cost_type={self.cost_type} state={self.state!r} "
                f"blocked_reason={self.blocked_reason!r}"
            )


# --------------------------------------------------------------------------
# AC3: org_warehouse_map read -- decides measurable vs. Blocked. Never
# SonicDB.get_storage_bytes's own return value (see module docstring).
# --------------------------------------------------------------------------

def resolve_storage_metric(
    conn, sonic_db, in_scope_org_ids: Iterable[str], *, apply_r5_exclusion: bool = True
) -> Tuple[Dict[str, Decimal], Dict[str, str]]:
    """Returns ({org_id: storage_bytes}, {org_id: unmeasurable_reason}).

    An org_id appears in exactly one of the two dicts (never both, never neither), mirroring
    the cell-level computed-or-blocked invariant (R2) one level down in the denominator inputs.

    `apply_r5_exclusion=False` (informational-org feature, added for org 65/780's own
    "what would this org cost" figure, see `app.compute.internal_org_cost`) skips the R5
    filter entirely so the two normally-excluded orgs' own bytes can be resolved through this
    SAME measurability logic (org_warehouse_map presence/schema/read-failure), rather than
    re-deriving it. Defaults to `True` (unchanged behavior for every existing caller).
    """
    from app.persistence.org_warehouse_map import get_active_mapping

    if apply_r5_exclusion:
        scoped = sorted({str(oid) for oid in in_scope_org_ids if str(oid) not in EXCLUDED_ORG_IDS})
    else:
        scoped = sorted({str(oid) for oid in in_scope_org_ids})
    metric_by_org: Dict[str, Decimal] = {}
    unmeasurable: Dict[str, str] = {}

    for oid in scoped:
        mapping = get_active_mapping(conn, int(oid))
        if mapping is None:
            unmeasurable[oid] = (
                f"org {oid} has no active org_warehouse_map row (T4 AC4) -- not yet verified, "
                "cannot compute storage/shared-infra"
            )
            continue
        if mapping.warehouse_schema is None:
            unmeasurable[oid] = (
                f"org {oid} verified with no warehouse schema (RK3 / T4 AC2 no-schema state) -- "
                "storage/shared-infra unmeasurable"
            )
            continue
        try:
            metric_by_org[oid] = Decimal(sonic_db.get_storage_bytes(mapping.warehouse_schema))
        except Exception as exc:  # noqa: BLE001 -- isolate this org's fetch failure only (R4)
            unmeasurable[oid] = (
                f"storage byte read failed for org {oid} schema {mapping.warehouse_schema!r}: {exc}"
            )

    return metric_by_org, unmeasurable


# --------------------------------------------------------------------------
# AC2: monthly-total presence gate, worded to match AC2's literal phrasing
# ("monthly total not supplied"). Presence/absence decision itself belongs
# to T14's resolve_category_total -- this only re-words the reason text.
# --------------------------------------------------------------------------

def _bill_state_for(conn, cost_type: str, period: date) -> Tuple[str, object]:
    from app.compute.manual_totals import resolve_category_total

    outcome, value = resolve_category_total(conn, cost_type, None, period)
    if outcome == "blocked":
        return (
            "blocked",
            f"monthly total not supplied for {cost_type} / {period.isoformat()}",
        )
    return (outcome, value)


# --------------------------------------------------------------------------
# Shared pool-compute engine (AC1, AC4). One in-scope org set, one cost_type,
# one period: every org ends up in exactly one of the returned rows' state
# in {'computed', 'blocked'} -- never neither, never both (R2/AC1).
# --------------------------------------------------------------------------

def _compute_pool(
    *,
    cost_type: str,
    period: date,
    metric_by_org: Dict[str, Decimal],
    unmeasurable: Dict[str, str],
    in_scope_org_ids: Iterable[str],
    bill_state: Union[ManualBillState, BucketBillState],
    run_id: Optional[int],
    pool_ruling: str,
    now_fn: Callable[[], str],
) -> List[CostFactRow]:
    if pool_ruling not in _VALID_POOL_RULINGS:
        raise ValueError(f"pool_ruling must be one of {_VALID_POOL_RULINGS}, got {pool_ruling!r}")

    # AC3 (plan.md C4): normalize both the manual 2-tuple and an injected
    # BucketBillState (e.g. Azure-sourced) into one shape here, so everything
    # below reads `bill_state` as a `BucketBillState` regardless of caller.
    if not isinstance(bill_state, BucketBillState):
        bill_state = BucketBillState.from_manual(bill_state)

    scoped = sorted({str(oid) for oid in in_scope_org_ids if str(oid) not in EXCLUDED_ORG_IDS})
    computed_at = now_fn()

    def _blocked_row(oid: str, reason: str, degraded: bool = False) -> CostFactRow:
        return CostFactRow(
            org_id=oid, cost_type=cost_type, period=period, state="blocked",
            amount_usd=None, method=None, proxy_metric="storage_bytes", proxy_share=None,
            blocked_reason=reason, pool_degraded=degraded, run_id=run_id, computed_at=computed_at,
        )

    # AC2: absent monthly total / blocked numerator (R7: creds/API failure on
    # the injected Azure path) -> every affected org's cell Blocked, not
    # $0/omitted. Isolated to this bucket only -- the sibling category's own
    # independent bill_state is unaffected (AC3 criterion 3).
    if bill_state.outcome == "blocked":
        return [_blocked_row(oid, str(bill_state.note)) for oid in scoped]
    bill_usd = Decimal(bill_state.amount_usd)

    unmeasurable_ids = sorted(set(unmeasurable) & set(scoped))

    # AC4, block-whole-pool branch.
    if unmeasurable_ids and pool_ruling == POOL_RULING_BLOCK_WHOLE_POOL:
        reason = (
            f"{cost_type} pool blocked for {period.isoformat()}: unmeasurable org(s) "
            f"{', '.join(unmeasurable_ids)} (ADR-0004 block-whole-pool ruling; T2 status=proposed, "
            "not yet ratified by product-owner)"
        )
        return [_blocked_row(oid, reason) for oid in scoped]

    # AC4, show-but-flag branch (default): siblings compute on the partial denominator with
    # pool_degraded=True; the unmeasurable org(s) are individually Blocked (AC3).
    # AC3/R5/ADR-0030 s.3 extension: an incomplete Azure NUMERATOR (>=1 `unavailable` line
    # excluded from the bill total) also sets pool_degraded=true for every in-scope computed
    # org in this bucket, independently of -- and in addition to -- the denominator trigger
    # above (either condition alone sets the flag; this is an "or", not a replacement).
    degraded = bool(unmeasurable_ids) or bill_state.numerator_degraded
    measured = {oid: metric_by_org[oid] for oid in scoped if oid not in unmeasurable_ids}
    total = sum(measured.values()) if measured else Decimal("0")

    rows: List[CostFactRow] = []
    for oid in unmeasurable_ids:
        rows.append(_blocked_row(oid, unmeasurable[oid]))
    for oid, value in measured.items():
        # AC1: org_bytes / total_bytes(measurable) x bill. A pool whose measured total is
        # genuinely 0 (every measured org has 0 bytes) is a real, measured zero -- computed at
        # $0.00, never blocked (R2's "measured zero is distinct from Blocked").
        share, amount = _share_and_amount(value, total, bill_usd)
        rows.append(CostFactRow(
            org_id=oid, cost_type=cost_type, period=period, state="computed",
            amount_usd=amount, method="byte-share", proxy_metric="storage_bytes",
            proxy_share=share,
            blocked_reason=None, pool_degraded=degraded, run_id=run_id, computed_at=computed_at,
        ))
    return rows


# --------------------------------------------------------------------------
# Public per-category compute entry points.
# --------------------------------------------------------------------------

def compute_storage_slice(
    period: date,
    in_scope_org_ids: Iterable[str],
    metric_by_org: Dict[str, Decimal],
    unmeasurable: Dict[str, str],
    bill_state: Union[ManualBillState, BucketBillState],
    run_id: Optional[int] = None,
    *,
    pool_ruling: str = POOL_RULING_SHOW_BUT_FLAG,
    now_fn: Callable[[], str] = _utc_now_iso,
) -> List[CostFactRow]:
    return _compute_pool(
        cost_type="infra_storage", period=period, metric_by_org=metric_by_org,
        unmeasurable=unmeasurable, in_scope_org_ids=in_scope_org_ids, bill_state=bill_state,
        run_id=run_id, pool_ruling=pool_ruling, now_fn=now_fn,
    )


def compute_shared_infra_slice(
    period: date,
    in_scope_org_ids: Iterable[str],
    metric_by_org: Dict[str, Decimal],
    unmeasurable: Dict[str, str],
    bill_state: Union[ManualBillState, BucketBillState],
    run_id: Optional[int] = None,
    *,
    pool_ruling: str = POOL_RULING_SHOW_BUT_FLAG,
    now_fn: Callable[[], str] = _utc_now_iso,
) -> List[CostFactRow]:
    """AC1: 'shared-infra uses the same byte ratio x shared-infra bill' -- same
    metric_by_org/unmeasurable inputs as compute_storage_slice, only the bill and cost_type
    differ, so callers pass the identical resolve_storage_metric() output to both."""
    return _compute_pool(
        cost_type="infra_shared", period=period, metric_by_org=metric_by_org,
        unmeasurable=unmeasurable, in_scope_org_ids=in_scope_org_ids, bill_state=bill_state,
        run_id=run_id, pool_ruling=pool_ruling, now_fn=now_fn,
    )


def compute_storage_and_shared_infra(
    conn,
    sonic_db,
    period: date,
    in_scope_org_ids: Iterable[str],
    run_id: Optional[int] = None,
    *,
    pool_ruling: str = POOL_RULING_SHOW_BUT_FLAG,
    storage_bill_state: Optional[BucketBillState] = None,
    shared_bill_state: Optional[BucketBillState] = None,
    result_sink: Optional[Dict[str, object]] = None,
) -> List[CostFactRow]:
    """Top-level T10 entry point, intended to be called by T13's per-cell orchestrator loop
    (which owns run_id/job_run and persistence via T15 -- not built at time of writing).

    Wires T4's real org_warehouse_map reader, T7's real SonicDB.get_storage_bytes, and T14's
    real manual-bill gate together, exactly mirroring the pattern T12's
    `compute_vendor_saas_slices` already established for the same class of problem.

    AC3 (specs/002-azure-live-cost-source/tasks.md; plan.md C4): `storage_bill_state` /
    `shared_bill_state` accept an injected per-bucket `BucketBillState` (the Azure-sourced
    numerator, e.g. from `AzureBucketReportProvider.bill_state_for(period, "infra_storage")` --
    wired by AC4, not this module). When supplied, the injected state is used IN PLACE OF the
    internal manual `_bill_state_for` call for that bucket -- the manual path is skipped
    entirely for that bucket, not merely overridden after being computed. When omitted
    (`None`, the default), this function falls back to the pre-existing manual
    `_bill_state_for` lookup unchanged (DG-AZ-OVERRIDE: manual mechanism retained-but-unwired,
    never deleted -- still exercised whenever no injected state is passed, e.g. by every
    pre-existing test in this file that does not pass these new keyword args).

    `result_sink` (informational-org wiring ticket, mirrors `_llm_cell_producer`'s
    `result_sink`/`azure_provider`'s memoized-report pattern elsewhere in this repo): when
    supplied, populated with this call's already-resolved `metric_by_org` (the customer-facing
    measured-bytes dict, BEFORE either slice's own per-cost-type unmeasurable-org filtering) and
    both buckets' already-resolved `storage_bill_state`/`shared_bill_state`, so a caller
    (`app.compute.orchestrator`) can feed `app.compute.internal_org_cost.
    compute_storage_shared_infra_informational_records` the SAME real bill/measurement data this
    call already resolved -- without a second `SonicDB.get_storage_bytes`/Azure call for the
    customer-facing side of the data. Never used to change any customer-facing row below.
    """
    computed_at = _utc_now_iso()
    metric_by_org, unmeasurable = resolve_storage_metric(conn, sonic_db, in_scope_org_ids)
    if storage_bill_state is None:
        storage_bill_state = _bill_state_for(conn, "infra_storage", period)
    if shared_bill_state is None:
        shared_bill_state = _bill_state_for(conn, "infra_shared", period)

    if result_sink is not None:
        result_sink["metric_by_org"] = metric_by_org
        result_sink["storage_bill_state"] = storage_bill_state
        result_sink["shared_bill_state"] = shared_bill_state

    rows: List[CostFactRow] = []
    rows += compute_storage_slice(
        period, in_scope_org_ids, metric_by_org, unmeasurable, storage_bill_state, run_id,
        pool_ruling=pool_ruling, now_fn=lambda: computed_at,
    )
    rows += compute_shared_infra_slice(
        period, in_scope_org_ids, metric_by_org, unmeasurable, shared_bill_state, run_id,
        pool_ruling=pool_ruling, now_fn=lambda: computed_at,
    )
    return rows


# --------------------------------------------------------------------------
# C7 AC3 (RK-DUP-UPSERT, ADR-0011 Sec.2) -- this module used to also define
# `upsert_storage_shared_infra_facts`, a direct `INSERT INTO cost_fact ...
# ON CONFLICT` writer. It was DEAD CODE: `compute_storage_and_shared_infra`
# above (this module's only real entry point, wired into
# `app.compute.orchestrator._storage_shared_infra_cell_producer`) has always
# only ever RETURNED `CostFactRow`s -- it never called the upsert function
# itself, and grep confirmed no other app/worker code called it either (only
# this module's own now-removed test). The orchestrator's caller
# (`app.persistence.job_run.run_job`) persists the returned records through
# `app.persistence.cost_fact.upsert_cost_facts`, the sole writer ADR-0011
# requires. Removed rather than left unreachable, so "INSERT INTO cost_fact"
# greps to exactly one module (app/persistence/cost_fact.py) as C7 AC3
# requires -- see that ticket's completion report.
# --------------------------------------------------------------------------
