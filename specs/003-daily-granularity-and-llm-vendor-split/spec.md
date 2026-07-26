# Spec: Daily Cost Granularity + LLM Real-Cost Vendor Split (Admin API + Langfuse Proxy) + Per-Model LLM Breakdown

Owner: product-owner · Status: APPROVED — sponsor signed off 2026-07-22.

Amends `specs/001-sonic-cost-dashboard/spec.md` (supersedes `adr/0003`,
`adr/0022`, `adr/0023` — the monthly period model and the "one job_run == one
period == one month" run contract — **for `llm`, `infra_storage`,
`infra_shared`, and `data_pipeline` only; see G1/R8**) and extends the
real-bill-total-split-by-proxy-share pattern `specs/002-azure-live-cost-source/
spec.md` shipped for Azure to the `llm` cost_type. Read alongside
`constitution.md`, `specs/001-sonic-cost-dashboard/spec.md`,
`specs/002-azure-live-cost-source/spec.md`, and `adr/0003`/`0022`/`0023` in
full; this document does not restate 001/002's requirements, only what
changes, is added, or is explicitly left open.

Three sponsor-directed initiatives are covered here as one spec because all
three touch the same two things — `cost_fact`'s key and the LLM cost
pipeline — and cannot be sequenced independently without one half-built
initiative corrupting the other's assumptions:

1. **Full re-architecture to daily granularity**, across four of the five
   cost categories — `llm`, `infra_storage`, `infra_shared`, `data_pipeline`.
   `vendor_saas` (Fathom/Notion/HubSpot) is explicitly excluded and stays
   month-keyed, unchanged, permanently, per sponsor decision (resolved
   OQ-B1 — see Open Questions). Not an additive daily view alongside the
   existing monthly one for the four in-scope categories — the sponsor
   explicitly chose full re-architecture for those four.
