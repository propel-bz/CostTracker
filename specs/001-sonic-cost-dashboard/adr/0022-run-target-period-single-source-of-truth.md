# ADR 0022 — A run's target period is a single source of truth threaded into both `job_run.period` and record production; `enqueue_run` must build the producer for the resolved period

Status: accepted — architect decision 2026-07-18 (fifth architect pass). Completes ADR-0021 (prior/closed
periods need a recompute surface) by fixing the seam ADR-0021 assumed already existed. Complements ADR-0003
(period = calendar month), ADR-0017/ADR-0018 (out-of-band dispatch, `202`, in-process executor). Supersedes
and reverses nothing; append-only. It does **not** change ADR-0021's decision (trailing-window recompute +
bounded refresh `period`) — it makes that decision actually implementable and closes a latent divergence bug
that predates it.

## Context

ADR-0021, plan.md (fourth pass), and tasks.md (C8 AC5, C13 Context, C6 AC7) all assert — explicitly as
"verified against the code on disk" — that a run's period threads through this chain:

> `enqueue_run(period=…)` → `run_job(conn, …, period=period, …)` → `run_orchestrator(period=…)` /
> `compute_llm_cost_facts(period=…)`

**This is verified against the source of truth (the code) to be false at the middle link.** Traced this pass:

- `app/persistence/job_run.py::run_job(conn, *, trigger, triggered_by, period, produce_records)` uses its
  `period` argument in **exactly one place**: `start_job_run(conn, …, period=period)`, which sets the
  `job_run.period` column. It then calls `records = produce_records()` — a **zero-argument** callable
  (`Callable[[], Sequence[CostFactRecord]]`) — and passes its own `period` into that call **nowhere**.
- `app/compute/orchestrator.py::run_orchestrator(*, …, period: date, …)` does accept a period, but `run_job`
  never calls it. `run_orchestrator` is invoked only inside the opaque `produce_records` closure, which is
  built separately — `worker/scheduler.py::default_produce_records_factory(**orchestrator_kwargs)` bakes a
  **fixed** `period` into `run_orchestrator(**orchestrator_kwargs)`. The producer's period is therefore
  **independent** of `enqueue_run`'s / `run_job`'s `period` argument.
