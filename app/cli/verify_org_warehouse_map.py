#!/usr/bin/env python3
"""Engineering verification + population of org_warehouse_map (T4).

Replaces the PoC's unconfirmed domain-stripping derivation
(`warehouse_schema_for`, flagged in poc_org_cost_allocation.py and RK3 in
plan.md) with an explicit, evidenced verification pass: for every in-scope
org (R5: `sonic.organisation WHERE active` minus 65/780), this script
queries Sonic prod read-only (via worker.db.sonic.sonic_connection -- T6's
enforced read-only + bounded-timeout connection, the same choke point every
other Sonic-prod reader in this app uses) for:

  (a) whether a pg_namespace schema matching the org's domain exists,
  (b) how many tables it actually has (information_schema.tables), and
  (c) where available, an org_id backlink recorded inside the schema
      itself (`<schema>.customer_journey_websites`),

then upserts exactly one row per in-scope org into org_warehouse_map with
verified_by/verified_at set (T4 AC1), recording either an active schema
mapping or an explicit no-schema state -- never leaving an org silently
absent from the table (T4 AC2).

It also reports any client-warehouse-shaped schema in pg_namespace that no
org's domain matches ("orphan" schemas, e.g. `wellrank` -- see the T4
completion report for why its table-name shape does not match the
connector-ingested pattern every real client warehouse has), so an
unmapped schema is surfaced for human review, not silently ignored.

Usage:
    python -m app.cli.verify_org_warehouse_map [--dsn APP_DATABASE_URL] [--dry-run]

--dry-run performs the full Sonic-prod verification pass and prints the
resulting mapping + evidence, without opening a connection to the app-owned
datastore or writing anything.

Re-verification cadence (T4/F3 AC5)
------------------------------------
`org_warehouse_map` is populated by this human-triggered script, not by the
6h automated worker cadence (worker/scheduler.py, C8's ADR-0006 always-on
timer) -- orgs and schemas drift independently of the compute schedule, so
a one-and-done population goes stale silently (a new client's warehouse
gets provisioned, a tenant is decommissioned, a schema gets renamed). Rerun
this script:

  1. On a standing MONTHLY cadence at minimum, aligned with the ADR-0003
     period boundary that every downstream compute run keys off of --
     stale-schema drift is caught before the next period's numbers are
     produced, not after.
  2. Whenever `sonic.organisation` gains a new active org (onboarding) --
     it must get an org_warehouse_map row (mapped or explicit no-schema)
     before the next compute run, or it silently falls through T10/T11's
     "not yet verified" Blocked path with a generic reason instead of a
     reviewed one.
  3. Before any backfill/closed-month recompute sweep (ADR-0021/0023,
     C13) that targets a period far enough in the past that the org list
     may have looked different at that time -- re-verification is against
     CURRENT live state (`verified_at` = now), not the target period, so
     an operator should re-run this immediately before a large backfill to
     bound the staleness window.

Idempotent (`upsert_org_warehouse_mapping` updates the existing active row
in place, see app/persistence/org_warehouse_map.py) -- safe to rerun on this
cadence with no risk of duplicate/orphaned rows. There is no code-level
enforcement of the cadence in v1 (no scheduled job runs this script); it is
an operational runbook item, owned by whoever operates this app, the same
class of documented-not-enforced precondition as worker/DEPLOYMENT.md's
deploy preconditions.
"""
from __future__ import annotations

import argparse
import sys
from typing import Dict, Optional, Set

from app.db.connection import get_connection
from app.persistence.org_warehouse_map import (
    GENUINE_F3_VERIFIED_BY,
    OrgWarehouseMapping,
    upsert_org_warehouse_mapping,
)
from app.verification.org_warehouse_verification import (
    SchemaFacts,
    SonicOrg,
    in_scope_orgs,
    verify_all,
)
from worker.db.sonic import sonic_connection

# Kept as a module-level alias (not a second definition) so this file's own
# historical name for the constant still works for anything importing
# `VERIFIED_BY` from here -- the single source of truth is now
# app.persistence.org_warehouse_map.GENUINE_F3_VERIFIED_BY (see that
# module's docstring for why: app/web/costs_api.py's live-dashboard org-scope
# filter needs to import the exact same value this CLI writes).
VERIFIED_BY = GENUINE_F3_VERIFIED_BY

# Schema-name-shaped namespaces in pg_namespace that are known, reviewed,
# non-client-warehouse schemas -- excluded from "orphan schema" reporting so
# ordinary system schemas don't spam the review output. See the T4
# completion report for the live pg_namespace enumeration this came from.
_KNOWN_NON_CLIENT_SCHEMAS = {
    "campaigns", "cron", "drizzle", "kms", "propel", "public", "sonic",
    "superset", "error_schema", "new_org_schema", "test_schema",
    "valid_schema_name",
}


def fetch_sonic_orgs(sonic_conn) -> list:
    with sonic_conn.cursor() as cur:
        cur.execute("SELECT id, domain, name, active FROM sonic.organisation ORDER BY id")
        return [SonicOrg(org_id=r[0], domain=r[1], name=r[2], active=r[3]) for r in cur.fetchall()]


