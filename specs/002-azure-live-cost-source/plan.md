# Plan: Azure Live Cost Source — Automated Pipeline Integration

Owner: architect · Status: DRAFT — traces spec.md (002, DRAFT pending sponsor sign-off), the
constitution, and 001's spec.md / plan.md / ADR-0001, 0003, 0004, 0009, 0011, 0012, 0026.

This plan is written against the **live tree**, read this pass (not inherited line numbers): the
orchestrator, the two pool-compute modules, the persistence write path, the source-adapter
contract, `worker/config.py`, `poc_azure_cost_usage.py`'s two real entry points, and the gaps
view. Every design decision below cites the concrete file/function it composes with.

Up front, three findings that materially change the naive reading of the spec — stated plainly
because they block a sound design if missed:

- **F-A. R2's mapping table is not exhaustive over what `build_live_report` actually emits.**
  The POC prices **Static Web Apps** (`Microsoft.Web/staticSites`) and **Log Analytics
  workspaces** (`Microsoft.OperationalInsights/workspaces`) as real, non-`unavailable` lines
  (confirmed in `poc_azure_cost_usage.py` `calc_static_web_app_lines` / `calc_log_analytics_line`
  and in `build_mock_report`). Neither appears in R2's three-bucket table. A resource-type map
  that only enumerates R2's listed types would **silently drop these priced lines from all three
  buckets** — failing R2's own test ("no line double-counted or dropped from all three") and
  reintroducing the exact silent-loss defect the project exists to kill. This plan closes the gap
  (route both to `infra_shared`) and makes any unmapped priced line **fail loud**, not vanish.
  It is flagged as a **decision gate** (DG-AZ-MAP) because the placement is a product call.

- **F-B. The Airbyte compute is AKS, and by resource *type* alone it lands in `infra_shared`, not
  `data_pipeline`.** Verified against the POC's own discovery code and its mock inventory (which
  the module docstring states mirrors the real, live-tested 2026-07-20 subscription): Airbyte runs
  as AKS cluster `airbyte-cluster-2` in resource group `airbyte`, node pool in the managed node
  RG `MC_airbyte_airbyte-cluster-2_eastus`. R2's flagged Airbyte question is real. This plan
  applies a **resource-group-name override** routing those two RGs to `data_pipeline`, and flags
  it as a decision gate (DG-AZ-AIRBYTE). *(I could not run a live ARM query — no `AZURE_*`
  credentials exist in this environment — so this is verified against the POC's discovery logic +
  its live-mirroring mock, not a fresh subscription call. Confirm against the live RG inventory at
  sign-off.)*

- **F-C. The integration seam is the pool *numerator* (`bill_state`), and it is tiny.** Today
  `infra_storage`/`infra_shared`/`data_pipeline` split a **manual monthly total** across orgs by a
  proxy metric (byte-share / row-count-share). The Azure feature replaces **only where that total
  comes from** — the per-org proxy math is untouched (a Non-Goal in 002). This makes the change
  surgical: swap the `bill_state` source, extend it to carry a "numerator incomplete" flag for R5,
  persist per-resource detail for R6. Nothing else in the allocation pipeline moves.

---

## Architecture Overview

**(traces R1, R2, R3, R4, R7, R11, R13)**

The Azure feed enters the pipeline at exactly one seam and rides every existing mechanism from
there. Data flow for one scheduled 6-hour tick (`worker/scheduler.py` → `run_sweep` →
`app.persistence.job_run.run_job` → `app.compute.orchestrator.run_orchestrator`):

```
run_orchestrator(period, run_id, conn, sonic_db, azure_provider=AzureBucketReportProvider(...))
  └─ build_default_cells(...) wires the same 5 CellSpecs as today; the 3 infra/pipeline
     producers now read their pool numerator from azure_provider instead of manual_totals
        ├─ infra_storage  producer ─┐
        ├─ infra_shared   producer ─┼─ all call azure_provider.bill_state_for(period, bucket)
        └─ data_pipeline  producer ─┘   (ONE build_live_report per run, memoized)
  └─ run_cells(...) — UNCHANGED per-cell isolation (R7 rides this exactly like a missing
     Fathom/Notion key rides it today)
  └─ OrchestratorResult.records ──> app.persistence.cost_fact.upsert_cost_facts (SOLE writer, R11/R13)
  └─ azure_detail_sink ──> app.persistence.azure_cost_line.replace_period_lines (R6 detail)
```

