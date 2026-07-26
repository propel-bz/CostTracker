# App-owned datastore

Separate PostgreSQL database from Sonic production (ADR-0001). Configured via
`APP_DATABASE_URL` (never `SONIC_DATABASE_URL`).

## Migrations

```
python -m app.db.migrate                 # applies app/db/migrations/*.sql in order
python -m app.db.migrate --dsn <url>     # override APP_DATABASE_URL for this run
```

Re-runnable: applied filenames are tracked in `schema_migrations`; already-applied
files are skipped.

**F1 (v1 schema): `0001`-`0006` applied, `0007`/`0008` held out.** The default
`run_migrations()` sweep applies exactly the six v1 tables from plan.md's Data
Model Changes: `manual_bill_total` (`0001`), `job_run` (`0002`), `cost_fact`
(`0003_cost_fact.sql`), `unattributed_llm` (`0004_unattributed_llm.sql`),
`allocation_rule` (`0005`), `org_warehouse_map` (`0006`). `login_session`
(`0007`) and `finops_role_grant` (`0008`) exist on disk (deferred auth,
R14/R15, ADR-0002 `deferred`) but are listed in `app/db/migrate.py`'s
`HELD_OUT_MIGRATIONS` and are **not** applied by default -- ADR-0005 control 4
requires their absence from both `schema_migrations` and the live schema
(verified by `tests/test_app_datastore_schema.py` AC5; independently
re-checked by tasks.md V4). Pass `--include-held-out` (CLI) or
`include_held_out=True` (`run_migrations()`) to apply them once ADR-0002's
auth work resumes.

Filenames are not perfectly sequential (`0004` currently holds T9's
`unattributed_llm`, not a T5 table) because T5 landed concurrently with T9 and
T14, both of which needed a table T5 also owns and created it directly ahead
of T5 (same precedent). `CREATE TABLE IF NOT EXISTS` means whichever
migration for a given table actually runs first wins its exact column
constraints; T9's `unattributed_llm.run_id` is `NOT NULL` where an earlier,
now-removed T5 draft of the same table used a nullable `run_id` -- this was
not reconciled column-by-column, only de-duplicated at the table level.
Recorded as a concurrency finding in the T5 completion report, not silently
resolved.

Every nullable-`vendor_slice` UNIQUE key (`cost_fact`, `manual_bill_total`) is
implemented as two partial unique indexes rather than a single table-level
`UNIQUE(...)` constraint, because Postgres does not treat two NULLs as equal
in a unique constraint -- a literal `UNIQUE(org_id, cost_type, vendor_slice,
period)` would silently accept duplicate rows for every cost_type other than
`vendor_saas` (where vendor_slice is NULL by design). See the `0003_cost_fact.sql`
header comment for the full explanation. This is a deviation from plan.md's
literal DDL wording, not from its intended constraint behaviour, and is
flagged as such in the T5 completion report.

## manual_bill_total -- offline entry only (R6, I5, T14)

`manual_bill_total` is **never written by the dashboard app**. Finops enters
monthly totals for `infra_storage`, `infra_shared`, `data_pipeline`, and each
`vendor_saas` slice (`fathom`/`notion`/`hubspot`) through one of two offline
paths:

### 1. CLI (preferred)

```
python -m app.cli.manual_bill_total \
    --cost-type infra_storage \
    --period 2026-07 \
    --amount-usd 4200.00 \
    --entered-by "finops@example.com" \
    --source "Azure invoice INV-2026-07-storage.pdf"

python -m app.cli.manual_bill_total \
    --cost-type vendor_saas --vendor-slice hubspot \
    --period 2026-07 --amount-usd 890.00 \
    --entered-by "finops@example.com" \
    --source "HubSpot invoice #4471"
```

Re-running for the same `(cost_type, vendor_slice, period)` updates the
existing row (amount, entered_by, entered_at, source) rather than erroring or
duplicating -- this is a deliberate correction path, matching the upsert
discipline used elsewhere in this app.

