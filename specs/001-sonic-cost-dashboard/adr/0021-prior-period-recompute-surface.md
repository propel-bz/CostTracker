# ADR 0021 — Prior/closed periods need an explicit recompute surface; the current-month scheduler and R13 refresh alone never reach them

Status: accepted — architect decision 2026-07-18 (fourth architect pass). Complements ADR-0003
(period = calendar month, recompute current month in place), ADR-0017/ADR-0018 (out-of-band
dispatch, `202`), and ADR-0020 (read-API date-range contract). Supersedes/reverses nothing;
append-only.

## Context

ADR-0003 fixed the period as a calendar month and decided: *"Each scheduled (or on-demand) run
recomputes the current month to date in place… Prior months are recomputed only when a run is
explicitly targeted at them (e.g. a manual bill total arrives late for last month), again in
place."* Its Consequences state the normal timing plainly: the manual bills for storage,
shared-infra, data-pipeline, and each vendor bill **arrive after month close**, so those
categories legitimately stay Blocked *"until that month's total is entered (R6), then flip to
computed on the next run."*

Verified against the code on disk (2026-07-18), the **compute** path can already target any
period: `enqueue_run(period=…)` → `run_job(conn, …, period=period, …)` →
`run_orchestrator(period=…)` / `compute_llm_cost_facts(period=period.strftime("%Y-%m"))` all accept
a period; `manual_bill_total` / `cost_fact` / `job_run` are all keyed by an arbitrary `period`. But
**every invocation surface hard-codes the current month**:

- `RecomputeScheduler._run_scheduled()` calls `enqueue_run(...)` with **no** `period` →
  `current_period()` (`worker/scheduler.py`, verified).
- `RecomputeScheduler.trigger_now()` — documented in-code as R13's `POST /api/refresh` path —
  calls `enqueue_run(...)` with **no** `period` → `current_period()` (verified).
- tasks.md W3 / ADR-0017 §2 return `accepted (with run_id/period)` but specify **no period as an
  input** to `POST /api/refresh`.

**Consequence, concretely.** The exact workflow ADR-0003 describes has no execution surface. A
storage bill for month M is entered via the finops CLI with `--period M` **after M has closed** (as
ADR-0003 says bills are). M is now a *closed, prior* period. Nothing ever recomputes it: the
scheduler only ever advances to M+1, M+2, …; R13 "Run now" only ever recomputes the current month.
Month M's cells stay `state='blocked'` with the reason *"no manual_bill_total entered for
infra_storage / M"* — a reason that is now **factually false** — permanently. This is the project's
core defect (a shown state that no longer reflects reality) relocated onto the time axis: R9's gaps
view lists a Blocked cell whose stated cause has already been resolved, and R2/R6/G2 fail for the
single most common real-world case. It is invisible without hand-joining `manual_bill_total` against
`cost_fact`.

So ADR-0003's *"recomputed… when explicitly targeted"* is a decided **behavior with no owner**: no
component in plan.md, no task in tasks.md, and no shipped code provides the targeting surface, and
the shipped scheduler/`trigger_now` actively contradict it by pinning `current_period()`.

The decision still open is **not whether** prior periods recompute (ADR-0003 says they do) but
**through what surface** — and, because R13 is unauthenticated (ADR-0005), **how much historical
recompute an anonymous caller may trigger** (RK-DOS: each per-month recompute fans out to
Langfuse/Fathom/Notion; unbounded historical recompute widens that surface).

## Decision

1. **A period-targeted recompute is a first-class v1 surface, not something implied by the
   current-month scheduler.** Invariant: a `manual_bill_total` entered for a closed prior month is
   reflected on `cost_fact` for that month within a bounded, predictable delay, with **no human
   needing to know an internal "target period M" command**.

2. **The scheduler closes the gap automatically within a bounded trailing window.** Each scheduled
   run recomputes the current month in place (ADR-0003) **and additionally re-runs the trailing
   `RECOMPUTE_BACKFILL_MONTHS` closed months** (recommend **2** — covers the realistic "bill lands
   in the days/weeks after month close" window). A late bill therefore flips Blocked→Computed
   automatically on the next 6-hour tick with no manual targeting. Idempotent per the
   `UNIQUE(org_id, cost_type, vendor_slice, period)` upsert (R3): re-running a month whose bill is
   still absent simply re-writes the same Blocked rows.

3. **`POST /api/refresh` (R13) accepts an optional `period` (`YYYY-MM`), defaulting to the current
   month.** A supplied period must fall within the same bounded trailing window as (2); an older
   period returns an explicit **`400`** (aligned with ADR-0020's "explicit error, never a silent
   no-op/empty" discipline). This lets an operator force an immediate reflect of a just-entered bill
   without waiting for the tick, **without** opening arbitrary-depth historical recompute to an
   unauthenticated caller. The out-of-band dispatch and `202` contract (ADR-0017/ADR-0018) are
   unchanged; `period` is just another dispatch parameter, single-flighted by the existing advisory
   lock.

4. **No schema change.** `cost_fact.period`, `job_run.period`, and the whole compute path already
   carry an arbitrary period. This ADR is purely about which periods the invocation surfaces target.

## Consequences

- **Positive:** ADR-0003's decided behavior actually happens; the most common real workflow (bill
  lands after month close) self-heals within one scheduled tick; no stale-false Blocked reason
  lingers; no new operator ritual; no migration.
- **Cost / negative:** each scheduled run now does `1 + RECOMPUTE_BACKFILL_MONTHS` months of work.
  The dominant cost is the vendor crawl (RK7, Notion ~2.5–3.5h), but per-period vendor-word-count
  caching (RK7) means a closed month's counts are cached and its re-run is cheap after the first;
  only the LLM read and the manual-gate re-evaluation repeat. **`MAX_RUN_AGE` (ADR-0018 §4 /
  ADR-0019) must be sized against the multi-month run's worst case, not a single month's** — this
  ADR raises the reaper threshold floor.
- **Security:** bounding the `POST /api/refresh` period to the same trailing window keeps the
  unauthenticated-refresh DoS surface (RK-DOS) proportional — an anonymous caller cannot force
  recompute of years of history. Arbitrary-depth historical recompute, if ever needed, stays a
  finops-CLI operation (`enqueue_run(period=…)` already supports it) behind the deferred auth work
  (R14/R15), not an open endpoint.
- **Interaction with ADR-0020:** no read-side change — the read API already surfaces any recomputed
  prior month. A month flipped Blocked→Computed changes that month's period-over-period delta on the
  next read, which is correct, not a contract change.
- **Latent dependency (flagged, not resolved here):** recomputing month M's LLM requires Langfuse
  still serving month-M metrics. If Langfuse retention is shorter than the backfill window, a re-run
  could flip a previously-Computed LLM cell to Blocked (outage) — honest under ADR-0007, but a
  reason to keep the window modest (2 months), not large. Worth confirming Langfuse retention during
  the soak (V3).
- **Unbuilt (decided-but-unbuilt).** tasks.md must add: the trailing-window loop to the scheduled
  run (C8); the optional, bounded `period` input to `POST /api/refresh` (W3/C8). Tests: (a) a bill
  entered for last month flips that month Blocked→Computed on the next scheduled run with **no**
  manual period targeting; (b) `POST /api/refresh` with a `period` inside the window recomputes that
  month and returns `202`; (c) a `period` older than the window returns `400`, never a silent
  no-op; (d) `MAX_RUN_AGE` accounts for the multi-month run.
- Does not reverse any prior ADR; the set remains append-only.
