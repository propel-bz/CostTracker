# ADR 0003: Period is a calendar month; the 6-hour job recomputes the current month in place

Status: accepted

## Context

R1 requires recomputation every 6 hours. R3 requires re-running an already-computed period to
update *that period's* figures in place without duplicating. R7 requires totals over a selectable
date range with period-over-period change. These pull in two different time granularities:

- The **manual bill totals** (storage, shared-infra, data-pipeline, and each vendor bill) are, per
  the PoC and the persona note, supplied as **monthly** dollar amounts once invoices land.
- **LLM cost** (Langfuse) and the **proxy metrics** are continuous and can be sliced arbitrarily.

A period unit must be chosen that (a) aligns with the only dollar inputs the four
manual categories will ever have (monthly bills), (b) lets the 6-hour cadence keep figures fresh,
and (c) gives R7 a natural "previous period" for its delta.

## Decision

**The period is a calendar month** (stored as the first day of the month). Each scheduled
(or on-demand) run recomputes the **current month to date** in place, upserting on
`UNIQUE(org_id, cost_type, vendor_slice, period)`. Period-over-period (R7) means
month-over-month. Prior months are recomputed only when a run is explicitly targeted at them
(e.g. a manual bill total arrives late for last month), again in place.

Within a month, a category's figure is the honest month-to-date value and grows as the month
progresses; the 6-hour cadence (R1) keeps that month-to-date figure and the job/LLM freshness
current. A manual-total-dependent category stays **blocked** until that month's total is entered
(R6), then flips to computed on the next run.

## Consequences

- The manual monthly bills map 1:1 onto the period unit; no proration or sub-month bill allocation
  is needed in v1.
- R3's "update in place" is a direct consequence of the monthly key + upsert; re-running is safe
  and idempotent.
- **Trade-off:** intra-month figures for manual-total categories are blocked for most of the month
  (the bill arrives after month close), so a freshly started month legitimately shows many blocked
  cells — which is exactly the "expected, honest" state R16 tells the UI to explain. This is a
  feature of the honesty model, not a bug.
- Choosing month as the unit shapes `cost_fact`'s key, the API's range semantics, and the
  delta definition, so it is recorded as hard-to-reverse: changing to, say, weekly periods later
  would require re-keying history and redefining every view's PoP.
- If the sponsor later wants sub-monthly trend on LLM specifically (the one continuous source),
  that is an additive future view, not a change to this period model.
