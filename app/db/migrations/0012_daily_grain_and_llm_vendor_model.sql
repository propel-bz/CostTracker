-- BF2: relax four month-start CHECKs by grain; generalize cost_fact's
-- vendor_slice to admit the two LLM vendors; add job_run.grain,
-- unattributed_llm.vendor, and the new llm_model_cost_line detail table.
--
-- Traces: R1, R7, R8, R14 (specs/003-daily-granularity-and-llm-vendor-split/
-- spec.md); plan.md C2 + Data Model Changes; ADR-0031 SS2, ADR-0033 SS1-SS4
-- (specs/001-sonic-cost-dashboard/adr/).
--
-- ADR-0008 forward-only discipline: this is a NEW migration file. It never
-- edits 0002_job_run.sql / 0003_cost_fact.sql / 0004_unattributed_llm.sql /
-- 0011_azure_cost_line.sql in place -- every ALTER below targets tables
-- those migrations created, following the exact `DROP CONSTRAINT IF EXISTS`
-- + re-`ADD CONSTRAINT` idiom `0009_reconcile_unattributed_llm_state.sql`
-- already established, so this file is safely re-runnable (a second
-- execution is a no-op) whether re-run directly or (as in normal operation)
-- skipped a second time by `app/db/migrate.py`'s `schema_migrations`
-- bookkeeping. Postgres runs every statement in this file as a single
-- implicit transaction (simple-query protocol) and `app/db/migrate.py`
-- commits only after every statement succeeds, rolling back the whole file
-- on any error -- so a half-applied `0012` cannot occur.
--
-- Scope (R20 / constitution rule 6): every statement below targets the
-- app-owned datastore only (`cost_fact`, `job_run`, `unattributed_llm`,
-- `azure_cost_line`, the new `llm_model_cost_line`) -- reached exclusively
-- via `APP_DATABASE_URL`. Nothing here references `sonic.*` or
-- `SONIC_DATABASE_URL` / `proddashboarddatabase` in any executable DDL (see
-- tests/test_app_datastore_schema.py::test_no_migration_ddl_references_sonic_prod,
-- which scans every migration file including this one).

-- ---------------------------------------------------------------------------
-- (a) cost_fact: grain-by-cost_type CHECK (ADR-0031 SS1/SS2/SS7) + generalized
--     vendor_slice (ADR-0033 SS1).
-- ---------------------------------------------------------------------------

-- Replaces the blanket "period is always month-start" rule with a
-- cost_type-conditional one: vendor_saas stays permanently month-grain (R8,
-- sponsor carve-out); the four daily categories (llm, infra_storage,
-- infra_shared, data_pipeline) admit any calendar day. Pre-cutover
-- month-start rows for the four categories are still a valid "any day", so
-- this validates cleanly against existing history with no NOT VALID needed
-- (R7) -- confirmed against a seeded pre-cutover fixture, see
-- tests/test_migration_0012.py.
ALTER TABLE cost_fact DROP CONSTRAINT IF EXISTS cost_fact_period_is_month_start;
ALTER TABLE cost_fact DROP CONSTRAINT IF EXISTS cost_fact_period_grain_by_cost_type;
ALTER TABLE cost_fact ADD CONSTRAINT cost_fact_period_grain_by_cost_type CHECK (
    cost_type <> 'vendor_saas' OR period = date_trunc('month', period)::date
);

