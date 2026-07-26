# Spec: Gap-Vendor Cost Sources — Parallel.ai + E2B (direct usage × published rate) and Customer.io (message-send proxy share)

Owner: product-owner (sponsor-approved) · Status: APPROVED — sponsor signed off 2026-07-24 via a
condensed spec + explicit scoping answers.

This document is a faithful transcription of the **sponsor-approved condensed spec and scoping answers**
into numbered, independently pass/fail-testable requirements, so `plan.md`/`tasks.md` have concrete
requirement IDs to trace to. It does not add scope beyond what the sponsor approved; where the sponsor left
a sub-choice to the implementer ("your call"), that is called out as such and resolved in `plan.md`/an ADR,
not invented here.

Amends `specs/001-sonic-cost-dashboard/spec.md` (adds a new `cost_type` and new vendor slices to the
`cost_fact` model) and extends two existing patterns: the **manual-bill-total × proxy-share** pattern
(`vendor_saas`, live for Fathom/Notion/HubSpot) to Customer.io, and introduces a **third** per-org dollar
pattern — **direct usage × published rate** — for Parallel.ai and E2B. Read alongside `constitution.md`,
`specs/001-sonic-cost-dashboard/` (ADR-0003/0004/0011/0014/0027), and
`specs/003-daily-granularity-and-llm-vendor-split/` (ADR-0031 daily grain, ADR-0033 generalized
`vendor_slice`).

## Problem

Three of Sonic's "gap" vendors have no per-org cost on the dashboard today. Two of them (Parallel.ai, E2B)
have a **published per-unit rate** and a **queryable Sonic usage signal**, so their real per-org dollar cost
is computable directly (usage × rate) — no manual bill and no proxy share are needed, which no existing
compute pattern does (every current per-org dollar figure is either real-vendor-total × proxy-share, or
manual-bill-total × proxy-share). The third (Customer.io) has a queryable usage signal but **no confirmed
per-message dollar rate**, so it must ride the existing manual-bill-total × proxy-share mechanism as a new
slice.

## Goals

- **G1** — Parallel.ai and E2B per-org daily cost is computed as **usage × published rate**, persisted to
  `cost_fact` at daily grain, and shown on the dashboard.
- **G2** — Customer.io's message-send cost is allocated per org via the existing manual-bill-total ×
  proxy-share mechanism, as a new fourth `vendor_saas` slice, at month grain.
- **G3** — None of 001/003's honesty guarantees regress: computed-xor-blocked, per-slice independent
  blocking, org 65/780 exclusion, orchestrator-as-sole-`cost_fact`-writer, Sonic read-only boundary.

## Requirements

Numbered independently for this spec's own QA/task traceability (distinct from 001/002/003's `R` numbers).

### Parallel.ai — direct usage × published rate (daily)

1. **R1** — Parallel.ai per-org cost for a day = `task_count × $0.30` (the confirmed "ultra" tier rate,
   `parallel.ai/pricing` + `docs.parallel.ai`, 2026-07-24). No manual bill; no proxy share; a real
   computed per-org dollar figure.
   *Test:* for a day with known `task_count` per org, each org's Parallel.ai `cost_fact` amount equals
   `task_count × 0.30`.

2. **R2** — `task_count` = COUNT of rows in `sonic.task_step_updates` where
   `step_name IN ('brand_context','copy_context')` AND `step_status='completed'` AND the row's `metadata`
   JSONB has a `task_id` key, joined `task_step_updates.task_id = tasks.task_id` (both `uuid`) to obtain
   `tasks.org_id` (`integer`), bounded to the target day via `step_timestamp`. Failed runs are excluded by
   the `step_status='completed'` filter (they are not billed).
   *Test:* a hand-counted set of qualifying rows for one org/day matches the system's `task_count`; a
   `step_status <> 'completed'` row is not counted.

### E2B — direct usage × published rate (daily)

