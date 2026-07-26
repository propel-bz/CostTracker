# Plan: Daily Cost Granularity + LLM Real-Cost Vendor Split + Per-Model Breakdown

Owner: architect · Status: DRAFT — traces `specs/003-daily-granularity-and-llm-vendor-split/spec.md`
(APPROVED 2026-07-22), the constitution, `specs/001-sonic-cost-dashboard/` (spec/plan/ADR-0001, 0003,
0004, 0007, 0008, 0009, 0010, 0011, 0014, 0020, 0021, 0022, 0023), `specs/002-azure-live-cost-source/`
(spec/plan/tasks, ADR-0030), and the new ADR-0031/0032/0033 written this pass in
`specs/001-sonic-cost-dashboard/adr/`. Aligned to `specs/003-daily-granularity-and-llm-vendor-split/design.md`
(ux-designer, DRAFT) — OQ-A4/A5/B5 resolved there; this plan adopts those calls rather than re-deciding
the API shape independently.

Written against the **live tree**, read this pass: `worker/scheduler.py`, `worker/config.py`,
`app/compute/llm_cost.py`, `app/compute/azure_infra_cost.py`, `app/compute/orchestrator.py`,
`sonic_source_adapters.py`, `app/web/costs_api.py`, `app/web/org_render.py`, `app/persistence/cost_fact.py`,
`app/persistence/records.py`, the migration set (`0002`/`0003`/`0004`/`0011`), and the LLM/Azure POC
scripts' real entry points. Every design decision cites the concrete file/function it composes with.

---

## Read this first — findings that change the naive reading of the spec

Stated plainly because each blocks a sound design if missed. These are the analogue of 002 plan.md's
F-A/F-B/F-C.

- **F-1. `build_live_report` (OpenAI + Anthropic) is month-aggregating and destroys the per-day
  dimension.** Both POCs' `build_live_report(period)` take `period='YYYY-MM'` (validated by
  `month_bounds`/`PERIOD_RE`), fetch the whole month's 1d buckets, and flatten them into one month total
  (`aggregate_total`/`aggregate_by_model` for Anthropic; `parse_cost_buckets` for OpenAI both discard the
  per-bucket day). **The spec's Dependencies item 3 assumes `build_live_report` is the day-grain seam — it
  is not.** The day-capable seam is the lower-level client method (`AnthropicCostReportClient.get_cost_results`
  / `OpenAICostsClient.get_cost_buckets`) called with a single-day `[D, D+1)` window; `aggregate_by_model`/
  `parse_cost_buckets` (also named by item 3) then run unchanged on that day's results. The plan wraps the
  day-window client method, not `build_live_report`. See C3/C4 and ADR-0032 F-2.

- **F-2. Three of the four "daily" categories are Azure-sourced, and the Azure POC is month-scoped —
  OQ-B3 is not "a non-issue."** `infra_storage`/`infra_shared`/`data_pipeline` are all fed by
  `poc_azure_cost_usage.build_live_report`, whose `month_bounds` + period-spanning `calc_*` math produce
  **one figure per resource per whole period**. Azure Monitor's raw data *is* daily-capable (`interval="P1D"`,
  confirmed live in the POC's own comments), but the POC's pricing/aggregation layer is not. Converting the
  three Azure buckets to genuine day grain is the single largest feasibility/effort item in this feature —
  it requires either a per-day Azure scan (N scans per tick, expensive) or a POC modification to emit
  per-day line items. This is not free and is unverified at day grain. See C5, RK-D1, OQ-B3.

- **F-3. The month-start CHECK exists in FOUR places plus one Python mirror, not one.** Spec Dependencies
  item 4 named only `cost_fact.cost_fact_period_is_month_start`. Verified this pass, it also exists in
  `job_run` (`0002`), `unattributed_llm` (`0004`), and `azure_cost_line` (`0011`), plus a hardcoded
  month-start + `vendor_saas`-only-`vendor_slice` assertion in `records.py::CostFactRecord.__post_init__`.
  A day-grain write fails at the first insert unless all five are reconciled. See Data Model Changes, ADR-0033 §4.

- **F-4. OQ-A2 is genuinely unverifiable in this environment and is a HARD build-gate, not an assumption.**
  R11's per-vendor split needs Langfuse cost queryable at `(sessionId × model)` granularity. The current
  adapter queries `view: traces, dimensions: [sessionId]` only — it has never grouped by model, and model
  is an observation-level attribute a trace-view group-by cannot express. Whether the v1 `observations`
  metrics view accepts `sessionId` as a groupable dimension (v2 forbids it, HTTP 400) and what its cost
  measure is named are both unverified, and cannot be verified here (no Langfuse credential). The plan does
  **not** assume R11 is buildable; it gates the R11 mechanism behind a live probe (DG-LLM-A2). See ADR-0032 §6.

