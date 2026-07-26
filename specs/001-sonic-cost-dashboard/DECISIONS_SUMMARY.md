# Decisions Summary — spec 001 (Sonic Cost Dashboard)

This is a condensed digest, not the source of record — the individual adr/NNNN-*.md files remain
authoritative for exact wording. Agents should read this digest first and only open an individual
ADR file when they need its full original text (e.g. to quote it precisely, or to check a nuance
this summary compressed away).

---

### ADR-0001: App-owned datastore; Sonic production is a read-only source (status: accepted)
- Decision: The dashboard owns a separate PostgreSQL datastore for all its own state; the worker reads Sonic production strictly read-only (read-only role, bounded `statement_timeout`) and never writes to it; scheduling is app-local, not Sonic's `pg_cron`.
- Why: Satisfies the spec's non-goal of no shared-prod migration and guarantees non-intrusiveness to Sonic production.

### ADR-0002: finops role storage and email-only auth, given the `user_roles` width conflict (status: deferred)
- Decision: Proposes storing finops-admin/finops-read grants in an app-owned `finops_role_grant` table (rather than widening `sonic.user_roles.role` in prod), with login via read-only email lookup against `sonic.user`.
- Why: `sonic.user_roles.role` is `varchar(10)`, too narrow for the mandated role names, and widening it would be a prod DDL change.
- Supersedes/superseded by: Left deferred (not accepted/rejected) because the sponsor dropped all auth/access-control scope from v1 entirely (see ADR-0005); the question resumes in a later sprint.

### ADR-0003: Period is a calendar month; the 6-hour job recomputes the current month in place (status: accepted)
- Decision: The cost period unit is a calendar month; each run recomputes the current month to date in place via upsert on `(org_id, cost_type, vendor_slice, period)`; prior months recompute only when explicitly targeted.
- Why: Manual bills (storage, shared-infra, data-pipeline, each vendor) only ever arrive monthly.
- Supersedes/superseded by: Partially superseded by ADR-0031 (daily grain for `llm`/`infra_storage`/`infra_shared`/`data_pipeline`); remains fully in force for `vendor_saas`.

### ADR-0004: Blocked state and shared-pool denominator honesty (status: accepted)
- Decision: Blocked is a first-class persisted `cost_fact` state (`amount_usd` NULL iff blocked). When a shared-pool org's proxy metric is unmeasurable, that org's cell is Blocked and every other org in the same pool/period is flagged `pool_degraded=true` ("show-but-flag" rather than blocking the whole pool).
- Why: Ratified to prevent the PoC's original bug where missing data silently redistributes cost onto other orgs.
- Supersedes/superseded by: Extended by ADR-0009 (Fathom/Notion pools), ADR-0010 (composite-cell rendering), ADR-0030 (numerator-side trigger).

### ADR-0005: v1 ships unauthenticated on the trusted internal network (status: accepted)
- Decision: v1 ships with no auth/access control at all, gated on mandatory compensating controls: internal-only network binding, read-only bounded prod credential, rate-limited/single-flight-guarded refresh endpoint, and deferred auth tables not deployed.
- Why: Sponsor scope decision to drop R14/R15 entirely rather than resolve the role-storage conflict (ADR-0002) mid-sprint.

### ADR-0006: worker hosting model — always-on, not scale-to-zero (status: accepted)
- Decision: Deploy the worker as an always-on process (`minReplicas=1`) so the already-built in-process scheduler works unmodified, instead of scale-to-zero plus an external trigger.
- Why: Lowest rework — the scheduler was already built assuming a continuously-running process.

### ADR-0007: Blocked/Not-yet-run rendering contract and unattributed-spend Blockability (status: accepted)
- Decision: A delta/trend with a Blocked or Not-yet-run operand renders as an explicit non-numeric state, never coerced to 0; Not-yet-run is a distinct third state from Blocked; `unattributed_llm` becomes period-level Blockable (needs a `state` column); rules apply identically to UI and JSON API.
- Why: Prevents the silent-zero bug from reappearing one level down, in deltas, trends, and unattributed spend.
- Supersedes/superseded by: Schema change implemented by ADR-0008; extended to per-vendor by ADR-0032/0033.

