# Plan: Sonic Cost Dashboard — Standalone App + Automated Ingestion (v1)

Owner: architect · Status: DRAFT — **seventh architect pass 2026-07-19**, against the **AMENDED** spec.md
(sponsor sign-off 2026-07-18; auth/access-control deferred), reconciled to the ratified ADR set **0001–0024**
on disk, and **re-verified against the actual code on disk this session** (`app/`, `worker/`,
`app/db/migrations/`). This pass mints **no new ADR** (see "Why no ADR this pass").

> **Read this first — assessment before caveats.**
>
> **The dominant finding this pass is that the prior (sixth-pass) plan had drifted behind the code and behind
> the ADR set, while still asserting its stale claims as "re-verified this pass."** That is not a nitpick: a
> developer acting on the sixth-pass plan would have re-written work that already exists. Verified against the
> live tree this session:
>
> 1. **Migration `0009` EXISTS** (`app/db/migrations/0009_reconcile_unattributed_llm_state.sql`) and does
>    exactly what ADR-0008 required — adds `unattributed_llm.state`, `blocked_reason`, drops `amount_usd NOT
>    NULL`, adds the paired `CHECK`s. The sixth-pass plan asserts "`0009` **does not exist on disk** … `0001`–
>    `0008` only, re-verified via directory listing." **That claim is false.** F7's *schema* half is DONE.
> 2. **Migration `0010` EXISTS** (`0010_seed_allocation_rule.sql`) and seeds R10's allocation-rule text with
>    the RK4 provisional-proxy disclosure. F6's *seed* is DONE. The sixth-pass plan does not mention `0010` at
>    all.
> 3. **The web skeleton + shell EXIST** (`app/web/main.py`, `routes.py`, `render.py`, `nav.py`, `config.py`):
>    a FastAPI app, no auth gate, the five in-scope nav views as honest "no data yet" stubs, and a
>    route-table introspection seam (`app/web/routes.py::route_table`) that V2/R17 depend on. W1 and W4 are
>    BUILT. The sixth-pass plan calls C5/C6 "greenfield, not yet built" wholesale — half true: the **skeleton
>    and shell** exist; the **JSON API endpoints and the refresh dispatch** (W2/W3/W5–W10) genuinely do not.
> 4. **ADR-0024 is on disk** (F2 verified against the dev host; literal-prod verification deferred to V4). The
>    sixth-pass plan reconciles only to 0001–0023. Folded in below (Data Model, Integration Points I1,
>    Non-Approach, ADR Index).
>
> **Everything else the sixth pass flagged as LIVE/unbuilt, I re-confirmed as still true against the code**
> (numbered under Component Breakdown and Risks). The plan-vs-code drift is now tracked as **RK-DRIFT** and is
> the dominant *process* risk of this whole effort — see Risks. It is the same failure ADR-0024 was minted to
> fix (a claim recorded in a regenerable file that no downstream actor can trust), reappearing one layer up.
>
> **The load-bearing engineering seams remain unbuilt and unchanged in the code**, re-verified this session
> (anchor on the named symbol, not the line number — the repo is not under git and churns between sessions):
>
> - **RK-ORCH-UNWIRED (ADR-0011, still live).** `app/compute/orchestrator.py::build_default_cells` still
>   registers `infra_storage`/`infra_shared`/`data_pipeline` as `_not_implemented_producer` /
>   `NotYetImplementedCategory` placeholders that Block every in-scope org, even though
>   `storage_shared_infra.py` and `data_pipeline.py` exist and implement the pool math. A real run yields
>   genuine figures for only `llm` and `vendor_saas`. R2/R7/R8/SC2 are not satisfiable end-to-end for 3 of 5
>   categories until wired (C3/C4/C6).
> - **RK-PERIOD-DECOUPLED (ADR-0022, still live).** `app/persistence/job_run.py::run_job` uses its `period`
>   argument only for `start_job_run` (the `job_run.period` column) and then calls `produce_records()` with
>   **zero args**; `cost_fact.period` comes from `rec.period` in a separately-built producer closure. The two
>   period values reach the database through decoupled inputs. So ADR-0021's "pass a period to `enqueue_run`"
>   fix would relabel the `job_run` while the computation still runs the current month (C14).
> - **RK-DUP-UPSERT (ADR-0011 §2, still live).** A repo grep confirms three module-level writers into
>   `cost_fact` remain: `llm_cost.py::upsert_llm_cost_facts`, `storage_shared_infra.py::upsert_storage_
>   shared_infra_facts`, `data_pipeline.py::upsert_data_pipeline_cost_facts`, alongside the central
>   `app/persistence/cost_fact.py`. All three module writers must become return-only (C7).
> - **RK-STALE-SCHEMA — now only the WRITE-PATH half (ADR-0007 §3/ADR-0008).** The schema landed (`0009`),
>   but `llm_cost.py::upsert_unattributed_llm` still writes only `(period, amount_usd, pct_of_llm, run_id)` —
>   no `state`/`blocked_reason` — so a Langfuse outage still persists **no blocked row**. Migration `0009`'s
>   own comment says so: "schema-only … does NOT wire the C3/C4 blocked-write path." C9 is unbuilt.
> - **RK-STALE-PRIOR-PERIOD / RK-SWEEP-GRANULARITY (ADR-0021/0022/0023, still live).** `worker/scheduler.py`
>   `_run_scheduled`/`trigger_now` both call `enqueue_run(...)` with no period → `current_period()`; there is
>   no trailing-window sweep, and the advisory lock is acquired/released **inside** each `enqueue_run` call.
>   The sweep loop, the lock hoist, and the bounded refresh `period` are unbuilt (C13/W3/C8).
> - **RK-REAPER-RACE (ADR-0019, still live).** `finish_job_run` still issues an unconditional `UPDATE … WHERE
>   id=%s`; the compare-and-set on `status='running'` is unbuilt (C11), as is the zombie-`running` reaper
>   (C10, RK-ZOMBIE-RUN).
> - **RK-REFRESH-SYNC / dispatch (ADR-0017/0018, still live).** No `POST /api/refresh` route exists yet; the
>   web layer is HTML stubs only. The out-of-band in-process dispatch seam is unbuilt (C8/W3).
>
> **Security posture unchanged and still binding:** v1 shows real per-tenant financial data and holds a live
> Sonic read-credential with **zero login and zero role check** to anyone on the trusted internal network
> (confirmed sponsor decision, ADR-0005). The ADR-0005 compensating controls are mandatory deployment
> preconditions, verified by V4. Do not deploy without them (RK-SEC, RK-DOS).

This plan traces to `poc_org_cost_allocation.py` (approved PoC / reference formulas), `DATABASE_SCHEMA.md`
(source of truth for Sonic production — cross-checked for every prod claim), `notes.md` (live infra findings),
`constitution.md`, the five-category cost model fixed in the amended spec.md, and ADRs `0001`–`0024`. Every
section is titled with the spec.md requirement IDs it addresses.

---

## Build-status reconciliation (verified against code this session)

*(Traces: all of R1–R18. This table is the corrected map of "what exists" vs "what the sixth-pass plan
claimed." Treat every "BUILT" as "verify the call, not just the file, before you trust it" — RK-DRIFT.)*

| Area | Ticket(s) | Verified state on disk | Sixth-pass plan said |
|---|---|---|---|
| Migrations `0001`–`0006` | F1 | Present (schema files on disk) | applied — correct |
| `unattributed_llm` state reconciliation | F7 | **`0009` PRESENT** | **"not yet written"** — STALE |
| Allocation-rule seed (R10) | F6 | **`0010` PRESENT** | **not mentioned** — STALE |
| Auth migrations `0007`/`0008` | (deferred) | Present but held out of v1 schema | held out — correct |
| Web skeleton (FastAPI, no auth, route table) | W1 | **BUILT** (`app/web/main.py`, `routes.py`) | "greenfield" — STALE |
| Dashboard shell + 5-view nav + R17 absence | W4 | **BUILT** (HTML stubs, `"data": "not_yet_available"`) | "greenfield" — STALE |
| JSON read API (`/api/costs`, `/gaps`, …) | W2/W5–W10 | **NOT built** (no `/api/*` route exists) | "not yet built" — correct |
| On-demand refresh endpoint + dispatch | W3/C8 | **NOT built** (no `POST /api/refresh`) | "not yet built" — correct |
| Orchestrator wiring of 3 pool categories | C3/C4/C6 | **NOT wired** (placeholders remain) | "not wired" — correct |
| Run-period single-source-of-truth seam | C14 | **NOT built** (`produce_records()` zero-arg) | "not built" — correct |
| Sole-writer cleanup (remove module upserts) | C7 | **NOT done** (3 writers remain) | "not done" — correct |
| Unattributed blocked-write path | C9 | **NOT built** (no `state` written) | "not built" — correct |
| Trailing-window sweep + lock hoist | C13 | **NOT built** (`current_period()` only) | "not built" — correct |
| `finish_job_run` CAS + zombie reaper | C10/C11 | **NOT built** (unconditional `UPDATE`) | "not built" — correct |
| ADR-0024 (F2 dev-host verification) | F2/V4 | **On disk** | **not referenced** — STALE |

---

## Architecture Overview

*(Traces: G1–G5, R1, R3, R4, R13, R18; Non-Goals "no shared-prod migration", "no SSO". Deferred: R14/R15.)*

A **standalone service** on Sonic's trusted internal network — cooperating parts over one **app-owned
datastore**, never writing to Sonic production, running as **one always-on process** in v1 (ADR-0018):

1. **Ingestion/compute worker** — runs the five-category allocation on a 6-hour schedule (R1) and on demand
   (R13). A productionized descendant of the approved PoC: same formula cards, same "computed-or-blocked,
   never silent $0" discipline, computing **all in-scope orgs at once** and **persisting** results. Runs on an
   **always-on host** (ADR-0006). Implemented but **partially unwired** (`app/compute/*`, `worker/*` —
   RK-ORCH-UNWIRED). It is also the execution locus for the on-demand refresh (ADR-0017): the API dispatches
   to it in-process, off the request thread (ADR-0018). Each scheduled tick is intended to be a **sweep** that
   recomputes the current month plus a bounded trailing window of closed months (ADR-0021), realized as N
   single-period runs under one held lock (ADR-0023), each targeted month actually reaching the computation
   (ADR-0022). **All three of these are decided-but-unbuilt.**
2. **App-owned datastore** — a dedicated PostgreSQL database holding cost facts, blocked records, manual bill
   totals, job history, and allocation-rule text. **Not** Sonic's shared production Postgres (Non-Goal;
   ADR-0001). Migrations `0001`–`0006` (core schema), **`0009`** (`unattributed_llm` state reconciliation —
   **now on disk**, ADR-0008) and **`0010`** (allocation-rule seed — **now on disk**, R10) apply; `0007`/`0008`
   (auth) are held out of the v1 schema per ADR-0005. ADR-0018/0021/0022/0023 add **no schema**.
