# ADRs for this spec

(#5, 2026-07-26 audit) This directory didn't exist before this note — this spec had **no**
`adr/` directory at all, even though it introduced several real ADRs. This repo's actual,
established convention is that every ADR, regardless of which spec introduced it, is numbered
sequentially and filed under
[`specs/001-sonic-cost-dashboard/adr/`](../../001-sonic-cost-dashboard/adr/) — dozens of
in-code docstrings already cite ADRs by that exact path, so moving files to match spec
ownership would break those references for no real benefit. This README exists so a maintainer
opening this directory finds a pointer instead of nothing.

This spec's own decisions:

- [ADR-0031](../../001-sonic-cost-dashboard/adr/0031-daily-grain-partial-supersession-and-dual-cadence.md) — Daily grain for `llm`/`infra_storage`/`infra_shared`/`data_pipeline` partially supersedes ADR-0003/0022/0023; `vendor_saas` stays monthly; the scheduler runs two concurrent grains under one lock.
- [ADR-0032](../../001-sonic-cost-dashboard/adr/0032-llm-admin-api-real-total-plus-langfuse-proxy-share.md) — LLM cost = OpenAI/Anthropic Admin Cost API real total (numerator), split across orgs by Langfuse per-vendor session share (proxy); Langfuse is no longer the dollar source of record.
- [ADR-0033](../../001-sonic-cost-dashboard/adr/0033-llm-per-vendor-slice-in-cost-fact-and-per-model-detail-table.md) — LLM per-vendor split reuses/generalizes `cost_fact.vendor_slice`; per-model breakdown goes in a new `llm_model_cost_line` detail table.
- [ADR-0034](../../001-sonic-cost-dashboard/adr/0034-sonic-database-url-moved-from-dev-host-to-production-host.md) — `SONIC_DATABASE_URL` moved from dev host to the real production host. **Status: proposed, not accepted.** See AUDIT_2026-07-26.md finding #1 and `project_sonic_warehouse_gap_investigation` memory: this ADR's own "Check 5/6" was in fact live-verified during the C15 ticket (2026-07-23) — `db-safety-auditor` reproduced `ReadOnlySqlTransaction` on a real write attempt against the production host — but the ADR document itself was never updated to record that result, at the user's own explicit request in that session. The check passing is not in question; the paper trail closing it is a decision reserved for the user, not something to auto-apply.
- [ADR-0035](../../001-sonic-cost-dashboard/adr/0035-langfuse-totalcost-as-provisional-dollar-figure-for-the-still-open-day.md) — Langfuse's own `sum(totalCost)` reused as a provisional dollar figure for exactly one narrow case: a vendor whose Admin Cost API structurally cannot report the current, still-open UTC day.
- [ADR-0036](../../001-sonic-cost-dashboard/adr/0036-pg-stat-user-tables-activity-proxy-fallback-for-missing-reporting-ingestion-runs.md) — `pg_stat_user_tables` activity sum as a fallback row-share proxy for a genuinely-existing warehouse schema whose `reporting_ingestion_runs` table is absent.

If you're adding a new ADR for work scoped to this spec, file it in
`specs/001-sonic-cost-dashboard/adr/` following the existing numbering, then add a link here.