2. **LLM cost source restructuring** — OpenAI's and Anthropic's own Admin
   Cost APIs become the real-dollar total per vendor; Langfuse's per-session
   usage becomes the proxy metric that splits each vendor's real total across
   Sonic orgs (sponsor's "Option 1").
3. **Per-model LLM cost breakdown** on the dashboard (sponsor's "Option 3",
   new this round).

## Problem

001 shipped `cost_fact` keyed by calendar month (`adr/0003`: `period DATE`
CHECK-pinned to month-start; `UNIQUE(org_id, cost_type, vendor_slice,
period)` at month grain) and an orchestrator contract where a run computes
exactly one calendar month (`adr/0022`/`0023`: "one job_run == one period ==
one month," a scheduled tick is N single-month runs under one lock). Every
dashboard view, the read API's date-range contract (`adr/0020`), and the
scheduler's recompute cadence are all built against that monthly key.

Separately, `llm` cost is currently 100% sourced from Langfuse's own
`sum(totalCost)` metric (`sonic_source_adapters.py::LangfuseSource
.cost_by_session`, consumed by `app/compute/llm_cost.py
::compute_llm_cost_facts`) — Langfuse's **internal pricing-table estimate**
of what a session cost, not either vendor's real invoiced dollar figure. No
per-model breakdown exists anywhere on the dashboard: all Anthropic and
OpenAI spend collapses into one `llm` number per org.

Two standalone, unwired proof-of-concept scripts already work against the
real vendor Admin Cost APIs — `poc_openai_cost_usage.py`
(`OPENAI_ADMIN_API_KEY`) and `poc_anthropic_cost_usage.py`
(`ANTHROPIC_ADMIN_API_KEY`) — and both already query at **1-day bucket
width** (`bucket_width: "1d"`). Anthropic's script additionally has a working
`aggregate_by_model()` giving a clean per-model split straight from the real
API. Neither script is wired into the automated pipeline; both remain
exactly where `poc_azure_cost_usage.py` was before spec 002.

This is the fact that changes the calculus for all three initiatives at
once: the vendor-side building blocks for real-dollar, day-granular, partly
per-model LLM cost already exist and already work at daily resolution — the
gap is architectural wiring (source restructuring + the `cost_fact` key
itself), not missing vendor capability. Because both the daily-grain
foundation and the LLM real-total source are already day-shaped, and because
re-keying `cost_fact` to day grain and re-sourcing `llm` are both
hard-to-reverse, sequencing them as separate initiatives would mean building
the LLM restructuring twice (once at month grain, again at day grain) —
hence one spec.

## Goals

- **G1** — Every `cost_type` category **except `vendor_saas`** — i.e. `llm`,
  `infra_storage`, `infra_shared`, and `data_pipeline` — is keyed, computed,
  and displayed at **daily** grain going forward, superseding `adr/0003`'s
  calendar-month period and `adr/0022`/`0023`'s one-run-one-period-one-month
  contract at day resolution **for those four categories only**.
  `vendor_saas` is a **permanent, documented exception** (sponsor decision,
  resolved OQ-B1: "skip these 3"): it is explicitly out of scope for this
  feature and continues to be keyed, computed, and displayed at
  calendar-month grain exactly as today, under `adr/0003`/`0022`/`0023`
  unchanged — never a daily row, fabricated or otherwise, for `vendor_saas`,
  and not a temporary gap to revisit, a permanent carve-out.
- **G2** — OpenAI's and Anthropic's own Admin Cost APIs supply the
  authoritative real-dollar `llm` total per vendor per day. Langfuse's
  per-session/per-org usage data is repurposed as the **proxy metric** that
  splits each vendor's real total across Sonic orgs — Langfuse's own
  `sum(totalCost)` estimate is no longer the dollar source of record for
  `llm` cost.
- **G3** — The dashboard shows LLM cost broken down by model (e.g. Opus vs.
  Sonnet vs. smaller models), in addition to the existing per-org/per-vendor
  total.
- **G4** — None of 001/002's existing honesty guarantees regress: R2's
  computed-xor-blocked binary, R3's idempotent re-run, R4's per-category
  failure isolation, R5's org exclusion, R6's per-vendor independent
  blocking. Daily grain and the LLM restructuring change **when** and
  **what** is measured — never the "real figure or explicit blocked state,
  never a fabrication" contract underneath it.

## Non-Goals

- **`vendor_saas` (Fathom/Notion/HubSpot) daily re-architecture, in any
  form** — permanently out of scope for this feature, not a temporary gap.
  Sponsor decision (resolved OQ-B1): `vendor_saas` keeps working exactly as
  it does today — month-keyed, no change to its schema handling or
  computation — indefinitely, not just until a future sprint revisits it.
- A user-configurable granularity/grouping-level toggle (switch between
  daily/monthly/other groupings) — explicitly **deferred** by the sponsor to
  a later backlog item. This spec makes daily the new fixed baseline for the
  four in-scope categories; it does not build a granularity switcher UI.
- GitHub billing (`poc_github_billing_usage.py`) and Stripe fees
  (`poc_stripe_fees_usage.py`) wiring — a separate future initiative; both
  scripts remain standalone/unwired.
- Making OpenAI's per-model split as clean or reliable as Anthropic's —
  accepted as a known data-quality limitation (R16), not solved here.
- Any LLM vendor beyond OpenAI and Anthropic. If Sonic's model roster ever
  includes a third provider with no Admin Cost API adapter, that spend
  continues to rely on whatever the current Langfuse-estimate/blocked
  behavior is until a future initiative extends this pattern to it.
- Reconciliation of the Admin-API-derived real totals against actual AP
  ledger/invoices — 001's existing non-goal, unchanged.
- Building a new billing-API integration for Fathom, Notion, or HubSpot, or
  changing how their monthly dollar figure is supplied (still a human-typed
  manual total) — unchanged, and, per the bullet above, permanently out of
  scope for this feature (not the open question it was before sign-off).
- Retroactive backfill of historical daily figures for periods that predate
  this feature, for the four daily categories — not committed to here
  (OQ-B2).

## Users / Personas

Unchanged from 001/002 — unauthenticated internal Sonic staff on the trusted
internal network. This feature introduces no new persona and no new access
surface. Sponsor: the FinOps engineer sponsor (per 001), who directed
these three initiatives this session and signed off on this spec 2026-07-22.

## Requirements

Numbered independently for this spec's own QA/task traceability (`R1`,
`R2`, ... — distinct from 001's `R1`–`R18` and 002's `R1`–`R13`). Each is
written to be independently pass/fail testable.

### Daily granularity re-architecture (llm, infra_storage, infra_shared, data_pipeline only — vendor_saas excluded, see G1)

1. **R1** — `llm`, `infra_storage`, `infra_shared`, and `data_pipeline` are
   computed and persisted at daily grain: `cost_fact.period` denotes a
   single calendar day, not a calendar month, for every row these four
   categories produce from this feature forward. **`vendor_saas` is
   explicitly excluded from this requirement** (sponsor decision, resolved
   OQ-B1): its rows continue to be keyed at month-start, unchanged,
   indefinitely.
   *Test:* after a run, query `cost_fact` for a given org and one of
   `llm`/`infra_storage`/`infra_shared`/`data_pipeline`; confirm `period` is
   a specific calendar day and a distinct row exists per computed day.
   Separately, confirm a `vendor_saas` row for the same org/period is still
   keyed at month-start, not day-start.

2. **R2** — The orchestrator's run-target-period contract operates at daily
   grain **for `llm`, `infra_storage`, `infra_shared`, and `data_pipeline`**:
   a single run/`job_run` computes exactly one calendar day for these four
   categories (the day-grain restatement of `adr/0022`'s single-source-of-
   truth invariant, scoped to these four). A scheduled tick's trailing-window
   recompute covers a trailing window of recently-closed **days** for these
   four categories, not months (the day-grain restatement of `adr/0023`'s
   sweep-of-N-single-period-runs, likewise scoped). `vendor_saas` continues
   to run under its existing monthly `job_run` contract (`adr/0003`/`0022`/
   `0023`, unchanged) — **this resolution introduces two concurrent run
   cadences/grains, not one**, a structural consequence flagged for
   architect in Dependencies item 9 below (not something the original draft
   of this spec anticipated).
   *Test:* trigger a run targeted at a specific day; confirm `job_run.period`
   and every produced `llm`/`infra_storage`/`infra_shared`/`data_pipeline`
   `cost_fact` row's `period` equal that same single day; confirm no single
   run produces records spanning more than one day. Separately, confirm
   `vendor_saas`'s existing monthly run contract is unaffected by this
   change.

3. **R3** — For `llm`, `infra_storage`, `infra_shared`, and `data_pipeline`,
   re-running an already-computed day updates that day's `cost_fact` rows in
   place; it does not create duplicate rows for the same org/cost_type/
   vendor_slice/day (the day-grain equivalent of 001 R3). `vendor_saas`'s
   existing month-grain re-run-in-place guarantee (001 R3) is unchanged.
   *Test:* run the job twice targeting the same day for one of the four
   daily categories; confirm the row count for that day does not grow.

4. **R4** — The existing 6-hour scheduled cadence recomputes the current
   day-to-date figure in place on every tick, for `llm`, `infra_storage`,
   `infra_shared`, and `data_pipeline` (the day-grain restatement of
   `adr/0003`'s month-to-date behavior, scoped to these four). `vendor_saas`
   keeps its existing month-to-date recompute behavior, unchanged.
   *Test:* observe `cost_fact` rows for the current day update, for one of
   the four daily categories, across two consecutive 6-hour ticks without a
   day rollover occurring in between.

5. **R5** — The read API's date-range parameters (`from_period`/`to_period`,
   `adr/0020`) accept day-level (`YYYY-MM-DD`) values, and every dashboard
   view's period-over-period comparison (totals — 001 R7; org detail trend —
   001 R8) computes **day-over-day** for `llm`, `infra_storage`,
   `infra_shared`, and `data_pipeline` — not month-over-month. `vendor_saas`
   figures continue to be sourced/compared at month grain within the same
   views. **How a day-level selected range should display/reconcile a
   month-grain `vendor_saas` figure alongside day-grain figures is not
   resolved here** — a new gap this carve-out introduces, see OQ-A5.
   *Test:* request a range spanning two adjacent days; confirm the returned
   delta for one of the four daily categories is computed between those two
   specific days. Confirm `vendor_saas`'s figure in the same response is
   still month-grain, not silently interpolated into a fabricated day
   figure.

