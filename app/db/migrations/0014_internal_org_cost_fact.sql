-- Internal-org (65/780) INFORMATIONAL cost figures -- a NEW, SEPARATE table,
-- deliberately NOT a reuse of `cost_fact`.
--
-- Why a separate table rather than reusing `cost_fact` (flagged design
-- decision, per this ticket's own instructions -- not a silent choice):
-- several existing customer-facing queries read `cost_fact` with NO org_id
-- filter at all and would silently pick up any row this feature wrote for
-- org 65/780 if it landed in that same table -- e.g.
-- `app/web/costs_api.py::_cost_fact_org_ids` (`SELECT DISTINCT org_id FROM
-- cost_fact`, feeding the org-list/coverage surface), its gaps query
-- (`SELECT ... FROM cost_fact WHERE state = 'blocked'`), and
-- `app/verification/sc2_coverage.py`'s AC2 leak-detection scan (which treats
-- ANY cost_fact row for an org outside the resolved in-scope set as a
-- defect -- an informational org 65/780 row would make that check fail
-- permanently, not because of a real leak, but because of this feature).
-- This ticket's own scope explicitly excludes touching `app/web/*` (a
-- concurrently-running restyling agent owns that directory this ticket), so
-- adding a distinguishing flag/filter to those existing queries is not an
-- option here either. A wholly separate table means every existing
-- customer-facing query against `cost_fact` is provably unaffected -- zero
-- risk of inflating a customer-facing total or breaking R5/R18's existing
-- leak-detection tests -- with no follow-up change required anywhere else
-- for this ticket to be safe to ship. A follow-up ticket can decide how (or
-- whether) to surface this table's data in the dashboard/API.
--
-- Traces: this ticket's own spec ("compute and persist real cost figures for
-- Propel's own internal orgs org 65/780, additive/informational design (a)");
-- ADR-0014 (excluded-org LLM sessions dropped, never folded into
-- unattributed -- unaffected, still enforced in `app.compute.llm_cost`'s
-- customer-facing path); ADR-0027 (R5 exclusion mechanism, domain-based --
-- unaffected, still the sole authority for the CUSTOMER-facing in-scope set;
-- this table's two rows are a hardcoded, deliberate exception to that
-- mechanism, not a loosening of it).

CREATE TABLE IF NOT EXISTS internal_org_cost_fact (
    id             BIGSERIAL PRIMARY KEY,

    -- Deliberately NOT domain-resolved (unlike the customer in-scope set,
    -- ADR-0027): this table exists SPECIFICALLY for Propel's own two
    -- internal orgs, whichever numeric org_id they carry in the environment
    -- this row was computed against. Constrained to the two currently-known
    -- production ids -- see module docstring of
    -- `app.compute.internal_org_cost` for how a future environment-specific
    -- id would be handled (out of this ticket's scope: informational-only
    -- feature, not a second copy of ADR-0027's domain-matching machinery).
    org_id         INTEGER NOT NULL CHECK (org_id IN (65, 780)),

    cost_type      TEXT NOT NULL CHECK (
                       cost_type IN ('llm', 'infra_storage', 'infra_shared', 'data_pipeline', 'vendor_saas')
                   ),

    vendor_slice   TEXT CHECK (vendor_slice IN ('fathom', 'notion', 'hubspot', 'openai', 'anthropic')),
    CONSTRAINT internal_org_cost_fact_vendor_slice_matches_cost_type CHECK (
        CASE
            WHEN cost_type = 'vendor_saas' THEN vendor_slice IN ('fathom', 'notion', 'hubspot')
            WHEN cost_type = 'llm' THEN vendor_slice IN ('openai', 'anthropic')
            ELSE vendor_slice IS NULL
        END
    ),

    -- No month-start-only CHECK (unlike cost_fact's ADR-0031 grain split):
    -- this table mirrors whichever grain the informational figure's own
    -- source category already emits (day for llm/infra_storage/infra_shared/
    -- data_pipeline; month for vendor_saas) -- the caller is responsible for
    -- passing the right grain per category, same discipline `cost_fact`
    -- itself relies on its callers for.
    period         DATE NOT NULL,

    state          TEXT NOT NULL CHECK (state IN ('computed', 'blocked')),

    amount_usd     NUMERIC(14, 2),
    CONSTRAINT internal_org_cost_fact_blocked_amount_null CHECK (
        (state = 'blocked') = (amount_usd IS NULL)
    ),

    blocked_reason TEXT,
    CONSTRAINT internal_org_cost_fact_blocked_reason_null CHECK (
        (state = 'blocked') = (blocked_reason IS NOT NULL)
    ),

    method         TEXT,
    proxy_metric   TEXT,
    proxy_share    NUMERIC(9, 6),

    -- This table has no `pool_degraded` column: these are informational-only
    -- figures, never part of a customer-facing pool -- the "show but flag
    -- siblings" mechanism (ADR-0004/0009) has no meaning for a standalone
    -- informational row with no sibling cells in the same pool.

    run_id         BIGINT REFERENCES job_run (id),
    computed_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Mirrors cost_fact's own two-partial-index pattern (0003_cost_fact.sql) for
-- the identical reason: a plain multi-column UNIQUE does not treat two NULLs
-- as equal, and vendor_slice is NULL for four of the five cost_types.
CREATE UNIQUE INDEX IF NOT EXISTS internal_org_cost_fact_uniq_vendor
    ON internal_org_cost_fact (org_id, cost_type, vendor_slice, period)
    WHERE vendor_slice IS NOT NULL;

CREATE UNIQUE INDEX IF NOT EXISTS internal_org_cost_fact_uniq_non_vendor
    ON internal_org_cost_fact (org_id, cost_type, period)
    WHERE vendor_slice IS NULL;

CREATE INDEX IF NOT EXISTS idx_internal_org_cost_fact_period ON internal_org_cost_fact (period);
