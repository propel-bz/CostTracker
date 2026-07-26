# ADR 0004: Blocked is a first-class state, and shared-pool denominators must be honest

Status: accepted — ratified by sponsor 2026-07-18, "show-but-flag" (see Decision §3)

## Context

The entire project exists because the PoC "silently reports `0` cost for orgs missing a specific
ingestion table — invisibly shifting those orgs' true cost onto others," and because "a data gap
and a genuine zero currently look identical." R2 mandates that every org×category be **exactly
one** of a real sourced figure or an explicit blocked-with-reason record, never a fabricated
`$0.00`. SC2 verifies this by direct query.

There is a subtler version of the same bug that R2's wording does not fully resolve. Four
categories are allocated by dividing a real bill by a **pool total**: storage-byte share,
shared-infra (same byte ratio), data-pipeline (row-count share), and HubSpot (spend-share). The
share for org *i* is `metric_i / sum(metric over in-scope orgs)`. If one in-scope org is
**unmeasurable** (no warehouse schema — the exact PoC bug — or an unreachable source), then:

- Blocking only that org's cell (satisfying R2 at the cell level) but still computing the other
  orgs' shares against a denominator that omits it means the blocked org's *true* share is
  silently redistributed onto the remaining orgs. Their cells say `computed`, but the numbers are
  wrong in exactly the cost-shifting way the project condemns — the defect has moved from a
  visible `$0` cell into the denominator.

R4 ("isolate one org's failure, still compute and report the others") and R2/Problem ("never
shift cost invisibly") are in direct tension in this case, and the spec does not adjudicate it.

## Decision

1. **Blocked is a first-class, persisted state.** `cost_fact.state='blocked'` with a
   `blocked_reason`; `amount_usd IS NULL` iff blocked (enforced by CHECK). A measured zero is
   `0.00` + `computed`. Blocked records are queryable and drive the gaps view (R9). This is
   non-negotiable and settled.

2. **Denominator honesty for shared pools.** When any in-scope org's proxy metric for a pool is
   unmeasurable for a period, the orchestrator (a) blocks that org's cell for that
   category/period, **and** (b) marks every other org's cell in that same pool/period with
   `pool_degraded=true`, surfaced on the gaps view as "pool incomplete — remaining shares computed
   on a partial denominator, and may overstate the shown orgs." The degraded flag makes the
   arithmetic weakness visible instead of hidden.

3. **Ratified by sponsor, 2026-07-18: show-but-flag.** A degraded pool still *shows* the
   remaining orgs' figures, each flagged `pool_degraded=true` per §2 above, rather than blocking
   the whole pool until every in-scope org is measurable. Chosen over "block-the-pool" because a
   fully blocked pool at launch — when several orgs lack warehouse schemas (RK3) — would black
   out storage/shared-infra/pipeline for everyone and bury real signal; the degraded flag plus
   R16's honesty copy preserves both the signal and the caveat. This was the architect's
   recommendation, now sponsor-accepted rather than merely proposed.

## Consequences

- SC2's "exactly one of two states, zero silent `$0`" holds at the cell level unconditionally.
- The redistribution bug becomes *visible* (a `pool_degraded` flag and a gaps-view line) rather
  than silent — the strongest available fix short of blocking whole pools.
- Under the recommended "show-but-flag," a shown figure in a degraded pool is explicitly labeled
  as possibly overstated; consumers (and the JSON API, R18) must carry the flag so scripts don't
  treat a degraded figure as clean.
- If the product-owner chooses "block-the-pool" instead, launch will show large blocked regions
  until `org_warehouse_map` (RK3) is complete for all in-scope orgs — acceptable under R16's
  framing but a very different launch appearance. Whichever is chosen, it sets precedent for how
  every future proxy-allocated category handles an incomplete pool, which is why it is an ADR and
  not a code comment.
