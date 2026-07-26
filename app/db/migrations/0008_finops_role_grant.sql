-- T5: finops_role_grant -- PENDING T1 (ADR-0002 decision gate; ADR-0002's
-- status is "proposed", not "accepted", as of this migration).
--
-- Built to plan.md's documented shape -- the architect's recommended
-- path (b): store the grant app-side, identity resolved by email lookup
-- against sonic.user (read-only) -- so downstream Foundation work is not
-- blocked on this table's mere existence. If T1 instead rules for
-- path (a) (widening sonic.user_roles.role in Sonic prod, which requires
-- a superseding ADR, a DATABASE_SCHEMA.md update, and per-run sponsor
-- confirmation before any DDL runs -- constitution rules 1 and 5), this
-- table is simply unused; that is T1's follow-up to resolve, not a reason
-- to withhold the table shape now. Regardless of which path T1 selects,
-- T17/T21 (auth code that reads/writes this table) remain BLOCKED on T1
-- signoff per tasks.md T1 AC4 -- creating this table does not unblock them.
--
-- Traces: R14, R15 (spec.md); Data Model Changes, ADR-0002 (plan.md).

CREATE TABLE IF NOT EXISTS finops_role_grant (
    id            BIGSERIAL PRIMARY KEY,
    sonic_user_id INTEGER NOT NULL,
    email         VARCHAR(255) NOT NULL,
    role          TEXT NOT NULL CHECK (role IN ('finops-admin', 'finops-read')),
    granted_by    TEXT NOT NULL,
    granted_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Not literally in T5's AC text: prevents a duplicate identical grant row.
-- Low-risk given the table's shape is itself provisional pending T1.
CREATE UNIQUE INDEX IF NOT EXISTS finops_role_grant_uniq_user_role
    ON finops_role_grant (sonic_user_id, role);