3. **R3** — E2B per-org cost for a day = `uptime_hours × $0.1332` (Sonic's prod template `propel-ci`,
   2vCPU/2048MiB, confirmed via `e2b/build.prod.ts` — **not** the platform-default 2vCPU/512MiB/$0.1089/hr).
   No manual bill; no proxy share.
   *Test:* for a day with known per-org `uptime_hours`, each org's E2B `cost_fact` amount equals
   `uptime_hours × 0.1332`.

4. **R4** — `uptime_hours` is derived from `sonic.chat_sessions.sandbox_history` (jsonb, `org_id` is a
   direct column on `chat_sessions`, no join). Each entry is self-contained (create appends an entry; kill
   mutates it in place — no cross-entry pairing). Uptime is computed by a per-entry epoch-diff clipped to
   the reporting day's `[start, end)` bounds; a sandbox still alive at the day boundary accrues to the
   clip bound.
   *Test:* a session spanning a day boundary contributes only its within-day portion to that day's
   `uptime_hours`; a still-open sandbox accrues to the day's end (or "now" for the current day).

5. **R5** — The exact per-entry JSON key names in `sandbox_history` (e.g. `action`/`timestamp`/`sandbox_id`)
   are **unconfirmed** (only the column type is documented; no sample rows or shape doc exist in the repo).
   The parser MUST be finalized only after sampling real rows via the read-only Sonic connection. An
   unparseable or unexpected `sandbox_history` shape renders the E2B slice **blocked** for that org/day with
   a stated reason — never a fabricated `$0.00`.
   *Test:* a fixture with a malformed `sandbox_history` produces a blocked E2B slice, not a `$0.00` computed
   one.

### Customer.io — message-send half via manual-bill × proxy-share (month)

6. **R6** — Customer.io is added as a **fourth `vendor_saas` slice** using the existing
   manual-bill-total × proxy-share mechanism (same mechanism live for Fathom/Notion/HubSpot). The total
   Customer.io bill continues to be entered manually via the existing `manual_bill_total` CLI/mechanism;
   month grain, exactly like the other three `vendor_saas` slices.
   *Test:* with a manual Customer.io total entered for a month, each in-scope org's Customer.io cost =
   its proxy share × the manual total; with no manual total entered, the slice is blocked.

7. **R7** — The Customer.io proxy metric is the count of delivered emails from `sonic.notification`
   ⋈ `sonic.notification_delivery` ON `notification_delivery.notification_id = notification.id` WHERE
   `notification_delivery.channel='email'` AND `notification_delivery.status='delivered'`, grouped by
   `notification.org_id` (a direct column). (Delivered-row count vs distinct `recipient_user_id` is an
   implementer sub-choice — resolved in ADR-0038.)
   *Test:* a hand-counted set of delivered email rows per org matches the system's proxy metric.

8. **R8** — Customer.io's **profile-count half is explicitly out of scope** — no signal exists for it yet;
   only the message-send half is computed this round.

### Cross-cutting (inherited guarantees, restated)

9. **R9** — Parallel.ai + E2B are modeled as a **new `cost_type`** (`vendor_usage`) with two vendor slices
   (`parallel_ai`, `e2b`), one CellSpec producing both slices (mirroring how the `llm` cell already
   produces `openai` + `anthropic` from one producer). Customer.io is **not** a `vendor_usage` slice — it
   stays under `vendor_saas`.
   *Test:* a `cost_fact` query shows `vendor_usage` rows sliced `parallel_ai`/`e2b` at day grain and a
   fourth `vendor_saas` slice `customer_io` at month grain.

10. **R10** — Computed-xor-blocked honesty holds for every new figure: each in-scope org × slice is in
    exactly one of computed/blocked; `parallel_ai` and `e2b` block **independently** (different Sonic
    reads); a genuinely-zero usage is a real `$0.00` computed figure, never a block, and never a fabricated
    non-zero.
    *Test:* an org with zero Parallel.ai steps that day gets a `$0.00` computed `parallel_ai` row; a Sonic
    read failure for one slice blocks only that slice, not the other.

11. **R11** — Org 65 (trypropelai) and org 780 (propelbz) remain excluded from all new figures and from
    every proxy denominator (001 R5 / ADR-0027), at both day and month grain.
    *Test:* neither org receives a `vendor_usage` or `customer_io` figure.

