# ADR 0031 — Daily grain for `llm`/`infra_storage`/`infra_shared`/`data_pipeline` partially supersedes ADR-0003/0022/0023; `vendor_saas` stays monthly; the scheduler runs two concurrent grains under one lock

Status: accepted — architect decision 2026-07-22 (spec 003, `specs/003-daily-granularity-and-llm-vendor-split/`).
Governs spec 003 alongside ADR-0032 (LLM real-total + proxy share) and ADR-0033 (per-vendor/per-model
schema). **Partially supersedes** ADR-0003 (period = calendar month), ADR-0022 (run-target-period single
source of truth, at month grain), and ADR-0023 (trailing-window sweep = N single-period runs, at month
grain) — **for `llm`, `infra_storage`, `infra_shared`, and `data_pipeline` only**. All three named ADRs
remain in force, unchanged, for `vendor_saas` (sponsor decision, resolved OQ-B1, spec 003 R8). Append-only:
edits none of them on disk. Complements ADR-0017/0018 (dispatch), ADR-0019 (`finish_job_run` CAS),
ADR-0021 (prior-period recompute), ADR-0006 (cadence/hosting).

## Context

Spec 003 (R1–R8, G1) re-architects four of the five cost categories to **daily** grain, and permanently
exempts `vendor_saas` (Fathom/Notion/HubSpot), which keeps ADR-0003's calendar-month key indefinitely
(sponsor: "skip these 3", resolved OQ-B1). This is a **partial** supersession — the first in this series —
and the spec (R8, Dependencies item 9) explicitly requires it be recorded as such, not read as a blanket
reversal of the three prior ADRs.

The permanent `vendor_saas` carve-out forces a structural consequence the original spec draft did not
anticipate (spec 003 Dependencies item 9): the scheduler must run **two concurrent cadences/grains** — a
**daily** sweep for the four in-scope categories and the **existing monthly** sweep for `vendor_saas` —
without one corrupting the other's invariants. Verified against the live tree this pass:

- `worker/scheduler.py::run_sweep` resolves `sweep_periods()` (trailing `RECOMPUTE_BACKFILL_MONTHS`
  **months** + current month) and runs each **month** as one single-period `job_run` under one held
  advisory lock (`RECOMPUTE_ADVISORY_LOCK_KEY`). `_run_scheduled` calls `run_sweep` on the 6h
  `IntervalTrigger`. There is exactly **one** sweep shape today, and it is monthly.
- `app/db/migrations/0002_job_run.sql` pins `job_run.period` to month-start via
  `job_run_period_is_month_start` — a day-grain `job_run.period` **is rejected by the current schema.**
  Spec 003 Dependencies item 4 named only `cost_fact`'s CHECK and asserted "no column change needed"; it
  **missed** this `job_run` CHECK (and two more — see ADR-0033). A day-run cannot be recorded at all until
  this is relaxed.
- ADR-0022 §1/§3 require `job_run.period` == every produced `cost_fact.period` for that run, asserted
  before any write. This invariant is *preserved* by keeping each run single-grain (a day-run produces
  only day-period records; a month-run produces only month-period records), which the dual cadence does
  by construction.
- The advisory lock (ADR-0017/0018) assumes one grain/one sweep. A naive second (monthly) sweep loop
  contending the *same* lock would serialize the two cadences — acceptable for correctness, but it means
  the expensive daily Azure scan (see ADR-0032 / plan RK-D1) and the multi-hour Notion crawl (RK7) cannot
  overlap, and a mid-daily-sweep monthly tick returns `skipped_concurrent`.

## Decision

1. **Daily grain, scoped to four categories.** For `llm`, `infra_storage`, `infra_shared`, and
   `data_pipeline`, `cost_fact.period` denotes a single calendar **day**. The ADR-0022 single-source-of-
   truth invariant and the ADR-0023 sweep-of-N-single-period-runs contract are restated **at day grain**
   for these four: one `job_run` computes exactly one **day** for these categories; a scheduled tick's
   daily sweep covers a trailing window of recently-closed **days**. `vendor_saas` continues under
   ADR-0003/0022/0023 unchanged — one `job_run` computes exactly one **month**; its sweep is the existing
   trailing-window-of-months. ADR-0003's "recompute the current period to date in place" restates as
   "recompute the current **day** to date in place" for the four (R4) and stays "current **month** to
   date" for `vendor_saas`.

2. **A `job_run` carries an explicit grain.** `job_run` gains a `grain TEXT NOT NULL DEFAULT 'month'
   CHECK (grain IN ('day','month'))`, and `job_run_period_is_month_start` is replaced by a
   grain-conditional CHECK: `(grain='month') ⇒ period = date_trunc('month', period)`; `grain='day'`
   admits any calendar day. A `job_run` is single-grain; a day-run has `grain='day'`, a `vendor_saas`
   run has `grain='month'`. (Schema mechanics: ADR-0033 and plan Data Model Changes.) The grain column
   is not cosmetic — it is what lets the reaper (§5) and R12 job-status (§4) tell the two cadences apart
   without inspecting the period shape.

