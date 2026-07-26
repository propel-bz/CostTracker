# Spec: Sonic Cost Dashboard — Standalone App + Automated Ingestion (v1)

Owner: product-owner · Status: APPROVED — sponsor sign-off 2026-07-18; AMENDED 2026-07-18
(auth/access-control deferred — see "Deferred to next sprint" below)

## Problem

Sonic runs 15 tenant orgs on shared AI/LLM, infrastructure, data-pipeline, and third-party
vendor services, but has no reliable way to see what each tenant actually costs the business,
reconciled to real bills. The only existing tool is a proof-of-concept script that computes
cost for one org at a time, requires a person to manually supply dollar totals via CLI flags on
every run, and contains a bug that silently reports `0` cost for orgs missing a specific
ingestion table — invisibly shifting those orgs' true cost onto others. There is no unattended,
recurring, dashboard-visible source of per-tenant cost truth, and today there is no way to tell
"this cost is real" from "this cost is unknown" — a data gap and a genuine zero currently look
identical.

The five cost categories in scope are: **LLM inference** (from Langfuse usage), **data
pipeline**, **vendor/SaaS** (Fathom, Notion, and HubSpot — tracked as three separately-billed
vendors within this one category), **infrastructure storage**, and **infrastructure shared
fees**. LLM inference (Langfuse) and, as of spec 002, `infra_storage`, `infra_shared`, and
`data_pipeline` (Azure) now have live, automatic data sources. Vendor/SaaS (Fathom, Notion,
HubSpot) still depend on a monthly dollar total entered by a person — no billing API exists for
any of them. `infra_storage`, `infra_shared`, and `data_pipeline` are now sourced live from Azure
(see spec 002) rather than manual entry; Azure Cost Management's own Query API remains unavailable
for this subscription's offer type, but a working per-resource cost estimate supplies these
categories instead.
This is a data-availability fact, not a defect to be engineered around in v1 — see Non-Goals.

## Goals

- **G1** — Produce and refresh per-tenant, per-cost-category cost figures automatically on a
  recurring schedule, with no person needed to run or feed the process on an ongoing basis.
- **G2** — Make every cost figure shown either a real, sourced dollar amount or an explicit,
  visible "blocked/unknown" state — never a fabricated `$0.00` standing in for missing data.
- **G3** — Serve results through this app's own dashboard, independent of Sonic's existing
  admin dashboard.
- **G4** — Give a user visibility into exactly which cost categories/orgs are blocked and why,
  and into the current cost-allocation method per category, without reading code or logs.
- **G5** — Let a user force an immediate refresh rather than waiting for the next scheduled run.

## Non-Goals

- Embedding or shipping this dashboard as part of Sonic's existing admin dashboard product (a
  JSON API is provided and could enable this later, but it is not an objective of this build).
