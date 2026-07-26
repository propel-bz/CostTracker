# Tasks: Daily Cost Granularity + LLM Real-Cost Vendor Split + Per-Model Breakdown

Owner: architect, decomposed from `specs/003-daily-granularity-and-llm-vendor-split/plan.md` · Status:
**COMPLETE — all tickets built and independently qa-engineer-verified PASS as of 2026-07-22 (AV1 also
db-safety-auditor); all three decision gates resolved (DG-LLM-A2 Branch A, DG-LLM-KEYS-SMOKE, DG-AZ-DAYGRAIN).
See the per-ticket Status lines, the ADR-0034 note under AV1, and "Follow-ups / Known Non-Blocking Gaps" below.**
**Post-completion addendum (2026-07-22):** one behavior shipped without a ticket (a narrow provisional-
Langfuse-estimate fallback for a vendor whose Admin API structurally cannot report the still-open day) was
retroactively ticketed as **BC8** (Status PASS, qa-engineer independently verified) and recorded in the new
**ADR-0035**; **BC4 AC3** and **AV1 AC1** carry a `Superseded/Amended — sponsor decision 2026-07-22` note
reconciling their "no Langfuse-estimate substitution" wording with BC8's narrow, categorically-distinct
carve-out. The general no-substitution rule for genuine failures is unchanged and was re-verified.
Traces spec.md (003), the constitution, `specs/001-sonic-cost-dashboard/adr/` 0001/0003/0004/0007/
0008/0009/0010/0011/0014/0020/0021/0022/0023/0030 + the new **ADR-0031/0032/0033**, and
`specs/003-daily-granularity-and-llm-vendor-split/design.md` (ux-designer).

Each ticket is independently implementable by one developer actor in one worktree and independently
checkable by qa-engineer against its acceptance criteria (constitution rule 3: no actor verifies its own
work). Every acceptance criterion cites the spec 003 requirement it proves.

