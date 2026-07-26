# Tasks: Azure Live Cost Source — Automated Pipeline Integration

Owner: architect, decomposed from `specs/002-azure-live-cost-source/plan.md` · Status: DRAFT —
traces spec.md (002), the constitution, and 001's ADR-0004/0009/0011/0012/0026 + the new ADR-0030.

Each ticket is independently implementable by one `developer` actor in one worktree and
independently checkable by `qa-engineer` against its acceptance criteria (constitution rule 3: no
actor verifies its own work). Every acceptance criterion cites the spec 002 requirement it proves.

**Scope classification** (per the two developer agents' actual tool/scope restrictions):
- **backend-developer** — compute / persistence / worker / config / db (no HTML).
- **frontend-developer** — `app/web/*` read-API + dashboard display (gaps view rendering).
Most of this feature is backend; exactly one ticket (AW1) is frontend.

**Already done in this architect pass (not developer tickets):** ADR-0030 written in
`specs/001-sonic-cost-dashboard/adr/`; the five sponsor-approved non-goal edits applied to 001's
`spec.md` (Problem, Non-Goals, Out of Scope, SC3) and `plan.md` (Explicit Non-Approach).

---

## Decision gates

**All four gates below were ratified by the sponsor on 2026-07-20**, each confirming the
architect's implemented default as-is (no corrections). Recorded here so a developer/qa pair
picking up the carrying ticket treats the default as settled, not as something still open for
their own judgment.

### DG-AZ-MAP — R2 line→bucket mapping, incl. the two types R2's table omits · Type: decision-gate · **RATIFIED (sponsor, 2026-07-20)**
- Traces to: R2; plan.md C1 (mapping table, finding F-A), D4.
- Question: (1) R2's table does not mention **Static Web Apps** (`Microsoft.Web/staticSites`) or
  **Log Analytics** (`Microsoft.OperationalInsights/workspaces`), yet `build_live_report` prices
  both as real lines. Default: route both to `infra_shared`. Confirm or reassign. (2) Confirm the
  rest of R2's proposed mapping line-by-line (it is the product-owner's judgment call, flagged in
  the spec). (3) Confirm D4's reconciliation of the "zero resources for a bucket" edge: single
  empty bucket ⇒ Computed-$0 (ADR-0012 genuine-zero); whole report empty ⇒ Blocked anomaly.
- Default (implemented in AC1): as above. A dropped priced line is impossible — any unmapped
  priced type raises `UnmappedAzureLineError` (fail-loud), never a silent drop.
- Blocks ratification of: AC1 acceptance. Does NOT block building AC1 to the default.

### DG-AZ-AIRBYTE — Airbyte (and other automation AKS clusters) → `data_pipeline` override · Type: decision-gate · **RATIFIED (sponsor, 2026-07-20)**
- Traces to: R2 (Airbyte note); plan.md finding F-B.
- Question: Airbyte runs as AKS (cluster `airbyte-cluster-2` / RG `airbyte` / node RG
  `MC_airbyte_airbyte-cluster-2_eastus`), which by resource *type* lands in `infra_shared`. Default:
  a resource-group-name override routes RG `airbyte` and `MC_airbyte*` to `data_pipeline`. Confirm.
  Also: **n8n** (`n8n-cluster-standard-example`, another automation AKS cluster) is left in
  `infra_shared` by default — confirm whether it (or any other automation cluster) joins the
  `data_pipeline` override.
- Verification caveat: the RG inventory was read from the POC's discovery code + its live-mirroring
  mock, **not** a live ARM call (no `AZURE_*` creds in the dev environment). Confirm against the
  live subscription at sign-off.
- Default (implemented in AC1): Airbyte RGs → `data_pipeline`; n8n → `infra_shared`.

