# Sonic Cost Monitoring — Cross-Cutting System / Data Pipeline Test Cases

This document covers the plumbing that ties Sonic Cost Monitoring together as
a system: the compute orchestrator's sequencing (`app/compute/orchestrator.py`,
`app/compute/data_pipeline.py`), the job scheduler and its concurrency
guarantees (`worker/scheduler.py`), rate limiting against vendor and
on-demand-refresh traffic (`worker/rate_limit.py`), the read-only Sonic
warehouse connection and worker configuration (`worker/db/sonic.py`,
`worker/config.py`, `sonic_source_adapters.py`), the app's own datastore
migrations (`app/db/migrate.py`, `app/db/migrations/`), the post-run
verification cross-checks (`app/verification/org_warehouse_verification.py`,
`app/verification/sc2_coverage.py`), and configuration/credential handling
across the worker and web tiers. It exercises the full path — vendor
API/warehouse ingestion, through compute and allocation, through persistence,
through to what the API layer serves — at a system level.

This document does **not** re-test per-vendor cost computation correctness in
isolation (e.g. the exact row-count-share formula, LLM per-model math, or
vendor_saas pool arithmetic) — that is the backend compute/persistence
document's job. It also does not re-test page rendering, dashboard layout, or
UI component behavior — that is the frontend document's job. This document's
job is to prove how the pieces work together, and to give real weight to the
safety-critical invariants that hold the whole system honest: that Sonic is
reachable only read-only from every code path, that only one refresh run can
ever be in flight at a time, that migrations are safe to re-run, and that the
pipeline degrades honestly rather than crashing or fabricating data when a
vendor credential or vendor API call is missing or fails mid-run.

## Smoke Tests

**SYS-S-001 — Scheduler starts and registers its cadence job without error** (Priority: P0)
- Preconditions: A `RecomputeScheduler` is constructed with a valid (even if fake/injected) `produce_records_factory` and connection factory.
- Steps: 1. Call `start()` on the scheduler. 2. Inspect the underlying job registry for the recompute job ID. 3. Read `next_run_time`.
- Expected Result: The scheduler starts without raising, registers exactly one job on a 6-hour interval trigger with `max_instances=1`, and `next_run_time` reports a future time. No exception propagates and no Sonic connection is required just to start the timer.

**SYS-S-002 — Manual on-demand refresh trigger completes without error** (Priority: P0)
- Preconditions: A scheduler is constructed with a fake `produce_records_factory` that returns an empty record list, pointed at a real (test/local) app-owned datastore connection.
- Steps: 1. Call `trigger_now(triggered_by="smoke-test")`. 2. Inspect the returned outcome.
- Expected Result: The call returns synchronously with `EnqueueOutcome(status="completed")` (or a defined non-crash status), a `job_run` row exists for the run, and no unhandled exception is raised.

**SYS-S-003 — Migrations apply cleanly on a fresh datastore** (Priority: P0)
- Preconditions: A brand-new, empty Postgres database with no `schema_migrations` table.
- Steps: 1. Run `app/db/migrate.py`'s `run_migrations()` against the fresh DSN. 2. Inspect the resulting schema.
- Expected Result: Every non-held-out migration file (`0001` through the latest, excluding `0007_login_session.sql`/`0008_finops_role_grant.sql`) applies in filename order without error, `schema_migrations` records each applied filename, and core tables (`cost_fact`, `job_run`, `manual_bill_total`, `org_warehouse_map`, `unattributed_llm`, `allocation_rule`) exist afterward.

**SYS-S-004 — Sonic connection opens read-only without error** (Priority: P0)
- Preconditions: A valid `SONIC_DATABASE_URL` (or a local test double standing in for it) is configured.
- Steps: 1. Call `sonic_connection()` as a context manager. 2. Run a trivial `SELECT 1`. 3. Exit the context.
- Expected Result: The connection opens, `conn.readonly` reports `True`, the `SELECT` succeeds, and the connection is closed cleanly on exit with no leaked handle.