**Scope classification** (per the two developer agents' tool/scope restrictions):
- **backend-developer** — compute / persistence / worker / config / db (no HTML).
- **frontend-developer** — `app/web/*` read-API + dashboard display.
- **qa-engineer** — verification; **db-safety-auditor** for the R20 Sonic-boundary gate.

**Already done in this architect pass (not developer tickets):** ADR-0031, ADR-0032, ADR-0033 written in
`specs/001-sonic-cost-dashboard/adr/`; plan.md written. The 001-spec-amendment (Dependencies item 1: LLM's
live source description) is a product-owner edit to apply when this ships, flagged not silently done here.

**Sequencing signal:** two gates below (**DG-LLM-A2**, **DG-AZ-DAYGRAIN**) are genuine build-blockers, NOT
ratify-the-default gates like 002's four. DG-LLM-A2 in particular can force a spec revision — resolve it
before BC4 starts, not during. (Both, plus DG-LLM-KEYS-SMOKE, are now resolved — see below.)

---

## Decision gates

### DG-LLM-A2 — Can Langfuse's per-session cost be split by vendor? · Type: **HARD build-gate (live probe)** · **RESOLVED — Branch A, live probe 2026-07-22**
- Traces to: R11, R14 (spec); plan F-4, ADR-0032 §6; spec OQ-A2.
- Question: R11's formula needs Langfuse cost queryable at `(sessionId × model)` granularity so a session
  mixing OpenAI + Anthropic models is divided per vendor. The current adapter only groups `traces` by
  `sessionId`; model is observation-level. This is **unverified and unverifiable in this dev environment**
  (no Langfuse credential).
- **Required resolution (before BC4 builds):** a qa/dev live probe against the real Langfuse instance of
  `GET /api/public/metrics` with `{"view":"observations","dimensions":[{"field":"sessionId"},{"field":"model"}],
  "metrics":[{"measure":<cost measure>,"aggregation":"sum"}], ...}` — confirming (a) the v1 observations view
  accepts `sessionId` as a groupable dimension (v2 returns HTTP 400 for it), and (b) the correct cost measure
  name on that view. Record the exact working query + a real sample response.
- **Branch A (probe succeeds):** BC4 builds `LangfuseVendorShareSource` against the confirmed query.
- **Branch B (probe fails):** **STOP. R11 as specified cannot be built.** Escalate to product-owner/sponsor
  for spec revision (ADR-0032 §6). Do **not** silently fall back to splitting a vendor's real total by each
  org's share of *total* Langfuse cost — it charges an Anthropic-only org for OpenAI spend and fails R11's
  own test. Do not build BC4 against an assumed answer.
- **Resolved (live probe, 2026-07-22): Branch A.** A live probe against the real Langfuse instance confirmed
  per-session cost is splittable by vendor: grouping by `sessionId × providedModelName` on the
  `view=observations` metrics query with `sum(totalCost)` works. Correction to the draft query above: the
  groupable model dimension field is **`providedModelName`**, not `model` (the draft's field name was wrong).
  BC4 built successfully against this confirmed query; the exact working query + a real sample response are
  recorded in `langfuse_vendor_share.py`.
- Blocks: BC4 (and transitively BC6's llm wiring, BW1/BW2's per-vendor LLM display). **— now cleared.**

### DG-AZ-DAYGRAIN — How do the three Azure-fed categories produce a genuine per-day figure? · Type: build-gate (product/architect + sponsor, cost-bearing) · **RESOLVED — ratified by sponsor 2026-07-22, Option 5a is the permanent approach**
- Traces to: R1, R2, R4 (spec); plan F-2, C5, RK-D1; spec OQ-B3.
- Question: the Azure POC is month-scoped (`month_bounds` + whole-period `calc_*`). Genuine day grain needs
  either **Option 5a** (per-day single-window scan — one full-subscription scan per day per tick, ~40-50s
  each) or **Option 5b** (modify the POC to emit per-day line items from its daily Monitor bins — more
  efficient, larger/riskier rework). The per-day proration of monthly retail rates is currently unexercised
  at day grain.
- **Default (architect recommendation, plan C5):** Option 5a first (bounded blast radius; keeps the POC's
  verified per-period pricing intact, only narrows the window), with a live single-day verification run
  required before these three categories are trusted at day grain; 5b deferred to soak if per-day scan cost
  proves too high. Because 5a modifies the Azure POC's period parser, it is within the same narrow POC-edit
  permission 002 established (002 Dependencies item 9 + AC5's sponsor ratification) — confirm with sponsor.
- **Resolved (sponsor, 2026-07-22):** Option 5a (per-day single-window scan) ratified as the **permanent**
  approach for `infra_storage`/`infra_shared`/`data_pipeline` day-grain sourcing — not a provisional first
  step to be swapped for 5b later. Basis: this session's live verification — a single-day scan completed in
  ~42s with sane per-day proration confirmed against a real subscription. Critically, a finding from that
  same live probe removes 5b's only rationale: **narrowing the scan window does NOT reduce per-scan cost** —
  each full-subscription scan costs ~40s regardless of window length — so 5b's "more efficient per-day bins"
  rework would buy nothing on scan cost. Three sequential per-day scans per 6-hour tick therefore cost ~2
  minutes total wall-clock, confirmed negligible against the 6-hour cadence. The DG-AZ-DAYGRAIN required
  live single-day verification is on record as done (qa retains its own BC3 AC3 sign-off).
- Blocks: **none remaining** — BC3 is now **fully ratified** (not merely buildable-to-default); build
  proceeds against Option 5a as the permanent approach.

### DG-LLM-KEYS-SMOKE — Live Admin-key round trip, per vendor · Type: prerequisite verification · **RESOLVED — live per-vendor smoke 2026-07-22**
- Traces to: R9, R10 (spec); plan F-3, RK-D3; spec Dependencies item 8.
- Question: neither LLM POC's authenticated live path has ever run against a real Admin key; request/response
  shapes and boundary semantics are unconfirmed (OpenAI's contract was never re-verified against live docs
  at all).
- **Required resolution:** a qa live-key smoke test per vendor (one real single-day `get_cost_results`/
  `get_cost_buckets` call) confirming the shape the adapters parse. Prerequisite for BC1/BC2 sign-off (not
  for building them). Record the real sample response shape.
- **Resolved (live per-vendor smoke, 2026-07-22):** live single-day calls against the real OpenAI and
  Anthropic Admin Cost APIs both succeeded; each response shape matched the adapters' parsers exactly, and
  real dollar figures were recorded. BC1 (Anthropic) and BC2 (OpenAI) signed off against this. Documentation
  gap noted in Follow-ups: unlike `langfuse_vendor_share.py` for DG-LLM-A2, `openai_cost.py` /
  `anthropic_cost.py` carry no durable in-repo record of this probe.

---

## Foundation / config / schema

### BF1 — `worker/config.py`: LLM Admin-key getters + day-grain tunables · Type: config · Scope: backend-developer
- Traces to: R9, R10, R12 (spec); plan C1; ADR-0031 §5/§6, ADR-0032 §5.
- Acceptance criteria:
  1. `get_openai_admin_api_key()` / `get_anthropic_admin_api_key()` raise a new
     `MissingLLMAdminCredentialError(RuntimeError)` when the respective env var is unset — never return an
     empty/placeholder key (R9/R10; mirrors `get_azure_subscription_id`).
  2. `get_daily_recompute_backfill_days()` returns `DEFAULT_DAILY_RECOMPUTE_BACKFILL_DAYS = 2`, env-overridable
     (`DAILY_RECOMPUTE_BACKFILL_DAYS`), rejecting negative/non-int like the existing bounded getters (OQ-B4).
  3. `get_day_grain_job_run_max_age_hours()` returns `1.0` default, env-overridable, rejecting non-positive
     (OQ-B4). Existing `get_recompute_backfill_months()` / `get_job_run_max_age_hours()` are UNCHANGED
     (vendor_saas monthly grain).
  4. All values load via env/`.env` only; no getter logs a raw secret (constitution rule 2).
- Depends on: (none)
- Status: PASS (qa-engineer, all 4 ACs), 2026-07-22. Built and independently verified in the initial pass.

### BF2 — Migration `0012` + `records.py` + `DATABASE_SCHEMA.md`: relax four CHECKs by grain, add grain/vendor/model dimensions · Type: foundation · Scope: backend-developer
- Traces to: R1, R7, R8, R14 (spec); plan C2 + Data Model Changes; ADR-0031 §2, ADR-0033 §4.
- Acceptance criteria:
  1. New `app/db/migrations/0012_daily_grain_and_llm_vendor_model.sql`, applied by `python -m app.db.migrate`
     (auto-picked; not in `HELD_OUT_MIGRATIONS`), re-runnable (second run a no-op), does ALL of:
     (a) `cost_fact`: drop `cost_fact_period_is_month_start`; add grain-by-cost_type CHECK (vendor_saas ⇒
     month-start; the four ⇒ any day); generalize the vendor_slice value CHECK to include `openai`/`anthropic`
     and the slice/cost_type-match CHECK (vendor_saas⇔{fathom,notion,hubspot}; llm⇔{openai,anthropic};
     else NULL). (b) `job_run`: add `grain TEXT NOT NULL DEFAULT 'month' CHECK IN ('day','month')`; replace
     the month-start CHECK with the grain-conditional one. (c) `unattributed_llm`: add
     `vendor TEXT CHECK IN ('openai','anthropic')`; drop its month-start CHECK; replace the `(period)` unique
     index with `(period, vendor)`. (d) `azure_cost_line`: drop its month-start CHECK. (e) create
     `llm_model_cost_line` per plan Data Model Changes.
  2. Existing month-start rows for the four categories remain valid and unmodified after the migration (R7),
     verified by direct query on a DB seeded with pre-cutover rows.
  3. The two `cost_fact` partial unique indexes are UNCHANGED (they already key on `period`); a day row and a
     month-start row for the same (org, cost_type) coexist without collision.
  4. `records.py::CostFactRecord.__post_init__`: month-start assertion replaced with grain-by-cost_type;
     vendor_slice/cost_type match generalized (llm⇔{openai,anthropic}); a mixed-grain or wrong-slice record
     still raises `CostFactValidationError` in Python before the DB. `CATEGORY_SLICES['llm']` →
     `('openai','anthropic')`.
  5. No DDL touches any Sonic prod table (app-owned datastore only; constitution rule 6 / R20).
  6. `DATABASE_SCHEMA.md` (source of truth) updated for all of the above before this ticket is marked done.
- Depends on: (none)
- Status: PASS (qa-engineer, all 6 ACs), 2026-07-22. Built and independently verified in the initial pass.

---

## Compute / persistence (backend)

### BC1 — `app/compute/anthropic_cost.py`: Anthropic real-total + per-model day adapter · Type: compute · Scope: backend-developer · carries DG-LLM-KEYS-SMOKE
- Traces to: R10, R12, R15, R17, R20 (spec); plan C3; ADR-0032 §5.
- Acceptance criteria:
  1. `AnthropicCostSource(admin_api_key)` raises `sonic_source_adapters.MissingCredentialError` at
     construction when the key is absent (R12).
  2. `.day_report(day)` calls `AnthropicCostReportClient.get_cost_results` with a single-day `[day, day+1)`
     window **(NOT `build_live_report`, per plan F-1)** and reuses `aggregate_total`/`aggregate_by_model`
     unchanged; asserts exactly one day-bucket returned, else raises `VendorReportError` (never trusts a
     0/2-bucket day).
  3. Returns a `VendorDayReport(vendor='anthropic', day, total_usd, by_model=[(model, amount,
     method='admin_api_model')])`; `sum(by_model amounts) == total_usd` within rounding (R15/R17).
  4. `AnthropicDayReportProvider` memoizes one Admin API call per (vendor, day) per run (cached success OR
     failure), bounded by a `threading.Thread(daemon=True)` timeout guard (RK-D4; do NOT use
     `concurrent.futures.ThreadPoolExecutor` — see 002 AC5's atexit-hang finding).
  5. Import audit (R20): no import of/reference to the Sonic connection helper (`worker.db.sonic`/
     `open_sonic_connection`/`SONIC_DATABASE`/`psycopg2`); reusing `MissingCredentialError` does not
     transitively load it.
- Depends on: BF1. Sign-off requires DG-LLM-KEYS-SMOKE (Anthropic) resolved.
- Status: PASS (qa-engineer, all 5 ACs), 2026-07-22. Built and independently verified in the initial pass;
  DG-LLM-KEYS-SMOKE (Anthropic) resolved by a live single-day Admin Cost API call whose response shape
  matched the parser exactly.

### BC2 — `app/compute/openai_cost.py`: OpenAI real-total + best-effort per-model day adapter · Type: compute · Scope: backend-developer · carries DG-LLM-KEYS-SMOKE
- Traces to: R9, R12, R16, R17, R20 (spec); plan C4; ADR-0032 §5.
- Acceptance criteria:
  1–2, 4–5 mirror BC1 for OpenAI: `OpenAICostSource`, `get_cost_buckets` single-day window (not
     `build_live_report`), `parse_cost_buckets`, memoize + timeout guard, import audit (R20).
  3. `by_model` entries use `method='admin_api_lineitem_besteffort'` with the **verbatim** line-item text as
     the model label (R16 — never normalized/merged); `sum == total_usd` within rounding (R17). Copy/marker
     for the confidence distinction is BW3's job, not this module's.
- Depends on: BF1. Sign-off requires DG-LLM-KEYS-SMOKE (OpenAI) resolved.
- Status: PASS (qa-engineer, all 5 ACs), 2026-07-22. Built and independently verified in the initial pass;
  DG-LLM-KEYS-SMOKE (OpenAI) resolved by a live single-day Admin Cost API call whose response shape matched
  the parser exactly.

### BC3 — `app/compute/azure_infra_cost.py`: day-grain bucket totals · Type: compute · Scope: backend-developer · **carries DG-AZ-DAYGRAIN**
- Traces to: R1, R2, R4 (spec); plan C5, F-2, RK-D1; spec OQ-B3.
- Acceptance criteria:
  1. `AzureBucketReportProvider` (or a day-grain sibling) yields a per-**day** `BucketBillState` for each of
     `infra_storage`/`infra_shared`/`data_pipeline`, memoized per (day, bucket) per run, via the
     DG-AZ-DAYGRAIN default (Option 5a: single-day-window scan) — the four-state honesty (computed/
     approximate/assumed/unavailable) and `pool_degraded` numerator extension (ADR-0030) preserved unchanged
     at day grain (R4/ADR-0030).
  2. `azure_cost_line` rows written for a day carry that day as `period` (BF2's relaxed CHECK), idempotent
     re-run per day.
  3. A live single-day verification run confirms the per-day proration of monthly retail rates yields a
     sane, honest per-day figure (DG-AZ-DAYGRAIN's required check) — recorded, not assumed.
  4. Import audit (R20) unchanged from the existing module: no Sonic connection.
- Depends on: BF2. Ratification requires DG-AZ-DAYGRAIN.
- Status: PASS (qa-engineer, all 4 ACs), 2026-07-22. Built and independently verified in the initial pass;
  AC3's required live single-day verification is on record (DG-AZ-DAYGRAIN ratified — Option 5a permanent).

### BC4 — `app/compute/langfuse_vendor_share.py` (NEW) + `app/compute/llm_cost.py` (REWRITE): real-total × per-vendor proxy split · Type: compute · Scope: backend-developer · **was BLOCKED on DG-LLM-A2 — now cleared**
- Traces to: R9–R14, R17, R18, R19 (spec); plan C6; ADR-0032, ADR-0033 §1/§3.
- Acceptance criteria:
  1. `LangfuseVendorShareSource` returns per-(sessionId, vendor) Langfuse cost for a day via the DG-LLM-A2-
     confirmed query, mapping model→vendor (`claude-*`→anthropic, OpenAI text→openai; unknown→explicit
     "unmapped" accumulator, never silently assigned). **Not built until DG-LLM-A2 Branch A.**
  2. For each vendor V and day: org `llm[V]` = (V's real Admin total from BC1/BC2) × (org's Langfuse V-share)
     (R11, formula per OQ-A1); emits `CostFactRecord(cost_type='llm', vendor_slice=V, ...)` — two slices per
     org per day (ADR-0033 §1).
  3. V's Admin API blocked → V's slice Blocked for that day, other vendor's slice unaffected, no Langfuse-
     estimate substitution (R12). Langfuse absent → EVERY vendor's slice Blocked, never an even-split (R13/SC5).
     **Superseded/Amended — sponsor decision 2026-07-22:** the general rule above stands unchanged and was
     re-verified — a GENUINE vendor failure (missing credential, real API/HTTP/network error, outage, rate
     limit, reconciliation failure) still Blocks with NO Langfuse-estimate substitution, no exceptions. The
     ONE narrow carve-out is the structurally-permanent "the current UTC day has not closed yet" case
     (Anthropic's Admin Cost API always HTTP 400s for a not-yet-finalized day — a known, reasoned-about
     vendor limitation, categorically different from an unpredictable fault, not a failure). That case is now
     its own separately-ticketed, separately-verified behavior: see **BC8** (triggered ONLY by
     `anthropic_cost.VendorDataNotYetAvailableError`, tagged `method='langfuse_estimate_provisional'`) and
     **ADR-0035**. R13 precedence is unaffected — Langfuse absent still Blocks the fallback-eligible vendor.
  4. Sessions resolving to no org → per-(day, vendor) `unattributed_llm` row (R14); sessions resolving to
     org 65/780 dropped from both numerator and proxy denominator (R18, ADR-0014).
  5. Per-(vendor, model) breakdown emitted into a sink for BC5; `sum(model) == V slice total == V Admin
     total` within rounding (R17/SC4).
  6. Uses the EXISTING `SonicDB.get_session_org_map` resolver only — no new Sonic query/connection (R20).
- Depends on: BF1, BF2, BC1, BC2. Was **BLOCKED on DG-LLM-A2 Branch A** — cleared 2026-07-22.
- Status: PASS (qa-engineer, all 6 ACs), 2026-07-22. Unblocked by DG-LLM-A2 Branch A (live probe confirmed
  `sessionId × providedModelName` on `view=observations` with `sum(totalCost)`; the draft query's `model`
  field name was wrong — `providedModelName` is correct). Built (`LangfuseVendorShareSource` +
  `llm_cost.py` rewrite) and independently verified. See also AV1: the zero-Langfuse-denominator defect found
  during cross-cutting verification was fixed in `llm_cost.py` and independently re-verified PASS.

### BC5 — `app/persistence/llm_model_cost_line.py` (NEW): idempotent per-(period,vendor,model) writer · Type: persistence · Scope: backend-developer
- Traces to: R15, R16, R17, R19 (spec); plan Data Model Changes; ADR-0033 §2.
- Acceptance criteria:
  1. `replace_period_vendor_lines(conn, run_id, period, vendor, lines)` deletes that (period, vendor)'s rows
     then inserts, within the caller's transaction (no commit) — idempotent re-run (R3), no row growth.
  2. Never writes `cost_fact` (R19/ADR-0011) — `INSERT INTO cost_fact` still resolves to exactly one module.
  3. Stores `method` distinguishing Anthropic (`admin_api_model`) from OpenAI (`admin_api_lineitem_besteffort`)
     so BW3 can render R16's confidence distinction.
- Depends on: BF2.
- Status: PASS (qa-engineer, all 3 ACs), 2026-07-22. Built and independently verified in the initial pass.

### BC6 — `app/compute/orchestrator.py`: category subset per grain + cross-grain HubSpot denominator + wiring · Type: compute · Scope: backend-developer
- Traces to: R1, R2, R11, R17, R19 (spec); plan C10; ADR-0031, ADR-0032, ADR-0033.
- Acceptance criteria:
  1. `build_default_cells`/`run_orchestrator` accept a `categories` subset; a day-run builds only
     {llm, infra_storage, infra_shared, data_pipeline}, a month-run only {vendor_saas}; `_assert_full_coverage`
     validates over the subset (R2). Proven by a day-run producing zero vendor_saas records and vice versa.
  2. The `llm` cell is wired to BC1/BC2 providers × BC4 `LangfuseVendorShareSource` (two slices/org); the
     three infra cells wired to BC3's day-grain Azure provider on the day path (R9–R13).
  3. **Cross-grain HubSpot denominator:** the monthly vendor_saas run sums each org's four daily categories
     to build HubSpot's spend-share denominator (`compute_allocated_so_far_excl_vendor_for_month`); any org
     with a missing or Blocked day in the enumerated window is treated as unmeasurable for that month's
     HubSpot share (day-grain restatement of the existing None-rule) — proven by a fixture with one blocked
     day. **Superseded — sponsor decision 2026-07-22:** the original literal "over the whole calendar month"
     reading is replaced by **month-to-date** — for a still-in-progress month that function's enumeration is
     bounded to days **through today only**, not the full calendar month. (After qa-engineer's AV1 review
     flagged the whole-month reading as a usability regression: every org read as unmeasurable for HubSpot
     for most of every month, since a still-in-progress month can never have its future days computed yet.)
  4. Per-(vendor, model) breakdown persisted via BC5 inside the run transaction, isolated exactly like
     `_persist_azure_detail`/`_persist_llm_unattributed_and_note` (caught, rolled back, recorded in
     `cell_errors`, never flips correct cost_fact records) (R17/R19).
  5. ADR-0022 invariant still asserted per run: `job_run.period` == every produced record's period, per grain.
- Depends on: BC3, BC4, BC5.
- Status: PASS (qa-engineer, all 5 ACs), 2026-07-22. Built (category subset per grain, orchestrator wiring,
  cross-grain HubSpot denominator) and independently verified. AC3 was subsequently amended per an explicit
  sponsor decision (month-to-date HubSpot cross-grain denominator superseding the whole-calendar-month
  reading); that follow-up fix was applied in `app/compute/orchestrator.py` and independently
  qa-engineer-verified PASS (closed-month unchanged, in-progress-month future days relaxed, elapsed day
  still enforced — all independently reproduced).

### BC7 — `worker/scheduler.py` + `app/persistence/job_run.py`: dual-cadence sweep, grain threading, per-grain reaper · Type: worker · Scope: backend-developer
- Traces to: R2, R4 (spec); plan C9; ADR-0031 §2/§3/§4/§5/§6; Dependencies item 9.
- Acceptance criteria:
  1. `sweep_days(today, backfill_days)` returns `[D-DAILY_BACKFILL_DAYS .. D]` (day analogue of
     `sweep_periods`); `run_daily_sweep(...)` runs each as a `grain='day'` single-period `job_run`.
     `sweep_periods`/`run_sweep` retained UNCHANGED for the monthly vendor_saas sweep (grain='month').
  2. `_run_scheduled` acquires `RECOMPUTE_ADVISORY_LOCK_KEY` ONCE, runs `run_daily_sweep` then
     `run_monthly_sweep` under that single hold, releases once via
     `release_recompute_lock_swallowing_errors` (ADR-0031 §3) — proven a mid-tick `POST /api/refresh` returns
     `skipped_concurrent` against either sweep.
  3. `start_job_run`/`run_job` thread `grain`; every day-run's `job_run.grain='day'` and its records/period
     are days; every vendor_saas run's `grain='month'` and month-start (R2, ADR-0022 per grain).
  4. The reaper (`reap_stale_running_runs` + the web-side `_reap_stale_running_job_runs`) uses
     `get_day_grain_job_run_max_age_hours()` for `grain='day'` rows and `get_job_run_max_age_hours()` for
     `grain='month'` rows (ADR-0031 §5) — proven a hung day-run is reaped at 1h, a hung monthly run at 5h.
  5. `dispatch_refresh` accepts `grain` and bounds a day period against `sweep_days` (day analogue of
     `validate_period_within_window`), returning an explicit 400-mappable error outside the window.
- Depends on: BF1, BF2, BC6.
- Status: PASS (qa-engineer, all 5 ACs), 2026-07-22. Built (dual-cadence scheduler, grain threading,
  per-grain reaper) and independently verified. BC7 itself flagged one incomplete sub-piece: the web-side
  reaper `app/web/costs_api.py::_reap_stale_running_job_runs` needed the same per-grain fix as the
  persistence-layer reaper (AC4) — that gap was closed out by BW3, not a separate ticket.

### BC8 — `app/compute/llm_cost.py` (+ web markers): provisional Langfuse-estimate fallback for a vendor whose Admin API structurally cannot report the still-open day · Type: compute + web · Scope: backend-developer (compute) + frontend-developer (web marker) · **added post-BC4, retroactively ticketed 2026-07-22**
- Traces to: R12, R13, R14 (spec 003); **ADR-0035** (this behavior's own decision record) as a narrow,
  deliberate exception to **ADR-0032 §1/§4** and the pattern **ADR-0033** retired for the general case;
  ADR-0031 (daily grain), ADR-0007 (unattributed is Blockable), ADR-0014 (excluded orgs).
- Context / provenance: this behavior was built and independently qa-engineer-verified (functionally PASS on
  every technical check) but shipped **without a ticket or acceptance criteria** — a process gap surfaced by
  qa-engineer, not a functional defect. This ticket documents, after the fact, what was actually built and
  verified; it does **not** re-decide whether the behavior is correct. Anthropic's Admin Cost Report API
  (`bucket_width=1d`) structurally cannot report on the current, still-open UTC day — it always HTTP 400s
  until that day closes (confirmed live 2026-07-22). That is a permanent-for-that-day, known/reasoned-about
  vendor limitation, categorically different from a transient/unknown failure. Authoritative description:
  `app/compute/llm_cost.py`'s module docstring ("DAY HASN'T CLOSED YET" section) and
  `app/compute/anthropic_cost.py::VendorDataNotYetAvailableError`'s own docstring.
- Acceptance criteria (each mirrors what qa-engineer independently verified — none re-opened here):
  1. **Only `VendorDataNotYetAvailableError` triggers the provisional path.** The narrow signal
     (`anthropic_cost.VendorDataNotYetAvailableError`, a subclass of that module's `VendorReportError`) is
     caught BEFORE the generic `_EXPECTED_VENDOR_ERRORS` tuple; every OTHER failure (missing credential, real
     API/HTTP/network error, outage, rate limit, reconciliation failure) still raises the plain
     `VendorReportError` and Blocks exactly as BC4 AC3 / R12 specify — no estimate substitution.
     Independently qa-reproduced from scratch, side-by-side on the same day, proving both cases.
  2. **Provisional estimate = Langfuse's own summed per-org `totalCost` for that vendor's sessions that day**,
     taken DIRECTLY — no real-total × share formula, because there is no real total yet. Tagged
     `method='langfuse_estimate_provisional'` / `proxy_metric='langfuse_totalcost_estimate'` (never
     `admin_total_times_langfuse_share`) on the `cost_fact` row; `proxy_share` left NULL.
  3. **R13 precedence holds:** if Langfuse itself is absent/unreachable, the fallback-eligible vendor is
     Blocked too (there is no proxy signal at all without Langfuse) — R13 takes precedence over this
     fallback. Independently verified.
  4. **Self-correcting:** once "today" becomes a closed day, the next day's recompute re-runs the same
     (vendor, day) with the real Admin-API total and the existing idempotent `cost_fact`/`unattributed_llm`
     upsert overwrites the provisional row IN PLACE (same upsert key every day-to-date recompute already
     relies on — no new mechanism). Independently verified.
  5. **Per-model breakdown deliberately skipped:** no `llm_model_cost_line` rows for a provisional
     vendor/day (empty list, exactly like any day the vendor's Admin call failed) — `/llm-models` renders an
     honest "no data" state, never a fabricated $0.00 per-model split. (`LLMModelCostLine.VALID_METHODS`
     admits only real-Admin-API-sourced methods; inventing a lower-confidence one there would need its own
     migration and is out of scope.)
  6. **`unattributed_llm` for that vendor/day is a real, non-fabricated figure** (Langfuse's own summed
     no-org-session cost). **Disclosed pre-existing gap (out of scope here):** `unattributed_llm` has no
     `method` column, so there is NO queryable per-row marker distinguishing this row as provisional — the
     provisional nature is recorded only in `job_run.stats` (`data_quality_note`, the existing RK6-style
     mechanism), not on the row itself. Closing the per-row-marker gap requires a migration — flagged in
     Follow-ups, not silently decided either way here.
  7. **Web marker:** the read/render layer surfaces this with a distinct "⧗ provisional estimate" marker
     (`app/web/totals_render.py`, `app/web/org_render.py`, `app/web/costs_api.py`), keyed STRICTLY on
     `method='langfuse_estimate_provisional'`, visually and textually distinct from OpenAI's existing
     best-effort "≈" per-model marker (`app/web/llm_model_render.py`). The two caveats are never conflated.
- Depends on: BC4, BC6 (compute path); BW1, BW2 (web markers).
- Status: PASS (qa-engineer, independently verified, 2026-07-22). Evidence cited by qa-engineer: a
  from-scratch reproduction proving `VendorDataNotYetAvailableError` → provisional vs a genuine
  `VendorReportError` → Blocked side-by-side on the same day (AC1); R13 precedence reproduced (AC3, and R13
  independently verified overall); self-correcting recompute-in-place reproduced (AC4); full suite
  **1063 passed / 0 failed**, independently re-run by qa-engineer. AC6's `unattributed_llm` method-column gap
  is a documentation/schema follow-up (see Follow-ups), not a blocker on this ticket.

---

## Web (frontend)

### BW1 — `app/web/costs_api.py`: mixed-grain read contract · Type: web · Scope: frontend-developer
- Traces to: R5, R6, R14, R18 (spec); plan C7; design.md §2/§5 (OQ-A5); ADR-0020 (extended).
- Acceptance criteria:
  1. `parse_period_param` accepts `YYYY-MM-DD` day values for the four daily categories (no month-snap);
     a day series drives the four, a month series drives vendor_saas; `fmt_period` renders the correct grain
     per category (R5/R6).
  2. `_delta_cell` computes **day-over-day** for the four; vendor_saas gets its own **month-over-month**
     delta, never a fabricated day delta (R5's explicit test).
  3. vendor_saas is returned as an **array of per-month facts** for every calendar month the `[from,to]`
     span touches, each independently Computed/Blocked/Not-yet-run — never a single value, never day-split/
     interpolated (design.md §5; R5's "still month-grain, not silently interpolated" test).
  4. `llm` is returned as a two-slice composite (openai/anthropic) via a generalized `_vendor_composite_cell`
     (R12/R14; ADR-0033 §1); `unattributed` is per-(period, vendor) (R14).
  5. Validation (ADR-0020 §3) preserved: inverted/unparseable/out-of-history → explicit 400, never empty 200.
     Default range = trailing 30 days (design.md §3 / OQ-B5).
  6. `app/web/*` imports nothing from `app.persistence` (existing web-layer constraint), raw SQL only.
- Depends on: BF2. (Response shape for per-vendor LLM depends on BC4's shape landing; can build the
  vendor_saas/day-grain half against BF2 first.)
- Status: PASS (qa-engineer, all 6 ACs), 2026-07-22. Built and independently verified in the initial pass.

### BW2 — `org_render.py` grain-honest KPIs + totals/trend + LLM composite cell + per-vendor unattributed · Type: web · Scope: frontend-developer
- Traces to: R4, R5, R12, R13, R14 (spec); plan C8; design.md §2 (KPI grain-mixing), §R12/R14.
- Acceptance criteria:
  1. `compute_kpis` no longer sums across grains: primary "Total spend today (4 daily categories)" +
     separate, distinctly-labeled "Vendor/SaaS this month" — **never summed together** (design.md §2;
     ux-designer's highest-value finding). vendor_saas excluded from the cross-category "largest share" and
     "delta" KPIs; its month-over-month change surfaced independently. Proven by a fixture mixing a day-figure
     and a month-figure — no blended total appears anywhere.
  2. Totals matrix: day columns for the four with day-over-day delta; vendor_saas in its own labeled per-month
     slot with a grain legend; no per-day stacked vendor_saas segment (design.md §2).
  3. LLM cell renders as a two-slice composite (openai/anthropic) reusing the `_vendor_composite_cell` chip
     pattern; one vendor blocked → chip + partial sum; Langfuse down → whole LLM cell Blocked with proxy-
     outage copy distinguishing R13 from R12 (design.md §R12).
  4. Unattributed view shows two independent per-vendor figures, each independently Computed/Blocked (R14;
     design.md §R14).
  5. Day-to-date / month-to-date dual labeling co-exists correctly on one row (R4; design.md §R4).
- Depends on: BW1.
- Status: PASS (qa-engineer, all 5 ACs), 2026-07-22. Built (grain-honest render layer) and independently
  verified.

### BW3 — New dashboard-wide per-model view + two-cadence job-status widget · Type: web · Scope: frontend-developer
- Traces to: R15, R16, R17, R2 (job-status consequence) (spec); plan C8; design.md §4, §5; ADR-0031 §4.
- Acceptance criteria:
  1. A new dashboard-wide (NOT per-org) per-model view reads `llm_model_cost_line`, grouped by vendor, per
     the day-range picker; per-model sums reconcile visibly to each vendor's real total and to the overall
     llm total (R15/R17; OQ-A4 vendor-wide-only, design.md §4).
  2. OpenAI's per-model rows carry a distinct best-effort marker (own glyph + textual copy stating the split
     is derived from line-item text and is not vendor-verified, while the TOTAL is real/reconciled) — never
     visually identical to Anthropic's clean rows; copy satisfies R16's literal "does not claim the same
     confidence" test.
  3. Job-status widget shows two lines — "Daily categories: last run …" (newest `grain='day'` run) and
     "Vendor/SaaS (monthly): last run …" (newest `grain='month'` run) — never a single newest-wins status
     that hides the monthly sweep's health (design.md §5; ADR-0031 §4). Both read from
     `fetch_job_status_response`'s grain-aware payload.
- Depends on: BC5, BC7, BW1.
- Status: PASS (qa-engineer, all 3 ACs), 2026-07-22. Built (dashboard-wide per-model view, two-cadence
  job-status widget) and independently verified. Also closed out BC7's flagged web-side reaper gap —
  `app/web/costs_api.py::_reap_stale_running_job_runs` given the same per-grain fix as the persistence-layer
  reaper.

---

## Verification

### AV1 — Cross-cutting R12/R13/R18/R19/R20 + SC2/SC4/SC5 + db-safety gate + OQ-A2 evidence · Type: verification · Scope: qa-engineer (+ db-safety-auditor for R20)
- Traces to: R12, R13, R18, R19, R20; SC2, SC4, SC5 (spec).
- Acceptance criteria:
  1. R12: OpenAI key unset + Anthropic present → OpenAI llm slice Blocked, Anthropic slice computes; neither
     falls back to a Langfuse estimate (independent verification, not the implementer's).
     **Superseded/Amended — sponsor decision 2026-07-22:** unchanged and re-verified for the case this AC
     actually exercises — a GENUINE failure (here, an unset credential; and by extension any real
     API/network error) still Blocks with NO Langfuse-estimate fallback, no exceptions. The narrow
     "the current UTC day has not closed yet" exception (BC8, ADR-0035; triggered ONLY by
     `anthropic_cost.VendorDataNotYetAvailableError`) is categorically distinct from the missing-credential /
     real-error path this AC1 tests and does NOT weaken it — a known vendor limitation, not a fault. It was
     independently qa-reproduced side-by-side, proving the genuine-failure→Blocked and the
     not-yet-available→provisional cases on the same day.
  2. R13: Langfuse unset + a real vendor total present → every org's llm cell Blocked for that day, never an
     even-split (SC5).
  3. R19: `db-safety-auditor` + qa confirm `INSERT INTO cost_fact` resolves to exactly one module on the new
     LLM/daily paths; the two vendor adapters and BC5 never write cost_fact.
  4. **R20 (db-safety-auditor gate — REQUIRED, plan §Sonic boundary):** confirm `openai_cost.py`,
     `anthropic_cost.py`, `langfuse_vendor_share.py`, and the rewritten `llm_cost.py` import/reference no
     Sonic connection helper beyond the EXISTING `SonicDB.get_session_org_map` resolver, open no new Sonic
     connection, and add no new Sonic query. Verdict recorded (SAFE / findings), not self-asserted.
  5. SC2: for a day in the recompute window, 100% of in-scope org × {llm(×openai,anthropic), infra_storage,
     infra_shared, data_pipeline} combinations are computed-xor-blocked (extend `sc2_coverage` to the two llm
     slices), zero fabricated $0.00, **and zero cross-grain blend** (no view sums a day figure with a month
     figure — the ux KPI finding, plan RK-D6).
  6. SC4: per vendor, sum of in-scope orgs' llm[vendor] == that vendor's real Admin total for the day within
     rounding; per-model sums reconcile to the vendor total (R17).
  7. R18: neither org 65/780 receives any per-vendor or per-model llm figure, and both are absent from every
     proxy denominator.
  8. Evidence that DG-LLM-A2 and DG-LLM-KEYS-SMOKE were resolved with real probes (query + sample response
     recorded) before BC4/BC1/BC2 were signed off (RK-D2/RK-D3).
- Depends on: BC6, BC7, BW2, BW3.
- Status: PASS (qa-engineer + db-safety-auditor, all 8 ACs), 2026-07-22 — after one fix. **Round 1 BLOCK:**
  qa-engineer live-reproduced a real defect in `llm_cost.py`'s zero-Langfuse-denominator handling — a vendor
  with a nonzero real Admin total but a zero Langfuse proxy denominator fabricated "Computed $0.00" (confirmed
  on 40% of sampled real days for OpenAI). **Round 2 PASS:** the fix renders that per-vendor case Blocked
  with an honest reason instead of fabricating $0.00 (genuine zero-zero case unaffected), independently
  re-verified PASS. db-safety-auditor's R20 (AC4) code-level audit independently returned SAFE (source audit
  + reproduced tests). All 8 of AV1's own ACs confirmed. AV1's accumulated judgment-call review across
  BC4/BC6/BC7/BW1/BW2/BW3 mostly agreed with the implementers' choices, dissenting only on the two items
  already actioned (the zero-denominator fix and the HubSpot month-to-date change).
  **Out-of-scope infrastructure finding (tracked separately, not resolved here):** db-safety-auditor surfaced
  a live Sonic **production** credential now present in `.env`. This requires its own ADR and is tracked in
  the new **ADR-0034** (`specs/001-sonic-cost-dashboard/adr/0034-sonic-database-url-moved-from-dev-host-to-production-host.md`),
  status `proposed`, pending a live verification currently blocked by the platform permission system.
  Recorded here as a note only.
  **AC1 amendment note (2026-07-22):** AC1's "neither falls back to a Langfuse estimate" wording was later
  qualified for the narrow BC8 / ADR-0035 carve-out (see the Superseded/Amended note on AC1 above). AV1's
  own genuine-failure verification is unchanged; BC8's not-yet-available case was itself independently
  verified as a distinct behavior.

---

## Follow-ups / Known Non-Blocking Gaps

Non-blocking items surfaced by qa-engineer / architect during the 2026-07-22 build + verification pass. None
block this spec's completion; each is a candidate future ticket, recorded here rather than scattered into
individual ticket acceptance criteria.

- **Month-grain period labels for the now-daily categories:** `app/web/gaps_render.py` still labels periods
  at month grain for the four now-daily categories — a precision-loss gap, **not** a fabrication. Flagged as a
  future ticket; not done here.
- **No durable in-repo record of the DG-LLM-KEYS-SMOKE probe:** `openai_cost.py` / `anthropic_cost.py` carry
  no in-repo record of their live Admin-key probe the way `langfuse_vendor_share.py` does for DG-LLM-A2 — a
  documentation gap, not a functional one.
- **`unattributed_llm` has no `method` column (BC8 AC6 / ADR-0035):** for a provisional (BC8) vendor/day, the
  `unattributed_llm` figure is real and non-fabricated, but there is no queryable per-row marker flagging it
  as provisional — its provisional nature is recorded only in `job_run.stats` (`data_quality_note`). Closing
  this needs a forward-only migration adding a `method` (or equivalent) column to `unattributed_llm`;
  disclosed and deliberately out of BC8's scope. Candidate future ticket.
- **R18 org-exclusion scope:** R18's org-exclusion (65/780) guarantee holds only at the per-org attribution
  layer, not at the vendor-wide total / per-model-breakdown layer — an inherent Admin-API limitation per
  ADR-0032 F-1. Recommend stating this in user-facing copy wherever vendor-wide totals or per-model
  breakdowns are shown, not only in the ADR.
- **Latent `today`-before-month-start hardening gap:** `compute_allocated_so_far_excl_vendor_for_month`'s new
  `today` parameter returns a vacuous `Decimal("0")` (not `None`) if ever called with `today` before the
  target month begins. Confirmed unreachable through any current production call path; flagged as a latent
  hardening gap for a future ticket.
- **ADR-0034 (out-of-scope, tracked separately):** the live Sonic production credential in `.env` found by
  db-safety-auditor during AV1 is tracked in ADR-0034 (status `proposed`, pending a live verification blocked
  by the platform permission system). Recorded for traceability only; not resolved in this pass.

---

## Dependency order (topological)

```
BF1 ─┬─> BC1 ─┐
     ├─> BC2 ─┼─> BC4* ─┐
BF2 ─┼─> BC3(DG-AZ) ────┼─> BC6 ─┬─> BC7 ─┐
     ├─> BC5 ───────────┘        │        ├─> BW3 ─> AV1
     └─> BW1 ─> BW2 ─────────────┘────────┘
```
`*` BC4 was **BLOCKED on DG-LLM-A2** (could have forced spec revision — Branch B) — now **cleared** via
Branch A (live probe 2026-07-22); BC4 built and verified. BC3 ratification (DG-AZ-DAYGRAIN) and BC1/BC2
sign-off (DG-LLM-KEYS-SMOKE) are both resolved.

**BC8** (retroactively ticketed 2026-07-22) is not in the diagram above because it was built post-BC4; it
depends on BC4 + BC6 (compute path) and BW1 + BW2 (web markers), and was independently verified PASS after
AV1. It is a narrow, self-contained addition on top of the completed graph, not a new build-gate.

Backend: BF1, BF2, BC1–BC8. Frontend: BW1, BW2, BW3. Verification: AV1 (qa + db-safety-auditor).
Two hard gates (DG-LLM-A2, DG-AZ-DAYGRAIN) must be resolved before their carrying tickets are trusted —
DG-LLM-A2 before BC4 is even built, since a failed probe changes the spec, not just the ticket. (All three
gates are now resolved — see the Decision gates section above.)
