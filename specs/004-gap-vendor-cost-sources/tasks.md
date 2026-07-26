# Tasks: Gap-Vendor Cost Sources — Parallel.ai + E2B (`vendor_usage`) and Customer.io (`vendor_saas` slice)

Owner: architect, decomposed from `specs/004-gap-vendor-cost-sources/plan.md` · Status: **DRAFT — not
started.** Traces `spec.md` (004), the constitution, `specs/001-sonic-cost-dashboard/adr/` 0001/0003/0004/
0009/0010/0011/0013/0014/0027 + `specs/003-.../` ADR-0031/0033, and the three new **ADR-0037/0038/0039**
(written this pass in `specs/001-sonic-cost-dashboard/adr/`, continuing the shared sequence).

Each ticket is independently implementable by one developer actor in one worktree and independently
checkable by qa-engineer against its acceptance criteria (constitution rule 3: no actor verifies its own
work). Every acceptance criterion cites the spec 004 requirement it proves.

**Scope classification:**
- **backend-developer** — compute / persistence / worker / config / db / adapter (no HTML).
- **frontend-developer** — `app/web/*` read-API + dashboard display.
- **qa-engineer** — verification; **db-safety-auditor** for the R13 Sonic-boundary gate.

**Already done in this architect pass (not developer tickets):** ADR-0037/0038/0039 and plan.md written.

**Sequencing signal:** **T1 (foundation) must land and be applied first.** T2 and T3 are then genuinely
parallel — they add different compute modules and edit **non-overlapping regions** of the two shared wiring
files (`orchestrator.py`: T2 adds a new `vendor_usage` CellSpec/`CATEGORY_SLICES` key/`DAILY_CATEGORIES`
entry; T3 edits the `vendor_saas` CellSpec/`CATEGORY_SLICES['vendor_saas']` value — a trivial, conflict-free
merge). They are logically disjoint (different cost mechanisms, different Sonic reads, different grains) but
not literally file-disjoint; the one shared file is `orchestrator.py`, and each ticket owns a distinct
region of it. **DG-E2B-SHAPE is a real build-blocker inside T2** (resolve before finalizing the E2B parser,
not after).

---

## Decision gates

### DG-E2B-SHAPE — real `sandbox_history` per-entry JSON shape · Type: HARD build-gate (live read-only sample) · Status: OPEN
- Traces to: R4, R5; plan F-4/C5/RK-1.
- Question: the per-entry keys (create/kill epoch fields, action/timestamp/sandbox_id naming, how kill is
  recorded in place) are unconfirmed; no sample rows or shape doc exist in the repo.
