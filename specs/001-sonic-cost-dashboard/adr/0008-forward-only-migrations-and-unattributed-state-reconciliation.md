# ADR 0008: App-owned schema changes are forward-only migrations; reconcile `unattributed_llm` to ADR-0007 via a new migration

Status: accepted — ratified 2026-07-18. This is a pure technical-correctness decision with no
product-facing tradeoff (it implements a schema change already mandated by accepted ADR-0007;
the only alternative is leaving a known gap-vs-zero defect in place), so it did not require a
full sponsor decision-gate round — same category as ADR-0001/0003/0006, self-ratified by the
architect and confirmed here rather than escalated. References ADR-0007 (`accepted`, which
requires the schema change this ADR implements) and ADR-0001 (app-owned datastore boundary).
Supersedes nothing; edits no prior ADR. Needs QA verification that migration `0009` applies
cleanly on top of an environment where `0004` already ran.

## Context

Two facts collide.

**1. ADR-0007 (`accepted`) requires a schema change that the shipped schema does not have.** ADR-0007
§3 rules that unattributed LLM spend is period-level *Blockable*: when Langfuse is unreachable for a
period, `unattributed_llm` for that period must be a persisted `state='blocked'` row — **not** a
computed `$0`, and **not** an absent row. Its own Consequences section states plainly:
"`unattributed_llm`'s schema needs a `state` column (or equivalent) it didn't previously have."

But the shipped migration `app/db/migrations/0004_unattributed_llm.sql` models a computed-only row:
`amount_usd NUMERIC(14,2) NOT NULL`, no `state` column, and its own comment says that on the blocked
path "no row is written here at all for that period." That is exactly the behavior ADR-0007 forbids:
an absent row is indistinguishable from "no run has ever covered this period," and a persisted
computed `$0` would be a fabricated zero — both are the gap-vs-zero ambiguity this whole project
exists to eliminate, in the one figure R2's per-org-per-category model doesn't otherwise cover.
So the shipped schema is in direct contradiction with an accepted decision, and cannot be left as-is.

**2. Editing an already-applied migration in place does not work here, and would set a bad precedent.**
`app/db/migrate.py` records each applied migration's filename in a `schema_migrations` table and
skips any file already recorded. So editing `0004_unattributed_llm.sql` in place would be a silent
no-op on every environment where `0004` has already run — the runner would never re-execute it. The
change *appears* made in the repo but never reaches an existing database. `0004`'s own comment
already flags this class of hazard ("whichever migration actually runs FIRST wins the exact column
constraints; this must be reconciled … it is not self-resolving"), and the app's migration model has
no down-migrations. There is no ADR recording how app-owned schema evolves, so this is an unrecorded,
precedent-setting decision, not a one-off code fix.

## Decision

1. **App-owned schema changes are forward-only.** Every change to the app-owned datastore schema is a
   **new, higher-numbered, additive migration**. An already-numbered migration that may have been
   applied in any environment is treated as immutable — never edited or deleted to change already-
   shipped structure. (Purely pre-first-apply corrections to a migration that has provably never run
   anywhere are the only exception, and must be justified in the PR; the default is forward-only.)

2. **Reconcile `unattributed_llm` to ADR-0007 with a new migration `0009`.** It performs, additively:
   - `ADD COLUMN state TEXT NOT NULL DEFAULT 'computed' CHECK (state IN ('computed','blocked'))` —
     the `DEFAULT 'computed'` backfills existing rows (all of which are computed today), after which
     the default may be dropped so future inserts must state it explicitly.
   - `ADD COLUMN blocked_reason TEXT` with `CHECK ((state='blocked') = (blocked_reason IS NOT NULL))`.
   - `ALTER COLUMN amount_usd DROP NOT NULL` and add `CHECK ((state='blocked') = (amount_usd IS NULL))`
     — mirroring `cost_fact`'s null-iff-blocked discipline so the two tables enforce the same
     invariant.
   - `pct_of_llm` stays nullable (already correct: null when total LLM spend for the period is `$0`,
     per ADR-0007 §3).

3. **Wire the blocked-write path.** The orchestrator/persistence layer (C3/C4) must, on a Langfuse
   outage for a period, upsert a `state='blocked'` `unattributed_llm` row with a `blocked_reason`,
   in the same run, rather than skipping the write. This is a code change paired with `0009`, not a
   schema-only change.

## Consequences

- ADR-0007's unattributed-Blockable ruling becomes actually enforceable end-to-end; until `0009` and
  the C3/C4 write path land, W9 / `GET /api/unattributed` cannot honor ADR-0007 and a Langfuse outage
  renders as either a missing figure or (worse) a real-looking `$0`.
- Establishes migration discipline for the whole app: forward-only, additive, no in-place edits of
  applied migrations, no down-migrations relied upon. This is cheap now and expensive to retrofit
  after cost history and multiple environments diverge.
- `0009` must be verified to apply cleanly on top of an environment where `0004` already ran (the
  common case), *and* on a fresh database where `0004` and `0009` run back-to-back — the backfill
  default makes both paths safe, but QA must confirm, since the app has no rollback path if a
  migration half-applies.
- Does not touch Sonic production (ADR-0001 boundary intact) and does not touch the deferred auth
  migrations `0007`/`0008`, which stay held out of the v1 schema (ADR-0005 control 4).
- If a future decision ever needs to *reverse* structure (not just add), it requires its own
  superseding migration and, if it changes a recorded decision, its own ADR — this ADR does not
  authorize destructive rewrites of applied migrations.