### ADR-0008: App-owned schema changes are forward-only migrations; reconcile `unattributed_llm` via a new migration (status: accepted)
- Decision: App-owned schema changes are always new, additive, higher-numbered migrations — never edits to an already-applied one; migration `0009` adds `state`/`blocked_reason` to `unattributed_llm` to implement ADR-0007.
- Why: The migration runner skips already-recorded filenames, so editing an applied migration in place would be a silent no-op on any environment where it already ran.

### ADR-0009: `pool_degraded` (ADR-0004) extends to the Fathom/Notion word-count pools (status: accepted)
- Decision: `pool_degraded` applies to all five proxy-allocated pools (storage, shared-infra, data-pipeline, Fathom, Notion, HubSpot), not just the four ADR-0004's Context happened to name.
- Why: ADR-0004's silence on word-count pools was an omission, not a deliberate exclusion.

### ADR-0010: Vendor/SaaS composite cell renders Blocked and pool_degraded as distinct, independently machine-readable facts (status: accepted)
- Decision: A composite vendor cell (sum of Fathom/Notion/HubSpot slices) shows every distinct caveat present, never collapsing to one indicator; the API exposes separate `blocked_slices` and `degraded_slices` arrays.
- Why: A single cell can carry two orthogonal caveats about different vendors simultaneously; collapsing to one hides information.

### ADR-0011: Orchestrator + persistence layer is sole `cost_fact` writer; pool-compute modules return records, never persist directly (status: accepted)
- Decision: Wire `storage_shared_infra.py` and `data_pipeline.py` into the orchestrator as real producers (replacing placeholder stubs); pool-compute modules return records only and never issue their own writes to `cost_fact`.
- Why: Fixes two live defects — three categories shipping permanently Blocked due to being unwired, and a risk of divergent upsert logic between two independent write paths.

### ADR-0012: A zero proxy-pool denominator against a nonzero bill stays Computed-$0.00 for v1, knowingly accepted (status: accepted)
- Decision: When a manual bill is present/nonzero but every measurable org's proxy metric is genuinely zero, the pool still allocates Computed `$0.00` to every org (as already shipped), rather than switching to Blocked.
- Why: Sponsor knowingly accepted the existing behavior rather than add Blocked-pool complexity before knowing how often the edge case occurs; flagged for next-sprint reconsideration.

### ADR-0013: HubSpot spend-share is legitimately Blocked/pool_degraded-heavy at launch, by design (status: accepted)
- Decision: An org with any non-`computed` upstream category (llm/infra_storage/infra_shared/data_pipeline) is unmeasurable for the HubSpot pool and its slice is Blocked with siblings `pool_degraded`; allocating on a partial upstream total is explicitly out of scope for v1.
- Why: Records the sponsor's confirmation that heavy HubSpot blocking at launch (driven by sparse data-pipeline signal and unmapped warehouse schemas) is expected/honest, not a defect.

### ADR-0014: An LLM session resolving to an excluded org (65/780) is dropped entirely, never folded into unattributed spend (status: accepted)
- Decision: LLM sessions resolving to excluded orgs 65/780 are dropped from all LLM accounting entirely — not counted toward those orgs' totals, and not counted toward the unattributed bucket either.
- Why: Folding them into "unattributed" would misrepresent genuine attribution failure with identifiable-but-excluded spend.

### ADR-0015: ADR-0012's accepted zero-measured-pool/nonzero-bill exception stays unexposed via API/UI in v1 (status: accepted)
- Decision: No new API/UI field exposes the raw bill total or measured pool total for ADR-0012's exception case; it remains documented only in the ADR and spec.
- Why: Keeps v1's API/allocation-rules contract simple; the exception is expected to be rare.

