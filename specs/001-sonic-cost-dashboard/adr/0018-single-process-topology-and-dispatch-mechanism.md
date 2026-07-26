# ADR-0018 — Web and worker are co-located in one always-on process; on-demand refresh dispatches to an in-process background executor, not a DB queue

Status: accepted — architect decision 2026-07-18. Completes the one decision ADR-0017 §4 deliberately
left open ("the web→worker dispatch seam is an implementation detail; tasks.md picks the concrete
mechanism"). Builds on ADR-0006 (always-on worker) and ADR-0017 (out-of-band, `202`, off the request
thread), and reverses neither. Extends ADR-0016's whole-run-honesty principle to the `running` state,
which ADR-0016 did not cover. Depends on ADR-0008 (forward-only migrations) for the state it declines
to add.

## Context

ADR-0017 ruled that the R13 on-demand run must execute **out-of-band** on the always-on worker
(ADR-0006), that `POST /api/refresh` returns `202` immediately, and that the run must never execute on
the HTTP request thread. It then explicitly declined to pick **how** the web tier hands a run to the
worker, calling that "an implementation detail" for tasks.md, and listed two acceptable realizations:
(a) the web process writes a `queued` `job_run` row that a worker loop polls and claims, or (b) the
worker exposes an internal enqueue the web process calls.

That deferral is wrong to leave to a task breakdown, because the choice is not a detail — it fixes
three things that are hard to reverse and set precedent for all future async work in this service:

1. **The deployment-unit count.** One process (FastAPI + APScheduler co-located) vs. two (a web
   container and a separate worker container) directly changes what ADR-0006's "always-on,
   `minReplicas=1`" costs and monitors — one always-on replica or two — and what the failure domains
   are.
2. **The schema.** `job_run.status` today models `running | succeeded | failed` only (0002; ADR-0016).
   Realization (a) — the DB queue — requires a new `queued` state, which under ADR-0008 is a forward
   migration and a new claim/lease protocol (a worker must atomically claim a `queued` row without two
   workers claiming the same one). Realization (b) needs neither.
3. **The dispatch precedent.** Whatever pattern the refresh endpoint uses is the pattern the next
   async feature will copy. Choosing it deliberately, once, is cheaper than discovering it was chosen
   implicitly by the first person to wire W3.

Constraints that bear on the choice, from the code and prior ADRs as they stand:
- The service is low-traffic, internal-only (ADR-0005), single-tenant-operator. There is no scale
  pressure on the web tier in v1.
- ADR-0006 already commits to a single always-on replica.
- The single-flight guarantee is a **cross-process Postgres advisory lock** on a fixed key
  (`worker/scheduler.py` `RECOMPUTE_ADVISORY_LOCK_KEY`), not an in-memory guard — verified. It holds
  regardless of how many processes contend, so it does not force either topology.
- APScheduler's `BackgroundScheduler` (already used, `worker/scheduler.py`) runs jobs on a thread-pool
  executor inside the host process. A one-shot `add_job` (or a direct executor submit) runs a job off
  the calling thread within the same process — which is exactly ADR-0017's "off the request thread"
  invariant without needing a second process or a queue table.
- ADR-0017 §5 already anticipated a single-process world: "If web and worker are ever collapsed into
  one process, the dispatch must still run the job off the request thread." This ADR takes that as the
  v1 baseline rather than a contingency.

## Decision

1. **v1 runs as one always-on process** that hosts both the FastAPI app (C5) and the APScheduler
   `BackgroundScheduler` (C1), on the always-on host of ADR-0006. This is the single deployment unit;
   there is no separate worker container in v1.
2. **`POST /api/refresh` dispatches by submitting the run to the in-process background executor** (a
   one-shot APScheduler job / executor submit that calls the existing `enqueue_run` path), then returns
   `202` with the enqueue outcome — `accepted` / `skipped_concurrent` / `rate_limited` — **without
   awaiting completion** (ADR-0017 §2). The run executes on an executor thread, never the request
   thread (ADR-0017 §1, §5). **No `queued` `job_run` state and no DB-poll loop is introduced** — the
   in-process executor is the queue.
