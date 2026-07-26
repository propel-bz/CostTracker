# ADR 0039 — `vendor_usage` (Parallel.ai + E2B) is excluded from the HubSpot spend-share denominator this round

Status: accepted — architect decision 2026-07-24 (spec 004). Append-only. Composes with ADR-0037 (the new
`vendor_usage` cost_type) and the HubSpot spend-share proxy established in 001 (ADR-0004/0013,
`app.compute.vendor_saas.compute_hubspot_slice`) and extended cross-grain in spec 003 (BC6,
`compute_allocated_so_far_excl_vendor` / `_for_month`). Reverses no prior ADR.

## Context

HubSpot's cost is allocated by a **spend-share** proxy: each org's HubSpot share is proportional to its
"already-allocated spend excluding vendors" — today the sum of the four non-`vendor_saas` categories
(`llm`, `infra_storage`, `infra_shared`, `data_pipeline`), with an org treated as **unmeasurable** (`None`)
if **any** of those is not Computed (`compute_allocated_so_far_excl_vendor`; and, for the dual-cadence
month-run, `compute_allocated_so_far_excl_vendor_for_month`, which reads already-persisted daily rows
month-to-date).

ADR-0037 adds `vendor_usage`, a fifth day-grain non-`vendor_saas` cost_type with a real per-org dollar
figure. It is therefore a **candidate** to be summed into HubSpot's "already-allocated spend" denominator.
The question: does it join that denominator now?

Tension:

- **Including it** makes the spend-share marginally more complete, but changes a shipped, verified behavior;
  couples the new day-grain `vendor_usage` ticket to the `vendor_saas`/HubSpot month-run cross-grain read
  (`_read_daily_cost_fact_rows_for_month` would have to also read `vendor_usage`, and the month-to-date
  measurability rule would newly require `vendor_usage` Computed for every elapsed day); and expands the
  "unmeasurable if any day is missing/blocked" surface — a real usability cost (spec 003 already had to walk
  back the whole-month reading to month-to-date for exactly this reason).
- **Excluding it** keeps the shipped HubSpot behavior and the `vendor_saas` compute path **untouched by the
  `vendor_usage` ticket** (preserving ticket disjointness), at the cost of HubSpot's spend-share ignoring
  Parallel.ai/E2B spend. HubSpot's spend-share is already an approximation, and `vendor_usage` is a small
  fraction of total spend, so the distortion is minor and defensible.

## Decision

**`vendor_usage` is NOT summed into HubSpot's spend-share denominator this round.**
`compute_allocated_so_far_excl_vendor` and `compute_allocated_so_far_excl_vendor_for_month` keep their
current four-category list (`llm`, `infra_storage`, `infra_shared`, `data_pipeline`) **unchanged** — the
`vendor_usage` ticket does not touch them. This is a deliberate scope boundary, not an oversight.

## Consequences

- The `vendor_usage` implementation ticket touches **none** of the `vendor_saas`/HubSpot/`compute_allocated_*`
  code, keeping it cleanly separable from the Customer.io ticket (which also touches only `vendor_saas`).
- HubSpot's spend-share slightly under-represents total allocated spend (it omits Parallel.ai/E2B). Given
  HubSpot's proxy is already heuristic and `vendor_usage` is small, this is an accepted, documented
  approximation, not a fabrication — every affected figure remains a real spend-share of a real denominator,
  just a denominator that (by decision) excludes `vendor_usage`.
- **Precedent set:** a new cost category does not automatically join HubSpot's spend-share denominator;
  inclusion is an explicit, separate decision. A future ticket may revisit including `vendor_usage` (and
  would then own the cross-grain month-to-date measurability implications and re-verification).
- Reverses no prior ADR.
