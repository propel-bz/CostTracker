-- T1 (foundation, specs/004-gap-vendor-cost-sources): widen `cost_fact` to
-- admit a new `vendor_usage` cost_type (Parallel.ai + E2B, ADR-0037) and
-- widen `cost_fact`/`manual_bill_total`'s vendor_slice domains to admit the
-- three new slices (`customer_io`, `parallel_ai`, `e2b`; Customer.io is a
-- fourth `vendor_saas` slice, ADR-0038).
--
-- Traces: R2, R4, R6, R7, R9, R13 (specs/004-gap-vendor-cost-sources/spec.md);
-- plan.md C1/C2/C3/C4 + Data Model Changes; ADR-0037 SS4, ADR-0038 SS3.
--
-- ADR-0008 forward-only discipline: this is a NEW migration file. It never
-- edits 0001_manual_bill_total.sql / 0003_cost_fact.sql / 0012_daily_grain_
-- and_llm_vendor_model.sql / 0014_internal_org_cost_fact.sql in place --
-- every ALTER below targets tables those migrations created/altered,
-- following the exact `DROP CONSTRAINT IF EXISTS` + re-`ADD CONSTRAINT`
-- idiom `0012` already established (itself following `0009`'s precedent),
-- so this file is safely re-runnable (a second execution is a no-op)
-- whether re-run directly or (as in normal operation) skipped a second time
-- by `app/db/migrate.py`'s `schema_migrations` bookkeeping. Postgres runs
-- every statement in this file as a single implicit transaction
-- (simple-query protocol) and `app/db/migrate.py` commits only after every
-- statement succeeds, rolling back the whole file on any error -- so a
-- half-applied `0015` cannot occur.
--
-- Scope (R13 / constitution rule 6): every statement below targets the
-- app-owned datastore only (`cost_fact`, `manual_bill_total`) -- reached
-- exclusively via `APP_DATABASE_URL`. Nothing here references `sonic.*` or
-- `SONIC_DATABASE_URL` / `proddashboarddatabase` in any executable DDL (see
-- tests/test_app_datastore_schema.py::test_no_migration_ddl_references_sonic_prod
-- and tests/test_migration_0015.py, both of which scan/exercise this file).
--
-- Deliberately NOT touched by this migration (plan.md Data Model Changes /
-- lockstep table):
--   - `allocation_rule` (0005) -- off the write path, same precedent as
--     openai/anthropic being left un-widened there when `llm` shipped.
--   - `internal_org_cost_fact` (0014) -- informational figures for the new
--     vendors are explicitly out of scope this round (ADR-0038 SS4); leaving
--     its CHECK narrow guarantees no informational row for the new slices
--     can ever be written.
--   - No new table, no unique-index change, no grain change: `cost_fact`'s
--     grain CHECK (`cost_type <> 'vendor_saas' OR month-start`, from 0012)
--     already admits `vendor_usage` at any day; the two partial unique
--     indexes already key on `(period[, vendor_slice])`, so `vendor_usage`/
--     `customer_io` rows key correctly with no redesign.

-- ---------------------------------------------------------------------------
-- 1. cost_fact cost_type CHECK -- admit `vendor_usage` (widening; no
--    NOT VALID -- a widening CHECK can never reject data a narrower one
--    already accepted, so this validates cleanly against every existing
--    row). Auto-named `cost_fact_cost_type_check`, the same inline CHECK
--    name `0003_cost_fact.sql` established and `0012` already relied on
--    being able to drop/re-add.
-- ---------------------------------------------------------------------------
ALTER TABLE cost_fact DROP CONSTRAINT IF EXISTS cost_fact_cost_type_check;
ALTER TABLE cost_fact ADD CONSTRAINT cost_fact_cost_type_check CHECK (
    cost_type IN ('llm', 'infra_storage', 'infra_shared', 'data_pipeline', 'vendor_saas', 'vendor_usage')
);

-- ---------------------------------------------------------------------------
-- 2. cost_fact vendor_slice value CHECK -- admit the three new slices
--    (widening; no NOT VALID, same reasoning as (1)).
-- ---------------------------------------------------------------------------
ALTER TABLE cost_fact DROP CONSTRAINT IF EXISTS cost_fact_vendor_slice_check;
ALTER TABLE cost_fact ADD CONSTRAINT cost_fact_vendor_slice_check CHECK (
    vendor_slice IN ('fathom', 'notion', 'hubspot', 'openai', 'anthropic',
                      'customer_io', 'parallel_ai', 'e2b')
);

-- ---------------------------------------------------------------------------
-- 3. cost_fact slice/cost-type match CASE -- `customer_io` joins the
--    `vendor_saas` branch; a new `vendor_usage` branch admits
--    `parallel_ai`/`e2b`. Re-added NOT VALID (same reasoning `0012`'s own
--    header comment gives in detail): this preserves ADR-0033's tolerance
--    of legacy `llm` NULL-slice rows written before that migration -- a
--    validated (non-NOT-VALID) ADD CONSTRAINT would re-scan and reject
--    those rows the instant this migration runs. NOT VALID skips that
--    initial bulk scan (legacy rows are left exactly as they are) while the
--    CHECK is still fully enforced on every INSERT/UPDATE going forward.
--    The per-branch `vendor_slice IS NOT NULL AND vendor_slice IN (...)`
--    form is kept (never a bare boolean-equality form) for the identical
--    three-valued-logic reason `0012` documents: `vendor_slice IN (...)`
--    evaluates to NULL, not FALSE, when vendor_slice IS NULL, so a naive
--    `(cost_type = 'x') = (vendor_slice IN (...))` form would let a
--    NULL-slice row vacuously PASS.
-- ---------------------------------------------------------------------------
ALTER TABLE cost_fact DROP CONSTRAINT IF EXISTS cost_fact_vendor_slice_matches_cost_type;
ALTER TABLE cost_fact ADD CONSTRAINT cost_fact_vendor_slice_matches_cost_type CHECK (
    CASE
        WHEN cost_type = 'vendor_saas'  THEN vendor_slice IS NOT NULL
            AND vendor_slice IN ('fathom', 'notion', 'hubspot', 'customer_io')
        WHEN cost_type = 'llm'          THEN vendor_slice IS NOT NULL
            AND vendor_slice IN ('openai', 'anthropic')
        WHEN cost_type = 'vendor_usage' THEN vendor_slice IS NOT NULL
            AND vendor_slice IN ('parallel_ai', 'e2b')
        ELSE vendor_slice IS NULL
    END
) NOT VALID;

-- ---------------------------------------------------------------------------
-- 4. manual_bill_total vendor_slice value CHECK -- admit `customer_io`
--    (widening; the auto-named `manual_bill_total_vendor_slice_check` from
--    0001_manual_bill_total.sql). The `manual_bill_total_vendor_slice_
--    matches_cost_type` and month-start CHECKs are UNCHANGED --
--    `customer_io` is a `vendor_saas` slice and already satisfies both (no
--    manual bill exists for `vendor_usage`, so nothing there needs
--    widening).
-- ---------------------------------------------------------------------------
ALTER TABLE manual_bill_total DROP CONSTRAINT IF EXISTS manual_bill_total_vendor_slice_check;
ALTER TABLE manual_bill_total ADD CONSTRAINT manual_bill_total_vendor_slice_check CHECK (
    vendor_slice IN ('fathom', 'notion', 'hubspot', 'customer_io')
);