- **F-5. The read layer, KPI arithmetic, and `CATEGORY_SLICES` all assume `llm` is a single NULL-slice
  month cell.** `costs_api.py` lists `llm` in `NON_VENDOR_COST_TYPES` and is month-granular throughout
  (`parse_period_param` snaps days to month-start; `month_series`; `_delta_cell` month-over-month).
  `org_render.py::compute_kpis` sums all five categories into one grain-blind "Total spend" figure — ported
  naively, it would blend one day's spend with a whole month's `vendor_saas` bill (ux-designer's highest-value
  finding). Generalizing `llm` to per-vendor slices + day grain is cross-cutting, not additive. See C6/C7/C8.

---

## Architecture Overview

**(traces R1–R20; ADR-0031, 0032, 0033)**

The feature enters at three seams and rides existing mechanisms from there: (a) the scheduler gains a
**second, daily sweep** alongside the existing monthly one, under one lock; (b) the `llm` producer is
re-sourced from two new **vendor real-total adapters** (numerator) × the **existing Langfuse proxy**
(denominator), split per vendor; (c) the schema relaxes four month-start CHECKs by grain and adds a
per-model detail table. `vendor_saas` is untouched everywhere.

One scheduled 6-hour tick (`RecomputeScheduler._run_scheduled`), post-change:

```
_run_scheduled()  -- ONE advisory-lock hold spanning BOTH sweeps (ADR-0031 §3)
  ├─ run_daily_sweep()   grain='day'  -> for each day in [D-DAILY_BACKFILL_DAYS .. D]:
  │     run_job(period=day, grain='day', produce_records=daily_factory(day))
  │        └─ run_orchestrator(period=day, categories={llm, infra_storage, infra_shared, data_pipeline})
  │              ├─ llm  producer  -> OpenAICostSource / AnthropicCostSource (real total, per vendor/day)
  │              │                     × LangfuseVendorShareSource (per-(session,vendor) proxy)  [OQ-A2 gate]
  │              │                     -> two cost_fact slices (openai, anthropic) + llm_model_cost_line detail
  │              └─ infra_* / data_pipeline -> AzureDailyBucketProvider.bill_state_for(day, bucket)  [F-2]
  └─ run_monthly_sweep()  grain='month'  -> existing vendor_saas monthly sweep, UNCHANGED (ADR-0003/0022/0023)
        └─ run_job(period=month_start, grain='month', produce_records=vendor_factory(month))
              └─ run_orchestrator(period=month, categories={vendor_saas})
```

- **Single-grain runs preserve ADR-0022.** Each `job_run` is single-grain, so `job_run.period` == every
  produced `cost_fact.period` for that run still holds and is still asserted before write.
- **Orchestrator is still the sole `cost_fact` writer** (ADR-0011, R19). The new vendor adapters and the
  `llm_model_cost_line` writer return/persist structures through the orchestrator; none writes `cost_fact`
  directly.
- **Honesty guarantees inherited, not rebuilt** (R2/R3/R4/R12/R13, SC2): per-vendor `llm` blocking rides
  the exact `vendor_saas` composite-slice machinery; per-cell isolation rides `run_cells`; idempotency rides
  `upsert_cost_facts`.

---

## Component Breakdown

### C1 — `worker/config.py` (MODIFY) — LLM Admin-key getters + day-grain tunables
**(traces R9, R10, R12; Dependencies items 5, 8; OQ-B4; ADR-0031 §5/§6, ADR-0032 §5)**

Following the module's existing raise-on-missing (required) / default-fallback (optional) convention exactly:

- `class MissingLLMAdminCredentialError(RuntimeError)` — mirrors `MissingAzureCredentialError`.
- `get_openai_admin_api_key() -> str` / `get_anthropic_admin_api_key() -> str` — **required** per vendor;
  raise `MissingLLMAdminCredentialError` when unset (mirrors `get_azure_subscription_id`). A missing key
  Blocks only that vendor's `llm` slice (R12), via `run_cells` isolation.
- `get_daily_recompute_backfill_days() -> int` — default `DEFAULT_DAILY_RECOMPUTE_BACKFILL_DAYS = 2`
  (OQ-B4; reasoning below). The `vendor_saas` monthly sweep keeps `get_recompute_backfill_months()` (=2),
  unchanged.
- `get_day_grain_job_run_max_age_hours() -> float` — default `1.0` (OQ-B4; reaper sizing for `grain='day'`
  runs). `get_job_run_max_age_hours()` (=5h) stays the `grain='month'` bound, unchanged.

Secrets load via env/`.env` only; no getter logs a raw value (constitution rule 2).

### C2 — Schema migration `0012` + `records.py` (MODIFY) — relax four CHECKs by grain, add grain/vendor/model dimensions
**(traces R1, R7, R8, R14; Dependencies items 2, 4; ADR-0031 §2, ADR-0033 §4)** — see Data Model Changes for SQL.

### C3 — `app/compute/anthropic_cost.py` (NEW) — Anthropic real-total + per-model day adapter
**(traces R10, R12, R15, R17, R20; ADR-0032 §5; Dependencies items 6, 7)**

Mirrors `AzureInfraCostSource`/`AzureBucketReportProvider`'s build-once-per-run/memoize shape, minus the
four-state honesty spectrum (the Admin API returns an authoritative figure, computed-or-blocked). Public
shape the tasks build against:

- `AnthropicCostSource(admin_api_key)` — raises `sonic_source_adapters.MissingCredentialError` at
  construction if key absent (R12).
