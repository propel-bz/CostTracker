-- T5: cost_fact -- the computed-or-blocked truth, one row per
-- org x cost_type x vendor_slice x period (R2, R3, R6, R7, R8, R9).
-- See ADR-0003 for the period model, ADR-0004 for pool_degraded.
--
-- Traces: R2, R3, R6, R7, R8, R9, R11, R12 (spec.md); Data Model Changes,
-- ADR-0001, ADR-0003 (plan.md).

CREATE TABLE IF NOT EXISTS cost_fact (
    id             BIGSERIAL PRIMARY KEY,

    org_id         INTEGER NOT NULL,

    cost_type      TEXT NOT NULL CHECK (
                       cost_type IN ('llm', 'infra_storage', 'infra_shared', 'data_pipeline', 'vendor_saas')
                   ),

    -- Present iff cost_type = 'vendor_saas' -- the mechanism for R6's three
    -- independent vendor slices (Fathom/Notion/HubSpot).
    vendor_slice   TEXT CHECK (vendor_slice IN ('fathom', 'notion', 'hubspot')),
    CONSTRAINT cost_fact_vendor_slice_matches_cost_type CHECK (
        (cost_type = 'vendor_saas') = (vendor_slice IS NOT NULL)
    ),

    -- ADR-0003: period is always the first day of the month.
    period         DATE NOT NULL,
    CONSTRAINT cost_fact_period_is_month_start CHECK (
        period = date_trunc('month', period)::date
    ),

    state          TEXT NOT NULL CHECK (state IN ('computed', 'blocked')),

    -- R2/SC2: amount_usd is NULL if and only if the row is blocked. A real
    -- measured zero is state='computed', amount_usd=0.00 -- the two must
    -- never be conflated. This is the CHECK T5 AC2 names explicitly.
    amount_usd     NUMERIC(14, 2),
    CONSTRAINT cost_fact_blocked_amount_null CHECK (
        (state = 'blocked') = (amount_usd IS NULL)
    ),

    -- Same null-iff-blocked discipline applied to the reason text (plan.md
    -- Data Model Changes: "blocked_reason (null iff computed)"), so a
    -- blocked row always carries a reason and a computed row never does.
    blocked_reason TEXT,
    CONSTRAINT cost_fact_blocked_reason_null CHECK (
        (state = 'blocked') = (blocked_reason IS NOT NULL)
    ),

    method         TEXT,
    proxy_metric   TEXT,
    proxy_share    NUMERIC(9, 6),

    -- ADR-0004: set true on every other org's cell in a pool for a period
    -- when one in-scope org's proxy metric in that pool is unmeasurable.
    pool_degraded  BOOLEAN NOT NULL DEFAULT false,

    -- Nullable: a raw/manual write (e.g. a schema-level regression test, or a
    -- future manual correction) is not required to originate from a job_run.
    -- In normal operation every row from the orchestrator/C4 upsert path
    -- (T13/T15) carries a real run_id.
    run_id         BIGINT REFERENCES job_run (id),
    computed_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- UNIQUE(org_id, cost_type, vendor_slice, period) per plan.md's Data Model
-- Changes and T5 AC2 -- split into two partial indexes, matching the pattern
-- established in 0001_manual_bill_total.sql, because a plain multi-column
-- UNIQUE constraint in Postgres does NOT treat two NULLs as equal. vendor_slice
-- is NULL for four of the five cost_type values (only vendor_saas uses it);
-- a literal table-level UNIQUE(org_id, cost_type, vendor_slice, period) would
-- silently accept duplicate rows for the same (org, cost_type, period) in
-- every one of those four categories, breaking both this AC and T15's
-- upsert (ON CONFLICT needs a real arbiter to match on for those rows). The
-- two partial unique indexes below enforce true uniqueness in both cases.

CREATE UNIQUE INDEX IF NOT EXISTS cost_fact_uniq_vendor
    ON cost_fact (org_id, cost_type, vendor_slice, period)
    WHERE vendor_slice IS NOT NULL;

CREATE UNIQUE INDEX IF NOT EXISTS cost_fact_uniq_non_vendor
    ON cost_fact (org_id, cost_type, period)
    WHERE vendor_slice IS NULL;

-- Query-path indexes for R7 (range totals), R8 (org detail/trend), and R9
-- (gaps grouped by reason). Not literally required by T5's AC wording;
-- added because these are read patterns plan.md's C5 already commits to.
CREATE INDEX IF NOT EXISTS idx_cost_fact_period ON cost_fact (period);
CREATE INDEX IF NOT EXISTS idx_cost_fact_org ON cost_fact (org_id);
CREATE INDEX IF NOT EXISTS idx_cost_fact_state_reason ON cost_fact (state, blocked_reason);
