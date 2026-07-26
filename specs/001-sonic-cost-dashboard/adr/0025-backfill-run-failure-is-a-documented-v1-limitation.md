# ADR 0025: A wholly-failed backfill run for a closed month has no dashboard-visible signal in
v1 — documented known limitation, not a defect

Status: accepted — ratified by sponsor 2026-07-19. Resolves tasks.md DG-CROSS-5. Same precedent
as ADR-0012 (zero-bill exception): a known gap against G2's honesty ideal, knowingly accepted for
v1 scope reasons, not silently shipped.

## Context

Under ADR-0023's trailing-window sweep model, each run recomputes the current month plus a
configurable number of trailing closed months (so a late-entered bill can self-heal a previously
Blocked cell). If a non-current-month backfill run fails wholly (Sonic or the app datastore
unreachable, an unhandled exception before any writes), v1 gives no dashboard-visible signal of
that failure: R12 deliberately shows only the newest/current-month run status (ADR-0023 §3), and
R9's gaps view shows each cell's currently-stored reason, which stays stale after a failed
backfill — e.g. a real bill is entered for closed month M, M's backfill run fails, and M's cells
keep showing "missing total" indefinitely even though the actual blocker (the missing bill) has
been resolved. No accepted ADR or spec requirement establishes a run-history or backfill-failure
surface in v1; ADR-0023 §3 points to a "run history" view that v1 does not build.

## Decision

Accepted as a documented v1 limitation. No run-history view, no backfill-failure signal, and no
gaps-view staleness marker ship in v1. A cell's Blocked reason may become stale after a failed
backfill attempt and will not visibly indicate that a re-check was attempted and failed.

## Consequences

- W7 (gaps view) and W10 (job status) build without this signal — no added scope.
- This is a real, known gap against the project's general honesty ideal (G2), accepted
  deliberately for v1 scope reasons — the same posture as ADR-0012's zero-bill exception, not a
  silent omission. Anyone debugging "why does this cell still say X when the bill was entered
  weeks ago" should check whether a backfill run for that period ever succeeded, which v1 does not
  surface anywhere.
- Flagged for reconsideration in a later sprint alongside ADR-0012, once real operating history
  shows how often stale-after-failed-backfill actually occurs in practice.