12. **R12** — The orchestrator, writing through `persistence/cost_fact.py`, remains the sole writer of
    `cost_fact` (ADR-0011); the new compute modules return records, never write `cost_fact` directly.
    *Test:* import-graph review confirms no `INSERT INTO cost_fact` on the new code paths outside the sole
    writer.

13. **R13** — This feature opens **no new Sonic connection**: all new usage reads go through the existing
    read-only-enforced `SonicDB` adapter (ADR-0001). The three new adapter methods are read-only (SELECT
    only) and use parameterized queries (no f-string identifier interpolation — the known `get_ingested_rows`
    anti-pattern is not repeated).
    *Test:* db-safety-auditor confirms the new adapter methods are SELECT-only, parameterized, and route
    through the existing `SonicDB` connection with no second DSN path.

### Out of scope (sponsor-deferred, do not build)

14. **R14** — **Gemini** (needs a separate GCP Cloud Billing Export access-check the sponsor will do first),
    **Axiom** (weakest proxy of the four gap vendors; deferred to a future pass), and the **Customer.io
    profile-count half** (no signal yet) are all explicitly out of scope for this spec.

## Success Criteria

- **SC1** — R1–R13 all pass their stated tests.
- **SC2** — For any day within the recompute window, 100% of in-scope org × `vendor_usage` slices
  (`parallel_ai`, `e2b`) are computed-xor-blocked; for any month, 100% of in-scope org × `vendor_saas`
  `customer_io` is computed-xor-blocked. Zero fabricated `$0.00`, zero fabricated non-zero.
- **SC3** — For a sampled day, `sum` over in-scope orgs of Parallel.ai cost `= total task_count × 0.30`;
  E2B cost `= total uptime_hours × 0.1332` (within rounding).
- **SC4** — Both new `vendor_usage` slices and the `customer_io` slice are **visible on the dashboard** —
  not merely present in `cost_fact` (see plan F-3: the read layer silently drops unknown cost types).

## Dependencies / Related Changes

Surfaced now so `plan.md`/`tasks.md` pick them up deliberately.

1. **The vendor-slice / cost-type value list is duplicated across many sites** (DB CHECKs, `records.py`,
   `vendor_saas.py`, `manual_bill_total` CLI, `manual_totals.py`, and the read layer `costs_api.py`). A new
   slice/cost_type must be added in lockstep to every enforced copy or the write path fails at first insert
   (or, worse, the data is silently invisible on the dashboard). `plan.md` enumerates the exact list.

2. **A new ADR (or ADRs) is needed**, continuing the established shared, single ADR sequence in
   `specs/001-sonic-cost-dashboard/adr/` (next number after 0036 — the same convention spec 003 followed;
   ADRs are **not** restarted inside this spec's own folder). Must cover, at minimum: the new `vendor_usage`
   cost_type vs reuse of `vendor_saas`/`llm` (R9); Customer.io's placement under `vendor_saas` and its proxy
   metric (R6/R7); and whether `vendor_usage` feeds the HubSpot spend-share denominator.

3. **The `sandbox_history` per-entry JSON shape is a genuine implementation gap** (R5) — a hard build-gate
   requiring real sampled rows before the E2B parser is finalized.

4. **Operational constraint (binding, not architect's to override):** the only way to populate `cost_fact`
   with real computed rows from live Sonic data is a manual one-shot run of
   `build_production_scheduler()._run_scheduled()` against the **real Sonic production read-only
   credential** — and per standing project policy the **sponsor must run that script personally**, never a
   subagent. This is a final manual step, not something backend-developer or qa-engineer attempts.

## Open Questions (resolved by sponsor / architect, recorded so they aren't re-litigated)

- **Customer.io proxy: delivered-row count vs distinct recipient** — implementer's call per sponsor.
  Resolved in ADR-0038 (delivered-row count).
- **New cost_type vs reuse `vendor_saas`** — architect's call. Resolved in ADR-0037 (new `vendor_usage`).
- **Does `vendor_usage` feed HubSpot's spend-share denominator** — architect's call. Resolved in ADR-0039
  (excluded this round).
