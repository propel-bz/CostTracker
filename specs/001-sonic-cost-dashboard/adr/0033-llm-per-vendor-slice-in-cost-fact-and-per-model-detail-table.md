# ADR 0033 — LLM per-vendor split reuses/generalizes `cost_fact.vendor_slice`; per-model breakdown goes in a new `llm_model_cost_line` detail table; `unattributed_llm` gains a vendor dimension; the four month-start CHECKs relax by grain

Status: accepted — architect decision 2026-07-22 (spec 003, resolving OQ-A3 and spec Dependencies items
3c and 4). Governs the schema shape behind ADR-0031 (daily grain) and ADR-0032 (LLM real-total + proxy
share). Append-only; **partially supersedes** the month-start CHECK decision of ADR-0003 (for the four
daily categories, per ADR-0031) at the schema level, and extends `vendor_slice`'s meaning beyond ADR-0003's
`vendor_saas`-only shape. Edits no prior ADR on disk. References ADR-0008 (forward-only migrations),
ADR-0010 (vendor composite cell), ADR-0011 (sole writer), ADR-0030 (the `azure_cost_line` detail-table
precedent this reuses).

## Context

Spec 003 R9–R17 need `llm` split **by vendor** (openai/anthropic, R9–R14) and **by model** (R15–R17).
OQ-A3 asks whether to reuse/generalize `cost_fact.vendor_slice` (today CHECK-pinned to `vendor_saas` only)
or add a new dimension/table. Verified against the live schema/code this pass:

