# ADR 0010: Vendor/SaaS composite cell renders Blocked and pool_degraded as distinct,
independently machine-readable facts

Status: accepted — ratified by sponsor 2026-07-18. Clarifies ADR-0004/ADR-0009 (both `accepted`)
at the composite-cell/trend-point/API-response level, which neither addressed (both are written
at the single-slice level). Resolves tasks.md DG-VENDCELL / design.md Revision 3 OQ-R6-4.

## Context

ADR-0009 extends `pool_degraded` to the Fathom and Notion word-count pools, alongside HubSpot
spend-share (already in scope) and the three non-vendor pools ADR-0004 names directly. A single
org's vendor/SaaS figure for a period is the sum of up to three independent slices (Fathom,
Notion, HubSpot per R6), each independently Computed or Blocked, and each independently subject
to `pool_degraded` per ADR-0004/0009. That means a single composite cell can carry two
*orthogonal* caveats simultaneously and about *different* vendors — e.g. HubSpot's bill is
missing entirely for this org this period (Blocked, R6's existing "+N vendor blocked" case), while
Fathom's figure computed successfully for this org but is flagged `pool_degraded` because a
*different* in-scope org's Fathom word-count was unmeasurable this period (ADR-0009). Neither
ADR-0004 nor ADR-0009 was written with the composite cell, its trend point, or its JSON
representation in view — both are scoped to a single slice/pool. Left undesigned, a developer
default is likely to show only the more visible condition (a partial dollar sum for the Blocked
vendor) and drop the degraded flag silently, which is exactly the "looks clean, isn't fully
trustworthy" failure `pool_degraded` exists to prevent — now recurring one level up, in the one
cell type that aggregates multiple independently-stateful slices.

## Decision

The vendor/SaaS composite cell, its trend point, and its JSON representation communicate every
distinct caveat present among its slices, never collapsing to a single indicator when more than
one applies:

1. **UI:** the matrix cell shows the partial dollar figure (sum of Computed slices, per R6)
   followed by a compact, per-fact qualifier naming each condition and the vendor(s) it applies
   to distinctly — e.g. `$340 · HubSpot blocked · Fathom degraded`. A cell with only one condition
   shows only that one; a cell with both a Blocked slice and a degraded slice shows both. Trend
   points follow the same rule and never collapse two distinct conditions into one ambiguous
   glyph.
2. **API (R18 parity):** the JSON response exposes `blocked_slices` and `degraded_slices` as
   separate fields (each an array naming the affected vendor(s)), not a single combined status
   string — so a script consumer can distinguish "this figure has a missing vendor" from "this
   figure has a degraded vendor" from "this figure is fully clean" without parsing UI text.
3. **No severity ranking that hides information.** Blocked and `pool_degraded` are reported
   independently; neither suppresses the other when both are present on different slices of the
   same composite cell.

## Consequences

- W5 (totals view) and W6 (org-detail/trend view) must render both qualifiers when both are
  present, not just the more severe one — a real (small) increase in UI complexity over a
  single-indicator design, accepted because it preserves the same honesty guarantee `pool_degraded`
  and R6's per-vendor blocking already established at the single-slice level.
- The API's `blocked_slices`/`degraded_slices` fields are additive to the existing per-slice
  detail already implied by R6/R18 parity — no existing field changes shape.
- This closes design.md Revision 3's #1 highest-risk open item; W5/W6 may now build the composite
  cell against a settled contract instead of a developer default.
- Sets precedent, consistent with ADR-0004/0009's own stated purpose: any future cell type that
  aggregates multiple independently-stateful slices reports each distinct condition, never
  collapsing to a worst-case-only indicator.