### 2. Documented direct-insert procedure (fallback, e.g. CLI unavailable)

Connect with `psql "$APP_DATABASE_URL"` and run:

```sql
INSERT INTO manual_bill_total
    (cost_type, vendor_slice, period, amount_usd, entered_by, source)
VALUES
    ('infra_storage', NULL, '2026-07-01', 4200.00, 'finops@example.com',
     'Azure invoice INV-2026-07-storage.pdf')
ON CONFLICT (cost_type, period) WHERE vendor_slice IS NULL
DO UPDATE SET
    amount_usd = EXCLUDED.amount_usd,
    entered_by = EXCLUDED.entered_by,
    entered_at = now(),
    source     = EXCLUDED.source;

-- vendor_saas slices target the other partial unique index:
INSERT INTO manual_bill_total
    (cost_type, vendor_slice, period, amount_usd, entered_by, source)
VALUES
    ('vendor_saas', 'hubspot', '2026-07-01', 890.00, 'finops@example.com',
     'HubSpot invoice #4471')
ON CONFLICT (cost_type, vendor_slice, period) WHERE vendor_slice IS NOT NULL
DO UPDATE SET
    amount_usd = EXCLUDED.amount_usd,
    entered_by = EXCLUDED.entered_by,
    entered_at = now(),
    source     = EXCLUDED.source;
```

`period` is always the first of the month (ADR-0003). `entered_at` defaults to
`now()` on insert and is force-refreshed to `now()` on update, so it always
reflects the most recent entry.

### Why not the dashboard?

Explicit persona/requirement decision (R6, I5): manual totals come from
finops's own bill-review workflow outside this app. The dashboard is
**read-only** with respect to manual_bill_total -- no route, form, or API
endpoint in the web layer may accept one (T14 AC3). This is enforced by
`tests/test_no_dashboard_manual_total_route.py`, a static guard that scans
`app/` for any web-route code touching `manual_bill_total`.

## Compute-layer read (T14 AC2)

`app/compute/manual_totals.py` is how the (future) orchestrator resolves a
manual-total-gated cell:

```python
from app.compute.manual_totals import resolve_category_total

state, value = resolve_category_total(conn, "infra_storage", None, period)
# state == "computed" -> value is the Decimal amount_usd (may be 0.00)
# state == "blocked"  -> value is a human-readable reason string
```

The decision is made purely on **row presence**, never on `amount_usd`'s
value/truthiness: a $0.00 entry is Computed, a missing row is Blocked.

## org_warehouse_map -- verified org->warehouse-schema mapping (F3)

`org_warehouse_map` is **never** populated by deriving a schema name from
`org.domain` in code (rejected as unverified string derivation, RK3). It is
populated only by running the engineering-verification script, which
cross-checks each in-scope org's candidate schema against live `pg_namespace`
+ `information_schema.tables` (+ an `org_id` backlink where available) before
writing a row, and always sets `verified_by`/`verified_at`:

```
python -m app.cli.verify_org_warehouse_map [--dsn APP_DATABASE_URL] [--dry-run]
```

Every in-scope org gets exactly one active row -- either a confirmed
`warehouse_schema` or an explicit recorded no-schema state (`warehouse_schema
IS NULL`, still a row) -- never silent absence; `app/compute/storage_shared_infra.py`
and `app/compute/data_pipeline.py` treat "no active row at all" as "not yet
verified" and Block, distinct from a verified no-schema state, which they
also Block but with the reviewed reason. Re-running the script is idempotent
(upserts the active row per org).

**Re-verification cadence (F3 AC5):** org/schema mappings drift independently
of the compute schedule (new client warehouses provisioned, tenants
decommissioned) -- this is not one-and-done. See the full stated cadence in
`app/cli/verify_org_warehouse_map.py`'s module docstring: monthly at minimum,
plus on new-org onboarding, plus immediately before any closed-month backfill
sweep. Not scheduler-enforced in v1 -- an operational runbook item.
