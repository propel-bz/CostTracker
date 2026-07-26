-- T5: org_warehouse_map -- verified org -> warehouse-schema mapping (RK3).
-- T5 owns only the table shape; T4 owns population and per-row verification.
--
-- Traces: R2, R5 (spec.md); Data Model Changes, RK3 (plan.md).

CREATE TABLE IF NOT EXISTS org_warehouse_map (
    id               BIGSERIAL PRIMARY KEY,

    org_id           INTEGER NOT NULL,

    -- NULL = explicitly verified "this org has no warehouse schema" (T4
    -- AC2's "recorded no-schema state"), distinct from an org simply being
    -- absent from this table altogether (which T4 AC2 forbids).
    warehouse_schema TEXT,

    verified_by      TEXT NOT NULL,
    verified_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    active           BOOLEAN NOT NULL DEFAULT true
);

-- Supports T4 AC2 ("exactly one active warehouse_schema row OR a recorded
-- no-schema state" per org): at most one active mapping row per org_id.
-- Not literally spelled out in T5's own AC text, added now because it is
-- free to add here and prevents a future T4 data-integrity bug; flagged as
-- an addition beyond the literal AC wording.
CREATE UNIQUE INDEX IF NOT EXISTS org_warehouse_map_uniq_active_org
    ON org_warehouse_map (org_id)
    WHERE active;
