# ADR 0013: HubSpot spend-share is legitimately Blocked/`pool_degraded`-heavy at launch, by design

Status: **accepted** — records the sponsor's DG-HUBSPOT-CASCADE confirmation (2026-07-18). Clarifies
ADR-0004/ADR-0009 (both `accepted`) for the specific case of a spend-share pool whose proxy metric is
*derived from other categories' completeness*; edits and supersedes nothing. References ADR-0004
(denominator honesty), ADR-0009 (pool_degraded scope), and ADR-0012 (`accepted`, the sibling
numerator-honesty decision it must not be "fixed" into violating).

## Context

HubSpot has no per-org content proxy (unlike Fathom/Notion word-count or storage bytes). It is allocated by
**spend-share of already-allocated cost**: an org's HubSpot share is its share of the sum of its own
`llm + infra_storage + infra_shared + data_pipeline` cost (`notes.md` §9;
`app/compute/vendor_saas.compute_hubspot_slice`). The denominator input,
`compute_allocated_so_far_excl_vendor` (`app/compute/orchestrator.py`), returns **`None` (not 0)** for any
org where **any one** of those four upstream categories is not `computed` for the period. An org with a
`None` upstream allocation is therefore treated as **unmeasurable** for the HubSpot pool and handled per
ADR-0004/0009 (block that org's HubSpot slice, `pool_degraded` its siblings).

The consequence is not obvious and is product-visible. Given the pre-existing Sonic-infrastructure data
gaps this build inherits — data-pipeline signal (`reporting_ingestion_runs`) exists for only **5 of 13**
in-scope orgs (RK5), and **≥2** in-scope orgs have **no** warehouse schema at all (RK3) — most orgs will
have at least one non-`computed` upstream category, so most orgs will be unmeasurable for the HubSpot pool.
Once the storage/shared-infra/data-pipeline producers are wired into the orchestrator (ADR-0011,
RK-ORCH-UNWIRED — today this is masked because those three categories Block wholesale for everyone),
**HubSpot will compute for only the small subset of orgs whose four upstream categories are all Computed,
and Block/`pool_degraded` for the rest — even when the HubSpot bill itself is present.**

This is a genuine design fork, not merely arithmetic. ADR-0004 adjudicates the case where a pool's *own*
proxy metric is unmeasurable; it did not contemplate a pool whose "metric" is *another set of categories'
completeness*. Two readings exist:
- **(a)** An org with an incomplete upstream allocation is unmeasurable for the HubSpot pool → block +
  degrade (the shipped behavior; the deterministic extension of ADR-0004).
- **(b)** Allocate HubSpot on the *partial* upstream allocation an org does have (i.e. treat a partial
  denominator as measurable).

Reading (b) is dangerous: allocating HubSpot against an org's partial-and-known-incomplete upstream total
would silently push a real bill onto whichever orgs happen to have the most Computed upstream categories —
the same cost-shifting-onto-the-measured-orgs defect ADR-0004 exists to make visible, and a close cousin of
ADR-0012's numerator-honesty case (treating an unmeasurable input as a usable zero/partial). The plan's
`RK-HUBSPOT-CASCADE` flagged this as a "consequence, not a decision" and, in its own self-assessment, noted
that judgment is contestable and a stricter reading would mint an ADR now rather than wait. Left recorded
only as a `Status: RESOLVED` line in `tasks.md`'s DG-HUBSPOT-CASCADE, this precedent-setting, product-visible
decision had no durable home — the same single-source, self-certified shape that already failed this project
once (design.md's withdrawn T3 sign-off).

## Decision

1. **HubSpot is allocated on reading (a): an org with any non-`computed` upstream category
   (`llm`/`infra_storage`/`infra_shared`/`data_pipeline`) is unmeasurable for the HubSpot spend-share pool
   for that period**, and is handled exactly as ADR-0004/0009 handle any unmeasurable org — its HubSpot
   slice is Blocked, and every other org's HubSpot slice for that period carries `pool_degraded=true` with
   the standard caveat. HubSpot legitimately Blocking/`pool_degraded` for most in-scope orgs at launch is the
   **expected, honest** state, driven by the sparse data-pipeline signal (RK5) and unmapped warehouse
   schemas (RK3), not a defect in this build.

2. **This records the sponsor's DG-HUBSPOT-CASCADE confirmation (2026-07-18)**, which reviewed exactly this
   outcome and confirmed it as-is: no partial-upstream allocation for v1. This ADR **does not change any
   behavior or reverse any decision** — it gives that confirmation a durable, independently-verifiable home,
   because a bare `tasks.md` status line is not an adequate record for a precedent-setting, product-visible
   ruling. (This is the mild tension with tasks.md's "no new ADR needed" note on DG-HUBSPOT-CASCADE; that
   note was about not needing a decision to *build the default*, which remains true — this ADR records the
   confirmation, it does not gate the build.)

3. **Reading (b) is explicitly out of scope for v1.** Allocating HubSpot on partial upstream allocation is a
   future decision that, if ever adopted, requires its own **superseding** ADR — it is not a bug to be
   "fixed" by treating incomplete upstream allocation as $0 or as a partial-but-usable denominator (either
   would reintroduce the RK-ZERO-BILL / RK2 cost-shifting this project exists to eliminate).

## Consequences

- C5 (vendor/SaaS compute) and C6 (UI) build the ADR-0004/0009 default; no code change and no new gate. The
  outcome is surfaced honestly on the R9 gaps view and covered by R16's honesty copy (a heavily-populated
  blocked list at launch is expected, not an error) — which requires RK-ORCH-UNWIRED to be fixed first, so
  that HubSpot's blocks reflect genuine data availability rather than an unwired code path (ADR-0011).
- HubSpot cost figures at launch cover only the small set of fully-upstream-Computed orgs. Coverage improves
  automatically as `org_warehouse_map` (RK3, F3) and the data-pipeline signal (RK5) improve — it is not a
  fixed ceiling, and needs no HubSpot-specific rework to widen.
- Sets precedent, consistent with ADR-0004/0009's own stated purpose: any future cost category allocated by
  a **spend-share of already-allocated cost** treats an org with an incomplete upstream allocation as
  unmeasurable for that pool, rather than allocating against a partial denominator. A different treatment is
  a fresh, superseding decision.
- If a later sprint (Phase 3) finds this blocks materially more of the real bill than expected, that is a
  reason to reconsider reading (b) with its own ADR — the same "watch the real frequency before adding
  complexity" posture ADR-0012 takes for its sibling edge case.
