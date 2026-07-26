-- Org-name cache gap closure: sonic.organisation.name (a real varchar
-- column) is fetched by SonicDB.get_all_orgs() (sonic_source_adapters.py)
-- but, before this migration, was never persisted anywhere in the app-owned
-- datastore -- the web layer had only the bare numeric org_id/domain to
-- display. This table is the local, app-owned cache the web layer's
-- follow-up display work will read via app.persistence.org_name.
--
-- Traces: org-name gap-closure ticket (Sonic Cost Monitoring), following
-- org_warehouse_map's (0006) precedent for a small org-keyed local table
-- populated from a Sonic sync. A NEW table rather than a column added to
-- org_warehouse_map: org_warehouse_map is populated by a wholly separate
-- code path (app/cli/verify_org_warehouse_map.py's F3 engineering
-- verification tool, keyed on `verified_by`/`active` semantics specific to
-- that ticket), not by app.compute.orchestrator's regular sync that calls
-- get_all_orgs() -- coupling this cache's population to that unrelated
-- verification path would be the wrong dependency to introduce.
--
-- ADR-0008 forward-only discipline: this is a NEW migration file; it does
-- not edit any prior migration in place.

CREATE TABLE IF NOT EXISTS org_name (
    org_id     INTEGER PRIMARY KEY,

    -- NULL = Sonic itself has no name set for this org (sonic.organisation
    -- .name was NULL/empty at sync time). Never fabricated here -- a reader
    -- with a NULL/absent name should fall back to displaying org_id.
    name       TEXT,

    synced_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
