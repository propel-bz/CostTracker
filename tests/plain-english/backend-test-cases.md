# Sonic Cost Monitoring — Backend Test Cases

This document covers the backend of the Sonic Cost Monitoring FinOps dashboard: per-vendor cost
computation (`app/compute/*.py`), the app's own datastore read/write layer (`app/persistence/*.py`),
verification tooling (`app/verification/*.py`), operator CLIs (`app/cli/*.py`), the Sonic-facing
read-only adapters (`sonic_source_adapters.py`, `worker/db/sonic.py`, the root `poc_*.py` vendor
scripts), and the backend's data API surface (`app/web/costs_api.py`, `app/web/refresh.py` — treated
here strictly as JSON-response/refresh-trigger logic, not as UI). All test cases are grounded in
behavior actually present in the code as of this writing, not aspirational features.

**Explicitly out of scope for this document** (covered by other test suites):
- Frontend/UI rendering, HTML templates, page shell/navigation, and client-side behavior
  (`app/web/main.py`, `gaps_render.py`, `org_render.py`, `totals_render.py`, `theme.py`, etc.).
- The orchestrator/pipeline/scheduler layer (`app/compute/orchestrator.py`, `app/compute/data_pipeline.py`,
  `worker/scheduler.py`) — per-cell isolation across the *whole* run, the scheduled-tick cadence, and
  cross-category coverage assertions are covered by the system/pipeline test suite.

A recurring theme across this codebase, and a hard, non-negotiable invariant covered explicitly
below: the "Sonic" data warehouse is a real production system this app only ever *reads from*. Every
connection this app opens to Sonic must be structurally incapable of writing — enforced independently
of whatever grants the underlying database role happens to have.

---

## Smoke Tests

**BE-S-001 — Sonic connection is read-only at the session level, independent of role grants** (Priority: P0)
- Preconditions: A reachable Postgres instance standing in for Sonic, whose connection role has
  ordinary write grants (i.e., not itself locked down).
- Steps: 1. Open a connection the way the backend does (`worker.db.sonic.sonic_connection` /
  `open_sonic_connection`). 2. Run a trivial `SELECT 1`. 3. Inspect the connection's own reported
  read-only flag.
- Expected Result: The `SELECT` succeeds and returns the expected row. The connection reports itself
  as read-only (`conn.readonly is True`), even though the underlying role could otherwise write —
  confirming the app enforces read-only in software, not just by relying on external permissioning.

**BE-S-002 — A single vendor day-cost computation runs end to end against a fake report** (Priority: P0)
- Preconditions: A stand-in Anthropic Admin Cost Report response for one already-closed calendar day,
  with a real total and a per-model breakdown that sums to it.
- Steps: 1. Construct an `AnthropicCostSource` with a non-empty API key. 2. Call `day_report` for a
  past day. 3. Inspect the returned `VendorDayReport`.
- Expected Result: A `VendorDayReport` is returned with `vendor="anthropic"`, a `Decimal` `total_usd`,
  and a `by_model` breakdown whose amounts sum to `total_usd` within the one-cent reconciliation
  tolerance — proving the basic per-vendor compute path is alive and internally consistent.

**BE-S-003 — App-owned datastore migrations apply cleanly, in order, on a fresh database** (Priority: P0)
- Preconditions: An empty Postgres database designated as the app-owned datastore (never Sonic).
- Steps: 1. Run the migration runner against the empty database. 2. Run it again immediately.
- Expected Result: Every `*.sql` file in the v1 migration set (`0001` through `0006`, plus every
  subsequently added non-held-out migration) applies without error, in filename order; the deferred
  auth migrations (`0007`, `0008`) are held out unless explicitly requested. Re-running the migrator a
  second time is a no-op (nothing re-applies, nothing errors) — proving migrations are safe to re-run
  as part of routine deploys.

**BE-S-004 — A minimal cost fact can be produced and upserted into the app's own datastore** (Priority: P0)
- Preconditions: A migrated app-owned datastore; one valid `CostFactRecord` for an in-scope org and a
  supported cost type, in the `computed` state with a dollar amount.
- Steps: 1. Start a job run. 2. Upsert the single record via the cost-fact writer. 3. Read the row
  back from the `cost_fact` table.
- Expected Result: Exactly one row exists for that (org, cost_type, vendor_slice, period) key, with
  the amount and state as submitted — proving the basic compute-to-persistence path is alive.

**BE-S-005 — The SC2 coverage check CLI runs and produces a clear pass/fail verdict** (Priority: P1)
- Preconditions: A migrated, empty app-owned datastore and a resolvable (possibly empty) in-scope org
  list for one period.
