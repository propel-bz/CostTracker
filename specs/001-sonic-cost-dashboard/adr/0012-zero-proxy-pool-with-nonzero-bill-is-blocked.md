# ADR 0012: A zero proxy-pool denominator against a nonzero bill stays Computed-$0.00 for v1,
knowingly accepted, flagged for next-sprint reconsideration

Status: **accepted** — ratified by sponsor 2026-07-18. The sponsor selected the Computed-$0
reading (this ADR's own Consequences section anticipated this outcome and required it be recorded
explicitly, not accepted silently — see "Decision" below for the recorded reasoning and the
next-sprint follow-up this ruling requires). References ADR-0004 (`accepted`, denominator
honesty) and ADR-0007 (`accepted`, Blocked is first-class), which it complements on a different
axis; supersedes and edits nothing.

## Context

The four proxy-allocated pool categories (storage byte-share, shared-infra byte-share,
data-pipeline row-count share, and the three vendor/SaaS slices — Fathom/Notion word-count share,
HubSpot spend-share) all allocate a real manual bill across in-scope orgs by
`org_metric / pool_total`. ADR-0004/0009 settled the case where *one org's* proxy metric is
**unmeasurable** ("show-but-flag": block that org's cell, flag the siblings `pool_degraded`).

A different, un-ruled case sits one layer over: the manual bill is **present and nonzero**, but the
measured pool total is **genuinely 0** — every in-scope *measurable* org's proxy metric is a real,
observed zero for the period (no meetings this month, no ingested rows, zero warehouse bytes on
every mapped schema, etc.). This is not the ADR-0004 unmeasurable case: every org measured fine and
measured zero.

The shipped code (verified in `app/compute/vendor_saas.py` lines 200-226, and structurally
identical in `app/compute/storage_shared_infra.py` and `app/compute/data_pipeline.py`) resolves
`share = value / total` with a `total == 0` guard that falls through to `share = 0`, then computes
`amount = 0 * bill = $0.00` **Computed** for *every* org. `vendor_saas.py`'s own comment flags this
as an unresolved, product-shaped decision — one existing test
(`test_ac3_measured_zero_is_computed_not_blocked`) asserts the Computed-$0 outcome, and QA review
raised the competing reading as an untested risk — and states plainly that "picking one
unilaterally here would be a product-shaped call this ticket's actor isn't positioned to make
silently (same category of decision as [ADR-0004]'s pool ruling)."

The competing reading is the correct one against this project's own reason to exist. A nonzero bill
was really paid. Allocating **$0.00 to every org** means the per-org cost figures sum to $0.00
while a real bill of $X exists — the bill silently vanishes from per-tenant attribution. That is
the exact defect the project was chartered to kill (a fabricated `$0.00` standing in for a cost
that is real but unattributable, so it invisibly shifts onto "nobody"), just relocated from a
missing-data gap into a zero-denominator numerator. It would read on the dashboard as "every org
costs $0 for storage this month" next to a real storage invoice — an SC2 "100% computed" green
that is a lie. Nothing in ADR-0004, ADR-0007, ADR-0009, or design.md addresses it; it is a live,
un-recorded fork.

The legitimate Computed-$0 case is narrower and must stay legal: when the **bill itself is $0** (a
real zero bill) and the total is 0, `$0.00 Computed` for every org is correct and honest — it
reconciles. The defect is specifically **bill > 0 AND measured pool total == 0**.

## Decision

For every proxy-allocated pool (storage, shared-infra, data-pipeline, and each vendor/SaaS slice),
in a given period:

1. **Bill present-nonzero, pool total > 0** → normal share allocation. Unchanged. (`pool_degraded`
   per ADR-0004/0009 still applies if a sibling org was unmeasurable.)
2. **Bill present and $0.00, pool total == 0 (or > 0)** → Computed `$0.00` for the measurable
   orgs. This is a legitimate whole-pool zero — a real bill of nothing reconciles to per-org
   figures of nothing. Stays Computed, never Blocked. Not in dispute.
3. **Bill present-nonzero, measured pool total == 0** → **stays Computed `$0.00` for v1, as
   already shipped.** The sponsor knowingly accepted this rather than adopting the Blocked
   alternative this ADR originally recommended (see "Context" above for the full reasoning on why
   Blocked would have been the stricter reading). This is a deliberate, recorded acceptance, not a
   silent gap: **a real, nonzero bill can render as $0.00 across every org in this specific edge
   case** — a category where every in-scope org had zero measured activity in a period someone
   still paid a bill for. No code change is required for this ticket; `test_ac3_measured_zero_is_
   computed_not_blocked` and its structural siblings in `storage_shared_infra.py`/
   `data_pipeline.py` are correct as shipped and need no revision.
4. **Bill absent** → already Blocked "monthly total not supplied" (R6), unchanged; this ADR does
   not touch that path.

**Follow-up required, not optional:** this decision is explicitly flagged for reconsideration in
the next sprint, not closed permanently. Track it as forward work in `spec.md`'s later-work list
(added alongside this ADR) so it is not lost between sprints — see spec.md "Deferred to next
sprint."

## Consequences

- No code change ships from this ADR — decision 3 matches the already-shipped behavior. The three
  pool modules' `total == 0` branch is unchanged.
- SC2's "computed-or-blocked, zero silent `$0.00`" guarantee (R2/G2) has one known, sponsor-
  accepted exception: a nonzero bill against a genuinely-zero measured pool renders as a real
  `$0.00` for every org, not a fabricated stand-in for missing data in the R2 sense — the
  distinction being that this Computed-`$0.00` is *known and explicitly accepted*, not silently
  defaulted. Anyone reading `cost_fact` for this edge case should be aware of this ADR.
- **This is the recorded reasoning the "Consequences" section of the original proposal required
  before accepting Computed-$0 silently:** it knowingly tolerates a bill that does not reconcile
  to the per-org figures shown, in exchange for not adding Blocked-pool complexity to v1 before
  it's clear how often this edge case actually occurs in real cost history. If it turns out to
  happen often (i.e., it is not actually a rare edge case), that is itself a reason to revisit this
  ADR sooner than "next sprint" — a signal worth watching for during Phase 3, not just a deadline.
- Low blast radius, as originally assessed: this is a genuine edge case (every in-scope org
  measuring zero activity in a category someone still paid for), so the practical impact of
  deferring the stricter Blocked behavior is expected to be small in v1's actual data.
