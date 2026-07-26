# ADR 0032 — LLM cost = OpenAI/Anthropic Admin Cost API real total (numerator), split across orgs by Langfuse per-vendor session share (proxy); Langfuse is no longer the dollar source of record

Status: accepted **with one hard, unresolved build-gate (OQ-A2, §Decision 6)** — architect decision
2026-07-22 (spec 003). Governs spec 003 R9–R14, R18–R20 alongside ADR-0031 (daily grain / dual cadence)
and ADR-0033 (per-vendor/per-model schema). This is the LLM analogue of ADR-0030 (which recorded Azure's
real-total-split-by-proxy-share carve-out for the infra buckets): it applies the same real-numerator /
proxy-denominator pattern to the `llm` cost_type, with the vendor Admin Cost APIs as the real numerator.
Append-only; supersedes/edits no prior ADR. References ADR-0004/0009 (blocked + pool_degraded), ADR-0007
(unattributed is Blockable), ADR-0011 (orchestrator is sole `cost_fact` writer), ADR-0014 (excluded-org
sessions dropped), ADR-0001 (Sonic read-only boundary), ADR-0026 (POC-script carve-out).

## Context

001 sources `llm` cost 100% from Langfuse's own `sum(totalCost)` — Langfuse's internal pricing-table
**estimate** of what a session cost — joined `sessionId → sonic.chat_sessions.org_id`
(`sonic_source_adapters.LangfuseSource.cost_by_session` + `SonicDB.get_session_org_map`, consumed by
`app/compute/llm_cost.py::compute_llm_cost_facts`). Two standalone, unwired POC scripts already query each
vendor's **own authoritative billed dollar figure** at native `bucket_width: "1d"`:
`poc_openai_cost_usage.py` (`OPENAI_ADMIN_API_KEY`) and `poc_anthropic_cost_usage.py`
(`ANTHROPIC_ADMIN_API_KEY`). Spec 003 R9–R14 restructures `llm` so the Admin API total becomes the real
dollar numerator and Langfuse becomes the per-org proxy splitter (sponsor's "Option 1", resolved OQ-A1 —
the split formula is locked: org's LLM[vendor,day] = vendor's real Admin total for the day × org's share
of that vendor's Langfuse-measured usage that day).

Three facts, verified against the code this pass, change the naive reading of the spec:

- **F-1. Neither Admin API has any per-org dimension.** Both return a vendor-wide total (Anthropic groups
  by `workspace_id`/`description`/`model`; OpenAI by `line_item`/`project_id`). Sonic is a *single* org on
  each vendor, used as a shared proxy for its own many tenant orgs — so `workspace_id` is not a Sonic org.
  The per-org split **must** come from Langfuse. This confirms the R11 architecture and makes Langfuse a
  hard dependency of every vendor's per-org figure (R13).

- **F-2. `build_live_report` cannot produce a per-day figure.** Both POCs' `build_live_report(period)`
  take `period` = `YYYY-MM` (validated by `month_bounds`/`PERIOD_RE`), fetch the whole month's 1d buckets,
  and **flatten them into one month total** — Anthropic's `get_cost_results` collects `bucket["results"]`
  keeping only a bucket *count* (`day_bucket_count`), and `aggregate_total`/`aggregate_by_model` sum the
  whole month; OpenAI's `parse_cost_buckets` iterates buckets and sums into group-keys, discarding
  `bucket["start_time"]`. The per-day dimension is destroyed. **`build_live_report` (named in spec 003
  Dependencies item 3) is therefore not usable as-is for day grain.** The day-capable seam is the
  lower-level client method (`AnthropicCostReportClient.get_cost_results` /
  `OpenAICostsClient.get_cost_buckets`), which returns per-bucket data for an arbitrary window; called with
  a single-day `[D, D+1)` window it yields exactly that day, and `aggregate_by_model`/`aggregate_total` /
  `parse_cost_buckets` (the functions spec item 3 also names) run unchanged on the day's results.

- **F-3. The live path of both POCs has never been exercised against a real Admin key** (both docstrings
  say so; OpenAI's contract was never re-verified against live docs at all — no web tool when written).
  Request/response shapes are unconfirmed against a real authenticated call (spec Dependencies item 8).
  This is an execution risk carried into qa, not a paperwork note.

## Decision

1. **The vendor Admin Cost API total is the real-dollar numerator, per vendor per day (R9/R10).** For each
   in-scope day D and vendor V ∈ {openai, anthropic}, V's Admin Cost API `[D, D+1)` total becomes the
   authoritative dollar figure for V's slice of `llm`. Langfuse's `sum(totalCost)` is **no longer** the
   dollar source of record for `llm`.

2. **Langfuse is the per-vendor proxy splitter, not a dollar source (R11).** Each in-scope org's `llm` cost
   for (V, D) = V's real Admin total for D × (org's Langfuse-measured cost for V's models on D ÷ total
   in-scope Langfuse-measured cost for V's models on D). Vendor ← model is a client-side map
   (`claude-*` → anthropic, `gpt-*`/OpenAI model text → openai; unknown model → an explicit "unmapped"
   accumulator, never silently assigned). Org 65/780 are excluded from both numerator attribution and the
   proxy denominator (R18, ADR-0014/0027, unchanged).

3. **Per-vendor independent blocking (R12), mirroring `vendor_saas`'s R6.** If V's Admin API is unreachable
   or its credential absent for D, V's `llm` slice for D is Blocked (with reason), and does **not** block
   the other vendor's slice and does **not** fall back to Langfuse's estimate as a substitute dollar figure.
   This is realized by making the per-vendor split a first-class `cost_fact` slice (ADR-0033), so it inherits
   R2/R3/R4/SC2's computed-xor-blocked honesty exactly as `vendor_saas`'s three slices do.

4. **Langfuse-absent blocks every vendor's slice for the day (R13).** If Langfuse is unreachable/absent for
   D, every org's `llm` slice for D is Blocked — no proxy share exists — even if a real vendor total was
   obtained. A vendor's real total is **never** silently even-split across orgs when the proxy is missing
   (SC5). This is the day-grain restatement of ADR-0007's "unattributed/LLM is Blockable when Langfuse is
   down", now per (day, vendor).

5. **New "vendor real-total" adapters, mirroring `AzureBucketReportProvider`'s memoize pattern
   (Dependencies item 6).** `app/compute/openai_cost.py` and `app/compute/anthropic_cost.py` each wrap
   their POC's client + `aggregate_*` for a single day, exposing a per-run memoizing provider (one Admin
   API call per (vendor, day) per run, cached success-or-failure) — the LLM analogue of
   `AzureInfraCostSource`/`AzureBucketReportProvider`, **minus** the four-state honesty spectrum (the Admin
   APIs return an authoritative figure directly, not an estimate: outcome is computed-or-blocked, no
   `approximate`/`assumed`). `OPENAI_ADMIN_API_KEY`/`ANTHROPIC_ADMIN_API_KEY` getters are added to
   `worker/config.py` following `get_azure_subscription_id`'s raise-on-missing shape (a missing key raises
   at construction → that vendor's slice Blocks via the existing `run_cells` isolation, R12). Per spec
   Dependencies item 7, ADR-0026 does **not** govern these two POCs; wrapping/calling their entry points
   (including the lower-level day-window client methods per F-2) is permitted.

6. **HARD BUILD-GATE — OQ-A2 must be proven by a live Langfuse probe before the R11 mechanism is built,
   and is NOT assumed here.** R11's per-vendor split requires Langfuse cost queryable at
   **(sessionId × model)** granularity so a session mixing both vendors is divided correctly. The current
   adapter queries only `view: "traces", dimensions: [sessionId], metrics: [sum totalCost]` — it has
   **never** grouped by model, and `model` is an observation-level attribute a trace-view group-by cannot
   express. notes.md confirms Langfuse computes per-model cost internally and exposes it in its UI, and the
   `dimensions` field is a list (multi-dimension group-by is syntactically supported) — but whether the
   **v1 `observations` metrics view accepts `sessionId` as a groupable dimension** (v2 forbids it as
   high-cardinality, HTTP 400) and **what the observations cost measure is named** are both **unverified**,
   and cannot be verified in this environment (no Langfuse credential). This ADR therefore does **not**
   assume R11 is buildable. It is gated: a qa/dev live probe (plan DG-LLM-A2) must confirm a
   `view: observations, dimensions: [sessionId, model], metrics: [sum <cost measure>]` query returns usable
   per-(session, model) cost. **If the probe fails, R11 as specified cannot be built** — escalate to
   product-owner/sponsor for spec revision (do not silently degrade to splitting each vendor's total by
   each org's share of *total* Langfuse cost, which would charge an Anthropic-only org for OpenAI spend and
   contradict R11's own test). Do not build the R11 tickets against an assumed answer.

## Consequences

- `llm` gains the same real-numerator/proxy-denominator honesty ADR-0030 gave the Azure buckets, sourced
  from each vendor's own billed figure — the dashboard's `llm` number stops being a Langfuse *estimate* and
  becomes each vendor's *real* total, apportioned. R9/R10/R11/SC4 depend on this.
- The `llm` category becomes per-vendor-sliced in `cost_fact` (ADR-0033), so `unattributed_llm` and the
  read/gaps views inherit a vendor dimension (R14; ADR-0033).
- Langfuse remains queried (proxy) and still uses the **existing** `SonicDB.get_session_org_map` Sonic read
  — **no new Sonic prod connection** is introduced by this feature (R20; plan §Integration/ADR-0001
  boundary intact; the two new vendor adapters talk only to OpenAI/Anthropic, exactly as the Azure adapter
  talks only to Azure).
- **F-2 means the plan deviates from the spec's literal `build_live_report` wording** (documented, not
  silent): the adapters call the day-window client methods and reuse `aggregate_by_model`/`parse_cost_buckets`
  unchanged. Any per-org per-model figure requires a proxy multiply and is OQ-A4 (undecided; not built).
- **F-3 + §6 are the two largest LLM risks:** a live Admin-key round trip and a live Langfuse
  (sessionId × model) probe are both prerequisites, and both are currently unexercised. The plan carries
  both as explicit gates, not assumptions.
- Does not reverse any prior ADR; the set remains append-only.