- Steps: 1. Invoke the SC2 coverage CLI for that period. 2. Observe the process exit code and printed
  summary.
- Expected Result: The command runs to completion without crashing, prints a human-readable
  pass/fail summary, and exits `0` only if every expected cell is present and no rule is violated —
  proving the verification tool itself is operable, independent of what it finds.

**BE-S-006 — The costs API response builder returns a well-formed payload for the default range** (Priority: P0)
- Preconditions: A migrated app-owned datastore (may be empty of `cost_fact` rows).
- Steps: 1. Call the costs response builder with no `from`/`to` parameters. 2. Inspect the returned
  structure.
- Expected Result: A dict-shaped response is returned without raising, covering the default trailing
  window, with no unhandled exception even when there is no underlying data — proving the API surface
  is alive and does not hard-fail on an empty dataset.

**BE-S-007 — The refresh endpoint accepts a request with no period and resolves one** (Priority: P0)
- Preconditions: A scheduler double capable of accepting a dispatch call.
- Steps: 1. Call the refresh request handler with `period_raw=None`. 2. Inspect the returned status
  code and body.
- Expected Result: The handler returns HTTP `202` with a body whose `status` is one of
  `accepted`/`skipped_concurrent`/`rate_limited`, and whose `period` is the current month, resolved
  automatically — proving the on-demand refresh trigger path is alive.

**BE-S-008 — The manual bill total CLI writes a row that the compute-layer gate reads back as computed** (Priority: P1)
- Preconditions: A migrated app-owned datastore.
- Steps: 1. Run the `manual_bill_total` CLI to enter a total for one cost type/period. 2. Call
  `resolve_category_total` for that same cost type/period.
- Expected Result: `resolve_category_total` returns `("computed", <the entered amount>)` — proving the
  offline finops entry path and the compute-layer read of it are wired together correctly.

---

## Unit Tests

**BE-U-001 — Sonic connection rejects an INSERT even when the underlying role has write grants** (Priority: P0)
- Preconditions: A connection opened through `worker.db.sonic.sonic_connection`, against a role that
  itself is not restricted from writing.
- Steps: 1. Attempt `INSERT INTO <any table> ...` on the open connection.
- Expected Result: The write is rejected with a read-only transaction error before it reaches storage;
  a fresh, independent connection confirms no row was written.

**BE-U-002 — Sonic connection rejects DDL (CREATE TABLE)** (Priority: P0)
- Preconditions: Same as BE-U-001.
- Steps: 1. Attempt `CREATE TABLE should_not_exist (...)` on the open connection.
- Expected Result: The statement is rejected with the same read-only transaction error class as a
  DML write — DDL is not treated as a special case that slips through.

**BE-U-003 — Sonic connection enforces a bounded statement timeout** (Priority: P1)
- Preconditions: A Sonic connection opened with a short configured statement-timeout override.
- Steps: 1. Run a query designed to run longer than the configured timeout (e.g. an artificial sleep).
- Expected Result: The query is cancelled with a query-cancelled error at or near the configured
  bound — proving a runaway read can never hang or hold a lock on the real warehouse indefinitely.

**BE-U-004 — Constructing the Sonic adapter with no credential fails closed, never proceeds silently** (Priority: P0)
- Preconditions: No Sonic database URL configured in the environment.
- Steps: 1. Attempt to construct the Sonic adapter with no injected connection.
- Expected Result: A missing-credential error is raised at construction time; no connection attempt
  is made and no adapter instance capable of silently returning empty/zero data is produced.

**BE-U-005 — Anthropic day report refuses to query the current, still-open UTC day** (Priority: P0)
- Preconditions: A constructed Anthropic cost source; "today" (system UTC date).
- Steps: 1. Call `day_report` for today's date. 2. Inspect what is raised and whether any network call
  was attempted.
- Expected Result: A distinct "not yet available" error is raised before any HTTP call is made — the
  vendor's Cost Report API cannot report on a day that hasn't closed, and the code does not attempt to
  query it. A day one calendar day in the future behaves the same way.

**BE-U-006 — Anthropic day report rejects a response with the wrong number of day-buckets** (Priority: P0)
- Preconditions: A stand-in Admin API response that returns either zero or two day-buckets for a
  single-day `[day, day+1)` query window.
- Steps: 1. Call `day_report` for a genuinely past day whose stand-in response is malformed this way.
- Expected Result: A vendor report error is raised; the malformed response is never silently trusted
  or treated as a valid single-day total.

