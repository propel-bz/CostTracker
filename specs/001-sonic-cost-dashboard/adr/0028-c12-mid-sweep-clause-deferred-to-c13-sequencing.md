# ADR 0028: C12's mid-SWEEP loss clause is untestable until C13 lands — sequencing note, no product tradeoff

Status: accepted — self-ratifiable (same category as ADR-0008/0011/0016/0017/0027, each self-ratified
with no product tradeoff — NOT ADR-0026, which is sponsor-ratified and resolves an actual product
tradeoff, a different category): a mechanical consequence of tasks.md's own dependency graph, not a
design decision requiring sponsor sign-off.

## Context

C12's acceptance criteria (AC2, AC4) are worded to cover both a mid-RUN app-datastore connection loss
and a mid-SWEEP loss:

> AC2: "...A mid-SWEEP loss aborts the sweep with a defined outcome, does not leave the advisory lock
> held (auto-released on `conn.close()`), and the incomplete month's row is left for C10's reaper."
>
> AC4: "...a test kills the app-DB connection mid-run (**and mid-sweep**) and asserts a defined
> `EnqueueOutcome` with no leaked lock."

"The sweep" refers to C13's trailing-window loop of N single-period `run_job` calls under one
sweep-level held lock (ADR-0021/0022/0023) — it does not exist yet. `tasks.md`'s own dependency graph
confirms there is no ordering edge forcing C13 before C12: C12 lists `Depends on: C8` only; C13 lists
`Depends on: C8, C10, C14`. Neither depends on the other. C12 was picked up (and, per plan.md's
Addendum handoff #7, explicitly asked to expose a reusable swallow-and-log helper for C13's future
sweep-level `finally` to call) before C13's sweep loop was built, making the AC2/AC4 mid-sweep
sub-clause literally unbuildable and untestable at the time C12 is implemented: there is no sweep loop
in the repository for a "kill the connection mid-sweep" test to attach to.

This is a pure sequencing artifact of two tickets whose acceptance-criteria text was drafted together
(anticipating C13) but whose dependency graph does not force C13 first. There is no product question
here — nobody disputes that a mid-sweep loss should abort the sweep with a defined outcome and leave
the lock unleaked (C13 AC2 already states the sweep-level lock hold this depends on); the only
question is which ticket's test suite can actually exercise it, which is fixed by what code exists,
not by preference.

## Decision

1. **C12 ships the mid-run clause in full** (AC2's per-call `enqueue_run` case, AC1's swallow-and-log
   release, AC3's no-leaked-lock guarantee) with a real test
   (`tests/test_scheduler.py::LiveDbTests::test_c12_mid_run_app_db_connection_loss_returns_failed_outcome_no_leaked_lock`,
   plus a pure-unit reproduction in `PureTests`) — this part of AC2/AC4 does not depend on C13.
2. **C12 ships the sweep-reusable primitive** (`release_recompute_lock_swallowing_errors(conn, *,
   context)` in `worker/scheduler.py`) generic over any `conn`/`context`, already documented as the
   exact function a future C13 sweep-level `finally` must call rather than reinventing its own
   swallow-and-log (plan Addendum handoff #7). This is buildable and testable today independent of
   C13, and is done.
3. **C12's mid-SWEEP integration test is explicitly deferred, not silently dropped or falsely
   claimed done.** `tests/test_scheduler.py::PureTests::test_c12_ac2_ac4_mid_sweep_loss_blocked_on_c13`
   is added as an explicit `@unittest.skip(...)` naming C13 as the blocker, so the gap is visible in
   the test suite rather than absent from it. C13 is responsible for un-skipping/completing this test
   (or writing its own equivalent) once its sweep loop exists, using C12's already-shipped
   `release_recompute_lock_swallowing_errors` for the sweep-level release.
4. **No part of C13's sweep loop is built by this ADR or by C12.** C12's scope stays exactly what
   plan.md assigned it (mid-run hardening + the reusable release-swallow primitive); C13 remains the
   owner of the sweep loop itself, per tasks.md's existing `Depends on: C8, C10, C14` and its own
   acceptance criteria (C13 AC2 in particular: "The sweep-level lock `finally` swallow-and-logs
   release failures (C12 AC1)").

## Consequences

- C12 is reportable as complete against everything in AC1–AC4 except the mid-sweep integration test,
  which is mechanically blocked, not missing work — verifiers should not re-open C12 over the
  skipped test; cite this ADR instead.
- C13, when built, must either un-skip
  `test_c12_ac2_ac4_mid_sweep_loss_blocked_on_c13` (replacing its body with a real mid-sweep
  connection-kill test) or add its own equivalent covering the same AC2/AC4 mid-sweep clause — the
  clause must not quietly stay untested once C13 exists.
- If a future ticket reorders tasks.md so C13 precedes C12, this ADR's specific "which ticket hits
  this first" framing becomes moot, but the underlying point stands: an AC that names a component
  which doesn't exist yet needs an explicit skip/defer marker, not silent omission or a fabricated
  passing test against a stub.
