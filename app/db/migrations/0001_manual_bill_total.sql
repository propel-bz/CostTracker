-- T14: manual_bill_total table -- offline finops entry, NEVER written by the
-- dashboard app itself (AC3).
--
-- Traces: R6 (spec.md); Integration Point I5, Data Model Changes (plan.md);
-- ADR-0001 (app-owned datastore, separate from Sonic production).
--
-- Scope note: T5 owns the rest of the app-owned schema (cost_fact, job_run,
-- allocation_rule, org_warehouse_map, login_session, finops_role_grant).
-- This migration creates only what T14 needs.

CREATE TABLE IF NOT EXISTS manual_bill_total (
    id            BIGSERIAL PRIMARY KEY,

    -- R6 gates exactly these four categories on a manually supplied total;
    -- LLM is excluded -- it is Langfuse-derived, never manual (I5, R6).
    cost_type     TEXT NOT NULL CHECK (
                      cost_type IN ('infra_storage', 'infra_shared', 'data_pipeline', 'vendor_saas')
                  ),

    -- Present iff cost_type = 'vendor_saas' (R6's three independent vendor
    -- slices). NULL for the three pooled categories.
    vendor_slice  TEXT CHECK (vendor_slice IN ('fathom', 'notion', 'hubspot')),
    CONSTRAINT manual_bill_total_vendor_slice_matches_cost_type CHECK (
        (cost_type = 'vendor_saas') = (vendor_slice IS NOT NULL)
    ),

    -- ADR-0003: period is always the first day of the month.
    period        DATE NOT NULL,
    CONSTRAINT manual_bill_total_period_is_month_start CHECK (
        period = date_trunc('month', period)::date
    ),

    amount_usd    NUMERIC(14, 2) NOT NULL,

    -- Provenance of the offline entry (AC1): who, when, and what document
    -- backs the number -- required, not optional, so every total is
    -- auditable back to its source invoice/statement.
    entered_by    TEXT NOT NULL,
    entered_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    source        TEXT NOT NULL
);

-- UNIQUE(cost_type, vendor_slice, period) per plan.md's Data Model Changes
-- and this ticket's AC1 -- split into two partial indexes because a plain
-- multi-column UNIQUE constraint in Postgres does NOT treat two NULLs as
-- equal, which would silently allow duplicate offline entries for the same
-- (cost_type, period) on every non-vendor category (vendor_slice IS NULL
-- there). The split below enforces true uniqueness in both cases.

-- vendor_saas rows: vendor_slice is always present, plain UNIQUE is correct.
CREATE UNIQUE INDEX IF NOT EXISTS manual_bill_total_uniq_vendor
    ON manual_bill_total (cost_type, vendor_slice, period)
    WHERE vendor_slice IS NOT NULL;

-- Non-vendor rows (infra_storage / infra_shared / data_pipeline):
-- vendor_slice is always NULL, so uniqueness is on (cost_type, period).
CREATE UNIQUE INDEX IF NOT EXISTS manual_bill_total_uniq_non_vendor
    ON manual_bill_total (cost_type, period)
    WHERE vendor_slice IS NULL;
