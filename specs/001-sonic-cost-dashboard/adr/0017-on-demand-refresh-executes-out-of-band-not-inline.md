# ADR-0017 — The on-demand refresh (R13) executes out-of-band on the worker, never inline in the HTTP request

Status: accepted — architect decision 2026-07-18. Fills a gap the plan's C1/C5, RK-DOS, and RK7
left open; the shipped run path (`worker/scheduler.py`) is synchronous and no artifact specified
where an HTTP-triggered run executes. Supersedes nothing. Builds on ADR-0005 (unauthenticated v1,
control 3) and ADR-0006 (always-on worker), and does not reverse either.

## Context

- **R13 (amended):** anyone who can reach the app on the trusted network can trigger an immediate
  run via `POST /api/refresh` — no auth, no role check (ADR-0005). The R13 test is "trigger a run;
  confirm it starts and completes outside the regular cadence."
- **The one run path that exists is synchronous.** `worker/scheduler.py`'s `enqueue_run` acquires a
  **session-level** Postgres advisory lock on a single `conn` (`pg_try_advisory_lock`), then calls
  `run_job(..., produce_records())` **inline in the caller's thread**, then releases the lock and
  closes the conn — all before returning. `RecomputeScheduler.trigger_now` (documented in-code as
  "T20's `POST /api/refresh` calls this") calls `enqueue_run` inline. There is no thread pool, no
  executor, no queue, no background-task handoff anywhere in the module.
- **A run is long.** `produce_records` is the full orchestrator: it reads Sonic prod and fans out to
  Langfuse/Fathom/Notion. Per RK7, a Notion full crawl is ~2.5–3.5h; even with per-period vendor
  caching a cold run is minutes, and the pathological case is hours.
- **C5 is FastAPI (plan Architecture Overview); W3 wires `POST /api/refresh` to C8's enqueue path.**
  Neither plan.md, tasks.md (W3/C8), design.md, nor the code states whether the HTTP handler runs
  the compute **inline** or **dispatches** it. tasks.md W3 says only "enqueues via C8; the run
  starts/completes outside the 6h cadence." That ambiguity is the gap this ADR closes.
- **Why inline execution is unacceptable, concretely:**
  1. The request blocks for the entire run — guaranteed to exceed HTTP client, reverse-proxy, and
     platform gateway timeouts. The caller sees a timeout/5xx while the run may still be running or
     may be abandoned mid-write — a job-level relocation of the project's "is this real or not"
     ambiguity.
  2. The advisory lock is **session-scoped to the request's DB connection**. If the request is
     killed on timeout (or the ASGI worker recycled), lock release and transaction state become
     dependent on connection teardown timing — the single-flight guarantee (ADR-0005 control 3)
     becomes undefined exactly when it matters.
  3. Under RK-DOS, each inline trigger pins an ASGI worker/thread for hours. A handful of
     unauthenticated triggers can exhaust the web tier even before the rate limit is consulted —
     the DoS vector the rate limit was meant to bound is instead amplified by the execution model.

## Decision

1. **The on-demand run executes out-of-band from the HTTP request, on the always-on worker
   (ADR-0006) — not inline in the FastAPI handler.** The scheduled 6h path already runs on the
   worker via APScheduler; the manual (R13) path joins the **same execution locus**, not the web
   request thread.
2. **`POST /api/refresh` returns immediately** (HTTP `202 Accepted`) with the enqueue outcome —
   exactly one of `accepted` (a new run was dispatched, with its `run_id`/period),
   `skipped_concurrent` (a run is already in flight), or `rate_limited`. It **never** awaits run
   completion and never holds the HTTP connection open for the run.
3. **The single-flight advisory lock is evaluated at dispatch and held by the worker-side run's
   connection for the run's lifetime — never by a client-facing request connection.** The client
   observes progress and completion via `GET /api/job-status` (R12) and the ADR-0016 job states
   (`running` / last-completed / `failed` / never), not by blocking on the request.
4. **The web→worker dispatch seam is an implementation detail; the invariant is binding.** Acceptable
   realizations include: the web process writes a `queued` `job_run` row (or sets a pending flag) that
   the worker's loop claims and executes; or the worker exposes an internal enqueue that the web
   process calls and that returns **after dispatch, not after completion**. tasks.md picks the
   concrete mechanism (extend W3/C8). What is not acceptable: wiring `POST /api/refresh` straight to
   the blocking `enqueue_run`/`trigger_now` as they exist today.
5. **If web and worker are ever collapsed into one process,** the dispatch must still run the job off
   the request thread (a background executor), so this invariant survives that refactor.

## Consequences

- **Positive:** no HTTP timeout on refresh; ASGI workers are never pinned for the duration of a run
  (tightens RK-DOS, ADR-0005 control 3); the advisory lock is never orphaned on a dead client
  connection; scheduled and manual runs share one execution locus and one single-flight guard; R13's
  "starts and completes outside the cadence" is verified via job-status (R12/ADR-0016), consistent
  with R18 parity.
- **Cost / negative:** introduces a web→worker dispatch seam that must be built and tested — it did
  not exist in the shipped synchronous code. "Run now" becomes fire-and-forget, so the UI must
  reflect state via job-status polling (design OQ-R1-2 / OQ-R13-1), not a synchronous success banner.
- **Coupling:** this decision **depends on ADR-0006** — the always-on worker is the execution locus.
  If hosting ever moves to scale-to-zero, this ADR and ADR-0006 break together and both must be
  revisited. It **reinforces ADR-0005 control 3** (single-flight + rate limit as security controls,
  not merely correctness controls).
- **tasks.md must be extended** (not silently assumed): W3 asserts `POST /api/refresh` returns `202`
  without awaiting completion and never holds the request open for the run; C8 asserts the dispatch
  seam runs the job **off the request thread** and that the advisory lock is held by the worker-side
  run, not the request. The current `test`-covered `enqueue_run`/`trigger_now` synchronous behavior
  is correct for the **scheduler/worker** caller and must stay; what changes is that the **web**
  caller must not invoke it inline.
- **Does not reverse any prior ADR.** It records a decision the plan's exhaustive risk register
  missed; append-only, edits nothing.
