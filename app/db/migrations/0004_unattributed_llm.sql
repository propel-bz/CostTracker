-- T9: unattributed_llm -- LLM cost that resolves to no org, per period.
--
-- Traces: R11 (spec.md); Component C3, `unattributed_llm` table, Data Model
-- Changes (plan.md).
--
-- Scope/collision note (read before touching this file): T5 ("App-owned
-- datastore: schema + migrations") owns the canonical app-owned schema and
-- landed concurrently with this ticket (0001-0003, 0005-0008 in this
-- directory are T5/T14's). A T5-authored `unattributed_llm` migration
-- (also numbered 0004) existed briefly during concurrent development and
-- was removed again by that same concurrent work before this ticket could
-- verify its final shape -- see the T9 completion report for the full
-- timeline. Rather than depend on a moving target, this migration creates
-- exactly the one table T9's acceptance criteria require, matching
-- plan.md's Data Model Changes column-for-column, with `CREATE TABLE IF NOT
-- EXISTS` so it defers harmlessly to a canonical T5 version if one lands
-- with a different constraint shape (e.g. run_id NOT NULL vs nullable) --
-- but note IF NOT EXISTS means whichever migration actually runs FIRST wins
-- the exact column constraints; this must be reconciled by whoever owns the
-- final T5 migration set, it is not self-resolving.

CREATE TABLE IF NOT EXISTS unattributed_llm (
    id           BIGSERIAL PRIMARY KEY,

    -- ADR-0003: period is always the first day of the month; one row per
    -- period, upserted in place on every run (R3 discipline applied to R11).
    period       DATE NOT NULL,
    CONSTRAINT unattributed_llm_period_is_month_start CHECK (
        period = date_trunc('month', period)::date
    ),

    -- Never NULL: even a genuinely zero-unattributed period is a computed
    -- $0.00 row (100% attribution), not an absent row. This table only ever
    -- holds LLM-computed periods -- on the Blocked path (Langfuse
    -- absent/unreachable) no row is written here at all for that period,
    -- since nothing was actually resolved (see T9 completion report).
    amount_usd   NUMERIC(14, 2) NOT NULL,

    -- NULL exactly when total LLM spend for the period (attributed +
    -- unattributed) is $0 -- the percentage is genuinely undefined (divide
    -- by zero), never fabricated as 0% or 100%. Mirrors design.md's stated
    -- resolution for OQ-R11-2; formal product-owner ratification is T3's
    -- job and is still open at time of writing -- see T9 completion report.
    pct_of_llm   NUMERIC(9, 6),

    run_id       BIGINT NOT NULL REFERENCES job_run (id),
    computed_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE UNIQUE INDEX IF NOT EXISTS unattributed_llm_uniq_period
    ON unattributed_llm (period);