3. **Read API (JSON)** — every dashboard view is a thin renderer over a JSON endpoint; the JSON is the
   contract and is independently callable (R18). Its date-range surface is fixed by **ADR-0020**
   (month-granular, period-aligned, `400`-on-malformed). **Skeleton exists (W1); endpoints unbuilt (W2/W5–
   W10).**
4. **Dashboard UI** — server-rendered pages over the Read API. **No login gate in v1** (R14/R15 deferred);
   every page and endpoint is open on the trusted network (ADR-0005). **Shell exists (W4); real per-view
   content unbuilt (W5–W10).**

**Deployment topology (ADR-0018):** in v1 the Read API/UI (FastAPI) and the compute worker (APScheduler
`BackgroundScheduler`) are **co-located in a single always-on process** — one deployment unit matching
ADR-0006's `minReplicas=1`. The scheduler is a **singleton** (run the web tier with a single worker), and the
on-demand refresh dispatches to the in-process background executor rather than a DB-backed queue.

**Source systems are read-only.** The worker reads Sonic production Postgres (org identity, session→org,
warehouse storage bytes, pipeline row counts, vendor org-join tables) strictly read-only, and reads three
external HTTP APIs (Langfuse v1 Metrics, Fathom, Notion). It writes only to the app-owned datastore. Nothing
here sits in Sonic's request or job path (project-brief non-intrusiveness guarantee). **Per ADR-0024, F2's
read-only/timeout/write-rejection mechanism is verified against whatever `SONIC_DATABASE_URL` resolves to
(currently the dev host); literal named-production verification is deferred to V4 — not skipped.**

```
[Sonic prod Postgres]  (read-only)          [Langfuse v1] [Fathom API] [Notion API]
        |                                          |          |            |
        +---------------------+--------------------+----------+------------+
                              v
                   [Ingestion/compute worker] --(6h schedule R1 / on-demand R13, dispatched not inline)
                              |  writes only        always-on host (ADR-0006, ADR-0017, ADR-0018)
                              |                     intended: sweep of N single-period runs (ADR-0021/0023) — UNBUILT
                              |                     one target period -> job_run.period AND cost_fact.period (ADR-0022) — UNBUILT
                              v
                   [App-owned Postgres]  <---- [manual bill totals, entered offline via CLI]
                              |
                   [Read API (JSON, R18)]        <-- no auth in v1 (ADR-0005); POST /api/refresh -> 202 dispatch (UNBUILT)
                              |
                   [Dashboard UI]                <-- shell built (W4); per-view content UNBUILT (W5-W10)
```

**Language/stack:** Python (PoC, `psycopg2`, `requests`, APScheduler baseline); **FastAPI** for the web layer
(the API-is-the-contract design R18 makes a JSON-first framework the clean fit; it serves the server-rendered
pages from the same handlers — verified present in `app/web/main.py`). Reversible, low-precedent; recorded so
the developer does not re-derive it, deliberately **not** given an ADR.

---

## Component Breakdown

### C1 — Scheduler *(R1, R13)* — implemented; sweep/lock-hoist UNBUILT
Owns cadence. `worker/scheduler.py::RecomputeScheduler` runs a 6-hour `IntervalTrigger`, stays off Sonic's
`cron`/`pg_cron` (app-local APScheduler), and enforces **single-flight concurrency** via a Postgres advisory
lock on the app-owned datastore (`pg_try_advisory_lock`, key `RECOMPUTE_ADVISORY_LOCK_KEY = 5_820_231_001` —
verified). A concurrent trigger returns `skipped_concurrent`, never a second parallel write. `enqueue_run` is
the single shared path for the scheduled job and the on-demand caller (`trigger_now`).

Three seams need work, all re-verified against the code this session:
- **RK-STALE-PRIOR-PERIOD (ADR-0021):** `_run_scheduled` and `trigger_now` call `enqueue_run(...)` with **no**
  `period`, defaulting to `current_period()`. The trailing-window loop is unbuilt (C13).
- **RK-PERIOD-DECOUPLED (ADR-0022):** even the seam ADR-0021 rides on is broken — `enqueue_run`'s `period`
  reaches only `run_job`'s `start_job_run`; `run_job` calls `produce_records()` with zero args, so the
  records' period comes from the producer closure built by `default_produce_records_factory`, independent of
  `enqueue_run`'s `period`. Passing a `period` relabels the job but does not retarget the computation (C14).
- **RK-SWEEP-GRANULARITY (ADR-0023):** per-call `enqueue_run` acquires/releases the advisory lock **inside**
  each call, so a naive loop would re-acquire per month and let an unauthenticated `POST /api/refresh`
  interleave mid-sweep (RK-DOS/non-atomic). ADR-0023 hoists lock acquisition to a sweep-level boundary:
  acquire once, loop the per-period `run_job(period=X)` calls under that hold (oldest→newest), release once.
  R12's "last run" is the newest `job_run` (the current-month run). **`MAX_RUN_AGE` is single-month** (ADR-0023
  §4, correcting ADR-0021's `(1+N)×`). Unbuilt (C13).

**Hosting (ADR-0006):** the in-process timer is valid only on an always-on host; on scale-to-zero the timer
never fires and R1/SC3 silently fail. Load-bearing.
**Dispatch (ADR-0017/0018):** `POST /api/refresh` must **submit to the in-process executor** off the request
thread and return `202`; it must **not** call the blocking `trigger_now` inline (a run includes the ~2.5–3.5h
Notion crawl, RK7). Unbuilt (C8/W3).
**Zombie reaper (ADR-0018 §4):** a `running` row older than `MAX_RUN_AGE` is reconciled to ADR-0016 `failed`;
reaper↔live coordination is a compare-and-set (ADR-0019). Unbuilt (C10/C11).

### C2 — Source adapters *(R2, R4, R5, R11)*
One adapter per source, each "pure live" (assumes its credential is present); the live-vs-blocked *decision*
lives only in the orchestrator (C3), never inside an adapter:
- `SonicDB` (read-only): in-scope org list (`sonic.organisation WHERE active` minus R5 exclusions 65/780 →
  **13 orgs**, `app/compute/org_scope.py`), storage bytes via `pg_total_relation_size`, pipeline rows via
  `<schema>.reporting_ingestion_runs`, `sonic.client_meetings` (Fathom join), `sonic.client_notion` (Notion
  join), `sonic.chat_sessions` (session→org). A missing `reporting_ingestion_runs` is a distinct table-absent
  condition, **never a silent 0** (R2/RK5).
- `LangfuseSource`: v1 Metrics API, cost grouped by `sessionId`, with the PoC's 1000-row weekly re-chunk guard
  (do **not** "upgrade" to v2 — v2 forbids grouping by `sessionId`; `notes.md` §3.1). `app/compute/llm_cost.py`
  builds an adaptive re-chunk with a durable data-quality note on residual cap-hit (RK6).