**BE-U-007 — A vendor day report's per-model amounts must reconcile with its total within tolerance** (Priority: P0)
- Preconditions: A hand-built day report whose per-model amounts sum to a value more than one cent
  away from the stated total.
- Steps: 1. Construct the report object with the mismatched values.
- Expected Result: Construction fails with a reconciliation error — the invariant "sum(by_model) ≈
  total" is enforced at construction time, not left for a downstream consumer to discover.

**BE-U-008 — OpenAI per-model breakdown entries are always tagged as best-effort, never renamed to a model id** (Priority: P1)
- Preconditions: A stand-in OpenAI Costs API response with a `line_item` free-text label (not a
  normalized model name).
- Steps: 1. Build the day report from the response.
- Expected Result: Every `by_model` entry carries the verbatim line-item text and the
  `admin_api_lineitem_besteffort` method label — never merged, normalized, or presented with the
  higher-confidence label Anthropic's true per-model split uses.

**BE-U-009 — Azure line classification excludes Cognitive Services lines from every bucket, even inside the Airbyte resource group** (Priority: P0)
- Preconditions: An Azure usage line whose resource type is the Cognitive Services (Azure OpenAI)
  type, with its resource group set to `airbyte`.
- Steps: 1. Classify the line.
- Expected Result: The line is excluded (`None` bucket) — the R3 exclusion wins over the Airbyte
  resource-group override unconditionally, preventing this spend from double-counting against the
  separately-tracked LLM category.

**BE-U-010 — Azure line classification splits a PostgreSQL Flexible Server line by category substring, and rejects an unrecognized third category** (Priority: P1)
- Preconditions: Three PostgreSQL Flexible Server lines: one with a category containing "storage",
  one containing "compute", and one containing neither.
- Steps: 1. Classify each line.
- Expected Result: The "storage" line routes to `infra_storage`, the "compute" line routes to
  `infra_shared`, and the unrecognized-category line raises an unmapped-line error rather than being
  silently dropped or guessed into either bucket.

**BE-U-011 — Azure aggregation refuses to treat a subscription-wide empty result as a genuine zero bill** (Priority: P0)
- Preconditions: A stand-in Azure usage report with zero resource lines.
- Steps: 1. Run classification/aggregation over the report.
- Expected Result: An Azure report error is raised — a subscription expected to run hundreds of
  resources returning nothing is treated as a discovery failure, not an honest all-zero bill.

**BE-U-012 — A bucket bill state cannot be constructed as blocked while also carrying a dollar amount** (Priority: P1)
- Preconditions: Attempted construction of a bucket bill state with `outcome="blocked"` and a
  non-null `amount_usd`.
- Steps: 1. Attempt construction.
- Expected Result: Construction raises a validation error — the computed-XOR-blocked invariant is
  enforced in Python before any persistence layer sees the malformed object.

**BE-U-013 — A manually entered $0.00 monthly total is treated as computed, never as absent** (Priority: P0)
- Preconditions: A `manual_bill_total` row genuinely present for a cost type/period with
  `amount_usd = 0.00`.
- Steps: 1. Call `resolve_category_total` for that key.
- Expected Result: The outcome is `("computed", Decimal("0.00"))`, never `blocked` — presence of the
  row, not its truthiness, is what decides the outcome.

**BE-U-014 — Absence of a manual bill total row blocks the category, never defaults to zero** (Priority: P0)
- Preconditions: No `manual_bill_total` row exists for a given cost type/period.
- Steps: 1. Call `resolve_category_total` for that key.
- Expected Result: The outcome is `("blocked", <reason naming the missing row>)` — no substituted
  default amount is ever produced.

**BE-U-015 — A vendor/SaaS pool with every measured org genuinely at zero computes $0.00, not Blocked** (Priority: P1)
- Preconditions: A Fathom word-count pool where every in-scope org's measured word count is zero, and
  a real, present, nonzero manual bill total.
- Steps: 1. Compute the Fathom slice.
- Expected Result: Every in-scope org's row is `computed` at `$0.00` — a genuinely measured all-zero
  pool is a real answer, not treated as an unmeasurable/blocked condition.

**BE-U-016 — The block-whole-pool ruling blocks every org in the pool when even one org is unmeasurable** (Priority: P1)
- Preconditions: A Notion word-count pool with one org flagged unmeasurable (a per-org fetch error)
  and `pool_ruling="block_whole_pool"`.
