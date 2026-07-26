# ADR 0023 — A scheduled trailing-window tick is N single-period runs (one `job_run` per period) executed under one continuously-held lock, not one multi-period run; R12 "last run" is the newest run; `MAX_RUN_AGE` is single-month

Status: accepted — architect decision 2026-07-19 (sixth architect pass). Reconciles ADR-0021
(scheduler recomputes the current month **plus a trailing window** of closed months) with ADR-0022
(a run has **exactly one** target period, and `job_run.period` == every produced record's period).
Complements ADR-0003 (period = calendar month), ADR-0016 (whole-run `failed` rendering), ADR-0017/
ADR-0018 (out-of-band dispatch, `202`, in-process executor, singleton scheduler, zombie-`running`
reaper), and ADR-0019 (`finish_job_run` compare-and-set). Supersedes and reverses no prior ADR's
**decision**; it does **correct** one factual **consequence** ADR-0021 stated (its `MAX_RUN_AGE`
"multi-month run" sizing), recorded here per append-only discipline rather than by editing ADR-0021.

## Context

ADR-0021 and ADR-0022 were minted in separate passes and are individually correct, but their
composition was never specified — and, as decomposed into tasks.md, they contradict each other on the
same behavior:

- **ADR-0021 §2** decides each scheduled run "recomputes the current month in place **and additionally
  re-runs** the trailing `RECOMPUTE_BACKFILL_MONTHS` closed months." Its Consequences state that
  "`MAX_RUN_AGE` (ADR-0018 §4 / ADR-0019) must be sized against the **multi-month run's** worst case,
  not a single month's," i.e. `(1 + RECOMPUTE_BACKFILL_MONTHS) ×` the Notion-crawl worst case. That
  phrasing assumes **one `job_run` row** covering all the months in the window.
- **ADR-0022 §1** decides "a run has **exactly one** target period," and §3 asserts that **every**
  produced record's `period` equals the run's single `job_run.period`, raising before any `cost_fact`
  write on mismatch. Verified against the code (this pass): `app/compute/orchestrator.py::run_orchestrator(period)`
  produces `CostFactRecord`s for **exactly one** period, and `app/persistence/job_run.py::run_job`
  writes **one** `job_run` row with **one** `period`.

These cannot both hold for one `job_run`. A single `job_run` whose records span months M, M-1, M-2
violates ADR-0022 §1/§3 (records carry three periods; `job_run.period` is one value). Therefore, to
honor ADR-0022, the trailing window **must** be realized as **N separate single-period runs** — one
`job_run` row per targeted month — not one multi-period run. tasks.md already leans this way without
saying so: **C13 AC1** routes "each targeted month … through C14's single-source-of-truth seam" and
**C13 AC2** asserts per-month "`job_run.period` matches the flipped `cost_fact.period`," which is only
possible with one `job_run` per month. But **C10 AC1** and **C13 AC5** simultaneously require
`MAX_RUN_AGE` to cover a single "multi-month run," which is only coherent with one `job_run` for the
whole sweep. A developer implementing C13 cannot satisfy both readings.

Choosing N single-period runs (the only reading consistent with ADR-0022) leaves three things
undefined that are hard to reverse once R18 consumers and operators bind to them:

1. **R12 "single overall job status / last-completion time."** A scheduled tick now writes N `job_run`
   rows. R12/`GET /api/job-status` must name **which** row is "the last run." Undefined, the natural
   "newest row" could be a backfilled month, and a **whole-run** failure of an old backfilled month
   (e.g. Sonic-prod or app-DB unreachable mid-backfill; note a Langfuse **retention** gap for an old
   month is a *per-cell* Blocked under R4, not a whole-run failure) would render ADR-0016's "Last run
   **failed** at `<ts>`" headline even though the current month recomputed perfectly — a false alarm on
   the most-watched status.
2. **Single-flight lock scope across the sweep.** `worker/scheduler.py::enqueue_run` acquires **and
   releases** the advisory lock (`RECOMPUTE_ADVISORY_LOCK_KEY`) **inside each call** (verified, lines
   134/157). A naive loop of N `enqueue_run(period=X)` calls therefore acquires/releases the lock N
   times per tick. Between iterations, the unauthenticated `POST /api/refresh` (R13, ADR-0005) or a
   second scheduler fire could win the lock and interleave — so the sweep is **not atomic**, the
   "coalesce a mid-run trigger" guarantee (C8 AC3) holds only per-month, and the RK-DOS / RK7 cost
   bound (fan-out to Sonic prod + Langfuse/Fathom/Notion) can be doubled by an interleaving caller.
3. **Reaper sizing (`MAX_RUN_AGE`).** ADR-0018 §4 sized it for a single month (~2.5–3.5h crawl, "e.g.
   6h"). ADR-0021 raised it to `(1+N)×`. If each `job_run` is single-period, the reaper's per-row
   `started_at → now` age is bounded by **one** month's work again, so the `(1+N)×` sizing is wrong (it
   would let a genuinely-hung single-month run linger `running` up to `(1+N)×` longer than needed).

## Decision

1. **A scheduled tick is one logical *sweep* composed of N per-period *runs*, each its own `job_run`
   row.** The sweep resolves an ordered list of target periods — the trailing `RECOMPUTE_BACKFILL_MONTHS`
   closed months **oldest→newest, ending with the current month** — and runs each period as a distinct
   single-period run through ADR-0022's seam (`job_run.period` == that run's records' `period`). There
   is **no** multi-period `job_run`. `POST /api/refresh` and the finops CLI target a **single** period
   and are therefore a one-run sweep. This preserves ADR-0022 (each run one period) and ADR-0021 (the
   window is covered) without contradiction.

2. **The single-flight advisory lock is held once for the whole sweep, not re-acquired per month.** The
   sweep acquires `RECOMPUTE_ADVISORY_LOCK_KEY` **once**, runs all N per-period runs sequentially under
   that single hold, and releases once at the end. Concretely, the lock acquisition moves **up** from
   inside per-call `enqueue_run` to a sweep-level boundary (a sweep function that holds the lock and
   loops calling the `run_job(period=X)` path directly; per-call `enqueue_run` retains its own
   acquire/release for the single-run `POST /api/refresh`/CLI callers). This keeps the sweep **atomic**
   against an interleaving on-demand refresh: a mid-sweep `POST /api/refresh` returns
   `skipped_concurrent` (C8 AC3 unchanged), so RK-DOS/RK7 cost stays bounded to one sweep at a time.

3. **R12's "last run" is the run with the newest `started_at` (equivalently the current-month run,
   since the sweep ends on it).** `GET /api/job-status` (R12) selects the single newest `job_run` row
   and renders it per ADR-0016 (`succeeded`/`failed`/`running`, or reaped-`running`→`failed` per
   ADR-0018 §4). Because the sweep runs the current month **last**, a completed sweep's newest row is
   the current-month run — the intuitive "last run." A backfilled month's own success/failure lives in
   its own `job_run` row (visible in run history and, if a cell stayed Blocked, in R9's gaps view), and
   does **not** hijack the R12 headline. The one honest exception: if the process dies **mid-sweep**
   before the current-month run starts, the newest row is a backfill month's `running`/`failed` — R12
   then correctly reports that the sweep did not complete. R12 remains a **single** status; nothing here
   reintroduces the per-connector breakdown R12/ADR forbids.

4. **`MAX_RUN_AGE` (C10 / ADR-0018 §4 / ADR-0019) is sized for a *single-month* run, reverting
   ADR-0021's `(1+N)×` sizing.** Each `job_run` is single-period, so the reaper keys off each row's own
   `started_at → now` age, bounded by one month's worst case (RK7 ~2.5–3.5h + margin — ADR-0018 §4's
   original basis). This is a **correction of ADR-0021's stated consequence**, not of its decision:
   ADR-0021's trailing window still happens; only the reaper-sizing rationale changes, because the run
   granularity it assumed (one multi-month run) is not how the window is built. The **lock-hold
   duration** (Decision §2) *does* span the whole sweep (up to `~N × per-month`), but the lock
   auto-releases on `conn.close()` and is not what the reaper measures — the two clocks are distinct and
   must not be conflated.