**SYS-S-005 — Orchestrator produces a complete batch for one period without error** (Priority: P0)
- Preconditions: `build_default_cells`/`run_orchestrator` are called with a valid in-scope org list, a period, and fake/injected producers for every category (no live vendor credentials required).
- Steps: 1. Call `run_orchestrator(...)`. 2. Inspect the returned `OrchestratorResult`.
- Expected Result: The call returns without raising, `records` contains exactly one row per declared (org, cost_type, vendor_slice) cell, and every row is either `state="computed"` or `state="blocked"` — never a partial or malformed batch.

**SYS-S-006 — On-demand dispatch returns immediately without blocking** (Priority: P1)
- Preconditions: A scheduler instance with its dispatch executor available and a `NoRateLimiter` in effect.
- Steps: 1. Call `dispatch_refresh(triggered_by="smoke-test")`. 2. Measure how quickly the call returns relative to the underlying run's actual duration.
- Expected Result: `dispatch_refresh` returns a `DispatchOutcome(status="dispatched", ...)` immediately (does not block on the run finishing), and the returned `future` eventually resolves to a completed `EnqueueOutcome`.

**SYS-S-007 — Worker config loads required settings without error when present** (Priority: P1)
- Preconditions: `SONIC_DATABASE_URL` and `APP_DATABASE_URL` are set (via env or `.env`).
- Steps: 1. Call `get_sonic_dsn()`. 2. Call `get_statement_timeout_ms()`.
- Expected Result: Both calls return valid values (a DSN string plus replica flag, and a positive integer timeout) without raising.

**SYS-S-008 — Scheduler shutdown stops cleanly** (Priority: P1)
- Preconditions: A scheduler that has been `start()`-ed and has an active dispatch executor.
- Steps: 1. Call `shutdown(wait=True)`.
- Expected Result: Both the APScheduler cadence timer and the dispatch executor stop without raising, including when `start()` was never called at all (dispatch-only usage).

**SYS-S-009 — SC2 coverage verification runs without error against a migrated datastore** (Priority: P1)
- Preconditions: A migrated app-owned datastore with at least one period's `cost_fact` rows present (from a prior orchestrated run or a smoke fixture).
- Steps: 1. Call `run_sc2_coverage_query(conn, in_scope_org_ids=..., period=...)`.
- Expected Result: The call executes the coverage SQL and returns an `SC2CoverageReport` without raising, regardless of whether the report ultimately passes or fails.

## Unit Tests

**SYS-U-001 — Singleton guard: a second lock acquisition attempt fails while the first is held** (Priority: P0)
- Preconditions: Two separate connections to the app-owned datastore.
- Steps: 1. Call `try_acquire_recompute_lock(conn_a)` and confirm it returns `True`. 2. Call `try_acquire_recompute_lock(conn_b)` on the second connection while the first is still held.
- Expected Result: The second call returns `False` — the advisory lock is genuinely exclusive at the database level, not just within one process's memory.

**SYS-U-002 — enqueue_run resolves to skipped_concurrent without touching job_run when the lock is busy** (Priority: P0)
- Preconditions: The recompute advisory lock is already held by a separate connection.
- Steps: 1. Call `enqueue_run(trigger="manual", ...)` while the lock is held. 2. Inspect the returned outcome and the `job_run` table.
- Expected Result: `enqueue_run` returns `EnqueueOutcome(status="skipped_concurrent")` immediately, and no new `job_run` or `cost_fact` row is written for this call.

**SYS-U-003 — release_recompute_lock_swallowing_errors swallows and logs instead of propagating** (Priority: P1)
- Preconditions: A connection whose lock-release call is forced to fail (e.g. an already-closed/dead connection).
- Steps: 1. Call `release_recompute_lock_swallowing_errors(conn, context="test")`.
- Expected Result: No exception propagates out of the call; the failure is logged instead, so a release failure can never mask or replace an already-decided run outcome in the caller's `finally` block.

**SYS-U-004 — A healthy lock release actually releases the lock** (Priority: P1)
- Preconditions: A connection currently holding the recompute advisory lock.
- Steps: 1. Call `release_recompute_lock_swallowing_errors(conn, context="test")`. 2. From a second connection, attempt `try_acquire_recompute_lock`.
- Expected Result: The second acquisition succeeds — the swallow-and-log wrapper does not itself prevent the release from actually happening on the healthy path.

