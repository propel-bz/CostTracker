"""Persistence for org_name: local cache of sonic.organisation.name, keyed
by org_id, populated as a side effect of the regular in-scope-org sync
(`app.compute.org_scope.resolve_in_scope_orgs`, called from
`app.compute.orchestrator.run_orchestrator` on every real production run --
see that module for the wiring).

Closes the gap: `sonic.organisation.name` is a real column `SonicDB.
get_all_orgs()` now selects (sonic_source_adapters.py), but before this
module existed nothing in the app's own datastore cached it, so the web
layer had only the bare numeric org_id (and domain) to display.

Table shape lives in app/db/migrations/0013_org_name.sql, mirroring
org_warehouse_map's (0006) precedent for a small org-keyed local table
populated from a Sonic sync -- but as its OWN table rather than a column
bolted onto org_warehouse_map, because that table is populated by a wholly
separate code path (the F3 engineering-verification CLI), not by the
orchestrator's regular sync this module is fed by.
"""
from __future__ import annotations

from typing import Dict, Iterable, Optional


def upsert_org_names(conn, orgs: Iterable[dict]) -> None:
    """Idempotent upsert of org_id -> name from `SonicDB.get_all_orgs()`-
    shaped rows (each a dict with at least `org_id` and `name` keys; `domain`
    and any other key, if present, is ignored here).

    Re-running for the same org_id UPDATEs in place (never duplicates) --
    a name can genuinely change over time in Sonic, so a re-sync must apply
    the latest value, not just the first-ever-seen one. An org whose `name`
    is None/empty is stored as NULL, never fabricated -- callers of
    `get_org_names` below should fall back to displaying org_id for any
    org_id absent from the result, or present with a NULL name.

    No-ops (does not open a cursor) when `orgs` is empty, matching this
    codebase's existing "skip a query for empty input" convention (e.g.
    `get_org_names` below, `SonicDB.get_session_org_map`).
    """
    rows = [(int(o["org_id"]), (o.get("name") or None)) for o in orgs]
    if not rows:
        return
    with conn.cursor() as cur:
        cur.executemany(
            """
            INSERT INTO org_name (org_id, name, synced_at)
            VALUES (%s, %s, now())
            ON CONFLICT (org_id) DO UPDATE SET
                name = EXCLUDED.name,
                synced_at = now()
            """,
            rows,
        )


def get_org_names(conn, org_ids: Iterable) -> Dict[str, Optional[str]]:
    """Bulk org_id -> name lookup for the web layer (the follow-up
    frontend-developer ticket's consumer).

    Returns a dict keyed by org_id as a string (matching `SonicDB.
    get_all_orgs()`'s own `org_id` string shape), for exactly the org_ids in
    `org_ids` that have a row in `org_name`. An org_id with no row in
    `org_name` at all (never synced) is simply absent from the returned
    dict -- distinct from a synced-but-nameless org, which IS present with
    value None. Either way, a caller should fall back to displaying the bare
    org_id itself when this dict doesn't map it to a non-None name.
    """
    ids = [int(oid) for oid in org_ids]
    if not ids:
        return {}
    with conn.cursor() as cur:
        cur.execute(
            "SELECT org_id, name FROM org_name WHERE org_id = ANY(%s)",
            (ids,),
        )
        return {str(r[0]): r[1] for r in cur.fetchall()}
