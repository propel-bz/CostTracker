# Plan: Gap-Vendor Cost Sources — Parallel.ai + E2B (`vendor_usage`) and Customer.io (`vendor_saas` slice)

Owner: architect · Status: DRAFT — traces `specs/004-gap-vendor-cost-sources/spec.md` (APPROVED
2026-07-24), the constitution, `specs/001-sonic-cost-dashboard/` (ADR-0001, 0003, 0004, 0009, 0010, 0011,
0013, 0014, 0027), and `specs/003-daily-granularity-and-llm-vendor-split/` (ADR-0031 daily grain, ADR-0033
generalized `vendor_slice`). The three new ADRs this pass — **ADR-0037** (new `vendor_usage` cost_type),
**ADR-0038** (Customer.io as a fourth `vendor_saas` slice), **ADR-0039** (`vendor_usage` excluded from the
HubSpot denominator) — are written in `specs/001-sonic-cost-dashboard/adr/`, **continuing the shared,
single ADR sequence** exactly as spec 003 did (spec 003's own ADRs are 0031–0036 there; this spec's own
`adr/` folder is intentionally not used — this matches specs/003's structure, not an omission).

Written against the **live tree**, read this pass: `app/compute/vendor_saas.py`,
`app/compute/orchestrator.py` (`CATEGORY_SLICES`, `DAILY_CATEGORIES`, `build_default_cells`,
`run_orchestrator`, the cell producers, `compute_allocated_so_far_excl_vendor[_for_month]`),
`app/compute/manual_totals.py`, `app/compute/internal_org_cost.py`, `app/persistence/records.py`,
`app/cli/manual_bill_total.py`, `app/web/refresh.py`, `app/web/costs_api.py`, `sonic_source_adapters.py`
(`SonicDB`), and the migration set (`0001`/`0003`/`0012`/`0014`). Requirement IDs (R1–R14) are spec 004's.

---

## Read this first — findings that change the naive reading of the approved spec

Each blocks a sound design or delivers no value if missed. (Analogue of spec 003 plan's F-1…F-5.)

- **F-1. `vendor_usage` is a genuinely NEW third per-org-dollar mechanism — usage × published rate, direct,
  no manual bill, no proxy share.** Grepped clean: every existing per-org dollar figure is either real
  vendor total × Langfuse share (`llm`) or manual bill total × proxy share (`infra_*`/`data_pipeline`/
  `vendor_saas`, gated by `manual_totals.resolve_category_total`, which **blocks** when no bill is entered).
  Parallel.ai/E2B have neither a bill nor a denominator — `cost = usage × rate`. This is why they get a new
  cost_type and a new compute module, not a slot in an existing one (ADR-0037). Customer.io, by contrast,
  has no confirmed per-message rate, so it **must** use the manual-bill mechanism → it is a `vendor_saas`
  slice, not a `vendor_usage` slice (ADR-0038). The split is by **cost mechanism**, not vendor category.

- **F-2. As scoped, the computed cost is INVISIBLE on the dashboard — a read-layer change is mandatory, not
  optional (spec 004 SC4).** `app/web/costs_api.py` enumerates day-grain cost types in a **hardcoded**
  `DAY_GRAIN_COST_TYPES`/`ALL_COST_TYPES` (lines 308/318) and the `vendor_saas` composite iterates a
  **local** `VENDOR_SLICES = ("fathom","notion","hubspot")` (line 311). A `vendor_usage` row lands in
  `cost_fact` but is dropped from every KPI/total/delta/org-detail view; a `customer_io` slice renders only
  once line 311 is widened. Computing these without wiring the read layer means the FinOps dashboard shows
  nothing new after the sponsor runs the populate script. C8 owns this; it is committed scope.

- **F-3. The vendor-slice / cost-type value list is duplicated across EIGHT enforced sites, not one** — two
  more than the brief's "4–6" estimate (I found `costs_api.py:311` and the read-layer day-grain lists). A
  partial change fails at first insert (DB CHECK / `records.py`) or silently hides the data (read layer).
  The full lockstep list is in §Hardcoded-list lockstep, split cleanly across the tickets.

- **F-4. The E2B `sandbox_history` per-entry JSON key shape is UNCONFIRMED and is a HARD build-gate
  (DG-E2B-SHAPE), not an assumption.** DATABASE_SCHEMA.md gives only the column type (`jsonb NOT NULL
  DEFAULT '[]'`); no sample rows or shape doc exist anywhere in the repo. The uptime parser cannot be
  finalized by guessing — backend-developer must sample real rows via the read-only Sonic connection first.
  An unparseable/unexpected shape must **block** the E2B slice with a stated reason, never fabricate `$0.00`
  (R5). This is the spec-004 analogue of spec 003's DG-LLM-A2/DG-LLM-KEYS-SMOKE live gates.

- **F-5. The Customer.io proxy signal is extremely thin — `sonic.notification` and
  `sonic.notification_delivery` hold 162 rows TOTAL** (DATABASE_SCHEMA.md, 2026-07-14). Most in-scope orgs
  will have zero delivered emails in any month → a real measured `$0.00`; the manual Customer.io total will
  concentrate on the handful of orgs with deliveries. This is honest, but it is a materially weaker proxy
  than Fathom/Notion word-count — flagged as a data-quality risk (RK-4), not silently shipped as if it were
  a strong signal. The sponsor confirmed the mechanism regardless; the plan records the caveat.

- **F-6. The approved Parallel.ai metric counts STEPS, not tasks.** It COUNTs
  `task_step_updates` rows with `step_name IN ('brand_context','copy_context')` — so a Sonic task with both
  a completed `brand_context` and a completed `copy_context` step yields **2** billable units = `2 × $0.30`.
  This is taken verbatim as the sponsor-approved metric (each context step = one Parallel.ai "ultra" task
  call); AV1 confirms the arithmetic matches intent against a hand-counted sample rather than re-deriving
  the sponsor's SQL. `task_step_updates.task_id` and `tasks.task_id` are **`uuid`** (join is uuid=uuid;
  `org_id` is integer) — noted to avoid a type surprise.

- **F-7. `vendor_usage` is a candidate to feed HubSpot's spend-share denominator; it is deliberately
  EXCLUDED this round (ADR-0039).** Including it would couple the `vendor_usage` ticket to the
  `vendor_saas`/HubSpot cross-grain month-to-date read and expand the "unmeasurable if any day missing"
  surface. Excluding it keeps the two feature tickets touching disjoint compute paths. Recorded as a
  precedent (a new cost type does not auto-join HubSpot's denominator).

---

## Architecture Overview

**(traces R1–R14; ADR-0037, 0038, 0039)**

Two additive changes riding existing seams, plus one mandatory read-layer extension:

- **Parallel.ai + E2B** → a new `cost_type = 'vendor_usage'` with two independently-blockable slices
  (`parallel_ai`, `e2b`), day-grain, on the **existing daily sweep** (`DAILY_CATEGORIES` gains
  `vendor_usage`). One new compute module (`app/compute/vendor_usage.py`) computes `cost = usage × rate`
  directly; one new CellSpec/producer wires it into the orchestrator. No manual bill, no proxy share, no
  pool. (ADR-0037)
- **Customer.io** → a fourth `vendor_saas` slice (`customer_io`), month-grain, on the **existing monthly
  sweep**, riding the exact manual-bill × proxy-share machinery (`_compute_pool` / `resolve_category_total`)
  Fathom/Notion/HubSpot already use. One new `resolve_*` + one thin `compute_*_slice` wrapper. (ADR-0038)
- **Read layer** → `costs_api.py`/`org_render.py` extended so `vendor_usage` renders as a 2-slice composite
  (parallel to `llm`) and `customer_io` appears as the fourth `vendor_saas` chip. (F-2, C8)

One scheduled 6-hour tick, post-change (the dual-cadence structure from ADR-0031 is unchanged; only the
category sets grow):

```
_run_scheduled()  -- one advisory-lock hold, ADR-0031 §3 (UNCHANGED)
  ├─ run_daily_sweep()   grain='day'  -> categories = {llm, infra_storage, infra_shared,
  │     data_pipeline, vendor_usage}                                   [vendor_usage ADDED]
  │        └─ vendor_usage cell -> compute_vendor_usage_slices(sonic_db, day, ...)
  │              ├─ parallel_ai: task_count(day) × $0.30      (SonicDB.get_parallel_ai_task_counts)
  │              └─ e2b:         uptime_hours(day) × $0.1332  (SonicDB.get_e2b_sandbox_histories + clip)
  └─ run_monthly_sweep()  grain='month'  -> categories = {vendor_saas}
        └─ vendor_saas cell -> compute_vendor_saas_slices(... + customer_io)  [customer_io ADDED]
              └─ customer_io: manual_bill_total × delivered-email share
```

Invariants inherited, not rebuilt: sole `cost_fact` writer (ADR-0011 — both compute modules return records);
per-slice isolation (`run_cells` try/except); coverage (`_assert_full_coverage` over the declared slices);
idempotency (`upsert_cost_facts`, period in key); R5 org exclusion (`org_scope` / `EXCLUDED_ORG_IDS`).

---

## Component Breakdown

### C1 — Migration `0015` (foundation) — widen CHECKs for the new cost_type + three new slices
**(traces R6, R9; ADR-0037 §4, ADR-0038 §3)** — see Data Model Changes for exact SQL. Lands FIRST; must be
merged and applied (`python -m app.db.migrate`) before C5/C7 run against a real DB.

### C2 — `app/persistence/records.py` (MODIFY, foundation) — Python mirror of the widened CHECKs
**(traces R9, R10, R12; ADR-0037 §4, ADR-0038 §3)**

- `VALID_COST_TYPES` gains `"vendor_usage"`.
- `VALID_VENDOR_SLICES` gains `"customer_io"`, `"parallel_ai"`, `"e2b"`.
- `VENDOR_SAAS_SLICES` gains `"customer_io"`; new `VENDOR_USAGE_SLICES = ("parallel_ai","e2b")`.
- `__post_init__` gains a `cost_type == "vendor_usage"` branch requiring `vendor_slice in VENDOR_USAGE_SLICES`
  (mirroring the existing `llm` branch); the `vendor_saas` branch admits `customer_io`. **Grain:** no change
  — only `vendor_saas` carries the month-start assertion; `vendor_usage` (like the other day-grain
  categories) admits any calendar day for free (ADR-0031's grain model, verified against the live
  `__post_init__`).

### C3 — `sonic_source_adapters.py::SonicDB` (MODIFY, foundation) — three new read-only usage methods
**(traces R2, R4, R7, R13; ADR-0037 §2, ADR-0038 §2)**

All three follow the existing `get_org_meeting_ids`/`get_session_org_map` shape exactly: `self._conn.cursor()`
context manager, **parameterized** `cur.execute`, dict-comprehension return, **no** f-string identifier
interpolation (the `get_ingested_rows` anti-pattern is explicitly not repeated — none of these need a dynamic
identifier; all five Sonic tables are fixed `sonic.*` names). No new connection (R13, ADR-0001).

- `get_parallel_ai_task_counts(day_start: date, day_end: date) -> dict[str, int]` — `{org_id: count}` of
  billable Parallel.ai steps for `[day_start, day_end)`:
  ```sql
  SELECT t.org_id::text, COUNT(*)
  FROM sonic.task_step_updates s
  JOIN sonic.tasks t ON t.task_id = s.task_id           -- uuid = uuid (F-6)
  WHERE s.step_name IN ('brand_context','copy_context')
    AND s.step_status = 'completed'
    AND jsonb_exists(s.metadata, 'task_id')             -- prefer jsonb_exists() over `metadata ? 'task_id'`:
    AND s.step_timestamp >= %s AND s.step_timestamp < %s --   psycopg2 can mis-tokenize a bare `?` operator
  GROUP BY t.org_id
  ```
- `get_e2b_sandbox_histories(in_scope_org_ids: list[str]) -> dict[str, list]` — `{org_id: [sandbox_history
  arrays]}`, raw jsonb, for the in-scope orgs (filter `sandbox_history IS NOT NULL AND sandbox_history <>
  '[]'::jsonb`). **Returns raw entries; the uptime-clip math lives in C5, not here** — because the per-entry
  key shape is unconfirmed (F-4/DG-E2B-SHAPE), the parser must be a testable compute-layer concern sampled
  against real rows, not baked into an adapter SQL string. (Optimization deferred: a `chat_sessions`
  timestamp pre-filter to avoid a full scan cannot be written until the shape is confirmed.)
- `get_customer_io_email_deliveries(period_ym: str) -> dict[str, int]` — `{org_id: delivered_email_count}`
  for the calendar month `YYYY-MM`:
  ```sql
  SELECT n.org_id::text, COUNT(*)
  FROM sonic.notification_delivery d
  JOIN sonic.notification n ON n.id = d.notification_id  -- org_id lives on notification, not delivery
  WHERE d.channel = 'email' AND d.status = 'delivered'
    AND d.delivered_at >= %s AND d.delivered_at < (%s::date + interval '1 month')
  GROUP BY n.org_id
  ```

### C4 — Customer.io manual-bill plumbing (MODIFY, foundation)
**(traces R6; ADR-0038 §3)**

- `app/cli/manual_bill_total.py`: add `"customer_io"` to `VENDOR_SLICES` (line 42) — this also feeds the
  argparse `choices=` on `--vendor-slice` (line 139) and `validate_args`. No other CLI change; `_parse_period`
  already snaps to month-start, correct for a `vendor_saas` slice.
- `app/compute/manual_totals.py`: add `"customer_io"` to `VALID_VENDOR_SLICES` (line 22). (Cosmetic — this
  constant is dead per prior research — but kept consistent so no future reader trusts a stale list.)

### C5 — `app/compute/vendor_usage.py` (NEW) — Parallel.ai + E2B direct usage × rate
**(traces R1–R5, R9, R10, R11, R12; ADR-0037 §2/§3)**

Mirrors `vendor_saas.py`'s resolve/compute shape **minus** the manual-bill gate and the shared-pool
denominator (there is neither). Rates are module constants with a source comment:

```
PARALLEL_AI_RATE_USD       = Decimal("0.30")     # "ultra" tier; parallel.ai/pricing + docs, 2026-07-24
E2B_RATE_USD_PER_HOUR      = Decimal("0.1332")   # propel-ci 2vCPU/2048MiB template, e2b/build.prod.ts
VENDOR_USAGE_SLICES        = ("parallel_ai", "e2b")
```

- `resolve_parallel_ai_task_counts(sonic_db, in_scope_org_ids, day) -> (Dict[str,int], Optional[str])` —
  returns `({org_id: count}, source_unavailable_reason)`. Calls
  `sonic_db.get_parallel_ai_task_counts(day, day+1d)`; any Sonic read error → `({}, reason)` (blocks the
  slice, like `resolve_fathom_words`' global-unavailable path). An org with no rows is a real `0`.
- `resolve_e2b_uptime_hours(sonic_db, in_scope_org_ids, day) -> (Dict[str,Decimal], Optional[str])` — calls
  `get_e2b_sandbox_histories`, then computes per-org uptime via a **per-entry epoch-diff clipped to
  `[day_start, day_end)`** (R4): for each entry, `overlap = max(0, min(end, day_end) - max(start, day_start))`,
  where `start`/`end` are the entry's create/kill epochs and an entry with no kill (still alive) clips `end`
  to `day_end` (or `now` for the current day). Sum over entries/sessions, `/3600` → hours. A read error →
  `({}, reason)`; an **unparseable/unexpected entry shape** → `({}, reason)` (blocks — never a silent `0`,
  R5). The exact key names are resolved by DG-E2B-SHAPE before this is finalized.
- `compute_parallel_ai_slice(...)` / `compute_e2b_slice(...)` — build one `CostFactRecord`-shaped row per
  in-scope org (R5-excluded orgs dropped): `state='computed'`, `amount_usd = count × rate` /
  `uptime_hours × rate` (quantized to cents), `method='usage_x_published_rate'`,
  `proxy_metric='task_count'`/`'uptime_hours'`, `proxy_share=NULL`. When the resolve returned a
  `source_unavailable_reason`, every in-scope org's row for that slice is `state='blocked'` with that reason
  (per-slice independence: the other slice is unaffected). Zero usage → computed `$0.00`.
- `compute_vendor_usage_slices(sonic_db, period, in_scope_org_ids, run_id) -> List[CostFactRow]` — top-level
  entry (mirrors `compute_vendor_saas_slices` but takes no `conn`, no manual bill, no `org_allocated_*`):
  re-derives the domain-scoped in-scope set defensively (`org_scope.resolve_in_scope_org_ids`, like
  `vendor_saas`), resolves both usages, and returns both slices' rows. No `result_sink` /
  informational-org path (out of scope — ADR-0038 §4 posture applies here too; `internal_org_cost_fact`
  is not widened for `vendor_usage`).

R12/ADR-0011: this module RETURNS records; it never writes `cost_fact`. R13: imports only `sonic_source_
adapters` (the existing adapter), `org_scope`, stdlib — no direct DB-connection helper, no `cost_fact` write.

### C6 — `app/compute/orchestrator.py` (MODIFY) — register `vendor_usage`
**(traces R9, R10, R11, R12; ADR-0037 §1)** — lands WITH C5 (lockstep, see RK-3).

- `CATEGORY_SLICES["vendor_usage"] = ("parallel_ai","e2b")`; add `"vendor_usage"` to `DAILY_CATEGORIES` and
  therefore `ALL_CATEGORIES`.
- New `_vendor_usage_cell_producer(*, sonic_db, period, in_scope_org_ids, run_id)` — mirrors
  `_data_pipeline_cell_producer`'s shape (simplest existing example): calls
  `compute_vendor_usage_slices(...)` and maps its rows to `CostFactRecord(cost_type="vendor_usage",
  vendor_slice=..., ...)`. No `conn`, no `azure_provider`, no `pool_ruling` (none apply).
- New `CellSpec(name="vendor_usage", cost_type="vendor_usage", vendor_slices=("parallel_ai","e2b"),
  producer=...)` in `build_default_cells`, threading the already-present `sonic_db`/`period`/
  `in_scope_org_ids`/`run_id`. Filtered in/out by the `categories` subset exactly like every other cell —
  a day-run includes it, a month-run (`{vendor_saas}`) excludes it.
- `compute_allocated_so_far_excl_vendor` / `_for_month` are **NOT** modified (ADR-0039: `vendor_usage` does
  not feed HubSpot's denominator).

### C7 — `app/compute/vendor_saas.py` + orchestrator `vendor_saas` cell (MODIFY) — Customer.io slice
**(traces R6, R7, R10, R11, R12; ADR-0038 §2)** — lands WITH the `CATEGORY_SLICES['vendor_saas']`/CellSpec
change (lockstep, RK-3).

- `vendor_saas.py`: add `"customer_io"` to `VENDOR_SLICES` (line 94); new
  `resolve_customer_io_deliveries(sonic_db, in_scope_org_ids, period_ym) -> ({org_id: Decimal(count)},
  Optional[str])` (mirrors `resolve_fathom_words`: source-unavailable reason on read error; a `0` for an org
  with no deliveries is a real measured zero); new `compute_customer_io_slice(...)` wrapper mirroring
  `compute_fathom_slice` (`vendor_slice="customer_io"`, `method="delivered-email-share"`,
  `proxy_metric="delivered_emails"`). Wire both into `compute_vendor_saas_slices`: a
  `resolve_category_total(conn, "vendor_saas", "customer_io", period)` bill gate and a `compute_customer_io_
  slice(...)` appended to the returned `rows` list. The existing `result_sink` (informational path) is left
  as-is — it hardcodes fathom/notion/hubspot and does not read customer_io (ADR-0038 §4), so no break.
- `orchestrator.py`: `CATEGORY_SLICES["vendor_saas"] = ("fathom","notion","hubspot","customer_io")`; the
  `vendor_saas` `CellSpec.vendor_slices` gains `"customer_io"`. (These two must move with the producer
  change or `_assert_full_coverage` fails — RK-3.)

### C8 — `app/web/costs_api.py` + `app/web/org_render.py` (MODIFY, FRONTEND) — make the new costs visible
**(traces R6, R9, SC4; F-2)** — REQUIRED, not optional (F-2).

- `customer_io` (small): add `"customer_io"` to `costs_api.VENDOR_SLICES` (line 311). The `vendor_saas`
  composite (`_vendor_composite_cell`, line 849) then renders a fourth chip automatically; org_render's
  vendor_saas composite likewise. Verify no view assumes exactly three `vendor_saas` slices.
- `vendor_usage` (larger): add `"vendor_usage"` to `costs_api.DAY_GRAIN_COST_TYPES` (line 308) and thus
  `ALL_COST_TYPES` (line 318); add a local `VENDOR_USAGE_SLICES = ("parallel_ai","e2b")`; render
  `vendor_usage` as a 2-slice composite reusing the same `_vendor_composite_cell` machinery `llm` uses
  (`_build_org_period_categories`, the day-cell delta builders, KPI category sums). `vendor_usage` is a
  day-grain category, so it slots into the existing day-series/day-over-day path — no `vendor_saas`-style
  month-array special-casing. Confirm `compute_kpis` includes `vendor_usage` in the day-grain "total spend
  today" sum (it is day-grain, so it belongs with the other four, not with the month figure).
- Follow-up (flagged, not blocking): `app/web/gaps_render.py` — same month-label caveat spec 003 already
  logged for the daily categories applies to `vendor_usage`; out of this spec's committed scope.

---

## Data Model Changes

**(Cross-check against `DATABASE_SCHEMA.md` — source of truth, constitution rule 1; updated by C1's ticket.
ADR-0008 forward-only: one new migration `0015`, never editing 0001/0003/0012/0014.)**

New migration `app/db/migrations/0015_gap_vendor_slices_and_vendor_usage.sql` — app-owned datastore only
(no `sonic.*`/`SONIC_DATABASE_URL`; passes `test_no_migration_ddl_references_sonic_prod`); re-runnable via
the `DROP CONSTRAINT IF EXISTS` + re-`ADD` idiom `0012` established:

1. **`cost_fact` cost_type CHECK — admit `vendor_usage`** (widening; no `NOT VALID` — never rejects existing
   rows). The inline CHECK from `0003` is auto-named `cost_fact_cost_type_check` (the same auto-naming `0012`
   already relied on to drop `cost_fact_vendor_slice_check`):
   ```sql
   ALTER TABLE cost_fact DROP CONSTRAINT IF EXISTS cost_fact_cost_type_check;
   ALTER TABLE cost_fact ADD CONSTRAINT cost_fact_cost_type_check CHECK (
       cost_type IN ('llm','infra_storage','infra_shared','data_pipeline','vendor_saas','vendor_usage')
   );
   ```
2. **`cost_fact` vendor_slice value CHECK — admit the three new slices** (widening; no `NOT VALID`):
   ```sql
   ALTER TABLE cost_fact DROP CONSTRAINT IF EXISTS cost_fact_vendor_slice_check;
   ALTER TABLE cost_fact ADD CONSTRAINT cost_fact_vendor_slice_check CHECK (
       vendor_slice IN ('fathom','notion','hubspot','openai','anthropic',
                        'customer_io','parallel_ai','e2b')
   );
   ```
3. **`cost_fact` slice/cost-type match CASE — `customer_io` in the `vendor_saas` branch + a new
   `vendor_usage` branch.** Re-added `NOT VALID` (preserves ADR-0033's tolerance of legacy `llm` NULL-slice
   rows; the per-branch `IS NOT NULL AND IN (...)` form is kept for the same 3-valued-logic reason 0012
   documents):
   ```sql
   ALTER TABLE cost_fact DROP CONSTRAINT IF EXISTS cost_fact_vendor_slice_matches_cost_type;
   ALTER TABLE cost_fact ADD CONSTRAINT cost_fact_vendor_slice_matches_cost_type CHECK (
       CASE
           WHEN cost_type = 'vendor_saas'  THEN vendor_slice IS NOT NULL
               AND vendor_slice IN ('fathom','notion','hubspot','customer_io')
           WHEN cost_type = 'llm'          THEN vendor_slice IS NOT NULL
               AND vendor_slice IN ('openai','anthropic')
           WHEN cost_type = 'vendor_usage' THEN vendor_slice IS NOT NULL
               AND vendor_slice IN ('parallel_ai','e2b')
           ELSE vendor_slice IS NULL
       END
   ) NOT VALID;
   ```
4. **`manual_bill_total` vendor_slice value CHECK — admit `customer_io`** (widening; the auto-named
   `manual_bill_total_vendor_slice_check` from `0001`). The `manual_bill_total_vendor_slice_matches_cost_type`
   and month-start CHECKs are UNCHANGED — `customer_io` is a `vendor_saas` slice and satisfies both:
   ```sql
   ALTER TABLE manual_bill_total DROP CONSTRAINT IF EXISTS manual_bill_total_vendor_slice_check;
   ALTER TABLE manual_bill_total ADD CONSTRAINT manual_bill_total_vendor_slice_check CHECK (
       vendor_slice IN ('fathom','notion','hubspot','customer_io')
   );
   ```

**No new table, no unique-index change, no grain change.** `cost_fact`'s grain CHECK
(`cost_type <> 'vendor_saas' OR month-start`) already admits `vendor_usage` at any day (ADR-0031). The two
partial unique indexes already key on `(period[, vendor_slice])`, so `vendor_usage`/`customer_io` rows key
correctly with no redesign. **`internal_org_cost_fact` (0014) is deliberately NOT widened** — informational
figures for the new vendors are out of scope (ADR-0038 §4); leaving its CHECK narrow guarantees no
informational row for the new slices is ever written this round.

`records.py`'s Python mirror (C2) moves in lockstep with items 1–3. `DATABASE_SCHEMA.md` is updated for all
of the above before C1 closes.

---

## Integration Points

**(traces R9–R13)**

- **I1 — Daily sweep, no new cadence:** `vendor_usage` is added to `DAILY_CATEGORIES`, so the existing
  `_production_daily_produce_records_factory` (`categories = set(DAILY_CATEGORIES)`) picks it up with no new
  scheduler/lock/timer. `vendor_usage` needs `sonic_db` (already constructed and passed to
  `build_default_cells`) and no `azure_provider`. Customer.io rides the existing monthly `vendor_saas` sweep.
- **I2 — Per-slice isolation (R10):** `parallel_ai` and `e2b` failures are independent (different Sonic
  reads); each is a separate `source_unavailable_reason` inside one producer, and `run_cells`' try/except
  additionally isolates the whole `vendor_usage` cell from the other four day categories. `customer_io`
  rides `_compute_pool`'s existing per-slice isolation.
- **I3 — Sole `cost_fact` writer (R12):** both compute modules return `CostFactRecord`s; `run_job` persists
  via `upsert_cost_facts`. No new `INSERT INTO cost_fact` site.
- **I4 — Idempotency (R10):** day/month rows ride the existing ON-CONFLICT upsert (period + slice in the
  key); a re-run of a day/month overwrites in place (day-to-date recompute for `vendor_usage`,
  month-to-date for `customer_io`).
- **I5 — Sonic prod boundary (R13, ADR-0001):** three new read-only, parameterized `SonicDB` methods on the
  existing adapter/connection — a new **read footprint** (five tables not previously touched), but **no new
  connection** and no new DSN path. db-safety-auditor gate required (see §Sonic boundary).
- **I6 — HubSpot denominator (ADR-0039):** `vendor_usage` does not feed it; `compute_allocated_so_far_*`
  untouched — the reason the `vendor_usage` and Customer.io tickets stay on disjoint compute paths.

---

## Risks & Mitigations

- **RK-1 — E2B `sandbox_history` shape unconfirmed (F-4).** Guessing the key names risks a silently-wrong
  uptime (and therefore wrong dollars). *Mitigation:* hard build-gate DG-E2B-SHAPE — sample real rows via
  the read-only Sonic connection and record the confirmed shape before finalizing the parser; an
  unparseable shape blocks, never fabricates `$0.00` (R5); C5's clip math is unit-tested against the
  confirmed sample.
- **RK-2 — Invisible-on-dashboard if C8 is skipped (F-2).** *Mitigation:* C8 is a committed ticket (SC4),
  not optional; AV1 explicitly verifies the new figures render, not merely that `cost_fact` has rows.
- **RK-3 — Coverage-invariant lockstep (F-3).** Registering a `CellSpec`/`CATEGORY_SLICES` slice **ahead** of
  its producer makes `_assert_full_coverage` (or `sc2_coverage`) fail — exactly the RK-D5 trap spec 003 hit.
  *Mitigation:* the foundation ticket (C1–C4) does NOT touch `CATEGORY_SLICES`/`CellSpec`/producers; each
  feature ticket lands its slice registration and its producer together, in one worktree.
- **RK-4 — Customer.io proxy is near-degenerate (F-5, 162 rows total).** The allocation is honest but
  low-confidence. *Mitigation:* recorded in ADR-0038; recommend user-facing copy noting the message-send
  proxy is thin; do not present it with the same confidence as Fathom/Notion. Not a blocker (sponsor
  confirmed the mechanism).
- **RK-5 — Rate assumptions are flat and template/tier-specific (R1/R3).** `$0.30` assumes every counted
  step is an "ultra"-tier task; `$0.1332` assumes every counted uptime hour is on the `propel-ci`
  2vCPU/2048MiB template. If Sonic runs mixed tiers/templates, a flat rate is wrong. *Mitigation:* rates are
  single-source module constants with a provenance comment; flagged as an assumption to re-confirm if
  Sonic's tier/template mix changes; a future refinement could read per-entry template specs from
  `sandbox_history` if present.
- **RK-6 — `metadata ? 'task_id'` operator vs psycopg2 placeholder parsing (C3).** A bare `?` can be
  mis-tokenized. *Mitigation:* use `jsonb_exists(metadata, 'task_id')` (semantically identical, no `?`).
- **RK-7 — Parallel.ai counts steps, not tasks (F-6).** If the sponsor intended per-*task* (not per-*step*)
  billing, the figure would double-count tasks with both context steps. *Mitigation:* taken verbatim as
  approved; AV1 confirms the arithmetic against a hand-counted sample so the semantics are validated, not
  assumed — surfaced here so a mismatch is caught at verification, not in production.

---

## Explicit Non-Approach

- **Rejected: putting Parallel.ai/E2B into `vendor_saas`.** `vendor_saas` is manual-bill-gated (would block
  them absent a fake bill) and a permanent month-grain carve-out (ADR-0031); daily usage×rate vendors there
  would contradict that ADR (ADR-0037 option B).
- **Rejected: putting Customer.io into `vendor_usage`.** No confirmed per-message rate exists → it cannot be
  a direct usage×rate figure; it must ride manual-bill × share (ADR-0038).
- **Rejected: two separate cost_types `parallel_ai` + `e2b`** (ADR-0037 option A′). Less read-layer work now
  but proliferates cost_types and loses the "metered usage" grouping/extensibility; the composite reuses
  generalized machinery, so A's one-time wiring cost is small.
- **Rejected: a proxy-share split for Parallel.ai/E2B.** They have a directly computable per-org dollar
  figure; a share would be strictly less accurate and needs a denominator that doesn't exist.
- **Rejected: distinct-`recipient_user_id` as the Customer.io proxy.** Message-send cost scales with sends,
  not distinct recipients; distinct-count also drops NULL-recipient rows (ADR-0038 §2).
- **Rejected: fabricating `$0.00` when a Sonic read fails or the E2B shape is unparseable.** That is exactly
  SC2's forbidden fabrication — such cases block with a reason (R5/R10).
- **Rejected: feeding `vendor_usage` into HubSpot's spend-share denominator this round** (ADR-0039) —
  couples the ticket to the cross-grain month-to-date read and expands the unmeasurable surface; a small,
  documented approximation instead.
- **Rejected: computing informational (org 65/780) figures for the new vendors.** Out of scope;
  `internal_org_cost_fact` is left narrow so no such row can be written (ADR-0038 §4).

---

## Decision Gates

### DG-E2B-SHAPE — What is the real `sonic.chat_sessions.sandbox_history` per-entry JSON shape? · Type: HARD build-gate (live sample) · Status: OPEN
- Traces to: R4, R5; plan F-4, C5, RK-1.
- Question: the per-entry keys (create/kill epoch fields, action/timestamp/sandbox_id naming, how a kill is
  recorded as an in-place mutation) are unconfirmed — no sample rows or shape doc exist in the repo.
- **Required resolution (before C5's E2B parser is finalized):** backend-developer samples real
  `sandbox_history` rows via the **read-only** Sonic connection (`SonicDB.get_e2b_sandbox_histories`
  against real data, or a direct read-only query), records the confirmed shape + a real sample in
  `vendor_usage.py` (mirroring how `langfuse_vendor_share.py` recorded its DG-LLM-A2 probe), and builds the
  clip math against it. If the shape cannot support per-entry create/kill epochs at all, **STOP and
  escalate** — R3/R4 as specified cannot be built, and the spec needs revision (do not guess a shape).

### DG-PARALLEL-METRIC — Does the approved step-count metric match billing intent? · Type: verification (confirm-the-default) · Status: OPEN
- Traces to: R1, R2; plan F-6, RK-7.
- Question: the metric counts `brand_context` + `copy_context` steps (2 per task with both). Confirm with a
  hand-counted real sample that `count × $0.30` matches intended Parallel.ai billing (each context step = one
  ultra task call). Not a build-blocker; a sign-off check on AV1. If it double-counts, the spec's SQL needs
  a sponsor correction — surfaced, not silently accepted.

---

## Hardcoded-list lockstep (F-3) — every enforced copy, assigned to a ticket

| Site | `customer_io` | `parallel_ai`/`e2b` + `vendor_usage` | Ticket |
|---|---|---|---|
| `cost_fact` cost_type CHECK (0003→0015) | — | add `vendor_usage` | T1 |
| `cost_fact` vendor_slice value CHECK (0012→0015) | add | add both | T1 |
| `cost_fact` slice/cost-type match CASE (0012→0015) | add to `vendor_saas` branch | add `vendor_usage` branch | T1 |
| `manual_bill_total` vendor_slice CHECK (0001→0015) | add | — (no manual bill) | T1 |
| `records.py` `VALID_COST_TYPES` | — | add `vendor_usage` | T1 |
| `records.py` `VALID_VENDOR_SLICES` / `VENDOR_SAAS_SLICES` / new `VENDOR_USAGE_SLICES` + `__post_init__` | add | add both | T1 |
| `manual_bill_total.py` CLI `VENDOR_SLICES` (+argparse choices) | add | — | T1 |
| `manual_totals.py` `VALID_VENDOR_SLICES` (cosmetic) | add | — | T1 |
| `vendor_saas.py` `VENDOR_SLICES` (line 94) | add | — | T1 |
| `orchestrator.py` `CATEGORY_SLICES` + CellSpec + producer | `vendor_saas` slice (lockstep w/ producer) → T3 | `vendor_usage` key + `DAILY_CATEGORIES` + CellSpec + producer → T2 | T2 / T3 |
| `costs_api.py` `VENDOR_SLICES` (line 311) | add → T4 | — | T4 |
| `costs_api.py` `DAY_GRAIN_COST_TYPES`/`ALL_COST_TYPES` (308/318) + `vendor_usage` composite | — | add `vendor_usage` → T4 | T4 |
| `app/verification/sc2_coverage.py` category list (if it has its own copy) | verify covers `customer_io` | verify covers `vendor_usage` | T5 verifies |
| `allocation_rule` CHECK (0005) | **NOT touched** — off the write path (same as it was left un-widened for openai/anthropic; `llm` ships fine) | **NOT touched** | — |
| `internal_org_cost_fact` CHECK (0014) | **NOT touched** — informational out of scope (ADR-0038 §4) | **NOT touched** | — |

The three `CATEGORY_SLICES`/CellSpec rows are the only ones that MUST move in lockstep with their producer
(RK-3); everything in T1 is inert plumbing that admits-but-does-not-require the new values, so T1 landing
before T2/T3 breaks nothing.

---

## Sonic prod DB boundary determination (R13, ADR-0001) — is a db-safety-auditor gate required?

**Answer: YES — required.** Unlike spec 003 (which added no new Sonic reads), this spec adds **three new
read-only queries against five Sonic tables not previously touched** (`task_step_updates`, `tasks`,
`chat_sessions`, `notification`, `notification_delivery`). No new **connection** is introduced (all three
methods hang off the existing read-only-enforced `SonicDB` adapter), but the read footprint grows, so the
constitution-rule-3 "no actor verifies its own work" precedent (002 AV1) applies: db-safety-auditor confirms
the three methods are (a) SELECT-only, (b) parameterized with no f-string identifier interpolation (the
`get_ingested_rows` anti-pattern is not repeated), (c) routed through the single `SonicDB`/`worker.db.sonic`
choke point with no second DSN path, and (d) that `INSERT INTO cost_fact` still resolves to exactly one
module on the new paths (ADR-0011). Carried on ticket T5 (AV1).

---

## Requirement Traceability

| Requirement (spec 004) | Addressed by |
|---|---|
| R1 Parallel.ai = task_count × $0.30 | C5 (`compute_parallel_ai_slice`, rate constant); ADR-0037 §2 |
| R2 task_count SQL (steps, completed, uuid join) | C3 (`get_parallel_ai_task_counts`); F-6; C5 |
| R3 E2B = uptime_hours × $0.1332 | C5 (`compute_e2b_slice`, rate constant); ADR-0037 §2 |
| R4 uptime from sandbox_history, clipped per day | C3 (raw read) + C5 (clip math); DG-E2B-SHAPE |
| R5 unconfirmed shape → block, never $0.00 | DG-E2B-SHAPE; C5 (unparseable→blocked); RK-1 |
| R6 Customer.io = 4th vendor_saas slice, manual bill | C1/C4/C7; ADR-0038 §1/§3 |
| R7 proxy = delivered-email count | C3 (`get_customer_io_email_deliveries`); C7; ADR-0038 §2 |
| R8 profile-count half out of scope | Non-Approach; ADR-0038 (message-send only) |
| R9 new `vendor_usage` cost_type, 2 slices, 1 cell | C1/C2/C6; ADR-0037 §1 |
| R10 computed-xor-blocked, per-slice independent, $0.00-is-real | C5 (honesty model); I2; ADR-0037 §3; SC2 |
| R11 org 65/780 excluded | C5/C7 (`org_scope`/`EXCLUDED_ORG_IDS`); ADR-0027 |
| R12 orchestrator sole cost_fact writer | I3; C5/C6/C7 return records; ADR-0011 |
| R13 no new Sonic connection; read-only, parameterized | C3; I5; §Sonic boundary (YES gate) |
| R14 Gemini/Axiom/CIO-profiles out of scope | spec Non-Goals; not built |
| SC4 new figures VISIBLE on dashboard | C8 (mandatory); F-2; RK-2 |
