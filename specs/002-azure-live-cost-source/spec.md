# Spec: Azure Live Cost Source — Automated Pipeline Integration

Owner: product-owner · Status: DRAFT — pending sponsor sign-off

Amends `specs/001-sonic-cost-dashboard/spec.md` and `plan.md` (Azure-only carve-out of an
explicit rejected non-goal — see "Dependencies / Related Changes"). Read alongside
`constitution.md` and `specs/001-sonic-cost-dashboard/spec.md` in full; this document does not
restate 001's requirements, only what changes or is added.

## Problem

001 shipped with three of five cost categories — `infra_storage`, `infra_shared`,
`data_pipeline` — driven by a monthly dollar total a person must type in, because "no billing
API exists yet for any of them (Azure Cost Management is not yet populated...)" was true at the
time (001 spec.md, Problem section). That constraint no longer holds for Azure specifically.
Azure Cost Management's own Query API is confirmed dead for this subscription's "Sponsorship"
offer type (HTTP 200, `rows: []`, for 238 real live resources — a documented Microsoft
limitation, not a permissions problem, not transient). `poc_azure_cost_usage.py` was
substantially rewritten 2026-07-20 to route around that dead end: instead of asking Cost
Management for a precomputed dollar figure, it prices each resource itself from real Azure
Monitor usage metrics × the live Retail Prices API, and labels every line with one of four
honesty states (`computed` / `approximate` / `assumed` / `unavailable`) so an unpriceable
resource is never silently counted as `$0`.

This is the fact that changes 001's calculus: a working, honesty-preserving Azure cost source now
exists where none did before. This spec wires it into the automated pipeline as Azure's live cost
source, feeding `cost_fact` through the existing orchestrator on the same cadence as every other
category — the sponsor has already confirmed this reversal directly (2026-07-20); it is not
re-litigated here.

**This reversal is scoped to Azure only.** Fathom, Notion, and HubSpot have no comparable working
script, and the reasoning that unblocks Azure (a previously-infeasible integration became
feasible) does not apply to them — they remain rejected non-goals, unchanged, per 001.

## Goals

- **G1** — Azure-priced spend automatically supplies the monthly bill total for `infra_storage`,
  `infra_shared`, and `data_pipeline` each period, replacing manual entry for these three
  categories going forward.
- **G2** — Azure wiring joins the existing automated pipeline exactly as every other source does:
  the same 6-hour orchestrator cadence (001 R1), the same sole-writer contract through the
  orchestrator (001 ADR-0011), the same per-category failure isolation (001 R4), and the same
  computed/blocked cell contract (001 R2). No new schedule, no new pipeline, no bypass of the
  orchestrator.
- **G3** — An Azure resource line priced `unavailable` never silently vanishes from the bucket
  total it feeds into — its exclusion is visible on the dashboard via the existing
  `pool_degraded` caveat mechanism (001 ADR-0004/0009), extended to cover this new trigger.
- **G4** — The cost-gaps view (001 R9) can state specifically which Azure resource(s)/reason(s)
  caused a bucket to be degraded or blocked for a period, not merely that it is.

## Non-Goals

- Reversing the rejected-non-goal status of Fathom, Notion, or HubSpot billing-API integration —
  unchanged, per 001.
- Building any integration against Azure Cost Management's Query API — confirmed dead for this
  subscription's offer type; not attempted, and this spec does not depend on it becoming
  available.
- Implementing the Azure Databricks DBU→dollar conversion — deferred (sponsor decision, this
  sprint). Databricks lines continue to render `unavailable` in production, exactly as in the
  standalone script today.
- Any per-org attribution mechanism for Azure resources beyond what 001 already has. Azure
  resources are shared multi-tenant infrastructure with no per-org identity anywhere in the
  source data; per-org allocation continues to use 001's existing proxy metrics (byte-share,
  row-count share) against the Azure-sourced bucket *total*, unchanged.
- Excluding Propel-internal-only Azure resource groups from the fed total (a parallel to 001 R5's
  org 65/780 exclusion) — deferred, not solved this sprint (see Open Questions).
- Any change to Fathom, Notion, or HubSpot adapter code, cadence, or blocked-state behavior.
- Any change to the LLM inference category or its Langfuse-backed live source. Azure
  OpenAI/AI-Foundry-Agents-API resource lines are deliberately excluded from this feed (R3) so
  this feature cannot duplicate or conflict with that existing live category.