**SYS-U-005 — Fixed-window rate limiter allows up to max_calls then refuses** (Priority: P0)
- Preconditions: A `FixedWindowRateLimiter` constructed with a small `max_calls` and a window that will not expire during the test.
- Steps: 1. Call `allow(key)` `max_calls` times. 2. Call `allow(key)` one more time within the same window.
- Expected Result: The first `max_calls` calls all return `True`; the call beyond the limit returns `False`.

**SYS-U-006 — Rate limiter allows again once the window expires** (Priority: P1)
- Preconditions: A `FixedWindowRateLimiter` with an injectable clock, already refused for a given key.
- Steps: 1. Exhaust the limiter for `key`. 2. Advance the injected clock past `window_seconds`. 3. Call `allow(key)` again.
- Expected Result: The call after the window has elapsed returns `True` — the limiter is a rolling/expiring window, not a permanent lockout.

**SYS-U-007 — Rate limiter tracks different keys independently** (Priority: P1)
- Preconditions: A `FixedWindowRateLimiter` with `max_calls=1`.
- Steps: 1. Exhaust the limit for `key="refresh"`. 2. Call `allow(key="other")`.
- Expected Result: The second key's call returns `True` — one caller/key being refused never affects another key's own budget.

**SYS-U-008 — Rate limiter rejects invalid construction** (Priority: P2)
- Preconditions: None.
- Steps: 1. Attempt to construct `FixedWindowRateLimiter(max_calls=0, window_seconds=1)`. 2. Attempt to construct one with `window_seconds=0`.
- Expected Result: Both constructions raise a `ValueError` rather than silently producing a limiter that never limits or divides by zero later.