- Migrating cost data to Sonic's shared production Postgres (named as a deliberate later step).
- Reconciling computed costs against actual vendor invoices/AP records.
- Tracking or displaying manual corrections to computed allocations.
- Building real SSO or embedding in Sonic's existing session system.
- Integrating live billing APIs for Fathom, Notion, or HubSpot — none exist today; the categories
  that depend on them stay manual-total-driven or blocked. (Azure is carved out of this non-goal
  as of spec 002 — Azure Cost Management's own Query API remains dead/unintegrated for this
  subscription's offer type, but a working, honesty-preserving Azure cost estimate is wired into
  the automated pipeline under spec 002's scope.)
- Per-vendor/per-connector ingestion status reporting (v1 reports one overall job's status).
- Any cache/CDN/network-fallback cost visibility (confirmed not applicable to Sonic's
  architecture).

## Users / Personas

- **Internal Sonic staff on the trusted internal network** — v1 has no login and no role
  distinction (see "Deferred to next sprint"): anyone who can reach the app can view all
  dashboard pages/API responses and trigger an on-demand refresh. Monthly bill totals are still
  supplied via a separate offline process, not through the dashboard.
- **Sponsor** — the FinOps engineer who requested per-tenant cost attribution reconciled to real bills; owns
  final sign-off on this spec.
- *(Deferred to next sprint)* **finops-admin** / **finops-read** — the originally planned
  role-gated personas (admin: full access + trigger runs; read: view-only). Dropped from v1's
  scope by explicit sponsor decision (2026-07-18); reinstated when auth work resumes.

## Requirements

Numbered for QA/task traceability. Each is written to be independently pass/fail testable.

1. **R1** — The system automatically recomputes cost data for all in-scope orgs and all cost
   categories every 6 hours, without a person initiating each run.
   *Test:* observe two consecutive scheduled runs occur without manual triggering, ~6 hours
   apart.
2. **R2** — For every in-scope org and every cost category, each run produces exactly one of:
   (a) a real, sourced dollar figure, or (b) an explicit "blocked" record stating why. A
   combination is never left in neither state, and never defaults to a fabricated `$0.00`.
   *Test:* after a run, query every (org, category) pair for that period and confirm each has
   exactly one of the two states.
3. **R3** — Re-running the computation for an already-computed period updates that period's
   figures in place; it does not create duplicate records for the same org/category/period.
   *Test:* run the job twice for the same period; record count for that period does not grow.
4. **R4** — A failure computing one org's or one category's cost (unreachable source, missing
   table, API error) is isolated to that org/category and does not prevent any other
   org/category from being computed and reported in the same run.
   *Test:* force one org's data source to fail; confirm the run completes, that org shows a
   blocked state for the affected category only, and all other orgs/categories report normally.
5. **R5** — Org 65 (trypropelai) and org 780 (propelbz) are excluded from all cost computation:
   they receive no cost figures themselves, and their usage is excluded from every shared-cost
   pool calculation (storage-byte share, row-count share, word-count share, vendor spend-share)
   used to allocate cost to other orgs.
   *Test:* confirm neither org appears with a cost figure anywhere in the dashboard/API; confirm
   a shared-pool ratio computed by hand without their usage matches system output for a
   remaining org.
6. **R6** — Categories that depend on a manually supplied monthly total (storage, shared-infra,
   and data-pipeline) require that total to be present for the relevant month before any dollar
   figure tied to it is computed; if absent, the system reports a blocked state instead of a
   partial or zero result. For vendor/SaaS specifically (Fathom, Notion, HubSpot), each vendor's
   bill is evaluated independently: an org's vendor/SaaS figure is the sum of whichever of the
   three bills are present for that period, and any missing vendor's bill produces a separate
   blocked record for that vendor's slice rather than blocking the whole category.
   *Test:* for a month missing a required total for storage/shared-infra/data-pipeline, confirm
   the affected orgs show blocked (not `$0`, not omitted) for that category. For vendor/SaaS with
   exactly one of three vendor bills missing, confirm the org shows a computed figure from the
   two present bills plus one blocked record naming the missing vendor.
7. **R7** — The dashboard shows total cost broken down by org and by cost category over a
   selectable date range, including period-over-period change.
   *Test:* select a range spanning two periods; confirm totals per org/category and a
   period-over-period delta are both visible.
8. **R8** — The dashboard provides a per-org detail view showing that org's cost summary and
   trend across all five cost categories.
   *Test:* open an org's detail view; confirm all five categories are represented (real figure
   or blocked state) with a trend over time.
9. **R9** — The dashboard provides a dedicated view listing every currently blocked cost
   category/org/period, grouped by reason.
   *Test:* seed known blocked states; confirm all appear in this view grouped by stated reason,
   none silently missing.
10. **R10** — The dashboard provides a read-only view showing, per cost category, the current
    method used to allocate/attribute cost.
    *Test:* confirm each of the five categories has a stated allocation method visible.
11. **R11** — The dashboard shows unattributed/unresolved LLM spend as a raw dollar amount
    and/or percentage, with no color-coded severity/SLA threshold applied in v1.
    *Test:* confirm the figure renders as a plain value with no threshold-based visual severity
    indicator.
12. **R12** — The dashboard shows the status and last-completion time of the overall
    cost-computation job, not a breakdown per individual data source/vendor.
    *Test:* confirm a single "last run" status/timestamp is visible; confirm no per-connector
    breakdown exists.
13. **R13** — A user can trigger an immediate cost-computation run from the dashboard, outside
    the regular schedule. No role restriction in v1 (see "Deferred to next sprint" — R14/R15's
    admin-only gating on this action is dropped along with the rest of the auth model).
    *Test:* from the dashboard, trigger a run; confirm it starts and completes outside the
    regular cadence.
16. **R16** — The cost-gaps view (R9) and related UI copy state explicitly that a heavily
    populated "blocked" list at initial launch is an expected, honest reflection of current data
    availability, not an error state.
    *Test:* review UI copy on the cost-gaps view for this statement.
17. **R17** — No reconciliation-to-actual-bills or attribution-correction view exists in the
    dashboard, in any form — not even as an empty/placeholder page.
    *Test:* confirm no route, nav link, or page exists for either.
18. **R18** — The same cost, gap, and allocation-rule data shown on the dashboard's pages is
    also available via a JSON API, for scripting and ad-hoc queries.
    *Test:* for each dashboard view (totals, org detail, cost-gaps, allocation-rules,
    unattributed spend), a corresponding JSON endpoint returns equivalent data.

## Success Criteria

- **SC1** — All Requirements R1–R13, R16–R18 pass their stated tests (R14/R15 deferred, see
  below; SC1's range is amended accordingly).
- **SC2** — For the current period, 100% of in-scope org × cost-category combinations are in
  exactly one of two states (real figure or blocked-with-reason), verified by direct query,
  with zero combinations in neither state and zero silent `$0.00` values.
- **SC3** — The scheduled job completes automatically, unattended, on its 6-hour cadence for a
  minimum of one full week without manual intervention (expected blocked states — a missing
  vendor/SaaS (Fathom/Notion/HubSpot) manual total, or missing credentials, now including Azure's
  own `AZURE_*` variables per spec 002 R7 — are a data-availability condition, not a system
  failure).
- ~~**SC4** — Access control is correct...~~ **Deferred to next sprint** along with R14/R15 (see
  below). No access-control success criterion applies to v1.

## Deferred to next sprint (amendment, 2026-07-18)

During sprint execution, the architect's plan.md surfaced a real blocker for R14 as originally
written: `sonic.user_roles.role` is `varchar(10)` in production, and the mandated role names
(`finops-admin`, `finops-read`) don't fit — the "grant lives in `sonic.user_roles`" assumption
this spec originally shipped with contradicted the schema (source of truth). Rather than resolve
the storage question mid-sprint, the sponsor made a scope decision: **drop authentication and
access control from v1 entirely**, ship the dashboard unauthenticated on the trusted internal
network, and revisit login/roles in a later sprint.

- **R14** (only finops-admin/finops-read may access) — deferred, dropped from v1.
- **R15** (lightweight email login, no SSO) — deferred, dropped from v1.
- **SC4** (access control verification) — deferred, dropped from v1.
- **R13** amended in place (above) to remove its finops-admin-only restriction.
- Consequence, stated plainly so it isn't lost: v1's dashboard shows real per-tenant financial
  data to **anyone who can reach it on the trusted internal network**, with no login and no
  role check of any kind. This is an explicit, confirmed sponsor decision, not an oversight.
- When auth work resumes: the `sonic.user_roles` width conflict that triggered this deferral
  still needs a decision (store the grant in an app-owned table vs. widen the prod column) —
  see `adr/0002-finops-role-storage-and-email-auth.md`, left in `deferred` status, not decided,
  so that work isn't lost.

**Second deferral (amendment, 2026-07-18): the zero-measured-pool / nonzero-bill edge case.**
During the same sprint, the architect found that when a proxy-allocated pool (storage,
shared-infra, data-pipeline, or a vendor/SaaS slice) has a real, human-entered nonzero bill for a
period but every in-scope org's measured usage that period is genuinely zero, the shipped code
renders `$0.00` for every org — a real bill that doesn't reconcile to any org's figure. The
sponsor was offered a stricter alternative (Block the pool, name the unallocated amount) and
explicitly chose to keep the shipped Computed-`$0.00` behavior instead, on the basis that this is
a genuine edge case (expected to be rare in real cost history) and not worth the added complexity
before there's evidence of how often it actually occurs.

- Recorded in `adr/0012-zero-proxy-pool-with-nonzero-bill-is-blocked.md` (`accepted`) — see that
  ADR for full reasoning on both the shipped behavior and the alternative that was declined.
- **Flagged for reconsideration in a later sprint**, not closed permanently — revisit once Phase 3
  brings real invoices and real usage history, so the actual frequency of this edge case in
  practice can inform whether the stricter Blocked behavior is worth adding then.

## Open Questions

### Resolved by sponsor (2026-07-18) — reflected directly in Requirements above
- `sonic.user_roles` global-role interpretation — confirmed by the table's owner; any org
  counts as global for finops-admin/finops-read. → R14.
- Org 65 (trypropelai) / org 780 (propelbz) exclusion — confirmed, exclude from all
  cost-allocation math. → R5.
- Auth model — homegrown email-only login on a trusted internal network accepted as-is for v1,
  no additional network-control requirement. → R15.
- Budget/timeline/compliance constraints — none apply.
- Cost-category count — 5 `cost_type` categories confirmed, with vendor/SaaS spanning 3
  individually-tracked bills (Fathom, Notion, HubSpot). → reflected throughout Requirements.
- Vendor/SaaS bill granularity — a missing single vendor bill (Fathom/Notion/HubSpot) blocks
  only that vendor's slice; the other present bills still compute and sum into the org's
  vendor/SaaS figure. → R6.
- No business-outcome success target beyond mechanism honesty — v1 ships on SC1–SC4 alone; a
  coverage target is deferred to Phase 3, not required for this sign-off.

None open.

## Out of Scope

- Migrating the local data store to Sonic's shared production Postgres.
- Real Azure Cost Management Query API integration (confirmed dead for this subscription's offer
  type; see spec 002 for the working alternative now in scope there). Real Fathom, Notion, and
  HubSpot billing-API integrations remain out of scope.
- Reconciliation to actual vendor invoices/AP ledger.
- Attribution-corrections tracking or view.
- Real SSO / embedding in Sonic's existing session system.
- Per-vendor/per-connector ingestion status breakdown.
- Cache/CDN/network-fallback cost visibility.
- Feeding or integrating with Sonic's existing admin dashboard (the JSON API from R18 may make
  this feasible later; it is not a v1 deliverable).
- Confirming Airbyte connection-isolation for the data-pipeline category (tracked as future
  work, not a v1 blocker).