- Migrating cost data to Sonic's shared production Postgres — 001's existing non-goal, untouched;
  Azure credentials/APIs are Azure's own, not the Sonic DB, so this feature does not create a new
  path anywhere near that boundary (see ADR-0001 note under Dependencies).
- Reconciliation of the Azure-derived estimate against Azure's actual invoice/AP ledger — 001's
  existing non-goal (no reconciliation view for any category); this feature is an estimate, not a
  bill lookup, and does not change that.

## Users / Personas

Unchanged from 001 — unauthenticated internal Sonic staff on the trusted internal network. This
feature introduces no new persona and no new access surface.

## Requirements

Numbered independently for this spec's own QA/task traceability (`R1`, `R2`, ... — distinct from
001's `R1`–`R18`). Each is written to be independently pass/fail testable.

1. **R1** — Azure-sourced bucket totals refresh on the same schedule as every other cost
   category (001 R1's single shared 6-hour orchestrator tick). There is no separate or
   independent cadence for Azure.
   *Test:* observe Azure-fed bucket totals update on the same scheduled runs as LLM/vendor
   categories, never on a separate timer.

2. **R2** — For each period, the Azure live report's resource lines are partitioned into exactly
   three bucket subtotals, each replacing the human-typed monthly total for the corresponding
   001 category:
   - **`infra_storage`**: PostgreSQL Flexible Server storage lines; Storage Account (Blob
     capacity + transactions) lines.
   - **`infra_shared`**: PostgreSQL Flexible Server compute lines; Redis (Cache + Managed/
     Enterprise); App Service Plan; Function Apps; Container Apps; Standalone VMs; AKS
     (node-pool VMs + control-plane tier).
   - **`data_pipeline`**: Databricks DBU consumption lines (rendering `unavailable` per R9).

   *This mapping is the product-owner's proposed judgment call, not sponsor-specified
   line-by-line — flagged in Open Questions for confirmation/correction at sign-off, not a
   blocker.*
   *Test:* for a period with known Azure line items, confirm each priced line's amount is summed
   into exactly one of the three buckets per the table above, with no line double-counted or
   dropped from all three.

3. **R3** — Azure OpenAI and Azure AI Foundry Agents-API resource lines are excluded from this
   feed entirely — never summed into any of the three buckets — because LLM inference already
   has a live source (Langfuse, 001) and this feature must not duplicate or conflict with it.
   *Test:* confirm an Azure OpenAI/Agents-API line present in the underlying report never
   contributes to `infra_storage`/`infra_shared`/`data_pipeline` totals.

4. **R4** — Each bucket's Azure-derived total for a period is the sum of only that bucket's
   non-`unavailable` lines (mirroring the script's own `known_total_usd` behavior). An
   `unavailable` line is never treated as `$0` and never silently dropped from view (see R6).
   *Test:* seed a period with a mix of `computed`/`approximate`/`assumed`/`unavailable` lines in
   one bucket; confirm the bucket's total equals the sum of only the non-`unavailable` lines.

5. **R5** — When a bucket's Azure-derived total for a period excludes one or more `unavailable`
   lines, every in-scope org's cell for that bucket/period is marked `pool_degraded=true` (001
   ADR-0004/0009's existing mechanism), with caveat copy stating how many resource line(s) were
   excluded as unavailable and that the shown total may understate real spend.
   *Test:* seed a period with at least one unavailable line in a bucket; confirm every in-scope
   org's cell for that bucket/period carries `pool_degraded=true` and the gaps view shows the
   caveat naming the excluded-line count.

6. **R6** — The system persists enough per-resource detail from each period's Azure feed
   (resource name, resource group, category label, method, note) that the cost-gaps view (001
   R9) can display, for any degraded or blocked Azure-sourced bucket/period, the specific
   resource(s) and reason(s) responsible.
   *Test:* seed a period with a named unavailable resource line; confirm the gaps view surfaces
   that resource's name and note, not only a generic "degraded" label.

7. **R7** — If the Azure adapter cannot construct at all for a period (required credentials
   absent), it raises at construction time — mirroring `sonic_source_adapters.py`'s existing
   `MissingCredentialError` contract used by Fathom/Notion/Langfuse — and 001's existing
   per-category failure isolation (R4) catches this and renders all three Azure-fed buckets as
   blocked for that period, exactly as a missing Fathom/Notion API key does today. No separate
   mock/live toggle exists in production, consistent with every other adapter.
   *Test:* run a period with Azure credentials unset; confirm `infra_storage`/`infra_shared`/
   `data_pipeline` render blocked with a stated reason, and no other category's run is affected.

8. **R8** — Azure resource discovery scope for this sprint is the entire subscription (all
   resources ARM returns), unfiltered by resource-group allow/deny list.
   *Test:* confirm a live run enumerates resources subscription-wide, not scoped to a manually
   curated subset.

9. **R9** — Databricks DBU-to-dollar conversion remains out of scope this sprint. Databricks
   lines render `unavailable`, contribute nothing to `data_pipeline`'s known total, and trigger
   R5's `pool_degraded` caveat — identical to the standalone script's current behavior.
   *Test:* confirm a Databricks resource line in a live run renders unavailable, is excluded from
   `data_pipeline`'s total, and triggers `pool_degraded`.

10. **R10** — Org 65 (trypropelai) and org 780 (propelbz) remain excluded from Azure-fed cost
    figures and from every shared-pool denominator, per 001 R5, unchanged by this feature.
    *Test:* confirm neither org receives an Azure-fed cost figure; confirm a hand-computed
    byte/row-share excluding both orgs matches system output for a remaining org.

11. **R11** — The orchestrator, writing through `persistence/cost_fact.py`, remains the sole
    writer of `cost_fact` (001 ADR-0011). The Azure producer module returns data structures to
    the orchestrator and never writes `cost_fact` directly.
    *Test:* code/import-graph review confirms no direct `cost_fact` write exists outside
    `persistence/cost_fact.py` on the Azure path.

12. **R12** — This feature reads only Azure's own APIs/credentials (Resource Manager, Monitor,
    Retail Prices API) and never opens a connection to Sonic's production database — 001
    ADR-0001's read-only boundary is untouched.
    *Test:* code/dependency review confirms the Azure adapter module has no import of or
    reference to Sonic's DB connection helper.

13. **R13** — Re-running the Azure-fed buckets for an already-computed period updates that
    period's cells in place (001 R3's idempotency guarantee), producing no duplicate `cost_fact`
    records — inherited automatically from writing through the same orchestrator/persistence
    path (R11), not a separate mechanism.
    *Test:* run the job twice for the same period; confirm the record count for Azure-fed
    buckets in that period does not grow.