def fetch_pg_namespace_schemas(sonic_conn) -> Set[str]:
    with sonic_conn.cursor() as cur:
        cur.execute(
            "SELECT nspname FROM pg_namespace "
            "WHERE nspname NOT IN ('pg_catalog', 'information_schema', 'pg_toast') "
            "AND nspname NOT LIKE 'pg_temp%%' AND nspname NOT LIKE 'pg_toast_temp%%'"
        )
        return {r[0] for r in cur.fetchall()}


def fetch_table_count(sonic_conn, schema: str) -> int:
    with sonic_conn.cursor() as cur:
        cur.execute(
            "SELECT count(*) FROM information_schema.tables WHERE table_schema = %s",
            (schema,),
        )
        return cur.fetchone()[0]


def fetch_org_id_backlink(sonic_conn, schema: str) -> Optional[int]:
    """Look for a direct org_id inside the candidate schema itself, via the
    one table (see DATABASE_SCHEMA.md / T4 completion report) observed to
    carry it directly: `<schema>.customer_journey_websites(org_id, domain)`.
    Returns None if that table doesn't exist in this schema (most don't) or
    doesn't resolve to exactly one org_id -- this is corroborating evidence
    where available, not a requirement for every schema.
    """
    with sonic_conn.cursor() as cur:
        cur.execute("SELECT to_regclass(%s)", (f"{schema}.customer_journey_websites",))
        (regclass,) = cur.fetchone()
        if regclass is None:
            return None
        cur.execute(f"SELECT DISTINCT org_id FROM {schema}.customer_journey_websites")  # noqa: S608 -- schema from pg_namespace enumeration, not user input
        rows = cur.fetchall()
        if len(rows) == 1:
            return rows[0][0]
        return None  # 0 or >1 distinct org_id -- not usable as unambiguous corroboration


def gather_schema_facts(sonic_conn, candidate_schemas: Set[str], pg_namespace: Set[str]) -> Dict[str, SchemaFacts]:
    facts = {}
    for schema in candidate_schemas:
        exists = schema in pg_namespace
        table_count = fetch_table_count(sonic_conn, schema) if exists else 0
        backlink = fetch_org_id_backlink(sonic_conn, schema) if exists and table_count else None
        facts[schema] = SchemaFacts(
            exists_in_pg_namespace=exists,
            table_count=table_count,
            org_id_backlink=backlink,
        )
    return facts


def find_orphan_schemas(pg_namespace: Set[str], org_domains: Set[str]) -> Set[str]:
    """Schemas in pg_namespace that are not a known system schema and that
    no org's domain matches -- reviewed and reported, never auto-mapped
    (T4 AC1: evidenced verification, not silent derivation)."""
    return {
        s
        for s in pg_namespace
        if s not in _KNOWN_NON_CLIENT_SCHEMAS and s not in org_domains and not s.startswith("pg_")
    }


def run(app_dsn: Optional[str], dry_run: bool) -> int:
    with sonic_connection() as sonic_conn:
        all_orgs = fetch_sonic_orgs(sonic_conn)
        pg_namespace = fetch_pg_namespace_schemas(sonic_conn)
        candidates = {o.domain for o in in_scope_orgs(all_orgs)}
        schema_facts = gather_schema_facts(sonic_conn, candidates, pg_namespace)
        orphans = find_orphan_schemas(pg_namespace, {o.domain for o in all_orgs})

    mappings = verify_all(all_orgs, schema_facts)

    print(f"Verified {len(mappings)} in-scope org(s) (R5: active minus 65/780):")
    for m in mappings:
        state = m.warehouse_schema or "NO SCHEMA"
        print(f"  org {m.org_id:>4}  -> {state:22s}  {m.evidence}")

    if orphans:
        print(
            f"\nReviewed and EXCLUDED orphan schema(s) (exist in pg_namespace, no org "
            f"domain matches, not auto-mapped): {sorted(orphans)}"
        )
        print("  (see T4 completion report for the per-schema table-name-shape review)")

    if dry_run:
        print("\n--dry-run: verification only, no rows written to org_warehouse_map.")
        return 0

    app_conn = get_connection(app_dsn)
    try:
        inserted = updated = 0
        for m in mappings:
            was_insert = upsert_org_warehouse_mapping(
                app_conn,
                OrgWarehouseMapping(
                    org_id=m.org_id, warehouse_schema=m.warehouse_schema, verified_by=VERIFIED_BY
                ),
            )
            inserted += int(was_insert)
            updated += int(not was_insert)
        app_conn.commit()
    finally:
        app_conn.close()

    print(f"\norg_warehouse_map: {inserted} inserted, {updated} updated.")
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dsn", default=None, help="Override APP_DATABASE_URL for this run.")
    parser.add_argument("--dry-run", action="store_true", help="Verify and print only; write nothing.")
    args = parser.parse_args(argv)
    return run(args.dsn, args.dry_run)


if __name__ == "__main__":
    sys.exit(main())