### ADR-0016: A whole-run (not per-cell) failure renders as an explicit "last run failed" state, never blank or a stale "succeeded" (status: accepted)
- Decision: When `job_run.status` is `failed`, the job-status UI/API shows an explicit "Last run failed at `<timestamp>`" and points to the gaps view — never a blank field or a stale prior success timestamp.
- Why: Forced directly by already-accepted honesty (G2) and job-status (R12) principles; no genuine alternative reading existed.
- Supersedes/superseded by: Extended by ADR-0018 §4 (zombie-run reaper) and ADR-0019 (compare-and-set) for the `running` state.

### ADR-0017: On-demand refresh (R13) executes out-of-band on the worker, never inline in the HTTP request (status: accepted)
- Decision: `POST /api/refresh` dispatches to the always-on worker and returns `202` immediately (`accepted`/`skipped_concurrent`/`rate_limited`), never awaiting completion; the single-flight lock is held by the worker-side run, not the request connection.
- Why: A run can take hours (Notion crawl); inline execution would guarantee HTTP timeouts, orphan the advisory lock, and amplify the unauthenticated-refresh DoS surface.

### ADR-0018: Web and worker are co-located in one always-on process; on-demand refresh dispatches to an in-process background executor, not a DB queue (status: accepted)
- Decision: v1 runs as a single always-on process hosting both FastAPI and APScheduler; `POST /api/refresh` submits to an in-process executor (no `queued` job_run state, no DB-poll loop); the scheduler is a singleton requiring single-worker deployment; a zombie-`running` reaper reconciles crashed runs older than `MAX_RUN_AGE` to `failed`.
- Why: Completes the dispatch mechanism ADR-0017 deliberately left open, choosing the lowest-rework realization for v1's low-traffic, single-replica profile.
- Supersedes/superseded by: Extended by ADR-0019 (reaper/completion race coordination).

### ADR-0019: The zombie-run reaper and a live run's terminal write must coordinate: `finish_job_run` is a compare-and-set (status: accepted)
- Decision: `finish_job_run`'s UPDATE is guarded by `WHERE status='running'` so a reaped run's later completion is a no-op and can never resurrect a `failed` status; the reaper's UPDATE is likewise a compare-and-set; first terminal writer wins.
- Why: The previously-unconditional UPDATE could let a slow-but-alive run overwrite the reaper's "failed" verdict back to "succeeded," flapping status.

### ADR-0020: The read-API date-range contract is month-granular and period-aligned (status: accepted)
- Decision: `GET /api/costs` endpoints accept whole-month `from_period`/`to_period` (`YYYY-MM`), snap a supplied day to its enclosing month, return explicit `400` on invalid ranges (never a silent empty/$0 `200`), and compute period-over-period delta month-over-month using ADR-0007's non-numeric delta states.
- Why: Neither ADR-0003 nor the spec defined the read-API contract itself, and an invented-per-developer contract would be a hard-to-reverse, precedent-setting surface.
- Supersedes/superseded by: Complicated (not reversed) by ADR-0031's mixed daily/monthly grain — read-side reconciliation is flagged as an unresolved follow-on.

### ADR-0021: Prior/closed periods need an explicit recompute surface (status: accepted)
- Decision: Each scheduled run additionally re-runs a trailing window (`RECOMPUTE_BACKFILL_MONTHS`, recommend 2) of closed months so late-arriving bills self-heal automatically; `POST /api/refresh` accepts an optional bounded `period` parameter, rejecting out-of-window periods with `400`.
- Why: The shipped scheduler/`trigger_now` hard-coded `current_period()`, so ADR-0003's "recompute prior months when targeted" had no real execution surface, leaving stale Blocked reasons permanently.
- Supersedes/superseded by: Its `MAX_RUN_AGE` consequence is corrected by ADR-0023; window is partially superseded (day-scale) by ADR-0031 for four categories.

