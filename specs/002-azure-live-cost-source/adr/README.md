# ADRs for this spec

(#5, 2026-07-26 audit) This directory has no real ADRs of its own — only the unfilled
`0001-example-decision.md` template. That is not an oversight to fix by writing new files
here: this repo's actual, established convention (unchanged by this note) is that **every**
ADR, regardless of which spec introduced it, is numbered sequentially and filed under
[`specs/001-sonic-cost-dashboard/adr/`](../../001-sonic-cost-dashboard/adr/) — dozens of
in-code docstrings already cite ADRs by that exact path, so moving files to match spec
ownership would break those references for no real benefit.

This spec's own decision:

- [ADR-0030](../../001-sonic-cost-dashboard/adr/0030-azure-live-source-carveout-and-pool-degraded-numerator-extension.md) — Azure-only carve-out of the rejected live-billing non-goal, and `pool_degraded` extends to an incomplete (Azure-sourced) pool numerator.

If you're adding a new ADR for work scoped to this spec, file it in
`specs/001-sonic-cost-dashboard/adr/` following the existing numbering, then add a link here.