- Steps: 1. Compute the Notion slice with that ruling.
- Expected Result: Every in-scope org in the pool — including the ones that measured fine — ends up
  `blocked`, with a reason naming the unmeasurable org(s).

**BE-U-017 — R5 org exclusion matches by Sonic organisation domain, never by a hardcoded numeric id** (Priority: P0)
- Preconditions: A stand-in org list where the two excluded orgs ("trypropelai"/"propelbz" by domain)
  carry numeric ids that do **not** match the legacy hardcoded `{65, 780}` constant (as is the case on
  a non-production Sonic instance).
- Steps: 1. Call `resolve_in_scope_org_ids`/`is_excluded_domain` against the stand-in org list.
- Expected Result: Both orgs are still correctly excluded by domain, proving the exclusion is
  environment-portable and does not silently no-op on any Sonic instance other than production.

**BE-U-018 — Parallel.ai usage cost is computed as task count times the published rate, quantized to cents** (Priority: P0)
- Preconditions: An org with a known task count for one day (e.g. 7 tasks).
- Steps: 1. Compute the Parallel.ai slice for that org/day.
- Expected Result: The amount equals `task_count × $0.30`, rounded half-up to two decimal places —
  proving the rate-application and rounding convention for this vendor.

**BE-U-019 — E2B usage cost correctly clips a still-open sandbox's uptime to "now," not treating it as an error** (Priority: P1)
- Preconditions: A `sandbox_history` entry with a real `sandbox_id` and `started_at`, and no
  `killed_at` key at all (a currently-running sandbox).
- Steps: 1. Compute this entry's uptime contribution for a day window that includes the current
  moment.
- Expected Result: The entry contributes uptime clipped to `min(day_end, now)` — this is treated as
  expected, everyday data, never as an unparseable/blocking shape.

**BE-U-020 — E2B usage blocks the whole slice on a genuinely unrecognized sandbox_history entry shape** (Priority: P0)
- Preconditions: A `sandbox_history` entry that matches none of the three confirmed shapes (e.g. a
  null `sandbox_id` with a `kill_reason` other than the confirmed safe value).
- Steps: 1. Attempt to compute uptime for the day containing this entry.
- Expected Result: The whole `e2b` slice for the affected org/day is blocked, with a reason describing
  the unparseable shape — never silently treated as zero uptime.

**BE-U-021 — LLM per-vendor split blocks only the vendor whose Admin API failed, leaving the sibling vendor unaffected** (Priority: P0)
- Preconditions: Anthropic's day-report call raises a genuine vendor report error; OpenAI's succeeds
  normally; Langfuse is reachable.
- Steps: 1. Run `compute_llm_cost_facts` for the day.
- Expected Result: Every in-scope org's `anthropic` row is blocked with a reason naming the Anthropic
  failure; every org's `openai` row is computed normally from its own real total and Langfuse share.

**BE-U-022 — LLM split blocks a vendor whose real total is nonzero but whose Langfuse-measured denominator is genuinely zero** (Priority: P0)
- Preconditions: A vendor's day report shows a nonzero real total; Langfuse reports zero measured
  cost for that vendor across every in-scope org and the unattributed bucket that same day.
- Steps: 1. Run `compute_llm_cost_facts` for the day.
- Expected Result: That vendor's slice is blocked for every in-scope org, with a reason naming the
  zero-denominator/nonzero-total mismatch — never silently rendered as an even split or a fabricated
  $0.00 for real vendor spend.

**BE-U-023 — A session resolving to a real, out-of-scope org is dropped from both the numerator and the unattributed bucket** (Priority: P1)
- Preconditions: A Langfuse session whose session→org resolution returns a real org id that is not a
  member of the in-scope org set (but is also not one of the two R5-excluded orgs).
- Steps: 1. Run the per-org split for that vendor/day.
- Expected Result: That session's cost is counted in neither any in-scope org's amount nor the
  unattributed total — it is dropped entirely, distinct from a session that never resolved to any
  org at all.

**BE-U-024 — An unrecognized Langfuse model name is bucketed as unmapped, never silently assigned to a real vendor** (Priority: P1)
- Preconditions: A Langfuse row whose `providedModelName` does not match any known Anthropic or
  OpenAI prefix (including a missing/empty value).
- Steps: 1. Run the vendor-mapping function on that row.
- Expected Result: The row's cost accumulates into the explicit "unmapped" bucket, surfaced via a
  data-quality note; it is never counted toward either real vendor's per-org split.

