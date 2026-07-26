# ADR 0037 — Parallel.ai and E2B are a new `vendor_usage` cost_type computed as direct usage × published rate (a third per-org dollar mechanism), not a reuse of `vendor_saas` or `llm`

Status: accepted — architect decision 2026-07-24 (spec 004, resolving spec Dependencies item 2 / OQ "new
cost_type vs reuse"). Append-only. **Extends** ADR-0031 (daily grain — `vendor_usage` inherits day grain as
a non-`vendor_saas` cost_type) and ADR-0033 (generalized `vendor_slice` — this adds two more slice values
and a third cost_type branch to the match CHECK). References ADR-0011 (orchestrator sole `cost_fact`
writer), ADR-0004 (shared-pool denominator honesty — deliberately **out of scope** for `vendor_usage`, see
Consequences), ADR-0008 (forward-only migrations). Reverses no prior ADR.

## Context

Spec 004 R1–R5/R9 require Parallel.ai (`task_count × $0.30`) and E2B (`uptime_hours × $0.1332`) per-org
daily cost. Verified against the live tree this pass:

- **No existing compute pattern fits.** Every current per-org dollar figure is one of exactly two shapes:
  (1) real vendor billing-API total × Langfuse proxy-share (`llm`, `app/compute/llm_cost.py`); (2) manual
  bill total × proxy-share (`infra_*`/`data_pipeline`/`vendor_saas`, all gated through
  `app.compute.manual_totals.resolve_category_total`, which **blocks** if no manual total was entered).
  Parallel.ai/E2B have neither a manual bill nor a proxy denominator — the per-org dollar figure is computed
  **directly** as usage × a published per-unit rate. Grepped clean for any existing usage×rate pattern.
- **The schema already makes a new day-grain cost_type nearly free.** ADR-0031's grain CHECK
  (`0012`: `cost_type <> 'vendor_saas' OR period = date_trunc('month', period)`) means any cost_type other
  than `vendor_saas` is valid at any calendar day with **zero** additional grain migration. The `cost_fact`
  `cost_type` CHECK (0003) and `vendor_slice` value/match CHECKs (0012) are the only DDL that must change.
- **The composite-cell read machinery is already generalized.** `costs_api._vendor_composite_cell` (ADR-0010,
  generalized by ADR-0033) already serves both `vendor_saas`'s 3-slice composite and `llm`'s 2-slice
  composite; a `vendor_usage` 2-slice composite is a third consumer of existing machinery, not net-new.
- Both slices block **independently** (Parallel.ai reads `task_step_updates`⋈`tasks`; E2B reads
  `chat_sessions.sandbox_history` — different tables, different failure modes), exactly the per-vendor
  independence `llm`'s `openai`/`anthropic` slices already have.

Options considered:

- **A — new `vendor_usage` cost_type, two vendor slices (`parallel_ai`, `e2b`), one CellSpec producing
  both** (mirrors `llm`). *Chosen.*
- **A′ — two separate NULL-slice cost_types (`parallel_ai`, `e2b`)** (mirrors `infra_storage`). Less
  read-layer work now (reuses the single-cell display path, no composite), but proliferates cost_types, does
  not capture the "metered/usage-priced vendor" grouping, and makes every future metered vendor a new
  cost_type + read-layer entry + migration rather than one more slice.
- **B — reuse `vendor_saas`.** Rejected: `vendor_saas` is manual-bill-gated (would block Parallel.ai/E2B
  unless a fake bill is entered) and is a **permanent month-grain carve-out** (ADR-0031/spec 003 OQ-B1);
  putting a daily usage×rate vendor there directly contradicts that ADR.
- **C — reuse the `llm` real-total × proxy-share pattern.** Rejected: there is no "real total to split" and
  no need for a proxy denominator — usage × published rate is a directly computable per-org dollar figure,
  strictly more accurate than any share approximation.

## Decision