- **Required resolution (before T2's E2B parser is finalized):** sample real rows via the **read-only**
  Sonic connection; record the confirmed shape + a real sample verbatim in `app/compute/vendor_usage.py`
  (mirroring `langfuse_vendor_share.py`'s DG-LLM-A2 record); build the clip math against it.
- **Branch A (shape supports per-entry create/kill epochs):** T2 builds `resolve_e2b_uptime_hours` against
  the confirmed shape.
- **Branch B (it does not):** **STOP.** R3/R4 as specified cannot be built; escalate to product-owner/
  sponsor for spec revision. Do not guess a shape or fabricate `$0.00`.
- Blocks: T2's E2B half (and transitively T4's `vendor_usage` display, T5's E2B checks).

### DG-PARALLEL-METRIC — step-count metric matches billing intent · Type: verification (confirm-the-default) · Status: OPEN
- Traces to: R1, R2; plan F-6/RK-7.
- Required: a hand-counted real sample confirming `count(brand_context+copy_context completed steps) × $0.30`
  matches intended Parallel.ai billing (each context step = one ultra task call). Sign-off check on T5, not a
  build-blocker. If it double-counts, escalate for a sponsor SQL correction.

---

## Foundation (must land first)

### T1 — Migration `0015` + `records.py` + 3 `SonicDB` methods + Customer.io manual-bill plumbing + `DATABASE_SCHEMA.md` · Type: foundation · Scope: backend-developer
- Traces to: R2, R4, R6, R7, R9, R13 (spec); plan C1/C2/C3/C4 + Data Model Changes; ADR-0037 §4, ADR-0038 §3.
- Acceptance criteria:
  1. New `app/db/migrations/0015_gap_vendor_slices_and_vendor_usage.sql`, auto-applied by
     `python -m app.db.migrate`, re-runnable (second run a no-op), does ALL of plan Data Model Changes 1–4:
     (a) widen `cost_fact` cost_type CHECK to admit `vendor_usage`; (b) widen `cost_fact` vendor_slice value
     CHECK to admit `customer_io`/`parallel_ai`/`e2b`; (c) extend the `cost_fact` slice/cost-type match CASE
     (`customer_io` in the `vendor_saas` branch + a new `vendor_usage` branch), re-added `NOT VALID`;
     (d) widen `manual_bill_total` vendor_slice CHECK to admit `customer_io`.
  2. Legacy rows unaffected: pre-existing `llm` NULL-slice month-start rows and all existing `cost_fact`/
     `manual_bill_total` rows remain valid and unmodified after the migration (widening CHECKs + `NOT VALID`
     on the CASE), verified against a seeded pre-cutover fixture.
  3. A `cost_fact` row `(cost_type='vendor_usage', vendor_slice='parallel_ai', period=<any day>)` and
     `(..., 'e2b', ...)` INSERT succeeds; a `vendor_usage` row with a NULL/`fathom`/`openai` slice is
     rejected; a `vendor_usage` row at a non-month-start day is accepted (day grain). A `vendor_saas` row
     with `customer_io` at month-start is accepted; at a non-month-start day is rejected.
  4. `manual_bill_total` accepts `--cost-type vendor_saas --vendor-slice customer_io` (month-start period);
     rejects `customer_io` with a non-`vendor_saas` cost_type.
  5. `records.py`: `VALID_COST_TYPES` gains `vendor_usage`; `VALID_VENDOR_SLICES` gains all three;
     `VENDOR_SAAS_SLICES` gains `customer_io`; new `VENDOR_USAGE_SLICES=('parallel_ai','e2b')`; `__post_init__`
     admits `customer_io` under `vendor_saas` and requires `vendor_slice in VENDOR_USAGE_SLICES` under
     `vendor_usage`; a mixed/wrong-slice record raises `CostFactValidationError` in Python before the DB. No
     grain regression (`vendor_usage` admits any day; only `vendor_saas` keeps the month-start assertion).
  6. Three new **read-only, parameterized** `SonicDB` methods per plan C3:
     `get_parallel_ai_task_counts(day_start, day_end)`, `get_e2b_sandbox_histories(in_scope_org_ids)`
     (returns raw `sandbox_history`; NO uptime math here), `get_customer_io_email_deliveries(period_ym)`.
     Each is SELECT-only, uses `%s`/`ANY(%s)` placeholders and `jsonb_exists(...)` (never a bare `?` or an
     f-string identifier), and routes through the existing `SonicDB` connection — proven by a unit test
     mocking `self._conn.cursor()` (template: `test_sonic_source_adapters.py::TestSonicDBReads`).
  7. `manual_bill_total.py` CLI `VENDOR_SLICES` (+argparse `choices`) and `manual_totals.py`
     `VALID_VENDOR_SLICES` gain `customer_io`; `vendor_saas.py` module-level `VENDOR_SLICES` gains
     `customer_io`. (These are inert admits-not-requires additions — no producer emits `customer_io` yet, so
     no coverage invariant is engaged; T1 landing before T3 breaks nothing — plan RK-3.)
  8. **`orchestrator.py` `CATEGORY_SLICES`/`CellSpec`/`DAILY_CATEGORIES` are NOT touched by this ticket**
     (they move with their producers in T2/T3, plan RK-3); `internal_org_cost_fact` (0014) and
     `allocation_rule` (0005) are NOT touched (plan lockstep table).
  9. No DDL references any `sonic.*` table or `SONIC_DATABASE_URL` (constitution rule 6 / R13;
     `test_no_migration_ddl_references_sonic_prod` passes). `DATABASE_SCHEMA.md` updated for the app-owned
     CHECK changes before this ticket closes.
- Depends on: (none).
- Status: not started.

---

## Feature compute (parallel after T1)

### T2 — `app/compute/vendor_usage.py` (NEW) + orchestrator `vendor_usage` cell · Type: compute · Scope: backend-developer · **carries DG-E2B-SHAPE**
- Traces to: R1–R5, R9, R10, R11, R12 (spec); plan C5/C6; ADR-0037.
- Acceptance criteria:
  1. `app/compute/vendor_usage.py` defines rate constants (`PARALLEL_AI_RATE_USD=Decimal("0.30")`,
     `E2B_RATE_USD_PER_HOUR=Decimal("0.1332")`, each with a provenance comment) and
     `VENDOR_USAGE_SLICES=('parallel_ai','e2b')`.
  2. `resolve_parallel_ai_task_counts(sonic_db, in_scope_org_ids, day)` returns `({org_id:int}, reason|None)`
     via `get_parallel_ai_task_counts(day, day+1d)`; a Sonic read error → `({}, reason)`; an org with no
     qualifying rows → real `0` (R2). `compute_parallel_ai_slice(...)` emits one row per in-scope org (65/780
     excluded, R11): computed `amount = count × 0.30` (`method='usage_x_published_rate'`,
     `proxy_metric='task_count'`, `proxy_share=NULL`), or — when a reason was returned — every org's slice
     blocked with that reason. Zero usage → computed `$0.00`, never blocked (R1/R10).
  3. **DG-E2B-SHAPE resolved (Branch A) and recorded in-module before this is signed off.**
     `resolve_e2b_uptime_hours(...)` computes per-org uptime from `get_e2b_sandbox_histories(...)` by a
     per-entry epoch-diff **clipped to `[day_start, day_end)`** (R4): still-open sandbox clips to the day
     bound; a Sonic read error OR an unparseable/unexpected entry shape → `({}, reason)` (blocked, never a
     silent `0` — R5). `compute_e2b_slice(...)` mirrors AC2: `amount = uptime_hours × 0.1332`
     (`proxy_metric='uptime_hours'`). A fixture with a session spanning a day boundary contributes only the
     within-day portion; a fixture with malformed `sandbox_history` produces a blocked E2B slice (R5).
  4. `parallel_ai` and `e2b` block **independently** (R10): a fixture where the Parallel.ai read fails and
     the E2B read succeeds yields blocked `parallel_ai` + computed `e2b` for the same day, and vice versa.
  5. `compute_vendor_usage_slices(sonic_db, period, in_scope_org_ids, run_id)` returns both slices' rows,
     re-deriving the domain-scoped in-scope set defensively (`org_scope.resolve_in_scope_org_ids`, like
     `vendor_saas`). No `conn`, no manual bill, no proxy denominator, no `result_sink`/informational path.
  6. `orchestrator.py`: `CATEGORY_SLICES['vendor_usage']=('parallel_ai','e2b')`; `'vendor_usage'` added to
     `DAILY_CATEGORIES`; new `_vendor_usage_cell_producer` (shape of `_data_pipeline_cell_producer`) mapping
     rows → `CostFactRecord(cost_type='vendor_usage', ...)`; new `vendor_usage` `CellSpec` in
     `build_default_cells` threading `sonic_db`/`period`/`in_scope_org_ids`/`run_id`, filtered by the
     `categories` subset. A day-run produces `vendor_usage` rows for both slices for every in-scope org
     (`_assert_full_coverage` passes); a month-run (`{vendor_saas}`) produces zero `vendor_usage` rows.
  7. R12/R13: the module RETURNS records (never writes `cost_fact`) and imports no DB-connection helper
     beyond the existing `SonicDB` adapter; `compute_allocated_so_far_excl_vendor[_for_month]` is NOT
     modified (ADR-0039).
- Depends on: T1. E2B half blocked on DG-E2B-SHAPE (Branch A).
- Status: not started.

### T3 — Customer.io `vendor_saas` slice · Type: compute · Scope: backend-developer
- Traces to: R6, R7, R10, R11, R12 (spec); plan C7; ADR-0038.
- Acceptance criteria:
  1. `vendor_saas.py`: new `resolve_customer_io_deliveries(sonic_db, in_scope_org_ids, period_ym)` returning
     `({org_id:Decimal(count)}, reason|None)` via `get_customer_io_email_deliveries(period_ym)` (source
     error → reason; org with no deliveries → real `0`); new `compute_customer_io_slice(...)` mirroring
     `compute_fathom_slice` (`vendor_slice='customer_io'`, `method='delivered-email-share'`,
     `proxy_metric='delivered_emails'`).
  2. `compute_vendor_saas_slices` wires customer_io: a `resolve_category_total(conn,'vendor_saas',
     'customer_io',period)` bill gate + a `compute_customer_io_slice(...)` appended to the returned rows.
     No manual total entered → `customer_io` blocked (R6); a total entered → each in-scope org's
     `customer_io` = its delivered-email share × the manual total (R6/R7), 65/780 excluded (R11).
  3. The existing `result_sink`/informational path is unchanged and still emits only fathom/notion/hubspot
     (customer_io informational out of scope, ADR-0038 §4) — no `internal_org_cost_fact` write for
     customer_io, verified.
  4. `orchestrator.py`: `CATEGORY_SLICES['vendor_saas']=('fathom','notion','hubspot','customer_io')` and the
     `vendor_saas` `CellSpec.vendor_slices` gains `customer_io`, in lockstep with AC2 (plan RK-3). A month-run
     produces a `customer_io` row for every in-scope org (`_assert_full_coverage` passes); the composite sums
     the four slices with any blocked slice named, not dropped.
  5. R12: RETURNS records (never writes `cost_fact`); no new `cost_fact` writer.
- Depends on: T1.
- Status: not started.

---

## Read layer (make it visible — required, not optional)

### T4 — `costs_api.py` + `org_render.py`: surface `vendor_usage` (2-slice composite) and the `customer_io` chip · Type: web · Scope: frontend-developer
- Traces to: R6, R9, SC4 (spec); plan C8/F-2.
- Acceptance criteria:
  1. `costs_api.VENDOR_SLICES` (line 311) gains `customer_io`; the `vendor_saas` composite renders a fourth
     chip (each slice independently Computed/Blocked), and every view that iterates `vendor_saas` slices
     handles four, not three — proven by a fixture with a computed customer_io slice appearing in totals/
     org-detail alongside the other three.
  2. `costs_api.DAY_GRAIN_COST_TYPES` (308) and `ALL_COST_TYPES` (318) gain `vendor_usage`; a local
     `VENDOR_USAGE_SLICES=('parallel_ai','e2b')` is added; `vendor_usage` renders as a 2-slice composite via
     the same `_vendor_composite_cell` machinery `llm` uses, with day-over-day deltas on the day series —
     proven by a fixture: a `vendor_usage` day row appears in the day totals, KPIs, and org-detail, and one
     blocked slice shows a chip + partial sum (never a dropped/invisible category).
  3. `compute_kpis` includes `vendor_usage` in the day-grain "total spend today" sum (it is day-grain), not
     blended into the month figure — proven by a fixture mixing a `vendor_usage` day figure and a
     `vendor_saas` month figure with no cross-grain blend (plan RK-2 / spec 003 SC2 posture).
  4. `app/web/*` imports nothing from `app.persistence` (existing web-layer constraint); raw SQL only.
- Depends on: T2 (vendor_usage shape/rows), T3 (customer_io rows). Can build the customer_io half against T3
  first and the vendor_usage half against T2.
- Status: not started.

---

## Verification

### T5 — Cross-cutting R10/R11/R12/R13 + SC2/SC3/SC4 + db-safety gate + gate evidence · Type: verification · Scope: qa-engineer (+ db-safety-auditor for R13)
- Traces to: R1–R13; SC2/SC3/SC4 (spec).
- Acceptance criteria:
  1. **SC2/R10:** for a day in the recompute window, 100% of in-scope org × `vendor_usage` slices
     (`parallel_ai`,`e2b`) are computed-xor-blocked (extend `sc2_coverage` to `vendor_usage` if it carries
     its own category list); for a month, 100% of in-scope org × `vendor_saas` `customer_io` is
     computed-xor-blocked. Zero fabricated `$0.00`, zero fabricated non-zero, and **zero cross-grain blend**
     in any view (independent of the implementer).
  2. **SC3:** for a sampled day, `sum` over in-scope orgs of Parallel.ai cost `= total task_count × 0.30` and
     E2B cost `= total uptime_hours × 0.1332` (within rounding), by direct query.
  3. **R10 independence:** a live/fixture reproduction where one `vendor_usage` slice's Sonic read fails →
     that slice blocked, the other computes; a genuinely-zero-usage org → computed `$0.00`, not blocked.
  4. **R11:** neither org 65 nor 780 receives any `vendor_usage` or `customer_io` figure, and neither is in
     any proxy denominator (customer_io) — by direct query.
  5. **R12:** `db-safety-auditor` + qa confirm `INSERT INTO cost_fact` resolves to exactly one module on the
     new paths; `vendor_usage.py`, the new `vendor_saas` code, and the three adapter methods never write
     `cost_fact`.
  6. **R13 (db-safety-auditor gate — REQUIRED, plan §Sonic boundary):** the three new `SonicDB` methods are
     SELECT-only, parameterized (no `?`/f-string identifier), route through the existing read-only `SonicDB`
     connection with no second DSN path, and add no new Sonic **connection**. Verdict recorded (SAFE /
     findings), not self-asserted.
  7. **SC4:** `vendor_usage` (both slices) and `customer_io` are **visible** on the dashboard (totals, KPIs,
     org-detail), not merely present in `cost_fact` — reproduced against real/fixture data.
  8. **Gate evidence:** DG-E2B-SHAPE resolved with a recorded real sample before T2's E2B half was signed
     off; DG-PARALLEL-METRIC confirmed against a hand-counted sample (R1/R2). Both recorded.
- Depends on: T2, T3, T4.
- Status: not started.

---

## Final manual step (sponsor only — NOT a developer/qa ticket)

Per the binding operational constraint (spec Dependencies item 4): the only way to populate `cost_fact` with
real computed rows from live Sonic data is a manual one-shot run of
`build_production_scheduler()._run_scheduled()` against the **real Sonic production read-only credential** —
and **the sponsor must run this personally**, never a subagent. After T1–T5 are merged and verified, and the
Customer.io manual total is entered for the target month(s), the sponsor runs that script to produce the
first real `vendor_usage`/`customer_io` rows. Recorded here as the closing step so no backend-developer or
qa-engineer attempts it.

---

## Dependency order (topological)

```
T1 ─┬─> T2 (vendor_usage; DG-E2B-SHAPE) ─┐
    └─> T3 (customer_io) ────────────────┼─> T4 (read layer) ─> T5 (qa + db-safety)
                                         │                        ^
                                         └────────────────────────┘
```
Backend: T1, T2, T3. Frontend: T4. Verification: T5 (qa + db-safety-auditor). T2 and T3 run in parallel
after T1 (logically disjoint; the only shared file is `orchestrator.py`, in non-overlapping regions).
DG-E2B-SHAPE must resolve inside T2 before its E2B half is finalized — a failed sample changes the spec, not
just the ticket.