5. **No schema change.** N single-period `job_run` rows use the existing `job_run` table exactly as one
   row does; `cost_fact.period`/`job_run.period` are unchanged; "newest row" is `ORDER BY started_at
   DESC LIMIT 1`. ADR-0008 (forward-only migrations) is untouched.

## Consequences

- **Positive:** ADR-0021 and ADR-0022 compose without contradiction; C13 is implementable against a
  single, unambiguous run-granularity contract; the sweep is atomic against unauthenticated refresh
  (RK-DOS bound preserved); R12 stays a single, intuitive "current-month last run" and no longer
  false-alarms on an old backfill month's whole-run failure; the reaper threshold returns to a tight
  single-month bound so a genuinely-hung run is caught promptly.
- **Cost / negative:** this changes where the advisory lock is acquired (sweep-level, not per
  `enqueue_run`), so it touches the **same** `worker/scheduler.py` / `app/persistence/job_run.py` seam
  that ADR-0022 (period threading), ADR-0017/0018 (dispatch), and ADR-0019 (`finish_job_run` CAS) all
  modify. It must be sequenced **with** ADR-0022's C14, before C13/C8 wire the sweep — four ADRs
  converging on one seam is a real coordination hazard (build as one change, not four tickets).
- **Interaction with ADR-0021:** decision unchanged; its "multi-month run" `MAX_RUN_AGE` consequence is
  corrected here (§4). Per append-only discipline ADR-0021 is **not** edited.
- **Interaction with ADR-0022:** honored exactly — each run is single-period and asserts
  `job_run.period` == records' `period`. This ADR only decides how **many** such runs a tick issues and
  how they share the lock and roll up into R12.
- **Interaction with ADR-0016 / ADR-0018 §4 / ADR-0019:** R12 selects the newest `job_run` and renders
  it per those ADRs; the reaper and `finish_job_run` CAS operate per-row exactly as decided, now over a
  known single-month age bound.
- **Unbuilt (decided-but-unbuilt).** tasks.md must: (a) make C13 build the sweep as an ordered
  oldest→newest loop of single-period runs under one held lock (lock acquisition hoisted to sweep
  level); (b) fix C13 AC5 / C10 AC1 to size `MAX_RUN_AGE` for a **single** month, not `(1+N)×`; (c)
  make W2's `GET /api/job-status` select the newest `job_run` (`ORDER BY started_at DESC LIMIT 1`) and
  add a test that a **failed old-backfill run does not** change the R12 headline when the newer
  current-month run succeeded; (d) add a test that a `POST /api/refresh` arriving **mid-sweep** returns
  `skipped_concurrent` (sweep atomicity). Sequence with C14 (ADR-0022) on the shared seam.
- Does not reverse any prior ADR's decision; the set remains append-only.
