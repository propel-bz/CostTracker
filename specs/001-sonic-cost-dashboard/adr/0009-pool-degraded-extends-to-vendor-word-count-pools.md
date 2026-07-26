# ADR 0009: `pool_degraded` (ADR-0004) extends to the Fathom/Notion word-count pools

Status: accepted — ratified by sponsor 2026-07-18. Clarifies ADR-0004 (`accepted`); does not
edit or supersede it — ADR-0004's text is unchanged, this ADR closes a scope ambiguity its
Context section left open. Resolves tasks.md DG-P6 / design.md Rev 2 OQ-R6-2.

## Context

ADR-0004's Decision (§2, "Denominator honesty for shared pools") establishes that when any
in-scope org's proxy metric for a shared-cost pool is unmeasurable for a period, the orchestrator
(a) blocks that org's cell, and (b) marks every other org's cell in that same pool/period with
`pool_degraded=true`, surfaced on the gaps view with mandated caveat copy. ADR-0004's own Context
section, when motivating this rule, names four pools explicitly: storage byte-share, shared-infra
byte-share (same byte ratio), data-pipeline row-count share, and HubSpot spend-share. It does not
mention the Fathom or Notion word-count-share pools anywhere.

That silence is an omission, not a deliberate exclusion — nothing in ADR-0004's reasoning
distinguishes word-count share from the four named pools in any way that would justify treating
it differently. Both spec.md (R5, "shared-cost pool calculation (storage-byte share, row-count
share, **word-count share**, vendor spend-share)") and plan.md (C3, listing "word-count share" as
one of the shared-pool ratios computed the same way as the other three) classify word-count share
as a pool of the identical class: a real bill divided by `metric_i / sum(metric over in-scope
orgs)`. design.md Revision 2 ranked this ambiguity its #2 highest risk (OQ-R6-2), because an
unflagged degraded Fathom/Notion figure would silently reproduce the exact redistribution defect
ADR-0004 exists to make visible — just scoped to two vendors instead of zero.

## Decision

`pool_degraded` (ADR-0004 §2) applies to **all five** proxy-allocated shared-cost pools without
exception: storage byte-share, shared-infra byte-share, data-pipeline row-count share, Fathom
word-count share, Notion word-count share, and HubSpot spend-share. When any in-scope org's
word-count metric for Fathom or Notion is unmeasurable for a period (missing API key, unreachable
source, or any other cause), that org's slice is Blocked, and every other org's Fathom/Notion
slice for that period/pool is marked `pool_degraded=true` with the same mandated caveat copy
ADR-0004 requires elsewhere ("pool incomplete — remaining shares computed on a partial
denominator, and may overstate the shown orgs").

No distinction is drawn between "proxy pools with an industry-standard metric" and "proxy pools
using an unvalidated hypothesis metric" (RK4 already flags Fathom/Notion word-count as
provisional) — denominator honesty is about whether the *arithmetic* is complete, not about how
well-validated the underlying proxy metric is. A provisional proxy computed on an incomplete
denominator is doubly uncertain, which is a reason for *more* caveat visibility, not less.

## Consequences

- C5 (vendor/SaaS compute) implements the identical `pool_degraded` mechanism C3/C4 already
  implement for the other three pools — no separate code path, no separate ruling to track.
- The cost-gaps view (R9) and the caveat copy requirement (part of the same content obligation as
  R16) must render the degraded caveat for Fathom/Notion exactly as they do for the other pools —
  no vendor-specific exception in the UI or API.
- This closes design.md Rev 2's #2 highest-risk open question; no further ambiguity remains
  between ADR-0004's Context prose and spec.md R5 / plan.md C3's enumeration of shared pools.
- Sets a precedent, matching ADR-0004's own stated purpose: any future proxy-allocated cost
  category added to this app carries `pool_degraded` by default, not by a fresh per-category
  decision each time.
