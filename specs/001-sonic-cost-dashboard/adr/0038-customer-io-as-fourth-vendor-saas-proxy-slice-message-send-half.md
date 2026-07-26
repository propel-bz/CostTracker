# ADR 0038 — Customer.io joins `vendor_saas` as a fourth manual-bill × proxy-share slice; message-send proxy = delivered-email-row count

Status: accepted — architect decision 2026-07-24 (spec 004, resolving R6/R7 and the sponsor-delegated
proxy-metric sub-choice). Append-only. **Extends** ADR-0033 (adds a fourth `vendor_saas` slice value) and
composes with ADR-0004/0009 (shared-pool denominator honesty — Customer.io inherits it unchanged),
ADR-0011 (sole writer), ADR-0031 (`vendor_saas` stays month-grain). Reverses no prior ADR.

## Context

Spec 004 R6–R8 require Customer.io's **message-send** cost allocated per org. Verified this pass:

- **No confirmed per-message dollar rate exists** for Customer.io, so — unlike Parallel.ai/E2B (ADR-0037) —
  it cannot use a direct usage × rate figure. It must ride a manual-bill-total × proxy-share mechanism,
  which is exactly what `vendor_saas` already is (`app/compute/vendor_saas.py`, live for Fathom/Notion/
  HubSpot, gated by `app.compute.manual_totals.resolve_category_total`).
- The proxy signal is `sonic.notification` ⋈ `sonic.notification_delivery` ON
  `notification_delivery.notification_id = notification.id`, filtered to `channel='email'` /
  `status='delivered'`, grouped by `notification.org_id` (a direct column — `notification_delivery` has no
  `org_id`, so the join is required).
- **The proxy signal is thin.** `sonic.notification` and `sonic.notification_delivery` hold **162 rows
  total** (DATABASE_SCHEMA.md, 2026-07-14). Most in-scope orgs will have zero delivered emails in any given
  month → a genuinely measured zero, honest but low-confidence. Flagged, not hidden.
- Customer.io's **profile-count** billing half has no signal in Sonic yet and is out of scope (R8).
- The proxy-metric shape (delivered-row count vs distinct `recipient_user_id`) was explicitly left to the
  implementer by the sponsor. `recipient_user_id` is nullable.

## Decision

1. **Customer.io is a fourth `vendor_saas` slice `'customer_io'`**, not a `vendor_usage` slice (ADR-0037).
   Rationale: its cost mechanism is manual-bill × proxy-share (month grain), identical to Fathom/Notion/
   HubSpot — the split is by **mechanism**, not by vendor category. The total Customer.io bill is entered
   manually via the existing `manual_bill_total` CLI (`--cost-type vendor_saas --vendor-slice customer_io`);
   presence-of-row (not value) gates Computed vs Blocked, unchanged (R6). It inherits ADR-0004/0009's
   pool-degraded show-but-flag honesty for free.

2. **Proxy metric = count of delivered email-delivery rows** (not distinct `recipient_user_id`). Rationale:
   Customer.io's message-send cost scales with **sends**, not with distinct recipients — an org that sends
   10 messages to one user costs ~10× an org that sends 1, and a distinct-recipient count would collapse
   that. Delivered-row count also avoids dropping rows with a NULL `recipient_user_id`. The metric is a real
   measured usage count that splits the manually-entered total, exactly as word-count splits Fathom/Notion.
   Wired as `resolve_customer_io_deliveries(...) -> {org_id: Decimal(count)}` + a `compute_customer_io_slice`
   wrapper mirroring `compute_fathom_slice`, added to `compute_vendor_saas_slices`'s row list, with
   `customer_io` added to `vendor_saas.VENDOR_SLICES` and `CATEGORY_SLICES['vendor_saas']`.

3. **Schema (migration `0015`, ADR-0008):** widen `manual_bill_total`'s and `cost_fact`'s `vendor_slice`
   value CHECKs and `cost_fact`'s slice/cost-type match CASE (`vendor_saas` branch) to admit `customer_io`.
   The `manual_bill_total_vendor_slice_matches_cost_type` and month-start CHECKs are unchanged
   (`customer_io` is a `vendor_saas` slice → satisfies both). `records.py`'s `VENDOR_SAAS_SLICES` gains
   `customer_io`.

4. **Informational (org 65/780) figures for Customer.io are NOT produced this round.**
   `internal_org_cost_fact` and `internal_org_cost.compute_vendor_saas_informational_records` hardcode
   fathom/notion/hubspot; they are left untouched. Absence is honest (no fabricated informational row); a
   future ticket wanting them must widen `internal_org_cost_fact`'s CHECK and the informational path.

## Consequences

- Maximal reuse: Customer.io is one more slice on a live, tested mechanism — one `resolve_*` function, one
  thin wrapper, and lockstep additions to the duplicated slice lists (enumerated in `plan.md`). No new
  cost_type, no grain change, no new honesty model.
- **Low-confidence proxy (162 total rows).** Customer.io's per-org allocation will concentrate on the few
  orgs with delivered emails and be `$0.00`/thin for the rest. This is an honest reflection of the available
  signal, not a defect — but it is a materially weaker proxy than word-count for Fathom/Notion, and consumers
  of the figure should treat it as such. Flagged in `plan.md` Risks.
- Delivered-row vs distinct-recipient is a reversible read-time choice (one SQL change) if the sponsor later
  prefers recipient-based allocation; recorded here so the choice is explicit, not accidental.
- Does not reverse any prior ADR; extends ADR-0033's slice set. `vendor_saas`'s ADR-0031 month-grain
  carve-out is preserved — only the slice **set** grows, the grain does not change.
