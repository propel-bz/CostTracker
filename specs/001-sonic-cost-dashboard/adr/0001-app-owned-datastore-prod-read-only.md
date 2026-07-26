# ADR 0001: App-owned datastore; Sonic production is a read-only source

Status: accepted

## Context

The Sonic Cost Dashboard (spec 001) must produce and persist per-tenant, per-category cost
figures on a recurring schedule and serve them through its own dashboard and JSON API. The spec's
Non-Goals and Out-of-Scope sections explicitly exclude, for v1, "migrating cost data to Sonic's
shared production Postgres" and name that migration as a deliberate *later* step. The project
brief additionally requires the whole system be non-intrusive: additive, with no impact on
Sonic's performance or existing behaviour. Sonic production (`proddashboarddatabase`) is a 196 GB,
301-table, 27-schema database that also holds `kms` (key management) and user auth data.

The data the app needs from Sonic — org identity, warehouse storage bytes, pipeline row counts,
session→org, vendor org-join tables, and user records for auth — all already exist in Sonic
production and only need to be *read*.

## Decision

The dashboard owns a **separate PostgreSQL database** for all of its own state (`cost_fact`,
`manual_bill_total`, `unattributed_llm`, `job_run`, `allocation_rule`, `org_warehouse_map`,
`login_session`, and — pending ADR-0002 — `finops_role_grant`). The worker reads Sonic
production **strictly read-only** (read-only role, short `statement_timeout`, read replica if
available) and reads external HTTP APIs (Langfuse v1, Fathom, Notion). It **writes nothing** to
Sonic production. Scheduling is app-local (not `pg_cron` / Sonic's `cron` schema).

`DATABASE_SCHEMA.md` remains the source of truth for **Sonic production** and is unchanged by this
app, because this app adds no table to Sonic production. The app-owned schema is documented in
this feature's plan/design, not in `DATABASE_SCHEMA.md`.

## Consequences

- Satisfies the Non-Goal (no shared-prod migration) and the brief's non-intrusiveness guarantee;
  the app cannot corrupt or slow Sonic production because it never writes there and reads with a
  bounded, read-only footprint.
- Cost history, blocked records, and job runs are fully under this app's control and lifecycle,
  independent of Sonic release cycles.
- **Cost:** two databases to operate, and every source read is a cross-database call subject to
  Sonic prod availability. A future migration into shared prod (the deferred step) will require a
  data move and is intentionally *not* designed away here.
- Any change that would require writing to Sonic production (e.g. the `user_roles` width issue in
  ADR-0002) is treated as out-of-band and gated, precisely because this ADR establishes
  read-only as the boundary.
- This decision is hard to reverse cheaply once cost history accumulates in the app-owned store,
  which is why it is recorded rather than left implicit.
