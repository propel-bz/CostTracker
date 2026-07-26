"""T11 -- Data-pipeline compute (row-count share).

Traces: R2, R4, R6 (spec.md); Component C3, RK2 (plan.md).

*** STATUS NOTE (superseded 2026-07-19 by C4 -- see below; original text retained for the
historical record) ***
tasks.md's own T11 entry originally read "Status: BLOCKED (T2)", citing T2's status entry: "T10,
T11 (pool logic), T13, T24, T29 correctly remain BLOCKED until that happens -- do not merge pool
logic based on the architect's recommendation alone," and ADR-0004 as `Status: proposed` with an
open sub-decision. **That gate is now closed: ADR-0004 is `accepted` (ratified by sponsor
2026-07-18, "show-but-flag"), ADR-0012 is `accepted` (DG-ZERO-BILL RESOLVED -- the shipped
`total == 0` -> Computed-$0.00 branch stays, not Block), and ADR-0011 is `accepted` (orchestrator
is the sole `cost_fact` writer; pool modules must be wired into `build_default_cells`). Per
ADR-0011 and C4 (tasks.md), this module's `compute_data_pipeline_for_period` is now wired into
`app/compute/orchestrator.py::build_default_cells`, replacing the `NotYetImplementedCategory`
placeholder for `data_pipeline` -- this module is live, load-bearing production code as of C4, not
a standalone, unwired implementation awaiting a ruling.** The `pool_ruling` parameter and its
`show_but_flag` default (below) are retained unchanged -- they were already ADR-0004's ratified
answer, this note only corrects the stale "not yet ratified" framing around them.

AC4 reads "denominator honesty follows the same T2 ruling as T10." T10
(`app.compute.storage_shared_infra`) already exists in this repo and resolves the identical
conflict by making `pool_ruling` an explicit, swappable strategy parameter defaulted to
ADR-0004's *architect-recommended* "show-but-flag" -- never a silent stand-in for the actual
product-owner ruling, and verified against BOTH strategies since no single ruling exists yet to
verify against. This module follows that exact precedent (matching T10 literally, per AC4's own
wording), rather than inventing a different, stricter default that would make T11 diverge from
its explicitly-named twin.

T11's other three acceptance criteria are per-cell decisions that do not require the T2 ruling at
all (ADR-0004's own wording scopes the ruling to "when any in-scope org's proxy metric for a pool
is unmeasurable" -- not to the ticket as a whole), and are implemented in full below, wired to
real, already-existing sibling tickets (not stubs):

  - AC1 (row-count-share formula) -- `_share_rows`, applied inside
    `compute_data_pipeline_cost_facts`.
  - AC2 (an org whose schema lacks `reporting_ingestion_runs`, or has no verified warehouse
    schema at all, is Blocked and excluded from the denominator, never counted as 0 rows) --
    `resolve_org_row_counts`, wired to T7's real
    `sonic_source_adapters.SonicDB.get_ingested_rows` / `IngestionTableAbsent`, and T4's real
    `app.persistence.org_warehouse_map.get_active_mapping`. This is a genuinely different
    measurability signal than T10's: T10's `get_storage_bytes` degrades a nonexistent schema to a
    correct `0` at the `pg_catalog` level, but `get_ingested_rows` raises `IngestionTableAbsent`
    for a schema that exists but lacks the table -- exactly the distinct, catchable signal T7 AC2
    built for T11 to consume.
  - AC3 (absent monthly pipeline total blocks every affected org, not $0) -- wired to T14's real
    `app.compute.manual_totals.resolve_category_total` for `cost_type='data_pipeline'`, reworded
    to AC3's literal "not $0" framing (mirrors T10's `_bill_state_for`).

*** ADDENDUM (002/AC3, specs/002-azure-live-cost-source/tasks.md; plan.md C4; ADR-0030) ***
Note: this file's own "C4" above refers to 001's tasks.md C4 (orchestrator wiring) -- a
DIFFERENT C4 than 002/AC3's plan.md C4 cited here; not the same component.

002/AC3 adds: `compute_data_pipeline_for_period` accepts an optional `pipeline_bill_state=` (an
injected `app.compute.azure_infra_cost.BucketBillState` -- the Azure-sourced numerator, wired by
002/AC4, not this module). When supplied, it is used IN PLACE OF the internal manual
`_bill_state_for` call; when omitted (the default), the manual path runs unchanged
(DG-AZ-OVERRIDE: retained-but-unwired, not deleted). `compute_data_pipeline_cost_facts`
normalizes both the manual 2-tuple and an injected `BucketBillState` to one shape via
`BucketBillState.from_manual`, and now sets `degraded = bool(unmeasurable_reasons) or
bill_state.numerator_degraded` -- an incomplete Azure numerator (>=1 `unavailable` line excluded)
flags `pool_degraded=true` for every in-scope computed org, independently of the pre-existing
denominator trigger (R5; ADR-0030 s.3). The per-org row-count-share arithmetic itself is
unchanged -- see tests/test_data_pipeline.py's `TestAC3*` classes.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Callable, Dict, Iterable, List, Optional, Tuple, Union

from sonic_source_adapters import IngestionTableAbsent

# R5: excluded from every cost figure and every shared-pool numerator/denominator.
# T8: single canonical source -- previously redeclared independently here (one
# of six duplicated EXCLUDED_ORG_IDS constants qa-engineer flagged); now
# imported from app.compute.org_scope so there is exactly one literal (65,
# 780) in the codebase (sonic_source_adapters.R5_EXCLUDED_ORG_IDS).
from app.compute.org_scope import R5_EXCLUDED_ORG_IDS as EXCLUDED_ORG_IDS

# AC3 (specs/002-azure-live-cost-source/tasks.md; plan.md C4; ADR-0030): the
# injected per-bucket numerator shape. `BucketBillState.from_manual` adapts
# the pre-existing manual 2-tuple (`_bill_state_for`'s return value) into
# this shape so the pool-compute engine below has exactly one bill_state
# shape to read, regardless of whether it came from the manual path or an
# injected Azure `AzureBucketReportProvider.bill_state_for(...)` call (wired
# by AC4, not this module -- this module only accepts the already-built
# BucketBillState).
from app.compute.azure_infra_cost import BucketBillState

# The manual `_bill_state_for` path still returns this 2-tuple shape
# (unchanged, per DG-AZ-OVERRIDE -- retained-but-unwired, not deleted); the
# injected Azure path instead supplies a real `BucketBillState` directly.
ManualBillState = Tuple[str, object]

# ADR-0004 -- status `accepted` (ratified by sponsor 2026-07-18, "show-but-flag";
# see specs/001-sonic-cost-dashboard/adr/0004-...md and the module docstring's
# "STATUS NOTE"). Kept as an explicit, swappable strategy parameter (rather than
# inlining the ruling) mirroring T10 (app.compute.storage_shared_infra) exactly.
POOL_RULING_SHOW_BUT_FLAG = "show_but_flag"  # ADR-0004's architect recommendation
POOL_RULING_BLOCK_WHOLE_POOL = "block_whole_pool"
_VALID_POOL_RULINGS = (POOL_RULING_SHOW_BUT_FLAG, POOL_RULING_BLOCK_WHOLE_POOL)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


# --------------------------------------------------------------------------
# Result shape -- mirrors cost_fact (app/db/migrations/0003_cost_fact.sql)
# exactly, scoped to cost_type='data_pipeline' (vendor_slice is always NULL
# for this cost_type per that table's own CHECK).
# --------------------------------------------------------------------------

@dataclass
class DataPipelineCostFact:
    org_id: str
    period: date
    state: str  # "computed" | "blocked" -- never anything else (R2/SC2)
    amount_usd: Optional[Decimal]
    method: Optional[str]
    proxy_metric: Optional[str]
    proxy_share: Optional[Decimal]
    blocked_reason: Optional[str]
    pool_degraded: bool
    run_id: Optional[int]
    computed_at: str
    cost_type: str = "data_pipeline"
    vendor_slice: Optional[str] = None

    def __post_init__(self) -> None:
        if self.state not in ("computed", "blocked"):
            raise ValueError(f"unknown state {self.state!r}")
        is_blocked = self.state == "blocked"
        # Mirrors cost_fact_blocked_amount_null CHECK.
        if is_blocked != (self.amount_usd is None):
            raise ValueError(
                "CHECK cost_fact_blocked_amount_null violated: "
                f"org={self.org_id} state={self.state!r} amount_usd={self.amount_usd!r}"
            )
        # Mirrors cost_fact_blocked_reason_null CHECK.
        if is_blocked != bool(self.blocked_reason):
            raise ValueError(
                "CHECK cost_fact_blocked_reason_null violated: "
                f"org={self.org_id} state={self.state!r} blocked_reason={self.blocked_reason!r}"
            )


# --------------------------------------------------------------------------
# AC2 -- row-count measurement + per-org denominator-protection blocking.
# `mapping_for_org` / `get_ingested_rows` are injected so this is testable
# without a live Sonic/app-db connection (mirrors the resolver-injection
# convention in app.compute.llm_cost / app.compute.vendor_saas).
# --------------------------------------------------------------------------

def resolve_org_row_counts(
    in_scope_org_ids: Iterable[str],
    period_ym: str,
    mapping_for_org: Callable[[str], Optional[object]],
    get_ingested_rows: Callable[[str, str], int],
    *,
    apply_r5_exclusion: bool = True,
    get_activity_proxy_rows: Optional[Callable[[str], int]] = None,
    activity_proxy_sink: Optional[Dict[str, str]] = None,
) -> Tuple[Dict[str, Decimal], Dict[str, str]]:
    """Returns ({org_id: row_count} for measurable orgs, {org_id: reason}
    for orgs excluded from the denominator).

    AC2's core: an org is excluded from the *measured* dict -- never given a
    0 -- whenever its row count genuinely cannot be determined, whether
    because:
      (a) it has no `org_warehouse_map` row at all yet (a T4 data-integrity
          gap for an in-scope org -- `mapping_for_org` returns None);
      (b) T4 verified it has NO warehouse schema (`mapping.warehouse_schema
          is None`); or
      (c) it has a mapped schema, but that schema's
          `reporting_ingestion_runs` table doesn't exist
          (`IngestionTableAbsent`, T7 AC2) -- UNLESS `get_activity_proxy_rows`
          resolves a genuine positive activity-proxy fallback for it (ADR-0036,
          see below).

    A genuine zero -- the table exists and summed to 0 rows this period -- IS
    included in the measured dict as `Decimal("0")`, and is a real computed
    zero, never a blocked cell.

    `apply_r5_exclusion=False` (informational-org feature, added for org 65/780's own
    "what would this org cost" figure, see `app.compute.internal_org_cost`) skips the R5
    filter so the two normally-excluded orgs' own row counts can be resolved through this SAME
    measurability logic, rather than re-deriving it. Defaults to `True` (unchanged behavior).

    `get_activity_proxy_rows` (ADR-0036): optional fallback, invoked ONLY for
    case (c) above -- a schema that genuinely exists
    (`mapping.warehouse_schema is not None`) but whose
    `reporting_ingestion_runs` table is absent. NEVER invoked for case (a) or
    (b) (no mapping row, or a verified no-schema state) -- there is no schema
    to query activity against in either of those cases, so full exclusion is
    unchanged. When supplied and the schema shows at least one table with
    `n_tup_ins + n_tup_upd + n_tup_del > 0` (a real Sonic
    `pg_stat_user_tables` signal, no extension required), that sum is used AS
    the org's row-count-equivalent instead of excluding the org from the
    denominator. If the schema shows zero activity everywhere, the org stays
    excluded (never fabricates a nonzero signal). Omitting this argument (the
    default, `None`) reproduces the exact prior behavior -- full exclusion for
    every case-(c) org, unchanged.

    `activity_proxy_sink` (optional, mirrors this module's `result_sink`
    convention): when supplied, populated with `{org_id: note}` for every org
    whose measured row count came from the activity-proxy fallback rather
    than a genuine `reporting_ingestion_runs` read, so a caller can label
    those cost_fact rows' `proxy_metric` distinctly (see
    `compute_data_pipeline_cost_facts`).
    """
    if apply_r5_exclusion:
        scoped = sorted({str(oid) for oid in in_scope_org_ids if str(oid) not in EXCLUDED_ORG_IDS})
    else:
        scoped = sorted({str(oid) for oid in in_scope_org_ids})
    measured: Dict[str, Decimal] = {}
    blocked_reasons: Dict[str, str] = {}

    for oid in scoped:
        mapping = mapping_for_org(oid)
        if mapping is None:
            blocked_reasons[oid] = (
                f"org {oid} has no org_warehouse_map entry (not yet verified, T4 AC2 gap) "
                f"-- cannot compute data-pipeline row share, excluded from denominator"
            )
            continue
        schema_name = getattr(mapping, "warehouse_schema", None)
        if schema_name is None:
            blocked_reasons[oid] = (
                f"org {oid} has a verified 'no warehouse schema' state in org_warehouse_map "
                f"-- cannot compute data-pipeline row share, excluded from denominator"
            )
            continue
        try:
            rows = get_ingested_rows(schema_name, period_ym)
        except IngestionTableAbsent as exc:
            if get_activity_proxy_rows is not None:
                activity_sum = get_activity_proxy_rows(schema_name)
                if activity_sum > 0:
                    measured[oid] = Decimal(activity_sum)
                    if activity_proxy_sink is not None:
                        activity_proxy_sink[oid] = (
                            f"{schema_name}.reporting_ingestion_runs absent for org {oid}; "
                            f"substituted pg_stat_user_tables activity sum "
                            f"(n_tup_ins+n_tup_upd+n_tup_del={activity_sum}) as the "
                            f"row-share proxy signal instead of excluding the org (ADR-0036)"
                        )
                    continue
                blocked_reasons[oid] = (
                    f"{schema_name}.reporting_ingestion_runs does not exist for org {oid}, and "
                    f"pg_stat_user_tables shows zero activity across every table in that schema "
                    f"-- excluded from denominator, not counted as 0 rows ({exc})"
                )
                continue
            blocked_reasons[oid] = (
                f"{schema_name}.reporting_ingestion_runs does not exist for org {oid} "
                f"-- excluded from denominator, not counted as 0 rows ({exc})"
            )
            continue
        measured[oid] = Decimal(rows)

    return measured, blocked_reasons


# --------------------------------------------------------------------------
# AC1 -- pure row-count-share arithmetic.
# --------------------------------------------------------------------------

def _row_share_and_amount(rows: Decimal, total: Decimal, bill_usd: Decimal) -> Tuple[Decimal, Decimal]:
    """Pure row-count-share arithmetic (AC1), extracted so
    `app.compute.internal_org_cost`'s org 65/780 informational figures can reuse the EXACT same
    formula `_share_rows` below applies to customer orgs, rather than re-deriving it.
    Behavior-preserving extraction -- `_share_rows` is rewired to call this, unchanged output."""
    share = (rows / total) if total else Decimal("0")
    amount = (share * bill_usd).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return share.quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP), amount


def _share_rows(
    measured: Dict[str, Decimal], bill_usd: Decimal
) -> Dict[str, Tuple[Decimal, Decimal]]:
    """{org_id: (proxy_share, amount_usd)}. `total == 0` (every measured org
    genuinely ingested 0 rows this period) yields share=0/amount=$0.00 for
    every measured org -- a real measured zero, never a Blocked cell."""
    total = sum(measured.values()) if measured else Decimal("0")
    out: Dict[str, Tuple[Decimal, Decimal]] = {}
    for oid, rows in measured.items():
        out[oid] = _row_share_and_amount(rows, total, bill_usd)
    return out


# --------------------------------------------------------------------------
# Top-level compute entry point -- AC1-AC4.
# --------------------------------------------------------------------------

def _bill_state_for(conn, period: date) -> Tuple[str, object]:
    """AC3's presence/absence gate, reworded to AC3's literal "absent
    monthly pipeline total ... blocked with reason" phrasing. Presence/
    absence itself is decided entirely by T14's `resolve_category_total`;
    this only rewords the reason text (mirrors T10's `_bill_state_for`)."""
    from app.compute.manual_totals import resolve_category_total

    outcome, value = resolve_category_total(conn, "data_pipeline", None, period)
    if outcome == "blocked":
        return ("blocked", f"monthly pipeline total not supplied for data_pipeline / {period.isoformat()}")
    return (outcome, value)


def compute_data_pipeline_cost_facts(
    *,
    period: date,
    period_ym: str,
    in_scope_org_ids: Iterable[str],
    mapping_for_org: Callable[[str], Optional[object]],
    get_ingested_rows: Callable[[str, str], int],
    bill_state: Union[ManualBillState, BucketBillState],
    run_id: Optional[int] = None,
    pool_ruling: str = POOL_RULING_SHOW_BUT_FLAG,
    now_fn: Callable[[], str] = _utc_now_iso,
    result_sink: Optional[Dict[str, object]] = None,
    get_activity_proxy_rows: Optional[Callable[[str], int]] = None,
) -> List[DataPipelineCostFact]:
    """Implements T11 AC1-AC4.

    `bill_state` is either T14's `resolve_category_total(conn, 'data_pipeline', None, period)`
    return value (or `_bill_state_for`'s reworded form) -- `("computed", Decimal)` or
    `("blocked", reason)` -- or, per AC3 (specs/002-azure-live-cost-source/tasks.md; plan.md
    C4), an already-built `BucketBillState` (the injected Azure-sourced numerator). Both shapes
    are normalized to `BucketBillState` immediately below, via `BucketBillState.from_manual` for
    the 2-tuple case, so every check past that point reads one shape regardless of source.
    `pool_ruling` mirrors T10's default (`POOL_RULING_SHOW_BUT_FLAG`) -- see module docstring for
    why this is NOT a claim that AC4/T2 is resolved.

    `result_sink` (informational-org wiring ticket): when supplied, populated with this call's
    already-normalized `bill_state` (always, even on the blocked-bill-state early return below)
    and, once resolved, the customer-facing `measured` row-count dict -- so a caller
    (`app.compute.orchestrator`) can feed `app.compute.internal_org_cost.
    compute_data_pipeline_informational_records` the SAME real bill/measurement data this call
    already resolved, without a second `SonicDB.get_ingested_rows`/manual-bill read for the
    customer-facing side. Never used to change any customer-facing row below.

    `get_activity_proxy_rows` (ADR-0036): forwarded to `resolve_org_row_counts` unchanged --
    see that function's docstring. Any org whose measured row count came from this fallback
    (rather than a genuine `reporting_ingestion_runs` read) is persisted with
    `proxy_metric="activity_proxy_row_equivalent"` instead of `"row_count"`, so the distinction
    is visible in `cost_fact` itself, not just in an in-memory reason string. Omitting this
    (the default, `None`) reproduces prior behavior exactly.
    """
    if pool_ruling not in _VALID_POOL_RULINGS:
        raise ValueError(f"pool_ruling must be one of {_VALID_POOL_RULINGS}, got {pool_ruling!r}")

    if not isinstance(bill_state, BucketBillState):
        bill_state = BucketBillState.from_manual(bill_state)

    if result_sink is not None:
        result_sink["bill_state"] = bill_state

    scoped = sorted({str(oid) for oid in in_scope_org_ids if str(oid) not in EXCLUDED_ORG_IDS})
    computed_at = now_fn()

    def _blocked_row(oid: str, reason: str, degraded: bool = False) -> DataPipelineCostFact:
        return DataPipelineCostFact(
            org_id=oid, period=period, state="blocked", amount_usd=None,
            method=None, proxy_metric="row_count", proxy_share=None,
            blocked_reason=reason, pool_degraded=degraded, run_id=run_id,
            computed_at=computed_at,
        )

    # AC3: presence/absence of the manual monthly total (T14), or a blocked
    # injected Azure numerator (R7: creds/API failure), gates the whole pool
    # for the period -- an absent/blocked total blocks every affected
    # (in-scope) org, never $0, never silently omitted. Isolated to this
    # bucket only -- a sibling category's own independent bill_state is
    # unaffected (AC3 criterion 3).
    if bill_state.outcome == "blocked":
        return [_blocked_row(oid, str(bill_state.note)) for oid in scoped]
    bill_usd = Decimal(bill_state.amount_usd)

    # AC2: resolve measured row counts; unmeasurable orgs never enter the denominator.
    # ADR-0036: activity_proxy_notes collects which orgs (if any) were measured via the
    # pg_stat_user_tables fallback rather than a genuine reporting_ingestion_runs read.
    activity_proxy_notes: Dict[str, str] = {}
    measured, unmeasurable_reasons = resolve_org_row_counts(
        scoped, period_ym, mapping_for_org, get_ingested_rows,
        get_activity_proxy_rows=get_activity_proxy_rows,
        activity_proxy_sink=activity_proxy_notes,
    )
    if result_sink is not None:
        result_sink["measured"] = measured

    # AC4, block-whole-pool branch.
    if unmeasurable_reasons and pool_ruling == POOL_RULING_BLOCK_WHOLE_POOL:
        reason = (
            f"data-pipeline pool blocked for {period.isoformat()}: unmeasurable org(s) "
            f"{', '.join(sorted(unmeasurable_reasons))} (ADR-0004 block-whole-pool ruling; "
            "T2 status=proposed, not yet ratified by product-owner)"
        )
        return [_blocked_row(oid, reason) for oid in scoped]

    # AC4, show-but-flag branch (default): siblings compute on the partial
    # denominator with pool_degraded=True; unmeasurable org(s) individually
    # Blocked (AC2).
    # AC3/R5/ADR-0030 s.3 extension: an incomplete Azure NUMERATOR (>=1
    # `unavailable` line excluded from the bill total) also sets
    # pool_degraded=true for every in-scope computed org in this bucket,
    # independently of -- and in addition to -- the denominator trigger above
    # (either condition alone sets the flag; this is an "or", not a
    # replacement).
    degraded = bool(unmeasurable_reasons) or bill_state.numerator_degraded
    rows: List[DataPipelineCostFact] = [
        _blocked_row(oid, reason) for oid, reason in unmeasurable_reasons.items()
    ]
    for oid, (share, amount) in _share_rows(measured, bill_usd).items():
        # ADR-0036: an org measured via the pg_stat_user_tables activity-proxy fallback is
        # persisted with a distinct proxy_metric so this substitution is visible in cost_fact
        # itself, not just in the in-memory activity_proxy_notes reason string.
        proxy_metric = "activity_proxy_row_equivalent" if oid in activity_proxy_notes else "row_count"
        rows.append(DataPipelineCostFact(
            org_id=oid, period=period, state="computed", amount_usd=amount,
            method="row-count-share", proxy_metric=proxy_metric, proxy_share=share,
            blocked_reason=None, pool_degraded=degraded, run_id=run_id,
            computed_at=computed_at,
        ))
    return rows


def compute_data_pipeline_for_period(
    conn,
    sonic_db,
    period: date,
    in_scope_org_ids: Iterable[str],
    run_id: Optional[int] = None,
    *,
    pool_ruling: str = POOL_RULING_SHOW_BUT_FLAG,
    pipeline_bill_state: Optional[BucketBillState] = None,
    result_sink: Optional[Dict[str, object]] = None,
) -> List[DataPipelineCostFact]:
    """Top-level T11 entry point wiring T14's real manual-bill gate
    (`resolve_category_total` via `_bill_state_for`), T4's real
    `org_warehouse_map` lookup (`get_active_mapping`), and T7's real
    `SonicDB.get_ingested_rows` together -- mirrors T10's
    `compute_storage_and_shared_infra` pattern. Intended for a future T13
    orchestrator to call once per period; T13 was not built at the time of
    this implementation, so nothing calls this in a production path yet.

    ADR-0036 (DISABLED, correction ticket 2026-07-23 -- see the ADR's own
    "Consequences" section and completion report for the live investigation):
    `sonic_db.get_activity_proxy_rows(schema_name)` sums `pg_stat_user_tables`'
    `n_tup_ins+n_tup_upd+n_tup_del`, which are CUMULATIVE-SINCE-LAST-STATS-RESET
    counters, not scoped to `period_ym` at all. Wiring it in here (as an earlier
    revision of this function did, via `getattr(sonic_db, "get_activity_proxy_rows",
    None)`) meant every period's cost computation compared a genuine per-month
    row count (every other org) against an all-time cumulative counter (the 5
    ADR-0036 fallback orgs) in the SAME row-share denominator -- non-comparable
    units, and directly responsible for one fallback org's implausible ~75%
    observed share. A live, read-only re-investigation (SONIC_DATABASE_URL,
    `conn.set_session(readonly=True)`) found that all 5 affected schemas DO have
    per-row timestamp columns that would support a genuinely period-scoped
    `WHERE ts_col >= %s AND ts_col < %s` count, BUT the dominant table for the
    org with the worst distortion (`hookmusiccom.mixpanel_events`, ~9M rows) has
    no query plan/index that lets that range-scoped `count(*)` complete within
    Sonic's existing `SONIC_STATEMENT_TIMEOUT_MS` (30s default,
    `worker/config.py`) -- confirmed live: the planner picks a full parallel seq
    scan (cost ~1.49M) even with a BRIN index present on that column, and the
    query still timed out at 60s (2x the production budget) in this
    investigation. Shipping a period-scoped query that reliably times out in
    production is not a fix, and the cumulative-counter version is actively
    wrong (mixes units). Per the correction ticket's explicit instruction, this
    is therefore DISABLED pending a real period-scoped signal (future ticket) --
    `get_activity_proxy_rows` unconditionally passes `None` below, so every
    case-(c) org (schema exists, `reporting_ingestion_runs` absent) reverts to
    full exclusion from the denominator -- the pre-ADR-0036 behavior. The
    method itself, and all of `resolve_org_row_counts`/
    `compute_data_pipeline_cost_facts`'s fallback-handling logic, are left in
    place unchanged (still directly unit-tested via injected callables in
    `tests/test_data_pipeline.py::TestADR0036ActivityProxyFallback`) so a future
    ticket that finds a genuinely period-scoped signal only has to change the
    line below, not rebuild the plumbing.

    AC3 (specs/002-azure-live-cost-source/tasks.md; plan.md C4):
    `pipeline_bill_state` accepts an injected `BucketBillState` (the
    Azure-sourced numerator, e.g. from
    `AzureBucketReportProvider.bill_state_for(period, "data_pipeline")` --
    wired by AC4, not this module). When supplied, it is used IN PLACE OF
    the internal manual `_bill_state_for` call -- the manual lookup is
    skipped entirely, not merely overridden after being computed. When
    omitted (`None`, the default), this function falls back to the
    pre-existing manual `_bill_state_for` lookup unchanged (DG-AZ-OVERRIDE:
    manual mechanism retained-but-unwired, never deleted -- still exercised
    whenever no injected state is passed, e.g. by every pre-existing test in
    this file that does not pass this new keyword arg).
    """
    from app.persistence.org_warehouse_map import get_active_mapping

    period_ym = period.strftime("%Y-%m")
    bill_state = pipeline_bill_state if pipeline_bill_state is not None else _bill_state_for(conn, period)

    def _mapping_for_org(oid: str):
        return get_active_mapping(conn, int(oid))

    return compute_data_pipeline_cost_facts(
        period=period,
        period_ym=period_ym,
        in_scope_org_ids=in_scope_org_ids,
        mapping_for_org=_mapping_for_org,
        get_ingested_rows=sonic_db.get_ingested_rows,
        bill_state=bill_state,
        run_id=run_id,
        pool_ruling=pool_ruling,
        result_sink=result_sink,
        # ADR-0036 fallback: DISABLED at this, the sole production wiring
        # point -- see this function's own docstring above for why
        # (cumulative-vs-period-scoped unit mismatch; period-scoped
        # alternative found but not queryable within the statement_timeout
        # budget for at least one affected org's dominant table). Always
        # `None` here regardless of whether `sonic_db` exposes the method,
        # so every case-(c) org gets the pre-ADR-0036 full-exclusion
        # behavior in the real production path. The method/plumbing remain
        # directly callable and unit-tested for a future ticket to re-enable
        # once a genuine period-scoped signal exists.
        get_activity_proxy_rows=None,
    )


# --------------------------------------------------------------------------
# C7 AC3 (RK-DUP-UPSERT, ADR-0011 Sec.2) -- this module used to also define
# `upsert_data_pipeline_cost_facts`, a direct `INSERT INTO cost_fact ...
# ON CONFLICT` writer. It was DEAD CODE: `compute_data_pipeline_for_period`
# above (this module's only real entry point, wired into
# `app.compute.orchestrator.build_default_cells`) has always only ever
# RETURNED `DataPipelineCostFact`s -- it never called the upsert function
# itself, and grep confirmed no other app/worker code called it either (only
# this module's own now-removed test). The orchestrator's caller
# (`app.persistence.job_run.run_job`) persists the returned records through
# `app.persistence.cost_fact.upsert_cost_facts`, the sole writer ADR-0011
# requires. Removed rather than left unreachable, so "INSERT INTO cost_fact"
# greps to exactly one module (app/persistence/cost_fact.py) as C7 AC3
# requires -- see that ticket's completion report.
# --------------------------------------------------------------------------
