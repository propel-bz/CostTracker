# ADR 0036 — `pg_stat_user_tables` activity sum as a fallback row-share proxy for a genuinely-existing warehouse schema whose `reporting_ingestion_runs` table is absent

Status: **accepted, but DISABLED at the production wiring point** — corrected same-day, 2026-07-23,
by a follow-up correctness ticket after this fallback had already shipped and was live. The
cumulative-counter mechanism this ADR originally proposed (Decision 2 below, unmodified, kept for
the historical record) is now REJECTED as a live production signal — see "Correction" section
below for why, and for what replaces it (nothing, yet: full exclusion, pending a future ticket).
Records a narrow fallback added to T11's data-pipeline row-count-share resolver
(`app.compute.data_pipeline.resolve_org_row_counts`). Does not reverse or reopen ADR-0004
("show-but-flag" pool ruling) or the T7/T11 "never fabricate a zero" convention (R16) — it
extends the same honesty discipline to a fallback *measurement*, not a fallback *ruling*.
Continues the shared, append-only ADR sequence after ADR-0035.

## Context

A live, read-only investigation against Sonic prod (this session, via a `conn.set_session(readonly=True)`
session against `SONIC_DATABASE_URL`) found five in-scope orgs — 56 (Hook Music, `hookmusiccom`), 60
(Firesale, `fsale`), 63 (Weglow, `weglowapp`), 64 (Strut Health, `struthealthcom`), and 599 (Swipe Health,
`swipehealthai`) — whose `org_warehouse_map.warehouse_schema` is genuinely set (a real, populated warehouse:
e.g. `hookmusiccom.event_attributes` shows 2,256,680 inserts via `pg_stat_user_tables`) but whose schema does
not contain a `reporting_ingestion_runs` table at all (`information_schema.tables`, no match under any
name/case).

Per T7 AC2 (`sonic_source_adapters.SonicDB.get_ingested_rows`) and T11 AC2
(`resolve_org_row_counts`), this correctly raises `IngestionTableAbsent` and excludes the org from the
row-count-share denominator entirely — never folding the missing table into a fabricated `0` rows. That is
the right behavior for the *fabrication* risk (R16), but it has a real cost for these five orgs specifically:
they are clearly active, real customer warehouses, yet currently receive **zero share** of `data_pipeline`
cost every period, which understates their true allocation. The gap is a genuine "we cannot measure with the
primary signal" case, not a "there is nothing to measure" case — the schema and its data are real, only this
one table is missing.

Separately confirmed live: `pg_stat_user_tables` (a built-in system view, no extension required) exposes
real per-schema, per-table `n_tup_ins`/`n_tup_upd`/`n_tup_del`/`n_live_tup`/`seq_scan`/`idx_scan` counters for
every schema on the instance. `pg_stat_statements` (which would give query-level cost) is confirmed **not**
installed on this Sonic instance, so it is not an available alternative.

## Decision

1. **Scoped to exactly one case: schema exists, `reporting_ingestion_runs` does not.**
   `resolve_org_row_counts` now accepts an optional `get_activity_proxy_rows` callable. It is invoked *only*
   when `get_ingested_rows` raises `IngestionTableAbsent` for an org whose `org_warehouse_map.warehouse_schema`
   is non-NULL. It is never invoked for the two prior exclusion cases:
   - no `org_warehouse_map` row at all (T4 AC2 data-integrity gap), or
   - a T4-verified NULL `warehouse_schema` ("no warehouse" state, e.g. orgs 54/57/58 from this same
     investigation).

   Both of those remain full exclusion, completely unchanged. There is no schema to query activity against in
   either case, so there is no signal to substitute — applying the fallback there would be exactly the
   fabrication R16 forbids.