3. **The scheduler is a singleton.** Exactly one process in the deployment owns the 6-hour timer. The
   web server therefore runs with a **single worker** (`uvicorn --workers 1` / `gunicorn -w 1`, or an
   equivalent single-owner arrangement); running multiple ASGI workers, each with its own
   `BackgroundScheduler`, would fire N duplicate scheduled timers. The advisory lock would keep that
   *correct* (extras return `skipped_concurrent`) but it is wasteful and masks a misconfiguration —
   so single-worker is a stated deployment precondition, verified alongside ADR-0006's always-on check
   (plan V3/V4).
4. **A zombie-`running` reaper is mandatory, because this topology makes zombie-`running` rows more
   likely.** A hard process death mid-run (OOM, host loss, and — specific to co-location — a web
   redeploy while a run is in flight) leaves `job_run.status='running'` with no exception handler to
   mark it `failed`; the advisory lock auto-releases (session ended), so the next run proceeds, but the
   dead row lingers as `running`. Left alone, `GET /api/job-status` (R12) would render "a run is in
   progress" indefinitely — the same stale-status pathology ADR-0016 eliminated for the succeeded case,
   reappearing as running-forever. Therefore: a run whose `status='running'` and whose `started_at` is
   older than a bounded `MAX_RUN_AGE` (set safely above RK7's ~2.5–3.5h Notion-crawl worst case, e.g.
   6h) is treated as a crashed run — reconciled to `status='failed'` with an explicit
   "presumed-crashed" reason (by the next run's startup sweep and/or a job-status read-time staleness
   rule), and rendered per ADR-0016. This is the honest completion of ADR-0016 for the `running` state.

## Consequences

- **Positive:** one deployment unit, matching ADR-0006's single always-on replica; **no new schema
  state and no forward migration** (ADR-0008 untouched) — the in-process executor replaces a DB queue;
  ADR-0017's off-request-thread invariant is met with the machinery already in `worker/scheduler.py`;
  the cross-process advisory lock still guards single-flight, so the choice is safe even if a second
  process is added later.
- **Negative / precondition:** the web tier **cannot be horizontally scaled** in this topology without
  first extracting the scheduler, because duplicate in-process schedulers would multiply scheduled
  runs. This is acceptable for v1's internal, low-traffic profile but is the **explicit trigger to
  revisit**: if the web tier ever needs >1 worker/replica, split into the two-process topology and
  adopt ADR-0017's realization (a) (a `queued` `job_run` state + claim protocol) under a superseding
  ADR. Recorded so the limit is chosen, not discovered in an outage.
- **Negative:** co-location couples web availability to the running job — a web deploy/restart during a
  run kills that run (Decision §4's zombie case). The reaper (§4) contains the honesty impact; the
  liveness impact is bounded by the 6-hour cadence (the next scheduled run recomputes the current month
  in place, ADR-0003) and by re-triggering via R13.
- **Extends ADR-0016, does not reverse it:** ADR-0016 defined the `failed`-state contract but assumed
  something always transitions a dead run to `failed`; §4 supplies that transition for the hard-crash
  path. A reviewer should read ADR-0016 + ADR-0018 §4 together as the full whole-run-honesty contract.
- **tasks.md must be extended** (plan carries this): W3/C8 assert `POST /api/refresh` submits to the
  in-process executor and returns `202` without awaiting; a new task owns the zombie-`running` reaper
  (startup sweep + `MAX_RUN_AGE`) and a test that a run stuck `running` past `MAX_RUN_AGE` renders as
  ADR-0016 `failed`, not perpetual "in progress." The singleton-scheduler / single-worker precondition
  joins ADR-0006's deployment checks in V3/V4.
- **Does not reverse any prior ADR;** append-only. It closes ADR-0017 §4's open mechanism and completes
  ADR-0016 for the `running` state.
