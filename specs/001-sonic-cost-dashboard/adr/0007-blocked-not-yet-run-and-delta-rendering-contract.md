# ADR 0007: Blocked / Not-yet-run rendering contract, and unattributed-spend Blockability

Status: accepted — ratified by sponsor 2026-07-18. Supersedes nothing; resolves DG2 (tasks.md).
Replaces design.md's withdrawn "T3 — Decision Record" as the durable artifact plan.md C5 should
point to (plan.md's dangling reference to that removed section is corrected by this ADR).

## Context

ADR-0004 already settles that a shared-pool figure is never coerced to `0` when its input is
missing (denominator honesty). What was not settled in a durable, independently-verifiable
artifact is the exact *rendering* contract for the same class of problem in two other surfaces:
a period-over-period delta (R7) and a trend (R8), plus a related, previously uncovered gap in
unattributed LLM spend (R11). A prior draft of `design.md` asserted sponsor sign-off on this
inline, but a later ux-designer pass found no independently-verifiable evidence of that sign-off
anywhere else in the repo and correctly withdrew the claim per constitution rule 3 (no actor
marks its own work as verified) — this ADR is the actual, durable record that closes that gap.

Three sub-questions:

- **OQ-R7-2** — how does a period-over-period delta render when either side is Blocked or
  Not-yet-run? A naive `Blocked → 0` in the diff reintroduces the silent-zero bug inside delta
  math, one level down from the base figure.
- **OQ-CROSS-1 / OQ-R8-1** — is "Not-yet-run" (a period no run has ever attempted) a distinct
  third state from "genuinely Blocked," both in API responses and trend rendering? Conflating
  them blurs the exact "gap vs. real result" distinction R2/G2 exist to protect.
- **OQ-R11-1 / OQ-R11-2** — is unattributed LLM spend itself Blockable? Today's data model
  (`unattributed_llm`) only represents a computed row — a Langfuse outage would render as a real,
  computed `$0`, which is the silent-zero bug relocated into the one figure R2's per-org-per-
  category model doesn't otherwise cover. And when total LLM spend is genuinely `$0`, what does
  the unattributed *percentage* render (the ratio is undefined, not `0%`)?

## Decision

1. **Delta/trend rendering (OQ-R7-2):** a period-over-period delta or trend point with a Blocked
   or Not-yet-run operand renders as its own explicit non-numeric state (e.g. `delta_state:
   "blocked"` / `"not_yet_run"`), **never** computed against an implicit `0`. Applies uniformly
   to matrix cells, the totals row, and the vendor/SaaS composite delta.
2. **Not-yet-run is a distinct third state (OQ-CROSS-1/R8-1):** Computed / Blocked / Not-yet-run
   never share a glyph, a color, or a JSON state value. A Blocked point mid-trend renders as an
   explicit gap marker and is never connected by an interpolated line through the missing value.
   Not-yet-run periods are simply absent from a trend/matrix row rather than rendered at all.
3. **Unattributed LLM spend becomes period-level Blockable (OQ-R11-1/2):** when Langfuse is
   unreachable for a period, `unattributed_llm` for that period is `state='blocked'` (schema
   change from the current computed-only model), not a computed `$0`. When total LLM spend for a
   period is genuinely `$0`, the unattributed percentage renders as an explicit `"n/a"` /
   `pct_of_llm: null` — never `"0%"`, since the ratio is undefined, not zero.
4. **API/UI parity (R18):** all three rules above apply identically to the JSON API and the
   dashboard UI — the same state value, the same non-numeric delta representation, on both
   surfaces. A script consumer and a browser viewer see the same contract.

## Consequences

- `unattributed_llm`'s schema needs a `state` column (or equivalent) it didn't previously have —
  a small, real change to F1/C2's already-implemented scope, not just a rendering-layer change.
- W2 (read API), W5 (totals view), W6 (org-detail view), and W9 (unattributed view) are unblocked
  by this ADR and may now be built against a settled contract instead of a developer's guess.
- plan.md C5's reference to "design.md's T3 decision record" should be corrected to point at this
  ADR; design.md's own withdrawn section stays withdrawn (correctly) as a self-certification risk,
  not restored.
- This is the second time a rendering-contract question for this project needed a sponsor ruling
  (the first was the original T3, now split/refined into this ADR) — a pattern worth naming for
  future specs: "how does a gap render in a derived figure (delta, trend, ratio), not just the
  base figure" is a recurring category of decision-gate, not a one-off.
