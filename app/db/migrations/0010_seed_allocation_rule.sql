-- F6: seed allocation_rule with one active method per category/slice, in
-- plain language, for the read-only allocation-method view (R10).
--
-- 0005_allocation_rule.sql created the table shape only and explicitly
-- deferred this content: "RK4: the Fathom/Notion word-count proxy must be
-- stated as provisional/unbenchmarked in `description` (T25's/F6's concern,
-- not enforced at the schema level)." This migration is that content,
-- authored as a NEW forward-only file (ADR-0008 precedent from 0004/0009)
-- rather than editing 0005 in place, since 0005 may already be applied and
-- recorded in schema_migrations in a standing environment -- an in-place
-- edit there would silently never run.
--
-- Traces: R10 (spec.md); Data Model Changes, RK4 (plan.md); F6 (tasks.md).

-- AC1 ("one active method per category/slice") is not just descriptive --
-- enforce it. Same dual-partial-index pattern as cost_fact/manual_bill_total
-- (0001/0003) and the same precedent 0006 set for org_warehouse_map's
-- "at most one active row" rule: two NULLs are not equal under a plain
-- Postgres UNIQUE, so vendor_saas rows (vendor_slice NOT NULL) and the four
-- non-vendor categories (vendor_slice NULL) need separate partial indexes.
CREATE UNIQUE INDEX IF NOT EXISTS allocation_rule_uniq_active_vendor
    ON allocation_rule (cost_type, vendor_slice)
    WHERE active AND vendor_slice IS NOT NULL;

CREATE UNIQUE INDEX IF NOT EXISTS allocation_rule_uniq_active_non_vendor
    ON allocation_rule (cost_type)
    WHERE active AND vendor_slice IS NULL;

-- AC1: LLM is direct usage, explicitly distinguished from the four
-- pooled/manual categories (design.md R10 Edge case).
INSERT INTO allocation_rule (cost_type, vendor_slice, method_name, description)
VALUES (
    'llm', NULL, 'direct (Langfuse session cost)',
    'LLM inference cost is charged DIRECTLY to the organisation that incurred it -- summed from '
    'Langfuse session cost, joined sessionId -> chat_sessions.org_id. No shared pool, ratio, or '
    'proxy is used for this category.'
)
ON CONFLICT DO NOTHING;

INSERT INTO allocation_rule (cost_type, vendor_slice, method_name, description)
VALUES (
    'infra_storage', NULL, 'pooled, proxied by storage-byte share (byte-share)',
    'Storage infrastructure cost is a POOLED/MANUAL-total category: the monthly storage bill '
    '(entered offline as a manual_bill_total, not measured per-org in dollars) is split across '
    'in-scope organisations by each organisation''s share of its exact warehouse-schema storage '
    'size (pg_total_relation_size). The BYTE measurement is direct and exact; the DOLLAR figure is '
    'a proxied share of one aggregate bill, not a per-organisation invoice line.'
)
ON CONFLICT DO NOTHING;

INSERT INTO allocation_rule (cost_type, vendor_slice, method_name, description)
VALUES (
    'infra_shared', NULL, 'pooled, proxied by storage-byte share (byte-share)',
    'Shared infrastructure cost (compute, functions, and other spend not attributable to a single '
    'organisation''s storage) is a POOLED/MANUAL-total category: its own separate monthly bill is '
    'split across in-scope organisations by each organisation''s share of total storage bytes, '
    'reusing the storage-byte ratio as an interim proxy because no direct per-organisation '
    'shared-infra metric exists.'
)
ON CONFLICT DO NOTHING;

INSERT INTO allocation_rule (cost_type, vendor_slice, method_name, description)
VALUES (
    'data_pipeline', NULL, 'pooled, proxied by ingested-row-count share (row-count-share)',
    'Data-pipeline cost is a POOLED/MANUAL-total category: it is split across in-scope organisations '
    'by each organisation''s share of ingested rows (reporting_ingestion_runs) in its warehouse '
    'schema. An organisation whose schema has no such table is blocked for this category, never '
    'treated as a zero.'
)
ON CONFLICT DO NOTHING;

-- RK4 (AC2): Fathom/Notion word-count proxy must be EXPLICITLY disclosed as
-- provisional and unbenchmarked -- notes.md/RK4 language is "unvalidated --
-- no industry precedent" -- so no reader mistakes it for a validated key.
INSERT INTO allocation_rule (cost_type, vendor_slice, method_name, description)
VALUES (
    'vendor_saas', 'fathom', 'pooled, proxied by word-count share (word-count-share) -- PROVISIONAL, UNBENCHMARKED',
    'Fathom cost is a POOLED/MANUAL-total category: it is split across in-scope organisations by '
    'each organisation''s share of total Fathom meeting word count. This word-count proxy is a '
    'PROVISIONAL, UNBENCHMARKED hypothesis with no industry precedent validating word count as a '
    'cost driver -- it is disclosed here as an unvalidated proxy, not presented as a validated '
    'allocation key (RK4).'
)
ON CONFLICT DO NOTHING;

INSERT INTO allocation_rule (cost_type, vendor_slice, method_name, description)
VALUES (
    'vendor_saas', 'notion', 'pooled, proxied by word-count share (word-count-share) -- PROVISIONAL, UNBENCHMARKED',
    'Notion cost is a POOLED/MANUAL-total category: it is split across in-scope organisations by '
    'each organisation''s share of total Notion content word count. This word-count proxy is a '
    'PROVISIONAL, UNBENCHMARKED hypothesis with no industry precedent validating word count as a '
    'cost driver -- it is disclosed here as an unvalidated proxy, not presented as a validated '
    'allocation key (RK4).'
)
ON CONFLICT DO NOTHING;

-- design.md R10 Edge case: HubSpot must read distinctly from Fathom/Notion --
-- spend-share of already-allocated upstream cost, NOT a content-usage proxy
-- (ADR-0013 makes the Blocked-heavy behaviour only legible under this
-- distinction).
INSERT INTO allocation_rule (cost_type, vendor_slice, method_name, description)
VALUES (
    'vendor_saas', 'hubspot', 'pooled, spend-share of already-allocated cost (spend-share)',
    'HubSpot cost is a POOLED/MANUAL-total category: it is split across in-scope organisations by '
    'each organisation''s share of ALREADY-ALLOCATED upstream spend (LLM + infra + data-pipeline), '
    'NOT a content-usage proxy like Fathom/Notion -- there is no per-organisation HubSpot content '
    'object to proxy from, so this category falls back to a spend-share method.'
)
ON CONFLICT DO NOTHING;
