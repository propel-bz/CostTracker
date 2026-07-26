-- F7: reconcile `unattributed_llm` to ADR-0007 §3 (accepted) via a NEW
-- forward-only migration. `0004_unattributed_llm.sql` is left untouched --
-- ADR-0008 rules that editing an already-applied migration in place is a
-- silent no-op wherever `0004` has already run (app/db/migrate.py records
-- applied filenames in `schema_migrations` and skips them). See ADR-0008 for
-- the full rationale and tasks.md F7 for this ticket's acceptance criteria.
--
-- ADR-0007 §3: a Langfuse-unreachable period must persist a `state='blocked'`
-- `unattributed_llm` row (never an absent row, never a fabricated computed
-- $0). The shipped `0004` shape can't represent that: `amount_usd` is
-- `NOT NULL` and there is no `state`/`blocked_reason` column, so the
-- blocked-path code writes no row at all for that period today. This
-- migration is schema-only -- it does NOT wire the C3/C4 blocked-write path
-- (that is separate code, out of F7's scope per ADR-0008 point 3).
--
-- Traces: R2, R11 (spec.md); ADR-0007 §3, ADR-0008; RK-STALE-SCHEMA (plan.md).
--
-- Defensive-ALTER note (ADR-0008 consequences): `0004` uses
-- `CREATE TABLE IF NOT EXISTS`, so a different environment's `0004` could in
-- principle have landed with a slightly different shape (the app's own
-- history already produced one such variant -- see `0004`'s header comment
-- on `run_id` NOT NULL vs nullable). Every statement below is written so it
-- does not error if the target column/constraint already happens to exist:
-- `ADD COLUMN IF NOT EXISTS`, `DROP NOT NULL` (a no-op if already nullable),
-- and `DROP CONSTRAINT IF EXISTS` immediately before each `ADD CONSTRAINT`.
-- Postgres executes all statements in this file as a single implicit
-- transaction (simple-query protocol) and `app/db/migrate.py` commits only
-- after every statement succeeds, rolling back the whole file on any error
-- -- so a half-applied `0009` (some columns/constraints added, others not)
-- cannot occur; either every statement below lands, or none do.

-- ADD COLUMN state TEXT NOT NULL DEFAULT 'computed' CHECK (state IN
-- ('computed','blocked')): the DEFAULT backfills every pre-existing row
-- (all computed today, per `0004`'s own comment that no row is ever written
-- on the blocked path) so the NOT NULL + inline CHECK are satisfiable
-- against existing data in the same statement.
ALTER TABLE unattributed_llm
    ADD COLUMN IF NOT EXISTS state TEXT NOT NULL DEFAULT 'computed'
        CHECK (state IN ('computed', 'blocked'));

-- ADD COLUMN blocked_reason TEXT -- paired with a table-level CHECK below
-- (null iff computed / present iff blocked), mirroring cost_fact's
-- discipline (0003_cost_fact.sql: cost_fact_blocked_reason_null).
ALTER TABLE unattributed_llm
    ADD COLUMN IF NOT EXISTS blocked_reason TEXT;

ALTER TABLE unattributed_llm
    DROP CONSTRAINT IF EXISTS unattributed_llm_blocked_reason_null;
ALTER TABLE unattributed_llm
    ADD CONSTRAINT unattributed_llm_blocked_reason_null CHECK (
        (state = 'blocked') = (blocked_reason IS NOT NULL)
    );

-- ALTER COLUMN amount_usd DROP NOT NULL + CHECK ((state='blocked') =
-- (amount_usd IS NULL)): mirrors cost_fact's null-iff-blocked invariant
-- (0003_cost_fact.sql: cost_fact_blocked_amount_null) so both tables enforce
-- the same rule. `pct_of_llm` is untouched -- it is already nullable in
-- `0004` (null when total LLM spend for the period is $0, ADR-0007 §3).
ALTER TABLE unattributed_llm
    ALTER COLUMN amount_usd DROP NOT NULL;

ALTER TABLE unattributed_llm
    DROP CONSTRAINT IF EXISTS unattributed_llm_blocked_amount_null;
ALTER TABLE unattributed_llm
    ADD CONSTRAINT unattributed_llm_blocked_amount_null CHECK (
        (state = 'blocked') = (amount_usd IS NULL)
    );

-- Query-path index for the blocked/gaps read path (R9-style grouping),
-- matching the pattern already used on cost_fact
-- (0003_cost_fact.sql: idx_cost_fact_state_reason). Not literally named in
-- F7's AC text; added because W9/C5's blocked-unattributed read is the same
-- shape as cost_fact's.
CREATE INDEX IF NOT EXISTS idx_unattributed_llm_state_reason
    ON unattributed_llm (state, blocked_reason);
