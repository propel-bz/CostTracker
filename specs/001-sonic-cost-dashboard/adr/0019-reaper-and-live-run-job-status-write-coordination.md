# ADR-0019 — The zombie-run reaper and a live run's terminal write must coordinate: `finish_job_run` is a compare-and-set on `status='running'`, so a reaped run's later completion is a no-op, never a resurrection

Status: accepted — architect decision 2026-07-18 (second architect pass). Extends ADR-0018 §4 (the
zombie-`running` reaper) and ADR-0016 (whole-run failure rendering). Reverses neither; append-only.
Uses the existing `job_run` schema (`0002`) — requires no migration.

## Context

ADR-0018 §4 mandates a reaper: a `job_run` row whose `status='running'` and whose `started_at` is older
than `MAX_RUN_AGE` is reconciled to `status='failed'` ("presumed crashed"), so `GET /api/job-status`
(R12) never renders "a run is in progress" forever. ADR-0018 set `MAX_RUN_AGE` "safely above RK7's
~2.5–3.5h worst case, e.g. 6h" and left the reaper's write mechanism to implementation.

Reading the shipped terminal-write path (`app/persistence/job_run.py`) against that mandate surfaces a
concurrency gap ADR-0018 §4 does not close:

- `finish_job_run` (verified, lines 55–63) issues an **unconditional**
  `UPDATE job_run SET status=%s, finished_at=now(), stats=%s WHERE id=%s` — it never checks the row's
  current status.
- The reaper threshold bounds RK7's *estimated* worst case, and RK7 is explicitly expected to grow as
  vendor data grows (plan self-assessment #4). So a **legitimately-long-but-still-alive** run can cross
  `MAX_RUN_AGE` and be reaped to `failed` while it is still executing on the always-on worker.
- When that still-alive run later finishes, its unconditional `finish_job_run` overwrites the reaper's
  `failed` back to `succeeded` (or to its own `failed`). The row **flaps**, and a run an operator already
  saw reported as `failed` silently flips to `succeeded`.

This is the exact stale/incorrect-status pathology ADR-0016 and ADR-0018 exist to eliminate, re-entering
through an uncoordinated second writer. Two independent writers (the reaper and the run's own completion)
update the same `job_run.status` with no defined winner. That coordination is a correctness contract, not
an implementation detail: it decides what "the job status" *means* when a slow run and the reaper
disagree, and it sets the precedent for any future status-reconciliation sweep in this service.

## Decision

1. **`finish_job_run` becomes a compare-and-set.** Its `UPDATE` is guarded
   `... WHERE id=%s AND status='running'`. A run whose row was already moved off `running` (by the
   reaper) updates **zero rows**; the completion is a no-op that **cannot resurrect** a reaped row. The
   "exactly one terminal transition per run" invariant is enforced in SQL, not by assumption.
2. **The run detects a lost race and does not claim success.** `finish_job_run` returns the affected-row
   count; a zero-row terminal update means "this run was already reconciled (reaped) while I was still
   alive." `run_job` surfaces that as a distinct, non-`succeeded` `RunResult`/`EnqueueOutcome` and logs it
   (`run_id` was presumed-crashed by the reaper but completed at `<ts>`) — never `status="completed"` with
   a silently-ignored write.
3. **The reaper is itself a compare-and-set.** It reconciles with
   `UPDATE job_run SET status='failed', finished_at=now(), stats=... WHERE id=%s AND status='running' AND started_at < now() - MAX_RUN_AGE`.
   Two overlapping reaper paths (the next-run startup sweep and a read-time staleness check, both allowed
   by ADR-0018 §4) therefore cannot double-write or fight, and a run that finished cleanly a moment before
   the sweep is never reaped.
4. **First terminal writer wins, reaper included; the reaped reason is preserved.** Because §1 makes the
   late completion a no-op, the reaper's "presumed-crashed" reason (rendered per ADR-0016) stands as the
   row's terminal truth; the late run cannot rewrite history to look clean. Preferring the real outcome of
   a genuinely-slow run instead (letting a late success override a reap) is a *deliberate future change*
   under a superseding ADR — v1 chooses "first terminal writer wins" because it is the honest, race-free
   default: a run that outlived `MAX_RUN_AGE` is, by the threshold's own definition, indistinguishable
   from crashed at reap time.

This narrows `MAX_RUN_AGE`'s role: its only failure mode becomes a false-positive `failed` on a
genuinely-slow run — never a flapping status. That makes it safe to set conservatively high (favoring
"let slow runs finish") without reintroducing a stuck-`running` row, removing the knife-edge quality plan
self-assessment #4 flagged.

## Consequences

- **Positive:** `job_run.status` for any run has exactly one terminal value, written once, by whichever of
  {the run, the reaper} reaches it first under a SQL guard — no flip-back, no resurrection, no silent
  success for a run already reported failed. Completes ADR-0018 §4's honesty guarantee for the boundary
  case where the reaper and a live run overlap. No schema change (guards are `WHERE`-clause predicates and
  affected-row-count reads on existing columns; ADR-0008 untouched).
- **Negative / accepted:** a genuinely-slow legitimate run that crosses `MAX_RUN_AGE` is recorded `failed`
  ("presumed-crashed") even though it later completed. Its `cost_fact` writes still landed (they commit in
  their own transaction before `finish_job_run`, per `job_run.py`), so the *data* is correct while the
  *run status* is a false negative. Deliberate v1 trade (§4). Mitigation: set `MAX_RUN_AGE` above observed
  real run durations from `job_run` history once the soak (plan V3) runs, so the false-positive rate is
  measured, not guessed; revisit under a superseding ADR (e.g. a heartbeat/lease distinguishing "slow but
  alive" from "crashed") if it proves common.
- **Requires a concrete code change, not just a doc:** `finish_job_run` (`app/persistence/job_run.py`)
  updates unconditionally today — it must add the `AND status='running'` guard and return/act on the
  affected-row count. The reaper task (ADR-0018 §4) must use the compare-and-set form in §3. tasks.md
  carries both, plus a test that a run reaped mid-flight and then completing renders a single stable
  terminal status (not a flap).
- **Extends, does not reverse, ADR-0018 and ADR-0016;** append-only. Read ADR-0016 + ADR-0018 §4 +
  ADR-0019 together as the complete whole-run-status-honesty contract.