- `app/persistence/cost_fact.py::_params` writes `cost_fact.period` from `rec.period` (the record's own
  period, i.e. the producer's baked-in period), while `cost_fact.run_id` references a `job_run` whose
  `period` came from `run_job`'s argument. The two period values reach `cost_fact` through two entirely
  independent inputs to `run_job`, with no cross-check.

So `job_run.period` and the computed `cost_fact.period` are set by two decoupled paths. Today they coincide
only because the two live callers (`_run_scheduled`, `trigger_now`) both let each side default to
`current_period()` at nearly the same instant — a coincidence, not a guarantee.

**Why this is load-bearing, not academic.** ADR-0021's fix is decomposed (tasks.md C8 AC5, C13) as "pass an
optional `period` through to `enqueue_run(period=…)`." Through the shipped seam that changes **only**
`job_run.period`; the producer, built by the scheduler's zero-arg factory, still computes the current month.
The result of implementing ADR-0021 literally against the current code is a run where:

- `job_run.period = M`, `job_run.status = succeeded` — false evidence that month M was recomputed, and
- `cost_fact` for month M is **untouched** — its cells stay `state='blocked'` with the now-factually-false
  reason RK-STALE-PRIOR-PERIOD describes.

That is RK-STALE-PRIOR-PERIOD surviving its own fix, now **camouflaged** by a succeeded `job_run` for M. A
month-granular read (R7/R8, ADR-0020) and the gaps view (R9) would still show M as stale-Blocked while the
job history "proves" M ran. This is strictly worse than the bug ADR-0021 set out to remove, and it is the
default outcome of the current wiring plus ADR-0021's stated mechanism. C6 AC7 verifies `run_orchestrator` in
isolation (true), but **no** artifact verifies the end-to-end `enqueue_run(period=M)` → `cost_fact.period=M`
chain — and it does not currently hold.

The decision needed is not *whether* prior periods recompute (ADR-0003/ADR-0021 settled that) but *how the
one target period reaches both the job record and the computation from a single source*, so they cannot
diverge — a contract every future run entry point (scheduler trailing-window loop, `POST /api/refresh`, the
finops CLI) will inherit.

## Decision

1. **A run has exactly one target period, and it is the single source of truth for that run.** The period a
   caller resolves (current month by default; a trailing-window month for C13/W3) must set **both**
   `job_run.period` **and** the `period` every `CostFactRecord` in that run carries. These may never be
   supplied as two independent values that happen to match.

2. **The producer is constructed from the resolved period inside the enqueue path, not handed in
   pre-bound.** The seam changes from "`enqueue_run` accepts a zero-arg `produce_records`" to "`enqueue_run`
   accepts a period-parameterized producer factory (`Callable[[date], Callable[[], Sequence[CostFactRecord]]]`)
   and builds `produce_records = factory(resolved_period)` after resolving the period." Equivalently,
   `run_job` may pass its `period` into `produce_records(period)`. Either form is acceptable; the invariant is
   that one resolved period value flows to both sides. `RecomputeScheduler` and the `default_produce_records_factory`
   convenience wiring are updated so the period is no longer baked into a closure at scheduler-construction
   time.

3. **The invariant is asserted, not assumed.** `run_job` (or the upsert boundary) verifies that every
   produced record's `period` equals the run's `job_run.period`; a mismatch raises before any `cost_fact`
   write — this is a producer/wiring bug (the same class `orchestrator._assert_full_coverage` already guards
   for coverage), and must never reach persistence. This makes a future divergence a loud failure, not a
   silent stale-cell bug.

4. **No schema change.** `cost_fact.period` and `job_run.period` already exist and already carry an arbitrary
   month. This ADR is purely about how the invocation seam threads one period value into both, and adds one
   consistency assertion. ADR-0008 (forward-only migrations) is untouched.

## Consequences

- **Positive:** ADR-0021's trailing-window (C13) and bounded `POST /api/refresh` `period` (W3) actually
  retarget the computation, so a late bill for a closed month M flips M's `cost_fact` Blocked→Computed as
  intended. The pre-existing latent divergence (a `job_run` labeled one month holding another month's facts)
  becomes structurally impossible and, if reintroduced by a future producer bug, fails loudly (§3).
- **Cost / negative:** this is a real code change to the `enqueue_run`/`run_job`/`RecomputeScheduler` seam
  and its tests, not a no-op — it must land **before or with** C13/W3, or those tickets ship the camouflaged
  stale-period bug. It touches the same shipped functions ADR-0017/0018 (dispatch) and ADR-0019
  (`finish_job_run` compare-and-set) also modify, so those changes must be sequenced/coordinated on the same
  seam.
- **Interaction with ADR-0021:** ADR-0021's Context claim that the compute path "can already target any
  period … verified" is corrected by this ADR: the *orchestrator* can, but the *enqueue/run_job seam* drops
  the period. ADR-0021's decision stands unchanged; only its stated mechanism is completed here. Per
  append-only discipline, ADR-0021 is **not** edited — this ADR records the correction.
- **Interaction with ADR-0018:** unchanged. The in-process executor still dispatches the run off the request
  thread; §2 only changes what the dispatched callable closes over (a factory + a period), not where it runs.
- **Verification:** an end-to-end test must assert `enqueue_run(period=M)` (or the scheduler's trailing-window
  invocation) produces `cost_fact` rows with `period=M` **and** a `job_run` with `period=M` — the specific
  chain no prior test covers. tasks.md must add this to C8/C13/W3 and strengthen C6/C7 so the period-threading
  invariant (§3) is exercised, not just `run_orchestrator` in isolation (C6 AC7).
- **Unbuilt (decided-but-unbuilt):** the seam change (§2), the consistency assertion (§3), and the
  end-to-end period-threading test. Sequence ahead of C13/W3.
- Does not reverse any prior ADR; the set remains append-only.