- `FathomSource`, `NotionSource`: transcript / page word counts; a missing API key is a blockable condition,
  never an empty result that computes to 0. Asymmetry: Fathom fetches in one batched call (any failure blocks
  the whole Fathom slice); Notion fetches per org (a single org's failure isolates, R4). **Per-period vendor
  caching (RK7, F4 AC4) is a precondition for ADR-0021's trailing-window sweep** — without it, a closed
  month's re-run re-crawls Notion for hours per backfilled month.

### C3 — Allocation orchestrator *(R2, R4, R5, R6, R11)* — isolation engine real; 3/5 producers UNWIRED
For each in-scope org × category it must produce **exactly one** of a computed fact or a blocked record (R2),
isolating any per-cell failure so the run always completes (R4). The generic isolation engine (`run_cells` +
`_assert_full_coverage`) is real and exercised (`app/compute/orchestrator.py`) — `_assert_full_coverage` raises
on any missing/duplicate/unexpected cell, so a malformed batch never reaches persistence. Shared-pool ratios
(storage-byte, row-count, word-count, spend-share) are computed **over in-scope orgs only, with 65/780 removed
from both numerator and denominator** (R5). Vendor/SaaS is three independent sub-slices; a missing bill blocks
only its slice (R6).

- **RK-ORCH-UNWIRED (ADR-0011, re-verified live):** `build_default_cells` still registers `infra_storage`/
  `infra_shared`/`data_pipeline` as `_not_implemented_producer` placeholders (`NotYetImplementedCategory`)
  that Block every in-scope org, even though `storage_shared_infra.py`/`data_pipeline.py` exist and implement
  the ADR-0004/0009 math and are simply never called. **ADR-0011 rules them in** — wire the two modules into
  `build_default_cells`/`run_orchestrator`, thread `pool_ruling`/denominators, remove the placeholders
  (C3/C4/C6). Note the module docstring still reads "ADR-0004 status is still 'proposed'" — stale relative to
  the ADR file (`accepted`); QA must verify against ADR-0004 **as accepted**.
- **Unattributed LLM + excluded-org handling (R11; ADR-0014 `accepted`):** unattributed = sessions whose
  `sessionId` resolves to **no** org — its own bucket, never folded into an org, never dropped (R11). A
  session resolving to an excluded org (65/780) is **dropped entirely** (ADR-0014). Verified: `llm_cost.py`
  `resolve_org_costs` accumulates into `unattributed` only when `session_to_org.get(session_id) is None`; an
  excluded org's session never appears in `in_scope_org_ids`. No code change for ADR-0014; QA confirms with a
  65/780 fixture (C2 AC3), not the comment.
- **OQ-R11-2 (RESOLVED by ADR-0007 §3):** when total LLM spend is genuinely `$0`, `llm_cost.py` stores
  `pct_of_llm = None`; render `"n/a"` / `pct_of_llm: null`, **never** `0%`. W9 builds against this
  (DG-R11-PCT is a one-time documentation reconciliation, not a reopen).
- **Denominator-honesty (ADR-0004/0009 "show-but-flag"):** an unmeasurable in-scope org's cell is blocked
  **and** every sibling cell in that pool/period is flagged `pool_degraded=true`, across **all five** proxy
  pools including Fathom/Notion word-count share.
- **Numerator behavior (ADR-0012 `accepted`):** when a bill is present-nonzero but the measured pool total is
  genuinely 0, the shipped code allocates `$0.00 Computed` to every measurable org. The sponsor **knowingly
  accepted** this over the stricter Block, flagged for next-sprint reconsideration; ADR-0015 keeps the
  exception's inputs unexposed. **Do not change the `total == 0` branch to Block.**
- **Ordering constraint (verified, load-bearing):** HubSpot's spend-share denominator input
  (`compute_allocated_so_far_excl_vendor`) is `None` for any org where any of `llm`/`infra_storage`/
  `infra_shared`/`data_pipeline` is not Computed. `run_orchestrator` runs the four non-vendor cells first,
  derives HubSpot's denominator from their output, then runs vendor_saas. HubSpot cost is transitively coupled
  to the sparsest upstream category — RK-HUBSPOT-CASCADE (sponsor-confirmed, ADR-0013). **While C3/C4 stay
  unwired, HubSpot Blocks nearly everything even with a bill present** — expected, but only legible under C6.
- **Period-parametricity (ADR-0022):** `run_orchestrator` correctly stamps each `CostFactRecord` with its
  `period` argument and produces records for **exactly one** period per call (verified) — which is why
  ADR-0023's sweep must issue one run per month. The period-threading defect is upstream, at the
  `enqueue_run`/`run_job` seam (C1/C7/C14) — do not "fix" it inside the orchestrator.

### C5 — Read API *(R7–R13, R18)* — skeleton built (W1), endpoints UNBUILT
`app/web/main.py::create_app` exists (FastAPI, no auth gate) and `app/web/routes.py::route_table` gives V2 its
R17 introspection seam. What exists today is the **shell**: `/`, `/totals`, `/orgs`, `/gaps`,
`/allocation-rules`, `/unattributed` each render an honest "no data yet" stub (`"data":
"not_yet_available"`). **No `/api/*` JSON endpoint and no `POST /api/refresh` exist yet.** The endpoints below
are the unbuilt W2/W3/W5–W10 work:
`GET /api/costs` (totals by org × category over a range, PoP delta, R7);
`GET /api/costs/{org_id}` (org detail across all five categories with trend, R8);
`GET /api/gaps` (all blocked records grouped by reason, R9);
`GET /api/allocation-rules` (per-category method, R10 — data now seeded by `0010`);
`GET /api/unattributed` (raw $ and %, no severity, R11);
`GET /api/job-status` (single overall last-run status/timestamp, R12);
`POST /api/refresh` (on-demand run, R13 — no role restriction; rate-limited + single-flight; dispatches to the
in-process executor and returns `202`; optional window-bounded `period`).

**Binding contracts for those endpoints (all decided, unbuilt):**
- **ADR-0020 date-range contract:** `from_period`/`to_period` whole calendar months (`YYYY-MM`), a supplied
  day snaps to its enclosing month, `from > to` / unparseable / out-of-history → **`400`** (never a silent
  empty `200`); a valid-but-empty range returns `not_yet_run` cells; PoP delta is month-over-month under
  ADR-0007's delta-state contract.
- `blocked` and `not_yet_run` are first-class non-numeric states in every series and delta; never coerced to
  `0`; `computed`/`blocked`/`not_yet_run` never share a JSON state value (ADR-0007).
- `pool_degraded` carried through every relevant response (ADR-0004/0009).
- Vendor/SaaS composite response exposes `blocked_slices` and `degraded_slices` as **separate array fields**
  (ADR-0010), which may name different vendors in one cell.
- `POST /api/refresh` returns an **enqueue outcome, not a run result** (ADR-0017): `accepted`
  (`run_id`/period), `skipped_concurrent`, or `rate_limited`, at HTTP `202`; completion observed via
  `GET /api/job-status`. Optional `period` validated against the ADR-0021 trailing window (older → `400`); the
  `run_id`/period in `accepted` must reflect the period actually computed (ADR-0022).
- `GET /api/job-status` selects the **newest** `job_run` (`ORDER BY started_at DESC LIMIT 1`, ADR-0023 §3) and
  renders a whole-run `failed` explicitly (ADR-0016); a `running` row past `MAX_RUN_AGE` renders `failed`
  (ADR-0018 §4), stably (ADR-0019).
- The ADR-0012 zero-bill exception is **not** surfaced (ADR-0015): do not add a bill/pool-total field.
- Orgs 65/780 never appear; a direct lookup of an excluded org returns the same class as a never-valid org id.
- **No auth gate:** every endpoint open on the trusted network (ADR-0005) — only "data" vs "no data yet".

### C6 — Dashboard UI *(R7–R12, R16, R17)* — shell built (W4), per-view content UNBUILT
`app/web/main.py` serves the persistent shell (header job-status element + top-level nav covering exactly the
five in-scope views) and lands directly on the dashboard with **no login screen**. By construction it contains
**no** route, nav entry, or placeholder for reconciliation/attribution-correction (R17 — the `route_table`
seam lets V2 enforce this). The real per-view rendering (W5–W10) is unbuilt and must honor:
- Mandatory honesty copy on the gaps view (R16); HubSpot's blocked reason names its upstream-coupling cause
  (ADR-0013), distinct from a real data gap.
- The ADR-0004/0009 `pool_degraded` caveat wherever a degraded figure appears (not R9-only).
- Month-granular range picker (ADR-0020), default last ~6 complete months plus current MTD; never a day/week
  slider; an out-of-history range surfaces the API's explicit error, not an empty "$0 everywhere" grid.
- Vendor/SaaS composite cell shows every distinct caveat among its slices (ADR-0010).
- Job-status element renders `failed` explicitly over the **newest** run (ADR-0016/0023), a stale `running`
  past `MAX_RUN_AGE` as `failed` not a perpetual spinner (ADR-0018 §4/ADR-0019).
- "Run now" is fire-and-forget (ADR-0017/0018): state via job-status polling, not a synchronous banner. Any
  "recompute a specific month" affordance is bounded to the ADR-0021 window and must not claim a month was
  recomputed on a succeeded `job_run` alone (trustworthy only once C14 lands).
- A blocked point mid-trend renders as an explicit gap, never interpolated through (R2/G2/ADR-0007 §2); a
  not-yet-run period is absent from the trend/matrix row and never shares a Blocked glyph.

### C7 — Persistence / idempotent upsert + job_run recording *(R3, R7, R8, R9, R12)*
Writes every fact/blocked record under the effective `UNIQUE(org_id, cost_type, vendor_slice, period)` key —
implemented as **two partial unique indexes** (Postgres does not treat NULL `vendor_slice` as equal; verified:
`app/persistence/cost_fact.py` switches on `vendor_slice IS NULL` to pick the vendor vs non-vendor upsert) —
so re-running a period updates in place and never duplicates (R3). Idempotency is provable via Postgres's
`xmax = 0` inserted/updated counts. Records each run in `job_run` via `run_job` (R12). Retains historical
periods so trend/PoP reads (R7, R8) are pure queries — **and so ADR-0021's trailing-window re-runs upsert in
place over existing history rather than duplicating.**

Concerns, all decided by ADR, all unbuilt, re-verified this session:
- **RK-PERIOD-DECOUPLED (ADR-0022):** `run_job` writes `job_run.period` from its `period` argument but calls
  `produce_records()` with no args, so `cost_fact.period` comes from a different, producer-owned period. Fix:
  build the producer for the resolved period, and **assert every produced record's `period` equals
  `job_run.period` before the `cost_fact` write** (same class as `_assert_full_coverage`). C14.
- **RK-SWEEP-GRANULARITY (ADR-0023):** each `job_run` row is single-period; the sweep writes one row per month
  (C13). R12's `GET /api/job-status` selects the newest row; `MAX_RUN_AGE` is single-month. No schema change.
- **RK-DUP-UPSERT (ADR-0011 §2, re-verified live):** `storage_shared_infra.py::upsert_storage_shared_infra_
  facts`, `data_pipeline.py::upsert_data_pipeline_cost_facts`, **and** `llm_cost.py::upsert_llm_cost_facts`
  each carry their own `INSERT … ON CONFLICT` into `cost_fact`. The orchestrator→`cost_fact.py` path is the
  single authoritative writer; the three module writers become return-only (C7). (ADR-0011 names the first two
  by file; the `llm_cost.py` removal reads its "sole authoritative writer" general clause — any clarification
  is a future append-only ADR, never an edit to 0011.)
- **Unattributed blocked-write (ADR-0007 §3/ADR-0008, write-path half still live):** migration `0009` landed
  the `state`/`blocked_reason` columns, but `llm_cost.py::upsert_unattributed_llm` still writes only
  `(period, amount_usd, pct_of_llm, run_id)`. On a Langfuse outage it writes **no** row. The write path must
  set `state='blocked'` + `blocked_reason` on an outage (C9).
- **`finish_job_run` MERGE vs clobber (RK6):** `finish_job_run` REPLACES `job_run.stats` wholesale; the RK6
  data-quality note must be folded into the stats dict passed *into* `finish_job_run`, not written separately.
- **RK-ZOMBIE-RUN / RK-REAPER-RACE (ADR-0018 §4/ADR-0019):** `finish_job_run`'s current `UPDATE … WHERE id=%s`
  is unconditional (verified); it must gain `AND status='running'` so the first terminal writer wins, reaper
  included (C11). A hard-crashed run leaves a permanent `running` row until the reaper (C10) reconciles it.

---

## Data Model Changes

*(Cross-checked against `DATABASE_SCHEMA.md` — source of truth for **Sonic production**, which this app does
not modify. The tables below live in the **app-owned** datastore, a separate database (ADR-0001). **No Sonic
production table is changed by this plan.** The one place the original spec's wording would have forced a
Sonic-prod change — `sonic.user_roles.role` width, too narrow for `finops-admin`/`finops-read` — is out of v1
scope with R14/R15, parked in ADR-0002 (`deferred`). Traces: R2, R3, R6, R7–R12.)*

> **Governance note:** the app-owned schema is defined by the migrations in `app/db/migrations/`, not by
> `DATABASE_SCHEMA.md` (which documents Sonic prod only) — consistent with ADR-0001's separate-database
> boundary. Constitution rule 1's "DATABASE_SCHEMA.md is source of truth" governs the **Sonic prod** model
> this app must not change.

App-owned datastore (separate database). **Migrations on disk this session: `0001`–`0010`.**

| Table | Purpose | Key columns | Requirement | Migration |
|---|---|---|---|---|
| `cost_fact` | one row per org×category×slice×period; computed-or-blocked truth | `org_id`, `cost_type` (`llm`\|`infra_storage`\|`infra_shared`\|`data_pipeline`\|`vendor_saas`), `vendor_slice` (`fathom`\|`notion`\|`hubspot`\|null), `period` (month-start), `state` (`computed`\|`blocked`), `amount_usd` (null iff blocked), `blocked_reason`, `method`, `proxy_metric`, `proxy_share`, `pool_degraded`, `run_id`, `computed_at`; **two partial unique indexes** on `(org_id, cost_type, vendor_slice, period)`; `CHECK ((state='blocked') = (amount_usd IS NULL))` + paired reason CHECK + `period = date_trunc('month', period)` CHECK | R2, R3, R6, R7, R8, R9 | `0003` |
| `manual_bill_total` | monthly dollar totals entered offline (CLI, not the dashboard) | `cost_type`/`vendor_slice`, `period`, `amount_usd`, `entered_by`, `entered_at`, `source`; `UNIQUE(cost_type, vendor_slice, period)` | R6 | `0001` |
| `unattributed_llm` | LLM cost resolving to no org, per period — **now Blockable at the schema level** | `period`, **`state` (`computed`\|`blocked`, DEFAULT `computed`)**, `amount_usd` (**now nullable; null iff blocked**), **`blocked_reason` (null iff computed)**, `pct_of_llm` (null when total LLM = $0, ADR-0007 §3), `run_id`, `computed_at`; paired CHECKs mirror `cost_fact` | R11 | `0004` + **`0009` (on disk)** |
| `job_run` | run history / last-completion status | `id`, `trigger` (`scheduled`\|`manual`), `triggered_by`, `period`, `status` (`running`\|`succeeded`\|`failed`), `started_at`, `finished_at`, `stats` (jsonb) | R1, R12, R13 | `0002` |
| `allocation_rule` | per-category current method, for the read-only rules view — **now seeded** | `cost_type`/`vendor_slice`, `method_name`, `description`, `active`; two partial unique indexes enforce one active row per category/slice | R10 | `0005` (shape) + **`0010` (seed, on disk)** |
| `org_warehouse_map` | verified org→warehouse-schema mapping (RK3) | `org_id`, `warehouse_schema`, `verified_by`, `verified_at`, `active` | R2, R5 | `0006` |

**`unattributed_llm` reconciliation — SCHEMA DONE (`0009` on disk), WRITE PATH STILL UNBUILT.** Migration
`0009_reconcile_unattributed_llm_state.sql` is a forward-only migration (it does **not** edit `0004` in place —
the runner records applied filenames and skips them) that adds `state TEXT NOT NULL DEFAULT 'computed' CHECK
(state IN ('computed','blocked'))`, `blocked_reason` with the paired CHECK, `ALTER COLUMN amount_usd DROP NOT
NULL`, and the null-iff-blocked CHECK; `pct_of_llm` stays nullable. It is written defensively (`ADD COLUMN IF
NOT EXISTS`, `DROP CONSTRAINT IF EXISTS` before each `ADD CONSTRAINT`) and runs as a single implicit
transaction. **What remains is the code path (C9):** `llm_cost.py::upsert_unattributed_llm` must write a
`state='blocked'` row on a Langfuse outage — today it writes only the computed columns, so an outage persists
no row (indistinguishable from "never run"). ADR-0007 §3 forbids that.

**Deferred out of v1 (do not apply):** `login_session`, `finops_role_grant` (migrations `0007`/`0008` on
disk) — R14/R15 deferred; ADR-0002/ADR-0005 control 4. Their **absence** from `schema_migrations` is a
checkable control (V4). ADR-0018/0020/0021/0022/0023 add **no schema** (recorded so no one adds a "sweep id" /
"queued state" / "run-period cursor" column expecting an ADR to require it).

Notes that materially affect implementation:
- `cost_fact.amount_usd` is `NULL` **only** when `blocked`; a real measured zero is `0.00` + `computed` (R2,
  SC2), enforced by the CHECK. Same discipline now extends to `unattributed_llm` (`0009`).
- `vendor_slice` is the mechanism for R6's per-vendor independence: three `vendor_saas` rows per org per
  period; the org's vendor figure is the SUM of the computed ones. `hubspot` is allocated by spend-share,
  coupling it to the four upstream categories (RK-HUBSPOT-CASCADE).
- `org_warehouse_map` exists because deriving schema from org domain is unverified (RK3): only **11** client
  warehouse schemas exist for 13 in-scope orgs (and `wellrank` is a non-Sonic tenant excluded from the storage
  denominator), so some in-scope orgs have no schema and must be **blocked**, not zeroed.
- `manual_bill_total` is keyed by `period`, so a bill can be entered for any month, including a closed one
  (CLI `app/cli/manual_bill_total.py`) — but a stored bill only reaches `cost_fact` when a run **targets that
  period** (ADR-0021 within the trailing window; ADR-0022 ensures the target drives the computation;
  ADR-0023 makes each targeted month its own single-period run). Re-entry is idempotent.

---

## Integration Points

*(Traces: R1, R2, R5, R6, R11, R13.)*

| # | System | Direction | Used for | Notes / risk |
|---|---|---|---|---|
| I1 | Sonic prod Postgres (`proddashboarddatabase`) | **read-only** | org identity, storage bytes, pipeline rows, session→org, Fathom/Notion joins | Read-only role + bounded `statement_timeout`; read replica if available. **Per ADR-0024, F2's mechanism is verified against whatever `SONIC_DATABASE_URL` resolves to (currently the dev host `propel-dashboarddev...`); literal-prod verification (`proddashboarddatabase...`) is deferred to V4, not skipped.** Holding this credential in an unauthenticated service is RK-SEC. |
| I2 | Langfuse v1 Metrics API | read | LLM cost by `sessionId` | 1000-row cap → adaptive weekly re-chunk. Do **not** query the DB directly or "upgrade" to v2 (`notes.md` §3.1). Outage → period unattributed row is `blocked` (ADR-0007, blocked by unbuilt C9 write path), per-org LLM cells blocked (R4). Excluded-org session dropped, not unattributed (ADR-0014). **A prior-month re-run (ADR-0021/0023) needs month-M metrics still served — a retention gap flips that month's LLM cells to *per-cell* Blocked (R4), not a whole-run failure.** |
| I3 | Fathom API | read | transcript word counts (vendor proxy) | Gated by `FATHOM_API_KEY`; absent → blocked slice, not $0 (R6). One batched call → any failure blocks the whole Fathom slice. Cache per period (RK7). |
| I4 | Notion API | read | page/db word counts (vendor proxy) | Gated by `NOTION_API_KEY`; absent → blocked slice, not $0 (R6). Per-org fetch → one org's failure isolates (R4). Full crawl is multi-hour (`notes.md` §6.1) → cache per period (RK7). **This duration is why an on-demand run must not run inline (ADR-0017), why `MAX_RUN_AGE` must exceed one month's crawl (ADR-0018 §4/ADR-0023 §4 — single-month), and why per-period caching is load-bearing for the sweep.** |
| I5 | Manual bill totals | inbound (offline) | storage, shared-infra, data-pipeline, 3 vendor bills | Entered offline into `manual_bill_total` (CLI), **not** via the dashboard (R6, R17). Absent → blocked (R6); present-nonzero with zero pool total → **Computed `$0.00` kept for v1**, unexposed (ADR-0012 + ADR-0015). Entered for a closed month → reflected only when a run targets that month (ADR-0021/0022/0023 — all unbuilt). |

Secrets for I1–I4 live in `.env` / env vars only, never committed (constitution rule 2). No finops/auth
integration point exists in v1 (deferred with R14/R15).

---

## Risks & Mitigations

**RK-DRIFT — the plan/tasks artifacts drift behind the code and the ADR set between passes, while asserting
their claims as "verified." [DOMINANT process risk; NEW headline this pass]**
The sixth-pass plan (dated the same day as this one) asserted "migration `0009` does not exist … re-verified
via directory listing" when `0009` **and** `0010` are on disk, omitted the built web skeleton/shell, and
reconciled only to ADRs 0001–0023 while 0024 was on disk. tasks.md is stale on the same points (F7's context
says "`0009` not yet on disk"). On a **non-git repo** with concurrent multi-agent editing, a regenerable
Markdown file is a *cache*, and this cache has repeatedly gone stale in the direction of over-stating what is
unbuilt — so a developer can waste a Build+Verify cycle re-doing done work (re-authoring `0009`), or under a
different drift, ship against a stale "already built" claim. This is the same failure ADR-0024 was minted to
fix, one layer up. **Mitigation (mandatory, and it is a process control, not code):** every architect/PO pass
must, before publishing, diff the artifact against the live tree — `ls app/db/migrations/`, `ls adr/`, and a
grep for each load-bearing symbol — and mark each status claim `verified <date>`. Treat an ADR file or the
code, never a plan paragraph, as authoritative when the two disagree. This plan's Build-status reconciliation
table is that diff for this pass.

**RK-SEC — v1 is fully unauthenticated over a live prod read-credential. [DOMINANT residual product risk]**
With R14/R15/SC4 deferred, every dashboard page and JSON endpoint (R18) showing real per-tenant financials is
reachable with no login and no role check on the trusted internal network, and the same service holds a
read-only credential to Sonic production. Confidentiality rests on one unenforced assumption: the network is
trusted. **Confirmed sponsor decision. Mitigation (ADR-0005, mandatory deployment preconditions, V4):** bind
to an internal-only interface / require VPN; keep the prod credential read-only + bounded `statement_timeout`;
do not deploy the deferred auth tables; track "trusted network" as a dependency.

**RK-DOS — unauthenticated on-demand refresh (R13) is a DoS / cost vector.**
Anyone reachable can trigger `POST /api/refresh`; each run reads Sonic prod and fans out to Langfuse/Fathom/
Notion. **Mitigation:** the C1 single-flight advisory lock (**implemented**) **plus** a coarse rate limit
(**unbuilt**, C8 AC4 / W3); a trigger during a run is coalesced. **ADR-0021 widens this surface if unbounded**
— the `POST /api/refresh` `period` is bounded to the trailing window; arbitrary-depth historical recompute
stays a finops-CLI operation behind deferred auth. **ADR-0023's sweep-level single lock hold keeps a
multi-month scheduled sweep atomic against an interleaving refresh** — without it, a per-month lock-release
would double the fan-out mid-sweep (all unbuilt, C8/C13/W3).

**RK-ORCH-UNWIRED — the orchestrator does not compute 3 of 5 categories. [DECIDED by ADR-0011; STILL LIVE, re-verified]**
`orchestrator.py` registers `infra_storage`/`infra_shared`/`data_pipeline` as `_not_implemented_producer`
placeholders that Block every in-scope org. A real run yields genuine figures only for `llm`/`vendor_saas`; the
other three are uniformly Blocked even when a manual total is present — so R2/R7/R8/SC2 cannot pass for those
categories, and an SC2 coverage run would "pass" trivially by blocking. **Mitigation:** wire the two existing
modules into `build_default_cells`/`run_orchestrator`, remove the placeholders; strengthen SC2 (V1 AC2) so a
category with inputs present must yield Computed cells. C3/C4/C6.

**RK-PERIOD-DECOUPLED — a run's `job_run.period` and its computed `cost_fact.period` come from two independent inputs. [RESOLVED as a decision by ADR-0022; seam + assertion STILL UNBUILT]**
`enqueue_run(period=…)` → `run_job(…, period)` uses `period` only for `start_job_run`; `run_job` calls
`produce_records()` with zero args; `cost_fact.period` is written from the producer's `rec.period`. So
ADR-0021's "pass a period to `enqueue_run`" would relabel the job while the computation still runs the current
month — `job_run.period=M, status=succeeded` over an untouched, stale-Blocked month M, strictly worse (the
history "proves" M ran). **Mitigation (ADR-0022):** one resolved period threads into both sides (build the
producer for the resolved period), asserted equal before any `cost_fact` write. C14 — land it **before or
with** C13/W3, and coordinate with C8 (dispatch), C11 (CAS), C13 (sweep) on the same seam.

**RK-SWEEP-GRANULARITY — ADR-0021 (trailing window) and ADR-0022 (one run, one period) contradict in composition. [RESOLVED as a decision by ADR-0023; sweep loop + lock hoist + newest-run selection STILL UNBUILT]**
Honoring ADR-0022's one-period-per-`job_run` assertion forces the ADR-0021 window to be **N single-period
runs**, but ADR-0021's Consequences (and the prior tasks.md's C10/C13 `MAX_RUN_AGE`) sized it for one
"multi-month run." **Decision (ADR-0023):** a tick is a sweep of N single-period runs (oldest→newest, ending on
the current month) under **one continuously-held** lock (hoisted from per-call `enqueue_run`); R12 "last run" =
newest `job_run`; `MAX_RUN_AGE` single-month. No schema change. **Mitigation / unbuilt:** C13 builds the sweep
loop + lock hoist; C10 sizes `MAX_RUN_AGE` single-month; W2 selects the newest run + a test that a failed
old-backfill run does not hijack the R12 headline + a sweep-atomicity test.