**BE-U-025 — A cost fact record rejects a vendor_slice that does not belong to its cost_type** (Priority: P0)
- Preconditions: An attempted `CostFactRecord` with `cost_type="llm"` and `vendor_slice="hubspot"`.
- Steps: 1. Attempt construction.
- Expected Result: Construction raises a validation error — the three-way cost_type/vendor_slice
  matching rule (vendor_saas↔{fathom,notion,hubspot,customer_io}; llm↔{openai,anthropic};
  vendor_usage↔{parallel_ai,e2b}; everything else↔None) is enforced before the row ever reaches SQL.

**BE-U-026 — A cost fact record enforces the correct calendar-grain rule per cost_type** (Priority: P1)
- Preconditions: Two attempted records: one `cost_type="vendor_saas"` with a period that is not the
  first of its month, and one `cost_type="llm"` with an arbitrary mid-month calendar day.
- Steps: 1. Attempt to construct each record.
- Expected Result: The `vendor_saas` record is rejected (it must always be month-start); the `llm`
  record is accepted (the four daily categories admit any calendar day, including month-start).

---

## Functional Tests

**BE-F-001 — Given raw Azure usage lines, the system produces correctly bucketed per-org storage and shared-infra cost facts** (Priority: P0)
- Preconditions: A stand-in Azure usage report mixing storage-account lines, VM/App-Service lines,
  one excluded Cognitive Services line, and one `unavailable`-method line; a real, present manual (or
  injected) bill total for both `infra_storage` and `infra_shared`; org byte measurements resolved via
  `org_warehouse_map`.
- Steps: 1. Run Azure classification/aggregation to get bucket bill states. 2. Feed those bill states
  into `compute_storage_and_shared_infra` alongside the org byte measurements.
- Expected Result: Each in-scope org's `infra_storage`/`infra_shared` cost fact reflects its byte
  share of the bucket's known-total bill; the bucket carrying the `unavailable` line is flagged
  `pool_degraded=True` for every computed org in it; the excluded Cognitive Services line contributes
  to neither bucket.

**BE-F-002 — Given real per-vendor day reports, compute_llm_cost_facts splits each vendor's total by Langfuse session-cost share and reconciles unattributed** (Priority: P0)
- Preconditions: Anthropic and OpenAI day reports with known real totals; a Langfuse day-vendor-share
  result mapping several sessions (some resolving to in-scope orgs, one unresolved) to costs for both
  vendors; a working session→org resolver.
- Steps: 1. Run `compute_llm_cost_facts` for the day with `compute_informational=False`.
- Expected Result: For each vendor, every in-scope org's `amount_usd` equals that vendor's real total
  times the org's share of the combined (in-scope-orgs + unattributed) Langfuse denominator; the
  unattributed row for that vendor carries the remaining share; `sum(org amounts) + unattributed ==
  vendor's real total` within rounding.

**BE-F-003 — A vendor/SaaS run with one org missing Fathom data blocks that org while siblings still compute under show-but-flag** (Priority: P0)
- Preconditions: Two in-scope orgs; Fathom word counts resolve for one org and fail to resolve (or are
  flagged unmeasurable) for the other; the default `pool_ruling="show_but_flag"`; a real, present
  manual bill total for `fathom`.
- Steps: 1. Run `compute_fathom_slice` for both orgs.
- Expected Result: The org with no data is `blocked` with a reason naming the missing data; the org
  with data is `computed` with `pool_degraded=True`, sharing the bill total against the partial
  (degraded) denominator rather than being blocked itself.

**BE-F-004 — An org's storage/shared-infra cell blocks with no active warehouse mapping and computes once one is verified** (Priority: P0)
- Preconditions: Case A: the org has no active `org_warehouse_map` row. Case B: the same org has an
  active row with a real `warehouse_schema` and a resolvable byte count.
- Steps: 1. Resolve the storage metric for the org in each case. 2. Compute the storage slice.
- Expected Result: Case A produces a `blocked` row (never a fabricated zero, and never uses
  `SonicDB.get_storage_bytes`'s own natural zero-degrade behavior as the signal). Case B produces a
  `computed` row with a nonzero byte share once real bytes exist.

**BE-F-005 — The manual-bill gate blocks a vendor/SaaS slice with zero fabricated cost_fact rows until a total is entered, then computes once one is** (Priority: P0)
- Preconditions: No `manual_bill_total` row for `vendor_saas`/`hubspot`/this period.
- Steps: 1. Run `compute_hubspot_slice` for every in-scope org. 2. Enter a manual bill total for that
  exact (cost_type, vendor_slice, period) via the CLI path. 3. Re-run the slice.
- Expected Result: Step 1 produces every org `blocked` with a reason naming the absent monthly total,
  and no `amount_usd` anywhere. Step 3 produces `computed` rows whose amounts are each org's
  already-allocated-spend share of the newly entered total.

**BE-F-006 — The "day hasn't closed yet" provisional Langfuse estimate is clearly labeled and later self-corrects** (Priority: P1)
- Preconditions: Anthropic's day report raises the "not yet available" signal for today's date;
  Langfuse is reachable with real per-session costs for today.
- Steps: 1. Run `compute_llm_cost_facts` for today. 2. Simulate "tomorrow" by re-running the same
  function for the same calendar day, now with Anthropic's real Admin API total available (the day has
  closed).