- `.day_report(day: date) -> VendorDayReport` — calls `AnthropicCostReportClient(key).get_cost_results(
  starting_at=day, ending_at=day+1d, group_by=DEFAULT_GROUP_BY, limit=1)` **[F-1: not `build_live_report`]**,
  then `aggregate_total(results)` → real day total, `aggregate_by_model(results)` → per-model list (R15).
  Asserts `day_bucket_count == 1` (the day-boundary sanity check the POC already carries for months, scoped
  to one day) and raises `VendorReportError` otherwise — never trusts a 0- or 2-bucket day silently.
- `AnthropicDayReportProvider` — per-run memoizing wrapper (period-day-keyed cache, success-or-failure),
  bounded by a timeout guard modeled on `AzureInfraCostSource.build`'s `threading.Thread(daemon=True)`
  pattern (the vendor APIs also have no client-side timeout on the paginating loop — same hang hazard AC5
  found for Azure; do not reuse `concurrent.futures.ThreadPoolExecutor` — see that ticket).
- `VendorDayReport` (frozen dataclass): `vendor='anthropic'`, `day`, `total_usd: Decimal`,
  `by_model: list[(model, amount, method='admin_api_model')]`.

R20 evidence: this module imports only `poc_anthropic_cost_usage`, `sonic_source_adapters.MissingCredentialError`,
`worker.config`, stdlib — **no** Sonic connection helper (audited by DG-safety, see §Sonic boundary).

### C4 — `app/compute/openai_cost.py` (NEW) — OpenAI real-total + best-effort per-model day adapter
**(traces R9, R12, R16, R17, R20; ADR-0032 §5)**

Identical shape to C3, for OpenAI: wraps `OpenAICostsClient.get_cost_buckets(start_time=day, end_time=day+1d,
group_by=['line_item'], limit=1)` **[F-1]** + `parse_cost_buckets` → real day total + per-line-item
breakdown. `by_model` entries carry `method='admin_api_lineitem_besteffort'` and the **verbatim** line-item
text as the model label (R16 — never normalized/merged; see design.md §4 edge). This is the R16 "known,
accepted data-quality limitation" — surfaced with a distinct confidence marker, never held to R15's bar.

### C5 — `app/compute/azure_infra_cost.py` day-grain extension (MODIFY, HIGH-RISK) — daily Azure bucket totals
**(traces R1, R2, R4; F-2; OQ-B3; RK-D1)**

The existing `AzureBucketReportProvider` memoizes per `period_ym` (month) and calls month-scoped
`build_live_report`. For the three Azure daily categories it must yield a **per-day** `BucketBillState`.
Two options, decision-gated (DG-AZ-DAYGRAIN, product/architect + sponsor, given cost):

- **Option 5a (per-day scan, no POC change): call `build_live_report` for a single-day window per target
  day.** Requires generalizing the Azure POC's `month_bounds`/entry point to accept a `[day, day+1)` window
  (a POC modification, permitted for the Azure POC under 002 Dependencies item 9 + AC5's sponsor
  ratification of narrow POC edits). Cost: one full-subscription scan (~40–50s post-AC5) **per day** in the
  daily trailing window, per tick. With `DAILY_RECOMPUTE_BACKFILL_DAYS=2` that is ~3 scans/tick.
- **Option 5b (scan month once, slice by day): modify the POC to emit per-day line items** from the daily
  Monitor bins it already fetches (`interval="P1D"`). More efficient (one scan covers the window) but a
  larger, riskier POC rework — many `calc_*` functions do whole-period math (`hours_of_overlap`,
  BlobCapacity averaging, monthly-retail-rate proration) that must be re-expressed per day and re-verified.

**Recommendation: 5a for the first cut** (smaller blast radius; keeps the POC's verified per-period pricing
intact, just narrows the window), with 5b as a soak-time optimization if per-day scan cost proves too high.
Either way the per-day proration of monthly retail rates is currently **unexercised at day grain** and must
be verified against a live single-day run before these three categories are trusted at day grain
(DG-AZ-DAYGRAIN + a qa live check). The four-state honesty model is per-resource and grain-agnostic, so it
survives the narrowing (OQ-B3 verdict). `azure_cost_line` becomes day-keyed (Data Model Changes).

### C6 — `app/compute/llm_cost.py` (REWRITE) + `app/compute/langfuse_vendor_share.py` (NEW) — real-total × per-vendor proxy split
**(traces R9–R14, R17, R18, R19; ADR-0032, ADR-0033 §1/§3; OQ-A2 gate)**

`compute_llm_cost_facts` is rewritten from "Langfuse total → per-org" to "per vendor: real Admin total ×
per-org Langfuse vendor-share":

- **New `LangfuseVendorShareSource`** (wraps `LangfuseSource`): returns per-(sessionId, vendor) Langfuse cost
  for a day, via the `(sessionId × model)` query gated by DG-LLM-A2 (F-4), mapping model→vendor. **This
  module is not built until DG-LLM-A2 passes.** If the probe fails, stop and escalate (ADR-0032 §6) — do not
  substitute total-Langfuse-share.