### DG-AZ-R3 — Where (if anywhere) excluded Azure OpenAI / Agents-API spend is captured · Type: decision-gate · **RATIFIED (sponsor, 2026-07-20) — sponsor confirmed full exclusion, largest scope risk in this feature**
- Traces to: R3; plan.md RK-AZ-6.
- Question: R3 excludes Azure OpenAI / AI-Foundry-Agents lines from all three buckets (to avoid
  duplicating the Langfuse-sourced `llm` category). If that spend is **not** already captured by
  Langfuse, it is invisible everywhere on the dashboard, not merely degraded. Default: excluded
  from buckets, but the excluded lines are **persisted** (bucket=NULL) in `azure_cost_line` so the
  spend is auditable. Product fork to resolve: leave invisible / new bucket / merge into `llm`.
- Default (implemented in AC1/AC2): exclude from buckets, persist for audit.

### DG-AZ-OVERRIDE — Whether a deliberate operator manual-override precedence exists for the 3 buckets · Type: decision-gate · **RATIFIED (sponsor, 2026-07-20) — no override this sprint**
- Traces to: R7, SC2; plan.md D1; spec Open Questions ("manual entry retired or kept as override").
- Question: plan D1 fully replaces the *automatic* manual-total path for the three buckets with
  Azure (a manual total is no longer consulted automatically, because an automatic fallback would
  silently mask an Azure outage and fail R7's test). Whether a *deliberate, explicitly-flagged*
  operator override (a manual entry set to win over Azure) is added is a product call; the default
  is **no override this sprint** (manual mechanism retained-but-unwired for these three, not
  deleted). Confirm, or scope an override as future work.
- Default (implemented in AC3/AC4): no override; Azure is the sole automatic source; manual table/
  CLI retained for `vendor_saas` and re-enablable.

---

## Foundation / config / schema

### AF1 — `worker/config.py`: Azure/Databricks getters + typed missing-credential error · Type: config · Scope: backend-developer
- Traces to: R7, R8, R12 (spec.md); plan.md C2.
- Acceptance criteria:
  1. `get_azure_subscription_id() -> str` raises a new `MissingAzureCredentialError(RuntimeError)`
     (mirroring the existing `MissingSonicCredentialError`) when `AZURE_SUBSCRIPTION_ID` is unset —
     never returns an empty/placeholder id (R7).
  2. `get_azure_tenant_id()`, `get_azure_client_id()`, `get_azure_client_secret()` return `""` when
     unset (optional SP group; `DefaultAzureCredential` `az login` fallback) — no raise.
  3. `get_azure_resource_group_filter() -> Optional[list[str]]` parses comma-separated
     `AZURE_RESOURCE_GROUP_FILTER` to a list, else `None` (R8: unset ⇒ whole subscription).
  4. `get_databricks_host()` / `get_databricks_token()` return `""` when unset (R9 keeps DBU→$ out).
  5. All values load via env/`.env` only; no secret value appears in any committed file
     (constitution rule 2). No getter logs a raw secret.
- Depends on: (none)
- Status: PASS (qa-engineer, all 5 ACs), 2026-07-20. Minor non-blocking nit: no automated
  test for "never logs a secret" (verified by inspection/grep only) — recommend adding a
  capsys/caplog test later.

### AF2 — `0011_azure_cost_line.sql` migration + `DATABASE_SCHEMA.md` update · Type: foundation · Scope: backend-developer
- Traces to: R6, R13 (spec.md); plan.md Data Model Changes.
- Acceptance criteria:
  1. New migration `app/db/migrations/0011_azure_cost_line.sql` creates `azure_cost_line` exactly
     per plan.md Data Model Changes: `run_id` FK to `job_run`; `period` first-of-month CHECK
     (ADR-0003); `bucket` CHECK ∈ the three buckets; `method` CHECK ∈ the four honesty states;
     `azure_cost_line_unavailable_amount_null` CHECK (`(method='unavailable') = (amount_usd IS
     NULL)`); index on `(period, bucket)`.
  2. The migration is applied by `python -m app.db.migrate` (auto-picked from the `*.sql` glob; not
     in `HELD_OUT_MIGRATIONS`) and is re-runnable (a second run is a no-op).
  3. No DDL touches any Sonic prod table (app-owned datastore only; constitution rule 6 / R12).
  4. `DATABASE_SCHEMA.md` (source of truth, constitution rule 1) is updated to include
     `azure_cost_line` before this ticket is marked done.
- Depends on: (none)
- Status: PASS (qa-engineer, all 4 ACs), 2026-07-20. Sanctioned deviation from plan.md's
  literal snippet: `bucket` is nullable (required by AC2's bucket=NULL audit rows for R3
  exclusions) — confirmed correct against tasks.md's own text, not a bug. Minor non-blocking
  nit: DATABASE_SCHEMA.md's new entry omits the `Rows/Total` line every other table has.

---

## Compute / persistence

### AC1 — `app/compute/azure_infra_cost.py`: source + `classify_line` + memoizing provider · Type: compute · Scope: backend-developer · **carries DG-AZ-MAP, DG-AZ-AIRBYTE, DG-AZ-R3**
- Traces to: R2, R3, R4, R7, R8, R9, R12 (spec.md); plan.md C1, D2, D3, D4.
- Acceptance criteria:
  1. `AzureInfraCostSource.__init__` raises `sonic_source_adapters.MissingCredentialError` at
     construction when `AZURE_SUBSCRIPTION_ID` is absent (R7 — mirrors the adapter contract).
  2. `AzureInfraCostSource.build(period_ym)` calls `poc_azure_cost_usage.build_live_report(...)`
     **as-is** — no reimplementation of its pricing/discovery/honesty logic; `resource_groups`
     defaults to `None` ⇒ whole subscription (R8).
  3. `classify_line(resource_type, category, resource_group)` returns exactly one of
     `infra_storage`/`infra_shared`/`data_pipeline` per plan.md C1's map (PostgreSQL split by
     `storage`/`compute`; Static Web Apps + Log Analytics ⇒ `infra_shared` per DG-AZ-MAP default;
     Airbyte RG override ⇒ `data_pipeline` per DG-AZ-AIRBYTE default), returns `None` for
     `Microsoft.CognitiveServices/accounts` (R3 exclude), and raises `UnmappedAzureLineError` for a
     priced line of any unrecognized type (fail-loud, never a silent drop) — proven by a synthetic
     unknown-type line.
  4. A bucket's `BucketBillState.amount_usd` sums **only** non-`unavailable` lines (R4, mirrors the
     POC `known_total`); `excluded_line_count` counts the `unavailable` lines; `numerator_degraded`
     is `True` iff `excluded_line_count > 0` (R5). An R3-excluded line is in no bucket sum (R3).
  5. A bucket whose sum is $0 because ≥1 line was `unavailable` yields `outcome="computed",
     amount_usd=0, numerator_degraded=True` (D3), NOT blocked — proven for `data_pipeline` with only
     the Databricks `unavailable` line (R9).
  6. `AzureBucketReportProvider.bill_state_for(period, bucket)` triggers **exactly one**
     `build_live_report` per run (memoized across the three buckets), re-raises
     `MissingCredentialError`/`AzureReportError` on failure without re-hitting Azure, and
     `resource_detail(period)` returns every mapped line plus the R3-excluded lines (bucket=None)
     for R6/audit.
  7. Import audit (R12): `grep` of this module shows no import of/reference to `worker.db.sonic` /
     `open_sonic_connection` / `SONIC_DATABASE` / `psycopg2`; reusing
     `sonic_source_adapters.MissingCredentialError` does not transitively load the Sonic connection
     helper (its import is function-local in `SonicDB.__init__`).