- Expected Result: Step 1 produces `computed` rows tagged `method="langfuse_estimate_provisional"`
  with `proxy_share=None`, plus a data-quality note stating the figure is provisional; no per-model
  breakdown is produced for that vendor/day. Step 2's recompute overwrites the same (org, cost_type,
  vendor_slice, period) rows in place with the reconciled real-Admin-API-based amounts.

**BE-F-007 — SC2 coverage evaluation independently flags a missing cell, a duplicated cell, and a fabricated-but-unmarked $0.00 row** (Priority: P0)
- Preconditions: Three synthetic `cost_fact`-shaped row sets for one period and a known in-scope org
  set: (a) one expected (org, cost_type, vendor_slice) combination absent entirely, (b) one
  combination appearing twice, (c) one row with `amount_usd=0` but `state` not equal to `computed`.
- Steps: 1. Run `evaluate_sc2_coverage` against each row set.
- Expected Result: Set (a) is reported in `missing`; set (b) is reported in `duplicated`; set (c) is
  reported in `zero_dollar_not_computed_rows`; each is a distinct, separately named violation category
  in the report, and `passed` is `False` for all three.

**BE-F-008 — Org warehouse verification records an explicit no-schema state for a schema that exists but has zero tables** (Priority: P1)
- Preconditions: An in-scope org whose domain matches a `pg_namespace` schema that exists but contains
  zero tables per `information_schema.tables`.
- Steps: 1. Run `verify_org` for that org against the gathered schema facts.
- Expected Result: The returned mapping has `warehouse_schema=None` with evidence explicitly stating
  the schema is empty — never treated as a real, ingested client warehouse, and never silently computed
  as a zero-byte org later in storage/shared-infra compute.

**BE-F-009 — Internal-org (65/780) informational figures never alter any customer-facing cost_fact row** (Priority: P0)
- Preconditions: A completed customer-facing storage/shared-infra compute run for several in-scope
  orgs, plus the same run's already-resolved byte measurements and bill states fed into
  `compute_storage_shared_infra_informational_records` for org 65/780.
- Steps: 1. Capture every customer-facing `CostFactRow` amount from the first run. 2. Run the
  informational computation for org 65/780 using the same inputs. 3. Re-inspect the customer-facing
  rows.
- Expected Result: Every customer-facing org's amount from step 1 is bit-for-bit unchanged after step
  2; org 65/780's informational figures are returned as separate `InternalOrgCostFactRecord` objects
  destined for a different table, never merged into or subtracted from any customer amount.

**BE-F-010 — Parallel.ai and E2B vendor_usage slices block independently of each other on their own Sonic read failures** (Priority: P1)
- Preconditions: `sonic_db.get_parallel_ai_task_counts` raises an exception for the day;
  `sonic_db.get_e2b_sandbox_histories` succeeds normally for the same day/org set.
- Steps: 1. Run `compute_vendor_usage_slices` for the day.
- Expected Result: Every in-scope org's `parallel_ai` row is `blocked` with a reason naming the Sonic
  read error; every org's `e2b` row is `computed` normally — one vendor's failure never blocks the
  other.

**BE-F-011 — The gaps response groups every currently blocked row by reason and separately lists every degraded row** (Priority: P0)
- Preconditions: An app-owned datastore seeded with several `cost_fact` rows: some `blocked` with two
  distinct `blocked_reason` values, some `computed` with `pool_degraded=True`, and some ordinary fully
  healthy `computed` rows.
- Steps: 1. Call `fetch_gaps_response`.
- Expected Result: `blocked_by_reason` contains one group per distinct reason string, each listing
  exactly the rows carrying that reason, with an accurate `blocked_count`; `pool_degraded` lists
  exactly the degraded rows with an accurate `pool_degraded_count`; the healthy rows appear in
  neither list.