- For each vendor V ∈ {openai, anthropic} and day D:
  - Real total = C3/C4 provider's `.day_report(D).total_usd` (blocked → V's slice Blocked, R12).
  - Per-org share = org's Langfuse V-cost / total in-scope Langfuse V-cost; org's `llm[V]` = real total ×
    share (R11, formula locked by OQ-A1).
  - Langfuse absent → **every** vendor's slice Blocked for D (R13), never an even-split (SC5).
  - Sessions resolving to no org → per-vendor `unattributed_llm` row (R14); sessions resolving to org
    65/780 dropped (R18, ADR-0014).
- Emits `CostFactRecord(cost_type='llm', vendor_slice=V, ...)` (two slices/org/day, ADR-0033 §1) and, into
  a sink, the per-(vendor, model) breakdown for `llm_model_cost_line` (R15/R16/R17).
- `upsert_unattributed_llm` + the `unattributed_llm` schema gain a `vendor` dimension (ADR-0033 §3).

### C7 — `app/web/costs_api.py` (REWRITE, FRONTEND) — mixed-grain read contract
**(traces R5, R6, R14, R18; ADR-0031 read-interaction; design.md §2/§5; OQ-A5)**

Redesign the month-granular read layer for the mixed-grain reality, adopting design.md's OQ-A5 resolution
verbatim (vendor_saas never day-split):

- `parse_period_param` accepts full `YYYY-MM-DD` day values for the four daily categories (no longer snaps
  to month-start for them); `month_series` → a **day series** for the four, retaining a **month series** for
  `vendor_saas`. `fmt_period` renders `YYYY-MM-DD` (day) or `YYYY-MM` (vendor_saas) per grain. `_delta_cell`
  computes **day-over-day** for the four; `vendor_saas` gets its own **month-over-month** delta, never a
  fabricated day delta (R5 test).
- `vendor_saas` is returned as an **array of per-month facts** for every calendar month the `[from,to]` span
  touches (design.md §5), each independently Computed/Blocked/Not-yet-run — never a single value, never
  interpolated to a day. `llm` becomes a two-slice composite (openai/anthropic) via a generalized
  `_vendor_composite_cell` (ADR-0033 §1; design.md §R12).
- Validation (ADR-0020 §3) preserved: inverted/unparseable/out-of-history → explicit 400, never empty 200.
- Pre-cutover historical grain boundary (design.md §6, OQ-B2) is flagged, not silently rendered as
  Not-yet-run — see Open Questions.

### C8 — `app/web/org_render.py::compute_kpis` + `totals_render.py`/`gaps_render.py`/new per-model view (MODIFY/NEW, FRONTEND) — grain-honest display
**(traces R4, R5, R6, R12, R13, R14, R15, R16, R17; design.md §2/§4/§5; ux-designer KPI finding)**

- **`compute_kpis` grain-split (highest-value UX fix):** replace the single grain-blind "Total spend" sum
  with "Total spend today (4 daily categories)" + a separate, distinctly-labeled "Vendor/SaaS this month"
  figure — **never summed together** (design.md §2). Exclude `vendor_saas` from the cross-category
  "largest share" and "delta" KPIs; surface its month-over-month change independently. This is a correctness
  fix (grain-mixing = fabricated precision), not cosmetic.
- Totals matrix / trend: day columns for the four; `vendor_saas` in its own labeled per-month slot with a
  grain legend (design.md §2); no per-day stacked `vendor_saas` segment.
- LLM composite cell: reuse the `_vendor_composite_cell` chip pattern generalized to {openai, anthropic}
  (design.md §R12).
- Unattributed view: per-vendor figures (R14; design.md §R12/R14).
- New dashboard-wide per-model view (OQ-A4: vendor-wide only, not per-org), reading `llm_model_cost_line`;
  OpenAI rows carry the R16 best-effort marker (design.md §4).
- Job-status widget: two lines — daily-categories last run + vendor_saas(monthly) last run (design.md §5;
  ADR-0031 §4).

### C9 — `worker/scheduler.py` (MODIFY) — dual-cadence sweep under one lock
**(traces R2, R4; Dependencies item 9; ADR-0031 §3/§4/§5/§6)**

- Add `sweep_days(today, backfill_days)` (day analogue of `sweep_periods`) and `run_daily_sweep(...)`
  (grain='day'). Keep `sweep_periods`/`run_sweep` for the monthly `vendor_saas` sweep (grain='month').
- `_run_scheduled` acquires the advisory lock **once**, runs `run_daily_sweep` then `run_monthly_sweep`
  under that single hold (ADR-0031 §3), releases once (via `release_recompute_lock_swallowing_errors`).
- `run_job`/`start_job_run` thread `grain` alongside `period` (ADR-0022 seam extended with grain).
- The reaper (`reap_stale_running_runs` and the web-side `_reap_stale_running_job_runs`) key `MAX_RUN_AGE`
  off `job_run.grain` (ADR-0031 §5): 1h for day, 5h for month.
- `POST /api/refresh` (`dispatch_refresh`) accepts a `grain` + bounds the day period against
  `sweep_days` (the day analogue of `validate_period_within_window`).

