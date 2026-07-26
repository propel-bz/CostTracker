# ADR 0030: Azure-only carve-out of the rejected live-billing non-goal, and `pool_degraded` extends to an incomplete (Azure-sourced) pool *numerator*

Status: accepted — part (a) (the Azure carve-out) ratified by sponsor 2026-07-20 (the reversal is
recorded in spec 002's Problem section and is not re-litigated here); part (b) (the `pool_degraded`
numerator extension) is an architect clarification with no product tradeoff, self-ratified in the
same category as ADR-0009 (which extended ADR-0004 to the word-count pools) and ADR-0011. This ADR
**references and extends** ADR-0004, ADR-0009, and ADR-0012 and **supersedes/edits none of them**
(ADRs are append-only). It governs spec 002 (`specs/002-azure-live-cost-source/`).

## Context

**(a) The rejected non-goal.** 001 shipped with `infra_storage`, `infra_shared`, and
`data_pipeline` driven by a human-typed monthly total, and 001 explicitly rejected "integrating
live billing APIs for Azure Cost Management, Fathom, Notion, or HubSpot — none exist today"
(001 spec.md Non-Goals; plan.md Explicit Non-Approach). That rejection was correct **at the time**:
Azure Cost Management's Query API is confirmed dead for this subscription's "Sponsorship" offer
type (HTTP 200, `rows: []`, for 238 live resources — a documented Microsoft limitation, not a
permissions or transient problem), and no other Azure billing source existed.

That premise changed on 2026-07-20. `poc_azure_cost_usage.py` was substantially rewritten to route
around the dead Cost Management API entirely: it prices each resource from real Azure Monitor usage
metrics × the live Retail Prices API, and labels every line `computed` / `approximate` / `assumed`
/ `unavailable` so an unpriceable resource is **never** silently counted as $0. A working,
honesty-preserving Azure cost source now exists where none did before. The sponsor confirmed the
reversal directly (2026-07-20).

The reversal must be recorded rather than left as an unexplained contradiction against 001's
Non-Goals/Non-Approach, because reversing a previously-rejected non-goal silently is exactly the
kind of design-intent drift this ADR series exists to prevent.

**(b) The `pool_degraded` trigger meaning.** ADR-0004 §2 (and ADR-0009, which extended it to the
Fathom/Notion word-count pools) define `pool_degraded=true` for the case where **an in-scope org's
proxy metric — the pool's *denominator* — is unmeasurable**: block that org's cell, flag the
siblings. Spec 002 R5 needs `pool_degraded` for a **different** condition: the Azure-sourced
**bill total itself — the pool's *numerator* — is incomplete**, because one or more resource lines
priced `unavailable` were (correctly, per R4) excluded from the sum. This is not ADR-0004/0009's
denominator case; it is closer to ADR-0012's numerator territory (a real bill that does not fully
reconcile to what is shown). Reusing `pool_degraded` for it without a record would silently overload
ADR-0004/0009's stated meaning — the same anti-pattern ADR-0009 avoided by writing itself down
rather than quietly stretching ADR-0004.

There is also an adjacent edge that must be reconciled against ADR-0012 explicitly: a bucket whose
known total is $0 **solely because every line in it was `unavailable`** (e.g. `data_pipeline`,
whose only line is Databricks, which stays `unavailable` per R9). ADR-0012 rules that a **genuine**
$0 bill against a zero pool total stays Computed-$0.00. But a $0-because-nothing-was-priceable total
is **not** a genuine $0 — it is an incomplete numerator, and presenting it as an un-flagged $0 would
relocate the fabricated-$0 defect ADR-0012 itself warns about.

## Decision

1. **The rejected "live billing API" non-goal is carved out for Azure only.** `infra_storage`,
   `infra_shared`, and `data_pipeline` are sourced live from Azure (spec 002) via
   `poc_azure_cost_usage.build_live_report`, wired into the existing orchestrator as the pool
   *numerator*. Azure Cost Management's own Query API stays rejected/dead for this subscription's
   offer type — the carve-out is the per-resource estimate, not Cost Management. The corresponding
   edits to 001 spec.md (Problem, Non-Goals, Out of Scope, SC3) and plan.md (Explicit Non-Approach)
   are applied alongside this ADR.

2. **The carve-out is Azure-only and sets no precedent for Fathom, Notion, or HubSpot.** They have
   no comparable working source; the reasoning that unblocks Azure (a previously-infeasible
   integration became feasible) does not apply to them. They remain rejected non-goals, unchanged.

3. **`pool_degraded` (ADR-0004 §2, ADR-0009) extends to an incomplete pool *numerator*.** When an
   Azure-sourced bucket's total for a period excludes one or more `unavailable` resource lines
   (R4/R5), **every in-scope org's computed cell** for that bucket/period is marked
   `pool_degraded=true`, with caveat copy stating how many lines were excluded and that the shown
   total may understate real spend — independently of, and in addition to, the ADR-0004/0009
   denominator trigger (either condition alone sets the flag). This is an **extension** of
   `pool_degraded`'s trigger set, in the same spirit and shape as ADR-0009's extension of ADR-0004,
   not a redefinition of the denominator rule.

4. **A bucket total that is $0 because ≥1 line was `unavailable` stays Computed-$0.00 with
   `pool_degraded=true` and named gaps-view detail — never Blocked, never a silent $0.** This is
   distinct from ADR-0012's genuine-$0 case: there the $0 reconciles and is un-flagged; here the $0
   is explicitly flagged incomplete and the excluded resources are named (R6). A genuinely blocked
   numerator — Azure credentials absent, or `build_live_report` itself failing — is a different
   condition and Blocks all three buckets per R7 (unchanged ADR-0004 §1 "Blocked is first-class").

## Consequences

- Spec 002 R5's `pool_degraded` behavior is grounded in a recorded decision rather than an implicit
  reuse; the gaps view and JSON API carry the flag for Azure numerator-degraded pools exactly as
  they already do for ADR-0004/0009 denominator-degraded pools — no vendor-specific UI branch.
- The `total == 0` branch in `storage_shared_infra.py` / `data_pipeline.py` gains a
  numerator-degraded meaning it did not have under ADR-0012 alone: `$0 + pool_degraded + named
  excluded resources` is now a legal, honest state, disjoint from ADR-0012's un-flagged genuine $0.
- Precedent, consistent with ADR-0004/0009's own stated precedent: any future *per-resource,
  multi-state* cost source (a bill assembled from priceable + unpriceable line items) that feeds an
  existing pool carries the numerator-side `pool_degraded` trigger by default, not by a fresh
  per-source decision.
- This ADR does **not** ratify spec 002's open R2 mapping questions (Static Web Apps / Log Analytics
  bucket placement, the Airbyte resource-group override, the R3 Azure-OpenAI exclusion fork). Those
  remain product decision gates tracked in `specs/002-azure-live-cost-source/tasks.md`
  (DG-AZ-MAP, DG-AZ-AIRBYTE, DG-AZ-R3, DG-AZ-OVERRIDE); a developer/QA pair cannot ratify them.
- ADR-0004, ADR-0009, and ADR-0012 are unchanged on disk. Anyone reading `cost_fact` for an
  Azure-sourced bucket should read this ADR alongside those three.