- Depends on: AF1
- Status: PASS (qa-engineer, all 7 ACs), 2026-07-20. One real gap found and fixed:
  `classify_line` originally checked the Airbyte RG override before the R3 exclusion —
  fixed to check R3 first (regression test added), independently re-verified PASS.
  `BucketBillState.__post_init__` invariant validation added (found while reviewing
  AC3) and independently re-verified PASS. Non-blocking follow-up noted: a
  computed+non-degraded+non-empty-note combination is technically permitted but
  currently unreachable by any real producer and inert (never read) — safe to defer.

### AC2 — `app/persistence/azure_cost_line.py`: idempotent per-period detail writer · Type: persistence · Scope: backend-developer
- Traces to: R6, R11, R13 (spec.md); plan.md C5.
- Acceptance criteria:
  1. `replace_period_lines(conn, run_id, period, lines)` deletes the period's existing rows then
     inserts the run's `AzureLineDetail` list, within the caller's transaction (no commit).
  2. Re-running a period does not grow `azure_cost_line`'s row count for that period (R13); a
     resource absent this run leaves no stale row.
  3. This module never writes `cost_fact` (R11 / ADR-0011) — verified by grep; `INSERT INTO
     cost_fact` still resolves to exactly one module (`app/persistence/cost_fact.py`).
  4. Excluded (R3) lines are persisted with `bucket = NULL` so the spend is auditable (DG-AZ-R3).
     *(Note: AF2's `bucket` CHECK must allow NULL for excluded lines, or excluded lines are stored
     in a way the CHECK permits — reconcile with AF2 at build time; flagged so it isn't missed.)*
- Depends on: AF2, AC1
- Status: PASS (qa-engineer, all 4 ACs), 2026-07-20. Non-blocking notes: N+1 insert
  pattern (per-line execute, not bulk) may warrant a perf follow-up once wired to a
  whole-subscription run; no concurrency guard against overlapping runs (mitigated
  upstream by the single-run/6-hour-tick design, not proven at this module's level).

### AC3 — `storage_shared_infra.py` + `data_pipeline.py`: accept injected numerator, extend `pool_degraded` (R5) · Type: compute · Scope: backend-developer
- Traces to: R2, R4, R5, R9 (spec.md); plan.md C4; ADR-0030.
- Acceptance criteria:
  1. `compute_storage_and_shared_infra` and `compute_data_pipeline_for_period` accept an injected
     per-bucket `BucketBillState`; when supplied it is used in place of the internal manual
     `_bill_state_for`. The per-org proxy math (byte-share / row-count-share) is unchanged —
     proven by the existing pool tests still passing with a manual-equivalent `BucketBillState`.
  2. `_compute_pool` sets `degraded = bool(unmeasurable_ids) or bill_state.numerator_degraded`, so
     every in-scope org's computed cell in a bucket carries `pool_degraded=true` when the Azure
     numerator excluded ≥1 `unavailable` line — even when no org's denominator was unmeasurable
     (R5; ADR-0030 §3) — proven by a fixture with a fully-measurable denominator + a degraded Azure
     numerator.
  3. A blocked `BucketBillState` (creds/API) blocks every in-scope org's cell for that bucket with
     the stated reason (R7), and does not affect any other category.
  4. The manual path (`_bill_state_for`) remains callable (retained-but-unwired for these three per
     DG-AZ-OVERRIDE default) — no manual mechanism is deleted.
- Depends on: AC1
- Status: PASS (qa-engineer, all 4 ACs), 2026-07-20. The `Union[ManualBillState,
  BucketBillState]` internal typing (vs. a hard `BucketBillState`-only signature) was
  independently checked against plan.md C4's literal text and confirmed correct, not a
  deviation — plan.md itself specifies the `from_manual` adapter for exactly this reason.

### AC4 — `orchestrator.py` (+ scheduler factory): wire the Azure provider + detail sink · Type: compute · Scope: backend-developer
- Traces to: R1, R4, R7, R11, R13 (spec.md); plan.md C3, I1–I4.
- Acceptance criteria:
  1. `build_default_cells` / `run_orchestrator` accept `azure_provider` and `azure_detail_sink`;
     the `infra_storage`/`infra_shared`/`data_pipeline` producers obtain their `BucketBillState`
     from `azure_provider.bill_state_for(period, cost_type)` (not `manual_totals`), and do NOT
     catch a provider raise — `run_cells`'s existing isolation converts it to Blocked cells for
     exactly those cells (R7) — proven by a run with `AZURE_SUBSCRIPTION_ID` unset (all three
     Blocked with a stated reason; every other category unaffected).
  2. Exactly one `build_live_report` runs per orchestrator run despite three producers consuming it
     (R1 efficiency / memoization) — proven with a counting fake `report_builder`.
  3. On a successful report, `azure_detail_sink` is populated and `run_orchestrator` (with a real
     `conn`) persists it via AC2 inside the run transaction, isolated exactly like
     `_persist_llm_unattributed_and_note` (a persistence failure is caught, rolled back, recorded in
     `cell_errors`, and never flips the correct `cost_fact` records) (R6, R11).
  4. `worker/scheduler.py::default_produce_records_factory` supplies a fresh `AzureBucketReportProvider`
     per run; Azure participates on the same `run_sweep` 6-hour tick, no separate schedule (R1).
  5. Re-running a period updates the three buckets' `cost_fact` rows in place with no duplicates
     (R13) — inherited from `upsert_cost_facts`; proven by a double-run row-count check.
- Depends on: AC1, AC2, AC3
- Status: PASS (qa-engineer, all 5 ACs + 2 regression rounds), 2026-07-20. QA found and
  the developer fixed two real production-safety bugs beyond the 5 stated criteria:
  (1) `app/web/refresh.py`'s production dispatch path got a live, unbounded
  `AzureBucketReportProvider` by default with no timeout anywhere in the chain —
  reproducibly hung; fixed with a `threading.Thread(daemon=True)`-bounded call in
  `AzureInfraCostSource.build()` (120s default, `AzureReportError` on timeout, isolated
  as a Blocked cell by the existing R7 mechanism). (2) That same 120s timeout landed
  with zero margin against a pre-existing test's own 120s wait budget, causing
  intermittent real failures — fixed by widening the test's margin to 240s (production
  timeout unchanged). Both fixes independently re-verified across multiple real runs,
  not single-pass. Residual, disclosed, non-blocking risk: a stuck Azure call can leak
  a background thread that Python cannot forcibly cancel — acceptable trade-off, watch
  in production soak.

### AC5 — Parallelize `poc_azure_cost_usage.py::build_live_report()`'s per-resource fetches · Type: perf hotfix · Scope: backend-developer
- **Added after initial sprint completion**, opened directly by sponsor request during live
  verification (dashboard "Run now" showed all 3 Azure buckets Blocked — AC4's 120s timeout
  firing in production). Root-caused live (not assumed): auth succeeds in ~1.4s via the
  already-logged-in `az` CLI fallback; the real cause is `build_live_report()` processing this
  subscription's ~238 resources strictly sequentially (one Monitor + Retail-Prices network round
  trip per resource, ~0.3-3.5s each) — legitimately several minutes wall-clock, not a hang.
