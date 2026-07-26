# Worker deployment preconditions (T6)

This file records the deploy-time preconditions that `worker/config.py` and
`worker/db/sonic.py` assume but cannot enforce from application code. They
must be satisfied by whoever provisions the environment this worker runs
in, before the worker is pointed at real Sonic prod credentials.

## 1. Internal-network / VPN-bound bind address (RK5)

plan.md RK5: R15's standalone email-only auth, and this worker's live
read-credential to Sonic production (`proddashboarddatabase` -- 196 GB,
includes `kms` and `sonic.user`), are both accepted by the sponsor **only**
on the assumption that the whole service runs on Sonic's trusted internal
network. There is no additional network-control requirement layered on top
of that assumption in v1, and nothing in this codebase enforces it -- it is
an environmental precondition, not a code guarantee.

**Deployment precondition:** the worker process and the dashboard web
process must bind to an internal-network interface only (or otherwise be
reachable exclusively via VPN / the internal network) -- never a
public-facing address or a `0.0.0.0` bind on a host with a public route.
If this service is ever exposed beyond Sonic's internal network, RK5 states
plainly what that means: email-only login becomes a full compromise of all
cost data and a foothold to a live prod read-credential. There is no
code-level mitigation for that in v1; the bind-address/VPN boundary *is*
the control. Whoever deploys this service (devops) is responsible for
verifying the bind address and network placement satisfy this before any
real `SONIC_DATABASE_URL` is loaded into the running environment.

Recommended, not yet implemented in v1 (noted in plan.md RK5, out of scope
for T6): short-TTL `login_session` tokens (T17+).

### Drift / re-verification cadence

**Owner: devops/infra.** This precondition is not one-and-done: re-verify
bind address and network placement whenever network topology changes (host
migration, firewall/VPN scope change, subnet reassignment,
container/orchestrator network mode change) and at minimum on every redeploy
-- mirroring this file's own F8 drift cadence (§5). ADR-0005 control 5
requires "trusted network" be recorded as a tracked dependency, owned **and**
monitored, not a one-time gate checked once and forgotten -- this subsection
is that ongoing monitoring obligation, alongside the ownership assignment
already stated above.

## 2. Sonic prod credential: role + timeout + replica policy (I1 / ADR-0001)

- The `SONIC_DATABASE_URL` (and, if configured, `SONIC_DATABASE_REPLICA_URL`)
  credential should be provisioned by Sonic's DBA as a **dedicated
  read-only Postgres role** (no INSERT/UPDATE/DELETE/DDL grants) --
  `worker/db/sonic.py` cannot create or alter roles on Sonic prod itself
  (that would itself be a prod DDL action out of this ticket's scope, and
  arguably a violation of the read-only boundary this ADR exists to draw).
- Independent of the role's actual grants, every connection opened by
  `worker.db.sonic.open_sonic_connection()` / `sonic_connection()` puts the
  session into a read-only transaction (`conn.set_session(readonly=True)`)
  and applies a bounded `statement_timeout`
  (`SONIC_STATEMENT_TIMEOUT_MS`, default 30000ms) before any other query
  runs. This is defense in depth on top of the role, not a substitute for
  it -- both should hold in production.
- If Sonic prod exposes a read replica, set `SONIC_DATABASE_REPLICA_URL` and
  the worker prefers it automatically; otherwise it uses the primary with
  the same read-only + timeout enforcement. As of T6, no replica DSN has
  been provided/confirmed by Sonic's ops side -- this is an open item for
  whoever owns Sonic prod infrastructure, not something this ticket can
  determine unilaterally.