- `cost_fact.vendor_slice` is `CHECK (vendor_slice IN ('fathom','notion','hubspot'))` with
  `cost_fact_vendor_slice_matches_cost_type CHECK ((cost_type='vendor_saas') = (vendor_slice IS NOT NULL))`
  (`0003_cost_fact.sql`). The two partial unique indexes already key on `period`, so a mixed-grain reality
  needs **no index redesign** (contra spec Dependencies item 2's framing) — only the CHECKs change.
- `app/persistence/records.py::CostFactRecord.__post_init__` **duplicates** these CHECKs in Python
  (`(cost_type=='vendor_saas') != (vendor_slice is not None)` and a hardcoded month-start assertion) as a
  second line of defense. Both must move in lockstep with the SQL.
- The vendor **composite cell** already exists: `costs_api._vendor_composite_cell` renders one cost_type as
  N independent, independently-blockable slices summing to a total (ADR-0010). This is *exactly* R12's
  per-vendor independent blocking for `llm`.
- `unattributed_llm` is period-keyed only (`unattributed_llm_uniq_period`), with its own
  `unattributed_llm_period_is_month_start` CHECK (`0004`/`0009`). R14 requires unattributed be preserved
  **per vendor**.
- SC2 coverage (`app.verification.sc2_coverage`, `CATEGORY_SLICES`) is checked over `cost_fact`. Anything
  that must carry the computed-xor-blocked honesty guarantee must live in `cost_fact`.
- The **month-start CHECK exists in FOUR places**, not one (spec Dependencies item 4 named only
  `cost_fact`): `cost_fact` (0003), `job_run` (0002), `unattributed_llm` (0004), `azure_cost_line` (0011) —
  plus the Python mirror in `records.py`. All four SQL sites plus the Python mirror must be reconciled or
  the day-grain write path fails at the first insert.

## Decision

1. **Per-vendor split lives in `cost_fact`, via a generalized `vendor_slice` (OQ-A3, part 1).** `llm` rows
   become per-vendor-sliced (`vendor_slice ∈ {'openai','anthropic'}`), never a NULL-slice aggregate row —
   mirroring `vendor_saas`, whose composite total is computed at read time from its slices, not stored. The
   two CHECKs generalize:
   - `vendor_slice IN ('fathom','notion','hubspot','openai','anthropic')`.
   - the slice/cost_type match CHECK becomes: `vendor_saas ⇔ slice ∈ {fathom,notion,hubspot}`;
     `llm ⇔ slice ∈ {openai,anthropic}`; all other cost_types ⇔ `vendor_slice IS NULL`.
   Rationale: R12's per-vendor independent blocking is structurally identical to `vendor_saas`'s R6
   per-vendor independence, so it maps onto the *same* slice mechanism, the *same* two partial unique
   indexes, the *same* `upsert_cost_facts` path, and the *same* `_vendor_composite_cell` read shape (which
   generalizes to an `llm` composite). It inherits SC2's computed-xor-blocked coverage guarantee for free —
   which a detached table could not provide. `CATEGORY_SLICES['llm']` changes from `(None,)` to
   `('openai','anthropic')`, and `records.py`'s validation generalizes to match.

2. **Per-model breakdown lives in a new `llm_model_cost_line` detail table (OQ-A3, part 2), NOT in
   `vendor_slice`.** Model is unbounded, changing, and best-effort free text on the OpenAI side (R16 — the
   model is embedded in `line_item` description text, no clean field). A CHECK-constrained enum cannot hold
   it; forcing it into `vendor_slice` would explode that column's cardinality and break the composite-cell
   semantics. Instead, a new auxiliary table mirroring the `azure_cost_line` precedent (ADR-0030):
   `llm_model_cost_line (run_id, period DAY, vendor, model TEXT, amount_usd, method, note, computed_at)`,
   written delete-by-(period,vendor)-then-insert through the orchestrator (ADR-0011: the orchestrator/
   persistence layer writes it; the compute module returns structures — it is **not** a second `cost_fact`
   writer), read by the dashboard/API. It is keyed **per (period, vendor, model)** — **not per org** —
   because the model split comes from the vendor Admin API's own `aggregate_by_model` (R15) / line-item text
   (R16), which has no org dimension. R17 reconciliation: `SUM(llm_model_cost_line for vendor,day) =` that
   vendor's `cost_fact` slice total for the day `= ` the vendor's real Admin total; sum across vendors `=`
   the day's `llm` total. `method` carries `'admin_api_model'` (Anthropic, R15, high-confidence) vs
   `'admin_api_lineitem_besteffort'` (OpenAI, R16) so the UI can label the confidence difference honestly.

3. **`unattributed_llm` gains a vendor dimension (R14).** Add `vendor TEXT` and change the unique key from
   `(period)` to `(period, vendor)`; relax its month-start CHECK to day grain (it only ever holds `llm`,
   one of the four daily categories). One unattributed row per (day, vendor). R14's "unattributed within a
   vendor's real total, never silently redistributed" is preserved per vendor. ADR-0007's Blockable-when-
   Langfuse-down contract restates per (day, vendor).

4. **The four month-start CHECKs relax by grain (spec Dependencies item 4, corrected to its true scope).**
   A single forward-only migration (`0012`, ADR-0008) alters, in one file:
   - `cost_fact`: drop `cost_fact_period_is_month_start`; add a `cost_type`-conditional CHECK —
     `vendor_saas ⇒ period = date_trunc('month', period)`; the four daily categories admit any day.
   - `job_run`: drop `job_run_period_is_month_start`; add the `grain`-conditional CHECK (ADR-0031 §2).
   - `unattributed_llm`: drop `unattributed_llm_period_is_month_start` (it is `llm`-only ⇒ day grain).
   - `azure_cost_line`: drop its month-start CHECK; it feeds the three Azure daily categories ⇒ day grain,
     and its own `period` becomes a day (its unique/index shape keys on `(period, bucket)`, unaffected).
   - `records.py::CostFactRecord.__post_init__`: replace the hardcoded month-start assertion with the
     grain-by-cost_type rule and generalize the `vendor_slice`/cost_type match (Python second line of
     defense, ADR-0008 discipline: the DB CHECK and the Python mirror must agree).
   All pre-cutover month-start rows for the four categories remain valid (the relaxed CHECK admits any day,
   which includes month-start), so R7's history is preserved unmodified. The two partial unique indexes on
   `cost_fact` are **unchanged** — they already key on `period`, and a day row and a month-start row for the
   same (org, cost_type) are distinct keys (contra spec Dependencies item 2's assumption that indexes need
   redesign; they do not).

5. **`DATABASE_SCHEMA.md` is the source of truth (constitution rule 1)** and is updated in the same tickets
   that land the migration and the new table — the CHECK changes, `job_run.grain`, `llm_model_cost_line`,
   and `unattributed_llm.vendor` all reflected there before those tickets close.

## Consequences

- The per-vendor split rides existing, tested machinery (slices, indexes, upsert, composite cell,
  SC2 coverage) — minimal new surface, maximal reuse of the `vendor_saas` precedent, and R12 inherits the
  honesty grid for free. The read layer's `_vendor_composite_cell`/`_build_org_period_categories` generalize
  to render `llm` as a two-slice composite alongside `vendor_saas`'s three-slice composite.
- The per-model breakdown is a queryable, reconciling detail table (R17), not an overloaded column; OpenAI's
  lower confidence (R16) is explicit in `method`, never presented as equal to Anthropic's (R15). Whether the
  breakdown is shown per-org or vendor-wide is OQ-A4 (undecided, flagged to ux-designer) — the table's
  per-(period,vendor,model) grain does not foreclose either (a per-org view would multiply by proxy shares
  at read time; a vendor-wide view reads the table directly).
- The migration's true scope is **four CHECK sites + one Python mirror + two new/altered tables**, larger
  than spec Dependencies item 4 stated. Recorded here so it is not discovered mid-sprint.
- **Cost / negative:** generalizing `vendor_slice` touches `records.py`, `CATEGORY_SLICES`,
  `sc2_coverage`, and every read-path consumer that assumed `llm` is a single NULL-slice cell (the read API
  currently lists `llm` in `NON_VENDOR_COST_TYPES`). This is a real, cross-cutting change, not additive.
- Migrating `llm` from NULL-slice to two-slice means pre-cutover `llm` `cost_fact` rows (NULL slice,
  month-start) coexist with post-cutover two-slice day rows. The read layer must treat a NULL-slice `llm`
  historical row as a legacy aggregate and the sliced rows as current — a mixed-shape read the read-API
  redesign (plan C7) must handle explicitly, not silently.
- Does not reverse any prior ADR's decision; the set remains append-only.