**RK-STALE-PRIOR-PERIOD — a closed prior period has no recompute surface, so a late bill never reflects. [RESOLVED by ADR-0021; scheduler loop + bounded refresh `period` STILL UNBUILT]**
Every invocation surface hard-codes `current_period()`; a bill entered via CLI `--period M` after M closes
(the expected timing) is never reflected — M's cells stay `state='blocked'` with a now-false reason, failing
R2/R6/G2 for the single most common workflow, invisibly. **Mitigation (ADR-0021):** the scheduler recomputes
the current month plus a bounded trailing window; `POST /api/refresh` accepts an optional window-bounded
`period`. Blocked on RK-PERIOD-DECOUPLED / RK-SWEEP-GRANULARITY (the seam and granularity it rides on). C13.

**RK-STALE-SCHEMA — the `unattributed_llm` WRITE PATH still cannot persist a blocked period. [schema RESOLVED by `0009`; WRITE PATH unbuilt (C9)]**
Migration `0009` landed the `state`/`blocked_reason` columns (re-verified on disk — this is the correction to
the sixth-pass plan). But `llm_cost.py::upsert_unattributed_llm` still writes only `(period, amount_usd,
pct_of_llm, run_id)`, so a Langfuse-outage period persists no row (ADR-0007 §3 forbids that — an absent row is
indistinguishable from "never run"). **Mitigation:** the C9 write path sets `state='blocked'` + `blocked_reason`
on an outage; QA confirms `0009` applies both where `0004` already ran and on a fresh DB (F7 AC3).