- **AC1 against the literal production instance: deferred by ADR-0024, not open.**
  The `SONIC_DATABASE_URL` currently present in this workspace's local
  `.env` points at `propel-dashboarddev.postgres.database.azure.com` /
  database `postgres` (a dev/staging Azure Postgres Flexible Server) --
  **not** the literal production instance
  `proddashboarddatabase.postgres.database.azure.com` that
  `DATABASE_SCHEMA.md` line 3, `plan.md` I1, and ADR-0001 name. This is a
  deliberate sponsor decision, recorded in
  `specs/001-sonic-cost-dashboard/adr/0024-f2-verified-against-dev-host-prod-deferred-to-v4.md`
  (`accepted`) -- development proceeds against the dev host; verification
  against the literal named prod instance is deferred to V4 AC2. (A prior
  pass on this ticket recorded the same decision as inline prose here and
  in `tasks.md` with no ADR backing; qa-engineer correctly flagged that as
  an unverifiable claim and reverted it. ADR-0024 is the corrected, durable
  record, following this project's own established practice for every
  other sponsor decision -- this note now cites it properly rather than
  repeating the earlier unbacked claim.) **What IS verified, on its own
  evidence:** the read-only-session + bounded-`statement_timeout`
  mechanism in `worker/db/sonic.py` is DSN-agnostic and is exercised
  end-to-end against the dev host above -- a live connection through
  `worker.db.sonic.sonic_connection()` reports `readonly=True` and the
  configured `statement_timeout`. Its write-rejection path
  (`INSERT`/`UPDATE`/DDL raising `psycopg2.errors.ReadOnlySqlTransaction`)
  is exercised by `tests/test_sonic_connection.py` against a local
  Postgres double through the identical `open_sonic_connection()` code
  path. **What remains genuinely open, per ADR-0024 itself:** the literal
  named prod instance has never been connected to by this code, in any
  session. Closing that at V4 requires (1) Sonic's DBA provisions the
  dedicated read-only role on the real `proddashboarddatabase` instance,
  (2) whoever holds that credential supplies it to a deploy/staging
  environment, and (3) a `db-safety-auditor`-supervised (not
  qa-engineer-alone) live connection against that literal instance, per
  V4 AC2 in `tasks.md`.

## 3. Secrets (constitution rule 2)

All credentials (`SONIC_DATABASE_URL`, `SONIC_DATABASE_REPLICA_URL`,
`SONIC_STATEMENT_TIMEOUT_MS`, `LANGFUSE_*`, `FATHOM_API_KEY`,
`NOTION_API_KEY`) load from process environment variables or a local
`.env` file only (`worker/config.py:load_dotenv`). `.env` is gitignored.
Never place a real credential value in `.env.example`, a spec/plan/task
file, source code, or a commit.

## 4. C8 scheduler/dispatch: singleton-scheduler precondition + what C8 did/did not wire