## Success Criteria

- **SC1** — Requirements R1–R13 all pass their stated tests.
- **SC2** — For the current period, 100% of `infra_storage`/`infra_shared`/`data_pipeline`
  org×period cells are sourced automatically from Azure (computed or blocked per R7 — never a
  fabricated `$0.00`), verified by direct query; no manual monthly-total entry is required for
  these three categories under normal operation.
- **SC3** — The scheduled job completes automatically, unattended, on the existing 6-hour
  cadence, for a minimum of one full week, with Azure-sourced buckets participating in every run
  (extends 001 SC3 to explicitly cover the Azure path).
- **SC4** — Zero instances, across a sampled period containing at least one `unavailable` Azure
  line, of that line silently reducing a bucket's total without a corresponding `pool_degraded`
  flag and a named-resource gaps-view entry — verified by direct query.

## Dependencies / Related Changes

These edits happen **during this feature's own execution**, not as a follow-up left ambiguous.

1. **001 `spec.md` Problem section (current lines ~22–23)** — "The other four depend on a
   monthly dollar total entered by a person, because no billing API exists yet for any of them
   (Azure Cost Management is not yet populated; Fathom/Notion/HubSpot have no billing API at
   all)" is no longer accurate once this feature ships (`infra_storage`/`infra_shared`/
   `data_pipeline` gain a live Azure source). Proposed replacement: "Vendor/SaaS (Fathom, Notion,
   HubSpot) still depend on a monthly dollar total entered by a person — no billing API exists
   for any of them. `infra_storage`, `infra_shared`, and `data_pipeline` are now sourced live from
   Azure (see spec 002) rather than manual entry; Azure Cost Management's own Query API remains
   unavailable for this subscription's offer type, but a working per-resource cost estimate
   supplies these categories instead."