**RK-DUP-UPSERT — three module-level write paths into `cost_fact`, plus the central writer. [DECIDED by ADR-0011; STILL LIVE, re-verified]**
`storage_shared_infra.py`, `data_pipeline.py`, and `llm_cost.py` each carry their own `INSERT … ON CONFLICT`
into `cost_fact` (grep re-verified). Divergent arbiters/column sets would silently break R3 for a subset of
rows. **Mitigation:** the orchestrator→`cost_fact.py` path is the single authoritative writer; delete all
three modules' `upsert_*` during the RK-ORCH-UNWIRED wiring; verify R3 idempotency (`xmax = 0`) over the full
grid before V1/SC2. C7.

**RK-REFRESH-SYNC — the shipped run path is synchronous. [RESOLVED by ADR-0017; execution seam STILL UNBUILT]**
`enqueue_run` holds a session advisory lock on one `conn` and runs `run_job(produce_records())` inline;
`trigger_now` calls it inline. A run includes the ~2.5–3.5h Notion crawl (RK7). Wiring `POST /api/refresh`
straight to `trigger_now` would block the HTTP request for hours, orphan the lock on a dead request
connection, and pin an ASGI worker. **Mitigation (ADR-0017/0018):** the run executes out-of-band on the
in-process executor; the endpoint returns `202`. C8/W3.

**RK-TOPOLOGY — deployment topology + web→worker dispatch. [RESOLVED by ADR-0018; seam STILL UNBUILT]**
**Decision (ADR-0018):** one co-located always-on process; `POST /api/refresh` dispatches to the in-process
executor and returns `202`; no `queued` state; singleton scheduler. **Residual:** the web tier cannot be
horizontally scaled without first extracting the scheduler — an explicit trigger to revisit under a
superseding ADR. Enforce single-worker as a deployment precondition (V3/V4).

**RK-RANGE-SILENT0 — a malformed/empty read-API date range could relocate the silent-`$0` bug to the query layer. [RESOLVED by ADR-0020; C5 handler UNBUILT]**
**Decision (ADR-0020):** month-granular range, day-snaps-to-month, malformed/inverted/out-of-history → `400`,
valid-but-empty → `not_yet_run`, PoP delta month-over-month. W2/W5/W6 build against this; a test asserts
`400`-on-malformed and `not_yet_run`-on-empty.

**RK-ZOMBIE-RUN — a hard-crashed run leaves a permanent `running` job row. [RESOLVED by ADR-0018 §4; reaper UNBUILT]**
`enqueue_run`/`run_job` mark `failed` only inside their `except`; a hard process death runs no handler, so the
row stays `running` forever. **Mitigation (ADR-0018 §4):** a reaper reconciles a `running` row older than
`MAX_RUN_AGE` (single-month, ADR-0023 §4) to ADR-0016 `failed`. C10 + W10.

**RK-REAPER-RACE — reaper and a still-alive over-`MAX_RUN_AGE` run both write `job_run.status`. [RESOLVED by ADR-0019; guards UNBUILT]**
`finish_job_run` issues an **unconditional** `UPDATE … WHERE id=%s` (re-verified), so a reaped-but-alive run
would flip its row back to `succeeded`. **Mitigation (ADR-0019):** `finish_job_run` becomes a compare-and-set
(`AND status='running'`); first terminal writer wins. C11.

**RK-DBLOST — a mid-run app-datastore connection loss can make `enqueue_run` raise instead of returning a defined outcome. [hardening UNBUILT]**
A raise in `enqueue_run`'s `finally` (lock release) replaces the `except` block's
`EnqueueOutcome(status="failed")` return, breaking its own AC4 invariant. **Mitigation:** swallow-and-log
lock-release failures; a mid-run datastore loss returns `failed` rather than raising. **The ADR-0023 lock
hoist adds a new sweep-level `finally` whose release failures must be swallowed the same way.** C12.

**RK-ZERO-BILL — a nonzero bill against a zero measured pool renders `$0.00` Computed for every org, unexposed. [RESOLVED by ADR-0012 + ADR-0015; flagged for next-sprint reconsideration]**
The pool modules' `total == 0` branch falls through to `share = 0` → every org Computed `$0.00` while a real
bill exists. **Sponsor considered Block and declined it (ADR-0012)**, keeping Computed-$0 for v1; also declined
exposing the bill/pool totals (ADR-0015). **No code change; do not "fix" to Block; do not add a bill/pool-total
field.** SC2 can read "100% computed" while a real bill sums to $0 across orgs — a known, accepted exception
(V1 AC3 waives its zero-bill assertion).