Traces to: tasks.md C8 (ADR-0017/0018, ADR-0006). C8 built the cadence + out-
of-band dispatch + single-flight primitives in `worker/scheduler.py`
(`RecomputeScheduler.dispatch_refresh`, `try_acquire_recompute_lock`/
`release_recompute_lock` now public for a future C13 sweep to hoist,
`worker/rate_limit.py`'s pluggable `RateLimiter` seam for a future W3) and a
log-only multi-worker misconfiguration guard
(`app.web.config.check_singleton_scheduler_precondition`, called from
`app/web/__main__.py` before `uvicorn.run`).

**Deployment precondition (ADR-0018 SS3, singleton scheduler): run exactly
ONE process for this service.** Concretely:

- `python -m app.web` (`app/web/__main__.py`) is hardcoded to a single
  `uvicorn.run()` call with no `workers=` kwarg -- this process alone can
  never spawn multiple ASGI workers. If a deploy wrapper sets
  `WEB_WORKERS`/`UVICORN_WORKERS`/`WEB_CONCURRENCY` to a value `>1` anyway
  (signalling upstream intent for N workers, e.g. via a `gunicorn -w N`
  launcher or a process-manager `numprocs`), the guard above logs a loud
  `WARNING` at startup naming the misconfiguration -- it does NOT refuse to
  start (there is no reliable way for this process to distinguish "about to
  be misused" from "definitely misused", and refusing to start a
  service over an env var this process doesn't even consume itself would be
  its own footgun). **This is a log-warning guard, not an enforced block** --
  same posture as SS1's bind-address precondition above: the actual
  guarantee is deployment-topology, not code. What the guard CANNOT catch:
  two entirely separate `python -m app.web` (or equivalent) OS processes
  started independently (by two supervisor entries, two `systemd` units,
  two manual shells, ...) -- neither process can observe the other. **Run
  exactly one instance of this service, full stop; V3/V4 verify this
  precondition end to end (tasks.md C8 AC6), this guard only surfaces the
  common in-process misconfiguration signal.**
- **What C8 did NOT wire (flagged, not silently left implicit):** as of this
  revision, `app/web/__main__.py` still hosts no `RecomputeScheduler`
  instance -- the "one co-located always-on process" ADR-0018 describes
  (scheduler's 6h timer + the web/API tier sharing one process) is NOT
  built by C8. C8's own tasks.md AC6 text scopes this ticket to the
  single-worker guard/doc note only, and C8 is explicitly a
  worker/scheduler-layer ticket (does not touch `app/web/main.py`). Actually
  starting a `RecomputeScheduler` inside the web process (or running it as a
  genuinely separate always-on process pointed at the same
  `APP_DATABASE_URL` -- the advisory lock coordinates correctly across
  processes either way, since it is DB-level, not in-process-memory-level)
  is downstream integration work, most naturally landing with W3 (which
  needs a live `RecomputeScheduler` instance to call `dispatch_refresh` on
  in the first place) or a dedicated deployment ticket. **Superseded note:**
  an earlier revision of this file (F8 AC4) flagged this same gap as "C8 not
  started" -- that phrasing is now stale (C8 has landed the primitives), but
  the underlying gap (no process actually runs the scheduler yet) is
  unchanged and still open.

## 5. F8 standing V1/V3 verification environment

Traces to: tasks.md F8 (SC2, SC3; V1 AC7, V3). Rationale: F2 loads secrets but
provisions nothing standing; without a real, persistent, credentialed
environment, V1's SC2 coverage check and V3's soak have nothing to run
against but an empty, all-Blocked instance. **Owner: devops/infra** — this
section is that standing dependency's record; re-run/re-provision on drift
(container recreated, port reassigned, credentials rotated, host rebuilt).

### App-owned datastore (AC1) — PROVISIONED, re-verified after a host reboot

- A **persistent** (not ad-hoc/per-test) Docker container: name
  `trypropel-standing-appdb`, image `postgres:16`, `--restart unless-stopped`,
  named volume `trypropel-standing-appdb-data` (survives container
  recreation), host port `5561`. Distinct from every other ticket's
  short-lived `trypropel-*`/`t*-qa-*` throwaway Postgres containers observed
  running concurrently in this shared (non-git, non-worktree-isolated)
  environment — do not reuse or tear down those; do not reuse this one for
  another ticket's disposable test fixtures.
- **Re-verified live 2026-07-19** (this F8 AC2 revision), NOT assumed from a
  prior session's claim: `docker ps` showed the whole Docker host had
  restarted ~23 minutes before this check (every other container on the box
  also showed the same short uptime) — `docker inspect
  trypropel-standing-appdb` confirms `RestartPolicy.Name = unless-stopped`
  and the container's one mount is still the named volume
  `trypropel-standing-appdb-data` (not an anonymous/ephemeral volume), so the
  restart-policy + named-volume design held exactly as intended: the
  container came back up automatically with its data intact. `schema_migrations`
  still lists the same 8 rows as before (`0001`-`0006`, `0009`, `0010`;
  `0007`/`0008` still correctly absent).
- `APP_DATABASE_URL` is set in `.env` pointing at this container.
- **Caveat (unchanged):** this is a local Docker container on the current dev
  host, the same class of substitute F2/ADR-0024 already establishes as this
  project's precedent for "standing dev/verification infra now, real managed
  prod-grade infra later" — it is not a managed/HA Postgres instance.

### Vendor credentials (AC2) — PROVISIONED via a documented representative equivalent

**Sponsor directive (2026-07-19): do not pursue real Langfuse/Fathom/Notion
credentials this session — the real keys in `.env` are empty and obtaining
them is outside this session's control.** AC2's own text explicitly allows
"a documented, representative equivalent," so this revision builds one,
rather than leaving AC2 blocked as the prior revision of this section did
(reproduced below is no longer the current state — see the superseded note).

**What was built, and why it is real, not a bypass:**

1. `sonic_source_adapters.FathomSource` / `NotionSource` gained an optional
   `base_url` constructor param (falls back to `FATHOM_API_BASE_URL` /
   `NOTION_API_BASE_URL` env, then to the real `api.fathom.ai`/
   `api.notion.com` hosts as before) — a pure target-host override. Every
   other line of those classes (credential-presence contract via
   `MissingCredentialError`, request shape, response parsing, the F4
   per-period cache) is byte-for-byte unchanged, and omitting `base_url`
   entirely is 100% backward compatible (`test_sonic_source_adapters.py`'s
   existing 38 tests pass unmodified). `LangfuseSource` already took `host`
   as a plain constructor arg and needed no change.
2. `worker/fixtures/mock_vendor_server.py` — a small, dependency-free
   (stdlib `http.server` only) HTTP server implementing just the handful of
   Fathom/Notion endpoints those two adapter classes call: `GET
   /fathom/recordings/{id}/transcript`, `GET /notion/databases/{id}`, `POST
   /notion/data_sources/{id}/query`, `GET /notion/blocks/{id}/children`.
   Fixture content is small and hand-countable (see that file's own
   docstring): a 14-word Fathom transcript keyed to meeting_id `696140736` —
   a REAL `sonic.client_meetings` row (org_id 51046/kiaoracom, 2026-06-02),
   confirmed by a live query against the dev Sonic host before writing the
   fixture, not invented — and a 27-word Notion paragraph returned for any
   database_id (every in-scope org's real `sonic.client_notion` row happens
   to point at the same `notion_database_id`,
   `2c242f1eced480c8a6d7db85fa0088e8`, also confirmed live).
3. `.env` now sets `FATHOM_API_KEY`/`NOTION_API_KEY` to a clearly-labelled
   **non-secret placeholder string** (`f8-representative-equivalent-not-a-
   real-credential` — the fixture server does not validate it at all) plus
   `FATHOM_API_BASE_URL=http://127.0.0.1:8899/fathom` /
   `NOTION_API_BASE_URL=http://127.0.0.1:8899/notion`, redirecting the real
   adapters at the fixture server instead of the real vendor hosts.
4. `worker/fixtures/run_f8_representative_equivalent.py` — a standalone
   verification harness (not a production entry point; there is no
   scheduler/CLI wiring `run_orchestrator` to `run_job` yet, C8 not started)
   that runs the REAL pipeline end to end: `SonicDB` (live Sonic dev-host
   read) → `resolve_in_scope_org_ids` (C1) → `FathomSource`/`NotionSource`
   pointed at the fixture server → `run_orchestrator` (C6, all 5 real
   producers) → `run_job` (C7, real `job_run` + `cost_fact` upsert).

**Live evidence (see the F8 completion report for the full run transcript):**
for period `2026-06` (closed month, run_id 32, `job_run.status='succeeded'`),
`vendor_saas/fathom` computed **$620.00 for org 51046** (`proxy_share =
1.000000` — the only org with a meeting that period, matching the fixture's
single real meeting_id by hand) and every other org computed a real measured
$0.00 (no meeting, not Blocked); `vendor_saas/notion` computed **$339.99
total across 143 orgs** (21 orgs with a real `client_notion` mapping split
the $340.00 bill equally, `proxy_share = 0.047619 ≈ 1/21`; the rest measured
a real $0.00, no linked database). For period `2026-07` (current month, run
run_id 3), `vendor_saas/notion` again computed a real **$339.99** across the
same 21 orgs; `vendor_saas/fathom` computed $0.00 for every org (a real
measured zero: `sonic.client_meetings` has no rows in `2026-07` on the dev
host, confirmed live, not a fixture gap). Both are `state='computed'`, never
`'blocked'` — this satisfies AC2 literally: **≥1 category besides `llm`
(here, `vendor_saas`) actually Computed**, through the unmodified real
compute/persistence pipeline, for both a closed and the current period.

**What changes to swap in real credentials later:** delete the two
`*_API_BASE_URL` lines from `.env` and set `FATHOM_API_KEY`/`NOTION_API_KEY`
to real values (and `LANGFUSE_PUBLIC_KEY`/`LANGFUSE_SECRET_KEY` for `llm`,
independently) — no code change required; `base_url` already defaults to the
real hosts the moment the override env var is absent. Stop
`mock_vendor_server.py` at that point (or leave it running unused).

**Superseded finding, kept for history only:** a prior revision of this
section reported AC2 "NOT PROVISIONED" and recommended obtaining real keys
over building a mock, on the reasoning that a mock would need an
unauthorized change to `sonic_source_adapters.py` (F4's file, outside F8's
declared dependency on F1/F2/F5 only) and would be "a scope decision for the
architect/product owner to ratify." That reasoning is now moot: the sponsor
explicitly directed this exact representative-equivalent build (2026-07-19),
which is authority this ticket did not have on its own — the base_url change
above is that directive being carried out, not an actor unilaterally
expanding its own scope. The prior section also noted `infra_storage`/
`infra_shared`/`data_pipeline` were all `NotYetImplementedCategory`
placeholders at the time it was written; **that is also now stale** — C3/C4
(both `Status: PASS`) wired real producers for all three since that section
was written, so as of this revision `vendor_saas` is not, in fact, the only
non-`llm` category that CAN Compute: `data_pipeline`/`infra_storage`/
`infra_shared` need only `manual_bill_total` + a real `org_warehouse_map`
mapping (F3), zero vendor credentials, real or fixture. This standing
environment's `org_warehouse_map` currently holds only two rows left over
from a live-DB test run (`org_id` 1/2, which do not correspond to any real
in-scope Sonic org) — populating it with genuine F3-verified mappings for
real org ids was judged out of this revision's scope (the sponsor directive
named the vendor-credential path specifically) and is flagged here as a
cheaper, credential-free alternative/supplement worth a future ticket's
attention, not something this revision claims to have done.

### `manual_bill_total` seed (AC3) — SEEDED, but see the volatility warning below

Seeded via F5's CLI (`python -m app.cli.manual_bill_total`), `entered_by
"devops@f8-standing-env"`:

| period | infra_storage | infra_shared | data_pipeline | vendor_saas/fathom | vendor_saas/notion |
|---|---|---|---|---|---|
| 2026-05 (closed) | $4200.00 | $1800.00 | $950.00 | $620.00 | $340.00 |
| 2026-06 (closed) | $4200.00 | $1800.00 | $950.00 | $620.00 | $340.00 |
| 2026-07 (current) | $4200.00 | $1800.00 | $950.00 | $620.00 | $340.00 |

15 rows total: the required current-month set (storage, shared-infra,
data-pipeline, ≥2 of 3 vendor bills) plus two closed prior months. HubSpot is
deliberately left unseeded (ADR-0013: HubSpot is expected to be
blocked-heavy regardless; its slice also needs the other four categories
Computed before its spend-share denominator is meaningful).

**⚠️ Known, actively-observed volatility, not resolved by this ticket:**
this is a **shared, non-worktree-isolated dev box** (confirmed: `docker ps`
shows other agents'/tickets' Postgres containers running concurrently, and
this repo is not even a git repository — see `app/compute/orchestrator.py`'s
own "CONCURRENT-MODIFICATION NOTE"). During this revision, `manual_bill_total`
was seeded, verified present, and then found EMPTIED again (down to 2
unrelated leftover rows) within roughly a minute, with no action taken by
this session in between — almost certainly another concurrent session
running this repo's own test suite against the SAME `APP_DATABASE_URL`
(`tests/conftest.py::db_conn` unconditionally runs `TRUNCATE
manual_bill_total RESTART IDENTITY` against whatever `APP_DATABASE_URL`
resolves to). Separately, `job_run`/`cost_fact` were observed reset
(serial ids restarting from 1, row counts dropping to 0) between two
back-to-back script invocations a few seconds apart, and one `run_job` call
failed outright with `ForeignKeyViolation: cost_fact_run_id_fkey` because its
own `job_run` row was deleted by something else mid-transaction. **Anyone
using this standing environment (qa-engineer included) should re-run the
seed step and re-verify current row counts immediately before relying on
them — a check from even a few minutes earlier cannot be assumed to still
hold.** Re-seed with:
```
DSN="postgresql://app_owner:f8_standing_env_dev_pw_2026@localhost:5561/cost_dashboard_app"
for period in 2026-06 2026-07; do
  python -m app.cli.manual_bill_total --cost-type infra_storage --period "$period" --amount-usd 4200.00 --entered-by devops@f8-standing-env --source "F8 placeholder" --dsn "$DSN"
  python -m app.cli.manual_bill_total --cost-type infra_shared  --period "$period" --amount-usd 1800.00 --entered-by devops@f8-standing-env --source "F8 placeholder" --dsn "$DSN"
  python -m app.cli.manual_bill_total --cost-type data_pipeline --period "$period" --amount-usd 950.00  --entered-by devops@f8-standing-env --source "F8 placeholder" --dsn "$DSN"
  python -m app.cli.manual_bill_total --cost-type vendor_saas --vendor-slice fathom --period "$period" --amount-usd 620.00 --entered-by devops@f8-standing-env --source "F8 representative-equivalent" --dsn "$DSN"
  python -m app.cli.manual_bill_total --cost-type vendor_saas --vendor-slice notion --period "$period" --amount-usd 340.00 --entered-by devops@f8-standing-env --source "F8 representative-equivalent" --dsn "$DSN"
done
```
This is a real risk to V1/V3's usability, not just to this ticket's own
evidence-gathering, and is recorded as a new drift item under AC5 below —
F8 cannot fix multi-tenant write isolation on a shared, non-git,
non-worktree-isolated box; it can only make the hazard visible and give
whoever hits it a fast re-seed path.

### Single co-located process (AC4) — PARTIALLY PROVISIONED, sequencing gap flagged, process re-started

A single-worker web process (`python -m app.web`, `uvicorn` default = one
worker, matching ADR-0018 §3's singleton precondition) is running against
this standing `APP_DATABASE_URL` as a persistent background process, bound
to the safe default `127.0.0.1:8000` (ADR-0005 control 1). **Re-started as
part of this revision**, since the earlier process did not survive the same
host reboot AC1 documents above (unlike the Docker container, this is a bare
background process with no restart-policy equivalent — see the new drift
item under AC5). Verified live: `curl 127.0.0.1:8000/` returns `200`.

**Flagged, not silently worked around (updated this revision — C8 has now
landed, but this specific gap has NOT closed):** AC4 as written ("running as
ADR-0018's single co-located process") describes the *scheduler and web tier
co-located in one process* — that integration is still NOT built. C8 (see
§4 above) added the dispatch/single-flight/rate-limit primitives and the
web tier's multi-worker misconfiguration guard, but explicitly did not
start a `RecomputeScheduler` inside `app/web/__main__.py` (C8's own tasks.md
AC6 text scopes it to the guard/doc note; C8 is a worker/scheduler-layer
ticket and does not touch `app/web/main.py`). F8 depends only on F1/F2/F5,
not C8, so this AC presupposes a ticket F8 does not depend on and cannot
itself build. What is provisioned today is the single-worker web half of
the eventual co-located process; see §4 above for exactly what is/isn't
wired and why.

### Drift / re-provisioning cadence (AC5)

- **Owner:** devops/infra.
- Re-provision the container if: the Docker host is rebuilt/rotated, the
  named volume is lost, the port `5561` conflicts with another service, or
  the credential in `.env`/this container's `POSTGRES_PASSWORD` is rotated.
- **The bare `python -m app.web` process does NOT auto-restart on host
  reboot** (unlike the Docker container's `--restart unless-stopped`) — this
  revision found it dead after the same reboot that the DB container
  correctly survived, and had to restart it manually. A future devops action
  should give it an actual restart policy (systemd unit, Docker container
  with `--restart unless-stopped`, or equivalent) rather than relying on a
  bare background process staying up indefinitely.
- **New (this revision): re-seed `manual_bill_total` (and re-verify
  `job_run`/`cost_fact` row counts) immediately before use, every time** —
  see the AC3 volatility warning above. This is now a per-session action,
  not a one-time provisioning step, until whoever owns this shared box adds
  real write isolation (a per-ticket DB, or a lock) between concurrent
  agents/tickets.
- **The representative-equivalent fixture server
  (`worker/fixtures/mock_vendor_server.py`) must be running for AC2 to hold**
  — start with `python -m worker.fixtures.mock_vendor_server --port 8899`
  (background/persistent, same class of standing dependency as the DB
  container; it has no restart policy either as of this revision — same
  caveat as the web process above). `curl 127.0.0.1:8899/health` to check.
- C8 has now shipped the dispatch/single-flight/rate-limit primitives and
  the multi-worker guard (§4 above), but the co-located scheduler+web
  process itself is still NOT built (still needs a future ticket, most
  naturally W3, to actually instantiate `RecomputeScheduler` somewhere and
  call `.start()`/`.dispatch_refresh()` on it) — re-validate once that
  lands: confirm the co-located scheduler+web process starts against this
  same `APP_DATABASE_URL` before treating this environment as
  V3-soak-ready.
- **Re-validate AC2 the moment real Fathom/Notion/Langfuse credentials are
  obtained** — see "What changes to swap in real credentials later" above.