2. **001 `spec.md` Non-Goals (current lines ~46–47)** — "Integrating live billing APIs for Azure
   Cost Management, Fathom, Notion, or HubSpot — none exist today; the categories that depend on
   them stay manual-total-driven or blocked." Proposed replacement: "Integrating live billing APIs
   for Fathom, Notion, or HubSpot — none exist today; the categories that depend on them stay
   manual-total-driven or blocked. (Azure is carved out of this non-goal as of spec 002 — Azure
   Cost Management's own Query API remains dead/unintegrated for this subscription's offer type,
   but a working, honesty-preserving Azure cost estimate is wired into the automated pipeline
   under spec 002's scope.)"

3. **001 `spec.md` Out of Scope (current line ~217)** — "Real Azure Cost Management, Fathom,
   Notion, and HubSpot billing-API integrations." Proposed replacement: "Real Azure Cost
   Management Query API integration (confirmed dead for this subscription's offer type; see spec
   002 for the working alternative now in scope there). Real Fathom, Notion, and HubSpot
   billing-API integrations remain out of scope."

4. **001 `plan.md` Explicit Non-Approach (current lines ~670–671)** — "Integrating live billing
   APIs (Azure, Fathom, Notion, HubSpot billing). Rejected: none exist/are populated (Non-Goal).
   Those categories stay manual-total-driven or blocked." Proposed replacement: "Integrating live
   billing APIs (Fathom, Notion, HubSpot billing). Rejected: none exist (Non-Goal). Those
   categories stay manual-total-driven or blocked. (Azure carved out as of spec 002 — Cost
   Management itself stays rejected/dead for this subscription's offer type, but a working
   per-resource Azure estimate is wired in via spec 002; see that spec for scope and rationale.)"

5. **001 `spec.md` SC3 (current lines ~150–152)** — "The scheduled job completes automatically,
   unattended, on its 6-hour cadence for a minimum of one full week without manual intervention
   (expected blocked states from missing manual totals/credentials are a data-availability
   condition, not a system failure)." The "missing manual totals" clause stops applying to
   `infra_storage`/`infra_shared`/`data_pipeline` once this feature ships (they're Azure-sourced,
   not manual, per SC2 above) — it should be narrowed to name vendor/SaaS (Fathom/Notion/HubSpot)
   specifically for the "missing manual total" case, with "missing credentials" now also covering
   Azure's own `AZURE_*` variables per R7. Minor wording fix, not a scope change — flagged here so
   it isn't dropped alongside the larger edits above.

6. **A new ADR is needed** (next available number after 001's `adr/0029-...md`) recording two
   things together: (a) the Azure-only carve-out of the rejected non-goal above, with the
   rationale stated in this spec's Problem section; and (b) that R5 of this spec **extends**
   ADR-0004/0009's `pool_degraded` trigger condition. ADR-0004/0009, as written, trigger
   `pool_degraded` when an **org's proxy metric** (the pool's denominator) is unmeasurable. R5
   triggers it when the **bill total itself** (the pool's numerator, Azure-sourced) is
   incomplete — a genuinely different condition, closer to ADR-0012's territory than
   ADR-0004/0009's literal wording. This should get its own short ADR the same way ADR-0009
   itself extended ADR-0004's scope to the Fathom/Notion pools, rather than silently overloading
   the existing ADRs' stated meaning.

7. **`worker/config.py` has zero getters** for `AZURE_SUBSCRIPTION_ID`, `AZURE_TENANT_ID`,
   `AZURE_CLIENT_ID`, `AZURE_CLIENT_SECRET`, `AZURE_RESOURCE_GROUP_FILTER`, `DATABRICKS_HOST`, or
   `DATABRICKS_TOKEN` today — only the standalone script reads them directly via `os.environ`.
   `plan.md` must add these following the module's existing pattern (raise-on-missing for
   required credentials, default-fallback for optional ones), for architect to design.

8. **No existing adapter template matches this integration's shape.** `sonic_source_adapters.py`
   covers SonicDB/Langfuse/Fathom/Notion; `app/compute/vendor_saas.py` covers Fathom/Notion/
   HubSpot. Both are per-org proxy sources. Azure is a per-resource-line, four-state-honesty
   source feeding an existing manual-total bucket, not a per-org proxy source — a new shape for
   architect to design, not something to force into the existing adapter base class untouched.

9. **ADR-0026 does not govern `poc_azure_cost_usage.py`.** It is narrowly scoped to
   `poc_org_cost_allocation.py`'s own raw `psycopg2` connection bypass. Architect is free to wrap
   or call `poc_azure_cost_usage.py`'s two real entry points (`build_live_report`,
   `build_mock_report`) as needed; "POC scripts stay unmodified" is not a blanket rule this
   feature inherits.