**SYS-U-009 — NoRateLimiter always allows** (Priority: P2)
- Preconditions: A `NoRateLimiter` instance (the scheduler's default when no limiter is configured).
- Steps: 1. Call `allow(key)` many times in a tight loop for the same key.
- Expected Result: Every call returns `True` — this is the deliberate no-op default for callers with no unauthenticated HTTP exposure yet.

**SYS-U-010 — get_sonic_dsn prefers the replica DSN when both are configured** (Priority: P1)
- Preconditions: Both `SONIC_DATABASE_REPLICA_URL` and `SONIC_DATABASE_URL` are set to distinct values.
- Steps: 1. Call `get_sonic_dsn()`.
- Expected Result: The returned DSN matches the replica value and the returned `is_replica` flag is `True`.

**SYS-U-011 — get_sonic_dsn raises a clear error when neither DSN is configured** (Priority: P0)
- Preconditions: Neither `SONIC_DATABASE_REPLICA_URL` nor `SONIC_DATABASE_URL` is set.
- Steps: 1. Call `get_sonic_dsn()`.
- Expected Result: `MissingSonicCredentialError` is raised, with a message pointing at `.env.example` — never a silently-returned empty/placeholder DSN.

**SYS-U-012 — get_statement_timeout_ms falls back to the default on an invalid override** (Priority: P1)
- Preconditions: `SONIC_STATEMENT_TIMEOUT_MS` set to a non-numeric or non-positive value.
- Steps: 1. Call `get_statement_timeout_ms()`.
- Expected Result: The function returns the built-in default (30000ms) rather than 0/negative — Sonic reads must always carry some bound.

**SYS-U-013 — get_recompute_backfill_months rejects a negative override** (Priority: P1)
- Preconditions: `RECOMPUTE_BACKFILL_MONTHS` set to a negative integer.
- Steps: 1. Call `get_recompute_backfill_months()`.
- Expected Result: The function falls back to the default width (2) rather than producing a nonsensical negative-width sweep window; `0` (a valid degenerate override) is still honored as-is in a separate case.

**SYS-U-014 — Missing OpenAI and Anthropic Admin keys raise independently of each other** (Priority: P1)
- Preconditions: Only `OPENAI_ADMIN_API_KEY` is unset; `ANTHROPIC_ADMIN_API_KEY` is set (and vice versa in a second case).
- Steps: 1. Call `get_openai_admin_api_key()`. 2. Call `get_anthropic_admin_api_key()`.
- Expected Result: The missing key's getter raises `MissingLLMAdminCredentialError`; the present key's getter still returns its real value — one vendor's missing credential never blocks resolution of the other's.

**SYS-U-015 — A single migration's raw SQL is idempotent when re-run directly** (Priority: P0)
- Preconditions: A datastore with an already-applied migration (e.g. the daily-grain migration) whose schema state has been captured.
- Steps: 1. Re-execute that migration file's raw SQL a second time against the same database, outside of the `schema_migrations` bookkeeping. 2. Compare schema state before and after.
- Expected Result: The second execution is a no-op with respect to schema shape and existing data — no error, no duplicate constraint, no data loss — because the migration is written with `IF NOT EXISTS`/`IF EXISTS`-style guards.

**SYS-U-016 — sweep_periods returns an oldest-to-newest window of the correct width, ending on the current month** (Priority: P1)
- Preconditions: A fixed "today" and an explicit `backfill_months` value (e.g. 2).
- Steps: 1. Call `sweep_periods(today=..., backfill_months=2)`.
- Expected Result: The result is `[current-2, current-1, current]`, in that order — 3 entries, always ending on the current month, never reordered.

**SYS-U-017 — sweep_days mirrors sweep_periods at day grain** (Priority: P1)
- Preconditions: A fixed "today" and an explicit `backfill_days` value (e.g. 2).
- Steps: 1. Call `sweep_days(today=..., backfill_days=2)`.
- Expected Result: The result is `[today-2, today-1, today]`, oldest to newest, ending on today.

**SYS-U-018 — validate_period_within_window / validate_day_within_window reject an out-of-window value** (Priority: P1)
- Preconditions: A period/day older than the trailing backfill window, and one inside it.
- Steps: 1. Call the validator with the too-old value. 2. Call it with an in-window value.
- Expected Result: The out-of-window call raises `PeriodOutsideWindowError`; the in-window call returns normally (no exception) — the same shared window definition the sweep itself uses, so a caller (e.g. a future refresh endpoint) can never independently drift from what the sweep actually covers.

**SYS-U-019 — The orchestrator's coverage invariant raises if a producer silently drops a cell** (Priority: P1)
- Preconditions: A set of `CellSpec`s run through `run_cells`, where one producer's return value is missing an expected (org, cost_type, vendor_slice) row.
- Steps: 1. Call `run_cells(...)` with the incomplete producer.
- Expected Result: An `AssertionError` is raised naming the missing cell(s) — a coverage gap must never silently reach persistence.

**SYS-U-020 — A dead app-datastore connection is detected as "not alive" rather than raising** (Priority: P1)
- Preconditions: A connection object that raises when queried (simulating a lost connection).
- Steps: 1. Call the sweep's internal liveness probe against it.
- Expected Result: The probe returns `False` (treats any probe failure as "dead", the conservative direction) rather than propagating the underlying exception — this is what lets a mid-sweep connection loss be detected cleanly instead of crashing the batch loop.

## Functional Tests

**SYS-F-001 — A scheduled monthly sweep writes one distinct job_run row per period in the trailing window** (Priority: P0)
- Preconditions: A fresh app-owned datastore, `RECOMPUTE_BACKFILL_MONTHS=2`, and a fake producer factory that succeeds for every period.
- Steps: 1. Call `run_sweep(trigger="scheduled", produce_records_factory=..., conn_factory=...)`. 2. Query `job_run`.
- Expected Result: Exactly 3 `job_run` rows exist (current month + 2 backfill months), each with `grain='month'`, each `status='succeeded'`, all under a single advisory-lock hold that was acquired once and released once.

**SYS-F-002 — A daily sweep writes one distinct job_run row per day in its own trailing window** (Priority: P0)
- Preconditions: A fresh app-owned datastore, `DAILY_RECOMPUTE_BACKFILL_DAYS=2`, and a fake day-grain producer factory.
- Steps: 1. Call `run_daily_sweep(trigger="scheduled", ...)`. 2. Query `job_run` filtered to `grain='day'`.
- Expected Result: Exactly 3 `job_run` rows exist, one per day in the window, each `grain='day'`, oldest to newest.

**SYS-F-003 — A dual-cadence scheduled tick runs the daily sweep then the monthly sweep under one lock hold** (Priority: P0)
- Preconditions: A scheduler with distinct `daily_produce_records_factory` and `monthly_produce_records_factory`.
- Steps: 1. Invoke the scheduler's internal scheduled-tick method directly (as the 6-hour timer would). 2. Inspect the returned outcome and `job_run` rows.
- Expected Result: A `DualSweepOutcome(daily=..., monthly=...)` is returned, both halves complete, `job_run` contains both `grain='day'` rows (daily window) and `grain='month'` rows (monthly window), and the advisory lock was held continuously across both halves (a mid-tick refresh attempt made concurrently would see `skipped_concurrent`).

**SYS-F-004 — On-demand day-grain dispatch rejects an out-of-window day before doing any work** (Priority: P1)
- Preconditions: A scheduler with a working dispatch executor; a requested day older than `DAILY_RECOMPUTE_BACKFILL_DAYS`.
- Steps: 1. Call `dispatch_refresh(grain="day", period=<out-of-window day>)`.
- Expected Result: The call raises/returns the out-of-window error synchronously, before any rate-limit check, DB connection, or executor submission occurs.

**SYS-F-005 — On-demand refresh is submitted to a background executor and does not run on the caller's thread** (Priority: P1)
- Preconditions: A scheduler with a slow fake producer (simulating a long-running vendor crawl).
- Steps: 1. Call `dispatch_refresh(...)`. 2. Confirm the call returns before the producer has finished. 3. Await the returned future.
- Expected Result: `dispatch_refresh` returns promptly with `status="dispatched"`; the actual run executes on a background thread and the future later resolves to the real `EnqueueOutcome`.

**SYS-F-006 — A single bad backfilled period does not abort the rest of a healthy-connection sweep** (Priority: P0)
- Preconditions: A sweep window of 3 periods where the fake producer factory raises for the middle (oldest backfill) period only, and the connection otherwise stays healthy.
- Steps: 1. Run `run_sweep(...)`. 2. Inspect `SweepOutcome`.
- Expected Result: The failing period is recorded as `PeriodRunOutcome(status="failed")`; the other two periods (including the current month, last in order) still run and succeed; the overall `SweepOutcome.status` is `"completed_with_period_failures"`, never silently reported as fully clean.

**SYS-F-007 — A genuine mid-sweep connection loss aborts remaining periods and leaves the lock free** (Priority: P0)
- Preconditions: A sweep where the app-owned-datastore connection is killed after the first period's `run_job` call fails.
- Steps: 1. Run `run_sweep(...)` (or the dual-cadence tick) against a connection engineered to die mid-run. 2. Inspect the outcome and attempt to re-acquire the lock afterward.
- Expected Result: `SweepOutcome.status` is `"aborted_mid_sweep"`, no further periods in that window are attempted this tick, and — because the advisory lock auto-releases when the connection closes — a fresh caller can immediately re-acquire it (the failed periods remain inside the next tick's window for self-healing).

**SYS-F-008 — Two concurrent trigger attempts resolve to exactly one completed and one skipped_concurrent** (Priority: P0)
- Preconditions: Two callers (e.g. a scheduled tick and a manual `trigger_now`, or two manual triggers) fire at effectively the same time against the same datastore.
- Steps: 1. Fire both triggers concurrently (e.g. from two threads/processes). 2. Inspect both outcomes and the `job_run` table.
- Expected Result: Exactly one caller's run proceeds and writes its `job_run`/`cost_fact` rows; the other receives `status="skipped_concurrent"` and writes nothing — never two runs writing concurrently, never an unhandled race.

**SYS-F-009 — A late-arriving manual bill total flips a previously blocked cell to computed on the next sweep** (Priority: P1)
- Preconditions: A prior sweep left a `vendor_saas`/pool cell for a closed month `blocked` because no manual bill total had been entered yet; a manual bill total for that month is now supplied.
- Steps: 1. Enter the manual bill total for the closed month. 2. Run the next scheduled sweep (which re-targets that month via the trailing backfill window). 3. Query `cost_fact` for that org/period/cost_type.
- Expected Result: The cell flips from `state='blocked'` to `state='computed'` in place — no duplicate row is created, and the fix is picked up automatically by the next tick's backfill pass, with no manual re-trigger required.

**SYS-F-010 — Re-running the same period twice does not duplicate or drift cost_fact rows** (Priority: P0)
- Preconditions: A period that has already been run once, producing a mix of computed and blocked cells.
- Steps: 1. Re-run the same period through the sweep/`run_job` path with unchanged upstream inputs. 2. Compare `cost_fact` row counts and values before and after.
- Expected Result: Row count for that period is unchanged (no growth); computed cells stay computed with the same figures, blocked cells stay blocked with the same reasons — the upsert path is a true idempotent update, not an appender.

**SYS-F-011 — A missing vendor credential degrades that vendor's cells to Blocked while every other category still computes** (Priority: P0)
- Preconditions: An orchestrated run where, e.g., `FATHOM_API_KEY` is absent but every other vendor's credentials/sources are present and healthy.
- Steps: 1. Run `run_orchestrator(...)` with the Fathom source omitted/misconfigured. 2. Inspect the resulting records.
- Expected Result: Only the Fathom-owned vendor_saas slice is `state='blocked'` with a reason naming the missing credential; Notion/HubSpot/customer_io slices and every other category (llm, infra_storage, infra_shared, data_pipeline) compute normally for the same run.

**SYS-F-012 — A missing Azure credential blocks only the three Azure-fed categories, not llm or vendor_saas** (Priority: P1)
- Preconditions: An orchestrated run where `AZURE_SUBSCRIPTION_ID` is unset (or the Azure provider raises at report time) but LLM/vendor_saas credentials are present.
- Steps: 1. Run `run_orchestrator(...)` with a real (but unconfigured) Azure provider wired in. 2. Inspect the resulting records.
- Expected Result: `infra_storage`, `infra_shared`, and `data_pipeline` cells Block with a credential/report-failure reason for every in-scope org; `llm` and `vendor_saas` cells compute or block independently, entirely unaffected by the Azure failure.

**SYS-F-013 — org_warehouse_verification classifies an org with no real warehouse as a no-schema state, not a fabricated zero** (Priority: P1)
- Preconditions: A candidate schema name that either does not exist in `pg_namespace`, exists but has zero tables, or has a contradicting `org_id` backlink.
- Steps: 1. Call `verify_org` with each of the three scenarios' facts. 2. Inspect the returned `VerifiedMapping`.
- Expected Result: In all three cases, `warehouse_schema` is `None` with a distinct, human-readable evidence string — never silently treated as a real, empty (0-byte/0-row) warehouse that would let downstream pool computations compute a fabricated $0.00 for that org.

## Integration Tests

**SYS-I-001 — Sonic read-only invariant: INSERT fails even when the underlying role has write grants** (Priority: P0)
- Preconditions: A Postgres double (or Sonic itself) whose role technically has INSERT/UPDATE/DDL grants, standing in for a possible Sonic misconfiguration.
- Steps: 1. Open a connection via `sonic_connection()`/`open_sonic_connection()`. 2. Attempt an `INSERT`. 3. Attempt an `UPDATE`. 4. Attempt a `CREATE TABLE`.
- Expected Result: All three attempts fail with `psycopg2.errors.ReadOnlySqlTransaction`, and a subsequent independent check confirms nothing was actually written — the module's own `conn.set_session(readonly=True)` call is a real, defense-in-depth control, not merely reliant on the DSN role's grants being correctly configured.

**SYS-I-002 — Sonic statement_timeout bounds every read, protecting Sonic prod from a runaway query** (Priority: P0)
- Preconditions: `SONIC_STATEMENT_TIMEOUT_MS` set to a small value (e.g. 200ms).
- Steps: 1. Open a Sonic connection. 2. Run a query engineered to exceed that timeout (e.g. `pg_sleep`).
- Expected Result: The query is canceled with `psycopg2.errors.QueryCanceled` — no orchestrated job can ever hang indefinitely against Sonic prod or hold a lock there past the configured bound.

**SYS-I-003 — Static verification: no orchestrated code path issues a write/DDL statement against Sonic** (Priority: P0)
- Preconditions: The full source tree for `worker/scheduler.py`, `worker/rate_limit.py`, `worker/db/sonic.py`, `sonic_source_adapters.py`, and `app/compute/orchestrator.py`.
- Steps: 1. Search every SQL string literal issued against a Sonic-backed connection/cursor across these modules. 2. Classify each statement.
- Expected Result: Every SQL statement reachable from any orchestrated job that targets Sonic is a `SELECT` (or a read-only introspection query); zero `INSERT`/`UPDATE`/`DELETE`/`CREATE`/`ALTER`/`DROP` statements are reachable against the Sonic connection from any code path a scheduled or on-demand refresh can trigger. `worker/scheduler.py` and `worker/rate_limit.py` additionally contain no reference to Sonic's `cron`/`pg_cron` schema at all — the scheduling mechanism itself never touches Sonic prod, on-schedule or on-demand.

**SYS-I-004 — A full refresh cycle never mutates Sonic even though it writes freely to the app-owned datastore** (Priority: P0)
- Preconditions: A complete, real (or realistically faked) refresh run — Sonic ingestion, vendor API calls, orchestrator compute, persistence — pointed at a disposable Sonic-shaped double and a real app-owned test datastore.
- Steps: 1. Snapshot the Sonic double's data before the run. 2. Execute one full scheduled-equivalent refresh run end to end. 3. Snapshot the Sonic double's data after the run. 4. Inspect the app-owned datastore.
- Expected Result: The Sonic double's data is byte-for-byte unchanged before and after; the app-owned datastore gained new/updated `job_run` and `cost_fact` rows for the run's period. The read-only warehouse invariant holds not just per-statement (SYS-I-001) but across an entire, realistic end-to-end run.

**SYS-I-005 — Credentials used to reach Sonic are provisioned and asserted read-only, not merely well-behaved** (Priority: P0)
- Preconditions: The configured Sonic DSN/role as documented in `.env.example` and `worker/db/sonic.py`'s own module docstring.
- Steps: 1. Confirm the module's own defense-in-depth layering: (a) the DSN's role is expected to be read-only as a deploy precondition, (b) the session is additionally forced read-only in code, (c) a bounded statement_timeout is always applied. 2. Re-run SYS-I-001 against a role that is deliberately over-permissioned.
- Expected Result: Even if layer (a) — the Sonic-side role provisioning — is misconfigured, layers (b) and (c) still independently prevent a write and bound every read. The safety property does not rest on a single point of trust.

**SYS-I-006 — Singleton scheduler guard: no two genuinely concurrent runs ever write job_run/cost_fact at once** (Priority: P0)
- Preconditions: Multiple callers (simulating a scheduled tick colliding with an on-demand dispatch, or two on-demand dispatches racing) against the same app-owned datastore and the same advisory-lock key.
- Steps: 1. Launch several enqueue/dispatch calls at effectively the same instant. 2. Inspect all outcomes and the full `job_run` history for the period.
- Expected Result: Exactly one caller's run proceeds to completion per contended window; every other concurrent caller resolves cleanly to `skipped_concurrent` with no `job_run`/`cost_fact` write attempted — proven under genuine concurrency (multiple threads/connections), not just sequential calls.

**SYS-I-007 — Rate limiting protects the on-demand dispatch path from being spammed** (Priority: P1)
- Preconditions: A scheduler with a real `FixedWindowRateLimiter` wired in as `dispatch_rate_limiter` (mirroring how a production web-facing refresh endpoint would configure it).
- Steps: 1. Call `dispatch_refresh(...)` repeatedly, exceeding `max_calls` within `window_seconds`. 2. Inspect the outcomes and whether any DB/executor work happened for the refused calls.
- Expected Result: Calls beyond the configured limit return `DispatchOutcome(status="rate_limited")` with no connection opened, no advisory-lock attempt, and no executor submission — the rate limiter is a genuine second, independent control layered on top of the advisory-lock single-flight guard, not a replacement for it.

**SYS-I-008 — Migration idempotency holds for the whole suite, not just one file** (Priority: P0)
- Preconditions: A fresh datastore.
- Steps: 1. Run `run_migrations()` once; record the resulting schema and `schema_migrations` contents. 2. Run `run_migrations()` again against the same datastore. 3. Compare before/after.
- Expected Result: The second run applies zero new migrations (returns an empty "newly applied" list), the schema is unchanged, and no error occurs — re-running the full migration suite is always safe.

**SYS-I-009 — Held-out migrations stay out of the live schema unless explicitly opted in** (Priority: P1)
- Preconditions: A fresh datastore migrated with default settings (no `--include-held-out`).
- Steps: 1. Run `run_migrations()` with defaults. 2. Inspect `schema_migrations` and the live schema for the deferred-auth tables (`login_session`, `finops_role_grant`).
- Expected Result: `0007_login_session.sql`/`0008_finops_role_grant.sql` are absent from `schema_migrations` and their tables do not exist in the live schema — confirming the v1 schema boundary is enforced by the runner, not just by convention.

**SYS-I-010 — Langfuse credential fallback degrades gracefully instead of crashing the pipeline** (Priority: P0)
- Preconditions: `LANGFUSE_HOST`/`LANGFUSE_PUBLIC_KEY` are set but `LANGFUSE_SECRET_KEY` is empty; every other vendor credential is present.
- Steps: 1. Build the production `produce_records` factory (`_production_produce_records_factory`) with this credential state. 2. Run it through a full orchestrated pass.
- Expected Result: Construction does not raise; the LLM category's `llm` cells Block with an honest "credential not fully set" reason for the affected vendor, while every other category and vendor proceeds normally for the same run — this is the exact real regression this project shipped a fix and a permanent test for, and it must remain true as an integration-level guarantee, not just a unit-level one.

**SYS-I-011 — A vendor API call failing mid-pipeline is isolated to its own cells, not the whole run** (Priority: P0)
- Preconditions: An orchestrated run where one org's source call (e.g. Notion) is forced to raise mid-run, while every other org/category/vendor succeeds.
- Steps: 1. Run the full orchestrator pass with the forced failure injected. 2. Inspect the resulting `OrchestratorResult` and the persisted `cost_fact` rows.
- Expected Result: Only the affected org's owned cells for that vendor Block, with the real exception type/message captured in the blocked reason and in `cell_errors`; every other org and every other category's cells for the same run compute normally, and the run still completes and writes a `job_run` row with `status='succeeded'` (or an honest partial-failure status), never crashing the whole run over one vendor's isolated failure.

**SYS-I-012 — The stale-run reaper reconciles an orphaned "running" job_run so pipeline health is never masked** (Priority: P1)
- Preconditions: A `job_run` row artificially left in `status='running'` past the configured max-age bound (simulating a crashed worker process that never reached its own terminal write).
- Steps: 1. Trigger a new run (which calls the reaper at startup) or otherwise invoke `reap_stale_running_runs`. 2. Inspect the stale row afterward.
- Expected Result: The stale row is reconciled to `status='failed'` with a "presumed crashed" reason; a row that is merely fresh (within the age bound) or that finished cleanly moments earlier is never falsely reaped — and this reap happens automatically as part of the normal run-startup path, requiring no manual intervention.

**SYS-I-013 — SC2 coverage verification proves complete, non-fabricated coverage after a real orchestrated run** (Priority: P0)
- Preconditions: A migrated app-owned datastore that has just completed one full orchestrated run for a period, covering every in-scope org and category.
- Steps: 1. Run `run_sc2_coverage_query` for that period against the real in-scope org list. 2. Inspect the resulting `SC2CoverageReport`.
- Expected Result: `ac1_passed` is true (every expected org × cost_type × vendor_slice cell present exactly once, no duplicates, no unexpected cells, no `$0.00` row that isn't `state='computed'`) and `ac2_passed` is true (zero rows exist for any R5-excluded org) — confirming the orchestrator's in-memory coverage invariant (SYS-U-019) actually held all the way through persistence, not just in memory.

**SYS-I-014 — End-to-end: ingested/computed data actually reaches the API-facing read path** (Priority: P0)
- Preconditions: A full orchestrated run has completed and persisted `cost_fact`/`job_run` rows for a period.
- Steps: 1. Read that period's data back through the app's own read layer (e.g. the job-status/costs read path that the web tier serves from). 2. Compare against what was persisted by the orchestrated run.
- Expected Result: The values, states, and blocked reasons read back match exactly what the compute/persistence layer wrote — proving the full path (Sonic/vendor ingestion → orchestrator compute → cost_fact/job_run persistence → API-facing read) is genuinely connected end to end, at a system level, without re-testing how any individual page renders that data.