- **Decision gate, ratified directly by sponsor (not a developer/QA judgment call):** this
  requires modifying `poc_azure_cost_usage.py` itself, which plan.md's Explicit Non-Approach
  normally forbids ("reimplementing/modifying poc_azure_cost_usage.py's pricing, discovery, or
  honesty logic — call it as-is"). Sponsor explicitly asked "why don't you make them parallel,"
  after seeing the live timeout — a direct, in-session ratification of this narrow exception.
  Scoped strictly to *execution strategy* (sequential → bounded concurrent); zero change to any
  fetch/calc function's pricing/discovery/honesty logic, confirmed by both implementation and
  independent QA passes below.
- Acceptance criteria (reconstructed post-hoc from the QA passes actually run, since no formal
  spec existed before this work started):
  1. All 12 resource-type loops' fetch+calc work is parallelized via a bounded worker pool
     (`AZURE_FETCH_MAX_WORKERS = 16`), with per-resource fail-loud propagation and
     submission-order result reassembly unchanged from the original sequential semantics.
  2. The worker pool must NOT reintroduce a process-exit hang — i.e. must not use
     `concurrent.futures.ThreadPoolExecutor` (its worker threads are non-daemon and its
     `concurrent.futures.thread` module registers a process-wide `atexit` join-all-threads hook,
     exactly the hazard AC4's own `AZURE_BUILD_TIMEOUT_SECONDS` guard was built to avoid one
     layer up). Must use `threading.Thread(daemon=True)` workers instead, matching AC4's own
     pattern.
  3. Real, measured live-subscription speedup: full run must complete well within the existing
     120s `AZURE_BUILD_TIMEOUT_SECONDS` guard.
  4. `--mock` mode and full test suite unaffected/green.
- Status: PASS (qa-engineer, 2 rounds), 2026-07-21. **Round 1 BLOCKED**: first implementation
  used `concurrent.futures.ThreadPoolExecutor`, independently reproduced by qa-engineer to hang
  process exit indefinitely on a genuinely-stuck task (real repro, not theoretical) — exactly
  the AC-3-criterion-2 hazard. **Round 2 PASS**: replaced with a `queue.Queue`-backed pool of
  `threading.Thread(daemon=True)` workers; qa-engineer independently reproduced the atexit-hang
  fix via a real subprocess test (stuck 9999s task, process still exits in ~0.4s), confirmed zero
  executable `ThreadPoolExecutor`/`concurrent.futures` references remain (grep + import check),
  confirmed bounded concurrency/fail-loud/order-preservation unchanged, confirmed 2 more live runs
  (41s/45s, 168 lines, $1454.40 both times — consistent with round 1's 34.8s/36.4s/51.5s/38.7s),
  confirmed full suite green (778 passed, 3 skipped, 0 failed, bare `pytest` from repo root — the
  correct invocation; `pytest tests/` alone under-collects by 39 tests from
  `test_sonic_source_adapters.py`), confirmed `--mock` mode unaffected, and independently verified
  (own ephemeral-DB script, not a committed test) that a successful Azure report does compute all
  three buckets in one real `run_orchestrator` run — **with one correction to the developer's own
  framing**: a successful Azure report is necessary but not sufficient for an org's *cell* to show
  computed — the org must also be measurable (a separate, pre-existing `org_warehouse_map` gate,
  unrelated to this hotfix). Non-blocking residual notes: a stuck fetch still leaks one abandoned
  daemon thread until it resolves (same accepted trade-off as AC4's own guard); a failure in one
  resource no longer prevents already-in-flight concurrent fetches of later resources from still
  completing before the failure is noticed (harmless — idempotent reads, no side effects — but
  undocumented in-code, worth a docstring note); `RetailPriceCache`'s lock (correctly) guards only
  the dict, not the network call, so a rare concurrent cache-miss race can cause one redundant
  duplicate fetch (harmless, disclosed).

---

## Web (frontend)

### AW1 — Gaps view surfaces per-resource Azure detail · Type: web · Scope: frontend-developer
- Traces to: R5, R6 (spec.md); plan.md C6.
- Acceptance criteria:
  1. `app/web/costs_api.py::fetch_gaps_response` also reads `azure_cost_line` for the period (raw
     SQL — `app/web/*` must not import `app.persistence`, per the existing web-layer constraint)
     and attaches `azure_detail_by_bucket` to the payload (JSON parity — never markup-only).
  2. `app/web/gaps_render.py` renders, under each degraded/blocked Azure-sourced bucket, the
     specific `unavailable` resource line(s) (resource name, resource group, note) responsible —
     so the gaps view shows e.g. "`data_pipeline` degraded — 1 line excluded: (Databricks
     workspace), DATABRICKS_TOKEN not set", not merely "degraded" (R6's test).
  3. The Azure degraded caveat names the excluded-line count and states the shown total may
     understate real spend (R5), reusing the existing degraded-section styling; no new compute or
     `cost_fact` re-derivation is introduced.
  4. Presentation only: no change to any compute/persistence module; no HTML in a backend module.
- Depends on: AC2, AC4
- Status: PASS (qa-engineer, all 4 ACs + DG-AZ-R3 invisibility check), 2026-07-20. One
  small bug found and fixed: the disclosure-collapse heuristic used substring matching
  on "expected", false-positiving on "unexpectedly"; fixed with a word-boundary regex,
  independently re-verified. Residual, low-severity, non-blocking limitation: the regex
  still can't detect negation (e.g. "not expected" would still collapse) — a real but
  minor limit of a free-text keyword heuristic, not worth further chasing.

---

## Verification (qa-engineer + db-safety-auditor)

### AV1 — Cross-cutting R7 / R12 / R13 / SC2 / SC4 verification · Type: verification · Scope: qa-engineer (+ db-safety-auditor for R12)
- Traces to: R7, R12, R13; SC2, SC4 (spec.md).
- Acceptance criteria:
  1. R7: with `AZURE_SUBSCRIPTION_ID` unset, all three Azure buckets render Blocked with a stated
     reason and no other category's run is affected (independent verification, not the implementer's).
  2. R12: `db-safety-auditor` confirms no code path in the Azure wiring
     (`azure_infra_cost.py`, `azure_cost_line.py`, the orchestrator changes) imports or references
     the Sonic connection helper or opens a Sonic connection; `INSERT INTO cost_fact` resolves to
     exactly one module.
  3. R13: run a period twice; the row count for the three Azure buckets in `cost_fact` and for the
     period in `azure_cost_line` does not grow.
  4. SC2: for a period with credentials configured, 100% of `infra_storage`/`infra_shared`/
     `data_pipeline` org×period cells are computed-or-blocked from Azure (never a fabricated
     $0.00), via `app.verification.sc2_coverage` (unchanged grid).
  5. SC4: for a sampled period with ≥1 `unavailable` Azure line, zero instances of that line
     reducing a bucket total without a corresponding `pool_degraded=true` flag and a named-resource
     gaps-view entry.
- Depends on: AC4, AW1
- Status: PASS (qa-engineer R7/R12-count/R13/SC2/SC4 + db-safety-auditor R12-Sonic-safety),
  2026-07-20. db-safety-auditor verdict: SAFE — feature is physically incapable of
  reaching Sonic production (static/AST/import-time analysis; 2 live-reproduction checks
  on the pre-existing, unmodified worker/db/sonic.py helper were blocked by the platform's
  own safety classifier, not a finding against this feature). qa-engineer found one
  non-blocking operational footgun during R7 testing: `get_azure_subscription_id()`'s
  `load_dotenv()` call re-populates an unset env var from `.env` on disk via
  `setdefault`, so an operator unsetting the var in-shell without also editing `.env`
  won't actually disable Azure — worth a follow-up ticket, does not block this feature.

---

## Dependency order (topological)

```
AF1 ─┬─> AC1 ─┬─> AC3 ─┐
     │        ├─> AC2 ─┼─> AC4 ─┬─> AW1 ─> AV1
AF2 ─┴────────┘        │        │
                       └────────┘
```

Backend: AF1, AF2, AC1, AC2, AC3, AC4. Frontend: AW1. Verification: AV1.
Decision gates carried on tickets: DG-AZ-MAP, DG-AZ-AIRBYTE, DG-AZ-R3 (AC1); DG-AZ-OVERRIDE
(AC3/AC4) — all four **ratified by the sponsor 2026-07-20**, confirming the implemented defaults
as-is. Build proceeds against those defaults with no outstanding ratification blocking any ticket.