**BE-F-012 — Per-model LLM breakdown lines reconcile to the vendor's cost_fact total for the same period** (Priority: P1)
- Preconditions: A completed `compute_llm_cost_facts` run for one day producing both per-org cost
  facts and a `model_lines_by_vendor` breakdown for a vendor that computed successfully (not blocked).
- Steps: 1. Sum the `amount_usd` of every `llm_model_cost_line` entry for that (period, vendor).
  2. Compare against that vendor's real Admin API total for the day.
- Expected Result: The two sums match within the same rounding tolerance the vendor day-report itself
  enforces at construction — the per-model detail is a true decomposition of the vendor's real total,
  not an independently-derived figure that can silently drift from it.

**BE-F-013 — E2B uptime correctly overlaps and clips across all three confirmed sandbox_history entry shapes within one day** (Priority: P1)
- Preconditions: One org's `sandbox_history` for a day contains: (1) a real sandbox killed partway
  through the day, (2) a still-open sandbox with no `killed_at`, and (3) a periodic "no live sandbox"
  sweep marker (`sandbox_id=None`, `kill_reason="session_inactive"`, no `started_at`).
- Steps: 1. Resolve E2B uptime hours for that org/day.
- Expected Result: Entry (1) contributes its clipped killed-lifetime overlap with the day window;
  entry (2) contributes its overlap up to `now` (or day-end, whichever is earlier); entry (3)
  contributes exactly zero; the org's total uptime is the sum of the first two, and the run is not
  blocked.

---

## Integration Tests

**BE-I-001 — compute → persistence: a vendor/SaaS batch upserts idempotently, never growing row count on re-run** (Priority: P0)
- Preconditions: A migrated app-owned datastore; a batch of `CostFactRow`/`CostFactRecord` objects
  produced by `compute_vendor_saas_slices` for one period.
- Steps: 1. Upsert the batch via `upsert_cost_facts` inside one job run. 2. Re-run the identical
  compute and upsert the resulting batch again inside a second job run for the same period.
- Expected Result: The row count for that period is identical after both runs (no duplicates); the
  second upsert's stats report `inserted=0` for every row (all updates) when nothing about the inputs
  changed; a cell that flips from blocked to computed between the two runs updates the same row in
  place rather than inserting a second one.

**BE-I-002 — CLI → verification → persistence: a dry-run and a real run of org warehouse verification agree on the mapping** (Priority: P0)
- Preconditions: A stand-in Sonic connection returning a fixed set of orgs and schema facts; a
  migrated app-owned datastore.
- Steps: 1. Run `verify_org_warehouse_map` with `--dry-run` and capture the printed mapping. 2. Run it
  again without `--dry-run` against the same stand-in Sonic data. 3. Read the resulting
  `org_warehouse_map` rows via `get_active_mapping`.
- Expected Result: The persisted mapping (schema or explicit no-schema state, per org) matches exactly
  what the dry-run reported; each row's `verified_by` is the genuine F3-verification constant, never a
  test-suite or ad-hoc value.

**BE-I-003 — CLI → verification: the SC2 coverage CLI exits non-zero and names every violation when an in-scope cell is missing** (Priority: P0)
- Preconditions: A migrated app-owned datastore whose `cost_fact` table is missing one expected
  (org, cost_type, vendor_slice) cell for the target period, out of an otherwise complete grid.
- Steps: 1. Run the SC2 coverage CLI for that period. 2. Inspect the exit code and printed output.
- Expected Result: The process exits `1`; the printed report explicitly lists the missing cell's
  (org_id, cost_type, vendor_slice) key under the missing-cells section, not merged into or hidden by
  any other violation category.

**BE-I-004 — compute → persistence: LLM model-line breakdown replaces the prior run's stale rows for the same (period, vendor)** (Priority: P0)
- Preconditions: A migrated app-owned datastore already holding `llm_model_cost_line` rows for
  (period, vendor="openai") from a prior run whose model mix has since changed (e.g. a model dropped
  out of spend for the day).
- Steps: 1. Run `persist_llm_model_lines` with this run's new (smaller) model list for the same
  (period, vendor).
- Expected Result: Every row from the prior run for that exact (period, vendor) is gone; only the new
  run's rows are present; the sibling vendor's rows for the same period are untouched.

**BE-I-005 — job_run lifecycle: a producer failure mid-run is recorded as failed, never left stuck running** (Priority: P0)
- Preconditions: A migrated app-owned datastore; a record-producing function rigged to raise partway
  through.
- Steps: 1. Call `run_job` (or the equivalent start→produce→finish sequence) with the failing
  producer.