6. **R6** — The dashboard's period-selection control supports selecting a
   day-level range, superseding the existing month picker, for `llm`,
   `infra_storage`, `infra_shared`, and `data_pipeline`. (This spec states
   the requirement only; the control's design — including how it represents
   `vendor_saas`'s month-grain figures alongside the other four — is
   `design.md`/ux-designer's job; see OQ-A5.)
   *Test:* confirm the dashboard's period selector allows selecting
   individual days or day ranges for the four daily categories.

7. **R7** — Existing `cost_fact` history recorded at month-start under
   `adr/0003` is preserved and remains queryable; this feature does not
   delete or silently reinterpret a historical monthly row as a daily one.
   This applies **permanently, not just historically, to `vendor_saas`**,
   which continues to write new month-start rows indefinitely under this
   feature. (Whether historical months for the four daily categories are
   *additionally* backfilled to real daily figures is **OQ-B2** — not
   resolved here.)
   *Test:* after this feature ships, query a pre-existing month-start-keyed
   `cost_fact` row recorded before the cutover; confirm it is still present,
   unmodified. Separately, confirm a `vendor_saas` row computed *after* this
   feature ships is still month-start-keyed, not a regression introduced by
   this change.

8. **R8** — This feature supersedes `adr/0003` (monthly period), `adr/0022`
   (run-target-period single source of truth, at month grain), and
   `adr/0023` (trailing-window sweep, at month grain) **for `llm`,
   `infra_storage`, `infra_shared`, and `data_pipeline` only**. All three
   ADRs remain in force, unchanged, for `vendor_saas` (sponsor decision,
   resolved OQ-B1) — this is a **partial supersession**, not a full one, and
   architect's new ADR(s) must state that split explicitly rather than
   reading as a blanket supersession of the three. Architect records the
   supersession in one or more new ADRs that explicitly declare
   `adr/0003`/`0022`/`0023` superseded **for the four daily categories** and
   explicitly unchanged **for `vendor_saas`**, restating each invariant
   still needed (single source of truth; one run == one period; sweep = N
   single-period runs under one lock; reaper sizing) at day grain for the
   four, while leaving the existing month-grain text intact for
   `vendor_saas`.
   *Test:* a new ADR (or ADRs) exists, status `accepted`, that explicitly
   names `adr/0003`/`0022`/`0023` as superseded for `llm`/`infra_storage`/
   `infra_shared`/`data_pipeline` and explicitly unchanged for `vendor_saas`,
   restating each still-needed invariant at the correct grain for each.

### LLM cost source restructuring (Admin API real total + Langfuse proxy share)

9. **R9** — For each in-scope day, OpenAI's Admin Cost API total for that
   day becomes the authoritative real-dollar figure for OpenAI-sourced LLM
   spend, replacing Langfuse's own `sum(totalCost)` estimate as the dollar
   source of record for that slice.
   *Test:* for a day with known OpenAI Admin API spend, confirm the
   OpenAI-attributed portion of the `llm` cost total traces to the Admin
   API's reported dollar figure, not to a value computed purely from
   Langfuse's own cost estimates.

10. **R10** — Symmetrically, Anthropic's Admin Cost API
    (`/v1/organizations/cost_report`) total for that day becomes the
    authoritative real-dollar figure for Anthropic-sourced LLM spend,
    replacing Langfuse's estimate as the dollar source of record for that
    slice.
    *Test:* same shape as R9, for Anthropic.

11. **R11** — Langfuse's per-session, per-org usage/cost data continues to
    be queried, but its role changes: it is no longer the dollar source — it
    is the **proxy metric** used to compute each in-scope org's *share* of
    each vendor's real Admin-API-sourced daily total. This mirrors the
    pattern spec 002 already shipped for Azure
    (`AzureBucketReportProvider.bill_state_for` supplying a real bucket total
    that an existing per-org proxy share splits) applied to the `llm`
    cost_type instead of infra buckets, with OpenAI's/Anthropic's Admin API
    totals as the real numerator. **Confirmed by sponsor (2026-07-22,
    resolved OQ-A1) as the exact split formula — no longer a flagged
    assumption:** each org's LLM cost for a vendor/day = (that vendor's real
    Admin API total for that day) × (that org's share of that vendor's
    Langfuse-measured usage for that day).
    *Test:* for a day with a known OpenAI/Anthropic real total and known
    per-org Langfuse session-cost shares, confirm each org's `llm`
    cost_fact amount equals (real vendor total) × (org's Langfuse-measured
    share of that vendor's total Langfuse-measured cost) — not Langfuse's
    own per-org dollar estimate used directly.

12. **R12** — If a vendor's Admin Cost API is unreachable or its credential
    is absent for a day, that vendor's slice of the `llm` category renders
    blocked for that day (mirroring `vendor_saas`'s 001 R6 per-vendor
    independence) — it does not block the other vendor's slice, and does
    not fall back to Langfuse's own estimate as a substitute dollar figure.
    *Test:* seed a day with OpenAI credentials unset and Anthropic
    credentials present; confirm OpenAI's `llm` slice is blocked with a
    stated reason and Anthropic's `llm` slice still computes normally.

13. **R13** — If Langfuse itself is unreachable or its credentials are
    absent for a day, every vendor's `llm` slice for that day renders
    blocked — no proxy share exists to attribute any vendor's real total to
    any org — even if a real vendor total was itself successfully obtained.
    *Test:* seed a day with Langfuse credentials unset and OpenAI's Admin
    API reachable; confirm every org's `llm` cost_fact is blocked for that
    day, never a fabricated even-split of OpenAI's real total across orgs.

14. **R14** — A session whose usage cannot be resolved to a real org
    (today's "unattributed" concept, 001 R11/`adr/0007`) is preserved
    unchanged in shape at the per-vendor level: unattributed spend within a
    vendor's real total is still surfaced as an explicit unattributed
    figure, never silently redistributed across in-scope orgs' shares.
    *Test:* seed a day where Langfuse reports session cost for a session
    with no resolvable `org_id`; confirm that vendor's unattributed figure
    reflects it and no in-scope org's share silently absorbs it.

### Per-model LLM cost breakdown

15. **R15** — The dashboard displays LLM cost broken down by model (e.g.
    Claude Opus, Claude Sonnet, smaller/cheaper models) for Anthropic-sourced
    spend, derived from the Admin Cost API's own per-model grouping
    (`aggregate_by_model()`), for each in-scope day.
    *Test:* for a day with multiple Anthropic models in use, confirm the
    dashboard/API shows a distinct dollar figure per model, summing to
    Anthropic's total real spend for that day.

16. **R16** — The dashboard displays LLM cost broken down by model for
    OpenAI-sourced spend on a best-effort basis, derived from the Costs
    API's `line_item`/description-text grouping (no clean model field exists
    on this endpoint — the model is usually embedded in text like "gpt-4o
    input tokens"). **This is a known, accepted data-quality limitation, not
    something to be solved at spec time**: the OpenAI-side per-model split
    is not held to the same reliability bar as Anthropic's R15.
    *Test:* for a day with known OpenAI model usage, confirm a per-model-ish
    breakdown renders (labeled by whatever the line-item text yields), with
    UI/API copy that does not claim the same confidence level as R15's
    Anthropic breakdown.

17. **R17** — The per-model breakdown reconciles with the existing
    per-org/per-vendor `llm` total (R9/R10): summing a vendor's per-model
    figures for a day equals that vendor's real Admin-API total for that
    day, and summing all vendors' totals equals the overall `llm` figure for
    that day. (Whether the model breakdown is shown **per-org** or only as a
    vendor-wide/dashboard-wide aggregate is **OQ-A4** — not specified by the
    sponsor this round, not decided here.)
    *Test:* for any computed day, confirm per-model sums reconcile exactly
    (within rounding) to the vendor total and to the overall `llm` total,
    with no leftover/unaccounted delta.

### Inherited guarantees (unchanged, restated at the new grain/shape)

18. **R18** — Org 65 (trypropelai) and org 780 (propelbz) remain excluded
    from all cost figures — including the new per-vendor and per-model `llm`
    breakdowns — and from every shared-pool/proxy-share denominator,
    unchanged from 001 R5, at the new daily grain (and unchanged at
    `vendor_saas`'s existing month grain).
    *Test:* confirm neither org receives a daily `llm`/per-model figure;
    confirm a hand-computed daily proxy share excluding both orgs matches
    system output for a remaining org.

19. **R19** — The orchestrator, writing through `persistence/cost_fact.py`,
    remains the sole writer of `cost_fact` under the new daily grain and the
    new LLM real-total/proxy-share/per-model shape (001 `adr/0011`,
    unchanged); no new producer module writes directly to `cost_fact`.
    *Test:* code/import-graph review confirms no direct `cost_fact` write
    exists outside `persistence/cost_fact.py` on the new LLM/daily code
    paths.

20. **R20** — This feature reads only OpenAI's/Anthropic's own Admin Cost
    API credentials and Langfuse's existing credentials; it opens no new
    connection to Sonic's production database beyond what Langfuse's
    existing session→org join already requires (001 `adr/0001`'s read-only
    boundary, unchanged).
    *Test:* code/dependency review confirms the new OpenAI/Anthropic adapter
    modules have no import of or reference to Sonic's DB connection helper
    beyond the existing Langfuse session-org resolver already uses.

## Success Criteria

- **SC1** — Requirements R1–R20 all pass their stated tests.
- **SC2** — For any day within the current recompute window, 100% of
  in-scope org × cost_type (× vendor slice × model, where applicable)
  combinations **among `llm`, `infra_storage`, `infra_shared`, and
  `data_pipeline`** are in exactly one of computed/blocked, verified by
  direct query — zero combinations in neither state, zero fabricated
  `$0.00`, and zero fabricated even-split of a monthly-only bill standing in
  for a real daily figure. `vendor_saas` continues to be evaluated under
  001's existing monthly SC2, unchanged — it is not re-evaluated per-day by
  this feature.
- **SC3** — The scheduled job completes automatically, unattended, on the
  existing 6-hour cadence, recomputing the current day in place, for a
  minimum of one full week, with the new LLM real-total/proxy-share/
  per-model path participating in every run.
- **SC4** — For a sampled day with both OpenAI and Anthropic Admin Cost API
  data present, each vendor's `llm` total summed across all in-scope orgs
  equals that vendor's own Admin API total for that day (within rounding),
  verified by direct query.
- **SC5** — Zero instances, across a sampled window, of a vendor's real
  Admin-API total being silently redistributed across orgs when Langfuse's
  proxy-share data is absent/blocked for that day — it must render blocked
  per R13, never a silent even-split.

## Dependencies / Related Changes

These are surfaced now so architect/plan.md picks them up deliberately,
rather than discovering them mid-sprint the way 002 discovered several of
its own (see that spec's own "Dependencies" section for the precedent).

1. **001 `spec.md` Problem section** (the paragraph describing "LLM
   inference (Langfuse) and, as of spec 002, `infra_storage`/`infra_shared`/
   `data_pipeline` (Azure) now have live, automatic data sources") needs
   amendment once this ships: LLM's live source becomes OpenAI/Anthropic
   Admin Cost APIs (real total) + Langfuse (proxy share), not Langfuse alone.

2. **001 `spec.md` Non-Goals / Out of Scope** — no direct textual conflict
   found this round, but both sections should be re-read once R9–R17 land,
   since "the LLM/Langfuse-sourced category" is referenced elsewhere (e.g.
   002 spec's own R3/Non-Goals) as a fixed, unchanging thing that this
   feature now changes.

3. **A new ADR is needed** (or several — architect's call on how to split
   them), continuing the **shared, single ADR sequence** — note the
   established convention: spec 002's own `adr/` folder was never used; its
   real decision was recorded as `specs/001-sonic-cost-dashboard/
   adr/0030-...md`, continuing 001's numbering. The next ADR(s) for this
   spec should do the same (next number after 0030), not restart numbering
   inside this spec's own `adr/` folder. Must cover, at minimum:
   (a) the daily-grain supersession of `adr/0003`/`0022`/`0023`, explicitly
   scoped to the four daily categories and explicitly excluding
   `vendor_saas` (R8); (b) the LLM real-total-plus-proxy-share
   restructuring, parallel to how `adr/0030` recorded Azure's carve-out and
   its `pool_degraded` extension (R9–R14); (c) the schema/shape decision for
   per-vendor and per-model `llm` breakdowns (R15–R17) — whether this
   reuses/generalizes `vendor_slice` (currently CHECK-constrained to
   `cost_type = 'vendor_saas'` only) or adds a new dimension.

4. **`cost_fact`'s `cost_fact_period_is_month_start` CHECK constraint**
   (`0003_cost_fact.sql`) must be relaxed (not simply removed) so that
   `llm`/`infra_storage`/`infra_shared`/`data_pipeline` rows may carry any
   calendar day while `vendor_saas` rows remain CHECK-constrained to
   month-start — a **per-`cost_type` conditional CHECK**, not a blanket
   removal, given `vendor_saas`'s permanent exclusion (R1/R8). `job_run.period`
   and `cost_fact.period` are already `DATE`-typed — no column type change is
   needed.

5. **`worker/config.py` has zero getters** for `OPENAI_ADMIN_API_KEY` or
   `ANTHROPIC_ADMIN_API_KEY` today — only the standalone POC scripts read
   them via `os.environ`. `plan.md` must add these following the module's
   existing pattern (e.g. `get_azure_subscription_id`'s raise-on-missing
   shape, AF1), for architect to design.

6. **No existing adapter shape matches this integration.**
   `sonic_source_adapters.py::LangfuseSource` remains as the proxy-share
   source, but a new "vendor real-total" adapter shape (mirroring
   `AzureInfraCostSource`/`AzureBucketReportProvider`'s
   build-once-per-run/memoize/four-state-honesty pattern, minus the
   four-state honesty spectrum since OpenAI's/Anthropic's Costs APIs return
   an authoritative dollar figure directly, not an estimate) is needed for
   OpenAI and Anthropic — architect's design, not dictated here.

7. **ADR-0026 does not govern `poc_openai_cost_usage.py`/
   `poc_anthropic_cost_usage.py`** — same carve-out 002's own Dependencies
   item 9 already established for `poc_azure_cost_usage.py`. Architect is
   free to wrap or call these two scripts' existing entry points
   (`build_live_report`/`build_mock_report`, `aggregate_by_model`) as
   needed; "POC scripts stay unmodified" is not a blanket rule this feature
   inherits either.

8. **Neither POC script's live path has been exercised against a real
   Admin API key in this repo** (both scripts' own docstrings say so
   explicitly — OpenAI's contract was never independently re-verified
   against live docs at all; Anthropic's was verified against docs + an
   unauthenticated probe only). Architect/qa-engineer should treat both
   scripts' documented request/response shapes as **unconfirmed against a
   real authenticated call** until proven otherwise in this environment —
   this is a real execution risk, not a paperwork formality.

9. **Two concurrent run cadences/grains, introduced by the `vendor_saas`
   carve-out (resolved OQ-B1).** The scheduler must run a **daily** sweep
   for `llm`/`infra_storage`/`infra_shared`/`data_pipeline` while continuing
   to run the **existing monthly** sweep for `vendor_saas`, concurrently,
   without either corrupting the other's single-flight locking discipline
   (`adr/0017`/`0018`'s advisory lock currently assumes one grain/one sweep
   shape). This is a structural consequence the original draft of this spec
   did not anticipate (it assumed a single universal daily grain) — architect
   must design the two-cadence coexistence explicitly in `plan.md`/a new
   ADR, not treat it as a detail that falls out of R2/R8 automatically.

## Open Questions

### Resolved by sponsor (2026-07-22) — reflected directly in Requirements above
- Daily granularity is a **full re-architecture**, not an additive daily
  view alongside the existing monthly one, **for `llm`, `infra_storage`,
  `infra_shared`, and `data_pipeline`**. → G1/R1–R8.
- **`vendor_saas` (Fathom/Notion/HubSpot) is explicitly excluded from this
  feature's daily re-architecture** — sponsor: "skip these 3." It remains
  entirely month-keyed, computed exactly as it does today, permanently (not
  a temporary gap to revisit later) — it never gets a daily row, fabricated
  or otherwise, under this feature. → G1, R1, R2, R3, R4, R5, R6, R7, R8,
  SC2, Non-Goals, Out of Scope. **(OQ-B1, resolved.)**
- **R11's LLM split formula is confirmed exactly as specified**: each org's
  LLM cost = (vendor's real Admin API total for that day) × (org's share of
  that vendor's Langfuse-measured usage that day). Locked in — no longer a
  flagged assumption. → R11. **(OQ-A1, resolved.)**
- LLM real-cost sourcing: Admin API (OpenAI + Anthropic) becomes the
  real-dollar total; Langfuse becomes the proxy-share splitter — sponsor's
  "Option 1." → G2/R9–R14.
- Per-model LLM cost breakdown is in scope this round — sponsor's "Option
  3," new this round. → G3/R15–R17.
- GitHub billing / Stripe fees wiring — confirmed out of scope, a separate
  future initiative.
- A user-configurable granularity/grouping-toggle UI — confirmed deferred to
  a later backlog item.
- OpenAI's per-model split data-quality gap (noisier than Anthropic's) —
  confirmed an accepted limitation, not something to solve now. → R16.

### Flagged assumptions — product-owner's judgment call, open for correction at sign-off, not blocking
- **OQ-A2** — Whether Langfuse's per-session cost data can actually be split
  **by vendor** is assumed, not confirmed. A session that calls both OpenAI
  and Anthropic models needs its Langfuse-measured cost divided between the
  two vendors' proxy pools before R11's per-vendor split can be computed;
  this assumes Langfuse's existing model/generation-level fields make that
  possible. Not verified against Langfuse's live schema this round —
  flagged for architect to confirm before committing to R11's mechanism. If
  it is not possible at the session level, R11 as stated cannot be built as
  specified and this spec would need to be revisited, not silently patched
  around in plan.md.
- **OQ-A3** — Whether the new per-vendor/per-model `llm` split reuses/
  generalizes `cost_fact.vendor_slice` (currently CHECK-constrained to
  `vendor_saas` only) or adds an entirely new dimension is left to
  architect's `plan.md`/ADR (see Dependencies item 3c). R9–R17 state the
  requirement, not the schema.
- **OQ-A4** — Whether the per-model breakdown (R15–R17) is shown **per-org**
  (a new dimension in each org's detail view, 001 R8) or only as a
  vendor-wide/dashboard-wide aggregate (closer to 001 R10's allocation-
  method view) is not specified by the sponsor this round. Left open,
  flagged for `design.md`/ux-designer once resolved — not defaulted to
  either reading here.
- **OQ-A5 (new, surfaced by the `vendor_saas` carve-out above)** — The
  `vendor_saas` exclusion means the dashboard/read API must now display and
  compare a month-grain figure (`vendor_saas`) alongside day-grain figures
  (the other four categories) in the same views (totals, org detail,
  period-over-period, the period-selection control). This spec does not
  resolve how: e.g. does a day-range selection show `vendor_saas`'s figure
  labeled "month-to-date, not day-level"? Repeated per selected day within
  the month? Suppressed from day-level views and shown only in a separate
  month view? This is a genuine UX/API-shape gap this carve-out introduces
  that did not exist when the spec assumed a single universal grain —
  flagged for `design.md`/ux-designer and `plan.md`/architect to resolve
  together, not decided here.

### Deferred, not solved this round (explicit, recorded so it isn't lost)
- **OQ-B2** — Migration/backfill strategy for existing month-start
  `cost_fact` history (for `llm`/`infra_storage`/`infra_shared`/
  `data_pipeline`): leave it as-is (historical monthly snapshots only, R7);
  backfill retroactively to daily wherever the underlying source can still
  answer a historical daily query (Langfuse/Azure Monitor retention
  permitting); or some hybrid. Not resolved here — flagged for architect/
  sponsor, since it cannot be resolved at spec level without knowing each
  source's actual retention window.
- **OQ-B3** — Whether `poc_azure_cost_usage.py` (currently queried per
  calendar month via a `period_ym` string) can answer a genuine day-level
  query against Azure Monitor/Retail Prices with its existing four-state
  honesty model intact is **asserted, not verified**, this round. Azure
  Monitor cost-relevant usage metrics are commonly daily-rollup already, so
  this may be a non-issue — but that has not been confirmed against the
  live script.
- **OQ-B4** — The trailing-window day count (the day-grain replacement for
  `RECOMPUTE_BACKFILL_MONTHS`) and `MAX_RUN_AGE`'s day-scale reaper sizing
  are architect's tunable constants to choose, per `adr/0021`/`0023`'s own
  precedent of using a tunable constant rather than a sponsor-dictated
  number.
- **OQ-B5** — Whether the read API's default display range (currently "last
  several complete months plus current month-to-date," `adr/0020`) should
  become a day-count-based default (e.g. trailing 30/60/90 days) for the
  four daily categories is a display-default tuning choice for architect/
  ux-designer, not a hard requirement here.

**OQ-B1 and OQ-A1 are now resolved** (see "Resolved by sponsor" above). None
of the remaining open items (OQ-A2–OQ-A5, OQ-B2–OQ-B5) block this sign-off —
they are architect's/ux-designer's job to resolve in `plan.md`/`design.md`,
not a gate on this spec's approval.

## Out of Scope

- **`vendor_saas` (Fathom/Notion/HubSpot) re-keyed to daily grain, in any
  form (even a labeled estimate/allocation)** — permanently out of scope per
  sponsor decision (resolved OQ-B1); `vendor_saas` remains governed by
  001's existing `adr/0003`/`0022`/`0023` month-grain contract, unchanged,
  indefinitely.
- A user-configurable granularity/grouping-level toggle (daily/monthly/
  other) — deferred to a future backlog item per sponsor direction.
- GitHub billing (`poc_github_billing_usage.py`) and Stripe fees
  (`poc_stripe_fees_usage.py`) wiring — a separate future initiative.
- Making OpenAI's per-model LLM split as clean/reliable as Anthropic's —
  accepted limitation (R16).
- Any LLM vendor beyond OpenAI and Anthropic.
- Reconciliation of the Admin-API-derived real totals against actual AP
  ledger/invoices.
- Building a new billing-API integration for Fathom, Notion, or HubSpot, or
  changing how their monthly total is supplied.
- Retroactive backfill of historical daily figures for the four daily
  categories (OQ-B2, undecided).
- Migrating cost data to Sonic's shared production Postgres (001's existing
  non-goal, unchanged).
- Any authentication/access-control work (001's existing deferral,
  unchanged).