2. **The fallback signal itself.** `sonic_source_adapters.SonicDB.get_activity_proxy_rows(schema_name)` sums
   `n_tup_ins + n_tup_upd + n_tup_del` across every table in `schema_name` via `pg_stat_user_tables` (one
   parameterized `SELECT ... WHERE schemaname = %s`, never a dynamic `FROM {schema}.table` reference, so a
   missing/empty schema degrades naturally to `0` rather than raising — mirroring `get_storage_bytes`'s
   existing degrade-to-zero pattern, not `get_ingested_rows`'s raise-on-absent pattern).

3. **A real positive sum substitutes into the SAME row-share formula; a real zero does not substitute at
   all.** If the sum is `> 0`, it is used as the org's row-count-equivalent, feeding
   `_share_rows`/`_row_share_and_amount` exactly as a genuine `reporting_ingestion_runs` count would. If the
   sum is `0` (schema exists, but genuinely no write activity this period — not observed in the five orgs
   above, but possible), the org stays fully excluded: a zero activity-proxy result is not a fabricated
   substitute for "we don't know," it is a real "we checked and there is nothing" — which is exactly the
   distinction R16 draws, applied one layer down.

4. **Labeled distinctly in `cost_fact`, not just in an in-memory log line.** A `data_pipeline` row computed
   via this fallback is persisted with `proxy_metric='activity_proxy_row_equivalent'` (vs. the ordinary
   `'row_count'`), so the substitution is auditable directly from the persisted fact, not only from a
   transient reason string.

5. **This is a share-of-total-activity proxy, not a query-level dollar-cost measurement.** Exactly like the
   existing row-count proxy (T11) and storage-byte proxy (T10), `n_tup_ins+upd+del` measures relative database
   write activity, not actual compute/IO cost incurred by the pipeline for that org. It answers "what share of
   total measured activity did this org generate," the same question the row-count proxy already answers with
   a different (also imperfect) instrument — it does not claim to answer "what did serving this org actually
   cost."

6. **Backward compatible by construction.** `get_activity_proxy_rows` defaults to `None` everywhere in the
   call chain (`resolve_org_row_counts`, `compute_data_pipeline_cost_facts`,
   `compute_data_pipeline_for_period` via `getattr(sonic_db, "get_activity_proxy_rows", None)`). Omitting it
   reproduces the exact prior behavior for every org, byte-for-byte (verified — see completion report).
   `app.compute.internal_org_cost.compute_data_pipeline_informational_records` (org 65/780's own informational
   figure) is untouched; wiring the fallback there was judged out of this narrow ticket's scope.

## Consequences

- The five identified orgs (56, 60, 63, 64, 599) move from **fully excluded / zero share** to **computed, with
  a labeled proxy metric** — verified live against real Sonic prod data this session (see completion report
  for exact before/after `DataPipelineCostFact` output).
- The fully-empty-schema case (NULL `warehouse_schema`) is **untouched** — orgs like 54/57/58 remain fully
  excluded exactly as before. This ADR does not weaken that exclusion in any way.
- **New connection surface, not a new connection path.** `get_activity_proxy_rows` is a method on the existing
  `sonic_source_adapters.SonicDB` class, reusing the SAME already-open, `worker.db.sonic`-brokered read-only
  connection (`conn.set_session(readonly=True)`, T6) that `get_ingested_rows`/`get_storage_bytes` already use
  — it does not open an additional connection to Sonic prod. `app/db/connection.py`'s
  `APP_DATABASE_URL`-only guard (ADR-0001) is untouched and was not routed through.
- **Precedent-slippage risk, stated plainly.** This adds a second, distinct proxy-measurement instrument
  (activity counters) to a pool that already has one (row counts) and a sibling pool with its own
  (storage bytes). The guardrail against creep: the trigger is exactly "schema verified to exist AND this one
  specific table is absent" — not "any org whose primary signal looks weak" and not a general license to
  invent substitute signals elsewhere. Any future widening (e.g. applying `pg_stat_user_tables` as a fallback
  for T10's storage-byte pool, or lowering the bar from "table structurally absent" to "table present but
  suspiciously small") must be its own separately reasoned ADR referencing this one.
- Does not reverse any prior ADR; the set remains append-only.

## Correction (2026-07-23, same-day follow-up ticket) — cumulative-counter approach REJECTED, fallback DISABLED

**The bug.** `get_ingested_rows(schema_name, period_ym)` (the normal path) is scoped to exactly one
month. `get_activity_proxy_rows(schema_name)` (Decision 2 above) has **no period argument at all** —
`n_tup_ins+n_tup_upd+n_tup_del` are `pg_stat_user_tables` counters cumulative *since the table's last
stats reset*, not per-period. `resolve_org_row_counts` was dropping this all-time cumulative number
into the exact same row-share denominator as every other org's genuine per-month row count. Concretely:
computing any single month's cost mixed that month's real activity for most orgs against the
**entire lifetime** of activity for the 5 fallback orgs — non-comparable units in one share formula.
Org 56's live-observed ~75% share (driven by a ~27M-lifetime `pg_stat_user_tables` sum against other
orgs' single-month counts) is a direct symptom of this, not a real reflection of any one month's
relative usage. A trailing-window backfill would have compounded this further, feeding every
historical month in the backfill the exact same present-day cumulative number.

**Investigation: does a genuinely period-scoped alternative exist?** Yes, structurally — a live,
read-only re-investigation (`SONIC_DATABASE_URL`, `conn.set_session(readonly=True)`) found that
every table contributing measurable `pg_stat_user_tables` activity across all 5 affected schemas
(`hookmusiccom`, `fsale`, `weglowapp`, `struthealthcom`, `swipehealthai`) has at least one per-row
timestamp-equivalent column (`created_at`/`updated_at`/`ingested_at`/a business-event `*_at` column,
or — for `hookmusiccom.mixpanel_events` specifically — a `time bigint` per-event Unix-epoch column)
that a genuinely period-scoped `SELECT count(*) FROM {schema}.{table} WHERE {ts_col} >= %s AND
{ts_col} < %s` (bounds parameterized, never f-string-interpolated) could filter on. 100% of measured
activity was covered by a qualifying column in 4 of the 5 schemas; `hookmusiccom` needed the
`mixpanel_events.time` bigint case specifically to reach full coverage.

**Why this was NOT shipped anyway: an operational timeout blocker, not a correctness gap.**
`hookmusiccom.mixpanel_events` (~9M rows, the single largest table across all 5 schemas and the one
driving org 56's ~75% distortion) has a BRIN index on `time`, but the query planner chooses a full
parallel sequential scan for the period-range predicate regardless (confirmed via `EXPLAIN`: estimated
cost ~1.49M). Live-timed: the period-scoped `count(*)` on this table did not complete within 60
seconds — 2x Sonic's existing `SONIC_STATEMENT_TIMEOUT_MS` production budget (30s default,
`worker/config.py`) — whether the range predicate was expressed as `to_timestamp(time) BETWEEN ...`
(defeats the index outright) or as a raw bigint-epoch range comparison against the bare column
(same seq-scan plan chosen regardless). This is against Sonic's own production database, which this
project does not own and cannot schema/index-modify as part of a data-consumer ticket. Shipping a
query that reliably exceeds the connection's own enforced timeout budget for the one org this
ticket exists to fix is not an acceptable fix — it trades a units-mismatch bug for a
runtime-exception-on-every-run bug for the exact org that matters most here.

**Decision: disable, don't ship a broken query, don't leave the cumulative-counter version live.**
`app.compute.data_pipeline.compute_data_pipeline_for_period` — the *sole* production call site that
ever forwarded `sonic_db.get_activity_proxy_rows` into the fallback chain (`getattr(sonic_db,
"get_activity_proxy_rows", None)`) — now unconditionally passes `get_activity_proxy_rows=None`. Every
case-(c) org (schema verified to exist, `reporting_ingestion_runs` absent) reverts to full exclusion
from the row-count-share denominator, exactly as it was before this ADR — the pre-ADR-0036, honest
"cannot compute" state, not a distorted number. `SonicDB.get_activity_proxy_rows` and all of
`resolve_org_row_counts`/`compute_data_pipeline_cost_facts`'s fallback-handling plumbing (Decisions 1,
3, 4, 6 above) are UNCHANGED and left in place — still directly unit-tested via injected callables
(`tests/test_data_pipeline.py::TestADR0036ActivityProxyFallback`) — so a future ticket that finds a
genuine period-scoped signal (e.g. a materialized daily rollup Sonic maintains, or a covering index
added on Sonic's side, or accepting a longer/async timeout for this one query) only needs to change
the wiring line, not rebuild the resolver.

**What is explicitly rejected, for the record:** substituting a raw
`pg_stat_user_tables`-cumulative-since-reset sum into a per-period share formula, under any framing.
It is not a "worse but still useful" proxy for a per-period count — it measures a different quantity
entirely (all-time write volume vs. this-month's write volume), and does not degrade gracefully as
the schema ages (the distortion only grows every month the org keeps existing).

**Status of the 5 orgs today:** 56 (Hook Music), 60 (Firesale), 63 (Weglow), 64 (Strut Health), 599
(Swipe Health) are fully excluded from the `data_pipeline` row-count-share denominator, identical to
every other case-(c)/case-(b) org — no special-cased partial credit, no cumulative-counter
substitute, per this correction.