### C10 — `app/compute/orchestrator.py` (MODIFY) — category subset per grain + cross-grain HubSpot denominator
**(traces R1, R2, R11, R17, R19; ADR-0031, ADR-0032, ADR-0033)**

- `build_default_cells`/`run_orchestrator` accept a `categories` subset so a day-run builds only
  {llm, infra_storage, infra_shared, data_pipeline} and a month-run builds only {vendor_saas}. Coverage
  (`_assert_full_coverage`) is checked over the subset run — unchanged mechanism.
- Wire C3/C4 providers + `LangfuseVendorShareSource` into the `llm` cell; wire the day-grain Azure provider
  (C5) into the three infra cells (replacing the month provider on the day path).
- **Cross-grain HubSpot denominator (genuine new dependency):** `compute_allocated_so_far_excl_vendor`
  currently sums the four non-vendor categories' *same-period* spend to feed HubSpot's spend-share proxy.
  With the four now daily and `vendor_saas` monthly, HubSpot's monthly run must sum the four daily
  categories **over the whole month** to build its monthly denominator. This is a real cross-grain read
  the month-run must perform (sum day rows → month total per org). Flagged as C10's hardest sub-task; must
  treat an org with any missing/blocked day in the month as unmeasurable for that month's HubSpot share
  (the day-grain restatement of the existing "None if any of the four is not computed" rule).
- Persist `llm_model_cost_line` via a new writer (C6 sink → `app/persistence/llm_model_cost_line.py`),
  isolated exactly like `_persist_azure_detail`/`_persist_llm_unattributed_and_note`.

---

## Data Model Changes

**(Cross-check against `DATABASE_SCHEMA.md` — source of truth, constitution rule 1; updated as part of C2's
ticket. ADR-0008 forward-only: one new migration `0012`, never editing 0002/0003/0004/0011.)**

New migration `app/db/migrations/0012_daily_grain_and_llm_vendor_model.sql` (auto-applied; not held out):

1. **`cost_fact` — grain-by-cost_type CHECK + generalized vendor_slice** (ADR-0033 §1/§4):
   - `DROP CONSTRAINT cost_fact_period_is_month_start;`
   - `ADD CONSTRAINT cost_fact_period_grain_by_cost_type CHECK (cost_type <> 'vendor_saas' OR period =
     date_trunc('month', period)::date);` (four daily categories: any day; vendor_saas: month-start).
   - `DROP CONSTRAINT cost_fact_vendor_slice_matches_cost_type;` add generalized:
     `vendor_saas ⇔ slice ∈ {fathom,notion,hubspot}; llm ⇔ slice ∈ {openai,anthropic}; else slice NULL`;
     and widen the slice value CHECK to include `openai`/`anthropic`.
   - **Unique indexes UNCHANGED** — they already key on `period` (contra Dependencies item 2). A day row
     and a legacy month-start row for the same (org, cost_type) are distinct keys; `llm` slices land in the
     `cost_fact_uniq_vendor` (vendor_slice IS NOT NULL) index, same as vendor_saas.
2. **`job_run` — grain column + grain-conditional CHECK** (ADR-0031 §2):
   - `ADD COLUMN grain TEXT NOT NULL DEFAULT 'month' CHECK (grain IN ('day','month'));`
   - `DROP CONSTRAINT job_run_period_is_month_start;` add `CHECK (grain <> 'month' OR period =
     date_trunc('month', period)::date);`
3. **`unattributed_llm` — vendor dimension + day grain** (ADR-0033 §3):
   - `ADD COLUMN vendor TEXT CHECK (vendor IN ('openai','anthropic'));` `DROP CONSTRAINT
     unattributed_llm_period_is_month_start;` drop the `(period)` unique index, add unique `(period, vendor)`.
4. **`azure_cost_line` — day grain** (ADR-0033 §4): drop its month-start CHECK; `period` becomes a day.
5. **`llm_model_cost_line` (NEW)** (ADR-0033 §2):
   ```sql
   CREATE TABLE IF NOT EXISTS llm_model_cost_line (
       id BIGSERIAL PRIMARY KEY,
       run_id BIGINT REFERENCES job_run (id),
       period DATE NOT NULL,                       -- a calendar day (llm is daily)
       vendor TEXT NOT NULL CHECK (vendor IN ('openai','anthropic')),
       model  TEXT NOT NULL,                       -- verbatim; free text (R16)
       amount_usd NUMERIC(14,4) NOT NULL,
       method TEXT NOT NULL CHECK (method IN ('admin_api_model','admin_api_lineitem_besteffort')),
       note TEXT NOT NULL DEFAULT '',
       computed_at TIMESTAMPTZ NOT NULL DEFAULT now()
   );
   CREATE INDEX IF NOT EXISTS idx_llm_model_cost_line_period_vendor ON llm_model_cost_line (period, vendor);
   ```
   Written delete-by-(period,vendor)-then-insert (idempotent re-run, R3), via `app/persistence/
   llm_model_cost_line.py` — not a `cost_fact` writer (ADR-0011).