3. **Two sweeps, one lock, day-sweep-then-month-sweep, per tick.** `_run_scheduled` runs the **daily
   sweep first**, then the **monthly `vendor_saas` sweep**, both under **one continuously-held**
   `RECOMPUTE_ADVISORY_LOCK_KEY` acquisition (the existing hoist-the-lock-across-the-sweep discipline
   from ADR-0023 §2, extended to span both sweeps). This keeps the whole tick atomic against an
   unauthenticated `POST /api/refresh` (RK-DOS bound preserved: one tick at a time, both grains). The two
   sweeps do not contend the lock against *each other* (same holder). Rationale for a single shared lock
   rather than two independent locks: two locks would let a daily sweep and a monthly sweep run
   concurrently, doubling the peak fan-out to Sonic prod / Langfuse / the vendor APIs / Azure at once —
   the exact cost the single-flight lock exists to bound. Day-first ordering means the freshest,
   most-watched figures (the four daily categories) land before the long monthly Notion crawl.

4. **R12 "last run" is grain-aware.** `GET /api/job-status` continues to select the newest `job_run`, but
   the response distinguishes the newest **`grain='day'`** run (the four daily categories' freshness) from
   the newest **`grain='month'`** run (`vendor_saas` freshness). A `vendor_saas` monthly run's status must
   **not** masquerade as the headline freshness of the daily categories, and vice versa. Concretely: the
   status payload carries both a `last_daily_run` and a `last_monthly_run` block; the single headline is
   the newest `grain='day'` run (what a dashboard viewer of the four daily categories is watching). This
   is an extension of ADR-0023 §3's "newest row" rule, scoped by grain, not a reversal of it.

5. **Reaper (`MAX_RUN_AGE`) is sized per grain.** A day-grain run is bounded by one day's worst-case work
   (LLM: a few vendor/Langfuse calls; Azure: a full-subscription scan, plan RK-D1) — far shorter than a
   `vendor_saas` monthly run's Notion crawl (RK7, ~2.5–3.5h). Keeping one blanket 5h `MAX_RUN_AGE` would
   let a hung *day*-run linger up to 5h before the reaper catches it. The reaper therefore applies
   `get_job_run_max_age_hours()` (5h, unchanged) to `grain='month'` rows and a new, tighter
   `get_day_grain_job_run_max_age_hours()` (recommend **1.0h**, plan OQ-B4) to `grain='day'` rows. This is
   the day-grain restatement of ADR-0023 §4's single-period reaper sizing, split by grain; ADR-0023 §4's
   month sizing is unchanged for `vendor_saas`.

6. **Trailing-window constant is day-scale for the four.** `RECOMPUTE_BACKFILL_MONTHS` (default 2) stays
   in force for the `vendor_saas` monthly sweep. The daily sweep uses a new
   `DAILY_RECOMPUTE_BACKFILL_DAYS` (recommend **2**, plan OQ-B4): a small window because (a) the vendor
   Admin APIs restate a day's cost for at most ~24–48h after close, and (b) the daily Azure scan is
   expensive per day (RK-D1), so a wide day window multiplies that cost per tick. Both constants are
   env-tunable with the same fallback discipline as the existing getters.

7. **Historical month-start rows are preserved, not reinterpreted (R7).** Pre-cutover month-start
   `cost_fact` rows for the four categories remain valid under the relaxed CHECK (ADR-0033) and remain
   queryable. A category may thus carry both historical month-start rows and post-cutover day rows; the
   partial unique indexes key on `period` and treat them as distinct keys (no collision — plan Data Model
   Changes). Retroactive daily backfill of historical periods is **not** built (OQ-B2, plan; bounded by
   Azure Monitor's ~93-day metric retention for three of the four categories, and by unconfirmed Langfuse
   retention for `llm`).

## Consequences

- ADR-0003/0022/0023's decisions stand **in full for `vendor_saas`** and are restated **at day grain for
  the four**; no prior ADR is edited (append-only). Anyone reading `cost_fact` must read this ADR
  alongside the three: the grain of a row now depends on its `cost_type`.
- The dual cadence is explicit in the schema (`job_run.grain`) and the scheduler (two sweeps, one lock),
  not an emergent behavior a reader must reverse-engineer.
- ADR-0022's period-threading assertion still holds per run because each run is single-grain — a genuine
  strengthening, since a producer bug that emitted a mixed-grain batch now fails loudly (the assertion +
  the grain-conditional CHECK both reject it).
- **Cost / negative:** a 6h tick now does a daily sweep (`1 + DAILY_RECOMPUTE_BACKFILL_DAYS` days ×
  four categories, including a full Azure subscription scan per day — RK-D1) **and** the existing monthly
  sweep, serialized under one lock. Peak wall-clock per tick rises. `MAX_RUN_AGE` is now two constants;
  an operator tuning reaper behavior must set both.
- **Interaction with ADR-0021:** the trailing-window self-heal behavior is preserved at both grains (a
  late-recovering day flips Blocked→Computed on the next tick; a late `vendor_saas` bill still flips its
  month). ADR-0021's decision is unchanged; only the four categories' window is now day-scale.
- **Interaction with ADR-0020 (read API):** the read contract is month-granular today (`from_period`/
  `to_period` = `YYYY-MM`, month-over-month deltas). Spec 003 R5/R6 require day-level ranges and
  day-over-day deltas for the four, while `vendor_saas` stays month-grain in the same views — a
  **mixed-grain read contract** ADR-0020 did not contemplate. This ADR does not resolve the read/display
  reconciliation (OQ-A5, flagged to ux-designer + architect in plan.md); it only fixes the write/compute
  grain. A follow-on ADR will record the read-API grain contract once OQ-A5 is resolved with ux-designer.
- Does not reverse any prior ADR's decision; the set remains append-only.