- **The single new source module** (`app/compute/azure_infra_cost.py`) calls
  `poc_azure_cost_usage.build_live_report(subscription_id, period, resource_groups)` **as-is** — it
  does not touch the POC's pricing/discovery/honesty logic. Its entire job is: call once per run,
  then **map → exclude → aggregate** the `UsageCostReport.to_dict()["lines"]` into three bucket
  subtotals plus a per-resource detail list.
- **The orchestrator, writing through `persistence/cost_fact.py`, stays the sole `cost_fact`
  writer** (ADR-0011, R11). The Azure module returns data structures; it never writes `cost_fact`.
- **Per-category failure isolation is reused verbatim** (R7): the provider raises at
  construction/first-use if `AZURE_SUBSCRIPTION_ID` is absent (or at report time on an Azure API
  failure), each of the three producers hits that raise inside `run_cells`'s existing
  `except Exception` boundary, and all three buckets render Blocked with a stated reason — exactly
  as a missing `FATHOM_API_KEY`/`NOTION_API_KEY` does today.
- **Idempotency is inherited, not rebuilt** (R13): the records go through the same
  `upsert_cost_facts` ON-CONFLICT upsert (verified in `app/persistence/cost_fact.py`); the detail
  table is written delete-by-period-then-insert inside the same `run_job` transaction.

---

## Component Breakdown

### C1 — `app/compute/azure_infra_cost.py` (NEW) — the Azure source + bucket aggregator
**(traces R2, R3, R4, R7, R8, R9, R12)**

Placement rationale: this is a category **producer's input source**, tightly coupled to the
compute layer and wired via the orchestrator — `app/compute/` is where category producers live
(`vendor_saas.py` similarly contains both its source-join and its compute). It is deliberately
**not** forced into `sonic_source_adapters.py`'s per-org proxy base (spec Dependencies item 8:
"a new shape … not something to force into the existing adapter base class").

Public shape (signatures the tasks build against):

```python
from decimal import Decimal
from typing import Callable, Optional
from dataclasses import dataclass
from datetime import date

from sonic_source_adapters import MissingCredentialError  # reuse the exact adapter contract (R7)

BUCKETS = ("infra_storage", "infra_shared", "data_pipeline")

class UnmappedAzureLineError(Exception):
    """A priced (non-unavailable) line whose resource_type is neither mapped to a bucket
    nor R3-excluded. Never silently dropped — raised so the three buckets Block loudly."""

class AzureReportError(Exception):
    """build_live_report itself failed (auth/API/HTTP). Distinct from MissingCredentialError."""

@dataclass(frozen=True)
class AzureLineDetail:
    bucket: Optional[str]        # bucket name, or None for an R3-excluded (OpenAI) line
    resource_name: str
    resource_group: str
    resource_type: str
    category: str
    method: str                  # "computed"|"approximate"|"assumed"|"unavailable"
    amount_usd: Optional[Decimal]  # None iff method == "unavailable" (mirrors POC's None)
    note: str

@dataclass(frozen=True)
class BucketBillState:
    """Extended pool numerator handed to the compute modules in place of the manual 2-tuple."""
    outcome: str                 # "computed" | "blocked"
    amount_usd: Optional[Decimal]  # sum of non-unavailable lines; None iff blocked
    numerator_degraded: bool     # True iff >=1 unavailable line was excluded (R5)
    excluded_line_count: int
    note: Optional[str]          # blocked reason, or the degraded caveat text

def classify_line(resource_type: str, category: str, resource_group: str) -> Optional[str]:
    """Return one of BUCKETS, or None if the line is R3-excluded (Azure OpenAI / Agents).
    Raise UnmappedAzureLineError for a priced line of an unrecognized resource_type."""

class AzureInfraCostSource:
    def __init__(self, subscription_id: str, resource_groups: Optional[list[str]]):
        if not subscription_id:
            raise MissingCredentialError("AZURE_SUBSCRIPTION_ID not set …")  # R7, at construction
        ...
    def build(self, period_ym: str):  # returns poc's UsageCostReport, via build_live_report AS-IS

class AzureBucketReportProvider:
    """Per-run, memoizing wrapper. Cheap to construct (no I/O). The single build_live_report
    call happens lazily on first bill_state_for()/resource_detail() and is cached for the run."""
    def __init__(self, *,
                 subscription_id_getter: Callable[[], str],
                 resource_groups_getter: Callable[[], Optional[list[str]]],
                 report_builder: Callable[[str, str, Optional[list[str]]], object] = None):
        ...
    def bill_state_for(self, period: date, bucket: str) -> BucketBillState:
        # raises MissingCredentialError (creds absent) or AzureReportError (API failed);
        # the memoized failure is re-raised on subsequent calls without re-hitting Azure.
    def resource_detail(self, period: date) -> list[AzureLineDetail]:
```

