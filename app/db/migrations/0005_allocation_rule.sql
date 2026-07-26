-- T5: allocation_rule -- per-category allocation method, for the read-only
-- rules view (R10). RK4: the Fathom/Notion word-count proxy must be stated
-- as provisional/unbenchmarked in `description` (T25's concern, not
-- enforced at the schema level).
--
-- Traces: R10 (spec.md); Data Model Changes, RK4 (plan.md).

CREATE TABLE IF NOT EXISTS allocation_rule (
    id           BIGSERIAL PRIMARY KEY,

    cost_type    TEXT NOT NULL CHECK (
                     cost_type IN ('llm', 'infra_storage', 'infra_shared', 'data_pipeline', 'vendor_saas')
                 ),
    vendor_slice TEXT CHECK (vendor_slice IN ('fathom', 'notion', 'hubspot')),
    CONSTRAINT allocation_rule_vendor_slice_matches_cost_type CHECK (
        (cost_type = 'vendor_saas') = (vendor_slice IS NOT NULL)
    ),

    method_name  TEXT NOT NULL,
    description  TEXT,

    -- No UNIQUE(cost_type, vendor_slice) here, deliberately: `active` exists
    -- so a method can be superseded (new row, old row active=false) without
    -- losing history, so more than one row per (cost_type, vendor_slice) is
    -- expected over time.
    active       BOOLEAN NOT NULL DEFAULT true
);