### ADR-0022: A run's target period is a single source of truth threaded into both `job_run.period` and record production (status: accepted)
- Decision: `enqueue_run` builds its producer from the resolved period (not a pre-bound zero-arg closure) so `job_run.period` and every produced record's period are guaranteed identical; the invariant is asserted at write time, not assumed.
- Why: The shipped code let `job_run.period` and the producer's baked-in period diverge, which would have made ADR-0021's fix write a "succeeded" job for month M while `cost_fact` for M stayed untouched.

### ADR-0023: A scheduled trailing-window tick is N single-period runs executed under one continuously-held lock (status: accepted)
- Decision: The trailing window is realized as N separate single-period `job_run` rows (oldest→newest, ending with the current month), all under one sweep-level-held advisory lock; `GET /api/job-status` shows the newest `job_run`; `MAX_RUN_AGE` reverts to single-month sizing.
- Why: ADR-0021 (multi-month run) and ADR-0022 (exactly one period per run) contradicted each other as decomposed; only N single-period runs satisfies both.
- Supersedes/superseded by: Corrects ADR-0021's stated `MAX_RUN_AGE` consequence (not its decision); partially superseded (day grain) by ADR-0031 for four categories.

### ADR-0024: F2 (Sonic connection) is verified against the dev host for v1 development; literal named-production verification deferred to V4 (status: accepted)
- Decision: F2's acceptance criterion is amended to verify read-only/timeout/write-rejection against whatever host `SONIC_DATABASE_URL` actually resolves to (currently dev); verification against the literal named production instance is deferred to V4.
- Why: Sponsor preferred avoiding production exposure during active unattended multi-agent development until the db-safety-auditor safety stack was proven.

### ADR-0025: A wholly-failed backfill run for a closed month has no dashboard-visible signal in v1 (status: accepted)
- Decision: Accepted as a documented v1 limitation — no run-history view, no backfill-failure signal, no gaps-view staleness marker ships in v1; a cell's Blocked reason may go stale after a failed backfill with no visible indication.
- Why: No accepted ADR/spec requirement establishes a run-history surface in v1; same posture as ADR-0012's knowingly-accepted gap.

### ADR-0026: `poc_org_cost_allocation.py` stays unmodified, intentionally outside the enforced single-entry-point Sonic connection (status: accepted)
- Decision: The "single entry point" guarantee (constitution rule 6) applies only to the automated/production code path; `poc_org_cost_allocation.py` is explicitly and permanently excluded as a standalone, human-operated CLI never invoked by the automated system.
- Why: The file's role was already settled before F2 existed; refactoring it would be unrequested rework of a deliberately separate manual tool.

