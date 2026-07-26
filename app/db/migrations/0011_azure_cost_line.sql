-- AF2: azure_cost_line -- per-resource, per-period detail underlying the
-- Azure-sourced infra_storage/infra_shared/data_pipeline bucket numerators
-- (R6, R13). Written by app/persistence/azure_cost_line.py
-- (replace_period_lines: delete-then-insert per period, inside the caller's
-- transaction) so the gaps view can name the exact resource(s) responsible
-- for a degraded/blocked bucket, not merely say "degraded" (R6's test).
--
-- Traces: R6, R13 (spec.md); plan.md Data Model Changes (002).
--
-- bucket is nullable, unlike plan.md's literal DDL snippet, which is a
-- deliberate, cited deviation, not a silent reinterpretation: DG-AZ-R3
-- (sponsor-ratified 2026-07-20) persists R3-excluded Azure OpenAI /
-- AI-Foundry-Agents lines for audit with bucket = NULL (they belong in no
-- bucket sum), and tasks.md AC2 acceptance criterion 4 explicitly calls out
-- that this migration's CHECK must permit that NULL. The three-bucket
-- domain is otherwise unchanged from plan.md.
--
-- method's four honesty states mirror poc_azure_cost_usage.build_live_report
-- verbatim ('computed','approximate','assumed','unavailable'); the
-- azure_cost_line_unavailable_amount_null CHECK mirrors the POC's
-- None-iff-unavailable discipline, matching cost_fact's
-- null-iff-blocked pattern (0003_cost_fact.sql).

CREATE TABLE IF NOT EXISTS azure_cost_line (
    id             BIGSERIAL PRIMARY KEY,

    -- Nullable like cost_fact.run_id: a raw/manual write is not required to
    -- originate from a job_run, though in normal operation every row from
    -- the orchestrator's AC2 writer carries a real run_id.
    run_id         BIGINT REFERENCES job_run (id),

    -- ADR-0003: period is always the first day of the month.
    period         DATE NOT NULL,
    CONSTRAINT azure_cost_line_period_is_month_start CHECK (
        period = date_trunc('month', period)::date
    ),

    -- NULL exactly for R3-excluded Azure OpenAI / Agents-API lines, persisted
    -- for audit only (DG-AZ-R3) -- they are in no bucket's sum. Every other
    -- line is mapped to exactly one of the three Azure-sourced buckets
    -- (DG-AZ-MAP, DG-AZ-AIRBYTE).
    bucket         TEXT CHECK (
                       bucket IS NULL OR bucket IN ('infra_storage', 'infra_shared', 'data_pipeline')
                   ),

    resource_name  TEXT NOT NULL,
    resource_group TEXT NOT NULL,
    resource_type  TEXT NOT NULL,
    category       TEXT NOT NULL,

    -- Honesty states mirrored from the POC's per-line pricing outcome.
    method         TEXT NOT NULL CHECK (
                       method IN ('computed', 'approximate', 'assumed', 'unavailable')
                   ),

    -- 4dp: mirrors the POC's per-line precision, not cost_fact's 2dp.
    amount_usd     NUMERIC(14, 4),
    CONSTRAINT azure_cost_line_unavailable_amount_null CHECK (
        (method = 'unavailable') = (amount_usd IS NULL)
    ),

    note           TEXT NOT NULL DEFAULT '',
    computed_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Query-path index for the gaps view (R6): per-period, per-bucket lookups of
-- the degraded/blocked bucket's resource detail.
CREATE INDEX IF NOT EXISTS idx_azure_cost_line_period_bucket ON azure_cost_line (period, bucket);