1. **Introduce a new `cost_type = 'vendor_usage'` with two vendor slices `('parallel_ai','e2b')`.** One
   orchestrator CellSpec produces both slices (mirroring the `llm` cell). `CATEGORY_SLICES['vendor_usage'] =
   ('parallel_ai','e2b')`; `vendor_usage` is added to `DAILY_CATEGORIES`/`ALL_CATEGORIES` (it is day-grain
   and rides the existing daily sweep).

2. **Per-org cost is computed directly as usage × a hardcoded published rate**, in a new
   `app/compute/vendor_usage.py`: `parallel_ai = task_count × Decimal("0.30")`;
   `e2b = uptime_hours × Decimal("0.1332")`. Rates are module constants with a source comment (Parallel.ai
   "ultra" tier; E2B `propel-ci` 2vCPU/2048MiB template). There is **no** manual-bill gate and **no** proxy
   share: `proxy_share` is NULL on every `vendor_usage` row; `method='usage_x_published_rate'`;
   `proxy_metric` names the usage unit (`task_count` / `uptime_hours`).

3. **Honesty model (new sub-case, does not touch ADR-0004's pool model):** a `vendor_usage` slice is
   **blocked** for an org/day only when its Sonic usage read fails or (E2B) the `sandbox_history` shape is
   unparseable — a whole-slice source-unavailable condition, blocking every in-scope org for that slice with
   a stated reason, exactly like a missing API key blocks a `vendor_saas` slice. A successful read with zero
   usage is a real **measured `$0.00` computed** figure, never a block. Because there is no shared-pool
   denominator, ADR-0004's `pool_degraded` / show-but-flag mechanism does not apply and is never set; there
   is likewise no "no manual bill entered → blocked" state and no "$0.00 while a real bill exists" tension
   (0012/ADR-0004's known ambiguity) — a genuinely cleaner honesty story than the share-based categories.

4. **Schema (one forward-only migration `0015`, ADR-0008):** widen `cost_fact`'s `cost_type` CHECK to
   admit `vendor_usage`; widen the `vendor_slice` value CHECK to admit `parallel_ai`/`e2b`; extend the
   slice/cost-type match CASE with a `vendor_usage ⇒ slice ∈ {parallel_ai,e2b}` branch (re-added `NOT VALID`,
   preserving ADR-0033's legacy-`llm`-NULL-slice tolerance). No new table, no unique-index change, no grain
   change. `records.py`'s Python mirror gains a `vendor_usage` branch and a `VENDOR_USAGE_SLICES` constant.

## Consequences

- `vendor_usage` rides existing, tested machinery (day grain via ADR-0031, per-slice upsert/coverage,
  composite-cell read via ADR-0010/0033) — minimal new surface. A third metered vendor (e.g. a future
  Axiom pass) slots in as one more slice, no new cost_type or read-layer category.
- **Cost / negative — the read layer must be extended, or the cost is invisible.** `costs_api.py` enumerates
  day-grain cost types in a hardcoded `DAY_GRAIN_COST_TYPES`/`ALL_COST_TYPES`; a `vendor_usage` row is
  silently dropped from every dashboard view until those constants and a `vendor_usage` composite cell are
  added. This is real, committed work (spec 004 SC4), not optional polish — recorded so it is not discovered
  post-ship.
- **A′ would have been less read-layer work now** but proliferates cost_types; the grouping and
  extensibility of A were judged worth the one-time composite-cell wiring, which reuses generalized
  machinery rather than inventing it.
- `vendor_usage` is a new day-grain non-`vendor_saas` cost_type, so it is a candidate to feed HubSpot's
  cross-grain spend-share denominator — a separate decision, recorded in **ADR-0039** (excluded this round).
- Does not reverse any prior ADR; extends ADR-0031 (grain) and ADR-0033 (`vendor_slice` generality).
  ADR-0004's pool model is untouched — `vendor_usage` is simply outside its scope (no shared pool).