**RK-HUBSPOT-CASCADE — HubSpot cost is transitively coupled to the sparsest upstream category. [verified; sponsor-CONFIRMED, ADR-0013]**
HubSpot's denominator input is `None` for any org where any of `llm`/`infra_storage`/`infra_shared`/
`data_pipeline` is not Computed. Given data-pipeline covers only 5 of 13 orgs and ≥2 orgs have no warehouse
schema — **and while C3/C4 stay unwired, all three of those are Blocked** — most orgs' HubSpot is
blocked/`pool_degraded` even with a bill present. **Sponsor confirmed as-is (ADR-0013):** blocked-heavy at
launch is expected. Surface in R9/R16 honesty copy; do not treat incomplete upstream as $0 (that is
RK-ZERO-BILL). A partial-upstream approach needs a superseding ADR.

**RK2 — blocking one in-scope org corrupts shared-pool denominators. [RESOLVED by ADR-0004/0009]**
Omitting an unmeasurable in-scope org from a denominator makes other orgs' "computed" figures silently absorb
its share. **Mitigation ("show-but-flag"):** block the unmeasurable org's cell **and** set `pool_degraded=true`
on every sibling, across all five pools (ADR-0009), surfaced on R9 and carried through R18. C3/C4/C5 must be
QA-verified against ADR-0004 **as accepted** (the code comments still say "proposed").

**RK3 — org→warehouse-schema mapping is unverified.** Only 11 client warehouse schemas exist for 13 in-scope
orgs. Measurability is decided by `org_warehouse_map`'s active-mapping state, **never** by `get_storage_bytes`'s
return (which degrades a nonexistent schema to a genuine 0). **Mitigation:** engineering-verified
`org_warehouse_map`; an org with no mapped/active schema is **blocked**, not zeroed (F3), with a re-verification
cadence. *Partly implemented:* `app/verification/*`, `app/cli/*`.

**RK4 — vendor word-count proxy is an unvalidated hypothesis.** R10 requires only that the method be *stated*;
v1 ships on mechanism honesty. **Mitigation:** the allocation-rules view (R10) and `allocation_rule.description`
state the proxy is provisional and unbenchmarked — **now seeded by migration `0010`** with exactly this
disclosure (verified). ADR-0009 confirms denominator honesty applies regardless of proxy validity.

**RK5 — data-pipeline signal covers only 5 of 15 orgs.** `reporting_ingestion_runs` exists in only 5 warehouse
schemas (`notes.md` §4.3). Treating an absent table as 0 rows silently under-allocates. **Mitigation:** an org
whose schema lacks the table is **blocked** for data-pipeline (C2's distinct table-absent signal), and the
pool degrades per ADR-0004. Legitimately blocked-heavy at launch (R16 copy), driving RK-HUBSPOT-CASCADE.

**RK6 — LLM period-boundary vs. Langfuse pagination.** The v1 Metrics endpoint caps at 1000 `sessionId`s; the
PoC re-chunks weekly. **Mitigation:** `llm_cost.py` re-chunks adaptively and records any window still hitting
the cap as a data-quality note persisted to `job_run.stats`, never silently truncating. **Verify** the note
survives `finish_job_run`'s wholesale `stats` REPLACE by folding it into the stats dict passed in (C7).

**RK7 — 6-hourly full recompute cost against production and vendor APIs.** `pg_total_relation_size` and row
sums are cheap; the Fathom/Notion crawls are slow (Notion full crawl ~2.5–3.5h). **Mitigation:** cache vendor
word counts per period (F4 AC4). **This multi-hour worst case drives RK-REFRESH-SYNC/ADR-0017, sets
`MAX_RUN_AGE`'s floor (single-month, ADR-0023 §4), and — with the ADR-0021/0023 sweep — makes the cache
load-bearing so closed-month re-runs stay cheap** (C13 AC8 asserts the cache is genuinely HIT on a
backfilled-month re-run, not merely present).

**RK8 — always-on hosting is a standing deployment precondition. [RESOLVED by ADR-0006, retained]**
The in-process scheduler assumes an always-on process; Sonic's comparable services run scale-to-zero
(`notes.md` §2.1), on which the 6-hour timer never fires and R1/SC3 silently fail. **Decision (ADR-0006):**
deploy always-on. V3's soak must run against the always-on model; ADR-0006 (and ADR-0017/0018/0021/0022/0023,
which sit on that host) must be revisited if hosting changes.

**RK-JOB-FAIL — a whole-run failure could render as blank or a stale "succeeded". [RESOLVED by ADR-0016]**
**Decision (ADR-0016):** when `job_run.status='failed'`, render "last run failed at `<ts>`" (never blank,
never stale success), pointing to the gaps view, identically in UI and JSON (R18 parity). Under a sweep, "last
run" is the newest `job_run` (ADR-0023 §3). Stuck-`running` → RK-ZOMBIE-RUN; reaper collision → RK-REAPER-RACE.
W10 + C10 + C11.

---

## Explicit Non-Approach

*(What was considered and rejected, so it is not re-litigated. Distinct from the ADR-0012 items, which were
considered and **accepted for v1**, not rejected.)*

- **Silent `$0.00` for missing data — including relocated into a delta, a pool denominator, the job status, an
  unattributed percentage, a malformed query range, a never-recomputed prior period, or a job row that claims
  a month ran while that month's cells are untouched.** Rejected outright: the core defect this project exists
  to fix. Blocked/not-yet-run are first-class queryable states (ADR-0004/0007); deltas/trends/denominators
  carry them (ADR-0004/0009); a whole-run failure renders explicit "last run failed" (ADR-0016/0018 §4),
  stable under a reaped-but-alive completion (ADR-0019); the unattributed percentage over a `$0` denominator
  renders `n/a` (ADR-0007 §3); a malformed read-API range returns `400` (ADR-0020); a late bill for a closed
  month must actually reflect on that month's `cost_fact` (ADR-0021), the reflect must be real not a mislabeled
  succeeded job (ADR-0022), and the month must be its own single-period run (ADR-0023).
- **One multi-period `job_run` covering the whole sweep.** Rejected (ADR-0023): violates ADR-0022's
  `job_run.period` == records' period assertion, and makes R12's "last run" and the reaper's age ambiguous.
- **A per-month lock acquire/release across the sweep.** Rejected (ADR-0023 §2): lets an unauthenticated
  `POST /api/refresh` interleave mid-sweep (RK-DOS). One held lock across the whole sweep.
- **Sizing `MAX_RUN_AGE` for a multi-month run.** Rejected/corrected (ADR-0023 §4): each sweep run is
  single-period; the reaper's per-row age is single-month.
- **Assuming the run's period threads to the computation because each function accepts a `period` argument.**
  Rejected (ADR-0022): `run_job` never passes its `period` to `produce_records`. Verify the *call*, not the
  *signature*.
- **Assuming ADR-0003's "prior months recompute when targeted" happens by itself.** Rejected (ADR-0021): the
  shipped scheduler and `trigger_now` hard-code `current_period()`.
- **Letting `POST /api/refresh` recompute an arbitrary historical period for an unauthenticated caller.**
  Rejected (ADR-0021): unbounded history is a DoS amplifier. The `period` is bounded to the trailing window.
- **Leaving the read-API date-range contract / web→worker dispatch / topology to tasks.md.** Rejected
  (ADR-0020/0017/0018): precedent-setting once R18 consumers bind; fixes the deployment-unit count and schema.
- **A DB-backed dispatch queue (`queued` `job_run` state) for v1.** Rejected (ADR-0018): a state + migration +
  claim protocol for no benefit at single-replica scale.
- **Running the on-demand refresh inline in the FastAPI request handler.** Rejected (ADR-0017): a run can take
  hours — timeouts, orphaned lock, pinned worker.
- **Multiple ASGI workers each running their own `BackgroundScheduler`.** Rejected (ADR-0018): N workers fire
  N timers. Singleton scheduler.
- **Letting a late-completing run overwrite a reaper's `failed`.** Rejected (ADR-0019): compare-and-set; first
  terminal writer wins.
- **Folding an excluded-org (65/780) LLM session into the R11 unattributed bucket.** Rejected (ADR-0014):
  dropped from both totals and unattributed.
- **Blocking the pool when a nonzero bill meets a genuinely-zero measured pool total.** **Considered and
  DECLINED by the sponsor for v1 (ADR-0012).** Computed-`$0.00` stays. **Exposing that exception's bill/pool
  totals** also rejected (ADR-0015). Do not change the branch; do not add the field.
- **Leaving storage/shared-infra/data-pipeline as wholesale-Blocked orchestrator placeholders.** Rejected
  (ADR-0011): blocking 3 of 5 categories by construction is fabricated completeness dressed as honesty. Wire
  them.
- **Multiple write paths into `cost_fact`.** Rejected (ADR-0011): divergent arbiters break R3. The
  orchestrator→`cost_fact.py` path is the sole writer; all three module writers removed.
- **Collapsing the vendor/SaaS composite cell to a single worst-case caveat.** Rejected (ADR-0010): a cell can
  carry a Blocked slice and a `pool_degraded` slice about different vendors; both shown.
- **Editing an already-applied migration in place** (e.g. to add `unattributed_llm.state` to `0004`, or the
  seed to `0005`). Rejected: the runner records and skips applied filenames — an in-place edit is a silent
  no-op. Forward migrations `0009`/`0010` (ADR-0008 precedent) — both now on disk.
- **Writing no row for a Langfuse-outage unattributed period** (the shipped `upsert_unattributed_llm`
  behavior). Rejected against ADR-0007 §3: an absent row is indistinguishable from "never run." Must be a
  persisted `blocked` row (C9).
- **Allocating HubSpot on partial upstream allocation to avoid its blocked-heavy launch.** Rejected
  (ADR-0013): reintroduces RK-ZERO-BILL. Needs a superseding ADR.