6. **`records.py::CostFactRecord.__post_init__` (Python mirror, ADR-0033 §4):** replace the hardcoded
   month-start assertion with the grain-by-cost_type rule; generalize the vendor_slice/cost_type match to
   admit `llm ⇔ {openai,anthropic}`. `CATEGORY_SLICES['llm']` → `('openai','anthropic')`;
   `sc2_coverage` picks up the two `llm` slices automatically.

Pre-cutover month-start rows for the four categories remain valid under the relaxed CHECKs (R7). No column
type change (period/`job_run.period` already `DATE`). `manual_bill_total` unchanged (still vendor_saas).

---

## Integration Points

**(traces R1, R2, R12, R13, R19, R20)**

- **I1 — Dual cadence, one lock (R2):** `_run_scheduled` runs daily-then-monthly sweep under one
  `RECOMPUTE_ADVISORY_LOCK_KEY` hold (ADR-0031 §3). No separate timer/thread/cron; both grains ride the one
  6h `IntervalTrigger`.
- **I2 — Per-vendor / per-category isolation (R12/R13):** the two vendor adapters and Langfuse are consumed
  inside `run_cells`'s existing `try/except`; a vendor Admin-key/report failure Blocks only that vendor's
  slice; Langfuse failure Blocks both slices — inherited, not rebuilt.
- **I3 — Sole `cost_fact` writer (R19):** producers return records; `run_job` persists via
  `upsert_cost_facts`. `llm_model_cost_line`/`unattributed_llm` are aux tables written by the orchestrator,
  never `cost_fact`.
- **I4 — Idempotency (R3):** day rows ride the existing ON-CONFLICT upsert (period is in the key);
  `llm_model_cost_line` uses delete-by-(period,vendor)-then-insert.
- **I5 — Sonic prod boundary (R20, ADR-0001):** the two new vendor adapters open **no** Sonic connection
  (OpenAI/Anthropic APIs only). Langfuse per-vendor share still uses the **existing** `SonicDB.get_session_org_map`
  session→org resolver — no new Sonic path. See §Sonic boundary.
- **I6 — Config/secrets (constitution rule 2):** `OPENAI_ADMIN_API_KEY`/`ANTHROPIC_ADMIN_API_KEY` load via
  `worker/config.py` only; never committed/logged.

---

## Risks & Mitigations

- **RK-D1 — Daily Azure scan cost (highest cost risk, F-2/C5).** Three of four daily categories require a
  per-day Azure figure; the POC scan is ~40–50s and month-scoped. A day trailing window × per-day scan ×
  every 6h tick multiplies Azure/ARM/Retail fan-out. *Mitigation:* small `DAILY_RECOMPUTE_BACKFILL_DAYS=2`;
  Option 5a first (bounded), 5b (scan-once-slice-by-day) as a soak-time optimization; the per-day proration
  must be live-verified before trust (DG-AZ-DAYGRAIN). This is the single largest feasibility item.
- **RK-D2 — OQ-A2 unproven (F-4).** R11 rests on Langfuse `(sessionId × model)` grouping, unverified and
  unverifiable here. *Mitigation:* hard build-gate DG-LLM-A2 (live probe) before the R11 mechanism; defined
  stop-and-escalate branch if it fails (ADR-0032 §6). Do not guess.
- **RK-D3 — POC live paths never exercised against real keys (F-3, Dependencies item 8).** Both LLM POCs'
  authenticated round trips and response shapes are unconfirmed. *Mitigation:* a qa live-key smoke test per
  vendor is a prerequisite for C3/C4 sign-off; the day-bucket-count sanity check + distinct error types
  guard against silent wrong answers.
- **RK-D4 — Vendor API client-side hang.** The POC paginating loops have no client-side timeout (same
  hazard AC5 found for Azure). *Mitigation:* wrap in the `threading.Thread(daemon=True)` timeout guard AC5
  established; never `concurrent.futures.ThreadPoolExecutor` (atexit-join hang).
- **RK-D5 — Migration blast radius (F-3/F-5).** Four CHECK sites + Python mirror + `llm` NULL-slice→2-slice
  is cross-cutting; a partial change fails at first insert or, worse, admits a mixed-grain row. *Mitigation:*
  one atomic migration `0012`; the ADR-0022 assertion + grain CHECK both reject a mixed-grain batch loudly;
  qa verifies pre-cutover history survives (R7).
- **RK-D6 — KPI/read-layer grain-mixing (F-5, ux finding).** `compute_kpis` and the read API assume single
  grain. *Mitigation:* C7/C8 grain-split per design.md §2; SC2 already forbids a fabricated monthly-standing-
  in-for-daily figure — extend the SC2 check to assert no cross-grain blend.
- **RK-D7 — Cross-grain HubSpot denominator (C10).** The monthly HubSpot proxy now depends on summing the
  four daily categories over a month; an incomplete day silently understates it. *Mitigation:* treat any
  missing/blocked day in the month as unmeasurable (day-grain restatement of the existing None-rule).
- **RK-D8 — OpenAI per-model noise (R16).** Accepted limitation; *mitigation:* distinct confidence marker
  (design.md §4), verbatim labels, never held to R15's bar.

