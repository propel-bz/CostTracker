# Tasks: Sonic Cost Dashboard — Standalone App + Automated Ingestion (v1)

Owner: architect · Status: ACTIVE — regenerated 2026-07-19 from the AMENDED `spec.md`
(R14/R15/SC4 deferred), the current `plan.md` (DRAFT, **sixth architect pass**), `design.md`
(Revision 4), and **every `adr/*.md` `Status:` line re-read from the ADR files themselves this
session** — the full on-disk set is now **0001–0023**.

**This revision supersedes the prior tasks.md, which reconciled only to ADRs 0001–0022.** One
material correction closes a real decomposition gap the plan's sixth pass surfaced:

- **ADR-0023 (`accepted`) — a scheduled trailing-window tick is N single-period runs (one `job_run`
  per month) under one continuously-held lock, not one multi-period run — is now on disk and
  decomposed.** ADR-0021 (trailing window) and ADR-0022 (one run == one period, `job_run.period` ==
  every produced record's `period`) are each individually correct but **contradict in composition**:
  honoring ADR-0022's one-period-per-`job_run` assertion forces the ADR-0021 window to be **N
  single-period runs**, while the prior tasks.md sized `MAX_RUN_AGE` (C10 AC1 / C13 AC5) for a single
  **"multi-month run"** — mutually unsatisfiable. ADR-0023 resolves it as a decision (not a product
  gate): a tick is a **sweep** of N single-period runs, ordered **oldest→newest, ending on the
  current month**, under **one continuously-held** advisory lock (hoisted up from inside per-call
  `enqueue_run`); R12's "last run" is the **newest** `job_run`; `MAX_RUN_AGE` reverts to
  **single-month** (correcting — not editing — ADR-0021's `(1+N)×` consequence). No schema change.
  → folded into **C13** (sweep loop + lock hoist + oldest→newest ordering), **C10** (single-month
  `MAX_RUN_AGE`), **C12** (sweep-level lock `finally` swallow-and-log), **W2** (newest-`job_run`
  selection + the "old-backfill failure does not hijack R12" test + sweep-atomicity test), **V3**
  (single-month per-run sizing / whole sweep within cadence), **V4** (sweep atomicity). Decided-but-
  unbuilt under an `accepted` ADR — **ordinary tickets, NOT a decision gate.**

**Prior-revision corrections (retained):** ADR-0022 (run-target-period single source of truth →
**C14**), ADR-0021 (scheduler trailing-window + bounded refresh `period` → **C13/W3/C8/C10**),
ADR-0019 (`finish_job_run` compare-and-set → **C11**), RK-DBLOST (`enqueue_run` defined-outcome
hardening → **C12**), and ADR-0020 (read-API date-range contract → **W2/W5/W6**) are unchanged here
except where ADR-0023 tightens their sweep-granularity / newest-run acceptance criteria.

Traces to: `spec.md` (APPROVED, AMENDED 2026-07-18), `plan.md` (sixth pass), `design.md`,
`adr/0001`–`adr/0023`, `constitution.md`, `notes.md`, `DATABASE_SCHEMA.md`,
`poc_org_cost_allocation.py`.

---

## Ground-truth verification for this decomposition (read first)

ADR `Status:` lines, read directly from `adr/*.md` this session:

| ADR | Status | Bearing on v1 tickets |
|---|---|---|
| 0001 app-owned datastore, prod read-only | accepted | F1, F2 |
| 0002 finops role storage + email auth | **deferred** | out of v1; **no v1 ticket depends on it → NOT a v1 gate** (re-opens when auth resumes) |
| 0003 period = month, recompute in place; prior months recompute when targeted | accepted | F1, C7, C13, C14 |
| 0004 blocked first-class, denominator honesty | accepted | C3, C4, C5 |
| 0005 v1 unauthenticated on trusted network | accepted | W1, W3, V4 |
| 0006 worker always-on host | accepted | C8, V3 |
| 0007 blocked/not-yet-run/delta contract; unattributed Blockable; **$0-LLM % = n/a/null, never 0% (§3)** | accepted | W2, W5, W6, C9, W9 |
| 0008 forward-only migrations; reconcile unattributed via `0009` | accepted | F7, C9 |
| 0009 pool_degraded extends to Fathom/Notion pools | accepted | C5, W7 |
| 0010 vendor composite cell dual-caveat rendering | accepted | C5, W5, W6, W7 |
| 0011 orchestrator is sole cost_fact writer; wire pool modules | accepted | C3, C4, C6, C7 |
| 0012 zero pool total + nonzero bill stays Computed-$0.00 for v1 | accepted (sponsor tradeoff) | DG-ZERO-BILL (resolved) → C3/C4/C5 |
| 0013 HubSpot legitimately blocked-heavy at launch | accepted (sponsor tradeoff) | DG-HUBSPOT-CASCADE (resolved) → C5 |
| 0014 excluded-org LLM session dropped, not unattributed | accepted (sponsor tradeoff) | DG-EXCL-LLM (resolved) → C2 |
| 0015 zero-bill exception stays unexposed via API/UI in v1 | accepted (sponsor tradeoff) | DG-ZEROBILL-AUDIT (resolved) → W2/W8 |
| 0016 whole-run failure → explicit "last run failed" state | accepted (**no tradeoff, self-ratified**) | ordinary ticket W10 — **NOT a gate** |
| 0017 on-demand refresh out-of-band; `POST /api/refresh` → `202`, never inline | accepted | C8, W3 |
| 0018 one co-located always-on process; in-process dispatch (no `queued` state); singleton scheduler; zombie-`running` reaper | accepted | C8, C10, W3, W10, V3, V4 |
| 0019 reaper↔live-run coordination: `finish_job_run` compare-and-set on `status='running'` | accepted | C11, C10, W10 |
| 0020 read-API date-range contract month-granular; malformed → 400, never empty 200 | accepted | W2, W5, W6 |
| 0021 prior/closed periods need a recompute surface: scheduler trailing window; refresh optional bounded `period`; no schema change | accepted | C13, W3, C8, C10, V3, V1 |
| 0022 run-target-period single source of truth; producer built for resolved period; identity asserted before persistence; no schema change | accepted | C14, C8, C13, W3, C6, C7, V1 |
| **0023 trailing-window tick is N single-period runs under one held lock; R12 last-run = newest `job_run`; `MAX_RUN_AGE` single-month; no schema change** | **accepted** | **C13, C10, C12, W2, W10, V3, V4** |

**No ADR is `proposed`.** ADR-0002 is `deferred` and out of v1 scope (re-opens when auth resumes) —
no v1 ticket depends on it, so it is **not** a v1 decision gate. ADR-0021/0022/0023 are `accepted`
architecture choices with no product tradeoff to close — decomposed as ordinary tickets
(C13/C14/C10/C12/W2/W3/C8), never carried as gates.

### Decision-gate audit (applied the "could a competent dev resolve this from spec+accepted ADRs?" test)

- **DG-R11-PCT — RESOLVED, not open.** The unattributed-LLM percentage over a `$0` LLM-spend
  denominator is **closed by accepted, sponsor-ratified ADR-0007 §3**: render `"n/a"` /
  `pct_of_llm: null`, never `"0%"`. `llm_cost.py`'s "unratified interim" comment and any older
  tasks/plan prose are stale; **an accepted ADR wins over a stale code comment.** No sponsor
  round-trip is required — a developer builds W9 to ADR-0007 §3. Carried as a **resolved** gate for
  the traceability record only (so W9's dependency reads as a decision, not silence). It does **not**
  stop the pipeline.
- **DG-ZERO-BILL / DG-HUBSPOT-CASCADE / DG-EXCL-LLM / DG-ZEROBILL-AUDIT — RESOLVED.** Each was a
  genuine product tradeoff in a prior round (Computed-$0 vs Block; accept blocked-heavy HubSpot vs
  partial allocation; drop excluded-org sessions vs fold into unattributed; expose the zero-bill
  audit numbers vs not) and each was decided by a sponsor-ratified ADR (0012/0013/0014/0015). Kept as
  **resolved** gates wired into the tickets whose acceptance criteria they freeze, so no developer
  re-litigates a settled call.
- **DG-JOB-FAIL — NOT a gate.** ADR-0016 states plainly "No genuine tradeoff exists between the
  candidate readings" and was self-ratified. A developer builds W10 to ADR-0016 with no product
  judgment required. An ordinary ticket note on W10.
- **RK-SWEEP-GRANULARITY (ADR-0023) — NOT a gate.** The ADR-0021/0022 composition contradiction is a
  pure engineering reconciliation the architect self-ratified in ADR-0023 (`accepted`); "which
  reading of two accepted ADRs a developer builds" is settled on paper. Decomposed as ordinary work
  on C13/C10/C12/W2 — no sponsor round-trip. Recorded here so it is not mistaken for an open gate
  merely because plan.md flags it prominently as this pass's headline finding.

**Decided-but-unbuilt engineering areas (governed by accepted ADRs — tickets, NOT gates):**

- **RK-SWEEP-GRANULARITY** (ADR-0023, NEW): the scheduled tick must be built as a sweep of N
  single-period runs under one continuously-held lock; `MAX_RUN_AGE` single-month; R12 = newest run →
  **C13 / C10 / C12 / W2**.
- **RK-PERIOD-DECOUPLED** (ADR-0022): the `enqueue_run`/`run_job`/`RecomputeScheduler` seam threads
  the run's period to `job_run.period` but not to record production → **C14**, sequenced ahead of
  C8/C13/W3.
- **RK-STALE-PRIOR-PERIOD** (ADR-0021): every invocation surface hard-codes `current_period()` → a
  closed-month bill never reflects → **C13 / W3 / C8 / C10**.
- **RK-ORCH-UNWIRED** (ADR-0011): `orchestrator.py` registers `infra_storage`/`infra_shared`/
  `data_pipeline` as `NotYetImplementedCategory` placeholders → **C3/C4/C6**.
- **RK-DUP-UPSERT** (ADR-0011 §2): direct `INSERT INTO cost_fact` in `storage_shared_infra.py`,
  `data_pipeline.py`, and `llm_cost.py` → **C7**.
- **RK-STALE-SCHEMA / migration `0009`** (ADR-0008): `unattributed_llm` cannot represent a blocked
  state. **F7's schema half is DONE (`0009` on disk, applied, QA-verified PASS 2026-07-19)** — the
  remaining scope is C9's Blockable write path against this schema.
- **RK-REFRESH-SYNC / RK-TOPOLOGY / RK-ZOMBIE-RUN / RK-REAPER-RACE / RK-DBLOST**
  (ADR-0017/0018/0019 + plan Addendum) → **C8 / C10 / C11 / C12 / W3 / W10 / V3 / V4**.

> **Verify-first (constitution rule 3; plan self-assessment #4/#5).** The repo root is not a git
> checkout and `app/`/`worker/` churn between sessions. Every "LIVE" code flag below was true at the
> plan's read but MUST be re-confirmed against the live tree before a ticket acts — treat each as
> "verify the *call*, not just the *signature*, then fix." Line numbers inherited from prior passes
> may drift; anchor on the named function/symbol. No compute code is self-certified; each ticket
> requires independent `qa-engineer` sign-off.

**Grid (from schema, source of truth):** 13 in-scope orgs (`sonic.organisation WHERE active` minus
65/780, R5) × 5 categories, `vendor_saas` split into 3 slices (Fathom/Notion/HubSpot). Only 11
client warehouse schemas exist → ≥2 in-scope orgs have no schema and must be Blocked, never zeroed
(RK3). `reporting_ingestion_runs` exists in only 5 schemas → data-pipeline is Blocked-heavy at
launch (RK5).

---

## Decision gates

All gates are **RESOLVED** by accepted ADRs on disk; the workflow does not pause. They are retained
as explicit resolution records so no developer re-litigates a settled call and Build+Verify has a
resolution trail. **There are zero open gates in this decomposition.**

### DG-R11-PCT — Unattributed-LLM percentage when a period's total LLM spend is `$0` · Type: decision-gate · **RESOLVED (ADR-0007 §3)**
- Traces to: R11, R18, G2; design.md OQ-R11-2; ADR-0007 §3.
- Question: When a period's total LLM spend is genuinely `$0`, the unattributed percentage
  (`unattributed_$ / total_LLM_$`) has a `$0` denominator and is undefined. How does it render?
- **Resolution (ADR-0007 §3, accepted, sponsor-ratified 2026-07-18):** render an explicit `"n/a"` /
  `pct_of_llm: null`, **never** `"0%"` (the ratio is undefined, not zero). An accepted ADR governs
  over `llm_cost.py`'s stale "unratified interim" comment and any older tasks/plan prose. W9 builds
  to this contract; do **not** ship a fabricated `"0%"` under any reading. No sponsor round-trip;
  no new ADR.
- Blocks: W9 (build to the ADR-0007 §3 contract). Does NOT block C2 (stores `null`, agnostic) or C9.

### DG-ZERO-BILL — Zero measured pool total against a nonzero bill · Type: decision-gate · **RESOLVED (ADR-0012)**
- Traces to: R2, G2, SC2; ADR-0012; spec "Second deferral".
- **Resolution (sponsor, ADR-0012 `accepted`):** keep the shipped **Computed-$0.00** for v1; sponsor
  **DECLINED** the stricter Block alternative the architect recommended. Flagged for Phase-3
  reconsideration. **No v1 code change**; `test_ac3_measured_zero_is_computed_not_blocked` is correct
  as shipped. C3/C4/C5 build the shipped `total == 0` branch; do NOT change it to Block.
- Freezes the C3/C4/C5 numerator. Does not stop the pipeline.

### DG-HUBSPOT-CASCADE — HubSpot legitimately blocked-heavy at launch · Type: decision-gate · **RESOLVED (ADR-0013)**
- Traces to: R2, R6, R9, R16; ADR-0013.
- **Resolution (sponsor, ADR-0013 `accepted`):** confirmed **as-is** — blocked-heavy HubSpot at
  launch is the expected, honest outcome; partial-upstream allocation is out of v1 (would need a
  superseding ADR). C5/C6 build the ADR-0004/0009 default; surface honestly in R9/R16 (W7).
- Freezes C5's HubSpot handling. Does not stop the pipeline.

### DG-EXCL-LLM — Attribution of an LLM session that resolves to an *excluded* org (65/780) · Type: decision-gate · **RESOLVED (ADR-0014)**
- Traces to: R5, R11 (their direct conflict).
- **Resolution (sponsor, ADR-0014 `accepted`):** **drop entirely** — dropped from BOTH org totals
  AND the unattributed bucket. `llm_cost.py` already implements this (control-flow read); QA must
  PROVE it under a fixture with a 65/780 session — C2 AC3.
- Freezes C2's excluded-org handling. Does not stop the pipeline.

### DG-ZEROBILL-AUDIT — Auditability of the accepted ADR-0012 Computed-$0.00 exception · Type: decision-gate · **RESOLVED (ADR-0015)**
- Traces to: R2/G2, R10, R18; design OQ-R6-2; ADR-0015.
- **Resolution (sponsor, ADR-0015 `accepted`):** **keep invisible for v1** — sponsor **DECLINED** the
  architect's audit-exposure recommendation. W2/W8 build WITHOUT new bill-total/measured-pool-total
  fields; do not invent them. Flagged for Phase-3 reconsideration.
- Freezes the W2/W8 contract as "no new field." Does not stop the pipeline.

### DG-CROSS-5 — Wholly-failed backfill run for a closed month: no dashboard signal · Type: decision-gate · **RESOLVED (ADR-0025)**
- Traces to: G2, R9, R12; ADR-0023 §3; ADR-0025.
- Question: under ADR-0023's trailing-window sweep, a wholly-failed backfill run for an
  already-closed month leaves that month's cells showing a stale Blocked reason indefinitely,
  with no dashboard signal the re-check ever failed. Accept as a v1 limitation, or add a minimal
  staleness surface?
- **Resolution (sponsor, 2026-07-19, ADR-0025 `accepted`):** **accept as a documented v1
  limitation** — same precedent as ADR-0012's zero-bill exception. No run-history view, no
  backfill-failure signal, no gaps-view staleness marker ship in v1. W7/W10 build without this
  signal; no added scope. Flagged for Phase-3 reconsideration alongside ADR-0012.
- Does not block W7/W10 or anything downstream.

---

## Foundation

### F1 — App-owned datastore: migrations 0001–0006 applied (0007/0008 held out) · Type: foundation
- Traces to: R2, R3, R6, R7–R12; ADR-0001, ADR-0003, ADR-0005 control 4.
- Acceptance criteria:
  1. A separate Postgres DB (NOT Sonic prod) has `0001`–`0006` applied: `manual_bill_total`,
     `job_run`, `cost_fact`, `unattributed_llm`, `allocation_rule`, `org_warehouse_map`.
  2. `cost_fact` has the effective `UNIQUE(org_id, cost_type, vendor_slice, period)` as two partial
     unique indexes (NULL vs non-NULL `vendor_slice`) AND `CHECK ((state='blocked') = (amount_usd IS
     NULL))` — verified by rejecting `blocked`+non-null and `computed`+null inserts.
  3. `cost_fact.period` = first-of-month (ADR-0003); `cost_type` constrained to 5 values;
     `vendor_slice ∈ {fathom,notion,hubspot,NULL}`.
  4. `manual_bill_total` has `UNIQUE(cost_type, vendor_slice, period)`.
  5. `0007_login_session`/`0008_finops_role_grant` exist on disk but are NOT applied — verified by
     absence from `schema_migrations` and the live schema (ADR-0005 control 4; V4).
  6. No DDL touches any Sonic prod table; the runner skips already-applied filenames (re-runnable).
- Depends on: (none)
- **Status: PASS (all 6 ACs), 2026-07-19.** Independently reproduced against a from-empty disposable
  Postgres, cross-checked against the real standing app DB: all 6 tables + constraints correct,
  CHECK/partial-unique-index rejections live-reproduced (blocked+non-null, computed+null, duplicate
  vendor/non-vendor keys), period/cost_type/vendor_slice constraints live-rejected on bad input,
  0007/0008 confirmed on-disk-but-unapplied (absent from `schema_migrations` and live schema on both
  DBs), no Sonic-referencing DDL, runner idempotent (2nd/3rd run = no-op). Non-blocking follow-up:
  `test_no_migration_ddl_references_sonic_prod`'s comment-stripping is naively `--`-based and would
  silently strip a `--` inside a future string literal before the regex ever sees it — no false
  negative today (manually grepped the raw file content to confirm), but the guard itself should be
  hardened to not treat `--` inside a quoted string as a comment start.

### F2 — Read-only Sonic prod connection + secret handling + bounded timeout · Type: foundation
- Traces to: R2, R4; I1; ADR-0001, ADR-0005 control 2; ADR-0024 (`accepted`); constitution rules 2, 6.
- Acceptance criteria:
  1. Worker connects to the configured `SONIC_DATABASE_URL` via a READ-ONLY role with a bounded
     `statement_timeout`; an INSERT/UPDATE/DDL attempt through this connection fails. **Per
     ADR-0024 (`accepted`, ratified by sponsor 2026-07-19): verified against whatever host
     `SONIC_DATABASE_URL` resolves to at verification time — currently the dev host
     (`propel-dashboarddev.postgres.database.azure.com`).** Verification against the literal named
     production instance (`proddashboarddatabase.postgres.database.azure.com`, ADR-0001/plan.md I1)
     is deferred to **V4** by the same ADR — do not re-litigate this here; V4 AC2 is where it closes.
  2. A read replica is used if available; else primary with the timeout.
  3. All source credentials (Sonic DSN, Langfuse, Fathom, Notion) load from `.env`/env only; a repo
     grep for known secret patterns is clean.
  4. **`db-safety-auditor` sign-off (constitution rule 6), scoped to the automated code path** —
     independent of and in addition to qa-engineer's functional verification. Per ADR-0026
     (`accepted`): the "single entry point" guarantee covers `worker/db/sonic.py` and everything
     that calls it (the automated worker/scheduler/web path); `poc_org_cost_allocation.py` is a
     separate, standalone, human-operated reference tool intentionally excluded from this
     guarantee by sponsor decision — its unenforced connection code is NOT a gate-blocking finding
     against this AC. Not required to be against a live production connection (none is in use per
     ADR-0024).
- Depends on: (none)
- **Status: PASS (all 4 ACs), 2026-07-19.** AC1–3 independently re-verified by qa-engineer against
  the ADR-0024-amended criteria (live connection test against the dev host: read-only=True, 30s
  timeout, INSERT/UPDATE/DDL all rejected with `ReadOnlySqlTransaction`). AC4: `db-safety-auditor`'s
  first pass correctly found `poc_org_cost_allocation.py`'s unenforced connection as a real gap
  against the guarantee as originally scoped; the sponsor resolved this by explicitly excluding
  that standalone file from the guarantee (ADR-0026) rather than modifying it. The automated path
  itself (`worker/db/sonic.py` and all its callers) passed every check the auditor ran against it:
  single entry point (for the automated path), session-level read-only enforcement, bounded
  timeout, no write-shaped SQL reachable through it, live-reproduced write rejection, and credential
  hygiene. Only the role-level-grants check (#6) does not hold for the current dev credential — an
  accepted characteristic of the dev host, not a defect; must be re-checked against the real
  production role at V4, per the auditor's own residual-risk note.
- **Prior-attempt note, retained for the record (do not re-derive):** an earlier attempt at this
  ticket recorded the same dev-host decision as inline tasks.md/DEPLOYMENT.md prose rather than an
  ADR. A downstream qa-engineer pass correctly flagged that as an unverifiable, unbacked claim (no
  git history exists in this repo to corroborate an external origin, and every other sponsor
  decision in this project is ADR-ratified) and reverted it — the right call given what was
  actually in the repo at that time. ADR-0024 is the corrected, durable record of the same
  decision; it did not exist at the time of that prior attempt. This entry now cites it properly.

### F3 — Verified org → warehouse-schema mapping + re-verification cadence · Type: foundation
- Traces to: R2, R5; `org_warehouse_map`, RK3.
- Acceptance criteria:
  1. `org_warehouse_map` populated by explicit engineering verification (`verified_by`,
     `verified_at`), NOT by string derivation from `org.domain`.
  2. Every in-scope org has exactly one active `warehouse_schema` row OR a recorded "no schema"
     state; none silently absent. **The literal count "13" is a production-data fact, deferred to
     V4 per ADR-0027 — see that ADR — verify against whatever org set actually exists in the
     connected environment.** Non-Sonic tenant `wellrank` excluded from the storage denominator.
  3. Each mapped schema confirmed present in prod via `pg_namespace` at population time.
  4. An in-scope org with no active mapped schema is representable so C3/C4 can Block it (never 0).
  5. A stated re-verification cadence exists (orgs/schemas drift; not one-and-done).
- Depends on: F1, F2
- **Status: PASS (all 5 ACs), 2026-07-19.** qa-engineer independently reproduced every criterion
  against both the real dev-host Sonic connection and a fresh isolated Postgres container —
  including confirming the domain-vs-ID mismatch ADR-0027 already resolved, and structurally
  proving "exactly one active row" is enforced by a DB constraint, not just application logic.

### F4 — Productionize source adapters for all-orgs reads (incl. per-period vendor caching) · Type: foundation
- Traces to: R2, R4, R5, R11; C2, I1–I4; RK7.
- Acceptance criteria:
  1. `SonicDB` (read-only): in-scope org list; `pg_total_relation_size` storage bytes;
     `<schema>.reporting_ingestion_runs` row sums; `client_meetings` (Fathom join); `client_notion`
     (Notion join); `chat_sessions` (session→org).
  2. A missing `reporting_ingestion_runs` surfaces as a DISTINCT "table absent" condition (catch
     `UndefinedTable`, roll back), NEVER a silent 0.
  3. `LangfuseSource` uses the **v1** Metrics API grouped by `sessionId` with the 1000-row weekly
     re-chunk guard; it does NOT query the DB/ClickHouse and is NOT upgraded to v2.
  4. `FathomSource`/`NotionSource` return word counts; a missing API key is a blockable condition,
     never an empty result computing to 0. **Vendor word counts are cached per period (RK7) and
     refreshed at most once per period — this cache is a PRECONDITION for ADR-0021's trailing window
     (C13): a closed month's re-run must hit the cache, not re-crawl Notion (~2.5–3.5h) per
     backfilled month. With ADR-0023's sweep issuing one run per backfilled month, an un-cached
     backfill would multiply the multi-hour crawl by N — F4 AC4's cache must be genuinely HIT on a
     backfilled-month re-run (exercised by C13 AC1/V3), not merely present.**
- Depends on: F2
- **Status: PASS (all 4 ACs), 2026-07-19.** qa-engineer independently reproduced AC1–3 (pre-existing
  from an earlier round) and the new AC4 caching work this round: cache-hit/genuine-miss/cross-
  process-restart-survival all independently reproduced via QA's own scripts, not the developer's
  tests alone. Real gap found and closed: C5 never actually required wiring `period` through to
  these adapters, which would have silently made the cache inert — C5 AC7 now requires it explicitly.

### F5 — Manual bill totals: offline entry path + presence-based gating · Type: foundation
- Traces to: R6; I5, `manual_bill_total`.
- Acceptance criteria:
  1. A non-dashboard mechanism (CLI `app/cli/manual_bill_total.py` or documented direct-insert)
     writes `manual_bill_total` rows with `entered_by`/`entered_at`/`source`, unique on
     `(cost_type, vendor_slice, period)`.
  2. Compute decides Computed vs Blocked by PRESENCE/ABSENCE of the total, never by a default value.
  3. **A total can be entered for ANY month, including a closed prior one (`--period M`).** This is
     the expected timing (ADR-0003: bills arrive after month close); it reaches `cost_fact` only when
     a run targets that period — the targeting surface is C13/W3 (ADR-0021), it drives the
     computation not just the job label (ADR-0022/C14), and each targeted month is its own
     single-period sweep run (ADR-0023/C13).
  4. No dashboard route/form/endpoint accepts a manual total (enforced later by V2).
- Depends on: F1
- **Status: PASS (all 4 ACs), 2026-07-19.** Independently reproduced against a fresh disposable
  Postgres: DB-level partial-unique-index enforcement confirmed (not just app discipline), presence/
  absence gating confirmed structurally incapable of defaulting (including the `$0.00`-is-Computed
  edge case), closed-prior-month entry via `--period` confirmed live, zero dashboard route/form
  references `manual_bill_total`. Non-blocking follow-ups tracked: CLI accepts negative amounts and
  unbounded future periods with no validation; corrections overwrite prior `entered_by`/`entered_at`
  in place with no history table.

### F6 — Seed allocation-rule text (incl. provisional-proxy disclosure) · Type: foundation
- Traces to: R10; `allocation_rule`, RK4.
- Acceptance criteria:
  1. `allocation_rule` holds one active method per category/slice in plain language, distinguishing
     LLM (direct usage) from the 4 pooled/manual categories.
  2. Fathom/Notion `description` explicitly states word-count is a PROVISIONAL, unbenchmarked proxy
     (RK4) — no reader may mistake it for a validated key.
- Depends on: F1
- **Status: PASS (all 2 ACs), 2026-07-19.** Independently reproduced against a fresh disposable
  Postgres via the real migration runner: exactly 7 active rows (one per category/slice), schema-
  enforced uniqueness (duplicate active-row insert rejected by constraint, not just seed-time
  convention), LLM row unambiguously "direct" vs the 4 pooled/manual rows, Fathom/Notion disclosure
  doubly reinforced (both `method_name` and `description`) as PROVISIONAL/UNBENCHMARKED, HubSpot
  correctly not conflated with the word-count proxy. Non-blocking wording nit: `infra_storage`'s
  description uses the word "direct" to describe its input metric, which is otherwise the exact word
  distinguishing LLM's row — unambiguous in context but worth a copy-review pass.

### F7 — Migration `0009`: reconcile `unattributed_llm` to ADR-0007 (forward-only) · Type: foundation
- Traces to: R2, R11; ADR-0007 §3, ADR-0008; RK-STALE-SCHEMA.
- Context (verify live): `app/db/migrations/` held `0001`–`0008` at plan read; `0004` has
  `amount_usd NOT NULL`, no `state`, writes no row on a Langfuse outage. In-place edit of `0004` is a
  silent no-op where it already applied.
- Acceptance criteria:
  1. A NEW `0009` (`0004` untouched): `ADD COLUMN state TEXT NOT NULL DEFAULT 'computed' CHECK (state
     IN ('computed','blocked'))`; `ADD COLUMN blocked_reason TEXT` with `CHECK ((state='blocked') =
     (blocked_reason IS NOT NULL))`; `ALTER COLUMN amount_usd DROP NOT NULL`; `CHECK
     ((state='blocked') = (amount_usd IS NULL))`. `pct_of_llm` stays nullable.
  2. `0004` is NOT edited in place (verified by inspection + runner re-applying only `0009`).
  3. **QA-verified (qa-engineer):** `0009` applies cleanly (a) where `0004` already ran (backfill
     exercised) and (b) on a fresh DB `0004`→`0009`. No rollback path → a half-apply must be proven
     impossible; `ALTER`s written defensively against whichever `0004` shape landed.
- Depends on: F1
- **Status: PASS (all 3 ACs), 2026-07-19.** Independently reproduced against a fresh disposable
  Postgres: all 3 CHECK constraints live-verified non-inverted across all 4 state/amount/reason
  combinations, `0004` confirmed byte-shape-untouched (still `amount_usd NOT NULL`, no `state`
  column), runner confirmed to re-apply only `0009`(+`0010`) never touching `0004`, both the backfill
  (0004-already-ran) and fresh (0004→0009) paths applied cleanly, and half-apply impossibility was
  actually reproduced (not just trusted from a comment) by injecting a mid-batch failure and
  confirming Postgres's implicit-transaction rollback undoes the whole file atomically. Non-blocking
  follow-up: the migration's defensive `IF NOT EXISTS`/`IF EXISTS` guards against a hypothetical
  alternate `0004` shape were not stress-tested (only one `0004` shape exists on disk today).

### F8 — Provision the standing V1/V3 verification environment · Type: foundation
- Traces to: SC2, SC3; V1 AC7, V3; plan self-assessment.
- Rationale: F2 loads secrets; no other ticket *provisions* a standing, real, credentialed
  environment. V1's SC2 coverage check and V3's soak prove nothing against an empty, all-Blocked env.
- Acceptance criteria:
  1. A persistent `APP_DATABASE_URL` (app-owned DB, F1's schema applied) is provisioned and outlives
     a single run.
  2. Real, working `LANGFUSE_*`/`FATHOM_API_KEY`/`NOTION_API_KEY` credentials (or a documented,
     representative equivalent) are configured — enough that ≥1 category besides `llm` can actually
     Compute, so V1 AC2 is exercisable.
  3. At least one month of `manual_bill_total` rows (storage, shared-infra, data-pipeline, and ≥2 of
     the 3 vendor bills) is seeded via F5's offline path. **Additionally seed ≥1 CLOSED prior month's
     totals so C13's trailing-window sweep flip (Blocked→Computed) and V1's closed-month check are
     exercisable.**
  4. The environment matches the ADR-0006 always-on host V3 soaks against, running as ADR-0018's
     single co-located process with a single web worker (not an ad-hoc local run).
  5. Owned by `devops`/infra, documented as a standing dependency (drift re-provisioning).
- Depends on: F1, F2, F5
- **Status: PASS (all 5 ACs), 2026-07-19.** AC2 satisfied via the sponsor-directed representative-
  equivalent path (real Langfuse/Fathom/Notion creds remain unavailable): a local fixture HTTP server
  stands in for Fathom/Notion, reached through a genuine `base_url` override on the real, unmodified
  `FathomSource`/`NotionSource` adapter classes (not a bypass — QA added a negative-control test
  pointing at an unreachable port and got a real `ConnectionError`, proving actual HTTP calls occur).
  QA independently hand-derived expected dollar figures from the fixture content before running
  anything, then ran the real `SonicDB → C1 → run_orchestrator → run_job` pipeline twice and got an
  exact match — genuine computation, not hardcoded. AC1/AC3/AC4/AC5 independently reproduced. Real,
  currently-live operational risk confirmed (not just documented): this standing DB is shared with
  concurrent test runs, and `tests/conftest.py::db_conn` unconditionally `TRUNCATE`s
  `manual_bill_total` against it — QA watched F8's own seeded rows get wiped mid-session by unrelated
  concurrent activity. Anyone relying on this environment must re-seed and re-verify row counts
  immediately before use; this is now explicit in `worker/DEPLOYMENT.md`. Other non-blocking
  follow-ups: no restart policy on the web process or fixture server (unlike the DB container, which
  has one); `infra_storage`/`infra_shared`/`data_pipeline` are Blocked for every real org on this
  environment purely for lack of real `org_warehouse_map` rows (2 leftover test rows only) — a
  cheaper, credential-free path to broader AC2 coverage that wasn't pursued this round; the new
  `base_url` adapter param has no dedicated unit test, only the manual verification harness.

---

## Compute

### C1 — In-scope org resolution + R5 exclusion from figures and pools · Type: compute
- Traces to: R5; C2/C3; ADR-0027 (`accepted`).
- Acceptance criteria:
  1. **In-scope set = `sonic.organisation WHERE active=true` MINUS the two R5-excluded orgs,
     matched by DOMAIN (`trypropelai`, `propelbz`), never a hardcoded numeric org ID** — per
     ADR-0027, a hardcoded ID (the original `65`/`780`) does not carry over between environments
     and was confirmed to match zero rows on the dev host. The exact resulting in-scope count is
     NOT asserted here (ADR-0027: exact org-count verification is deferred to V4, against real
     production data) — verify the exclusion mechanism works correctly against whatever set of
     orgs actually exists in the connected environment.
  2. The two R5-excluded orgs never appear as a row in any `cost_fact`, `unattributed_llm`, or API
     response.
  3. The two R5-excluded orgs are excluded from BOTH numerator and denominator of every shared pool
     (storage-byte, row-count, word-count, HubSpot spend-share) — verified by a hand-computed pool
     ratio for one remaining org matching system output (R5's test), using whatever in-scope org
     set actually exists in the connected environment.
- Depends on: F4
- **Status: PASS (all 3 ACs), 2026-07-19 — retry 2/2.** First qa-engineer pass correctly BLOCKED on
  a live-reproduced bypass: `app/verification/org_warehouse_verification.py::in_scope_orgs()` still
  used the legacy numeric `{65,780}` filter (a no-op on this dev host), reachable from two live CLIs
  including F3's own tool, and would have made the future SC2 coverage check fail on *correct*
  behavior. Fixed (routed through the same domain-based filter) and re-verified live through both
  CLI entry points — 316+38 tests green with real credentials engaged. One small non-blocking
  follow-up flagged, tracked on V1 below: `sc2_coverage.py`'s own internal AC2 sub-check still scans
  by the legacy numeric constant rather than deriving from the resolved in-scope set — currently
  harmless (the tool's overall pass/fail is not fooled, per QA's own reproduction) but mislabels
  which sub-check actually caught a leak.

### C2 — LLM compute + unattributed bucket + re-chunk + data-quality note · Type: compute
- Traces to: R2, R11; `unattributed_llm`, RK6; DG-EXCL-LLM (resolved, ADR-0014).
- Acceptance criteria:
  1. LLM cost per org = SUM of Langfuse session costs joined `sessionId → chat_sessions.org_id`,
     in-scope orgs, **for the run's target period (a parameter, NOT hard-coded to the current
     month)** — C13/C14 depend on this being period-parametric.
  2. Sessions resolving to no org accumulate in a single `unattributed_llm` figure, never folded into
     an org, never dropped (R11). `pct_of_llm` stored NULL when total LLM = $0 (undefined ratio,
     ADR-0007 §3). The *rendering* of that NULL is W9's scope; this ticket only stores the value.
  3. **Excluded-org sessions handled per ADR-0014 (`accepted`): dropped from BOTH org totals AND the
     unattributed bucket.** QA proves this with a fixture containing a 65/780 session, confirming it
     hits neither an org total nor the unattributed bucket (do not accept "the comment says so").
  4. Langfuse absent/unreachable → each org's LLM cell Blocked with reason (isolation in C6); the
     *period-level* blocked unattributed row is C9's scope (needs `0009`).
  5. Any window still hitting the 1000-row cap after re-chunking → durable data-quality note on that
     period (persisted to `job_run.stats`), never silently truncated (RK6).
- Depends on: F1, F4, C1, DG-EXCL-LLM
- **Status: PASS (all 5 ACs), 2026-07-19.** Code already existed correctly from an earlier round;
  qa-engineer independently reproduced every criterion with its own fixtures (not the developer's
  numbers), including a real disposable-Postgres round-trip for the data-quality note. Two
  non-blocking follow-ups tracked, not re-opens: (1) `persist_llm_data_quality_note` called twice
  for the same `run_id` silently overwrites rather than appends — no current caller does this, but
  the module's own docstring invites a future one to; (2) traceability cosmetics (stale test-class
  names from an old ticket-numbering scheme, ADR-0014 not cited by name in the module docstring).

### C3 — Storage + shared-infra pool: wire producer, denominator + numerator honesty · Type: compute
- Traces to: R2, R5, R6; RK2/RK3, RK-ORCH-UNWIRED; ADR-0004, ADR-0011, ADR-0012.
- Acceptance criteria:
  1. Storage cost = `org_bytes / total_bytes(in-scope, measurable) × storage_bill`; shared-infra =
     same byte ratio × shared-infra bill.
  2. **Wire (ADR-0011):** `storage_shared_infra.py` replaces the `NotYetImplementedCategory`
     placeholders for `infra_storage`/`infra_shared` in `build_default_cells`/`run_orchestrator`
     (re-verify the placeholder is still present first). An orchestrated run with a manual total
     present yields **Computed** cells for measurable orgs — not a wholesale "not implemented" Block.
  3. Absent month's total → every affected org's cell Blocked "monthly total not supplied", not $0.
  4. An in-scope org with no active `org_warehouse_map` schema is Blocked (RK3) — measurability
     decided by the mapping's active state, NEVER by `get_storage_bytes`'s return (which degrades a
     nonexistent schema to a genuine 0).
  5. Denominator honesty (ADR-0004 "show-but-flag"): one unmeasurable in-scope org → Block its cell
     AND set `pool_degraded=true` on every sibling cell — verified against ADR-0004 **as `accepted`**.
  6. Numerator (ADR-0012, DG-ZERO-BILL RESOLVED): the `total == 0` branch stays Computed-$0.00 as
     shipped (bill==$0 → $0.00; bill>0 + total==0 → $0.00 for v1). Do NOT change it to Block.
- **Status: PASS (all 6 ACs), 2026-07-19.** `storage_shared_infra.py` (pre-existing, correct math)
  wired into `orchestrator.py`, replacing both placeholders. qa-engineer independently confirmed
  via AST parse + live execution that all 5 categories are wired with zero remaining
  `NotYetImplementedCategory` registrations, and that C3/C4's concurrent edits to the shared
  orchestrator file coexist cleanly (no clobbering). Non-blocking follow-ups tracked: RK-DUP-UPSERT
  cleanup stays C7's job (confirmed correct scoping per tasks.md, despite looser ADR-0011 wording);
  the byte-share resolution runs twice per run (once per cost_type) — a minor inefficiency, not a
  correctness issue, worth a follow-up given F2's bounded Sonic read timeout.
- Depends on: F1, F3, F4, F5, C1, DG-ZERO-BILL

### C4 — Data-pipeline compute (row-count share): wire producer + table-absent blocking · Type: compute
- Traces to: R2, R4, R6; RK2, RK5, RK-ORCH-UNWIRED; ADR-0004, ADR-0011, ADR-0012.
- Acceptance criteria:
  1. Cost = `org_rows / total_rows(in-scope, measurable) × pipeline_bill`, rows from
     `reporting_ingestion_runs`.
  2. **Wire (ADR-0011):** `data_pipeline.py` replaces the `data_pipeline` placeholder; a run with a
     pipeline total present yields Computed cells for the 5 orgs whose schema has the table.
  3. An org whose schema LACKS `reporting_ingestion_runs` (F4's table-absent signal) is Blocked —
     never counted as 0 rows (which corrupts the denominator) (RK5).
  4. Absent monthly pipeline total → all affected orgs Blocked, not $0.
  5. Denominator honesty per ADR-0004 "show-but-flag", QA-verified against `accepted`.
  6. Numerator per ADR-0012 (DG-ZERO-BILL RESOLVED): `total == 0` stays Computed-$0.00 as shipped.
- Depends on: F1, F3, F4, F5, C1, DG-ZERO-BILL
- **Status: PASS (all 6 ACs), 2026-07-19.** `data_pipeline.py` (pre-existing, correct math) wired
  into `orchestrator.py`'s `build_default_cells`, replacing the placeholder. qa-engineer
  independently reproduced every criterion with its own fixtures/numbers, and explicitly confirmed
  no `NotYetImplementedCategory` remains registered for any of the 5 categories (checked given the
  shared-file concurrent-edit risk with C3, which landed correctly, not clobbered). Non-blocking:
  the F8 standing environment has been repeatedly truncated by pre-existing test fixtures and needs
  re-seeding before V1/V3 rely on it (tracked on F8/V1, not a C4 issue).

### C5 — Vendor/SaaS per-slice compute (Fathom/Notion/HubSpot) · Type: compute
- Traces to: R4, R6; `vendor_slice`, RK-HUBSPOT-CASCADE; ADR-0009, ADR-0010, ADR-0012, ADR-0013.
- Acceptance criteria:
  1. Each org has three independent `vendor_saas` rows per period (Fathom/Notion/HubSpot); each
     independently Computed or Blocked.
  2. With exactly one of three vendor bills missing, the org's vendor figure = SUM of the two present
     slices AND a separate Blocked record names the missing vendor (R6's test).
  3. Fathom/Notion use word-count share; HubSpot uses spend-share of already-allocated cost
     (`compute_allocated_so_far_excl_vendor`, run AFTER the four non-vendor cells per the verified
     ordering constraint — enforced inside C6's orchestration, NOT by build-order). A missing API key
     Blocks only that slice. Fathom = one batched call (any failure blocks the whole Fathom slice);
     Notion = per-org (one org's failure isolates) (R4).
  4. HubSpot spend-share denominator excludes the two R5-excluded orgs (per ADR-0027: matched by
     domain — `trypropelai`/`propelbz` — never a hardcoded numeric ID, which does not carry over
     between environments) and follows ADR-0004/0009 "show-but-flag"; Fathom/Notion word-count
     pools ALSO carry `pool_degraded` (ADR-0009).
  5. Numerator per ADR-0012 (DG-ZERO-BILL RESOLVED): each slice's `total == 0` branch stays
     Computed-$0.00 as shipped; `test_ac3_measured_zero_is_computed_not_blocked` is unchanged.
  6. HubSpot legitimately Blocked/`pool_degraded`-heavy at launch (DG-HUBSPOT-CASCADE RESOLVED,
     ADR-0013): build this default; do NOT treat incomplete upstream allocation as $0. **Build note:**
     in isolation HubSpot will Block nearly everything (its non-vendor inputs aren't Computed yet);
     that is the expected ADR-0013 outcome, exercised properly only under C6.
  7. **(New, added 2026-07-19 — decomposition gap found by F4's QA pass, closing it before C5 is
     built, not after.)** `resolve_fathom_words`/`resolve_notion_words` in `app/compute/vendor_saas.py`
     MUST pass the run's resolved target period through to F4's adapters
     (`fathom_source.word_counts_by_meeting(meeting_ids, period=...)` /
     `notion_source.word_count_for_database(db_id, period=...)`), not call them with `period` left
     as the default `None`. F4's per-period cache (already built, adapter-level-proven — see F4 QA
     report) is inert without this: it silently falls back to always-live behavior, and C13 AC8
     ("cache genuinely HIT on a backfilled-month re-run") is unmeetable without this wiring
     regardless of anything C13 itself does. This is C5's responsibility, not C13's or C6's — C5 is
     the only ticket that calls these two functions.
- Depends on: F1, F4, F5, C1, DG-ZERO-BILL, DG-HUBSPOT-CASCADE
- **Status: PASS (all 7 ACs), 2026-07-19.** AC7 (period-threading) independently reproduced end-to-
  end with a genuine cache HIT/MISS proof against the real Fathom/Notion adapter+cache classes.
  AC4's domain-based fix scoping was specifically re-checked against the C1-bypass precedent —
  qa-engineer confirmed no production call path reaches the legacy hardcoded-ID filter without
  first passing through the domain-based fix (unlike C1's real bypass), so this scoping holds.
  Non-blocking: stale "ADR-0004 proposed" text remains in an unreached code branch and a
  `blocked_reason` string; a docstring cites a "C5 completion report" file that doesn't exist in
  this repo.

### C6 — Orchestrator: wire all 5 producers + per-cell isolation + computed-or-blocked invariant + period-parametricity · Type: compute
- Traces to: R2, R4; RK-ORCH-UNWIRED; ADR-0004, ADR-0011, ADR-0022.
- Acceptance criteria:
  1. For every (in-scope org × category × slice × period) the orchestrator produces EXACTLY ONE of a
     Computed fact or a Blocked record — never neither, never both, never a fabricated `$0.00`.
  2. **All five producers wired** — NO `NotYetImplementedCategory` placeholder remains registered.
     Verified by inspection + a run showing Computed cells for all five categories when inputs present.
  3. A failure in one org/category is caught → Blocked for THAT cell only; the run still completes and
     every other cell reports normally (R4). Two independent failures for one org render as two
     independent Blocked cells, never one collapsed "org has issues" state.
  4. A measured zero is stored `0.00 + computed`, distinct from Blocked (`NULL`).
  5. The non-vendor cells (llm/storage/shared-infra/data-pipeline) are produced BEFORE vendor cells so
     HubSpot's `compute_allocated_so_far_excl_vendor` denominator sees real upstream output (C5 AC3) —
     an orchestrator-internal sequencing invariant, verified by a run.
  6. `result.unattributed` (C2) and `result.data_quality_note` (RK6) are actually persisted in the
     real orchestrated run (wire `persist_llm_compute_result`), not dropped.
  7. **`run_orchestrator` accepts and honors an arbitrary target `period` (not hard-coded to the
     current month) and stamps every `CostFactRecord` with that period (ADR-0022 §1). Verified: a run
     targeted at a prior month writes that month's `cost_fact` rows, not the current month's — this is
     the period-correct-in-isolation half that C14 threads end-to-end and ADR-0023's sweep issues once
     per targeted month.**
- Depends on: C2, C3, C4, C5
- **Status: PASS (all 7 ACs), 2026-07-19.** AC1-5 re-verified as already satisfied by C2-C5's work.
  AC6 (unattributed/data-quality persistence) and AC7 (period-parametricity, now test-proven against
  a non-current-month period) were real gaps, closed. qa-engineer independently confirmed the
  developer's ADR-0011 double-write-avoidance deviation was correct. One important finding routed
  forward, not silently dropped: `run_id` has the identical decoupling bug `period` had — C14 AC2a
  now explicitly requires fixing it, so AC6's persistence doesn't ship permanently inert.

### C7 — Sole-writer idempotent upsert persistence + job_run recording · Type: compute
- Traces to: R3, R12; RK-DUP-UPSERT; ADR-0003, ADR-0011.
- Acceptance criteria:
  1. Every fact/blocked record written via the CENTRAL `app/persistence/cost_fact.py` upsert on the
     two partial indexes (switching on `vendor_slice IS NULL`); running the job twice for a period
     does not increase row count (R3), provable via `xmax = 0` inserted/updated counts.
  2. A re-run updates the period's figures/state in place (Blocked → Computed once a total arrives)
     with no duplicate rows. **This in-place idempotency makes C13's trailing-window sweep re-runs
     safe — each single-period run upserts over that month's existing rows.**
  3. **RK-DUP-UPSERT (ADR-0011 §2):** pool/compute modules RETURN records; direct
     `upsert_storage_shared_infra_facts`, `upsert_data_pipeline_cost_facts`, AND `upsert_llm_cost_facts`
     are removed. Verified: `INSERT INTO cost_fact` appears in exactly one module. (ADR-0011 names the
     first two by file; the `llm_cost.py` removal reads its "sole authoritative writer" general
     clause — any clarification is a FUTURE append-only ADR, never an edit to 0011.)
  4. Each run writes one `job_run` row transitioning `running → succeeded|failed`; `finish_job_run`
     MERGES (not clobbers) the C2 data-quality note in `job_run.stats`. (The compare-and-set guard on
     `finish_job_run` is C11; the period-identity assertion before the write is C14; a scheduled tick
     writes one such row PER month in the sweep per ADR-0023 — C13.)
- Depends on: F1, C6
- **Status: PASS (all 4 ACs), 2026-07-19.** Independently reproduced against a fresh disposable
  Postgres: xmax=0 idempotency confirmed live on both partial indexes (vendor and non-vendor),
  Blocked→Computed in-place flip confirmed (same row id reused, no duplicate), all 3 dead direct-
  write functions plus `persist_llm_compute_result` confirmed removed with zero remaining callers
  and `INSERT INTO cost_fact` confirmed to appear in exactly one module in executable code, and
  `finish_job_run`'s jsonb `||` merge confirmed live including a same-key-collision case (colliding
  key resolves to the terminal write, non-colliding keys survive — the actual bug this AC exists to
  fix). Full suite 335/335 passed against a clean migration. Non-blocking follow-ups: the developer's
  self-reported test count (297/297) didn't match actual (335/335) — harmless here since all passed,
  but flagged as a report-accuracy issue; the shallow (non-deep) jsonb merge is correct for today's
  two writers but would silently drop one side of a future third concurrent writer's colliding nested
  key — worth a comment/ADR pointer if that scenario becomes real. C11 (CAS) and C14 (run_id
  decoupling) correctly remain out of scope per their own `Depends on: C7` sequencing.

### C14 — Run-target-period single source of truth: producer built for the resolved period + pre-persistence identity assertion (ADR-0022) · Type: compute
- Traces to: R1, R2, R3, R6, R9, R12, R13, G2; RK-PERIOD-DECOUPLED; ADR-0022 (`accepted`), ADR-0003,
  ADR-0021, ADR-0023.
- Context (verify live): `enqueue_run(period=…)` → `run_job(conn, …, period=period, produce_records)`
  uses `period` ONLY for `start_job_run` (the `job_run.period` column, job_run.py line 83), then calls
  `produce_records()` with **zero args** (line 85). `run_orchestrator(period=…)` is invoked only inside
  a separately-built producer closure whose period is baked in at construction
  (`default_produce_records_factory`, scheduler.py lines 162–177). `cost_fact.period` is written from
  `rec.period` (cost_fact.py line 65). So `job_run.period` and the computed `cost_fact.period` come
  from two decoupled inputs; ADR-0021's "pass a period to `enqueue_run`" would relabel the job while
  the computation still runs the current month — `job_run.period=M, status=succeeded` over an
  untouched, stale-Blocked month M. **This ticket must land BEFORE OR WITH C13/W3** or those ship the
  camouflaged stale-period bug.
- Acceptance criteria:
  1. A run has exactly one resolved target period; that single value sets BOTH `job_run.period` AND
     the `period` every `CostFactRecord` in the run carries (ADR-0022 §1). The two are never supplied
     as independent values that happen to match.
  2. The producer is built FROM the resolved period inside the enqueue path, not handed in pre-bound:
     `enqueue_run` takes a period-parameterized factory (`Callable[[date], Callable[[], Sequence[
     CostFactRecord]]]`) and builds `produce_records = factory(resolved_period)` after resolving the
     period — OR `run_job` passes its `period` into `produce_records(period)`. Either form; the
     invariant is one period flows to both sides. `RecomputeScheduler`/`default_produce_records_factory`
     no longer bake a period into a scheduler-construction-time closure (ADR-0022 §2).
  2a. **(New, added 2026-07-19 — real gap found by C6's QA pass, same class of bug as AC2's period
     decoupling, closing it here rather than leaving it to ship silently inert.)** `run_id` has the
     IDENTICAL decoupling problem as `period`, and is not fixed by AC2 alone: `run_job`'s
     `produce_records` is currently typed as a zero-argument `Callable[[], Sequence[CostFactRecord]]`,
     but the real `run_id` is only generated *inside* `run_job` (by `start_job_run`), strictly after
     any caller-supplied `produce_records` closure has already been built — so no real call site can
     ever hand `run_orchestrator` a genuine `run_id`. Confirmed live: this is why C6's AC6
     (persisting `unattributed_llm`/data-quality note, which requires a real `run_id` FK) currently
     takes its `run_id is None` no-op branch on every real invocation through this seam
     (`tests/test_t15_persistence.py`'s own `run_job`-wired helper hardcodes `run_id=None`; the
     scheduler-level `default_produce_records_factory` has zero test coverage and is not wired into
     any production entrypoint yet per `worker/DEPLOYMENT.md`). **Fix this the same way as AC2**: the
     factory/producer signature threads `run_id` alongside `period` (e.g.
     `Callable[[date, int], Callable[[], Sequence[CostFactRecord]]]`), so `produce_records` is built
     (or invoked) only after `start_job_run` has generated the real id. Without this, C6's AC6 ships
     correct-in-isolation but permanently unreachable in production — do not close C14 by fixing only
     `period` and leaving this half undone.
  3. **Pre-persistence assertion (ADR-0022 §3):** `run_job` (or the upsert boundary) verifies every
     produced record's `period` equals the run's `job_run.period`; a mismatch RAISES before any
     `cost_fact` write (same class as `orchestrator._assert_full_coverage`). A future producer bug
     fails loudly, never as a silent stale-cell. **This assertion is also what GUARANTEES each
     `job_run` in ADR-0023's sweep is genuinely single-period (records cannot span months).**
  4. **End-to-end test (qa-engineer) — the specific chain no prior test covers:**
     `enqueue_run(period=M)` (and the scheduler's trailing-window invocation) writes `cost_fact` rows
     with `period=M` **AND** a `job_run` with `period=M`. Assert both the pre-fix decoupling (job says
     M, facts untouched) and the post-fix identity.
  5. No schema change (ADR-0022 §4): `cost_fact.period`/`job_run.period` already exist; this adds one
     consistency assertion, no column.
  6. **Coordination (plan self-weakness #2):** this seam (`worker/scheduler.py` +
     `app/persistence/job_run.py`) is also touched by C8 (ADR-0017/0018 dispatch), C11 (ADR-0019
     `finish_job_run` CAS), and C13 (ADR-0023 sweep loop + lock hoist). Land this FIRST so dispatch,
     CAS, and the sweep layer on the corrected seam; the four are sequenced
     (C14 → C8 → sweep/lock-hoist in C13 → C11), not built piecemeal against a moving seam.
- Depends on: C6, C7
- **Status: PASS (all 6 ACs), 2026-07-19.** The most structurally important remaining ticket, verified
  with extra care. Independently reproduced live: a single resolved period now reaches both
  `job_run.period` and every `cost_fact.period` (tested with a period far from the current month so a
  silent current-month fallback couldn't hide), the producer is genuinely built/invoked from the
  resolved period rather than baked in at construction, `run_id` is threaded the same way and
  confirmed non-`None` (traced through to a real `unattributed_llm` write with the correct FK — C6's
  AC6 persistence path fires end-to-end for the first time), and the pre-persistence period-mismatch
  assertion live-reproduced (raises before any write, run ends `failed` not `succeeded`). Full suite
  388/388 passed against a clean migration, 0 regressions anywhere. QA also definitively cleared a
  flagged `test_web_skeleton.py` concern as a transient snapshot of concurrent W2 work, not a C14
  regression (structurally impossible — C14 touches zero files under app/web/). Non-blocking
  follow-ups: no shipped test directly asserts the AC2a→AC6 `unattributed_llm` write with a positive
  SELECT (QA verified the behavior itself via a standalone script, but recommends adding the assertion
  to the existing test); ADR-0022 has no addendum documenting the `run_id` extension (AC2a) alongside
  its existing `period` discussion.

### C8 — Scheduler: 6h cadence + on-demand enqueue + single-flight + rate-limit hook + out-of-band in-process dispatch (ADR-0017/0018) · Type: compute
- Traces to: R1, R13; RK-DOS, RK-REFRESH-SYNC, RK-TOPOLOGY; ADR-0005 control 3, ADR-0006, ADR-0017,
  ADR-0018, ADR-0022, ADR-0023.
- Acceptance criteria:
  1. Cadence triggers a recompute every ~6h with no human initiating each run (R1's test), via the
     in-process timer valid under ADR-0006's always-on host. (The *set of periods* each scheduled tick
     recomputes — the sweep — is C13; this ticket owns cadence, dispatch, and the single-run
     single-flight primitive.)
  2. No Sonic-prod `cron` schema / `pg_cron` — verified by absence of any scheduling write to prod.
  3. Single-flight concurrency via a Postgres advisory lock (one run at a time); a mid-run trigger is
     COALESCED, not queued unboundedly — now a SECURITY control (RK-DOS, refresh unauthenticated).
     **Per-call `enqueue_run` retains its own acquire/release for single-run `POST /api/refresh`/CLI
     callers; the scheduled sweep hoists the lock to a sweep-level hold (ADR-0023 §2, built in C13) —
     C8 must expose the `run_job(period=X)` path so C13 can loop it under one hold without re-entering
     `enqueue_run`'s per-call lock.**
  4. A rate-limit hook/seam exists for W3 to attach a coarse limit on `POST /api/refresh`.
  5. **ADR-0017/0018 dispatch seam:** the on-demand run executes OUT-OF-BAND on the in-process
     background executor (a one-shot APScheduler job / executor submit calling the `enqueue_run`
     path), NOT inline in the caller's thread and NOT via a `queued` DB state. The dispatch call
     returns AFTER dispatch, not after completion; the advisory lock is held by the WORKER-SIDE run's
     connection, never a client-facing request connection. **The dispatch seam accepts an optional
     `period` and passes it through C14's period-parameterized path (ADR-0022) so the resolved period
     drives the computation, not just the job label; current month is the default.** Verified: the
     dispatched run executes off the request thread (asserted with a run whose duration exceeds any
     HTTP timeout budget without blocking the caller).
  6. **Singleton scheduler (ADR-0018 §3):** exactly one process owns the 6h timer; the web tier runs a
     single worker (`--workers 1` or equivalent). Multi-worker is a misconfiguration — a startup
     guard/log warns; single-worker is a deployment precondition verified by V3/V4. No `queued` state.
  7. The existing synchronous `enqueue_run`/`trigger_now` behavior remains correct for the
     SCHEDULER/worker caller; what changes is that the WEB caller (W3) must not invoke it inline.
- Depends on: C7, C14
- **Status: PASS (all 7 ACs), 2026-07-19.** Delivers the out-of-band dispatch primitive
  (`dispatch_refresh`), the lock-hoist seam (`try_acquire_recompute_lock`/`release_recompute_lock`
  made public) for a future C13 sweep, and a rate-limiter seam (`worker/rate_limit.py`) — not a
  running scheduler process. Independently reproduced: AC3's hoisted-lock loop (3 periods under one
  hold, second connection blocked throughout, correct distinct-period rows), AC4's rate limiter under
  a genuine 10-thread/200-call concurrent stress test (admitted exactly 50, proving the internal lock
  actually prevents a race), AC5's out-of-band dispatch (returned in 0.0002s while a 3s producer ran
  on a different thread id). AC6 scope question resolved definitively: C8 was never meant to wire an
  actually-running co-located scheduler into `app/web/__main__.py` — the AC's own text assigns
  single-worker verification to V3/V4, and `worker/DEPLOYMENT.md`/`worker/scheduler.py`'s pre-existing
  docstrings already scoped this to W3 (which needs a live scheduler instance to call
  `dispatch_refresh` on in the first place). Confirmed live: nothing in production instantiates
  `RecomputeScheduler` today — a real, correctly-tracked gap, not a hidden one. 416/416 full suite,
  stress-tested the concurrency-sensitive tests 23 repeated runs with zero flakes. Non-blocking
  follow-ups: the `shutdown()`-without-`start()` tolerance change (needed for the new dispatch-only
  tests) has no standalone named regression test, only incidental teardown coverage; AC7's
  "unchanged" claim rests on behavior tests, not a diff (no git history in this repo); `max_workers=8`
  for the dispatch executor is an undocumented judgment call to revisit once W3 wires a real caller.

### C9 — Unattributed-LLM Blockable write path (Langfuse outage → persisted `blocked` row) · Type: compute
- Traces to: R2, R11; ADR-0007 §3, ADR-0008 §3.
- Acceptance criteria:
  1. On a Langfuse-unreachable period, the orchestrator/persistence upserts a `state='blocked'`
     `unattributed_llm` row with a `blocked_reason`, same run — NOT a skipped write (the stale `0004`
     behavior) and NOT a computed `$0`.
  2. The blocked row is idempotent under the period key (re-run flips blocked→computed on recovery).
  3. `pct_of_llm` stored NULL when total LLM = $0 — a computed `$0` unattributed (100% attribution) is
     distinct from a blocked unattributed (outage), both distinct from an absent row (never run). The
     user-facing rendering of the NULL percentage is W9 (per DG-R11-PCT resolved, ADR-0007 §3).
- Depends on: F7, C6, C7
- **Status: PASS (all 3 ACs), 2026-07-19.** Root cause was `llm_cost.py::compute_llm_cost_facts`'s two
  blocked branches returning `unattributed=None` (silently dropping the write, the exact stale `0004`
  behavior); orchestrator's persistence call (C6) was already correct. Fixed by giving `UnattributedLLM`
  `state`/`blocked_reason` fields and returning a real blocked record instead of `None`. Independently
  reproduced live: same-run blocked write with reason, idempotent blocked→computed flip in place (same
  row id, count stays 1) confirmed in BOTH directions, and all three states (blocked/computed-$0/absent)
  confirmed genuinely distinguishable via `state` + F7's DB-level CHECK constraints, not just by
  `pct_of_llm` coincidentally matching. 348/348 full suite passed. One self-report inaccuracy caught by
  QA: the developer's completion report flagged a `_clean()` FK-ordering gap in
  `test_t15_persistence.py` as a known pre-existing issue, but QA found it had already been fixed
  (likely by C14's concurrent edit to the same file) before the report was finalized — no live gap.

### C10 — Zombie-`running` reaper: stale run → ADR-0016 `failed` (ADR-0018 §4); single-month `MAX_RUN_AGE` (ADR-0023 §4) · Type: compute
- Traces to: R12; RK-ZOMBIE-RUN, RK-SWEEP-GRANULARITY; ADR-0018 §4, ADR-0016, ADR-0019, ADR-0021,
  ADR-0023.
- Context (verify live): `enqueue_run` marks `failed` only inside its `except` (plan lines 150–155). A
  hard process death mid-run runs no handler, leaving `status='running'` forever; the session advisory
  lock auto-releases so the next run proceeds, but the dead row lingers.
- Acceptance criteria:
  1. A run with `status='running'` and `started_at` older than a bounded `MAX_RUN_AGE` is reconciled
     to `status='failed'` with an explicit "presumed-crashed" reason. **`MAX_RUN_AGE` is sized for a
     SINGLE-MONTH run (ADR-0023 §4, correcting the prior tasks.md's `(1+N)×` "multi-month run"
     sizing): because each `job_run` in ADR-0023's sweep is single-period, the reaper keys off each
     row's own `started_at → now` age, bounded by ONE month's worst case (RK7 ~2.5–3.5h Notion crawl +
     margin, mitigated by F4's per-period cache). CONFIGURABLE, tuned from V3's observed per-run
     `job_run` durations. Do NOT conflate this per-row age with the whole-sweep lock-hold duration
     (§2/C13), which is a distinct clock and auto-releases on `conn.close()`, not something the reaper
     measures.**
  2. Reconciliation runs at the next run's startup sweep AND/OR as a job-status read-time staleness
     rule; either way a `running` row past `MAX_RUN_AGE` is never reported "in progress."
  3. The reaper's write is a compare-and-set: `... WHERE id=%s AND status='running' AND started_at <
     now() - MAX_RUN_AGE` (ADR-0019 §3), so overlapping sweeps cannot double-write and a run that
     finished cleanly a moment earlier is never reaped.
  4. No schema change — reads/writes existing `job_run.status`/`started_at`; the reconciled value is
     the existing `failed` state (ADR-0016), rendered by W10.
  5. QA-verified: a `running` row older than `MAX_RUN_AGE` is reaped; a legitimately-in-progress
     single-period run younger than `MAX_RUN_AGE` is NOT falsely failed. (Under ADR-0023 each sweep
     run is single-period, so there is no longer a multi-month run to falsely reap — the earlier
     "multi-month backfill run must not be reaped" concern dissolves.)
- Depends on: C7, C8
- **Status: PASS (all 5 ACs), 2026-07-19.** Independently reproduced both real trigger points (not
  just the reaper function in isolation): `enqueue_run`'s startup-sweep reap and `fetch_job_status_
  response`'s read-time reap both live-confirmed to flip a genuinely stale row before returning.
  CAS race (clean finish beats reaper) and no-double-write both live-confirmed. The two independent
  reap SQL statements (app/persistence/job_run.py, required duplicate in app/web/costs_api.py per the
  real app/web-never-imports-persistence boundary) were diffed programmatically and confirmed
  byte-identical today. Real gap found and tracked, not fixed: no committed regression test exercises
  either actual trigger point (enqueue_run or fetch_job_status_response) — existing tests only call
  reap_stale_running_runs directly or use a fake cursor that never reaches a real stale row; the live
  behavior is correct today but has no CI safety net against a future refactor silently dropping
  either call site. Also recommend a cheap test asserting the two duplicated SQL strings stay
  byte-identical, so drift is CI-caught rather than comment-enforced. MAX_RUN_AGE=5h default confirmed
  reasoned-but-untuned as expected, revisit once V3 exists.

### C11 — `finish_job_run` compare-and-set: reaped run's late completion is a no-op (ADR-0019) · Type: compute
- Traces to: R12; RK-REAPER-RACE; ADR-0019, ADR-0018 §4, ADR-0016.
- Context (verify live): `finish_job_run` (plan lines 55–63) issues an UNCONDITIONAL `UPDATE ... WHERE
  id=%s`. A legitimately-long-but-alive run reaped to `failed` by C10 would, on completion, flip its
  own row back to `succeeded` — the flapping/stale-status pathology ADR-0016/0018 exist to eliminate.
- Acceptance criteria:
  1. The terminal `UPDATE` becomes a compare-and-set: `... WHERE id=%s AND status='running'`
     (ADR-0019 §1). A run whose row was already moved off `running` (by C10) updates ZERO rows.
  2. `finish_job_run` acts on the affected-row count; a zero-row terminal update is surfaced as a
     distinct, non-`succeeded` outcome and logged, never a silent success (ADR-0019 §2).
  3. First terminal writer wins, reaper included; the reaped "presumed-crashed" reason stands as
     terminal truth (ADR-0019 §4). A later real success does NOT override a reap in v1.
  4. No schema change (guards are `WHERE` predicates + affected-row-count reads on existing columns).
  5. QA-verified: a run reaped mid-flight (C10) then completing renders a SINGLE STABLE terminal status
     — no flap between `failed` and `succeeded`.
- Depends on: C7, C10
- **Status: PASS (all 5 ACs), 2026-07-19 — retry 2/2.** Core CAS (`finish_job_run` guarded `WHERE
  id=%s AND status='running'`, affected-row-count acted on, first-terminal-writer-wins) previously
  QA-verified. First QA pass correctly flagged a gap: `EnqueueOutcome`'s own top-level status stayed
  `"completed"` on a lost race, only `RunResult` (nested inside) reflected it — contradicting
  ADR-0019 §2's literal text naming both. Fixed: `EnqueueOutcome.status` now includes `"lost_race"`.
  Independently reproduced twice — a from-scratch live repro (seed→reap→late-completion via the real
  `enqueue_run`) and a non-source-modifying regression proof (simulated pre-fix behavior, confirmed
  the new test fails with the exact predicted `AssertionError`). 581/583 full suite, 78/78
  scheduler+persistence, 0 flakes across repeated runs on a disposable Postgres; also 100% stable
  against the real standing DB once a stuck session cleared mid-session. C13's concurrent edit to the
  same file confirmed structurally intact, no corruption. Non-blocking follow-ups: a stale comment in
  `run_sweep` claiming `EnqueueOutcome`'s `"completed"` contract was "deliberately left unchanged"
  (now inaccurate); a magic-string asymmetry in `run_sweep`'s per-period check (compares against a
  literal `"succeeded"` instead of importing the same constant `enqueue_run` uses — low risk, correct
  today since `RunResult.status` only ever takes those two values); the shared standing DB is
  contended by concurrent agent sessions independent of this fix (infra note, not a C11 defect).

### C12 — Scheduler hardening: mid-run app-DB loss returns a defined outcome; sweep-level lock release is swallow-and-log (RK-DBLOST) · Type: compute
- Traces to: R13; RK-DBLOST (plan Addendum — defect, no ADR); ADR-0023 §2 (sweep-level lock hold);
  `enqueue_run` AC4 invariant.
- Context (verify live): `enqueue_run` runs `run_job` on ONE `conn`, releasing in a `finally`. If the
  app DB dies mid-run, `conn.rollback()` raises AND the `finally`'s unlock raises — and a raise inside
  `finally` REPLACES the `except` block's `EnqueueOutcome(status="failed")` return, so `enqueue_run`
  propagates an unhandled exception, breaking its AC4 invariant.
- Acceptance criteria:
  1. Lock-release failures in the `finally` are swallowed-and-logged — they NEVER mask or replace the
     run outcome. **This applies to BOTH the per-call `enqueue_run` lock release AND the new
     sweep-level lock-hold `finally` introduced by ADR-0023/C13 — the sweep's single release failure
     must be swallowed the same way (plan Addendum handoff #7).**
  2. A mid-run loss of the app-datastore connection returns `EnqueueOutcome(status="failed")` (or an
     equivalent defined outcome), NEVER an unhandled raise — restoring AC4. A mid-SWEEP loss aborts the
     sweep with a defined outcome, does not leave the advisory lock held (auto-released on
     `conn.close()`), and the incomplete month's row is left for C10's reaper.
  3. The single-flight advisory lock is confirmed not leaked (auto-released on `conn.close()`); the
     visible stuck-`running` symptom is deferred to C10's reaper by design.
  4. QA-verified: a test kills the app-DB connection mid-run (and mid-sweep) and asserts a defined
     `EnqueueOutcome` with no leaked lock.
- Depends on: C8
- **Status: PASS (all buildable ACs), 2026-07-19 — retry 2/2.** First QA pass correctly BLOCKED on a
  real bug in this ticket's own new test (a call-order assumption broken by C10's concurrently-landed
  reap call) and a genuine spec-sequencing gap (AC2/AC4's mid-sweep clause is unbuildable/untestable
  since C13, the sweep loop, doesn't exist yet and doesn't even depend on C12). Fixed: the test's fake
  connection rewritten as an explicit 3-phase state machine (acquire→reap→release) proven to target
  the actual release-swallow mechanism, not an adjacent call site; mid-sweep clause made visible via
  an explicit `@unittest.skip("blocked on C13")` test (the only unconditional skip in this codebase —
  no prior exact precedent, but consistent in spirit with this project's existing ADR-deferral
  culture) plus new ADR-0028. Mid-run behavior independently re-verified live (real
  `pg_terminate_backend` kill, 7+3 repeated stability runs, 0 variance). Non-blocking follow-ups:
  ADR-0028 miscites ADR-0026 as a same-category self-ratified precedent when 0026 is actually
  sponsor-ratified (a real product tradeoff) — citation should be corrected; C13's own AC list should
  cross-reference the obligation to un-skip `test_c12_ac2_ac4_mid_sweep_loss_blocked_on_c13` rather
  than relying solely on ADR-0028 and the skip string (a developer building C13 from tasks.md alone
  could miss it) — **added below**.

### C13 — Trailing-window recompute as a sweep of N single-period runs under one held lock (ADR-0021/0022/0023) · Type: compute
- Traces to: R1, R2, R3, R6, R9, G2; RK-STALE-PRIOR-PERIOD, RK-SWEEP-GRANULARITY; ADR-0021 (`accepted`),
  ADR-0022 (`accepted`), ADR-0023 (`accepted`), ADR-0003, ADR-0020.
- Context (verify live): `_run_scheduled()` and `trigger_now()` both call `enqueue_run(...)` with NO
  `period` → `current_period()`. No surface targets a closed month, so a `manual_bill_total` entered
  for a closed month M is NEVER reflected: M's cells stay `state='blocked'` with a now-false reason
  permanently, failing R2/R6/G2 invisibly. **This ticket RIDES ON C14's seam** — without it, the
  sweep loop relabels the job without recomputing the month. `enqueue_run` acquires/releases the
  advisory lock INSIDE each call (lines 134/157), so a naive loop of N `enqueue_run` calls re-acquires
  the lock per month and lets an unauthenticated `POST /api/refresh` interleave mid-sweep (RK-DOS /
  non-atomic) — ADR-0023 hoists the lock to a sweep-level hold.
- Acceptance criteria:
  1. **Sweep granularity (ADR-0023 §1):** a scheduled tick is one logical SWEEP of N single-period
     runs — the trailing `RECOMPUTE_BACKFILL_MONTHS` closed months (default **2**, ADR-0021 §2 —
     CONFIGURABLE, tuned from V3 soak + Langfuse retention) PLUS the current month — each run being a
     distinct `job_run` row through C14's single-source-of-truth seam (`job_run.period` == that run's
     records' `period`). There is NO multi-period `job_run`. The sweep is ordered **oldest→newest,
     ending on the current month** (ADR-0023 §1/§3 — load-bearing for R12's "newest = last run", asserted
     by a test).
  2. **Sweep-level single lock hold (ADR-0023 §2):** the sweep acquires `RECOMPUTE_ADVISORY_LOCK_KEY`
     ONCE, runs all N per-period runs sequentially under that single hold (calling C8's exposed
     `run_job(period=X)` path directly, NOT re-entering per-call `enqueue_run`), and releases ONCE at
     the end. A mid-sweep `POST /api/refresh` returns `skipped_concurrent` — the sweep is atomic
     against interleaving refresh (RK-DOS/RK7 cost bound preserved). The sweep-level lock `finally`
     swallow-and-logs release failures (C12 AC1).
  3. **Primary behavior test (qa-engineer):** a `manual_bill_total` entered via F5 for LAST month (a
     closed period) flips that month's affected `cost_fact` cells Blocked→Computed on the NEXT
     scheduled tick, with NO human issuing any "target period" command, AND that month's own
     `job_run.period` matches its flipped `cost_fact.period` (ADR-0022 — assert the facts flipped, not
     merely a succeeded job). Assert both the pre-fix stale-Blocked and the post-fix flip.
  4. Idempotency under the sweep (R3): re-running a closed month whose bill is STILL absent re-writes
     the same Blocked rows; re-running a Computed month re-writes identical rows — no duplication
     (relies on C7's upsert; provable via `xmax=0`).
  5. A shared period-window helper (`RECOMPUTE_BACKFILL_MONTHS` + `validate_period_within_window(
     period)`) is exposed for W3 to reuse, so the sweep loop and `POST /api/refresh` share a SINGLE
     window definition (never two drifting bounds).
  6. **`MAX_RUN_AGE` (C10) is confirmed sized for a SINGLE month (ADR-0023 §4), NOT `(1+N)×`** — each
     sweep run is single-period, so no legitimately-long multi-month run exists to falsely reap. The
     whole-sweep lock-hold duration (up to ~N × per-month) is a distinct clock and must complete within
     the 6h cadence (V3).
  7. **Latent dependency:** recomputing month M's LLM needs Langfuse still serving month-M metrics
     (I2). If retention < window, a re-run may honestly flip a previously-Computed LLM cell to Blocked
     — a PER-CELL Blocked under R4 (acceptable under ADR-0007), NOT a whole-run failure; a reason to
     keep the window modest; confirmed during V3.
  8. F4's per-period vendor cache is HIT on a backfilled-month re-run (not re-crawled) — asserted here,
     since without it the sweep pays the multi-hour Notion crawl per backfilled month.
  9. **Obligation carried from C12 (ADR-0028):** `tests/test_scheduler.py::PureTests::
     test_c12_ac2_ac4_mid_sweep_loss_blocked_on_c13` is currently an explicit `@unittest.skip("blocked
     on C13")` covering C12 AC2/AC4's mid-sweep connection-loss clause, which could not be built/tested
     before this ticket's sweep loop existed. C13 must either un-skip that test (replacing its body
     with a real mid-sweep connection-kill test) or add its own equivalent covering the same clause —
     it must not ship still untested.
- Depends on: C8, C10, C14
- **Status: PASS (all 9 ACs), 2026-07-19.** The most complex remaining ticket, verified with special
  scrutiny on the lost-race bug this coordinator caught mid-development and relayed to the developer:
  QA independently reproduced the fixed scenario (reaped a period's job_run mid-sweep via C10's real
  reaper, confirmed `SweepOutcome.status` correctly becomes `completed_with_period_failures` rather
  than silently `completed`) and confirmed the fix's regression test genuinely exercises this, not
  cosmetically. All 9 ACs independently reproduced against a disposable Postgres, including AC3's
  primary behavior test built fresh (not reusing the developer's harness) and AC9's live mid-sweep
  `pg_terminate_backend` kill (partial completion, killed period left for C10's reaper, lock not
  leaked). C8 AC7 confirmed genuinely preserved (`enqueue_run`/`trigger_now`/`dispatch_refresh`
  byte-consistent with their already-PASS behavior; `run_sweep` is the sole new caller, wired only
  from `_run_scheduled`). 581/583 full suite, 0 flakes across 3 full runs + 8 targeted repeats. The
  status taxonomy (`succeeded|lost_race|failed` per period, 4 sweep-level outcomes) was independently
  judged exhaustive and well-defined, not under-specified. Confirmed the developer's self-flagged
  "C11 EnqueueOutcome inconsistency" no longer exists — C11's fix had already landed and is consistent
  with its own docstring; the developer's report was a stale mid-development snapshot, corrected here.
  Non-blocking follow-ups: AC9's live-kill coverage only exercises death during the middle of 3
  periods, not the first or last (same code path, low risk, untested edge); a harmless one-test
  self-report miscount (582 vs actual 583).

---

### C15 — Data-pipeline activity-proxy fallback for a real schema missing `reporting_ingestion_runs` (ADR-0036) · Type: compute
- Traces to: R2, R4, R5, R6; ADR-0036 (`accepted`, later corrected — see Status), ADR-0004
  (denominator honesty), ADR-0001 (Sonic read-only), ADR-0024/0034 (Sonic host); RK5. Extends C4
  (data-pipeline compute) and F4 (`SonicDB` adapter).
- **Origin: ad-hoc fast-path work, NOT architect-decomposed. RETROACTIVE record**, written after the
  fact because qa-engineer flagged the missing tasks.md entry as a real process gap during
  verification (verification had to check the developer's own claims against no documented spec).
  The durable decision is properly captured as ADR-0036 (on disk, including its later correction);
  this is that work's decomposition into the tasks.md format, not a forward plan.
- Context: the 5 in-scope orgs whose `org_warehouse_map.warehouse_schema` is a real, populated schema
  but whose schema lacks a `reporting_ingestion_runs` table (56 Hook Music, 60 Firesale, 63 Weglow, 64
  Strut Health, 599 Swipe Health — bucket (b) of W16) correctly raise `IngestionTableAbsent` (C4 AC3 /
  F4 AC2) and are fully excluded from the `data_pipeline` row-count-share denominator — never
  fabricated as 0 rows (RK5/R16). Correct against fabrication, but these are clearly active orgs
  (e.g. `hookmusiccom.event_attributes` shows 2M+ rows), so full exclusion under-allocates their true
  data-pipeline cost.
- Acceptance criteria:
  1. `SonicDB.get_activity_proxy_rows(schema_name)` (`sonic_source_adapters.py`) returns
     `SUM(n_tup_ins + n_tup_upd + n_tup_del)` across every table in the schema from
     `pg_stat_user_tables`, via a single parameterized `WHERE schemaname = %s`; degrades to 0 on a
     missing/empty schema, never raises. No PG extension required (`pg_stat_statements` confirmed NOT
     installed on the Sonic instance and not relied on).
  2. `resolve_org_row_counts` (`app/compute/data_pipeline.py`) invokes the fallback only when
     `warehouse_schema` is non-NULL AND `get_ingested_rows` raised `IngestionTableAbsent`. Orgs with no
     `org_warehouse_map` row, or a verified NULL `warehouse_schema` (e.g. 54/57/58), never invoke it.
  3. A positive activity sum substitutes into the same `_share_rows`/`_row_share_and_amount` formula as
     a genuine `reporting_ingestion_runs` count; a zero sum leaves the org fully excluded (never a
     fabricated nonzero).
  4. A `data_pipeline` row computed via the fallback persists `proxy_metric='activity_proxy_row_equivalent'`
     (vs the ordinary `'row_count'`), auditable from the persisted `cost_fact` row.
  5. Backward compatible by construction: `get_activity_proxy_rows` defaults to `None` throughout the
     call chain; omitting it reproduces prior behavior for every org. `internal_org_cost.py` (org
     65/780) never forwards it — confirmed unaffected, out of scope by design.
  6. The read path reuses the existing `SonicDB`/`worker.db.sonic` read-only connection (ADR-0001/0024/0034)
     — no new connection opened.
  7. Automated unit coverage in `tests/test_data_pipeline.py::TestADR0036ActivityProxyFallback`:
     fallback-never-invoked on NULL schema, substitution on positive activity with correct
     `proxy_metric`, zero-activity-stays-excluded (exact reason string matched against source), and
     `proxy_metric` discrimination vs the normal path. qa-engineer independently confirmed these are
     load-bearing via mutation testing (flipped `activity_sum > 0` to `>= 0`, and hardcoded
     `proxy_metric`; both mutations caused the expected tests to fail).
  8. **Production wiring is explicitly disabled.** `compute_data_pipeline_for_period` passes
     `get_activity_proxy_rows=None` unconditionally (not the earlier `getattr(sonic_db,
     "get_activity_proxy_rows", None)`) — the fallback logic in ACs 1–7 exists, is tested, and is
     safety-cleared, but is never invoked in the live system today. See Status and ADR-0036's
     Correction section for why.
- Depends on: C4, F4, F2; ADR-0036. See C16 for the follow-up needed to safely re-enable this.
- **Status: PASS on ACs 1–7 (feature built, tested, safety-audited), but the fallback is DISABLED at
  the production wiring point (AC8) as of 2026-07-23 — this is the intended final state of this
  ticket, not a regression.**
  Timeline: `db-safety-auditor` independently confirmed the new Sonic read path (AC1/6) is genuinely
  read-only (live-reproduced `ReadOnlySqlTransaction` rejection on a write attempt, database-level
  `default_transaction_read_only=on`, zero non-SELECT grants on the connection's role — this pass also
  completed ADR-0034's long-outstanding "Check 5/6" live verification, though ADR-0034's own status
  line is a separate, not-yet-actioned item). `qa-engineer` then independently re-derived all five
  orgs' production numbers from `pg_stat_user_tables` and matched exactly against a $10,000
  `bill_state` (org 56 $7,494.54 / share 0.749454, org 63 $2,277.90, org 64 $227.49, org 599 $0.02,
  org 60 $0.05 — shares summed to 1.000000 for that isolated pool). **A follow-on architect review then
  found a material correctness bug**, not caught by that QA pass: `get_activity_proxy_rows` sums
  `pg_stat_user_tables`' *cumulative-since-last-reset* counters with no period argument, while the
  normal path (`get_ingested_rows`) is scoped per-month — mixing non-comparable units in one
  denominator, and feeding every historical backfilled month the same present-day cumulative number.
  Org 56's ~75% share (off a ~2.25M-lifetime counter) is consistent with exactly this distortion; the
  1.0-sum QA check didn't catch it because it only validated the 5-fallback-org pool in isolation, not
  the mixed real-production denominator. A developer then investigated a genuine period-scoped fix:
  period-scoped timestamp columns DO exist on every contributing table in all 5 schemas, but a
  period-scoped `count(*)` against org 56's dominant table (`hookmusiccom.mixpanel_events`, ~9M rows)
  ran >60s against Sonic's own 30s `statement_timeout` budget (planner chooses a full parallel seq
  scan; an existing BRIN index on the timestamp column is not used). Rather than ship a query that
  would fail/timeout in production, or leave the cumulative-counter version live, the fallback was
  disabled at the sole production wiring point. `qa-engineer` independently confirmed this live:
  triggered a real `/api/refresh` against production Sonic, confirmed via `/api/gaps` and
  `/api/costs/56` that all 5 orgs are back in the honest pre-ADR-0036 `missing_expected_table` blocked
  state for period 2026-07, and grepped the full live `/api/gaps` payload for
  `activity_proxy_row_equivalent` — zero matches anywhere in the running system, confirming the
  fallback path is genuinely dead end-to-end, not merely coincidentally unused for these 5 orgs.
  **Open follow-up, now a real ticket (not just prose) per qa-engineer's own recommendation: see C16.**

### C16 — Period-scoped activity signal for the C15/ADR-0036 fallback (safely re-enable for orgs missing `reporting_ingestion_runs`) · Type: compute
- Traces to: R2, R4, R6; ADR-0036 (Correction section). Depends on: C15.
- Context: C15's activity-proxy fallback is built, tested, and safety-cleared, but disabled in
  production because its only available signal (`pg_stat_user_tables`) is cumulative-lifetime, not
  period-scoped, and the one candidate period-scoped alternative found so far — counting rows directly
  from each schema's tables filtered by a timestamp column — times out against org 56's dominant table
  (`hookmusiccom.mixpanel_events`, ~9M rows: >60s actual vs 30s `statement_timeout` budget, full
  parallel seq scan chosen over the existing unused BRIN index). Until this is resolved, orgs 56, 60,
  63, 64, 599 remain fully excluded from `data_pipeline` cost share — an honest but permanent
  under-measurement if this ticket never gets picked up.
- Acceptance criteria (not yet refined into a full plan — this is a placeholder scope, not a commitment
  to a specific approach):
  1. Either (a) a precomputed/materialized per-period rollup becomes available on Sonic's side for the
     affected tables (not buildable unilaterally by trypropel — needs Sonic engineering), or (b) a
     properly-indexed/async-friendly period-scoped query is found that fits within the production
     statement-timeout budget, or (c) an explicit, documented decision is made to accept the
     cumulative-counter approach with its known distortion, with sponsor sign-off on that tradeoff.
  2. Whichever path is chosen is captured in a new ADR (do not silently re-edit ADR-0036's already-closed
     Correction section).
  3. If re-enabled, tests are updated to prove same-period comparability, not just "a number was
     substituted" (C15 AC7's tests already do this for the disabled-plumbing case; a re-enable needs
     new tests proving cross-period consistency).
- Status: NOT STARTED.

---

## Web (greenfield)

### W1 — Web app skeleton: FastAPI, NO auth gate, internal-bind, route introspection · Type: web
- Traces to: R18; ADR-0005 controls 1 & 4.
- Acceptance criteria:
  1. A FastAPI app serves both the JSON API and server-rendered pages from the same handlers.
  2. NO login screen, NO session/role check, NO "authorized vs not authorized" response class — only
     "data" vs "no data yet" (R14/R15 deferred; ADR-0005).
  3. Binds to an internal-only interface (config-enforced), never public (control 1) — a deployment
     precondition.
  4. The route table is introspectable (used by V2).
  5. No auth tables (`login_session`/`finops_role_grant`) read or written anywhere (control 4).
- Depends on: (none)
- **Status: PASS (all 5 ACs), 2026-07-19.** Independently reproduced against a live-running server:
  one handler serves both JSON and HTML per route, zero auth/session/credential surface anywhere
  in `app/web/` (uniform across all routes, no partial gating), bind-host guard live-tested to
  refuse `0.0.0.0`/`::`/`*` and defaults to `127.0.0.1`, route table introspectable via
  `/openapi.json`, `login_session`/`finops_role_grant` referenced only in unapplied migrations
  (F1 AC5), never in `app/web/`. 217 passed / 80 skipped, no collateral breakage. Non-blocking
  follow-up: `resolve_bind_host()` only refuses the all-interfaces sentinels, not an arbitrary
  misconfigured public IP — documented limitation, not a defect.

### W2 — Read API: costs, org-detail, gaps, allocation-rules, job-status (+ ADR-0020 range contract + ADR-0023 newest-run) · Type: web
- Traces to: R7, R8, R9, R10, R12, R18; ADR-0007 delta contract, ADR-0004/0009/0010, ADR-0015,
  ADR-0016, ADR-0020, ADR-0023.
- Acceptance criteria:
  1. `GET /api/costs`, `GET /api/costs/{org_id}`, `GET /api/gaps`, `GET /api/allocation-rules`,
     `GET /api/job-status` each return the same data their view renders (R18 parity).
  2. The `/api/costs` delta NEVER treats Blocked/Not-yet-run as `0`; such an operand yields the
     explicit non-numeric `delta_state` (ADR-0007 §1) — verified with a range where one period is
     Blocked. `computed`/`blocked`/`not_yet_run` never share a JSON state value (ADR-0007 §2).
  3. `/api/costs` and `/api/costs/{org_id}` never return orgs 65/780 (R5); a direct lookup of an
     excluded org id returns the same response class as a never-valid org id (design OQ-R5-2), so a
     script cannot infer "exists but excluded."
  4. `pool_degraded` carried through every response (ADR-0004/0009). The vendor/SaaS composite
     response exposes `blocked_slices` and `degraded_slices` as SEPARATE array fields (ADR-0010),
     never a single combined status string, and the two may name different vendors in the same cell.
  5. **NO bill-total/measured-pool-total field is added** for the ADR-0012 Computed-$0 exception
     (DG-ZEROBILL-AUDIT RESOLVED against exposure, ADR-0015). Do not invent this field.
  6. **ADR-0020 date-range contract:** `from_period`/`to_period` are inclusive whole calendar months
     (`YYYY-MM` / month-start, aligned to `cost_fact.period`) — no day-level slicing in v1. A supplied
     day is deterministically snapped to its enclosing month (`2026-07-15` → `2026-07`).
  7. **ADR-0020 validation, never a silent empty result:** `from_period > to_period`, an unparseable
     value, or a range wholly outside retained history returns an explicit `400` — NEVER a `200` with
     an empty/`$0` body. A VALID range with no rows yet returns each cell as `not_yet_run` (ADR-0007),
     distinct from both an error and a real `$0`. The PoP delta is month-over-month (ADR-0020 §4).
  8. **`GET /api/job-status` selects the NEWEST `job_run` (ADR-0023 §3):** `ORDER BY started_at DESC
     LIMIT 1`, rendered per ADR-0016 (`succeeded`/`failed`/`running`, reaped-`running`→`failed` per
     ADR-0018 §4). Because a scheduled tick now writes N `job_run` rows (one per sweep month, C13) and
     the sweep ends on the current month, "last run" is the current-month run.
     - Test (qa-engineer): a FAILED old-backfill `job_run` does NOT change the R12 headline when the
       newer current-month run succeeded (seed two rows; assert the endpoint reports the newest).
     - Test: a mid-sweep `POST /api/refresh` returns `skipped_concurrent` (sweep atomicity — coordinate
       fixture with C13 AC2; may be exercised at the W3/V4 layer if the scheduler is live).
  9. **`job_run.period` is a trustworthy label only once C14 lands (ADR-0022):** job-status must not
     imply month M was recomputed on a succeeded `job_run` alone if C14 is not yet in place.
- Depends on: W1, C7, F6, DG-ZEROBILL-AUDIT
- **Status: PASS (all 9 ACs), 2026-07-19 — retry 2/2.** First QA pass independently confirmed AC1-AC8
  clean with concrete live evidence (including hand-verifying an actual ADR-0027 excluded org, id=4
  `trypropelai`, returns the identical response class as a fictional org id) but correctly BLOCKED on
  AC9: `JOB_RUN_PERIOD_TRUSTWORTHY` was hardcoded `False` in `app/web/main.py` even though C14 had
  since independently passed QA, silently under-reporting trustworthy data. Fixed (flag flipped to
  `True`, stale comment corrected, pinning test re-asserted) and re-verified live at both the function
  and HTTP layer with fresh isolated fixtures, plus a spot-check re-confirming AC2/AC3/AC8 untouched.
  389/389 full suite. Non-blocking follow-ups: no automated check ties `JOB_RUN_PERIOD_TRUSTWORTHY` to
  C14's live tasks.md status (a future C14 reopen could leave this silently stale in the wrong
  direction — worth a lightweight follow-up ticket, not a v1 blocker); `costs_api.py`'s
  `fetch_job_status_response` docstring still says its `c14_status_pass=False` default "matches this
  ticket's build-time reality," which is now stale text (the default itself is correctly fail-closed
  defensive design, just the comment needs a one-line fix); AC1's "R18 parity" is satisfied via one
  shared data-function per view since W5-W10 don't exist yet — flagged that those tickets should be
  required to actually call these functions rather than re-deriving SQL; the R7 mockup's "Total"
  column was deliberately omitted pending a real cross-category caveat-honesty design (recommended
  this be raised to architect/product-owner explicitly before W5, not left implicit).
  **Post-W10-QA addendum, 2026-07-20:** `fetch_job_status_response`'s `succeeded`/`failed` messages
  were found citing `started_at` under a "completed at"/"failed at" label instead of `finished_at` —
  a real, live-reproduced mislabeling (confirmed harm: a reaped run showed a timestamp hours stale
  under a "failed at" label). Both branches fixed and independently re-verified (including through
  the reaper path specifically, the scenario with the largest discrepancy); `running`'s message
  confirmed correctly unchanged (no `finished_at` exists yet for a genuinely running row). Grepped
  every `started_at`/`finished_at.isoformat()` call site in `app/` — confirmed this function is the
  only place messages are constructed from timestamps; the UI layer renders the message verbatim.
  Bug class fully closed, no third round needed. Non-blocking: a new reaper-path regression test
  assumes the default `MAX_RUN_AGE` (5h) rather than monkeypatching it near-zero like its sibling
  test does — would silently fail (not skip) if `MAX_RUN_AGE` is ever configured ≥6h in whatever
  environment runs the suite.

### W3 — On-demand refresh endpoint + "Run now" control (unauthenticated, rate-limited, out-of-band, window-bounded period) · Type: web
- Traces to: R13; RK-DOS, RK-REFRESH-SYNC, RK-TOPOLOGY, RK-STALE-PRIOR-PERIOD, RK-PERIOD-DECOUPLED;
  ADR-0005 control 3, ADR-0017, ADR-0018, ADR-0021, ADR-0022, ADR-0023.
- Acceptance criteria:
  1. `POST /api/refresh` callable by ANYONE who can reach the app (no role restriction — R13
     amendment); dispatches via C8's out-of-band in-process seam; the run starts/completes outside the
     6h cadence, updating figures in place (R3). A refresh targets a SINGLE period (a one-run sweep,
     ADR-0023 §1).
  2. **ADR-0017/0018 return contract:** `POST /api/refresh` returns HTTP `202` IMMEDIATELY with
     exactly one enqueue outcome — `accepted` (with `run_id`/period), `skipped_concurrent`, or
     `rate_limited` — and NEVER awaits run completion / holds the HTTP connection open. Verified with a
     run whose duration exceeds any HTTP-client/proxy timeout: the endpoint still returns promptly. Do
     NOT wire the handler to the blocking `enqueue_run`/`trigger_now`. A refresh arriving while a
     scheduled SWEEP holds the lock returns `skipped_concurrent` (ADR-0023 §2 atomicity).
  3. **ADR-0021 optional bounded `period` + ADR-0022 real threading:** `POST /api/refresh` accepts an
     OPTIONAL `period` (`YYYY-MM`), defaulting to the current month. A supplied `period` is validated
     against C13's SHARED `validate_period_within_window`; a `period` OLDER than the window returns an
     explicit `400`, NEVER a silent no-op. A `period` inside the window dispatches and returns `202`,
     **and the `run_id`/period in the `accepted` outcome reflects the period actually computed, not a
     mislabeled current-month run (ADR-0022).** Tests: (a) inside window → `202` + facts for that
     month; (b) older than window → `400`; (c) no `period` → current month, `202`.
  4. A coarse rate limit + C8's single-flight guard: rapid-fire/parallel triggers are coalesced/
     refused, not run in parallel against prod and the vendor APIs (RK-DOS).
  5. The "Run now" control is fire-and-forget: it reflects state via job-status polling, NOT a
     synchronous success banner (ADR-0017). If a "recompute a specific month" affordance is offered,
     it is bounded to the ADR-0021 window (the UI must not offer a month the API will `400`) and does
     not claim a month was recomputed on the strength of a succeeded `job_run` alone (ADR-0022).
- Depends on: W1, C8, C13
- **Status: PASS (all 5 ACs), 2026-07-19.** The last build ticket. Required instantiating a real
  `RecomputeScheduler` in production (`app/web/refresh.py`) since C8/C13's QA had confirmed nothing
  did yet — legitimate W3 scope per its own AC1 text, not creep. All 5 ACs independently reproduced
  live against the real route/scheduler/rate-limiter, including AC3's period-threading proved via
  direct SQL (inside-window writes facts for the exact targeted month; older-than-window writes zero
  rows) and AC2's `skipped_concurrent` proved with a causally-guaranteed external lock hold (9ms
  resolution). Two design questions given definitive rulings, not left open: (1) the `skipped_
  concurrent` detection is a bounded 1.0s peek on `dispatch_refresh`'s Future rather than a guarantee
  — ruled ACCEPTABLE, since the peek window is well-matched to the actual physics (a lock-conflict
  resolves in ~9ms; a genuinely-proceeding run is exactly the case that should say `accepted` and
  defer to job-status polling per AC5); (2) `run_id` in an `accepted` response is usually null — ruled
  NOT A GAP, since C8's own already-PASS `DispatchOutcome` has no `run_id` field at all and AC3's
  literal sub-tests never assert on it. Both rulings correctly avoid reopening C8's already-PASS
  contract. Confirmed C8's `dispatch_refresh`/rate-limiter genuinely unmodified (byte-consistent with
  their PASS descriptions). Three existing-test-file edits (allow-listing the one new legitimate write
  route, rescoping W8's write-affordance scan to `<main>`) confirmed genuine and correctly scoped, not
  weakened. Non-blocking follow-ups: the peek-timeout branch silently `pass`es with no log line,
  making the optimistic-accept path unobservable in production; `worker/rate_limit.py`'s docstring
  still says "W3 does not exist yet" (stale, itself evidence the file wasn't touched); a harmless
  self-report count inaccuracy (claimed 22+8=30, actual 21+6=27).
- **Live production regression found and fixed, 2026-07-20 — coordinator caught this directly by
  using the running dashboard, not via a subagent.** `_production_produce_records_factory()` never
  passed `conn=` (the app-owned DB connection) into `default_produce_records_factory`, so every
  `infra_storage`/`infra_shared`/`data_pipeline`/`vendor_saas` producer crashed with
  `AttributeError: 'NoneType' object has no attribute 'cursor'` on every real web-triggered refresh —
  exactly the "never ran one full real end-to-end refresh" gap the ticket's own original completion
  report had flagged as untested. Fixed: a distinct app-owned connection now opened per dispatched
  run with the same lifecycle discipline as the existing `sonic_db` handling, confirmed genuinely
  separate from `RecomputeScheduler`'s own internal `conn_factory`. Independently re-verified: the
  regression test was proven to catch the exact crash (reverted, confirmed failure, restored,
  confirmed pass), and a live end-to-end `POST /api/refresh` against the real running app now shows
  zero crash-shaped blocked reasons anywhere, with `vendor_saas` genuinely computing. QA additionally
  traced and corrected two inaccuracies in the fix's own self-report: the `commit()` this fix added is
  not speculative future-proofing — `unattributed_llm` persistence fires on every real run today
  (even with Langfuse absent) and was silently rolling back before this fix, a second,
  previously-unflagged manifestation of the same `conn=None` defect now also closed; and the
  remaining `infra_storage`/`infra_shared`/`data_pipeline` 0-computed state on this environment is
  real but driven by a missing `manual_bill_total` entry (checked before the `org_warehouse_map`
  gate), not the mechanism the fix report cited. No other `conn=`-omission site of this bug class
  found anywhere in the codebase. 616/616 full suite.
- **Second live production hotfix, 2026-07-20 — real Langfuse credentials added to `.env` for the
  first time this session, surfacing two further bugs in the on-demand refresh path.**
  `_production_produce_records_factory()` previously hardcoded `langfuse=None` and never passed
  `session_org_resolver` (both known, deliberately-scoped-out limitations from W3's original
  build, before real credentials existed) — fixed: constructs a real `LangfuseSource`, wrapped in
  `except MissingCredentialError` so an empty credential blocks gracefully rather than crashing;
  passes `session_org_resolver=sonic_db.get_session_org_map` (previously omitted entirely, which
  would have silently dumped every LLM session into "unattributed" instead of joining to a real
  org even with credentials wired). Second bug, found live: the real Langfuse v1 Metrics API
  returns some rows with `sum_totalCost: null`, crashing `float(r["sum_totalCost"])` in both
  `app/compute/llm_cost.py` and `sonic_source_adapters.py` — fixed in both with
  `float(r["sum_totalCost"] or 0.0)`. Independently QA-verified: both fixes structurally sound and
  correctly scoped (the `MissingCredentialError` catch wraps only the `LangfuseSource(...)` call,
  not the preceding Sonic/Fathom/Notion construction, preserving C8's existing raise-on-missing-
  credential contract); 72/72 targeted tests + 616/616 full suite, zero regressions; live
  reproduction with QA's own independently-triggered run showed all 13 real orgs computing real,
  varying LLM dollar amounts (13/13 `state='computed'`, summing ~$1,776, `unattributed_llm` ~10.8%
  of total) with zero crashes; the exact null-cost row that would have crashed pre-fix was directly
  found and confirmed in the live API response (a real session, `sum_totalCost: None`); both
  credential-fallback variants (empty vs. non-empty-but-wrong) proven live to block gracefully with
  a real reason, never crash — though QA found the fix's own self-report conflated these as one
  mechanism when they're actually two (empty → new `MissingCredentialError` catch; wrong-but-
  present → a separate, pre-existing broad `except Exception` one layer up, untouched by this fix).
  **Non-blocking follow-up, closed 2026-07-20**: regression-test coverage gap addressed —
  6 new tests across `tests/test_llm_cost.py`, `test_sonic_source_adapters.py`, and new
  `tests/test_refresh_langfuse_credential_fallback.py`, independently QA-verified via genuine
  revert-and-confirm (production code reverted, new test fails with the exact predicted error,
  restored, passes — reproduced independently by QA for 3 of the 6, not just re-reading the
  developer's account; production files confirmed byte-identical to their pre-revert state via
  md5sum). This was also the first real dispatch under the new `backend-developer`/
  `frontend-developer` role split (see `.claude/agents/`) — QA confirmed it stayed cleanly scoped
  to test/compute-layer files, zero rendering files touched, a good early signal the split is
  working. One follow-up not yet closed: the invalid-but-present-credential test is mock-only
  (this repo's established convention); QA recommends extending the existing
  `requires_live_production_wiring`-style opt-in pattern (`tests/test_refresh_production_wiring_e2e.py`)
  to add a skip-by-default live confirmatory test too, since this specific bug was originally found
  via a real Langfuse 401, not a hypothetical. Also noted: a Langfuse session literally named
  `probe-session-1` with a null cost exists in the real production project — looks like leftover
  synthetic/debug data, a data-hygiene note for whoever owns that Langfuse project, unrelated to
  this fix. **Escalated environmental finding**: QA directly observed live contamination of the
  shared standing DB/checkout *during its own verification session* (a concurrent process editing
  `app/web/costs_api.py` mid-session, collected-test count shifting, a live FK-violation from a
  concurrent writer) — worse than previously documented, since it's now interfering with
  verification itself, not just occasionally polluting data between runs. No single ticket's
  "full suite green" self-report on this environment is reliable without a confirmed quiet window,
  which nothing currently enforces.

### W4 — Dashboard shell (no login) + in-scope nav + R17 route absence · Type: web
- Traces to: R17; Non-Approach; design OQ-CROSS-4.
- Acceptance criteria:
  1. The shell lands DIRECTLY on the dashboard (no login screen); nav covers exactly the in-scope
     views (totals, org detail, gaps, allocation-rules, unattributed) plus the job-status element.
     (Information-architecture detail per design.md OQ-CROSS-4's recommendation — a persistent header
     with job status + top-level nav; no ADR constrains IA, so build the recommendation.)
  2. NO route, nav entry, or placeholder — under any alias ("audit view", "corrections log", etc.) —
     for reconciliation-to-actual-bills or attribution-correction (R17; enforced by V2).
  3. No mobile/responsive/localization/offline behavior implied beyond desktop internal use.
- Depends on: W1
- **Status: PASS (all 3 ACs), 2026-07-19.** Independently reproduced against a live-started server
  (curl, zero credentials): nav has exactly the 5 in-scope views + job-status element, no
  reconciliation/correction route/nav/placeholder under any alias, no mobile/responsive/offline
  markers in the rendered HTML. Non-blocking follow-up: `test_root_lands_on_dashboard_with_zero_
  credentials_no_login_screen` asserts against the no-Accept-header (JSON) response rather than the
  actual HTML page, so it's a coincidental pass, not a structural guarantee — AC1 substantively holds
  (live-confirmed no `<form>`/password field in the real HTML), but the test should be tightened to
  target the HTML response explicitly.

### W5 — Totals view UI (org×category matrix + PoP delta) · Type: web
- Traces to: R7; ADR-0007, ADR-0004/0009, ADR-0010, ADR-0020; design OQ-R7-1.
- Acceptance criteria:
  1. A range spanning two periods renders a 13-row org×category matrix; each cell Computed (`$`) or
     Blocked (explicit reason) — never blank, never a stand-in `$0.00`. The range picker is
     month-granular; default is the last few complete months plus current month-to-date (ADR-0020 §5;
     current partial month labeled month-to-date).
  2. A PoP delta is shown; when either side is Blocked/Not-yet-run the delta renders as the ADR-0007
     non-numeric state — a test with one Blocked period confirms it is NOT computed against implicit `0`.
  3. The composite vendor/SaaS cell shows the partial sum AND a per-fact qualifier naming EVERY
     distinct condition and the specific vendor(s) (ADR-0010), e.g. `$340 · HubSpot blocked · Fathom
     degraded` — never a generic "+N blocked" count, never only the worst-case condition.
  4. A `pool_degraded` single-slice cell (storage/shared-infra/data-pipeline) carries an inline marker
     + the ADR-0004/0009 caveat ("pool incomplete — may overstate"), NOT rendered identically to a
     clean Computed cell. (design OQ-R7-1: no ADR states this Decision-level for single-slice cells,
     but ADR-0004's Consequences require the flag be carried and labeled and the project's core
     honesty doctrine (G2/R2) forbids a "looks trustworthy, may not be" figure in the primary view —
     build the caveat; do not leave it R9-only. This is an ordinary interpretive call grounded in an
     accepted ADR + spec goal, not an open gate.)
- Depends on: W2, W4
- **Status: PASS (all 4 ACs), 2026-07-19.** Org row count independently confirmed never hardcoded to
  13, derived live via the same mechanism as C1/F3's ADR-0027 domain-based resolution. AC2-4
  independently reproduced with QA's own isolated fixture (a distinct vendor pair than the developer's
  own, to rule out hardcoding). QA judged both self-flagged interpretive calls (single-snapshot-plus-
  delta layout; naming `not_yet_run_slices` in the vendor qualifier) as the *correct*, best-supported
  readings — not merely defensible — citing design.md's own single-grid R7 mockup and AC3's literal
  "EVERY distinct condition" wording. **Definitively resolved the W5-vs-W8 JSON-envelope contradiction
  flagged during W8's QA**: confirmed live there is no single existing convention (W5/W6/W7 wrap in a
  shell envelope, W8/W9 return bare/`/api/*`-identical) — recorded in new ADR-0029, which leaves the
  five already-built views as-is (no rework) and pins future view work (W10+) to the bare shape.
  Non-blocking: a citation error in the developer's own report (attributed "0-3 in-scope orgs" to
  ADR-0027's 144-org dev-host figure; actually reflects F8's sparse `org_warehouse_map` seed state —
  the underlying live-derivation behavior itself is correct); W2's own prior QA note asking that the
  R7 mockup's "Total" column be escalated to architect/product-owner before W5 was never explicitly
  addressed (no Total column was built, which satisfies every literal AC, but the escalation itself
  was silently dropped — flagging so it isn't lost).

### W6 — Org detail view UI (summary + 5-category trend) · Type: web
- Traces to: R8; ADR-0007, ADR-0004/0009, ADR-0010, ADR-0020; design OQ-R7-1.
- Acceptance criteria:
  1. Selecting one of the 13 in-scope orgs shows a current-period summary and a trend across all five
     categories over month-granular periods (ADR-0020); each point Computed, Blocked, or Not-yet-run.
  2. A Blocked point mid-trend renders as an explicit gap/marker, NEVER connected by an interpolated
     line through the missing value (R2/G2/ADR-0007 §2, non-negotiable).
  3. A Not-yet-run period reads differently from a Blocked one (never sharing Blocked's glyph; absent
     from the row) (ADR-0007 §2).
  4. A `pool_degraded` point is visually distinct from a plain Computed point (same doctrine as W5
     AC4); a vendor/SaaS trend point with both a Blocked slice and a degraded slice communicates both
     distinctly (ADR-0010), never collapsing two conditions into one glyph.
  5. Orgs 65/780 are not selectable and never appear (R5).
- Depends on: W2, W4
- **Status: PASS (all 5 ACs), 2026-07-19.** AC2 (the crux AC) given special scrutiny: QA
  programmatically parsed the actual SVG `polyline points=` attributes rather than eyeballing —
  confirmed a blocked mid-trend period's x-coordinate is structurally absent from every polyline,
  rendered instead as a distinct X-glyph marker, never bridged by an interpolated line. AC3-5
  independently reproduced with QA's own isolated fixture range. No cross-ticket route collisions
  (AST-checked `main.py` for duplicate defs: none). Non-blocking follow-ups: no test covers a 3+ point
  unbroken Computed run (only 2-point segments tested) — worth adding before treating AC2's coverage
  as fully exhaustive; trend chart has no dollar-magnitude scaling, confirmed consistent with
  design.md's own uniform-dot R8 mockup, not a defect. **Escalated finding, not just a per-ticket
  note:** QA directly reproduced the shared standing DB's concurrency hazard at much greater severity
  than previously documented — two overlapping full-suite runs caused between 3 and 47 failures
  scattered across 7+ unrelated test files (confirmed via live `pg_stat_activity`/`ps aux`, a
  concurrent session's `TRUNCATE ... CASCADE` firing mid-run). This makes any "full suite passed"
  self-report on this environment unreliable unless a quiet window is confirmed, which nothing
  currently does mechanically. Recommend this be treated as a standing infra risk needing a real fix
  (e.g. serialized suite execution or schema-per-run isolation), not accepted as background noise.

### W7 — Cost-gaps view UI + R16 honesty copy + pool_degraded surfacing · Type: web
- Traces to: R9, R16; ADR-0004/0009, ADR-0013, ADR-0021, ADR-0022, ADR-0023; design OQ-R9-1, OQ-R16-1.
- Acceptance criteria:
  1. Every currently Blocked (org, category, period) is listed, grouped by stated reason; seeding
     known blocked states shows all, none silently missing (R9's test).
  2. Explicit copy states a heavily-populated blocked list at launch is expected/honest, not an error
     (R16's test = literal presence of this copy). This copy is only truthful once C3/C4/C6's wiring
     lands (else the blocks are RK-ORCH-UNWIRED, not real data gaps) — V1 gates that.
  3. `pool_degraded` cells surface here (all five pools, ADR-0009) with the ADR-0004 caveat, in a
     section distinct from genuinely Blocked entries. A composite cell Blocked on one vendor and
     degraded on another names both distinctly (ADR-0010).
  4. HubSpot's blocked reason names the upstream-coupling cause (ADR-0013) legibly — not a generic
     "spend-share input missing" indistinguishable from a real data gap.
  5. A source-error Blocked cause (R4 "API error") reads distinctly from an awaiting-data Blocked cause
     so R16's "expected, not an error" copy is not misapplied to a genuine error (design OQ-R16-1).
  6. Zero blocked/degraded entries reads as a positive "nothing currently blocked" state, not blank.
  7. **A cell whose bill has since arrived does NOT linger here after C13/C14's trailing-window sweep
     (ADR-0021/0022/0023): once a closed month's Blocked cell flips to Computed, it drops out of this
     view. A gaps-view test after a trailing-window sweep confirms a since-resolved cause is gone,
     not stale.**
- Depends on: W2, W4
- **Status: PASS (all 7 ACs), 2026-07-19.** All 7 ACs independently reproduced, including catching a
  genuinely empty live `cost_fact` table mid-verification for direct end-to-end proof of AC6 (not just
  the pure-Python proxy). The developer's own fix for the V2 `manual_bill_total` regression was
  independently confirmed real (zero references anywhere in `app/web/`, the repo-wide recursive guard
  test passes). AC5's classification was independently confirmed to correctly resolve design.md's
  previously-open OQ-R16-1 (API-error vs. "not an error" framing). A material follow-up found during
  QA (not one of the 7 ACs, but a real regression against W2's already-PASS R18 parity guarantee) has
  since been fixed and independently re-verified: `/api/gaps` was calling `costs_api.fetch_gaps_
  response` directly instead of routing through `gaps_render.build_gaps_payload` like `/gaps`'s own
  JSON path, so the two returned different shapes for the same data. Fixed by routing `/api/gaps`
  through the same function; QA independently reproduced the regression (reverted the fix, confirmed
  the new tests fail with the exact same diff length reported, restored, confirmed pass) and confirmed
  the fix's "data-level parity, not whole-envelope" framing is consistent with ADR-0029 (which
  legitimately keeps `/gaps` shell-enveloped while `/api/gaps` stays bare, by original W2 design).
  Non-blocking follow-up: `fetch_gaps_response`'s docstring still describes itself as directly backing
  `GET /api/gaps`, now stale since `/api/gaps` calls it only as an intermediate input.

### W8 — Allocation-rules view UI (read-only) · Type: web
- Traces to: R10; RK4, `allocation_rule`, ADR-0015.
- Acceptance criteria:
  1. Each of the five categories shows a stated method in plain language (R10's test), distinguishing
     LLM (direct) from the four pooled/manual categories.
  2. Fathom/Notion method text explicitly states it is a provisional, unbenchmarked proxy (RK4).
  3. Read-only: no control to edit a method.
  4. **No bill-total/pool-total audit field is added** for the ADR-0012 exception (DG-ZEROBILL-AUDIT
     RESOLVED against exposure, ADR-0015).
- Depends on: W2, W4, DG-ZEROBILL-AUDIT
- **Status: PASS (all 4 ACs), 2026-07-19.** Independently reproduced: LLM correctly `direct` vs the
  other 4 `pooled`, Fathom/Notion provisional-proxy disclosure present and HubSpot correctly not
  conflated with it, exactly one GET-only route with zero write affordances, JSON body byte-identical
  to `/api/allocation-rules` with no bill/pool-total field (the allow-list assertion is the real
  guarantee; the HTML inherits it structurally, so the regex/`$`-scan checks are correctly
  defense-in-depth, not the load-bearing check). Confirmed the W6-vs-W8/W9 JSON-envelope inconsistency
  (W6/W7 wrap in a shell envelope, W8/W9 don't) is a genuine but non-blocking cross-ticket
  inconsistency — tasks.md doesn't mandate an envelope shape, W8's byte-identical form satisfies R18
  parity at least as strictly as the wrapped form — flagged for architect/product-owner reconciliation,
  not a defect. **Notable finding surfaced during this QA pass:** full-suite flakiness (double-digit
  failure counts varying run-to-run) reproduces on a **plain serial run with no concurrent agents**,
  not only under concurrent load as previously assumed — baseline test-fixture fragility (shared
  future-dated periods across files, non-transactional live-DB state), a standing test-infra risk
  worth its own investigation, independent of any ticket. Non-blocking cosmetic: "HubSpot" renders as
  "Hubspot" in one label prefix (`.capitalize()`), the AC-bearing method_name/description text is
  correct; `test_ac3_no_write_route_exists...` only asserts no POST/PUT/PATCH/DELETE, doesn't
  positively assert GET-only (route table itself confirms GET-only) — worth tightening.

### W9 — Unattributed LLM spend: endpoint + view (Blockable) · Type: web
- Traces to: R11, R18; ADR-0007 §3, ADR-0008; DG-R11-PCT (resolved, ADR-0007 §3).
- Acceptance criteria:
  1. `GET /api/unattributed` returns raw `$` and `%` with NO severity field; the UI renders a plain
     value with no color-coded severity/SLA threshold (R11's test).
  2. A real `$0 / 0%` (100% attribution) renders as a normal computed zero — the one place a literal
     `$0.00` is correct — distinct from a Blocked unattributed (outage) and a Not-yet-run period.
  3. On a Langfuse outage the endpoint/view surface the `state='blocked'` row from C9 (ADR-0007 §3).
  4. **Per DG-R11-PCT (RESOLVED by ADR-0007 §3):** when total LLM spend for a period is `$0` (undefined
     ratio), render an explicit `"n/a"` / `pct_of_llm: null`, NEVER a fabricated `"0%"`. Build to
     ADR-0007 §3; treat `llm_cost.py`'s stale "unratified interim" comment as wrong and correct it.
- Depends on: W1, W4, F7, C9, DG-R11-PCT
- **Status: PASS (all 4 ACs), 2026-07-19.** Independently reproduced: zero severity/SLA field or CSS
  hook anywhere (structural check, not just string-absence), real-$0 vs Blocked vs Not-yet-run
  confirmed as three genuinely distinct JSON shapes (state + key-presence disambiguates unambiguously
  from the JSON alone, no separate display-enum field needed), Langfuse-outage blocked row surfaced
  verbatim with its reason, $0-denominator period renders `pct_of_llm: null`/"n/a" never a fabricated
  "0%". The "stale unratified-interim comment" was confirmed already fixed by C9's prior work — no
  such text exists anywhere in `app/`. Non-blocking follow-ups: `render_unattributed_body_html`
  interpolates `blocked_reason`/period into HTML without escaping, inheriting an older convention this
  codebase has since moved past (W5/W7 both already use an `_esc`/`html.escape` helper) — low severity
  today (trusted-network v1, reason strings come from this app's own config, not external input) but
  worth a follow-up to bring W6/W9 in line; the shared standing dev DB's concurrent-agent contention
  (F8's documented fragility) visibly disrupted full-suite verification runs during this QA pass —
  recommend flagging to devops/architect as a process fix (schema-per-run or serialized suites), not a
  W9-specific issue.

### W10 — Job status element (single overall run status, incl. reaped stale-`running`, newest-run) · Type: web
- Traces to: R12; `job_run`; design OQ-R12-1; ADR-0016 (no-tradeoff, self-ratified), ADR-0018 §4,
  ADR-0019, ADR-0022, ADR-0023.
- Acceptance criteria:
  1. A persistent element shows the overall job's status and last-completion timestamp; NO
     per-connector/per-vendor breakdown anywhere (R12's test). It reflects the NEWEST `job_run` (W2
     AC8, ADR-0023 §3) — the current-month run of the latest sweep — not a per-month breakdown; R12
     stays a SINGLE status.
  2. States rendered: idle/"last run completed <ts>", running, failed, and "never" on a fresh
     deployment — no blank field (design OQ-R12-1: no ADR gives "never" copy, so build the obvious
     "no run yet" state; not a product decision).
  3. The `failed`-state copy is exactly what ADR-0016 rules: explicit "last run failed at <ts>" (never
     blank, never a stale "succeeded"), pointing to the gaps view. JSON `/api/job-status` and the UI
     render the same `failed` state (R18 parity). An OLD backfill month's whole-run failure does not
     hijack this headline when the newer current-month run succeeded (ADR-0023 §3; W2 AC8 test).
  4. **A `running` row past `MAX_RUN_AGE` (C10's reaper) renders as `failed`, not a perpetual spinner
     (ADR-0018 §4)** — verified with a stale-`running` fixture. The terminal value is STABLE — a
     reaped-then-completing run does not flap between `failed` and `succeeded` (ADR-0019 / C11).
  5. **`job_run.period` is a trustworthy label for what that run computed only once C14 lands
     (ADR-0022):** the job-status element (and any "recomputed month M" affordance) must not imply a
     month was recomputed on a succeeded `job_run` alone if C14 is not yet in place.
- Depends on: W2, W4, C10
- **Status: PASS (all 5 ACs), 2026-07-19 — retry 2/2.** First QA pass confirmed all rendering logic
  correct but BLOCKED on a live-reproduced AC1 violation: `/unattributed` and `/orgs/{org_id}` dropped
  the job-status element (whole HTML shell) on their validation-error path, silently falling back to
  bare JSON even when HTML was requested. Fixed (both routes now pass `html=` on their error branch,
  matching `/totals`'s reference pattern) and independently re-verified: the full shell (nav +
  job-status + page content) genuinely renders on the error path for both routes, the JSON path stays
  unaffected, and `/totals`'s own already-correct behavior was live-reconfirmed unchanged (no
  automated test existed for this specific negative case — a real but low-risk gap). 583/583 full
  suite when captured before shared-DB contention appeared; isolated file run 23/24 stable. A related,
  separately-scoped finding from this same QA pass (W2's `fetch_job_status_response` succeeded-message
  citing `started_at` instead of `finished_at`) was routed back and fixed under W2, independently
  verified. Non-blocking follow-ups: the reused error-copy CSS class (`totals-range-error`) is now
  shared across 3 routes with a name that no longer matches its scope — cosmetic rename recommended;
  no permanent regression test locks in `/totals`'s error-path HTML being unchanged (currently only
  manually verified twice).

### W11 — Org Detail report depth: KPI strip + monthly category breakdown + current-period ranked bars · Type: web
- Traces to: R8 (extends W6's already-PASS presentation with additional depth). **Not decomposed from
  a new ADR or a design.md revision — added directly from a sponsor design-review conversation,
  2026-07-21.** Flagged explicitly so this isn't mistaken for an architect-originated decomposition;
  the interaction/visual reference is two design-concept artifacts built during that conversation (a
  Totals/Gaps/Trend concept and an Org-Detail-report-depth concept), standing in for a formal
  design.md revision, which has not been written.
- Acceptance criteria:
  1. Four KPI tiles render for the org's `to_period` (current period): total computed spend (sum of
     Computed categories only; carries an explicit partial-total marker/note whenever ≥1 category is
     Blocked — never silently summed as if all 5 were present); month-over-month delta, either a
     numeric percentage (only when both the current and prior period have zero Blocked categories) or
     an explicit non-numeric "not comparable" state — never a naive percentage computed across a
     partial-vs-complete pair (this comparability check is NEW logic; confirmed this session that
     `costs_api.py`'s existing per-category delta machinery does not do this at the org-total level
     today); data completeness (Computed categories / 5); largest category's % share of the computed
     total. A fifth tile ("6-month spend band") is explicitly OUT of scope here — see W12.
  2. A stacked chart renders total spend by category across whatever period range W2's existing
     `fetch_org_costs_response` / `resolve_default_range` returns — no new range-resolution logic. A
     Blocked category-period renders as a visually distinct placeholder (e.g. a hatched/patterned
     segment), never a fabricated $0 and never silently omitted without a marker. A Not-yet-run
     category-period is absent, consistent with W6 AC3 / ADR-0007 §2's existing distinction — never
     sharing Blocked's glyph.
  3. A current-period category breakdown lists all 5 categories ranked by Computed spend; Blocked
     categories are listed, not omitted (R9's "none silently missing" doctrine, applied at the org
     level for the first time).
  4. The Vendor/SaaS row expands to its Fathom/Notion/HubSpot sub-breakdown, each carrying its own
     Computed/Blocked/`pool_degraded` state (ADR-0010) — reusing the existing composite-cell fields
     (`slices`, `blocked_slices`, `degraded_slices`) as-is, never re-derived.
  5. No narrative "Findings" section (ranked analysis/evidence/fix prose) ships as part of this ticket
     — explicitly out of scope; this ticket is data-driven rendering only.
  6. Org display name is OUT of scope for this ticket — confirmed this session that no org-name/label
     column exists anywhere in the app-owned DB (it lives only in Sonic's own read-only `organisation`
     table, never persisted locally). Continue rendering "Org {id}" exactly as W6 does today; do not
     invent, hardcode, or backfill a name. A separate backend ticket is needed before a name can appear
     here — not yet filed; flag back if this blocks you rather than reaching into Sonic's connection
     yourself (out of this ticket's frontend/presentation-layer boundary).
- Depends on: W2, W6.
- **Status: BUILT, awaiting qa-engineer verification — 2026-07-21.** frontend-developer reports all 6
  ACs implemented in new `app/web/org_render.py` (W6's summary/trend functions relocated verbatim, no
  logic change — confirmed by passing W6's existing 32-test suite unchanged), consuming
  `costs_api.fetch_org_costs_response` as-is with no new SQL and no data-layer gap hit. Reported
  evidence per AC (live curl against orgs 52/900556/900557, temp fixtures deleted after capture); full
  suite 684 passed / 3 skipped / 0 failed. Self-flagged, not yet independently verified: (a) kept W6's
  original summary grid + trend sparkline alongside the new depth rather than removing them, reading
  "add report depth" as additive, not a replacement — flag to product-owner/architect if a full
  replacement was actually intended; (b) MoM delta's "comparable" gate requires zero Blocked AND zero
  not-yet-run in both periods, stricter than the AC's literal text; (c) added a third ("warning") pill
  tier beyond the two tiers the ticket/reference artifacts name, by reusing W7's
  `gaps_render.classify_blocked_reason` rather than a hand-rolled binary — catches a real bug an
  initial draft had (a genuine Azure-adapter timeout was mislabeled as calm "awaiting data"); (d) in
  fixing that, surfaced a **pre-existing W7 gap, out of this ticket's scope**: `classify_blocked_reason`
  has no pattern for the spec-002 `AzureReportError`/timeout shape, so both `/gaps` and this view file
  it under the generic `other` bucket rather than `source_error` — recommend a small follow-up ticket
  against W7 to add that pattern. Server left running (127.0.0.1:8000, PID 221476) against the standing
  F8 DB for qa-engineer's own independent check.
- **QA verdict: CONDITIONAL PASS, 2026-07-21 — all 6 ACs independently reproduced and hold** (live
  curl against real orgs, not fixtures alone: partial-total pill+note, non-comparable delta, degraded/
  blocked vendor slices, the fully-blocked edge case, and the Azure-timeout-vs-awaiting-data distinction
  all independently confirmed). Two things kept this from a clean PASS:
  1. **The developer's self-reported test evidence was factually wrong.** `test_org_detail_view.py` has
     **17 tests, not 32** (re-confirmed directly via `pytest --collect-only` → 17 items). The reported
     "684 passed / 3 skipped / 0 failed" full-suite figure matched neither QA's own run (733 passed / 3
     skipped / **5 failed**, isolated to `test_poc_azure_cost_usage_build_live_report_concurrency.py`)
     nor a subsequent independent re-run (739 passed / 3 skipped / 0 failed, twice in a row).
     Investigated directly: no missing import or code defect actually exists in `poc_azure_cost_usage.py`
     or its test file — every `concurrent.futures` reference in both is inside a docstring narrating a
     *past*, already-fixed regression, not a live code path. The 5 failures QA saw are consistent with
     this project's already-documented shared-standing-DB test-concurrency hazard (INC-001; W6's own QA
     note: "two overlapping full-suite runs caused between 3 and 47 failures") rather than a new defect
     — most likely the developer's and qa-engineer's test runs landing close together in time.
     **Corrected figures for the record: 17/17 pass in the dedicated W6 regression file; full suite is
     clean at 739 passed / 3 skipped / 0 failed on an isolated run.** The lesson is procedural, not a
     code fix: a self-reported test count is never taken as-is, per this project's own verify-first
     discipline (constitution rule 3) — flagged so a mismatched self-reported number doesn't slip
     through uncaught next time.
  2. **No dedicated automated tests exist for any of W11's new logic** (`compute_kpis`,
     `render_kpi_strip_html`, `render_monthly_stacked_chart_html`, `render_category_breakdown_html`) —
     confirmed zero hits grepping `tests/*.py`. All verification so far rests on manual/live curl against
     whatever one data shape exists in the shared standing DB (partial total, non-comparable delta, 40%
     completeness, non-degraded largest-share) — the "comparable MoM delta showing a real percentage" and
     "pool_degraded feeding the largest-share pill" code paths are code-reviewed only, never exercised
     against real or fixture data by anyone. Recommend a `tests/test_org_report.py` file before treating
     this as durably shipped.
  - **Also still open, not resolved by this QA pass:** whether keeping W6's original summary grid +
    trend sparkline alongside W11's new content (rather than replacing it) is the right call — flagged by
    the developer for product-owner/architect sign-off; two presentations of the same 5-category data on
    one page is a real UX-redundancy question, not yet decided by anyone with product authority.

### W12 — Org Detail: 6-month spend-band KPI · Type: web · Deferred to next sprint
- Traces to: same sponsor conversation as W11; split out specifically because it needs history that
  doesn't exist yet, which W11's other tiles don't.
- Rationale for deferral: this system's own DB migrations were created 2026-07-18–20 (confirmed this
  session) — there is no evidence anywhere in the repo of multi-month trailing `cost_fact` history, and
  V3 (the ≥1-week unattended-cadence soak) has no recorded PASS yet. A min/max "band" KPI over 1–2 real
  data points is meaningless, not just sparse — unlike W11's chart and delta tiles, there is no honest
  degraded rendering for it the way the existing `not_yet_run` state covers those.
- Acceptance criteria (to be finalized once enough history exists — not before):
  1. A KPI tile shows the min/max of Computed monthly totals across the trailing display window.
  2. Does not render (or renders an explicit "not enough history yet" state) below some minimum number
     of Computed months — threshold TBD when this is picked up; do not ship an arbitrary 2-point "band"
     just to fill the tile.
- Depends on: W11 for placement/styling; otherwise blocked on elapsed time/data, not code.
- Status: DEFERRED to next sprint, 2026-07-21 — do not build against W11.

### W13 — Totals view redesign to match the Design Concept artifact · Type: web
- Traces to: R7, W5 (already PASS — this redesigns W5's presentation only, same as W11 did for W6).
  **Not decomposed from a new ADR or a design.md revision** — added directly from the same sponsor
  design-review conversation as W11, from the first ("Totals/Gaps/Trend concept") design artifact,
  which covered `/totals` but was never actually turned into a ticket until now. Confirmed live
  (2026-07-21) that `/totals` still renders exactly its original W5 output — bare unstyled HTML table,
  zero CSS, plain text badges — because no ticket had ever picked up the Totals half of that artifact.
  Reference: https://claude.ai/code/artifact/4c395880-438e-491d-ad75-655794a4da60 (fetch it directly,
  don't guess from this summary).
- Acceptance criteria:
  1. The org × category matrix (`totals_render.render_totals_body_html`) gets the same visual treatment
     W11 gave the org-detail view: a persistent state-color legend (Computed/pool-degraded/
     Blocked-awaiting/Blocked-source-error/Not-yet-run, each with a color AND a distinct shape/glyph —
     never color alone), styled Computed/Blocked/Not-yet-run cells, and a styled `pool_degraded` inline
     caveat — consuming `costs_api.fetch_costs_response`/`totals_render.build_totals_payload` exactly as
     they already shape the data; no new SQL, no re-derivation of any state.
  2. The vendor/SaaS composite cell's qualifiers (`HubSpot blocked`, `Fathom degraded`, etc.) render as
     small colored chips, not run-on text — reusing `_vendor_qualifiers`'s existing output, just styled.
  3. Source/API-error Blocked causes are visually distinguished from ordinary awaiting-bill-entry Blocked
     causes in this matrix too, the same way W11 did for org detail (reuse `gaps_render
     .classify_blocked_reason` for the distinction — don't hand-roll a second classifier).
  4. Same two exclusions as W11: no narrative "Findings" content, and no org display name (keep
     rendering "Org {id}" — same unresolved backend dependency as W11 AC6).
  5. Ships with W14's dark-by-default theme (see W14) — build this one theme-aware from the start rather
     than needing its own follow-up correction.
- Depends on: W2, W5.
- Status: NOT STARTED — assigned to frontend-developer, 2026-07-21.

### W14 — Dark-by-default theme, org detail (W11) + Totals (W13) · Type: web
- Traces to: sponsor correction, 2026-07-21 — dark theme is the finalized look for this app; W11 shipped
  light-only, and W13 hasn't shipped yet, so both need the same fix applied once.
- Context: `org_render.py`'s own docstring records that dark-mode CSS was deliberately dropped as a
  reading of W4 AC3 ("no media queries... desktop-only," ADR-0005) — that constraint was written to
  keep this v1 out of responsive/mobile scope, not to rule out a dark theme; catching a real theme
  requirement inside a "no responsive" rule was a reasonable but incorrect broad reading, corrected here.
  Per sponsor decision this session: **dark ships as the default appearance regardless of OS/browser
  preference; light stays reachable only via an explicit override**, not auto-detected — so this does
  **not** require reintroducing a `@media (prefers-color-scheme: dark)` query (which W4 AC3 still bans):
  ship dark values directly in `:root`, with a `[data-theme="light"]` override block for anyone who
  explicitly opts in. W4 AC3's actual "no responsive breakpoint" behavior is unaffected and stays dropped.
- Acceptance criteria:
  1. `/orgs/{org_id}` (W11) and `/totals` (W13) render dark by default on a fresh load, with no
     `prefers-color-scheme` media query anywhere in either module's CSS (verify: grep both files).
  2. An explicit `[data-theme="light"]` override exists and is demonstrated working (e.g. a manually
     injected `data-theme="light"` attribute on `<html>` flips every token correctly) — never a page that
     only has one hard-coded palette with no override hook at all.
  3. Both pages use the same color tokens/values for the same semantic meaning (e.g. "Blocked, source
     error" is the identical red in both) — factor shared tokens into one place (a small shared
     constant/module, your call on the exact structure) rather than letting two independently-typed
     copies of the same palette drift apart across files.
  4. No responsive/viewport change of any kind — W4 AC3's "no media queries, desktop-only" behavior
     otherwise stays exactly as-is; this ticket is theme-default only.
- Depends on: W11 (existing code to correct), W13 (ship theme-aware from the start rather than needing
  its own separate correction pass).
- **Status: BUILT, awaiting qa-engineer verification — 2026-07-21.** frontend-developer built both W13
  and W14 together (org detail fixed to dark-by-default first, establishing a new shared
  `app/web/theme.py` module, then Totals built against it from the start). Reported evidence: no
  `prefers-color-scheme` in either render module (grep, zero hits); fresh-load body background
  confirmed `#0d0d0d` on both `/totals` and `/orgs/{id}` with no attribute set; `data-theme="light"`
  injection confirmed flipping every token (background, `--critical`, pill colors) on both pages; the
  two pages' theme `&lt;style&gt;` blocks are byte-identical (both import the same `theme.THEME_STYLE_BLOCKS`
  constant, not just matching by discipline); `gaps_render.classify_blocked_reason` reused for Totals'
  Blocked-cause distinction, not re-implemented; full suite 737 passed / 5 skipped / 0 failed.
  Independently re-checked by me (not just the developer's report) before sending to QA: navigated both
  live routes, confirmed dark-by-default and the light override visually on real data (org 52 clean,
  org 54 partially blocked), confirmed category-breakdown/vendor-chip/legend colors read correctly in
  both themes. Self-flagged deviation: **could not fetch the actual first design artifact** (no WebFetch
  tool available in that session; the `claude.ai/code/artifact/...` URL only returned the client shell
  under curl/Playwright) — built W13's structure from design.md's R7 mockup + this ticket's AC text +
  the already-shipped org-detail token palette instead of the artifact's literal layout. Also flagged:
  no automated tests yet for the new theme/dark-mode behavior (same gap pattern as W11); no real
  user-facing light-mode toggle shipped (device/attribute-only, by design per AC2's phrasing).
  **New defect found on my own re-check, NOT part of either ticket's scope, still present:** the
  category-breakdown's Blocked rows (`org_render.py`, first reported when W11 shipped) still overflow —
  the reason text and cause badge float outside/past the dashed placeholder track instead of wrapping
  inside the row, on both `/orgs/{org_id}` and now `/totals` too (same underlying markup pattern).
  Filed separately as W15 below rather than folded into W13/W14, since it's a pre-existing layout bug,
  not a regression either ticket introduced.
- **QA verdict: CONDITIONAL PASS, 2026-07-21 — every stated AC for both W13 and W14 independently
  reproduced and holds.** Dark-by-default with zero `prefers-color-scheme` in any of the three files;
  `data-theme="light"` confirmed flipping every token (background, KPI pills, Blocked-cause badges) on
  both pages via a manually-injected-attribute re-render; both pages' token/component CSS blocks
  diffed byte-identical; Totals' legend, styled cells, and vendor chips all confirmed live; the 3-tier
  classifier confirmed to call `gaps_render.classify_blocked_reason` directly, not a second hand-rolled
  copy; scope boundary held (no `app/compute`/`app/persistence`/`app/db`/`worker` file touched today,
  no new migration). Three things short of a clean PASS:
  1. **The self-reported test count was wrong a second time this session.** W14's Status line above
     says "737 passed / 5 skipped / 0 failed"; QA's own two independent isolated runs both landed on
     778 passed / 3 skipped / 0 failed. Zero failures either way — not a functional regression — but
     this is now the **second** self-reported pass/fail count this session (after W11's 684-vs-actual
     mismatch) that didn't hold up under independent re-run. Treat as a standing process signal, not a
     one-off: a developer's self-reported test count on this project should be re-run by qa-engineer as
     a matter of course, never taken as given, until this stops recurring.
  2. **AC3's "critical" (source/API-error) severity tier has no live case to click through today** —
     the standing DB currently has zero Blocked cells actually classified `source_error`; every live
     Blocked reason right now is `data_integrity_gap` or `awaiting_data`. QA proved the mechanism is
     wired correctly by driving a synthetic reason string through the real `render_totals_body_html`
     (not a reimplementation) rather than through real data. A genuine live-data confirmation of the red
     `critical` pill is still outstanding — not a defect, just an untested-against-reality gap, same
     shape as W11's own "narrow live-state-coverage" finding.
  3. **Zero automated tests exist for `theme.py`'s new logic** (`classify_blocked`'s 3-tier mapping,
     `render_state_legend_html`, the token/override mechanism) — every check so far, QA's and the
     developer's, is live-curl/manual only. Recommend `tests/test_theme.py` + a Totals pill/legend
     assertion before treating this as durably shipped.
  - W15 (Blocked-row layout overflow) independently reconfirmed present by QA too, on both pages — not
    counted against W13/W14, tracked as its own ticket per the note above.

### W15 — Fix: Blocked-row layout overflow in category breakdown (org detail + Totals) · Type: web
- Traces to: a defect first observed when W11 shipped (not filed as its own ticket at the time),
  reconfirmed still present after W13/W14 on both `/orgs/{org_id}` and `/totals`.
- Symptom: for a Blocked category/cell, the reason text + cause badge render floating to the right of
  the dashed placeholder bar rather than wrapping inside the row's own container — text runs past the
  row/column boundary instead of flowing naturally, unlike the "Current period" summary cards below it
  (org detail) which wrap the identical reason text correctly in the same page.
- Acceptance criteria:
  1. A Blocked category/cell's reason text and cause badge render fully inside their own row's
     boundaries on both pages, at the page's normal width — no text overflowing past the row/column, no
     overlap with adjacent rows or columns.
  2. Verified visually (screenshot or equivalent), not just by absence of a console/layout error — this
     is a visual defect, code review alone does not confirm the fix.
  3. No change to which cells render Blocked vs Computed vs Not-yet-run, or to any reason/state text
     itself — layout/CSS only.
- Depends on: W11, W13, W14 (fixes code all three touch).
- Status: NOT STARTED.

---

### W16 — Split `/gaps` "data integrity gap" into `no_warehouse_schema` vs `missing_expected_table` · Type: web
- Traces to: R9, R16; ADR-0004/0009; design OQ-R16-1 (a blocked cause must read for what it is).
  Extends W7 (gaps view + `classify_blocked_reason`) and W14 (`theme.py` / `theme.classify_blocked`).
  Related: C15/ADR-0036 (the fallback that acts on the `missing_expected_table` bucket).
- **Origin: ad-hoc fast-path work, NOT architect-decomposed. RETROACTIVE record.** Dispatched
  directly outside the product-owner/architect spec flow; qa-engineer flagged the missing tasks.md
  entry as a real process gap during verification. Documents already-shipped, already-verified work.
- Context (as built): the single `CATEGORY_DATA_INTEGRITY_GAP` in `app/web/gaps_render.py` collapsed
  two genuinely different blocked situations under one label, blurring R9's "grouped by reason"
  honesty: (a) an org with NO warehouse schema at all (empty `pg_namespace`, 0 tables — confirmed live
  for orgs 54 Tradesmart, 57 Natural Cycles, 58 Xbnk) and (b) an org with a real, populated warehouse
  schema missing one specific expected table, `reporting_ingestion_runs` (confirmed live for orgs 56
  Hook Music, 60 Firesale, 63 Weglow, 64 Strut Health, 599 Swipe Health). These need different
  remediation (provision a warehouse vs create one table / apply C15's fallback) and should not share
  a reason label.
- Acceptance criteria:
  1. `gaps_render.py` defines two distinct blocked categories — `CATEGORY_NO_WAREHOUSE_SCHEMA` and
     `CATEGORY_MISSING_EXPECTED_TABLE` — each with its own label and description; the prior single
     `CATEGORY_DATA_INTEGRITY_GAP` no longer collapses both.
  2. `classify_blocked_reason` routes each blocked cell to exactly one of the two, non-overlapping (no
     cell double-counted).
  3. `/gaps` renders both categories with accurate, non-overlapping counts, in BOTH the HTML view and
     the `/api/gaps` JSON path (routed through the shared `build_gaps_payload`, preserving W7's R18
     data-parity). Live counts drift — they are NOT hardcoded as a permanent AC.
  4. Org-level classification is correct: orgs with a NULL/absent warehouse schema (verified for
     54/57) classify as `no_warehouse_schema`; orgs with a schema present but `reporting_ingestion_runs`
     absent (verified for 56/60) classify as `missing_expected_table`.
  5. The distinction propagates to `/orgs/{id}` and `/totals` via `theme.classify_blocked`;
     `theme.py`'s docstring reflects the split.
  6. Two new tests (`test_no_warehouse_schema_reasons`, `test_missing_expected_table_reason`) in
     `tests/test_gaps_view.py` cover both branches; full suite passes.
- Depends on: W7, W14.
- **Status: PASS (all 6 ACs), 2026-07-23.** qa-engineer independently verified live: both categories
  render correctly on `/gaps` (JSON via `/api/gaps` and HTML) with accurate, non-overlapping counts
  (252 `no_warehouse_schema` / 140 `missing_expected_table` at verification time — live figures that
  WILL drift, recorded for provenance only, not as a fixed AC); org-level classification confirmed
  correct for orgs 54/57 (`no_warehouse_schema`) and 56/60 (`missing_expected_table`); propagation
  confirmed on `/orgs/{id}` and `/totals` via `theme.classify_blocked`; full suite 1090 passed / 3
  skipped (DB configured). **Known limitation (QA, non-blocking):** a theoretical low-probability edge
  case where an external vendor library's exception text could collide with the classification
  substrings and be misrouted — accepted as a residual, not a gate.

---

## Verification

### V1 — SC2 coverage verification over a real grid (current + closed month) · Type: verification
- Traces to: SC2, R5; ADR-0011 (SC2 strengthened), ADR-0012, ADR-0021, ADR-0022, ADR-0023;
  RK-ORCH-UNWIRED, RK-ZERO-BILL, RK-STALE-PRIOR-PERIOD, RK-PERIOD-DECOUPLED, RK-SWEEP-GRANULARITY.
- Acceptance criteria:
  1. A query over the full current-period grid (13 orgs × 5 categories, `vendor_saas` expanded to 3
     slices) confirms every combination is in EXACTLY ONE of Computed / Blocked — zero in neither,
     zero silent `$0.00` (a `$0.00` row must have `state='computed'`).
  2. **Strengthened (ADR-0011):** a category whose inputs are actually present (total entered,
     credentials configured) yields real Computed cells — not merely one of two states — else SC2
     passes trivially while 3 of 5 categories Block wholesale via RK-ORCH-UNWIRED.
  3. **ADR-0012 accepted exception:** V1's zero-bill assertion (no all-org `$0.00` against a present
     nonzero bill) is intentionally WAIVED per the accepted ruling — recorded as a known accepted
     seam, not an enforced check, so V1 does not contradict ADR-0012.
  4. The same query proves the two R5-excluded orgs (matched by domain per ADR-0027, never a
     hardcoded numeric ID) have zero rows. **Known follow-up (found by C1's QA pass, 2026-07-19,
     non-blocking on C1 but must be fixed here):** `app/verification/sc2_coverage.py`'s own internal
     AC2 sub-check still scans `cost_fact.org_id` against the legacy hardcoded `{65,780}` constant
     instead of deriving from the resolved in-scope org set — on a non-production host this makes
     `report.ac2_passed` an inaccurate signal (a real leak is still caught, but mislabeled as a
     generic AC1 "unexpected org" finding rather than the named R5 check). Fix before V1 relies on
     `report.ac2_passed` specifically, not just the tool's overall pass/fail.
  5. **Closed-month check (ADR-0021/0022/0023):** after C13/C14 land, additionally verify a CLOSED
     month whose bill arrived late: its affected cells are Computed (not Blocked-with-a-resolved-reason)
     after the trailing-window sweep, AND that month's OWN single-period `job_run.period` equals its
     `cost_fact.period` (the seam did not merely relabel the job; the sweep issued that month as its
     own run).
  6. Run by `qa-engineer`, not the implementer (constitution rule 3).
  7. Environment precondition satisfied by F8 (else the run proves nothing).
  8. Re-run after any org/schema change (F3 drift) — SC2 is not a one-time gate.
- Depends on: C6, C7, C13, C14, F8
- **Status: PASS (8/8 applicable ACs), 2026-07-20.** A first run BLOCKED on two real, live-reproduced
  gaps: (1) `sc2_coverage.py`'s own AC2/R5 sub-check used a hardcoded `{65,780}` scan, a documented
  no-op on this dev host (real excluded org is id=4) — `report.ac2_passed` was vacuously `True`
  regardless of a real leak; (2) `org_warehouse_map` had genuine mappings for only 2 leftover test
  orgs out of 143 real in-scope orgs, so `infra_storage`/`infra_shared`/`data_pipeline` blocked
  wholesale — the exact shape AC2 exists to catch. Both fixed: the hardcoded scan replaced with the
  already-QA-PASS domain-resolved `in_scope_org_ids`; `org_warehouse_map` populated for real by
  running F3's already-PASS verification CLI against the live Sonic dev host for the full 143-org
  set — independently spot-checked directly against `pg_namespace`/`information_schema.tables`
  (not sampled), confirming exactly 1 of 143 orgs (org 11, `edenhealth`) has a genuine warehouse
  schema; the other 142 are honestly verified as having none (134 no namespace, 7 empty, 1 excluded
  via a contradicting internal org_id backlink). **AC2 ruling (the key judgment call):** satisfied.
  AC2's text is existential, not proportional — it requires proving presence-of-real-inputs *causes*
  Computed rather than the category being structurally, unconditionally Blocked regardless of inputs
  (the actual RK-ORCH-UNWIRED defect). Proven causally, not just observationally: QA live-removed a
  manual total and watched org 11's cells flip Computed→Blocked, then restored it and watched them
  flip back — on top of pre-existing hand-computed permanent unit tests. A hardwired-Blocked bug
  would show 0 Computed regardless of real data; what's observed is Computed exactly where genuine
  inputs exist, Blocked-with-specific-F3-verified-reasons (never a generic fallback) exactly where
  they don't. ADR-0013 already anticipates and sponsor-accepts a blocked-heavy grid at launch. AC1
  reconfirmed live (143 orgs, 1001 cells, zero malformed) both before and after a mid-session DB wipe
  triggered by the ordinary test suite (re-populated using the same real tools, restoring a genuinely
  verified state). AC3 remains correctly waived (ADR-0012). AC5 (closed-month sweep flip,
  `job_run.period == cost_fact.period`) and AC6 (qa-engineer-run) stand on the original re-run's
  record. AC8 (re-run after drift) satisfied by this very sequence of re-runs. **Elevated non-blocking
  follow-up, not a V1 blocker but a real operational risk**: the F8 standing environment is NOT
  durably isolated from the test suite — `pytest` from repo root truncates
  `org_warehouse_map`/`cost_fact`/`manual_bill_total`/`job_run` on the exact DSN F8 serves (live-
  reproduced during this very QA pass), so any "SC2 currently passes" claim has a shelf life of
  exactly one test run by anyone on this shared host. Recommend a distinct `TEST_DATABASE_URL` or
  per-run ephemeral schema, decoupled from F8's standing DSN. Also note: `llm` remains 143/143
  Blocked in this environment (Langfuse credentials genuinely absent, not a wiring defect) — "V1
  passes" should not be misread as "the dashboard is mostly Computed" here; 2 of 5 categories remain
  substantially Blocked for reasons outside AC2's scope.

### V2 — Enforce "no reconciliation/correction surface" (R17) · Type: verification
- Traces to: R17; Non-Approach.
- Acceptance criteria:
  1. An automated test asserts the route table contains NO path for reconciliation-to-actual-bills or
     attribution-correction — not even an empty/placeholder page (R17's test).
  2. No nav entry references either concept under any alias.
  3. Confirms no dashboard route accepts a manual bill total (F5 AC4 / R6 offline-entry).
- Depends on: W1, W4
- **Status: PASS (all 3 ACs), 2026-07-19.** Independently reproduced: live route table is GET-only
  across every registered path, no reconciliation/correction term appears in any route/nav/rendered
  page, zero write routes exist in the app at all (currently vacuously true — W2/W3 haven't landed).
  Cross-cutting writer audit confirmed the only writers to `cost_fact`/`manual_bill_total`/
  `org_warehouse_map`/`unattributed_llm` are the automated compute path, F5's CLI, and F3's
  verification tooling — no web route or other CLI bridges into any of them. **Re-verification
  required after W3 lands**: AC3's "zero write routes" check will structurally fail the moment
  `POST /api/refresh` exists — W3 must extend the check to confirm that route dispatches a recompute
  (not a manual override) rather than weakening/deleting it, and V2 must be re-run at that point, not
  treated as still-passing from this record.
- **Re-verification (2026-07-20), post-W3 — CONFIRMED, invariant holds.** Independently re-run per
  this record's own required follow-up, not treated as still-passing on the strength of W3's QA note
  alone. Read the current source of both `tests/test_v2_route_nav_manual_entry_verification.py` and
  `tests/test_no_dashboard_manual_total_route.py`: both now assert an EXACT allow-list
  (`path == "/api/refresh"`, `methods == {"POST"}`), not a blanket "any write route" weakening. Ran
  live: 14/14 pass (both files), plus `tests/test_no_reconciliation_route.py` 5/5. Live route-table
  introspection (`/openapi.json` on a running server) independently confirms `POST /api/refresh` is
  the ONLY non-GET route among all 13 registered paths. Traced the live call chain:
  `POST /api/refresh` → `app.web.refresh.handle_refresh_request` → `RecomputeScheduler.
  dispatch_refresh` → `app.compute.orchestrator.run_orchestrator` — a genuine recompute dispatch.
  Live-fired a POST with `{"total": 99999, "manual_bill_total": 12345}`: both fields were silently
  ignored (handler reads only `period`); direct SQL against `manual_bill_total` immediately after
  confirmed zero rows written. Repo-wide grep of `app/web/` for reconciliation/correction/audit/
  override/manual-total terms found no user-facing affordance — remaining hits are either unrelated
  internal usage or explicit negation copy. Confirmed structurally that the "Run now" control lives in
  `<header>` shell chrome; `<main>` carries only each view's own body content. `manual_bill_total`
  remains zero-web-reachable (sole writer: `app/cli/manual_bill_total.py`). **V2's invariant holds
  with W3's write route live; this re-verification is closed.** Non-blocking follow-ups: no permanent
  regression test locks in `POST /api/refresh`'s request-body shape (only route path+method is
  guarded, not field-level rejection of a future `manual_bill_total`/`override_total` param — proven
  safe today by live test, not structurally guaranteed against a careless future change); the
  reconciliation-term regex is a fixed alias list, inherently unable to catch every future euphemism
  (e.g. "bill adjustment") — a residual limitation of any keyword-based guard, not a new defect.

### V3 — SC3 unattended cadence soak (≥1 week) · Type: verification
- Traces to: SC3; RK8, ADR-0006, ADR-0018 §3, ADR-0021, ADR-0023.
- Acceptance criteria:
  1. The scheduled job completes automatically on its ~6h cadence for ≥1 full week with no manual
     intervention (expected Blocked states from missing totals/credentials are a data-availability
     condition, not a failure).
  2. `job_run` history shows the expected number of successful unattended runs — accounting for
     ADR-0023's N-rows-per-tick (one `job_run` per swept month) — and NO duplicate concurrent
     scheduled sweeps (confirms the ADR-0018 §3 singleton-scheduler precondition AND ADR-0023's
     sweep-level single lock hold).
  3. The soak runs against the ADR-0006 always-on host provisioned by F8, as ADR-0018's single
     co-located process.
  4. Observed PER-RUN durations from `job_run` history are captured to tune C10's SINGLE-MONTH
     `MAX_RUN_AGE` (ADR-0023 §4; set from data, not a guess); the whole-sweep wall-clock is separately
     confirmed to complete within the 6h cadence.
  5. **ADR-0021/0023 validation:** the soak confirms each single-period sweep run completes within the
     single-month `MAX_RUN_AGE` (not falsely reaped), the full sweep (current + backfill) finishes
     inside the 6h cadence, and Langfuse still serves the oldest backfilled month (retention ≥ window;
     else shrink the window per C13 AC1).
- Depends on: C8, C13, F8

### V4 — ADR-0005 compensating-controls / deployment-preconditions verification · Type: verification
- Traces to: ADR-0005 (spec "Deferred to next sprint"), ADR-0018 §3, ADR-0021, ADR-0023; RK-SEC,
  RK-DOS, RK-TOPOLOGY. (Replaces the deferred SC4 matrix.)
- Acceptance criteria:
  1. The service is confirmed bound to an internal-only interface / VPN-reachable only, never public
     (control 1).
  2. The Sonic prod credential is confirmed read-only with a bounded `statement_timeout` (control 2),
     connected to the literal named production instance
     (`proddashboarddatabase.postgres.database.azure.com`), once real prod access is being set up
     for deployment. Run through `db-safety-auditor` (constitution rule 6), not qa-engineer alone,
     given a real prod credential is live at this point. **Per ADR-0024 (`accepted`): F2 is
     verified against the dev host only, by deliberate sponsor decision; verification against this
     literal production instance is deferred here, to this control, not pre-closed by F2.**
  3. `POST /api/refresh` is confirmed rate-limited + single-flight-guarded AND out-of-band (never pins
     an ASGI worker for a run's duration — ADR-0017, W3/C8). Its optional `period` is confirmed
     window-bounded — a period older than the trailing window returns `400` (ADR-0021 / RK-DOS). **A
     refresh arriving mid scheduled-sweep returns `skipped_concurrent` (ADR-0023 §2 atomicity).**
  4. Deferred auth tables (`login_session`/`finops_role_grant`) confirmed NOT applied (control 4).
  5. **Single-worker / singleton-scheduler precondition confirmed (ADR-0018 §3):** exactly one process
     owns the 6h timer; the web tier is not running multiple ASGI workers each with a
     `BackgroundScheduler` (which under ADR-0023 would each run the whole sweep). Breaching it (e.g.
     `--workers 4`) is a checked misconfiguration.
  6. "Trusted network" recorded as a tracked deployment dependency, owned and monitored (control 5).
  7. Run by `qa-engineer`, not the implementer.
- Depends on: W1, W3, F2
- **Status: PASS (6 of 7 applicable ACs; AC2 correctly deferred per ADR-0024 — no real Sonic prod
  credential exists to verify against), 2026-07-20.** AC1/AC4/AC5/AC7 independently live-verified
  (bind-host refusal + external-interface unreachability; `login_session`/`finops_role_grant` absent
  from the live schema; singleton-scheduler guard live-triggered via a real `WEB_WORKERS=4` process
  start; run directly by qa-engineer). AC3 independently reproduced beyond W3's own suite, including a
  genuine live race between a real `run_sweep()`-held lock and a concurrent `POST /api/refresh` call
  (`skipped_concurrent`, both share the identical advisory lock key). AC6 initially found deficient
  (`worker/DEPLOYMENT.md` documented the trusted-network assumption as owned but not monitored, per
  ADR-0005 control 5's literal "owned and monitored" text) — fixed with a "Drift / re-verification
  cadence" subsection mirroring F8's already-accepted §5 precedent, and given a definitive ruling: a
  documented, owned, triggered re-verification obligation (no automated enforcement) satisfies control
  5 as this project already practices it — ADR-0005 control 1 itself specifies a process check not
  code, F8's own AC5 drift-cadence precedent (already PASS elsewhere in this file) is likewise pure
  documentation with zero automated enforcement, and the codebase demonstrably enforces controls in
  code wherever a control is code-enforceable (controls 2-4) — holding AC6 to a stricter bar would be
  an inconsistent, retroactively-applied standard. Bonus corroboration: V2's "zero write routes beyond
  `POST /api/refresh`" invariant re-confirmed live. Non-blocking follow-ups: a startup/health-check
  assertion or periodic reachability probe would raise assurance beyond "a human remembers to check" —
  worth a future hardening ticket, not a V4 gate; `pytest tests/` run in isolation (rather than from
  repo root) currently fails 5 tests on `APP_DATABASE_URL is not set` due to dotenv-load-order
  depending on root-level collection — a latent test-invocation footgun, unrelated to this ticket, not
  a real regression; the F8 demo web process was found not listening during this pass, consistent with
  its already-documented no-restart-policy risk under shared-environment load, not caused by this fix.

---

## Operational incidents (no ticket ID — standing-environment record, not a v1 feature gap)

### INC-001 — Shared standing DB polluted by unscoped test writes, live-reproduced twice · 2026-07-20
- **Symptom 1 (lower severity, fixed):** fake `org_id=1`/`org_id=2` test rows in `org_warehouse_map`
  (`verified_by='test-suite'`) leaked into the live `/totals` dashboard as phantom orgs.
- **Symptom 2 (higher severity, confirmed still live):** running this repo's own documented
  `pytest -q` command against the shared `APP_DATABASE_URL` can `TRUNCATE` `cost_fact`/`job_run`
  entirely — QA reproduced this **during its own verification run** of Symptom 1's fix: `cost_fact`
  went from 13 real orgs to 0, the real succeeded `job_run` row was deleted, and the live dashboard
  showed 0 orgs / a `failed` status until a manual `/api/refresh` restored it (done, see Status line
  below — this incident does not represent current dashboard state).
- **Fixed (Symptom 1):** `app/web/costs_api.py`'s org-list derivation now filters `org_warehouse_map`
  by a genuine F3-verified marker, not `active` alone; `tests/test_org_warehouse_map.py` and
  `tests/test_storage_shared_infra.py` (the two files directly responsible for the org 1/2 leak, one
  of which wrote to REAL production org ids 52/58/61/63 with no teardown) moved to scoped
  DELETE-at-setup-and-teardown against private sentinel org ids, no more `TRUNCATE`. Independently
  QA-verified: 3× full-suite runs stable at 628/2skip, 3× isolated re-runs of each fixed file with
  zero residue confirmed via direct SQL each time, the self-corrected architectural-boundary
  deviation (app/web importing app.persistence) confirmed genuinely resolved, the drift-guard test
  confirmed functionally real (though its own description overstated the literal-duplication count —
  two independently-maintained copies + one alias, not three — cosmetic, not a defect).
- **Fixed (Symptom 2):** `tests/conftest.py` restructured per this incident's option (a) (preferred
  over patching all 6 files individually): `os.environ["APP_DATABASE_URL"]` is overridden, at
  import time, to a genuinely separate database before any sibling test module is collected
  (pytest's conftest-imports-first guarantee), so every test file — including the 3 of the 6 named
  files that independently read `os.environ.get("APP_DATABASE_URL")` at their own module level
  (`test_data_pipeline.py`, `test_orchestrator.py`, `test_llm_cost.py`) — transparently targets the
  isolated DB with zero per-file changes. Resolution order: (1) explicit `TEST_DATABASE_URL`
  verbatim if set; (2) else an ephemeral, uuid-suffixed, `--rm`, 127.0.0.1-only `postgres:16`
  container auto-started via docker if a real `APP_DATABASE_URL` was configured, migrated, torn
  down via `atexit` + `pytest_unconfigure`; (3) else resolves to `None`, `requires_db`-marked tests
  skip — never falls back to the real DSN. None of the 6 named files' TRUNCATE/no-teardown bodies
  were edited; they still pollute each other within one session's disposable ephemeral DB, but that
  DB is destroyed every run, so this is no longer a live-data hazard (tracked separately as
  test-flakiness hygiene, not reopened here).
  Independently QA-verified: live `cost_fact`/`job_run`/`manual_bill_total` (91 rows/13 orgs,
  run_id=82 succeeded, 2 manual_bill_total rows) confirmed byte-identical via independently-run
  SQL + SHA-256 + live `/api/job-status`/`/api/costs` responses, before/after 3× full `pytest -q`
  runs (628 passed/2 skipped each), before/after each of the 6 named files re-run individually,
  and before/after the explicit `TEST_DATABASE_URL` path. Ephemeral container lifecycle confirmed
  live via `docker ps` (present only during each run, gone after). Fail-closed path re-verified via
  a real subprocess pytest invocation with `docker` hidden from PATH (scoped to that subprocess
  only) — skips cleanly, resolved DSN `None`. SIGINT (Ctrl-C) mid-run confirmed to tear the
  container down cleanly.
  **New finding this pass: SIGTERM mid-run leaks the ephemeral container** (reproduced twice,
  deterministic) — Python's default SIGTERM disposition kills the process before `atexit`/
  `pytest_unconfigure` run; no `signal.signal(SIGTERM, ...)` handler exists. Live data was NOT
  affected in either reproduction. This corrects self-flagged risk #2 from "SIGKILL-only, low
  probability" to "any signal bypassing normal Python exception/atexit handling, including the much
  more common SIGTERM" — a devops resource-hygiene gap, not a data-integrity one. Recommended fast
  follow-up: add a `signal.signal(signal.SIGTERM, ...)` handler in `tests/conftest.py` that tears
  down the container before exiting, plus the already-suggested periodic
  `docker ps --filter name=trypropel-pytest-ephemeral` sweep.
- Status: Symptom 1 fixed and QA-PASS (unchanged). **Symptom 2 fixed and QA-PASS as of 2026-07-20**
  (this pass) — root cause (test suite targeting the shared `APP_DATABASE_URL`) eliminated
  structurally via `tests/conftest.py`; live data independently confirmed never at risk across 3
  full-suite runs, 6 individual-file runs, the `TEST_DATABASE_URL` path, the fail-closed (no-docker)
  path, and an interrupted (SIGINT) run. One non-blocking residual gap found and not yet fixed:
  SIGTERM leaks the ephemeral container (devops hygiene, not data-integrity) — tracked as a fast
  follow-up, not a reopen of this incident. **INC-001 is closed.**

---

## Coverage map (every in-scope spec.md ID has ≥1 task)

| spec.md ID | Tasks |
|---|---|
| R1 | C8, C13, C14, V3; ADR-0021/0022/0023 |
| R2 | C2, C3, C4, C5, C6, C9, C13, C14, C15, C16, V1; DG-ZERO-BILL; ADR-0004/0007/0011/0012/0021/0022/0023/0036 |
| R3 | C7, C13, C14, W3; ADR-0011 (RK-DUP-UPSERT); ADR-0021/0023 (per-month single-period sweep runs upsert in place) |
| R4 | C4, C5, C6, C15, C16, W16 |
| R5 | C1, F3, W2, W6, V1, C15 (fallback preserves R5 exclusion, currently disabled); DG-EXCL-LLM |
| R6 | C3, C4, C5, F5, C13, C14, C15, C16; ADR-0021 (closed-month bill reflects within window); ADR-0036 (activity-proxy fallback, built but disabled — see C16) |
| R7 | W2, W5; ADR-0020 (date-range contract) |
| R8 | W2, W6; ADR-0020 |
| R9 | W2, W7, W16, C13, C14; ADR-0021/0022/0023 (a resolved cause must not linger falsely) |
| R10 | F6, W2, W8; DG-ZEROBILL-AUDIT (resolved) |
| R11 | C2, C9, W9; DG-EXCL-LLM; DG-R11-PCT (resolved) |
| R12 | C7, C10, C11, C14, W2, W10; ADR-0016; ADR-0018 §4 (reaper); ADR-0019 (CAS); ADR-0022 (trustworthy period label); ADR-0023 (newest `job_run` = last run) |
| R13 | C8, C12, C13, C14, W3; ADR-0017/0018 (out-of-band dispatch); ADR-0021 (bounded `period`); ADR-0022 (period reaches computation); ADR-0023 (one-run sweep, atomic under held lock) |
| R16 | W7, W16 |
| R17 | W4, V2 |
| R18 | W1, W2, W5–W10; DG-ZEROBILL-AUDIT (resolved); ADR-0020; ADR-0023 (newest-run job-status) |
| SC1 | rollup of all R tasks (QA sign-off, constitution rule 3) |
| SC2 | V1 (strengthened per ADR-0011; ADR-0012 exception waived; closed-month + per-month period-identity check per ADR-0021/0022/0023) |
| SC3 | V3 (against F8's always-on env, ADR-0018 singleton scheduler, ADR-0023 sweep within cadence + single-month per-run MAX_RUN_AGE) |
| **R14, R15, SC4** | **Deferred to next sprint — no v1 task** (ADR-0002 `deferred`, ADR-0005) |

## Self-assessed weakness of this decomposition (calibration, required)

Named plainly, strongest first:

1. **ADR-0023 folds three distinct concerns — sweep-granularity (N single-period runs), lock-hoist
   (per-call → sweep-level), and MAX_RUN_AGE re-sizing — into C13/C10/W2 rather than a dedicated
   ticket, mirroring the plan's choice.** That keeps "which periods" and "how the sweep holds the
   lock" in one buildable unit (they share the same code path), but it makes C13 the single densest
   ticket in the decomposition and hides the lock-hoist inside a ticket titled "trailing-window
   recompute." A reviewer skimming C13's title could miss that it also relocates a security-relevant
   advisory-lock boundary (RK-DOS). C13 AC2 names it explicitly; the risk is a developer building AC1
   (periods) and deferring AC2 (lock hold) as "later," shipping a non-atomic sweep.
2. **Four ADRs (0022/0023/0017-0018/0019) converge on the same `worker/scheduler.py` +
   `app/persistence/job_run.py` seam, and the dependsOn chain (C14 → C8 → C10 → C11, with C13 →
   C8/C10/C14) is the ONLY thing enforcing coordinated build order on a non-git repo.** Nothing
   mechanical stops a developer editing the seam concurrently and silently undoing the ADR-0023 lock
   hoist with the ADR-0018 dispatch change, or vice versa. C14 AC6 / C13 context name the hazard; the
   linearization is a mitigation, not a guarantee.
3. **ADR-0023's "R12 last run = newest `job_run`" is correct ONLY because the sweep runs the current
   month LAST (oldest→newest).** C13 AC1 makes the ordering load-bearing and asserts it by test, but
   if a future latency optimization reorders the sweep (current-month-first), the newest row becomes a
   backfill month and R12's headline silently changes meaning. This is a standing fragility, not a
   build defect — flagged so it is not "optimized" away without revisiting R12.
4. **The on-disk tasks.md was again one revision stale relative to the ADR set (ADR-0023 had no
   ticket), continuing the RECURRING ADR/tasks drift pattern.** A developer building from the prior
   artifact would have hit the C10-AC1-vs-C13-AC5 `MAX_RUN_AGE` contradiction (multi-month vs single)
   only at implementation time — a false-negative that costs one Build+Verify retry, not a sponsor
   round-trip, but drift here is silent and must be caught by diffing tasks against `ls adr/` every
   pass.
5. **RK-ORCH-UNWIRED (3 of 5 categories unbuilt) remains the largest unbuilt surface and is NOT
   gated** — decided-but-unbuilt under ADR-0011. Strengthened V1 AC2 is the only backstop, and it
   only fires against F8's fully-credentialed env; against an empty all-Blocked env it passes proving
   nothing.
6. **F4's per-period vendor cache (C13 AC8) must land AND be genuinely HIT before the sweep multiplies
   cost.** With ADR-0023 issuing one run per backfilled month, an ineffective cache pays the
   ~2.5–3.5h Notion crawl PER month in the window — the dependency chain forces the cache first, but
   only C13 AC8 asserts the cache is hit on a backfilled month; a subtly-keyed cache that misses on
   re-run passes F4 AC4 yet blows the sweep's V3 cadence budget.
7. **C13 and W3 share a window bound (C13 AC5's helper); duplication silently drifts the scheduler and
   endpoint** (scheduler backfills a month the endpoint `400`s). Only C13 AC5 / W3 AC3 enforce reuse.
8. **The five resolved gates give false comfort that the compute path is ready.** Gate-resolution and
   build-readiness differ; the biggest risks (RK-ORCH-UNWIRED, RK-PERIOD-DECOUPLED, RK-SWEEP-
   GRANULARITY) are unbuilt engineering, not gated decisions — none of them stop the pipeline, so a
   reader scanning only the (all-resolved) gate list would under-weight how much load-bearing seam
   work is still ahead on C13/C14/C8.
9. **F8 and F3 are manual/infra work with no automated proof of their own correctness,** so a partial
   environment (one missing vendor key, no closed-month bill, a drifted org→schema mapping) lets V1
   "pass" over a narrower grid than SC2 + ADR-0021 intend.
10. **C7 AC3 extends sole-writer cleanup to `llm_cost.py`'s `upsert_llm_cost_facts`, which ADR-0011
    does not name by file** — it reads the "sole authoritative writer" general clause. A narrow
    reviewer could call it out of scope; a third live write path against R3 is the worse risk. Any
    confirmation is a FUTURE append-only ADR, never an edit to 0011.