### ADR-0027: R5 exclusion matches by domain, not hardcoded org ID; exact in-scope org-count verification deferred to V4 (status: accepted)
- Decision: `R5_EXCLUDED_ORG_IDS` (numeric, prod-specific) becomes domain-based matching (`R5_EXCLUDED_DOMAINS = {"trypropelai","propelbz"}`); exact in-scope org-count verification (spec's "13 orgs") deferred to V4; synthetic E2E-test orgs on the dev host are not specially filtered.
- Why: The hardcoded numeric IDs 65/780 matched zero rows on the dev host (independently-assigned serial IDs), making R5 exclusion a complete no-op there.

### ADR-0028: C12's mid-SWEEP loss clause is untestable until C13 lands — sequencing note, no product tradeoff (status: accepted)
- Decision: C12 ships its mid-run clause and a reusable `release_recompute_lock_swallowing_errors` primitive in full now; its mid-sweep integration test is added as an explicit skipped test naming C13 as the blocker, rather than silently dropped or falsely claimed done.
- Why: C13's sweep loop (which the mid-sweep test needs to attach to) doesn't exist yet, and tasks.md's dependency graph doesn't force C13 before C12.

### ADR-0029: View-route JSON shape is inconsistent across W5-W9 (shell-envelope vs. bare); accepted as-is, pinned going forward (status: accepted)
- Decision: The five already-built views (W5-W7 shell-envelope; W8-W9 bare) are not retrofitted to match each other; all new view-route work (W10+) must use the bare, `/api/*`-identical shape.
- Why: No acceptance criteria for W5-W9 mandate a specific envelope shape, so retrofitting would be pure rework with zero functional benefit.

### ADR-0030: Azure-only carve-out of the rejected live-billing non-goal, and pool_degraded extends to an incomplete (Azure-sourced) pool numerator (status: accepted)
- Decision: `infra_storage`/`infra_shared`/`data_pipeline` are now sourced live from Azure via a rewritten POC pricing resources from Azure Monitor usage × Retail Prices API (labeling each line `computed`/`approximate`/`assumed`/`unavailable`); `pool_degraded` extends to mark all in-scope orgs when the Azure bill total excludes any `unavailable` line; a $0 total caused solely by unavailable lines stays Computed-$0.00 with `pool_degraded=true`, never Blocked or silently $0.
- Why: Azure Cost Management's Query API is confirmed dead for this subscription's offer type, but the Monitor-usage × Retail-Prices substitute became viable where none existed before; carve-out is Azure-only, no precedent for Fathom/Notion/HubSpot.

### ADR-0031: Daily grain for llm/infra_storage/infra_shared/data_pipeline partially supersedes ADR-0003/0022/0023; vendor_saas stays monthly; scheduler runs two concurrent grains under one lock (status: accepted)
- Decision: `cost_fact.period` becomes a calendar day for `llm`/`infra_storage`/`infra_shared`/`data_pipeline` (`vendor_saas` stays monthly, unchanged); `job_run` gains a `grain` column (day/month); each tick runs a daily sweep then the monthly `vendor_saas` sweep, both under one continuously-held lock; job-status becomes grain-aware; `MAX_RUN_AGE` and the trailing-window constant are split per grain.
- Why: Spec 003 required daily granularity for four categories while the sponsor kept `vendor_saas` on monthly grain indefinitely, forcing a dual-cadence scheduler the original single-grain design couldn't express.
- Supersedes/superseded by: Partially supersedes ADR-0003, ADR-0022, and ADR-0023 (four categories only; those ADRs remain in force for `vendor_saas`).

### ADR-0032: LLM cost = OpenAI/Anthropic Admin Cost API real total (numerator), split across orgs by Langfuse per-vendor session share (proxy) (status: accepted, with hard unresolved build-gate OQ-A2)
- Decision: Each vendor's (OpenAI/Anthropic) Admin Cost API per-day total becomes the real dollar numerator for `llm`; Langfuse becomes the per-vendor proxy splitter (no longer the dollar source of record); each vendor's slice blocks independently on API unreachability; Langfuse-absent blocks every vendor's slice for the day rather than silently even-splitting.
- Why: Langfuse's `sum(totalCost)` is only an internal estimate, while each vendor's own Admin API gives an authoritative billed figure; mirrors ADR-0030's real-numerator/proxy-denominator pattern.
- Note: Build-gated on OQ-A2 — a live Langfuse probe must confirm `(sessionId × model)` grouping is queryable before the per-vendor split (R11) can be built; if the probe fails, escalate to sponsor rather than silently degrade to a less accurate split.

### ADR-0033: LLM per-vendor split reuses/generalizes cost_fact.vendor_slice; per-model breakdown goes in a new llm_model_cost_line detail table (status: accepted)
- Decision: `llm` rows become per-vendor-sliced via a generalized `vendor_slice` (openai/anthropic), reusing `vendor_saas`'s slice/index/upsert/composite-cell machinery; per-model breakdown lives in a new `llm_model_cost_line` table (keyed by period/vendor/model, not per-org); `unattributed_llm` gains a `vendor` column; the month-start CHECK is relaxed by grain across four schema sites plus the Python mirror, in one forward-only migration.
- Why: Model is unbounded/free-text and can't fit a CHECK-constrained enum like `vendor_slice`; reusing `vendor_slice` for vendor-level split inherits SC2 coverage and composite-cell rendering for free.
- Supersedes/superseded by: Partially supersedes ADR-0003's month-start CHECK (schema level) for the four daily categories.