- **Building any authentication / finops-role gate in v1.** Rejected: R14/R15/SC4 deferred by sponsor; auth
  migrations held out of the v1 schema (ADR-0005 control 4); the `sonic.user_roles.role` width conflict parked
  in ADR-0002 (`deferred`).
- **Storing cost data in Sonic's shared production Postgres.** Rejected: explicit Non-Goal. App-owned datastore
  (ADR-0001).
- **Deploying the worker on scale-to-zero infra.** Rejected (ADR-0006): the in-process scheduler would never
  fire. Always-on.
- **Verifying F2 against the literal named production instance during active development.** Rejected for now
  (ADR-0024): no prod credential is in use during development; verify the read-only/timeout/write-rejection
  mechanism against the dev host and defer literal-prod verification to V4, where the full safety stack
  (session-level read-only, `guard-prod-db-writes.sh`, `db-safety-auditor`) applies per-ticket.
- **Querying Langfuse's DB directly / "upgrading" to v2.** Rejected: the v1 Metrics API is the intended
  contract; v2 forbids grouping by `sessionId` (`notes.md` §3.1).
- **Integrating live billing APIs (Fathom, Notion, HubSpot billing).** Rejected: none exist (Non-Goal).
  Those categories stay manual-total-driven or blocked. (Azure carved out as of spec 002 — Cost
  Management itself stays rejected/dead for this subscription's offer type, but a working per-resource
  Azure estimate is wired in via spec 002; see that spec for scope and rationale.)
- **Per-connector / per-vendor ingestion status.** Rejected for v1: R12 wants one overall job status.
- **Severity/SLA coloring on unattributed spend.** Rejected: R11 mandates a plain value in v1.
- **Any reconciliation-to-actual-bills or attribution-correction view.** Rejected entirely — not even an empty
  placeholder (R17), enforced by a route-table test (V2), for which `app/web/routes.py::route_table` is the
  seam.
- **Deriving warehouse schema from org domain.** Rejected: unverified string derivation (RK3). Verified mapping
  table (F3).
- **`pg_cron` / Sonic's `cron` schema for scheduling.** Rejected: would put this app's schedule inside shared
  prod. Scheduling is app-local (APScheduler + an app-DB advisory lock).
- **Arbitrary day/week date-range slicing in v1.** Rejected (ADR-0020): the four manual categories only ever
  have monthly bills; month granularity is the honest unit. Sub-month LLM-only slicing is a future additive
  view under a new ADR.

---

## Requirement Traceability

*(Amended requirement set: R1–R13, R16–R18, SC1–SC3. R14/R15/SC4 are **deferred to the next sprint** — spec
"Deferred to next sprint", ADR-0002 (`deferred`), ADR-0005.)*

| Requirement (spec.md) | Addressed by | Build status |
|---|---|---|
| R1 — 6-hourly unattended recompute | C1 scheduler; `job_run`; ADR-0003/0006/0018; sweep ADR-0021/0022/0023; tasks C8/C13/C14/V3 | scheduler present; sweep UNBUILT |
| R2 — every org×category computed-or-blocked, no silent $0 | C3 orchestrator; `cost_fact.state` + CHECK; ADR-0004/0007/0009/0012/0015; tasks C2–C6/C9/C13/C14/V1 | isolation engine real; 3/5 producers UNWIRED; C9 UNBUILT |
| R3 — idempotent in-place update per period | C7 two partial indexes + upsert; ADR-0011 (sole writer); ADR-0021/0022/0023 | central upsert present; 3 module writers still live (RK-DUP-UPSERT) |
| R4 — per org/category failure isolation | C3 `run_cells` per-cell try/except → blocked; tasks C4/C5/C6 | engine real, exercised |
| R5 — exclude orgs 65/780 from figures and pools | C2 `org_scope.py` + C3 numerator/denominator exclusion; ADR-0014; tasks C1/C2/F3/W2/W6/V1 | org filter present; QA proof (C2 AC3) pending |
| R6 — manual totals gate; per-vendor slice independence | C3 + `manual_bill_total` gating; `vendor_slice`; ADR-0010; ADR-0021/0022/0023; tasks C3/C4/C5/F5/C13/C14 | gating present; closed-month reflect UNBUILT |
| R7 — totals by org/category over range + PoP delta | C5 `GET /api/costs`; ADR-0020 range; ADR-0007 delta; ADR-0010; tasks W2/W5 | endpoint UNBUILT (shell only) |
| R8 — per-org detail, 5 categories, trend | C5 `GET /api/costs/{org_id}`; C6; ADR-0020/0007/0010; tasks W2/W6 | endpoint UNBUILT |
| R9 — cost-gaps view grouped by reason | C5 `GET /api/gaps`; `blocked_reason` grouping; `pool_degraded`; ADR-0021/0022/0023; tasks W2/W7 | endpoint UNBUILT |
| R10 — allocation-method view (read-only) | C5 `GET /api/allocation-rules`; `allocation_rule` (**seeded, `0010`**); RK4; ADR-0015; tasks F6/W2/W8 | **seed DONE**; endpoint/view UNBUILT |
| R11 — unattributed LLM as raw $/%, no severity | C3 + `unattributed_llm` (**schema Blockable, `0009`**); C9 write path; ADR-0007 §3/0014; C5 `GET /api/unattributed`; tasks C2/C9/W9 | schema DONE; write path + view UNBUILT |
| R12 — single overall job status + last-completion | C7 `job_run`; C5 `GET /api/job-status`; ADR-0016/0018 §4/0019/0022/0023; tasks C7/C10/C11/W2/W10 | `job_run` present; reaper/CAS/newest-run/endpoint UNBUILT |
| R13 — on-demand trigger (no role restriction in v1) | C1 enqueue via `POST /api/refresh`; ADR-0017/0018/0021/0022/0023; rate-limit + single-flight; tasks C8/C12/C13/C14/W3 | single-flight present; dispatch/endpoint/rate-limit UNBUILT |
| R16 — gaps view states blocked-heavy launch is expected | C6 UI copy on gaps view; ADR-0013; tasks W7 | UNBUILT |
| R17 — no reconciliation/correction view at all | C6 route-table test (V2); Non-Approach; tasks W4/V2 | shell excludes it; `route_table` seam present |
| R18 — JSON API mirrors every view | C5 endpoints; ADR-0020/0010/0016/0023/0007/0009 parity; tasks W1/W2/W5–W10 | skeleton present; JSON endpoints UNBUILT |
| R14 — finops-only access | **Deferred** — ADR-0002 (`deferred`), ADR-0005 | out of v1 |
| R15 — standalone email login | **Deferred** — ADR-0002 (`deferred`), ADR-0005 | out of v1 |
| SC1 — R1–R13, R16–R18 pass their tests | all of the above (range amended; R14/R15 excluded) | not yet — most views/seams UNBUILT |
| SC2 — 100% of org×category in exactly one of two states | `cost_fact` CHECK + V1 coverage query — **strengthened per ADR-0011** (a category with inputs present must yield Computed, else it passes trivially while RK-ORCH-UNWIRED persists); zero-bill assertion waived (ADR-0012/0015); closed-month + per-month period-identity check (ADR-0021/0022/0023) | gated on C6/C7/C13/C14/F8 |
| SC3 — unattended 6h cadence ≥ 1 week | C1 + `job_run`; V3 soak against ADR-0006 always-on + ADR-0018 singleton + ADR-0023 sweep-within-cadence, single-month `MAX_RUN_AGE` | gated on C8/C13/F8 |
| SC4 — access control correct | **Deferred** — ADR-0005 (no SC4 in v1; V4 verifies compensating controls) | out of v1 |

---

## ADR Index

*(Append-only; reconciled to the files on disk 2026-07-19, **now including ADR-0024**. **This pass mints no new
ADR** — see below. ADR numbers are a separate namespace from migration numbers: ADR-0009 is the word-count-pool
ruling; migration `0009` is the `unattributed_llm` reconciliation; migration `0010` is the allocation-rule
seed.)*

| ADR | Decision | Status |
|---|---|---|
| 0001 | App-owned datastore; Sonic prod is read-only source | accepted |
| 0002 | finops role storage + email auth (app-owned grant) | **deferred** (auth out of v1) |
| 0003 | Period = calendar month; recompute current month in place; prior months recompute when targeted | accepted |
| 0004 | Blocked is first-class; shared-pool denominator honesty ("show-but-flag") | accepted |
| 0005 | v1 ships unauthenticated on trusted network + compensating controls | accepted |
| 0006 | Worker hosting is always-on, not scale-to-zero | accepted |
| 0007 | Blocked / not-yet-run / delta rendering contract; unattributed is Blockable; §3 `$0`-LLM % = n/a/null | accepted |
| 0008 | Forward-only app-owned migrations; reconcile `unattributed_llm` to ADR-0007 via `0009` | accepted |
| 0009 | `pool_degraded` extends to the Fathom/Notion word-count pools (clarifies ADR-0004) | accepted |
| 0010 | Vendor/SaaS composite cell renders Blocked + `pool_degraded` as distinct, machine-readable facts | accepted |
| 0011 | Orchestrator+persistence is the sole `cost_fact` writer; wire the pool modules, remove their direct writes | accepted |
| 0012 | Zero measured proxy-pool total against a nonzero bill stays **Computed-$0.00 for v1** (declined Block) | accepted |
| 0013 | HubSpot legitimately blocked-heavy at launch (upstream-incomplete = unmeasurable for spend-share) | accepted |
| 0014 | An LLM session resolving to an excluded org (65/780) is dropped entirely, never folded into unattributed | accepted |
| 0015 | The ADR-0012 zero-bill exception stays unexposed via API/UI in v1 | accepted |
| 0016 | A whole-run failure renders as an explicit "last run failed" state, never blank or a stale "succeeded" | accepted |
| 0017 | The on-demand refresh (R13) executes out-of-band; `POST /api/refresh` returns `202`, never inline | accepted |
| 0018 | Web+worker co-located in one always-on process; in-process dispatch (no `queued` state); singleton scheduler; zombie-`running` reaper → `failed` | accepted |
| 0019 | Reaper↔live-run coordination: `finish_job_run` is a compare-and-set on `status='running'` | accepted |
| 0020 | Read-API date-range contract month-granular, period-aligned; malformed/inverted → `400`, valid-but-empty → `not_yet_run` | accepted |
| 0021 | Prior/closed periods need a recompute surface: scheduler trailing window + optional bounded refresh `period`; no schema change | accepted |
| 0022 | A run's target period is a single source of truth threaded into both `job_run.period` and record production; asserted before persistence; no schema change | accepted |
| 0023 | A trailing-window tick is N single-period runs (one `job_run` per period) under one continuously-held lock; R12 "last run" = newest run; `MAX_RUN_AGE` single-month; no schema change | accepted |
| 0024 | F2 (Sonic connection) is verified against the dev host for v1 development; literal named-production verification is deferred to V4 | accepted |