---

## Explicit Non-Approach

- **Rejected: re-keying `vendor_saas` to daily in any form.** Permanent sponsor carve-out (OQ-B1, R1/R8);
  a fabricated/allocated daily vendor_saas figure is exactly SC2's forbidden "monthly bill standing in for a
  real daily figure." vendor_saas stays month-grain under ADR-0003/0022/0023 unchanged.
- **Rejected: using `build_live_report` for day grain (F-1).** It month-aggregates and discards the day.
  The adapters call the day-window client method + `aggregate_by_model`/`parse_cost_buckets`.
- **Rejected: assuming OQ-A2 works and building R11 against it (F-4).** Gated on a live probe; stop-and-
  escalate if it fails. Also rejected: the silent fallback of splitting a vendor's real total by each org's
  share of *total* Langfuse cost — it charges an Anthropic-only org for OpenAI spend and violates R11's test.
- **Rejected: even-splitting a vendor's real total across orgs when Langfuse is down.** R13/SC5 —
  Langfuse-absent Blocks every vendor's slice; never a fabricated split.
- **Rejected: falling back to Langfuse's `sum(totalCost)` estimate as a substitute dollar figure when a
  vendor Admin API is down (R12).** That vendor's slice Blocks; no estimate substitution.
- **Rejected: a per-model column on `cost_fact` / overloading `vendor_slice` with model (ADR-0033 §2).**
  Model is unbounded/best-effort free text; it goes in `llm_model_cost_line`, reconciling to the slice total.
- **Rejected: per-org per-model breakdown this round (OQ-A4, design.md §4).** Would compound the unconfirmed
  OQ-A2 assumption with a second finer one; vendor-wide only.
- **Rejected: two independent advisory locks for the two cadences.** Would let the expensive daily and
  monthly sweeps run concurrently, doubling peak fan-out; one shared lock, sequential sweeps (ADR-0031 §3).
- **Rejected: a single blanket `MAX_RUN_AGE`.** A day-run is far shorter than a monthly Notion crawl; sized
  per grain (ADR-0031 §5).

---

## Open Questions — resolution status

- **OQ-A1 (split formula) — RESOLVED by sponsor.** Adopted verbatim in C6 (R11).
- **OQ-A2 (Langfuse per-vendor split) — NOT RESOLVED; HARD BUILD-GATE (DG-LLM-A2).** Unverifiable here (no
  creds). The R11 mechanism (C6 `LangfuseVendorShareSource`) is blocked until a live probe confirms
  `(sessionId × model)` grouping on the v1 observations view. If it fails → spec revision, stop (ADR-0032 §6).
  This is the single item most likely to force a spec change.
- **OQ-A3 (per-vendor/per-model schema) — RESOLVED (ADR-0033).** Generalize `vendor_slice` for per-vendor
  (in cost_fact, inherits SC2); new `llm_model_cost_line` for per-model.
- **OQ-A4 (per-model per-org vs vendor-wide) — RESOLVED by ux-designer (design.md §4): vendor-wide only.**
  `llm_model_cost_line` is per-(period,vendor,model), matching. Flagged to ux-designer as the owner if
  sponsor later wants per-org.
- **OQ-A5 (mixed-grain display) — RESOLVED by ux-designer (design.md §2/§5).** Adopted in C7: vendor_saas as
  a per-month array, never day-split/interpolated. **This plan defers the read-API response *shape* to
  design.md §5 rather than deciding it independently** — the C7 ticket must match design.md, not foreclose it.
- **OQ-B2 (historical daily backfill) — RESOLVED: do NOT backfill this round.** Reasoning from actual
  retention: Azure Monitor platform-metric retention is ~93 days (a documented Azure limit — daily backfill
  of the three Azure categories beyond ~93 days is structurally impossible, the underlying usage metrics
  don't exist); Langfuse self-hosted retention is **unconfirmed** (ADR-0021 already flagged confirming it in
  soak); OpenAI/Anthropic Admin history is longer (~1y-ish) but unverified. With three of four categories
  hard-capped at ~93 days and `llm`'s proxy source unconfirmed, historical daily backfill is not committed
  (matches spec Non-Goal). Historical month-start rows are preserved/queryable (R7). The pre-cutover
  grain-boundary *display* (design.md §6) needs an explicit "no day-level data this far back" state, not a
  misleading Not-yet-run — flagged to ux-designer + product-owner.
- **OQ-B3 (Azure day-level query) — RESOLVED with a caveat (F-2/C5).** Azure Monitor's raw data is
  day-capable and the four-state honesty survives day grain, so it is *feasible* — but the POC's month-scoped
  pricing pipeline must be narrowed to a single-day window (Option 5a) and the per-day proration live-verified
  (DG-AZ-DAYGRAIN). Not the "non-issue" the spec assumed.
- **OQ-B4 (tunable constants) — RESOLVED with reasoning (ADR-0031 §5/§6, C1):**
  `DAILY_RECOMPUTE_BACKFILL_DAYS=2` (vendor APIs restate a day for ~24–48h; small to bound RK-D1's Azure
  cost); day-grain `MAX_RUN_AGE=1.0h` (a day-run is a few API calls + one Azure scan; generous over that,
  far tighter than the 5h monthly bound). Both env-tunable; re-tune from V3 soak. `vendor_saas` keeps
  `RECOMPUTE_BACKFILL_MONTHS=2` / `MAX_RUN_AGE=5h`.
