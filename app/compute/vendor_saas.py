"""T12/C5 -- Vendor/SaaS per-slice compute (Fathom / Notion / HubSpot).

Traces: spec.md R6; plan.md Component C3 ("Vendor/SaaS is computed as three
independent sub-slices (Fathom, Notion, HubSpot); a missing bill blocks only
its own slice and the other two still sum into the org's vendor figure"),
`vendor_slice` mechanism, Data Model Changes (`cost_fact`), ADR-0004
(denominator honesty / the T2 pool ruling); tasks.md C5, ADR-0009 (pool_
degraded extends to Fathom/Notion), ADR-0010 (dual-caveat composite cell --
a data-layer concern; this module exposes `pool_degraded` per-slice, W5/W6
own the actual rendering), ADR-0011 (this module RETURNS records, never
writes `cost_fact` directly -- the orchestrator/persistence layer is the
sole writer), ADR-0012 (RESOLVED: measured-zero-pool-total-with-nonzero-bill
stays Computed-$0.00, no code change), ADR-0013 (RESOLVED: HubSpot is
legitimately Blocked/pool_degraded-heavy at launch by design, no code
change), ADR-0027 (R5 exclusion is domain-based, never a hardcoded numeric
org_id).

C5 AC7 (added 2026-07-19, closed by this revision): `resolve_fathom_words`/
`resolve_notion_words` now thread the run's resolved target `period` through
to F4's adapters (`fathom_source.word_counts_by_meeting(..., period=...)` /
`notion_source.word_count_for_database(..., period=...)`) instead of leaving
`period` at its default `None`. Before this fix, F4's per-period cache
existed and was adapter-level-proven but was never actually engaged by any
real caller -- every run silently stayed always-live. See
`compute_vendor_saas_slices` and the two `resolve_*_words` functions' own
docstrings for the detail, and the C5 completion report for the cache-HIT
evidence this fix was verified against.

This module owns, for `cost_type='vendor_saas'`:
  - the Fathom/Notion org-join + word-count aggregation, mirroring T9's
    "join sessionId -> chat_sessions.org_id" pattern but for
    meeting_id/database_id -> org_id, built on T7's real adapters
    (`sonic_source_adapters.SonicDB` / `FathomSource` / `NotionSource`);
  - the word-count-share compute for Fathom/Notion and the spend-share
    compute for HubSpot;
  - the manual-bill gate, via T14's `app.compute.manual_totals.resolve_category_total`
    (`cost_type='vendor_saas'`, `vendor_slice` in {fathom, notion, hubspot});
  - R5 exclusion of orgs 65/780 from every numerator and denominator, enforced
    again here (defense-in-depth) even though T8 owns upstream org-scoping.

Explicitly OUT of scope for this module (left to other tickets, not
duplicated here -- see the T12 completion report for the full list of
dependency gaps this was written against):
  - Persisting `CostFactRow` results into the real `cost_fact` table and
    assigning `run_id` from a `job_run` row -- that is T13 (orchestrator) /
    T15 (upsert persistence)'s job. This module returns `CostFactRow` objects
    shaped exactly like that table's columns (app/db/migrations/
    0003_cost_fact.sql) for the orchestrator to write.
  - Computing the other four categories (llm, infra_storage, infra_shared,
    data_pipeline) that feed HubSpot's "already-allocated spend" denominator
    -- T9/T10/T11's job, not built at the time of this implementation.
    `compute_hubspot_slice` takes that sum as an injected input.
  - T4's `org_warehouse_map` is NOT used here: Fathom/Notion resolve via
    `sonic.client_meetings` / `sonic.client_notion` (direct org joins), and
    HubSpot never touches a warehouse schema (spend-share of already-
    allocated cost, no external HubSpot data source exists in T7). T12's
    listed dependency on T4 in tasks.md does not correspond to an actual
    code dependency for vendor_saas -- flagged in the completion report.
  - STALE, KEPT FOR HISTORY ONLY -- SEE CORRECTION BELOW: this bullet
    originally read "The T2 (ADR-0004) 'show-but-flag vs. block-whole-pool'
    ruling is NOT yet decided (ADR-0004 status is still 'proposed')..." That
    was true when T12 first wrote this module. **Re-verified live as of this
    C5 revision: ADR-0004 status is `accepted` ("show-but-flag", ratified by
    sponsor 2026-07-18) -- the ruling this bullet describes as pending is
    resolved.** `pool_ruling` remains an explicit, overridable parameter
    (defaulting to `POOL_RULING_SHOW_BUT_FLAG`, now the *ratified*, not
    merely recommended, default) rather than being collapsed into a hardcoded
    constant, because ADR-0009/0012/0013 (also all `accepted`) each layer
    additional, distinct rulings on top of the same show-but-flag mechanism
    (word-count pools, zero-denominator numerator honesty, HubSpot's
    upstream-incomplete-is-unmeasurable reading respectively) and keeping the
    parameter explicit is what let each be verified independently against
    this module without a signature change. The identical hedge (same two
    named strategies, same default) is independently used in
    `app/compute/storage_shared_infra.py` (T10/T11) for the same
    ADR-0004-gated denominator-honesty decision -- a deliberate cross-ticket
    convention, not a one-off improvisation, so every pool-compute module
    flips the same way if a future ADR ever supersedes ADR-0004's ruling.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Callable, Dict, Iterable, List, Optional, Tuple

# R5: excluded from every cost figure and every shared-pool numerator/denominator.
# T8: single canonical source -- previously redeclared independently here (one
# of six duplicated EXCLUDED_ORG_IDS constants qa-engineer flagged); now
# imported from app.compute.org_scope so there is exactly one literal (65,
# 780) in the codebase (sonic_source_adapters.R5_EXCLUDED_ORG_IDS).
from app.compute.org_scope import R5_EXCLUDED_ORG_IDS as EXCLUDED_ORG_IDS

# T1 (specs/004-gap-vendor-cost-sources, ADR-0038 SS3) added `customer_io`
# here as an admits-only value; T3 (this revision) wires the producer --
# `resolve_customer_io_deliveries`/`compute_customer_io_slice`, called from
# `compute_vendor_saas_slices` below -- and the orchestrator's
# `CATEGORY_SLICES['vendor_saas']`/CellSpec move in the same lockstep
# (plan.md RK-3).
VENDOR_SLICES = ("fathom", "notion", "hubspot", "customer_io")

# ADR-0004 (T2) sub-decision -- status "proposed", NOT accepted as of this
# implementation. See module docstring: these are explicit, swappable
# strategies, not a silent stand-in for the product-owner ruling.
POOL_RULING_SHOW_BUT_FLAG = "show_but_flag"  # ADR-0004's architect recommendation
POOL_RULING_BLOCK_WHOLE_POOL = "block_whole_pool"
_VALID_POOL_RULINGS = (POOL_RULING_SHOW_BUT_FLAG, POOL_RULING_BLOCK_WHOLE_POOL)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _share_and_amount(value: Decimal, total: Decimal, bill_usd: Decimal) -> Tuple[Decimal, Decimal]:
    """Pure share arithmetic, extracted so `app.compute.internal_org_cost`'s org 65/780
    informational figures can reuse the EXACT same formula `_compute_pool` below applies to
    customer orgs (word-count share for Fathom/Notion, spend-share for HubSpot), rather than
    re-deriving it. Behavior-preserving extraction -- `_compute_pool` is rewired to call this."""
    share = (value / total) if total else Decimal("0")
    amount = (share * bill_usd).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return share.quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP), amount


@dataclass
class CostFactRow:
    """Mirrors `cost_fact` (app/db/migrations/0003_cost_fact.sql)
    exactly, scoped to cost_type='vendor_saas'.
    UNIQUE(org_id, cost_type, vendor_slice, period)."""

    org_id: str
    period: date
    vendor_slice: str
    state: str
    amount_usd: Optional[Decimal]
    method: Optional[str]
    proxy_metric: Optional[str]
    proxy_share: Optional[Decimal]
    blocked_reason: Optional[str]
    pool_degraded: bool
    run_id: Optional[int]
    computed_at: str
    cost_type: str = "vendor_saas"

    def __post_init__(self) -> None:
        if self.vendor_slice not in VENDOR_SLICES:
            raise ValueError(f"unknown vendor_slice {self.vendor_slice!r}")
        if self.state not in ("computed", "blocked"):
            raise ValueError(f"unknown state {self.state!r}")
        is_blocked = self.state == "blocked"
        # Mirrors cost_fact_blocked_amount_null CHECK (0003_cost_fact.sql:
        # `(state = 'blocked') = (amount_usd IS NULL)`).
        if is_blocked != (self.amount_usd is None):
            raise ValueError(
                "CHECK cost_fact_blocked_amount_null violated: "
                f"org={self.org_id} vendor_slice={self.vendor_slice} "
                f"state={self.state!r} amount_usd={self.amount_usd!r}"
            )
        # Mirrors cost_fact_blocked_reason_null CHECK (0003_cost_fact.sql:
        # `(state = 'blocked') = (blocked_reason IS NOT NULL)`).
        if is_blocked != bool(self.blocked_reason):
            raise ValueError(
                "CHECK cost_fact_blocked_reason_null violated: "
                f"org={self.org_id} vendor_slice={self.vendor_slice} "
                f"state={self.state!r} blocked_reason={self.blocked_reason!r}"
            )


# --------------------------------------------------------------------------
# Shared pool-compute engine. One in-scope org set, one vendor_slice, one
# period: every org ends up in exactly one of the returned rows'
# state in {'computed', 'blocked'} -- never neither, never both (R2/AC1).
# --------------------------------------------------------------------------

def _compute_pool(
    *,
    vendor_slice: str,
    period: date,
    method: str,
    proxy_metric: str,
    metric_by_org: Dict[str, Decimal],
    unmeasurable_org_ids: Iterable[str],
    in_scope_org_ids: Iterable[str],
    bill_state: Tuple[str, object],
    run_id: Optional[int],
    pool_ruling: str,
    global_unavailable_reason: Optional[str],
    now_fn: Callable[[], str],
) -> List[CostFactRow]:
    if pool_ruling not in _VALID_POOL_RULINGS:
        raise ValueError(f"pool_ruling must be one of {_VALID_POOL_RULINGS}, got {pool_ruling!r}")

    scoped = sorted({str(oid) for oid in in_scope_org_ids if str(oid) not in EXCLUDED_ORG_IDS})
    computed_at = now_fn()

    def _blocked_row(oid: str, reason: str, degraded: bool = False) -> CostFactRow:
        return CostFactRow(
            org_id=oid, period=period, vendor_slice=vendor_slice, state="blocked",
            amount_usd=None, method=method, proxy_metric=proxy_metric, proxy_share=None,
            blocked_reason=reason, pool_degraded=degraded, run_id=run_id, computed_at=computed_at,
        )

    # Whole-vendor-source-down (e.g. missing API key) blocks every in-scope
    # org's slice for this vendor only -- AC3's "missing key blocks only that
    # slice, not the category" (the other vendor_saas slices are unaffected
    # because they are separate _compute_pool calls).
    if global_unavailable_reason:
        return [_blocked_row(oid, global_unavailable_reason) for oid in scoped]

    # R6 / T14: presence of a manual_bill_total row -- not its value --
    # decides Computed vs Blocked.
    bill_outcome, bill_value = bill_state
    if bill_outcome == "blocked":
        return [_blocked_row(oid, str(bill_value)) for oid in scoped]
    bill_usd = Decimal(bill_value)

    unmeasurable = sorted({str(oid) for oid in unmeasurable_org_ids} & set(scoped))

    if unmeasurable and pool_ruling == POOL_RULING_BLOCK_WHOLE_POOL:
        reason = (
            f"{vendor_slice} pool blocked for {period.isoformat()}: unmeasurable org(s) "
            f"{', '.join(unmeasurable)} (ADR-0004 block-whole-pool ruling; T2 status=proposed)"
        )
        return [_blocked_row(oid, reason) for oid in scoped]

    degraded = bool(unmeasurable)  # show-but-flag path (ADR-0004 RK2 mitigation)
    measured = {oid: Decimal(metric_by_org.get(oid, 0)) for oid in scoped if oid not in unmeasurable}
    total = sum(measured.values()) if measured else Decimal("0")

    rows: List[CostFactRow] = []
    for oid in unmeasurable:
        rows.append(_blocked_row(
            oid, f"no {vendor_slice} {proxy_metric} data for org {oid} in {period.isoformat()}",
        ))

    # OPEN QUESTION (flagged, not resolved here -- see completion report):
    # when `total == 0` but `bill_usd != 0` (every measurable org's proxy
    # metric is 0 for the period, yet the vendor issued a real nonzero bill),
    # dividing 0/0 below falls through to `share = 0` and every org is
    # Computed at $0.00. `test_ac3_measured_zero_is_computed_not_blocked`
    # deliberately asserts exactly this outcome for Fathom, reasoning that a
    # verified all-zero proxy metric is a real measured zero, not an
    # unmeasurable condition (R2). The competing reading -- that allocating
    # $0.00 to every org while a real nonzero bill exists is itself a
    # relocated version of the fabricated-$0 defect, because the per-org
    # figures no longer sum to the real bill -- was raised on QA review as an
    # untested risk. Both readings are defensible; picking one unilaterally
    # here would be a product-shaped call this ticket's actor isn't
    # positioned to make silently (same category of decision as T2's pool
    # ruling), so behaviour is intentionally left as originally implemented
    # and this tension is called out explicitly rather than picked either way.
    for oid, value in measured.items():
        # A genuinely all-zero pool (every measured org has 0) is treated as
        # a real, measured zero -- computed at $0.00, never blocked (R2).
        share, amount = _share_and_amount(value, total, bill_usd)
        rows.append(CostFactRow(
            org_id=oid, period=period, vendor_slice=vendor_slice, state="computed",
            amount_usd=amount, method=method, proxy_metric=proxy_metric,
            proxy_share=share,
            blocked_reason=None, pool_degraded=degraded, run_id=run_id, computed_at=computed_at,
        ))
    return rows


# --------------------------------------------------------------------------
# Fathom / Notion resolve+join -- builds {org_id: word_count} from T7's real
# adapters. An org with no meetings/no linked database this period is a real,
# measured zero (the join ran fine and simply found none) -- distinct from
# the *source* being globally unavailable (no API key) or one org's fetch
# erroring out.
# --------------------------------------------------------------------------

def resolve_fathom_words(
    sonic_db, fathom_source, in_scope_org_ids: Iterable[str], period_ym: str,
    *, apply_r5_exclusion: bool = True,
) -> Tuple[Dict[str, Decimal], Optional[str]]:
    """Returns ({org_id: word_count}, global_unavailable_reason).

    `fathom_source.word_counts_by_meeting` is one batched call over every
    meeting id (T7's own contract, not per-org) -- if it raises, there is no
    partial result to trust, so the whole Fathom slice is treated as
    unavailable for this run rather than fabricating a per-meeting retry
    loop here, which would duplicate T7's HTTP logic outside its module.

    C5 AC7: `period_ym` is threaded through to `word_counts_by_meeting`'s own
    `period=` kwarg, not left at its default `None`. F4 (`sonic_source_
    adapters.py`) built a `(vendor, key, period)`-keyed cache behind that
    kwarg specifically so a re-run of an already-computed period is a real
    cache HIT (RK7 -- the Notion crawl is multi-hour, and C13's trailing-
    window sweep re-runs the same recent months repeatedly); leaving `period`
    at `None` here would silently keep every run always-live regardless of
    what F4 built. F4's own module docstring flagged this exact gap as "the
    C5 ticket's job" -- this is that wiring.

    `apply_r5_exclusion=False` (informational-org feature, see
    `app.compute.internal_org_cost`) skips the R5 filter so org 65/780's own word counts can be
    resolved through this SAME join, rather than re-deriving it. Defaults to `True` (unchanged).
    """
    if apply_r5_exclusion:
        scoped = {str(oid) for oid in in_scope_org_ids if str(oid) not in EXCLUDED_ORG_IDS}
    else:
        scoped = {str(oid) for oid in in_scope_org_ids}
    if fathom_source is None:
        return {}, "FATHOM_API_KEY not set (T7 MissingCredentialError) -- Fathom source unavailable"

    meeting_to_org = sonic_db.get_org_meeting_ids(period_ym)
    meeting_ids = list(meeting_to_org.keys())
    try:
        words_by_meeting = (
            fathom_source.word_counts_by_meeting(meeting_ids, period=period_ym) if meeting_ids else {}
        )
    except Exception as exc:  # noqa: BLE001 -- deliberately broad: any Fathom API failure blocks the slice
        return {}, f"Fathom API error while fetching transcripts: {exc}"

    org_words: Dict[str, Decimal] = {oid: Decimal("0") for oid in scoped}
    for meeting_id, org_id in meeting_to_org.items():
        if org_id not in scoped:
            continue
        org_words[org_id] += Decimal(words_by_meeting.get(meeting_id, 0))
    return org_words, None


def resolve_customer_io_deliveries(
    sonic_db, in_scope_org_ids: Iterable[str], period_ym: str,
    *, apply_r5_exclusion: bool = True,
) -> Tuple[Dict[str, Decimal], Optional[str]]:
    """T3 (specs/004-gap-vendor-cost-sources, ADR-0038): returns
    ({org_id: Decimal(delivered_email_count)}, global_unavailable_reason).

    Mirrors `resolve_fathom_words`'s shape: `sonic_db.
    get_customer_io_email_deliveries(period_ym)` is one batched read (not
    per-org), so a read error means there is no partial result to trust --
    the whole customer_io slice is treated as source-unavailable for this
    run (blocks every in-scope org), rather than fabricating a partial
    result. An org with zero deliveries this period is a real, measured
    zero (the query ran fine and simply found none) -- NOT unmeasurable.

    `apply_r5_exclusion=False` mirrors the Fathom/Notion resolvers' own
    informational-org escape hatch (see `app.compute.internal_org_cost`),
    kept for interface symmetry even though customer_io is explicitly out
    of scope for the informational path (ADR-0038 SS4) -- this module does
    not call it that way itself.
    """
    if apply_r5_exclusion:
        scoped = {str(oid) for oid in in_scope_org_ids if str(oid) not in EXCLUDED_ORG_IDS}
    else:
        scoped = {str(oid) for oid in in_scope_org_ids}

    try:
        deliveries_by_org = sonic_db.get_customer_io_email_deliveries(period_ym)
    except Exception as exc:  # noqa: BLE001 -- deliberately broad: any Sonic read failure blocks the slice
        return {}, f"Sonic read error while fetching Customer.io deliveries: {exc}"

    org_deliveries: Dict[str, Decimal] = {oid: Decimal("0") for oid in scoped}
    for org_id, count in deliveries_by_org.items():
        org_id = str(org_id)
        if org_id not in scoped:
            continue
        org_deliveries[org_id] += Decimal(count)
    return org_deliveries, None


def resolve_notion_words(
    sonic_db, notion_source, in_scope_org_ids: Iterable[str], period_ym: str,
    *, apply_r5_exclusion: bool = True,
) -> Tuple[Dict[str, Decimal], List[str], Optional[str]]:
    """Returns ({org_id: word_count}, [org_id with a per-org fetch error], global_unavailable_reason).

    Unlike Fathom, `notion_source.word_count_for_database` is called once per
    org here (T12's own loop, not duplicating any HTTP crawl logic inside
    T7), so a failure for ONE org's database genuinely isolates to that org
    (R4) -- returned in the error list, distinct from an org simply having no
    Notion database linked (a real zero).

    C5 AC7: `period_ym` (now a required parameter -- this function did not
    accept a period at all before this fix) is threaded through to
    `word_count_for_database`'s own `period=` kwarg. This is the higher-
    stakes half of AC7: Notion's full crawl is multi-hour (RK7/notes.md
    Section 6.1), so leaving `period` at its default `None` here meant EVERY
    run re-crawled Notion from scratch regardless of F4's per-period cache --
    the exact defect C13 AC8 ("cache genuinely HIT on a backfilled-month
    re-run") depends on this ticket closing.

    `apply_r5_exclusion=False` (informational-org feature, see
    `app.compute.internal_org_cost`) skips the R5 filter so org 65/780's own word counts can be
    resolved through this SAME loop, rather than re-deriving it. Defaults to `True` (unchanged).
    """
    if apply_r5_exclusion:
        scoped = {str(oid) for oid in in_scope_org_ids if str(oid) not in EXCLUDED_ORG_IDS}
    else:
        scoped = {str(oid) for oid in in_scope_org_ids}
    if notion_source is None:
        return {}, [], "NOTION_API_KEY not set (T7 MissingCredentialError) -- Notion source unavailable"

    org_to_db = sonic_db.get_org_notion_databases()
    org_words: Dict[str, Decimal] = {}
    per_org_errors: List[str] = []
    for oid in scoped:
        db_id = org_to_db.get(oid)
        if db_id is None:
            org_words[oid] = Decimal("0")  # no Notion database linked: real, measured zero
            continue
        try:
            org_words[oid] = Decimal(notion_source.word_count_for_database(db_id, period=period_ym))
        except Exception as exc:  # noqa: BLE001 -- isolate this org only, per R4
            per_org_errors.append(oid)
    return org_words, per_org_errors, None


# --------------------------------------------------------------------------
# Public per-slice compute entry points.
# --------------------------------------------------------------------------

def compute_fathom_slice(
    period: date,
    in_scope_org_ids: Iterable[str],
    org_words: Dict[str, Decimal],
    bill_state: Tuple[str, object],
    run_id: Optional[int] = None,
    *,
    pool_ruling: str = POOL_RULING_SHOW_BUT_FLAG,
    source_unavailable_reason: Optional[str] = None,
    now_fn: Callable[[], str] = _utc_now_iso,
) -> List[CostFactRow]:
    return _compute_pool(
        vendor_slice="fathom", period=period, method="word-count-share",
        proxy_metric="word_count", metric_by_org=org_words, unmeasurable_org_ids=[],
        in_scope_org_ids=in_scope_org_ids, bill_state=bill_state, run_id=run_id,
        pool_ruling=pool_ruling, global_unavailable_reason=source_unavailable_reason,
        now_fn=now_fn,
    )


def compute_customer_io_slice(
    period: date,
    in_scope_org_ids: Iterable[str],
    org_deliveries: Dict[str, Decimal],
    bill_state: Tuple[str, object],
    run_id: Optional[int] = None,
    *,
    pool_ruling: str = POOL_RULING_SHOW_BUT_FLAG,
    source_unavailable_reason: Optional[str] = None,
    now_fn: Callable[[], str] = _utc_now_iso,
) -> List[CostFactRow]:
    """T3: mirrors `compute_fathom_slice`'s shape exactly."""
    return _compute_pool(
        vendor_slice="customer_io", period=period, method="delivered-email-share",
        proxy_metric="delivered_emails", metric_by_org=org_deliveries, unmeasurable_org_ids=[],
        in_scope_org_ids=in_scope_org_ids, bill_state=bill_state, run_id=run_id,
        pool_ruling=pool_ruling, global_unavailable_reason=source_unavailable_reason,
        now_fn=now_fn,
    )


def compute_notion_slice(
    period: date,
    in_scope_org_ids: Iterable[str],
    org_words: Dict[str, Decimal],
    unmeasurable_org_ids: Iterable[str],
    bill_state: Tuple[str, object],
    run_id: Optional[int] = None,
    *,
    pool_ruling: str = POOL_RULING_SHOW_BUT_FLAG,
    source_unavailable_reason: Optional[str] = None,
    now_fn: Callable[[], str] = _utc_now_iso,
) -> List[CostFactRow]:
    return _compute_pool(
        vendor_slice="notion", period=period, method="word-count-share",
        proxy_metric="word_count", metric_by_org=org_words,
        unmeasurable_org_ids=unmeasurable_org_ids, in_scope_org_ids=in_scope_org_ids,
        bill_state=bill_state, run_id=run_id, pool_ruling=pool_ruling,
        global_unavailable_reason=source_unavailable_reason, now_fn=now_fn,
    )


def compute_hubspot_slice(
    period: date,
    in_scope_org_ids: Iterable[str],
    org_allocated_so_far: Dict[str, Optional[Decimal]],
    bill_state: Tuple[str, object],
    run_id: Optional[int] = None,
    *,
    pool_ruling: str = POOL_RULING_SHOW_BUT_FLAG,
    now_fn: Callable[[], str] = _utc_now_iso,
) -> List[CostFactRow]:
    """AC4: denominator = sum of already-allocated cost across in-scope orgs,
    orgs 65/780 excluded (EXCLUDED_ORG_IDS, enforced inside _compute_pool too).
    An org whose upstream allocation is `None` (i.e. it has an incomplete/
    blocked category elsewhere) is treated as unmeasurable for THIS pool and
    handled per `pool_ruling` -- this is the T2 ruling application point.
    """
    scoped = {str(oid) for oid in in_scope_org_ids if str(oid) not in EXCLUDED_ORG_IDS}
    unmeasurable = [oid for oid in scoped if org_allocated_so_far.get(oid) is None]
    metric_by_org = {
        oid: org_allocated_so_far[oid] for oid in scoped if org_allocated_so_far.get(oid) is not None
    }
    return _compute_pool(
        vendor_slice="hubspot", period=period, method="spend-share",
        proxy_metric="already_allocated_spend_usd", metric_by_org=metric_by_org,
        unmeasurable_org_ids=unmeasurable, in_scope_org_ids=in_scope_org_ids,
        bill_state=bill_state, run_id=run_id, pool_ruling=pool_ruling,
        global_unavailable_reason=None, now_fn=now_fn,
    )


def compute_vendor_saas_slices(
    conn,
    sonic_db,
    fathom_source,
    notion_source,
    period: date,
    in_scope_org_ids: Iterable[str],
    org_allocated_so_far_excl_vendor: Dict[str, Optional[Decimal]],
    run_id: Optional[int] = None,
    *,
    pool_ruling: str = POOL_RULING_SHOW_BUT_FLAG,
    result_sink: Optional[Dict[str, object]] = None,
) -> List[CostFactRow]:
    """Top-level T12 entry point, intended to be called by T13's per-cell
    orchestrator loop (which owns run_id/job_run and persistence via T15).

    Wires T14's real manual-bill gate (`resolve_category_total`) and T7's
    real Sonic/Fathom/Notion adapters together. `period` is a `date` (first
    of month, ADR-0003/T14/T15 convention); T7's SonicDB methods expect
    "YYYY-MM" -- that seam is bridged here (see completion report: this is a
    real convention mismatch between two already-built tickets, not
    cosmetic).

    C5 AC4 / ADR-0027: this is the one function in this module with a live
    `sonic_db` connection, so it is where the R5 exclusion's authoritative,
    environment-portable mechanism (`org_scope.resolve_in_scope_org_ids` --
    matched by `sonic.organisation.domain`, never a hardcoded numeric
    `org_id`) belongs. It re-derives the domain-scoped org set here and
    intersects it with the caller-supplied `in_scope_org_ids` -- narrowing
    only, exactly mirroring `org_scope.resolve_in_scope_org_ids`'s own
    belt-and-suspenders pattern (never trusting a single filtering pass) --
    before that list is used for anything below: the Fathom/Notion word-count
    pools AND the HubSpot spend-share denominator. `_compute_pool` (this
    module's shared engine) still also carries the legacy numeric-id
    secondary filter (`EXCLUDED_ORG_IDS`, imported from `org_scope
    .R5_EXCLUDED_ORG_IDS`) for the functions that are unit-tested directly
    without a `sonic_db` (e.g. `compute_hubspot_slice`) -- org_scope.py's own
    "KNOWN RESIDUAL GAP" section documents that filter as an intentional,
    harmless-everywhere-but-production secondary layer, not the source of
    truth; this re-derivation is the source of truth for every real call
    through this entry point.
    """
    from app.compute.manual_totals import resolve_category_total
    from app.compute.org_scope import resolve_in_scope_org_ids

    period_ym = period.strftime("%Y-%m")
    computed_at = _utc_now_iso()

    domain_scoped_org_ids = set(resolve_in_scope_org_ids(sonic_db))
    in_scope_org_ids = sorted(
        {str(oid) for oid in in_scope_org_ids} & domain_scoped_org_ids, key=int
    )

    fathom_bill_state = resolve_category_total(conn, "vendor_saas", "fathom", period)
    notion_bill_state = resolve_category_total(conn, "vendor_saas", "notion", period)
    hubspot_bill_state = resolve_category_total(conn, "vendor_saas", "hubspot", period)
    customer_io_bill_state = resolve_category_total(conn, "vendor_saas", "customer_io", period)

    fathom_words, fathom_unavailable = resolve_fathom_words(
        sonic_db, fathom_source, in_scope_org_ids, period_ym
    )
    notion_words, notion_unmeasurable, notion_unavailable = resolve_notion_words(
        sonic_db, notion_source, in_scope_org_ids, period_ym
    )
    customer_io_deliveries, customer_io_unavailable = resolve_customer_io_deliveries(
        sonic_db, in_scope_org_ids, period_ym
    )

    if result_sink is not None:
        # Informational-org wiring ticket: mirrors `compute_storage_and_shared_infra`'s/
        # `compute_data_pipeline_for_period`'s own `result_sink` -- lets a caller
        # (`app.compute.orchestrator`) feed `app.compute.internal_org_cost.
        # compute_vendor_saas_informational_records` the SAME real bill totals and
        # customer-facing word-count dicts this call already resolved, avoiding a second
        # live Fathom/Notion/manual-bill read for the customer-facing side of the data.
        # `in_scope_org_ids` (the domain-narrowed set, post re-derivation above) is also
        # captured since informational figures use the SAME customer denominator base.
        result_sink["fathom_words"] = fathom_words
        result_sink["notion_words"] = notion_words
        result_sink["fathom_bill_state"] = fathom_bill_state
        result_sink["notion_bill_state"] = notion_bill_state
        result_sink["hubspot_bill_state"] = hubspot_bill_state
        result_sink["in_scope_org_ids"] = in_scope_org_ids

    rows: List[CostFactRow] = []
    rows += compute_fathom_slice(
        period, in_scope_org_ids, fathom_words, fathom_bill_state, run_id,
        pool_ruling=pool_ruling, source_unavailable_reason=fathom_unavailable,
        now_fn=lambda: computed_at,
    )
    rows += compute_notion_slice(
        period, in_scope_org_ids, notion_words, notion_unmeasurable, notion_bill_state, run_id,
        pool_ruling=pool_ruling, source_unavailable_reason=notion_unavailable,
        now_fn=lambda: computed_at,
    )
    rows += compute_hubspot_slice(
        period, in_scope_org_ids, org_allocated_so_far_excl_vendor, hubspot_bill_state, run_id,
        pool_ruling=pool_ruling, now_fn=lambda: computed_at,
    )
    rows += compute_customer_io_slice(
        period, in_scope_org_ids, customer_io_deliveries, customer_io_bill_state, run_id,
        pool_ruling=pool_ruling, source_unavailable_reason=customer_io_unavailable,
        now_fn=lambda: computed_at,
    )
    return rows


def summarize_org_vendor_saas(rows: Iterable[CostFactRow], org_id: str) -> Tuple[Decimal, List[str]]:
    """R6's composite view: an org's vendor/SaaS figure is the SUM of
    whichever slices are Computed; any Blocked slice is named, never
    silently dropped from the picture (used by T22's composite cell)."""
    total = Decimal("0")
    blocked_vendors: List[str] = []
    for row in rows:
        if row.org_id != str(org_id):
            continue
        if row.state == "computed":
            total += row.amount_usd or Decimal("0")
        else:
            blocked_vendors.append(row.vendor_slice)
    return total, sorted(blocked_vendors)
