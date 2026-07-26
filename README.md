# CostTracker

Per-tenant cost attribution for a multi-tenant SaaS platform ("Sonic"): a read-only dashboard
and API that answer *"what does this customer cost us to serve?"* by attributing spend across
LLM/embedding usage, shared infrastructure, per-client data pipelines, and third-party vendor
bills — broken down per organisation, per cost category, and over time.

> **Confidentiality note:** this history has been reviewed to exclude internal/confidential
> planning documents and screenshots that rendered live customer financial data. The remaining
> specs/docs describe the system's design and reference customer organisations by their
> anonymized-looking internal schema identifiers as part of documenting real production
> incidents this project resolved.

## What this is

Sonic can see its total cloud/vendor spend but couldn't previously attribute it per customer —
so it couldn't judge account profitability, price with confidence, or catch a single tenant
driving disproportionate cost. This project closes that gap: it reads billing/usage data from
existing sources (Azure, OpenAI, Anthropic, Langfuse, Sonic's own Postgres, and several
per-client SaaS vendors), attributes or allocates each dollar to an owning organisation, and
exposes the result through an admin-only web dashboard and a JSON API.

It is purely observational — it reads from existing systems and writes only into its own
datastore. It never sits in the request or job path of the platform it measures, and it never
writes to the production database it reads from.

## Cost categories

| Category | How it's attributed |
|---|---|
| **LLM** (`llm`) | Each vendor's real Admin Cost API total (OpenAI, Anthropic), split across orgs by that org's share of Langfuse-measured session cost for that vendor. |
| **Infra: storage** (`infra_storage`) | Measured directly per-org via `pg_total_relation_size` on each org's warehouse schema. |
| **Infra: shared** (`infra_shared`) | A manually-entered monthly bill, allocated by a documented, defensible proxy key. |
| **Data pipeline** (`data_pipeline`) | Per-client ingestion/processing cost, proxied by measured row-share where a signal exists. |
| **Vendor / SaaS** (`vendor_saas`) | Manual monthly bill totals (Fathom, Notion, HubSpot, Customer.io) split by a per-vendor proxy metric (e.g. meeting count, linked-database count, delivered-email count). |
| **Vendor usage** (`vendor_usage`) | Direct usage × published rate for vendors billed that way (Parallel.ai, E2B) — not a shared-bill split. |
| **Azure infra** | Live-fetched via Azure's ARM/Monitor/Retail Prices APIs, classified into infra/data-pipeline buckets. |

Every dollar lands in one of `direct` (exact measurement), `measured-proportional` (an exact,
fully-enumerated local measurement splitting a real aggregate), or `allocated` (a documented
proxy split) — categories are always labeled `computed` or `blocked` (with a stated reason),
never silently estimated as `$0`.

## Architecture

```
app/
  compute/     # Pure cost-computation logic, one module per category/vendor
  persistence/ # cost_fact / job_run / manual_bill_total DB writes (this app's own datastore)
  db/          # Schema migrations for the app-owned Postgres instance
  web/         # FastAPI dashboard + JSON API (app/web/__main__.py: `python -m app.web`)
  cli/         # Operator CLIs (manual bill entry, warehouse-map verification, coverage checks)
  verification/
worker/
  scheduler.py # Recompute cadence, single-flight lock, rate limiting
  db/sonic.py  # The ONE enforced entry point for reading Sonic's production database
  config.py    # Env/.env loading, statement-timeout defaults
sonic_source_adapters.py   # Sonic-read adapters (Fathom, Notion, session→org mapping, ...)
poc_anthropic_cost_usage.py, poc_azure_cost_usage.py, poc_openai_cost_usage.py
                           # Vendor Admin/Cost API clients — imported directly by app/compute/,
                           # not reimplemented there
specs/       # Spec → plan → tasks → ADR paper trail for every shipped feature
tests/       # Unit + integration test suite (pytest)
```

### The read-only guarantee

The one hard rule this whole system is built around: **the production database it reads from is
never written to, under any circumstance.** This is enforced at three independent layers, not by
trust alone:

1. **Session-level enforcement** — every connection opened via `worker/db/sonic.py` puts the
   session into a read-only transaction (`conn.set_session(readonly=True)`) and applies a bounded
   `statement_timeout` before any query runs. Exercised by real write/DDL attempts in
   `tests/test_sonic_connection.py`, which assert `psycopg2.errors.ReadOnlySqlTransaction` is
   raised.
2. **A `PreToolUse` guard hook** (`.claude/hooks/guard-prod-db-writes.sh`) mechanically blocks any
   shell command that references the production connection alongside a write/DDL-shaped SQL
   keyword — a backstop for ad-hoc commands, not the primary guarantee.
3. **A dedicated, read-only-role database credential**, provisioned independently of this
   codebase — the guarantee that holds even if every layer of code above it has a bug.

See `constitution.md` for the full non-negotiables list and `specs/001-sonic-cost-dashboard/adr/`
for the architectural decision record.

## Running it

### Locally

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt          # runtime deps
pip install -r requirements-dev.txt      # + pytest, playwright, for testing

cp .env.example .env                     # fill in real values — never commit .env
python -m app.db.migrate                 # apply schema migrations (re-runnable, no-op if current)
python -m app.web                        # serves on http://127.0.0.1:8000 by default
```

### Tests

```bash
export $(grep -v '^#' .env | xargs) 2>/dev/null   # or just export APP_DATABASE_URL
pytest -q
```

`tests/conftest.py` spins up a disposable, isolated Postgres container per test session (via
Docker) and never touches the real `APP_DATABASE_URL`/`SONIC_DATABASE_URL` values, even if they're
set in `.env` — see that file's own module docstring (INC-001) for why.

### Docker

```bash
docker build -t costtracker .
docker run --rm -p 8000:8000 \
  -e WEB_HOST=0.0.0.0 -e WEB_ALLOW_PUBLIC_BIND=true \
  -e APP_DATABASE_URL=postgresql://... \
  costtracker
```

`WEB_HOST` defaults to loopback-only and refuses an all-interfaces bind unless
`WEB_ALLOW_PUBLIC_BIND` is explicitly set — a deliberate, config-enforced safety default (this
service ships without authentication in v1, relying on network-level isolation). See the
`Dockerfile` for the full rationale and the one-off migration-command invocation.

## Status

This is a v1 build: unauthenticated, intended to run only on a trusted internal network (see
`worker/DEPLOYMENT.md` for the deployment preconditions this assumes). Known, tracked gaps — not
hidden — are recorded in `specs/*/adr/` and this repo's own audit trail; nothing here claims to be
a finished, fully-reconciled financial system. See `specs/001-sonic-cost-dashboard/` onward for
the full requirement → design → implementation → verification trail behind every shipped piece.