- **OQ-B5 (default display range) — RESOLVED by ux-designer (design.md §3): trailing 30 days** (a display
  default, distinct from OQ-B4's scheduler window). Adopted in C7.

---

## Sonic prod DB boundary determination (R20, ADR-0001) — is a db-safety-auditor gate required?

**Answer: YES — a db-safety-auditor confirmation gate is required, and NO new Sonic prod connection is
introduced by design.**

- **No new Sonic path:** the two new vendor adapters (`openai_cost.py`/`anthropic_cost.py`) talk only to
  OpenAI/Anthropic Admin APIs (structurally identical to the Azure adapter talking only to Azure); the
  dual-cadence scheduler operates on the app-owned datastore + orchestrator. The per-vendor Langfuse split
  reuses the **existing** `SonicDB.get_session_org_map` session→org resolver — the same single Sonic read
  001 already makes, with no widened footprint.
- **Why a gate is still required (not because a violation was found):** R20 is an explicit requirement with a
  stated test ("code/dependency review confirms the new adapter modules have no import of Sonic's DB
  connection helper"), and 002 established the precedent that this class of claim is confirmed by
  db-safety-auditor (002 AV1 AC2), not self-asserted — constitution rule 3 (no actor verifies its own work).
  This feature *also* heavily rewrites the LLM path that *does* use the Sonic resolver, so the auditor must
  confirm the rewrite keeps that read unchanged (still one session→org read, still read-only, no new query).
- **Scope of the gate:** import/AST/dependency audit of `openai_cost.py`, `anthropic_cost.py`,
  `langfuse_vendor_share.py`, and the rewritten `llm_cost.py` — no import of/reference to the Sonic
  connection helper beyond the existing resolver; `INSERT INTO cost_fact` still resolves to exactly one
  module (ADR-0011). Carried on ticket AV1 (§tasks).

---

## Requirement Traceability

| Requirement (spec 003) | Addressed by |
|---|---|
| R1 daily grain (4 categories) | C2 migration; C5 (Azure day); C6 (llm day); C9 sweep; C10 subset; ADR-0031/0033 |
| R2 daily run-target-period + dual cadence | C9 (`run_daily_sweep`, one lock); C10 (categories subset); ADR-0031 §1/§3 |
| R3 idempotent daily re-run | I4; `upsert_cost_facts` (period in key); `llm_model_cost_line` delete-then-insert |
| R4 6h current-day-to-date recompute | C9 (daily sweep on the 6h tick); C8 day-to-date label; ADR-0031 §1 |
| R5 day-level range + day-over-day delta | C7 (`parse_period_param`/day series/`_delta_cell`); design.md §2/§5 |
| R6 day-level picker | C8 + design.md §1 (from/to day fields) |
| R7 preserve month-start history | C2 (relaxed CHECK admits month-start); ADR-0031 §7; OQ-B2 |
| R8 partial supersession of 0003/0022/0023 | ADR-0031 (explicit partial supersession, vendor_saas excluded) |
| R9 OpenAI Admin real total | C4 (`OpenAICostSource`); C6; ADR-0032 §1 |
| R10 Anthropic Admin real total | C3 (`AnthropicCostSource`); C6; ADR-0032 §1 |
| R11 Langfuse per-vendor proxy share | C6 (`LangfuseVendorShareSource`); **gated DG-LLM-A2**; ADR-0032 §2/§6 |
| R12 per-vendor independent blocking | C6; ADR-0033 §1 (slice inherits R6 machinery); I2; design.md §R12 |
| R13 Langfuse-absent blocks all vendors | C6; ADR-0032 §4; SC5 |
| R14 unattributed preserved per-vendor | C6; ADR-0033 §3 (`unattributed_llm.vendor`); C8 |
| R15 Anthropic per-model breakdown | C3 (`aggregate_by_model`); `llm_model_cost_line`; C8; ADR-0033 §2 |
| R16 OpenAI per-model best-effort | C4 (`parse_cost_buckets` line-item); `method='...besteffort'`; design.md §4 |
| R17 per-model reconciles to vendor/llm total | C6/C10 (sum slices = vendor total = cost_fact); ADR-0033 §2 |
| R18 org 65/780 excluded (new breakdowns) | C6 (drops excluded-org sessions, ADR-0014); C7/C8; unchanged mechanism |
| R19 orchestrator sole cost_fact writer | I3; C6/C10 return structures; aux tables are not cost_fact |
| R20 no new Sonic connection | I5; §Sonic boundary (YES gate); adapters Azure-shaped |
| SC2 computed-xor-blocked (4 daily) | slices inherit SC2; extend `sc2_coverage` to the two llm slices + no cross-grain blend |
| SC4 per-vendor sums to Admin total | C6 (share × real total); R17 reconciliation |
| SC5 never silent even-split | C6/R13; ADR-0032 §4 |