-- Widen the vendor_slice value domain to admit the two LLM vendors alongside
-- the three vendor_saas vendors. This only ever ADDS previously-disallowed
-- values, so it validates cleanly against every existing row (a widening
-- CHECK can never reject data a narrower one already accepted) -- no NOT
-- VALID needed. NULL continues to pass vacuously (SQL's NULL/IN semantics),
-- matching the pre-existing inline-CHECK shape 0003_cost_fact.sql relied on.
ALTER TABLE cost_fact DROP CONSTRAINT IF EXISTS cost_fact_vendor_slice_check;
ALTER TABLE cost_fact ADD CONSTRAINT cost_fact_vendor_slice_check CHECK (
    vendor_slice IN ('fathom', 'notion', 'hubspot', 'openai', 'anthropic')
);

-- Generalizes the slice/cost_type match rule from the old two-way XOR
-- ("vendor_saas has a slice iff cost_type = 'vendor_saas'") to a three-way
-- split: vendor_saas <=> slice in {fathom,notion,hubspot}; llm <=> slice in
-- {openai,anthropic} (llm is now ALWAYS per-vendor-sliced, never a
-- NULL-slice aggregate row, ADR-0033 SS1); every other cost_type <=> slice
-- is NULL.
--
-- Written with explicit `vendor_slice IS NOT NULL AND vendor_slice IN (...)`
-- per branch, NEVER a bare `(cost_type = 'llm') = (vendor_slice IN (...))`:
-- SQL's three-valued logic means `vendor_slice IN (...)` evaluates to NULL
-- (not FALSE) when vendor_slice IS NULL, so a naive equality-of-booleans
-- form would let a NULL-slice llm row vacuously PASS this CHECK (a CHECK
-- only ever REJECTS an outright FALSE, and `TRUE = NULL` is NULL, not
-- FALSE) -- verified empirically against a live Postgres instance while
-- building this migration (see this ticket's completion report), not
-- assumed from the SQL spec alone.
--
-- NOT VALID (deliberate, R7): pre-cutover `llm` cost_fact rows already carry
-- vendor_slice=NULL under the schema this migration supersedes (the
-- pre-ADR-0033 "llm is a single NULL-slice cell" shape). A validated
-- (non-NOT-VALID) ADD CONSTRAINT scans and would REJECT every one of those
-- legacy rows the instant this migration runs -- failing the migration
-- itself against any database carrying real `llm` history, and directly
-- violating R7/BF2 AC2's "existing month-start rows for the four categories
-- remain valid and unmodified after the migration". NOT VALID skips that
-- initial bulk scan (legacy rows are left exactly as they are -- neither
-- rejected nor modified) while the CHECK is still fully enforced on every
-- INSERT/UPDATE from this point forward, so no NEW llm row can ever be
-- written with a NULL or wrong-vendor slice. Confirmed empirically against
-- a live Postgres instance (both halves: legacy row survives; new bad
-- insert is rejected) -- see tests/test_migration_0012.py.
ALTER TABLE cost_fact DROP CONSTRAINT IF EXISTS cost_fact_vendor_slice_matches_cost_type;
ALTER TABLE cost_fact ADD CONSTRAINT cost_fact_vendor_slice_matches_cost_type CHECK (
    CASE
        WHEN cost_type = 'vendor_saas' THEN
            vendor_slice IS NOT NULL AND vendor_slice IN ('fathom', 'notion', 'hubspot')
        WHEN cost_type = 'llm' THEN
            vendor_slice IS NOT NULL AND vendor_slice IN ('openai', 'anthropic')
        ELSE
            vendor_slice IS NULL
    END
) NOT VALID;

-- `cost_fact_uniq_vendor` / `cost_fact_uniq_non_vendor` (0003_cost_fact.sql)
-- are DELIBERATELY left untouched by this migration (BF2 AC1(a)/AC3): they
-- already key on `period`, so a day row and a legacy month-start row for the
-- same (org_id, cost_type[, vendor_slice]) are already distinct index
-- entries -- no index redesign is needed here (plan.md Data Model Changes
-- item 1, contra spec Dependencies item 2's framing that indexes need
-- redesign).

-- ---------------------------------------------------------------------------
-- (b) job_run: grain column + grain-conditional CHECK (ADR-0031 SS2).
-- ---------------------------------------------------------------------------

-- DEFAULT 'month' backfills every pre-existing row (every job_run to date
-- was a vendor_saas-era monthly run) so the inline CHECK is satisfiable
-- against existing data in the same statement -- no NOT VALID needed.
ALTER TABLE job_run ADD COLUMN IF NOT EXISTS grain TEXT NOT NULL DEFAULT 'month'
    CHECK (grain IN ('day', 'month'));

-- Replaces the blanket month-start CHECK with the grain-conditional one: a
-- grain='month' run's period must still be month-start (unchanged for
-- vendor_saas runs); a grain='day' run's period may be any calendar day.
-- Every pre-existing row was backfilled to grain='month' above and already
-- has a month-start period (ADR-0003, unchanged to date), so this validates
-- cleanly with no NOT VALID needed.
ALTER TABLE job_run DROP CONSTRAINT IF EXISTS job_run_period_is_month_start;
ALTER TABLE job_run DROP CONSTRAINT IF EXISTS job_run_period_grain_conditional;
ALTER TABLE job_run ADD CONSTRAINT job_run_period_grain_conditional CHECK (
    grain <> 'month' OR period = date_trunc('month', period)::date
);

-- ---------------------------------------------------------------------------
-- (c) unattributed_llm: vendor dimension + day grain (ADR-0033 SS3).
-- ---------------------------------------------------------------------------

-- Nullable, no DEFAULT: pre-existing rows (all pre-cutover, single-vendor-
-- aggregate) get vendor=NULL, which the inline CHECK below passes
-- vacuously (SQL's NULL/IN semantics, same discipline as
-- cost_fact_vendor_slice_check above) -- no NOT VALID needed. Going
-- forward every NEW row the llm producer writes is expected to carry a real
-- vendor (R14), enforced at the application layer (BC4/BC6's job, not this
-- migration's).
ALTER TABLE unattributed_llm ADD COLUMN IF NOT EXISTS vendor TEXT
    CHECK (vendor IN ('openai', 'anthropic'));

-- unattributed_llm only ever holds `llm` (one of the four daily
-- categories), so it drops its month-start CHECK entirely rather than
-- gaining a grain-conditional one (it has no vendor_saas-equivalent
-- month-only case to preserve).
ALTER TABLE unattributed_llm DROP CONSTRAINT IF EXISTS unattributed_llm_period_is_month_start;

-- Replace the (period) unique key with (period, vendor): one row per
-- (day, vendor) going forward, instead of one row per period.
--
-- DEVIATION FROM plan.md's LITERAL DDL, CITED (mirrors the SAME reasoning
-- 0003_cost_fact.sql's own header comment already gives for cost_fact's two
-- partial unique indexes -- not a new technique invented here): plan.md's
-- Data Model Changes / ADR-0033 SS3 describe this as a single plain
-- `UNIQUE (period, vendor)` index. Verified empirically while building this
-- migration (see this ticket's completion report) that a PLAIN composite
-- unique index does NOT work as an idempotency key here: Postgres never
-- treats two NULLs as equal for uniqueness purposes, so `vendor IS NULL`
-- rows (every pre-cutover historical row, AND every row the current,
-- not-yet-BC4-rewired `upsert_unattributed_llm` writes, since
-- `UnattributedLLM` has no `vendor` field yet) would never collide with each
-- other under a plain `(period, vendor)` index -- `ON CONFLICT (period,
-- vendor) DO UPDATE` would silently INSERT A DUPLICATE ROW on every re-run
-- instead of updating in place, breaking R3's idempotency guarantee for
-- exactly the code path BF2 must not regress. Split into two partial unique
-- indexes instead, the identical pattern `cost_fact_uniq_vendor`/
-- `cost_fact_uniq_non_vendor` already established for the exact same
-- NULLS-not-distinct reason: one row per period while vendor is NULL
-- (today's/legacy shape); one row per (period, vendor) once a real vendor is
-- populated (BC4/BC6's future write path). `upsert_unattributed_llm`
-- (app/compute/llm_cost.py) is updated in lockstep to target the
-- `vendor IS NULL` arbiter, matching its current, unmodified behavior.
DROP INDEX IF EXISTS unattributed_llm_uniq_period;
DROP INDEX IF EXISTS unattributed_llm_uniq_period_vendor;
DROP INDEX IF EXISTS unattributed_llm_uniq_period_no_vendor;
CREATE UNIQUE INDEX IF NOT EXISTS unattributed_llm_uniq_period_vendor
    ON unattributed_llm (period, vendor) WHERE vendor IS NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS unattributed_llm_uniq_period_no_vendor
    ON unattributed_llm (period) WHERE vendor IS NULL;

-- ---------------------------------------------------------------------------
-- (d) azure_cost_line: day grain (ADR-0033 SS4). It feeds the three
--     Azure-sourced daily categories only, so -- like unattributed_llm --
--     it drops its month-start CHECK entirely rather than gaining a
--     grain-conditional one.
-- ---------------------------------------------------------------------------

ALTER TABLE azure_cost_line DROP CONSTRAINT IF EXISTS azure_cost_line_period_is_month_start;

-- ---------------------------------------------------------------------------
-- (e) llm_model_cost_line (NEW): per-(period, vendor, model) breakdown
--     detail table (ADR-0033 SS2), mirroring the azure_cost_line precedent
--     (ADR-0030). Written delete-by-(period,vendor)-then-insert through
--     app/persistence/llm_model_cost_line.py (BC5's job, not this
--     migration's) -- never a second cost_fact writer (ADR-0011).
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS llm_model_cost_line (
    id             BIGSERIAL PRIMARY KEY,

    -- Nullable like azure_cost_line.run_id / cost_fact.run_id: a raw/manual
    -- write is not required to originate from a job_run.
    run_id         BIGINT REFERENCES job_run (id),

    -- A calendar day (llm is one of the four daily categories) -- not
    -- constrained to month-start.
    period         DATE NOT NULL,

    vendor         TEXT NOT NULL CHECK (vendor IN ('openai', 'anthropic')),

    -- Unbounded, best-effort free text on the OpenAI side (R16 -- the model
    -- is embedded in line-item description text, no clean enum); Anthropic
    -- carries the real per-model field from `aggregate_by_model` (R15).
    model          TEXT NOT NULL,

    amount_usd     NUMERIC(14, 4) NOT NULL,

    -- Distinguishes Anthropic's high-confidence per-model split
    -- ('admin_api_model', R15) from OpenAI's best-effort line-item split
    -- ('admin_api_lineitem_besteffort', R16) so the UI can label the
    -- confidence difference honestly (never presenting them as equal).
    method         TEXT NOT NULL CHECK (
                       method IN ('admin_api_model', 'admin_api_lineitem_besteffort')
                   ),

    note           TEXT NOT NULL DEFAULT '',
    computed_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Query-path index for the per-model breakdown read (R15/R17): per-period,
-- per-vendor lookups, matching azure_cost_line's own
-- idx_azure_cost_line_period_bucket precedent.
CREATE INDEX IF NOT EXISTS idx_llm_model_cost_line_period_vendor
    ON llm_model_cost_line (period, vendor);
