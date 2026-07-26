"""Persistence for org_warehouse_map (T4): upsert + read of the verified
org -> warehouse-schema mapping (RK3), and the reader T10/T11 will use to
decide whether an in-scope org's storage/shared-infra/data-pipeline cell is
computable or must block (T4 AC4).

Table shape lives in app/db/migrations/0006_org_warehouse_map.sql (T5's
scope: "T5 owns only the table shape; T4 owns population and per-row
verification" per that migration's header comment). This module owns
population/read (T4's scope) against that existing shape; it does not
create or alter the table.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

# The exact `verified_by` string F3's real engineering-verification tool
# (app/cli/verify_org_warehouse_map.py) writes on every genuine population
# pass. Defined here (not duplicated in the CLI) so every reader that needs
# to distinguish a real F3-verified row from ANY other writer (ad-hoc
# scripts, test fixtures, a future second tool) -- e.g.
# app/web/costs_api.py's org-scope readers -- imports the SAME constant the
# CLI writes, and the two can never silently drift apart. See the incident
# this constant was added to close: `tests/test_org_warehouse_map.py` and
# `tests/test_storage_shared_infra.py` wrote `verified_by='test-suite'` rows
# for real production org_ids directly against the shared APP_DATABASE_URL,
# which `costs_api.py` (filtering only on `active`) then rendered on the
# live `/totals` dashboard as if they were genuine F3 verifications.
GENUINE_F3_VERIFIED_BY = (
    "T4-engineering-verification-script (live Sonic prod pg_namespace + table-count cross-check)"
)


@dataclass(frozen=True)
class OrgWarehouseMapping:
    org_id: int
    warehouse_schema: Optional[str]  # None = verified "no schema" state (T4 AC2/AC4)
    verified_by: str
    active: bool = True


_UPSERT_SQL = """
    INSERT INTO org_warehouse_map (org_id, warehouse_schema, verified_by, verified_at, active)
    VALUES (%(org_id)s, %(warehouse_schema)s, %(verified_by)s, now(), %(active)s)
    ON CONFLICT (org_id) WHERE active
    DO UPDATE SET
        warehouse_schema = EXCLUDED.warehouse_schema,
        verified_by = EXCLUDED.verified_by,
        verified_at = now(),
        active = EXCLUDED.active
    RETURNING (xmax = 0) AS inserted
"""


def upsert_org_warehouse_mapping(conn, mapping: OrgWarehouseMapping) -> bool:
    """Insert or update the active org_warehouse_map row for mapping.org_id.

    Targets the partial unique index `org_warehouse_map_uniq_active_org`
    (org_id) WHERE active, created in T5's migration -- so re-running
    verification for the same org is idempotent (never duplicates a row,
    always updates verified_at to the latest verification pass), matching
    the upsert discipline used elsewhere in this app (cost_fact,
    manual_bill_total).

    Returns True on a fresh INSERT, False when an existing active row was
    updated in place (Postgres's `xmax = 0` upsert marker).
    """
    with conn.cursor() as cur:
        cur.execute(
            _UPSERT_SQL,
            {
                "org_id": mapping.org_id,
                "warehouse_schema": mapping.warehouse_schema,
                "verified_by": mapping.verified_by,
                "active": mapping.active,
            },
        )
        (was_insert,) = cur.fetchone()
    return was_insert


def get_active_mapping(conn, org_id: int) -> Optional[OrgWarehouseMapping]:
    """Read the active org_warehouse_map row for org_id.

    Returns None only if org_id has NO active row at all (a data-integrity
    gap T4 AC2 forbids for in-scope orgs -- callers such as T10/T11 should
    treat None as "not yet verified", distinct from an
    OrgWarehouseMapping(warehouse_schema=None, ...) result, which is the
    correctly-recorded "verified: no schema" state.
    """
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT org_id, warehouse_schema, verified_by, active
            FROM org_warehouse_map
            WHERE org_id = %s AND active
            """,
            (org_id,),
        )
        row = cur.fetchone()
    if row is None:
        return None
    return OrgWarehouseMapping(org_id=row[0], warehouse_schema=row[1], verified_by=row[2], active=row[3])
