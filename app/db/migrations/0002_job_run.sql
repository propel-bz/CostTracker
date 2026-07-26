-- T5: job_run -- one row per worker run (scheduled or on-demand), R1/R12/R13.
--
-- Traces: R2, R3, R6, R7, R8, R9, R11, R12 (spec.md); Data Model Changes,
-- ADR-0001, ADR-0003 (plan.md).
--
-- Created before cost_fact/unattributed_llm in this migration sequence
-- because both reference job_run(id).

CREATE TABLE IF NOT EXISTS job_run (
    id            BIGSERIAL PRIMARY KEY,

    trigger       TEXT NOT NULL CHECK (trigger IN ('scheduled', 'manual')),
    triggered_by  TEXT,

    -- ADR-0003: the run targets exactly one calendar-month period, stored as
    -- the first of the month.
    period        DATE NOT NULL,
    CONSTRAINT job_run_period_is_month_start CHECK (
        period = date_trunc('month', period)::date
    ),

    status        TEXT NOT NULL DEFAULT 'running' CHECK (
        status IN ('running', 'succeeded', 'failed')
    ),
    started_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    finished_at   TIMESTAMPTZ,
    stats         JSONB
);

CREATE INDEX IF NOT EXISTS idx_job_run_period ON job_run (period);
CREATE INDEX IF NOT EXISTS idx_job_run_status ON job_run (status);