- Expected Result: A `job_run` row is created and committed with `status='running'` before the
  producer runs; when the producer raises, the row transitions to `status='failed'` with the error
  captured in `stats`; no `cost_fact` rows are left partially written for that run.

**BE-I-006 — job_run reaper: a stale running row is reaped per its own grain, and a late finish loses the race safely** (Priority: P1)
- Preconditions: A `job_run` row with `status='running'`, `grain='day'`, and a `started_at` older than
  the day-grain max age; a second `job_run` row with `grain='month'` and a `started_at` within the
  month-grain max age.
- Steps: 1. Call `reap_stale_running_runs`. 2. Attempt `finish_job_run` on the just-reaped row with a
  `succeeded` status.
- Expected Result: Only the day-grain row is reaped, to `status='failed'` with the `presumed-crashed`
  reason recorded in `stats`; the month-grain row is untouched. The subsequent `finish_job_run` call on
  the reaped row is a no-op (loses the compare-and-set race) and reports that outcome rather than
  silently overwriting the terminal `failed` status back to `succeeded`.

**BE-I-007 — web API → persistence: a dispatched refresh's resulting rows become visible through the costs response builder** (Priority: P0)
- Preconditions: A working scheduler wired to a real (or realistic in-process) recompute path against
  a migrated app-owned datastore.
- Steps: 1. Call `handle_refresh_request` for a specific period. 2. Wait for (or synchronously drive)
  the dispatched run to complete. 3. Call `fetch_costs_response` covering that period.
- Expected Result: The refresh call returns `202` with the resolved period and (once available) a
  `run_id`; the costs response subsequently reflects `cost_fact` rows written by that run, not stale
  data from before the refresh.

**BE-I-008 — Sonic adapters → compute: the domain-based R5 exclusion applied at the adapter propagates all the way to pool computation** (Priority: P0)
- Preconditions: A stand-in Sonic connection whose `sonic.organisation` table includes the two
  R5-excluded orgs (by domain) alongside ordinary customer orgs, with usage data (e.g. Fathom
  meetings) recorded against all of them.
- Steps: 1. Call `SonicDB.get_all_orgs()`. 2. Feed the result through `resolve_in_scope_org_ids`.
  3. Run a vendor/SaaS pool compute using that in-scope org list.
- Expected Result: The two excluded orgs never appear in `get_all_orgs()`'s result, never appear in
  the resolved in-scope id list, and their usage never enters the pool's numerator or denominator —
  proving the exclusion holds end to end, not just at one layer.

**BE-I-009 — manual_bill_total CLI → compute: a total entered offline is picked up by the very next compute call with no code change** (Priority: P1)
- Preconditions: A migrated app-owned datastore with no existing manual bill total for
  `infra_storage`/this period.
- Steps: 1. Run `compute_storage_and_shared_infra` and confirm every org blocks on the absent total.
  2. Run the `manual_bill_total` CLI to enter a total for `infra_storage`/that exact period. 3. Re-run
  `compute_storage_and_shared_infra` with no other change.
- Expected Result: Step 1 blocks every org with a reason naming the missing total. Step 3 computes
  real per-org amounts derived from the freshly entered total — the manual-entry CLI and the compute
  gate agree on the same underlying row with no intermediate wiring needed.

**BE-I-010 — compute → compute: an Azure-sourced degraded numerator propagates pool_degraded onto storage/shared-infra facts** (Priority: P1)
- Preconditions: An `AzureBucketReportProvider`-produced `BucketBillState` for `infra_storage` with
  `numerator_degraded=True` (at least one `unavailable`-method Azure line excluded from the bucket
  total), injected into `compute_storage_and_shared_infra` in place of the manual bill-state path; a
  fully-measurable set of org byte counts (no unmeasurable orgs).
- Steps: 1. Run `compute_storage_and_shared_infra` with the injected, degraded bill state.
- Expected Result: Every in-scope org's `infra_storage` row is `computed` (not blocked — a degraded
  numerator is not an absent one) with `pool_degraded=True`, even though nothing about the
  denominator (org byte measurements) itself was degraded — proving the numerator-side and
  denominator-side degradation triggers are independent and both honored.

---

## Section Summary

- Smoke Tests: 8 (BE-S-001 – BE-S-008)
- Unit Tests: 26 (BE-U-001 – BE-U-026)
- Functional Tests: 13 (BE-F-001 – BE-F-013)
- Integration Tests: 10 (BE-I-001 – BE-I-010)
- **Total: 57 test cases**