**Mapping/aggregation algorithm** (the heart of R2/R3/R4):
1. Call `build_live_report(subscription_id, period_ym, resource_groups)` once (R8:
   `resource_groups=None` ⇒ whole subscription).
2. For each line in `report.to_dict()["lines"]`, `classify_line(resource_type, category,
   resource_group)`:
   - Airbyte RG override first (F-B / R2 note): `resource_group.lower() == "airbyte"` **or**
     `resource_group.lower().startswith("mc_airbyte")` ⇒ `data_pipeline`.
   - Else by resource_type per the table below.
   - `Microsoft.CognitiveServices/accounts` ⇒ `None` (R3 exclude — never summed).
   - Unknown priced type ⇒ `UnmappedAzureLineError`.
3. Per bucket: `amount_usd = sum(line.amount_usd for non-unavailable lines)` (R4 — mirrors the
   POC's own `known_total`, which excludes `None`/`unavailable`); `excluded_line_count = count of
   unavailable lines`; `numerator_degraded = excluded_line_count > 0` (R5).
4. Bucket outcome: `computed` with that amount (even $0.00 when all lines were unavailable — a
   loudly-caveated zero, see D3 below), unless the whole report is a discovery anomaly (D4).
5. `resource_detail(period)` returns every mapped line (bucket set) plus the R3-excluded lines
   (bucket=None), for R6 persistence and audit.

**Resource → bucket map** (confirmed/refined against `build_live_report`'s emitters):

| Azure resource type (POC constant) | Category label(s) emitted | Bucket |
|---|---|---|
| `Microsoft.DBforPostgreSQL/flexibleServers` — storage line | `PostgreSQL Flexible Server -- storage` | `infra_storage` |
| `Microsoft.Storage/storageAccounts` | `Storage account -- Blob capacity*` / `-- transactions*` | `infra_storage` |
| `Microsoft.DBforPostgreSQL/flexibleServers` — compute line | `PostgreSQL Flexible Server -- compute` | `infra_shared` |
| `Microsoft.Cache/redis`, `Microsoft.Cache/redisEnterprise` | `Redis (time-based)` | `infra_shared` |
| `Microsoft.Web/serverfarms` | `App Service Plan` | `infra_shared` |
| `Microsoft.Web/sites` | `Function App …` | `infra_shared` |
| `Microsoft.App/containerApps` | `Container App -- vCPU/GiB-seconds` | `infra_shared` |
| `Microsoft.Compute/virtualMachines` | `Virtual Machine` | `infra_shared` |
| `Microsoft.Compute/virtualMachineScaleSets(/virtualMachines)` | `AKS node pool VM (…)` (+ discovery-failure lines) | `infra_shared` |
| `Microsoft.ContainerService/managedClusters` | `AKS control plane` | `infra_shared` |
| **`Microsoft.Web/staticSites`** *(F-A, not in R2)* | `Static Web App -- tier` / `-- bandwidth overage` | `infra_shared` |
| **`Microsoft.OperationalInsights/workspaces`** *(F-A, not in R2)* | `Log Analytics -- data ingestion` | `infra_shared` |
| `Microsoft.Databricks/workspaces` | `Azure Databricks -- DBU consumption` | `data_pipeline` |
| **Airbyte override** — RG `airbyte` / `MC_airbyte*` *(F-B)* | (any of the AKS labels above) | `data_pipeline` |
| `Microsoft.CognitiveServices/accounts` | `Azure OpenAI …` / `-- Agents …` | **EXCLUDED (R3)** |

PostgreSQL is the only type split across two buckets; the split is by category-substring
(`"storage"` vs `"compute"`), which the POC guarantees are the only two suffixes it emits for that
type. Databricks always renders `unavailable` (R9) so it contributes $0 to `data_pipeline`'s
known total and sets `numerator_degraded=True`.

**R12 evidence (stated, not assumed):** `grep` of `poc_azure_cost_usage.py` for
`worker.db.sonic` / `open_sonic_connection` / `sonic_connection` / `SONIC_DATABASE` / `psycopg2`
returns **zero matches** (run this pass). This module's imports are limited to
`poc_azure_cost_usage` (the two entry points), `sonic_source_adapters.MissingCredentialError`,
`worker.config` getters, `app.persistence.records`/`decimal`/`dataclasses` — none is the Sonic
connection helper. Note the reuse of `MissingCredentialError` is import-safe: in
`sonic_source_adapters.py` the `from worker.db.sonic import open_sonic_connection` is a
**function-local import inside `SonicDB.__init__`**, not a module-level import, so
`from sonic_source_adapters import MissingCredentialError` does **not** transitively load the Sonic
connection module. A QA/audit AC greps the new module to confirm this holds as built.

### C2 — `worker/config.py` (MODIFY) — seven new getters + a typed missing-credential error
**(traces R7, R8, R12)**

Following the module's existing pattern exactly (raise-on-missing for required, default-fallback
for optional — cf. `get_sonic_dsn` raises `MissingSonicCredentialError`; `get_statement_timeout_ms`
falls back):

- `class MissingAzureCredentialError(RuntimeError)` — mirrors `MissingSonicCredentialError`.
- `get_azure_subscription_id() -> str` — **required**; raises `MissingAzureCredentialError` if
  unset (the POC "refuses to guess a subscription id").
- `get_azure_tenant_id()`, `get_azure_client_id()`, `get_azure_client_secret()` — **optional**
  (service-principal group; `DefaultAzureCredential` falls back to `az login`), each default `""`.
- `get_azure_resource_group_filter() -> Optional[list[str]]` — **optional**; parses
  `AZURE_RESOURCE_GROUP_FILTER` (comma-separated) to a list, else `None`. Per R8 the automated
  worker leaves this unset ⇒ whole-subscription scan. Provided for parity with the POC and for
  faster ops iteration only.
- `get_databricks_host()`, `get_databricks_token()` — **optional** pair, default `""`. Present so
  the getters exist, but R9 keeps DBU→$ out of scope; unset ⇒ Databricks stays `unavailable`.

Only `AZURE_SUBSCRIPTION_ID` gates construction. The SP-credential trio being absent is **not** a
construction failure (the POC would try `az login`); in the unattended worker its absence surfaces
as an `AzureAuthError` at report time, which C1 wraps as `AzureReportError` ⇒ the three buckets
Block (R7-adjacent — a real source error, honestly surfaced, not a silent $0).

### C3 — `app/compute/orchestrator.py` (MODIFY) — wire the Azure numerator + detail sink
**(traces R1, R4, R7, R11, R13)**

- `build_default_cells(...)` and `run_orchestrator(...)` gain an optional
  `azure_provider: Optional[AzureBucketReportProvider] = None` and an
  `azure_detail_sink: Optional[Dict[str, object]] = None` (the latter mirrors the existing
  `llm_result_sink` mechanism exactly).
- `_storage_shared_infra_cell_producer` and `_data_pipeline_cell_producer` pass the Azure-derived
  `BucketBillState` (via `azure_provider.bill_state_for(period, cost_type)`) down to their compute
  entry points instead of the manual `_bill_state_for`. They do **not** catch a provider raise;
  `run_cells`'s existing `except Exception` converts it to Blocked cells for exactly that
  producer's owned cells — the R7 mechanism, unchanged.
- One provider instance is shared by all three producers, so `build_live_report` runs **once per
  run** (memoized in the provider), not three times. Because the three producers each independently
  call the provider, a missing-credential raise blocks all three independently — the isolation
  contract R7 requires — while a success is computed once.
- On the first successful report, the provider populates `azure_detail_sink["azure_lines"]` with
  the `list[AzureLineDetail]`. `run_orchestrator`, when a real `conn` is supplied, persists it via
  C5 inside the run transaction — modeled on the existing `_persist_llm_unattributed_and_note`
  path (same isolation: a persistence failure is caught, `conn.rollback()`, recorded in
  `cell_errors["azure_detail_persistence"]`, never flips the already-correct cost_fact records).
- `worker/scheduler.py::default_produce_records_factory` passes a fresh `AzureBucketReportProvider`
  per run (via `orchestrator_kwargs`), matching the "fresh producer per run" contract.

### C4 — `app/compute/storage_shared_infra.py` + `app/compute/data_pipeline.py` (MODIFY) — accept the injected numerator, extend `pool_degraded` for R5
**(traces R2, R4, R5, R9)**

Minimal, surgical change — the per-org proxy math (byte-share / row-count-share) is **untouched**:

- `compute_storage_and_shared_infra(...)` and `compute_data_pipeline_for_period(...)` accept an
  optional injected `BucketBillState` per bucket (e.g. `storage_bill_state=`, `shared_bill_state=`,
  `pipeline_bill_state=`). When supplied (the Azure path), it is used **in place of** the internal
  manual `_bill_state_for`. The manual `_bill_state_for` remains in the module (used by tests and
  potential future override) but is no longer the source for these three in production.
- `_compute_pool` reads `bill_state` as a `BucketBillState` (a `BucketBillState.from_manual(2tuple)`
  adapter keeps the manual/test path working with `numerator_degraded=False`) and changes exactly
  one line: `degraded = bool(unmeasurable_ids) or bill_state.numerator_degraded`. That makes
  **every in-scope org's computed cell** in a bucket carry `pool_degraded=true` when the Azure
  numerator excluded ≥1 unavailable line (R5) — independently of whether any org's proxy metric
  (the denominator) was unmeasurable. This is the numerator-side trigger ADR-0030 records as an
  extension of ADR-0004/0009.
- The degraded caveat text (`BucketBillState.note`) states the excluded-line count and that the
  shown total may understate real spend (R5), and is surfaced by C6 in the gaps view naming the
  specific resources (R6).

### C5 — `app/persistence/azure_cost_line.py` (NEW) + `app/db/migrations/0011_azure_cost_line.sql` (NEW) — R6 per-resource detail
**(traces R6, R11, R13)** — see Data Model Changes for the schema.

- `replace_period_lines(conn, run_id, period, lines: list[AzureLineDetail]) -> None` — deletes the
  period's rows then inserts the current run's lines, inside the caller's transaction (no commit —
  matching `upsert_cost_facts`'s "caller controls the transaction boundary"). Delete-then-insert
  makes a re-run idempotent (R13): a resource that vanished this period leaves no stale row, and
  the row count for a period never grows across re-runs.
- This is **not** a second `cost_fact` writer (ADR-0011 untouched): `azure_cost_line` is a distinct
  auxiliary table, written the same way `unattributed_llm`/the RK6 note are written from
  `run_orchestrator` — a documented, existing pattern, not a new one.

### C6 — `app/web/costs_api.py` + `app/web/gaps_render.py` (MODIFY, FRONTEND) — surface Azure detail in the gaps view
**(traces R6, R5)**

Today `fetch_gaps_response` (W2) returns `blocked_by_reason` + `pool_degraded` entries keyed by
(org, cost_type, period); `gaps_render.py` renders them but has **no per-resource detail**. R6
needs the degraded/blocked Azure bucket to name the specific resource(s)/reason(s).

- `costs_api.fetch_gaps_response` gains a per-period read of `azure_cost_line` (rows for the
  degraded/blocked Azure buckets in the period), attached to the payload as
  `azure_detail_by_bucket` (a structured list, JSON-parity per R18-style discipline — never
  markup-only).
- `gaps_render.render_gaps_body` renders, under each degraded/blocked Azure-sourced bucket, the
  specific `unavailable` resource lines (name, RG, note) that were excluded — so a human sees
  "`data_pipeline` degraded: 1 line excluded — (Databricks workspace) / DATABRICKS_TOKEN not set",
  not merely "degraded" (R6's test). It reuses the existing degraded-section styling; this is
  additive, presentation-only, and issues no new compute.
- Scope split: this is the **only** frontend-developer ticket in this feature (it touches
  `app/web/*` HTML/JSON rendering). Everything else is backend.

---

## Data Model Changes

**(Cross-check against `DATABASE_SCHEMA.md` — that file is the source of truth (constitution rule
1); this migration and table MUST be reflected there by the architect as part of C5's ticket.)**

**New migration `app/db/migrations/0011_azure_cost_line.sql`** (auto-applied — the runner globs
`*.sql` in filename order and 0011 is not in `HELD_OUT_MIGRATIONS`; verified in `app/db/migrate.py`):

```sql
CREATE TABLE IF NOT EXISTS azure_cost_line (
    id             BIGSERIAL PRIMARY KEY,
    run_id         BIGINT REFERENCES job_run (id),
    period         DATE NOT NULL CHECK (period = date_trunc('month', period)::date),  -- ADR-0003
    bucket         TEXT NOT NULL CHECK (bucket IN ('infra_storage','infra_shared','data_pipeline')),
    resource_name  TEXT NOT NULL,
    resource_group TEXT NOT NULL,
    resource_type  TEXT NOT NULL,
    category       TEXT NOT NULL,
    method         TEXT NOT NULL CHECK (method IN ('computed','approximate','assumed','unavailable')),
    amount_usd     NUMERIC(14, 4),   -- 4dp: mirrors the POC's per-line precision, not cost_fact's 2dp
    CONSTRAINT azure_cost_line_unavailable_amount_null CHECK (
        (method = 'unavailable') = (amount_usd IS NULL)   -- mirrors the POC's None-iff-unavailable
    ),
    note           TEXT NOT NULL DEFAULT '',
    computed_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_azure_cost_line_period_bucket ON azure_cost_line (period, bucket);
```

Why a new table and not existing storage (decision, with the alternatives rejected):
- **Not `cost_fact.blocked_reason`:** a degraded cell is `state='computed'`, and the
  `cost_fact_blocked_reason_null` CHECK forbids a reason on a computed row — so there is literally
  nowhere on a computed-degraded cell to record "which resources were excluded." Also `cost_fact`
  is per-org (13 rows/bucket); the Azure detail is per-period-per-resource. Wrong grain, wrong
  column.
- **Not `job_run.stats` (jsonb):** workable but not relationally queryable by the gaps view, and it
  overloads a field already used for run stats/notes. R6 asks for structured per-resource detail;
  a table is the honest, queryable shape (and matches the spec's resolved open question, "per-
  resource detail persisted for gaps-view detail").

**No change to `cost_fact`, `job_run`, or the 5-category / 3-slice grid.** Azure only changes the
*source* of three buckets' numerators; `CATEGORY_SLICES` and `sc2_coverage.py` are structurally
unaffected. `manual_bill_total` is unchanged and retained (still used by `vendor_saas`).

---

## Integration Points

**(traces R1, R7, R11, R13)**

- **I1 — Orchestrator cadence (R1):** no new schedule. The Azure provider is constructed per run
  by `default_produce_records_factory` and consumed inside the existing `run_orchestrator` on the
  same `run_sweep` 6-hour tick as every other category. There is no separate timer, thread, or
  cron for Azure.
- **I2 — Per-category isolation (R7):** the three producers call the provider inside
  `run_cells`'s existing `try/except` boundary. Verified mechanism: `run_cells` catches any
  producer exception and emits `_blocked_fallback` rows for exactly that cell's owned
  (org, cost_type, slice) combinations, then continues — so a missing `AZURE_*` credential blocks
  `infra_storage`/`infra_shared`/`data_pipeline` and nothing else, identical to a missing
  `FATHOM_API_KEY` today.
- **I3 — Sole `cost_fact` writer (R11):** the producers return `List[CostFactRecord]` only;
  `run_job` persists them via `app.persistence.cost_fact.upsert_cost_facts`. Confirmed there is no
  `INSERT INTO cost_fact` anywhere on the Azure path — the new module and `azure_cost_line` writer
  never touch `cost_fact`.
- **I4 — Idempotency (R13):** `cost_fact` rows ride the existing ON-CONFLICT upsert (re-running a
  period updates in place, `inserted=0` on the second run — verified in `cost_fact.py`);
  `azure_cost_line` uses delete-by-period-then-insert in the same transaction, so its period row
  count also never grows on a re-run.
- **I5 — Config/secrets (constitution rule 2):** all `AZURE_*` / `DATABRICKS_*` values load from
  env/`.env` via `worker/config.py` only; no secret is written into any spec/plan/task/code file.

---

## Risks & Mitigations

- **RK-AZ-1 — Unmapped priced line silently dropped (highest correctness risk).** A future POC
  category (or a mis-typed classifier) could route a real priced line to no bucket, silently
  shrinking a total. *Mitigation:* `classify_line` raises `UnmappedAzureLineError` for any priced,
  non-R3-excluded, unrecognized type; that raise blocks all three buckets loudly. The current map
  is exhaustive over `build_live_report`'s present emitters (verified), so this guard is for future
  drift, not a live gap. QA AC exercises it with a synthetic unknown-type line.
- **RK-AZ-2 — R2 mapping incompleteness (F-A).** Static Web Apps / Log Analytics were absent from
  R2's table and would have been dropped. *Mitigation:* routed to `infra_shared` and flagged as
  decision gate DG-AZ-MAP for product ratification. If product wants them elsewhere, it's a
  one-line map change, not a redesign.
- **RK-AZ-3 — Airbyte mis-bucketing (F-B).** By type alone Airbyte's AKS spend lands in
  `infra_shared`, arguably wrong for a data-pipeline tool. *Mitigation:* RG-name override to
  `data_pipeline`, flagged DG-AZ-AIRBYTE; n8n (another AKS cluster) is left in `infra_shared`
  pending a product call (DG-AZ-AIRBYTE also asks whether n8n / other automation clusters join).
- **RK-AZ-4 — Cost/latency of one full subscription scan per run (238 resources, many ARM/Monitor/
  Retail calls).** *Mitigation:* the provider memoizes one `build_live_report` per run (not per
  producer). The 6-hour cadence and RK7's existing multi-hour tolerance (Notion crawl) mean this is
  within the established run budget; sized conservatively, re-tune in V3 soak.
- **RK-AZ-5 — Silent-$0 relocation (the project's core defect).** A bucket whose only lines are
  `unavailable` (e.g. `data_pipeline` = Databricks only) computes $0. *Mitigation:* this $0 is
  **never silent** — it carries `pool_degraded=true` and a gaps-view line naming the excluded
  resource(s) (R5/R6). See D3 and ADR-0030 for the explicit reconciliation against ADR-0012.
- **RK-AZ-6 — R3 exclusion is the largest scope risk (spec's own words).** Excluding Azure
  OpenAI/Agents lines from every bucket means that spend is invisible on the dashboard except via
  the existing Langfuse `llm` category. If real Azure AI-compute spend is not captured by Langfuse,
  it is invisible everywhere. *Mitigation:* out of scope this sprint per R3; DG-AZ-R3 records it as
  a product fork to resolve, and C5 persists the excluded lines (bucket=None) in `azure_cost_line`
  so the spend is at least **auditable** even while un-bucketed.
- **RK-AZ-7 — Propel-internal RGs included in tenant-allocated totals.** Deferred per spec; any
  Propel-internal Azure spend flows into the shared bucket totals allocated across tenant orgs.
  Recorded, not solved this sprint.

---

## Explicit Non-Approach

- **Rejected: reimplementing/modifying `poc_azure_cost_usage.py`'s pricing, discovery, or honesty
  logic.** ADR-0026 governs only `poc_org_cost_allocation.py`'s raw-`psycopg2` bypass, not this
  POC (spec Dependencies item 9). We call `build_live_report` as-is; its four-state honesty is the
  feature's foundation, not something to relitigate.
- **Rejected: a new sixth `cost_type` for Azure.** Sponsor-resolved (R2): Azure feeds the three
  existing manual-total buckets. A sixth category would fork the grid, `CATEGORY_SLICES`, and
  `sc2_coverage`.
- **Rejected: a separate Azure schedule/worker/thread.** R1 mandates the single shared 6-hour
  orchestrator tick. A parallel cadence would duplicate the sweep/lock/idempotency machinery and
  break R13's single write path.
- **Rejected: keeping manual entry as an *automatic* fallback for the three buckets when Azure is
  blocked.** This is the load-bearing decision — see D1. It would silently mask an Azure outage
  with a stale typed number and **fail R7's stated test** (creds unset ⇒ buckets Blocked). Manual
  entry is retained-but-unwired for these three (D1), not deleted.
- **Rejected: writing `cost_fact` (or `azure_cost_line`) from the new source module directly.**
  ADR-0011/R11: producers return records; the orchestrator/persistence layer writes. The Azure
  detail is persisted by `run_orchestrator` via C5, exactly as `unattributed_llm` is.
- **Rejected: Azure Cost Management Query API.** Confirmed dead for this subscription's Sponsorship
  offer type (spec Non-Goals; POC docstring's live re-verification). Not attempted; this feature
  does not depend on it.
- **Rejected: routing `unavailable` lines as $0 into the total.** R4 sums only non-`unavailable`
  lines, mirroring the POC's `known_total`; an `unavailable` line is excluded from the sum and
  surfaced (R5/R6), never counted as $0.

---

## Key design decisions (called out so they are not re-derived)

- **D1 — Azure fully replaces the *automatic* manual-total path for the three buckets; manual
  entry is retained-but-unwired, not deleted.** The three producers stop consulting
  `manual_totals.resolve_category_total`; they read the Azure `BucketBillState`. When Azure is
  blocked (creds/API), the buckets Block (R7) — they do **not** silently fall back to a manual
  total, because that would let a stale number mask a live outage and would fail R7's test. The
  `manual_bill_total` table, CLI, and `manual_totals.py` stay (still used by `vendor_saas`), so
  SC2's "manual no longer *required*" holds and the spec's "not that it becomes impossible" holds
  (the mechanism physically still exists). A deliberate **operator-override precedence** (a manual
  entry explicitly flagged to win over Azure) is a real, reasonable future option but is **not
  built this sprint** and is itself a product call — flagged DG-AZ-OVERRIDE.
- **D2 — One memoized `build_live_report` per run, via a per-run provider passed into
  `build_default_cells`.** Satisfies R7 (each producer independently raises on missing creds ⇒ all
  three Block) and efficiency (one subscription scan) simultaneously, because the provider caches
  both the successful report and any failure.
- **D3 — A bucket whose known-total is $0 *because ≥1 line was unavailable* is Computed-$0 **with
  `pool_degraded=true`** and named gaps-view detail — not Blocked, not a silent $0.** This is the
  spec's intent (R5/R9: Databricks unavailable ⇒ excluded ⇒ triggers `pool_degraded`), and it is
  honesty-preserving because the $0 is loudly caveated (the excluded resources are named, R6). It
  is distinct from ADR-0012's "genuine $0 bill" (an un-flagged reconciling zero); ADR-0030 records
  the distinction.
- **D4 — Discovery anomaly = Blocked, single-bucket emptiness = Computed-$0.** If a single bucket
  legitimately has zero lines while others have lines, that bucket is Computed-$0 (ADR-0012's
  genuine-zero reading). If the **entire report** returns zero lines for a subscription known to
  run hundreds of resources, that is a discovery failure, not a real $0 — the provider treats it as
  `AzureReportError` ⇒ all three Block (R7-style). This is the architect's reconciliation of the
  spec's flagged "zero resources for a bucket" edge; open to product correction (noted in
  DG-AZ-MAP).

---

## Requirement Traceability

| Requirement (spec.md 002) | Addressed by |
|---|---|
| R1 — same 6-hour orchestrator cadence, no separate timer | I1; C3 (provider consumed inside `run_orchestrator` on the existing `run_sweep` tick) |
| R2 — partition lines into exactly 3 bucket subtotals | C1 mapping table + `classify_line`; DG-AZ-MAP (Static Web Apps/Log Analytics), DG-AZ-AIRBYTE (Airbyte override) |
| R3 — exclude Azure OpenAI/Agents from all buckets | C1 (`classify_line` returns None for `Microsoft.CognitiveServices/accounts`); RK-AZ-6 / DG-AZ-R3 |
| R4 — bucket total = sum of non-`unavailable` lines only | C1 aggregation (mirrors POC `known_total`); C4 uses it as numerator |
| R5 — excluded `unavailable` line ⇒ `pool_degraded=true` + caveat | C4 (`degraded |= bill_state.numerator_degraded`); ADR-0030 |
| R6 — persist per-resource detail for gaps view | C5 (`azure_cost_line` + writer); C6 (gaps render); Data Model Changes |
| R7 — missing creds ⇒ raise at construction ⇒ 3 buckets Blocked, isolated | C1 (`MissingCredentialError`), C2, C3, I2; D2 |
| R8 — subscription-wide discovery, unfiltered | C1 (`resource_groups=None`); C2 (`get_azure_resource_group_filter` default None) |
| R9 — Databricks `unavailable`, excluded, triggers `pool_degraded` | C1 (Databricks → `data_pipeline`, always unavailable); C4; D3 |
| R10 — orgs 65/780 stay excluded | Unchanged: the per-org proxy math (untouched) already excludes them via `org_scope.R5_EXCLUDED_ORG_IDS` |
| R11 — orchestrator sole `cost_fact` writer; module returns structures | I3; C1/C3/C5; Explicit Non-Approach |
| R12 — no Sonic DB connection on the Azure path | C1 (grep evidence + import-safety note); QA/audit AC |
| R13 — re-run updates in place, no duplicates | I4; C5 (delete-by-period + insert); inherited from `upsert_cost_facts` |
| SC2 — 3 buckets sourced from Azure (computed/blocked), no manual required | D1; C1–C4 |
| SC4 — no silent understatement without `pool_degraded` + named gaps entry | D3; C4; C5/C6 |
