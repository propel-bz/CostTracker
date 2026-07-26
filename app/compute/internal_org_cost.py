"""Org 65/780 ("trypropelai"/"propelbz") own INFORMATIONAL cost figures.

This module is intentionally NOT part of any customer-facing pool. It answers
a separate sponsor question -- "what would Propel's own two internal orgs
cost, at the same effective rate the real vendor bill implies" -- WITHOUT
changing a single customer-facing number that already ships today.

THE CENTRAL DESIGN DECISION (option (a), additive/informational -- NOT (b))
--------------------------------------------------------------------------
Every existing customer-facing proxy-share denominator (llm's combined
Langfuse denominator; storage/shared-infra's measured-bytes total;
data-pipeline's measured-row-count total; vendor_saas's word-count/spend-
share totals) is computed EXACTLY as before this module existed -- org
65/780 remain fully excluded from every one of those denominators, and every
customer org's `cost_fact` amount is bit-for-bit identical to what it was
before this module existed. This module does NOT fold org 65/780 into any of
those denominators (that would be option (b) -- denominator-inclusive
reallocation, explicitly rejected per this ticket's own instructions: it
would silently change every customer org's already-shipped figure, a far
bigger and riskier decision than what was actually asked for).

Instead, for each of the five cost categories, this module computes org
65/780's OWN cost using that SAME category's existing proxy metric, at an
EXTENDED rate: `real_bill / (existing_customer_denominator +
org_own_proxy_metric)`, multiplied by `org_own_proxy_metric`. The extended
total in the RATE's denominator is the only place org 65/780's own usage
enters any arithmetic in this feature -- it is never written back into the
customer-facing total, never changes a customer `cost_fact` row, and is
recomputed fresh here every time rather than mutating any customer-facing
intermediate value.

The result: `sum(customer org amounts) + org65/780's own informational
amount` does NOT equal the real bill (it is, by construction, slightly MORE
than the real bill, since org 65/780's own slice is added on top of an
already-100%-allocated customer split). This is deliberate, not a bug --
these informational figures are explicitly NOT part of "the bill split
across customers" (see this ticket's own instructions) and are not intended
to reconcile against it.

PERSISTENCE (flagged design decision -- see app/db/migrations/
0014_internal_org_cost_fact.sql's header for the full reasoning)
--------------------------------------------------------------------------
These figures are written to a NEW, SEPARATE table --
`internal_org_cost_fact` (app.persistence.internal_org_cost_fact) -- NEVER to
`cost_fact`. `cost_fact` has several existing customer-facing queries with no
org_id filter (e.g. `app/web/costs_api.py`'s org-list/gaps queries,
`app/verification/sc2_coverage.py`'s AC2 leak-detection scan) that this
ticket's own scope does not permit editing (`app/web/*` is owned by a
concurrently-running restyling agent this ticket must not collide with) --
reusing `cost_fact` would either inflate/leak into those queries or require
touching files this ticket is not allowed to touch. A wholly separate table
means every existing customer-facing query and every existing R5/R18
leak-detection test is provably, structurally unaffected by this feature.

REUSE, NOT RE-DERIVATION
--------------------------------------------------------------------------
Every category's org 65/780 figure below is computed by calling that
category's OWN existing resolver/share-arithmetic functions (parameterized
to skip the R5 exclusion filter for org 65/780's own metric resolution only
-- `apply_r5_exclusion=False`, added as an opt-in, default-True parameter to
`storage_shared_infra.resolve_storage_metric`, `data_pipeline.
resolve_org_row_counts`, `vendor_saas.resolve_fathom_words`/
`resolve_notion_words`, and a `compute_informational=True` flag on
`llm_cost.compute_llm_cost_facts`) -- never a hand-rewritten copy of that
math. See each function below for exactly which upstream helper it reuses.

SCOPE (this ticket): computes and persists these figures. Deliberately does
NOT wire this into `app.compute.orchestrator.run_orchestrator`'s automatic
scheduled path -- that orchestrator's own `_assert_full_coverage`/
`_assert_single_grain_period` invariants are asserted against exactly the
customer in-scope org set end-to-end, and adding two extra org ids into that
already deeply-tested, 1500+-line control flow is a materially different
(and riskier) change than "compute and persist this informational figure,
exposed as its own callable." This module's top-level entry points
(`compute_llm_informational_records`, `compute_storage_shared_infra_
informational_records`, `compute_data_pipeline_informational_records`,
`compute_vendor_saas_informational_records`) are ready for a follow-up
ticket to wire into the scheduler/worker (or a standalone CLI/manual trigger)
once qa-engineer has reviewed this ticket -- flagged explicitly, not silently
left undone. `app/web/*` (rendering) is out of scope per this ticket's own
instructions; a follow-up ticket surfaces this table in the dashboard.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Dict, Iterable, List, Optional

from app.compute.org_scope import R5_EXCLUDED_ORG_IDS as INFORMATIONAL_ORG_IDS
from app.persistence.internal_org_cost_fact import InternalOrgCostFactRecord

# --------------------------------------------------------------------------
# llm -- reuses app.compute.llm_cost.compute_llm_cost_facts's own
# `compute_informational=True` path (see that module's "Internal-org (65/780)
# INFORMATIONAL figures" section) end-to-end: real vendor totals, Langfuse
# per-vendor share, and the R18 session->org join are ALL computed exactly
# once per (vendor, day) inside that function -- this converter never
# recomputes any of it, it only reshapes `LLMComputeResult.
# informational_facts` (already-computed `LLMCostFact` rows) into
# `InternalOrgCostFactRecord`s for `internal_org_cost_fact`.
# --------------------------------------------------------------------------

def llm_informational_records_from_result(llm_result) -> List[InternalOrgCostFactRecord]:
    """Converts `app.compute.llm_cost.LLMComputeResult.informational_facts`
    (populated only when that module's `compute_llm_cost_facts` was called
    with `compute_informational=True`) into persistence records. The caller
    is expected to be the SAME call site that already invoked
    `compute_llm_cost_facts` for the customer-facing llm cells this run --
    passing `compute_informational=True` there gets this module's
    informational figures "for free" (no second Admin API / Langfuse call).
    """
    records: List[InternalOrgCostFactRecord] = []
    for fact in llm_result.informational_facts:
        records.append(InternalOrgCostFactRecord(
            org_id=int(fact.org_id),
            cost_type="llm",
            vendor_slice=fact.vendor,
            period=fact.period,
            state=fact.state,
            amount_usd=fact.amount_usd,
            method=fact.method,
            proxy_metric=fact.proxy_metric,
            proxy_share=fact.proxy_share,
            blocked_reason=fact.blocked_reason,
        ))
    return records


# --------------------------------------------------------------------------
# infra_storage / infra_shared -- reuses
# app.compute.storage_shared_infra.resolve_storage_metric (parameterized,
# apply_r5_exclusion=False) for org 65/780's own byte measurement, and that
# same module's `_share_and_amount` pure formula (imported directly, not
# re-derived) for the extended-rate arithmetic.
# --------------------------------------------------------------------------

def compute_storage_shared_infra_informational_records(
    conn,
    sonic_db,
    period: date,
    *,
    customer_metric_by_org: Dict[str, Decimal],
    storage_bill_state,
    shared_bill_state,
    run_id: Optional[int] = None,
    informational_org_ids: Iterable[str] = INFORMATIONAL_ORG_IDS,
) -> List[InternalOrgCostFactRecord]:
    """`customer_metric_by_org` is the SAME measured-bytes dict the customer-
    facing `compute_storage_and_shared_infra` call for this run already
    produced via `resolve_storage_metric(conn, sonic_db, in_scope_org_ids)`
    (i.e. `metric_by_org` in that function, BEFORE `_compute_pool`'s own
    per-cost-type unmeasurable-org filtering) -- this function does not
    re-resolve it, only org 65/780's own bytes are a genuinely new read.
    `storage_bill_state`/`shared_bill_state` are the same
    `BucketBillState`/manual-2-tuple shapes `compute_storage_and_shared_infra`
    already resolved this run.
    """
    from app.compute.storage_shared_infra import _share_and_amount, resolve_storage_metric
    from app.compute.azure_infra_cost import BucketBillState

    org_metric, org_unmeasurable = resolve_storage_metric(
        conn, sonic_db, informational_org_ids, apply_r5_exclusion=False
    )
    customer_total = sum(customer_metric_by_org.values()) if customer_metric_by_org else Decimal("0")

    records: List[InternalOrgCostFactRecord] = []
    for cost_type, bill_state in (("infra_storage", storage_bill_state), ("infra_shared", shared_bill_state)):
        normalized = bill_state if isinstance(bill_state, BucketBillState) else BucketBillState.from_manual(bill_state)
        if normalized.outcome == "blocked":
            for oid in sorted({str(o) for o in informational_org_ids}):
                records.append(InternalOrgCostFactRecord(
                    org_id=int(oid), cost_type=cost_type, period=period, state="blocked",
                    blocked_reason=str(normalized.note),
                ))
            continue
        bill_usd = Decimal(normalized.amount_usd)
        extended_total = customer_total + sum(org_metric.values())
        for oid in sorted({str(o) for o in informational_org_ids}):
            if oid in org_unmeasurable:
                records.append(InternalOrgCostFactRecord(
                    org_id=int(oid), cost_type=cost_type, period=period, state="blocked",
                    blocked_reason=org_unmeasurable[oid],
                ))
                continue
            share, amount = _share_and_amount(org_metric[oid], extended_total, bill_usd)
            records.append(InternalOrgCostFactRecord(
                org_id=int(oid), cost_type=cost_type, period=period, state="computed",
                amount_usd=amount, method="byte-share-informational",
                proxy_metric="storage_bytes", proxy_share=share,
            ))
    return records


# --------------------------------------------------------------------------
# data_pipeline -- reuses app.compute.data_pipeline.resolve_org_row_counts
# (parameterized, apply_r5_exclusion=False) and `_row_share_and_amount`.
# --------------------------------------------------------------------------

def compute_data_pipeline_informational_records(
    conn,
    sonic_db,
    period: date,
    period_ym: str,
    *,
    customer_measured: Dict[str, Decimal],
    bill_state,
    run_id: Optional[int] = None,
    informational_org_ids: Iterable[str] = INFORMATIONAL_ORG_IDS,
) -> List[InternalOrgCostFactRecord]:
    """`customer_measured` is the SAME measured-row-count dict the
    customer-facing `compute_data_pipeline_cost_facts` call for this run
    already produced via `resolve_org_row_counts`. `bill_state` is the same
    shape that call already resolved (manual 2-tuple or `BucketBillState`)."""
    from app.persistence.org_warehouse_map import get_active_mapping
    from app.compute.data_pipeline import _row_share_and_amount, resolve_org_row_counts
    from app.compute.azure_infra_cost import BucketBillState

    def _mapping_for_org(oid: str):
        return get_active_mapping(conn, int(oid))

    org_measured, org_unmeasurable = resolve_org_row_counts(
        informational_org_ids, period_ym, _mapping_for_org, sonic_db.get_ingested_rows,
        apply_r5_exclusion=False,
    )

    normalized = bill_state if isinstance(bill_state, BucketBillState) else BucketBillState.from_manual(bill_state)
    org_ids_sorted = sorted({str(o) for o in informational_org_ids})

    if normalized.outcome == "blocked":
        return [
            InternalOrgCostFactRecord(
                org_id=int(oid), cost_type="data_pipeline", period=period, state="blocked",
                blocked_reason=str(normalized.note),
            )
            for oid in org_ids_sorted
        ]

    bill_usd = Decimal(normalized.amount_usd)
    customer_total = sum(customer_measured.values()) if customer_measured else Decimal("0")
    extended_total = customer_total + sum(org_measured.values())

    records: List[InternalOrgCostFactRecord] = []
    for oid in org_ids_sorted:
        if oid in org_unmeasurable:
            records.append(InternalOrgCostFactRecord(
                org_id=int(oid), cost_type="data_pipeline", period=period, state="blocked",
                blocked_reason=org_unmeasurable[oid],
            ))
            continue
        share, amount = _row_share_and_amount(org_measured[oid], extended_total, bill_usd)
        records.append(InternalOrgCostFactRecord(
            org_id=int(oid), cost_type="data_pipeline", period=period, state="computed",
            amount_usd=amount, method="row-count-share-informational",
            proxy_metric="row_count", proxy_share=share,
        ))
    return records


# --------------------------------------------------------------------------
# vendor_saas (fathom/notion word-count share; hubspot spend-share) --
# reuses app.compute.vendor_saas's resolve_fathom_words/resolve_notion_words
# (parameterized, apply_r5_exclusion=False) and `_share_and_amount`.
# --------------------------------------------------------------------------

def compute_vendor_saas_informational_records(
    sonic_db,
    fathom_source,
    notion_source,
    period: date,
    period_ym: str,
    *,
    customer_fathom_words: Dict[str, Decimal],
    customer_notion_words: Dict[str, Decimal],
    fathom_bill_state,
    notion_bill_state,
    hubspot_bill_state,
    informational_allocated_so_far: Dict[str, Optional[Decimal]],
    customer_hubspot_allocated_total: Decimal = Decimal("0"),
    run_id: Optional[int] = None,
    informational_org_ids: Iterable[str] = INFORMATIONAL_ORG_IDS,
) -> List[InternalOrgCostFactRecord]:
    """Fathom/Notion: `customer_fathom_words`/`customer_notion_words` are the
    SAME word-count dicts the customer-facing `compute_vendor_saas_slices`
    call for this run already produced via `resolve_fathom_words`/
    `resolve_notion_words`. HubSpot: `informational_allocated_so_far` is
    org 65/780's OWN already-allocated total across the other four
    categories' INFORMATIONAL records for this run (the informational
    analogue of `org_allocated_so_far_excl_vendor` -- computed by the caller
    from this module's own llm/storage/shared-infra/data-pipeline
    informational records, mirroring how the customer path derives it via
    `app.compute.orchestrator.compute_allocated_so_far_excl_vendor`).
    `customer_hubspot_allocated_total` is the SAME "sum of already-allocated
    cost across in-scope customer orgs" total `compute_hubspot_slice` already
    used as ITS denominator this run -- extending that exact customer total
    by org 65/780's own allocation, mirroring every other category's
    extended-denominator pattern above."""
    from app.compute.vendor_saas import _share_and_amount, resolve_fathom_words, resolve_notion_words

    org_ids_sorted = sorted({str(o) for o in informational_org_ids})
    records: List[InternalOrgCostFactRecord] = []

    org_fathom_words, fathom_unavailable = resolve_fathom_words(
        sonic_db, fathom_source, informational_org_ids, period_ym, apply_r5_exclusion=False
    )
    org_notion_words, _notion_errors, notion_unavailable = resolve_notion_words(
        sonic_db, notion_source, informational_org_ids, period_ym, apply_r5_exclusion=False
    )

    def _word_count_slice(vendor_slice, org_words, customer_words, unavailable_reason, bill_state):
        if unavailable_reason:
            for oid in org_ids_sorted:
                records.append(InternalOrgCostFactRecord(
                    org_id=int(oid), cost_type="vendor_saas", vendor_slice=vendor_slice,
                    period=period, state="blocked", blocked_reason=unavailable_reason,
                ))
            return
        bill_outcome, bill_value = bill_state
        if bill_outcome == "blocked":
            for oid in org_ids_sorted:
                records.append(InternalOrgCostFactRecord(
                    org_id=int(oid), cost_type="vendor_saas", vendor_slice=vendor_slice,
                    period=period, state="blocked", blocked_reason=str(bill_value),
                ))
            return
        bill_usd = Decimal(bill_value)
        customer_total = sum(customer_words.values()) if customer_words else Decimal("0")
        extended_total = customer_total + sum(org_words.values())
        for oid in org_ids_sorted:
            value = org_words.get(oid, Decimal("0"))
            share, amount = _share_and_amount(value, extended_total, bill_usd)
            records.append(InternalOrgCostFactRecord(
                org_id=int(oid), cost_type="vendor_saas", vendor_slice=vendor_slice,
                period=period, state="computed", amount_usd=amount,
                method="word-count-share-informational", proxy_metric="word_count", proxy_share=share,
            ))

    _word_count_slice("fathom", org_fathom_words, customer_fathom_words, fathom_unavailable, fathom_bill_state)
    _word_count_slice("notion", org_notion_words, customer_notion_words, notion_unavailable, notion_bill_state)

    # HubSpot: spend-share of already-allocated cost, org 65/780's own
    # informational allocation added on top of the customer-facing
    # already-allocated total (the same "extended denominator" pattern as
    # every other category above), never folded into the customer HubSpot
    # denominator itself.
    hubspot_outcome, hubspot_value = hubspot_bill_state
    if hubspot_outcome == "blocked":
        for oid in org_ids_sorted:
            records.append(InternalOrgCostFactRecord(
                org_id=int(oid), cost_type="vendor_saas", vendor_slice="hubspot",
                period=period, state="blocked", blocked_reason=str(hubspot_value),
            ))
    else:
        bill_usd = Decimal(hubspot_value)
        unmeasurable = [oid for oid in org_ids_sorted if informational_allocated_so_far.get(oid) is None]
        measured = {
            oid: informational_allocated_so_far[oid]
            for oid in org_ids_sorted if informational_allocated_so_far.get(oid) is not None
        }
        extended_total = customer_hubspot_allocated_total + (
            sum(measured.values()) if measured else Decimal("0")
        )
        for oid in unmeasurable:
            records.append(InternalOrgCostFactRecord(
                org_id=int(oid), cost_type="vendor_saas", vendor_slice="hubspot",
                period=period, state="blocked",
                blocked_reason=f"org {oid} has an incomplete upstream informational allocation this period",
            ))
        for oid, value in measured.items():
            share, amount = _share_and_amount(value, extended_total, bill_usd)
            records.append(InternalOrgCostFactRecord(
                org_id=int(oid), cost_type="vendor_saas", vendor_slice="hubspot",
                period=period, state="computed", amount_usd=amount,
                method="spend-share-informational", proxy_metric="already_allocated_spend_usd",
                proxy_share=share,
            ))

    return records