10. **ADR-0001's read-only Sonic-prod boundary is not implicated** by this feature (Azure
    credentials/APIs, not the Sonic DB) — but per R12, the architect phase must explicitly
    confirm no code path in the Azure wiring touches the Sonic connection, rather than assuming
    it from this spec alone.

## Open Questions

### Resolved by sponsor (2026-07-20) — reflected directly in Requirements above
- Category-mapping approach: feed Azure totals into the existing manual-total buckets
  (`infra_storage`/`infra_shared`/`data_pipeline`), not a new sixth category. → R2.
- Cadence: same 6-hour tick as every other category, no separate schedule. → R1.
- Unavailable-line surfacing: extend `pool_degraded`, same shape as ADR-0009's extension. → R5.
- Databricks DBU→$ conversion: deferred, out of scope this sprint. → R9.
- Resource-group scope: all resources, no exclusion list this sprint. → R8.
- Mock/live control: no production mock flag; missing-credential behavior mirrors the existing
  `MissingCredentialError` + per-category isolation pattern. → R7.
- Persistence granularity: per-resource detail persisted for gaps-view detail. → R6.
- Timeline: no hard calendar constraint; sponsor directed "ASAP" execution via subagent-delegated
  pipeline once this spec is signed off — a tasks.md sequencing signal, not a spec requirement.

### Flagged assumptions — product-owner's judgment call per sponsor's explicit delegation, open for correction at sign-off, not blocking
- **R2's exact line-to-bucket mapping** is proposed by the product-owner, not sponsor-specified
  line-by-line. Confirm or correct at sign-off.
- **R3's exclusion of Azure OpenAI/Agents-API lines** from this feed entirely (rather than
  routing them anywhere) is a product-owner judgment call to avoid duplicating the existing
  Langfuse-sourced LLM category. If the sponsor wants that spend captured somewhere, that is a
  genuine, unresolved fork (a new bucket? merged into `llm` despite Langfuse already covering
  it?) — not decided here. **This is the single largest scope risk in this spec** — if wrong, it
  means real Azure AI-compute spend is invisible everywhere on the dashboard, not just degraded.
- **Airbyte-hosted compute** likely runs on a generic Azure resource type (Container Apps/AKS/
  VMs) rather than a dedicated "Airbyte" resource type. R2's mapping is by resource type only; a
  resource-group-name-based override routing Airbyte's actual resource group to `data_pipeline`
  regardless of its underlying resource type is **not** resolved here — left for architect to
  verify against the live resource-group inventory and propose in `plan.md`.
- Whether the pre-existing manual-entry mechanism for these three categories is fully retired or
  kept available as an operator override/fallback when Azure itself is blocked is left to
  `plan.md`/architect. This spec requires only that manual entry is no longer *required* under
  normal operation (SC2), not that it becomes impossible.
- The edge case "Azure discovers zero resources for a bucket this period" (e.g. a future
  misconfigured resource-group filter) is not addressed here. Flagged for architect to reconcile
  explicitly against ADR-0012's "bill genuinely `$0`" reading rather than inventing new behavior.

### Deferred, not solved this sprint (explicit, recorded so it isn't lost)
- Excluding Propel-internal-only Azure resource groups from the fed total, parallel to 001 R5's
  org exclusion — deferred per sponsor. Until solved, any Propel-internal (non-tenant-serving)
  Azure spend in this subscription is included in the shared bucket totals allocated across
  tenant orgs.
- Databricks DBU→$ conversion — deferred per sponsor; Databricks lines ship `unavailable`.
- The `pool_degraded` extension (R5) needs its own short ADR, not a silent reuse of ADR-0004/
  0009's literal wording — see Dependencies item 6.

None of the above blocks sponsor sign-off on this spec — they are recorded so they are visible
and correctable, not silently resolved.

## Out of Scope

- Fathom, Notion, or HubSpot live billing-API integration (unchanged 001 rejected non-goal).
- Azure Cost Management Query API integration (confirmed dead; not attempted).
- Databricks DBU-to-dollar conversion, this sprint.
- Propel-internal Azure resource-group exclusion from the fed totals, this sprint.
- Any new `cost_type` category beyond the existing five.
- Any change to the LLM/Langfuse-sourced category.
- Any authentication/access-control work (001's existing deferral, unchanged).
- Reconciliation of the Azure-derived estimate against Azure's actual invoice/AP ledger.
- Migrating cost data to Sonic's shared production Postgres (001's existing non-goal, unchanged).