**On the ADR chain's integrity (append-only, verified this pass):** all 24 ADR files are on disk; no prior ADR
is edited or deleted. **This pass supersedes/reverses none and mints none.**

### Why no ADR this pass

The prior six passes each minted exactly one ADR, three of them (0021→0022→0023) reconciling the *same* unbuilt
period-threading seam. This pass deliberately breaks that cadence, because minting an ADR when no new
hard-to-reverse decision has arisen is itself a risk (ADR-churn that reads as progress while the code does not
move). What this pass found is **drift and already-decided-but-unbuilt work**, not a new fork in the design:

- The corrections (migrations `0009`/`0010` exist; the web shell exists; ADR-0024 exists) are *facts about the
  tree*, reconciled into this plan — not decisions.
- Every open engineering item (RK-ORCH-UNWIRED, RK-PERIOD-DECOUPLED, RK-SWEEP-GRANULARITY, RK-DUP-UPSERT, the
  C9 write path, the reaper/CAS, the dispatch seam, the unbuilt JSON API) is already governed by an `accepted`
  ADR. The correct next action is **implementation**, not another ADR.
- The one genuinely new observation, RK-DRIFT, is a *process* control, not a system architecture decision, and
  I have no sponsor ratification to elevate it to a durable decision. It is recorded as the dominant risk and
  in the handoff instead. (Contrast ADR-0024, which *was* a sponsor-ratified decision.)

If the tasks.md decomposition, when it re-reads the code, surfaces a real design fork (e.g. the sweep cannot be
made atomic under the single-process model without a `queued` state after all), *that* would warrant a new,
superseding ADR — but nothing found this pass does.

---

## Self-assessed weakness of this plan (calibration, required)

Named plainly, strongest first:

1. **This plan is itself a point-in-time read of a non-git, actively-churning repo — the very failure it
   names as RK-DRIFT applies to it.** I re-verified the load-bearing symbols this session, but by the time a
   developer acts, `app/`/`worker/`/`app/db/migrations/` may have moved again. The Build-status reconciliation
   table is only trustworthy on 2026-07-19; treat every row as "verify the call before you trust it."
2. **I corrected the sixth pass's false "0009 does not exist" claim, but I did not independently re-run the
   migrations or the test suite** — I read the migration files and the writer code and grep'd for the write
   paths. It is possible (though the file contents strongly indicate otherwise) that `0009` is on disk but not
   yet applied to any standing environment, or that `0010`'s seed conflicts with an existing row. F1/F7/F8 QA
   must confirm application, not just presence, before V1 relies on it.
3. **tasks.md is stale on the same points this plan corrects** (its F7 context still says "`0009` not yet on
   disk"; it does not mark F6/W1/W4 done). This plan and tasks.md now disagree about build status. Until
   tasks.md is regenerated, a developer reading tasks.md alone will still re-derive stale intent — so the
   RK-DRIFT mitigation must be applied to tasks.md in the same round, not just here.
4. **Four ADRs (0022/0023/0017-0018/0019) still converge on one unbuilt `worker/scheduler.py` +
   `app/persistence/job_run.py` seam, and nothing mechanical enforces coordinated build order on a non-git
   repo.** tasks.md sequences them (C14 → C8 → C13 sweep/lock-hoist → C11 CAS), but the dependency is only as
   strong as that sequencing, which the code does not enforce. This is unchanged from the sixth pass; naming it
   again is not resolving it.
5. **The 0021→0022→0023 tower is three ADRs and five risk entries about roughly ten lines of unbuilt code**
   (thread one period into a producer factory + one pre-persistence assertion + a sweep loop under a hoisted
   lock). The decomposition is sound on paper, but the ratio of decision-paper to code is a warning sign that
   this seam has been *analyzed* far more than it has been *built*. The single highest-value action for this
   feature is to implement C14+C13, not to refine the ADRs further.
6. **RK-ORCH-UNWIRED (3 of 5 categories) remains the largest unbuilt surface and is not gated** — decided under
   ADR-0011, but only V1 AC2 (strengthened) backstops it, and only against F8's fully-credentialed env; against
   an empty env SC2 passes proving nothing.
7. **ADR-0023's "R12 last run = newest `job_run`" is load-bearing on the sweep running current-month LAST.** If
   a future latency change reorders the sweep, the newest row becomes a backfill month and R12's headline
   silently changes meaning. The oldest→newest ordering must be asserted by a test (C13 AC1), not left as an
   implementation preference.
8. **ADR-0018's single-worker / singleton-scheduler ceiling is easy to breach silently** (someone sets
   `--workers 4`, gets N duplicate schedulers each running the whole ADR-0023 sweep, papered over only by the
   advisory lock). Must be a checked control (V3/V4), not a comment.
9. **I asserted RK-DRIFT as the dominant risk but cannot fully mitigate it from inside an architect pass** —
   the mitigation is a process discipline (diff artifacts against the tree every round) that depends on every
   future actor following it. Absent CI or git, it is an honor system, and the six-pass history shows the
   honor system already failed twice (ADR-0020 dropped from the plan for a pass; `0009` mis-stated as
   nonexistent).
10. **I chose to mint no ADR, which is defensible but is also a judgment call a reviewer could contest** — one
    could argue RK-DRIFT deserves a durable, cited record so future passes stop re-introducing drift. I judged
    it a process control without sponsor ratification and kept it as a risk; if the sponsor wants it durable,
    that is a one-line ADR to add next round (append-only), not a reason to hold this plan.

---

## Handoff for tasks.md

1. **Regenerate tasks.md against the corrected build status in the same round** (RK-DRIFT): F6 (`0010`) and F7
   (`0009` schema) are DONE — F7's remaining scope is only the C9 *write path*; W1/W4 are DONE. Do not re-issue
   them as unbuilt. Diff every "unbuilt/nonexistent" claim against `ls app/db/migrations/`, `ls adr/`, and the
   named symbols before publishing.
2. **The highest-value unbuilt work is the scheduler/persistence seam, built as ONE coordinated change:** C14
   (ADR-0022 period single-source-of-truth + pre-persistence assertion) → C8 (ADR-0017/0018 out-of-band
   dispatch, expose a `run_job(period=X)` path) → C13 (ADR-0021/0023 sweep loop + lock hoist + oldest→newest
   ordering, single-month `MAX_RUN_AGE`) → C11 (ADR-0019 `finish_job_run` CAS) + C10 (reaper) + C12 (RK-DBLOST,
   including the new sweep-level lock `finally`). Sequence, do not fan out four actors onto the same seam.
3. **Wire the three unbuilt pool producers (C3/C4/C6, ADR-0011)** and remove the three module `cost_fact`
   writers (C7, RK-DUP-UPSERT). Strengthen V1 AC2 so a category with inputs present must yield Computed cells.
4. **Build the C9 unattributed blocked-write path** (schema is ready via `0009`; the writer is not) so a
   Langfuse outage persists a `state='blocked'` row (ADR-0007 §3).
5. **Build the JSON API + refresh dispatch (W2/W3/W5–W10)** on the existing W1/W4 shell, against ADR-0020
   (range), ADR-0007/0009/0010 (state parity), ADR-0016/0018/0019/0023 (newest-run job status), and ADR-0017
   (`202` fire-and-forget). The `route_table` seam (`app/web/routes.py`) is ready for V2/R17.
6. **F4's per-period vendor cache is a precondition for the sweep** — sequence it before C13; C13 AC8 must
   assert the cache is genuinely HIT on a backfilled-month re-run, not merely present.
7. **OQ-R11-2 is RESOLVED (ADR-0007 §3);** DG-R11-PCT is a one-time documentation reconciliation against
   `llm_cost.py`'s stale "interim" comment, not a reopen.

---

## Addendum — architect passes

**First/second passes (2026-07-18)** minted ADR-0018 (topology/dispatch + stuck-`running` corner) and ADR-0019
(reaper↔live-run compare-and-set); recorded RK-DBLOST.
**Third pass (2026-07-18)** folded ADR-0020 (read-API date-range contract) after it had drifted out of the plan.
**Fourth pass (2026-07-18)** surfaced RK-STALE-PRIOR-PERIOD; minted ADR-0021.
**Fifth pass (2026-07-18)** surfaced RK-PERIOD-DECOUPLED; minted ADR-0022.
**Sixth pass (2026-07-19)** found the ADR-0021/0022 composition contradiction; minted ADR-0023.
**Seventh pass (2026-07-19, this write)** re-verified the load-bearing seams against the code and found the
prior plan **stale**: migrations `0009` and `0010` are on disk (F7-schema and F6 DONE — the sixth pass asserted
`0009` "does not exist"); the web skeleton + shell (W1/W4) are built; ADR-0024 is on disk and was unreferenced.
Corrected the Data Model, Integration Points I1, ADR Index, and every build-status claim; added the
Build-status reconciliation table and **RK-DRIFT** as the dominant process risk. Re-confirmed RK-ORCH-UNWIRED,
RK-PERIOD-DECOUPLED, RK-DUP-UPSERT, RK-SWEEP-GRANULARITY, RK-REAPER-RACE, and the unbuilt JSON API/dispatch as
still live. **Minted no ADR** (see "Why no ADR this pass") — the outstanding work is already-decided-but-unbuilt
and needs implementation, not another decision record. **No prior ADR edited or deleted; the set remains
append-only at 0001–0024.**
