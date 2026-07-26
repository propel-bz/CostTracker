# Design: Daily Granularity + LLM Vendor Split — User Flows & Interaction States

Owner: ux-designer · Status: DRAFT. spec.md itself is `APPROVED` (sponsor sign-off 2026-07-22),
but several recommendations below assume a schema/API shape the architect subagent has not yet
committed to (OQ-A2, OQ-A3, and the two-run-cadence coexistence in Dependencies item 9) — each is
flagged inline at the point it's assumed, not silently baked in. Nothing here is a claim that any
of this is built; it is guidance for developer/architect to build against or correct.

## Key decisions at a glance

Five things were explicitly left to this document. Here is the call made on each, before the
detailed reasoning below:

1. **R6 (picker):** replace the month picker with a **from/to day-range picker** (two date
   fields, same interaction shape as today's two month fields) — not a calendar widget, not a
   new control family. A single day is `from == to`.
2. **OQ-A5 (vendor_saas reconciliation) — the load-bearing call:** vendor_saas's monthly figure
   is **never** rendered as if it were a daily figure, never repeated per day, never
   interpolated, and never summed/ranked/averaged alongside the four daily categories in any
   total, delta, or "largest share" comparison. It always renders in its own visually and
   structurally separate slot, explicitly labeled with the calendar month(s) it covers. If a
   selected day-range touches more than one calendar month, **every** touched month's figure is
   shown individually (never blended into one number for the range).
3. **OQ-B5 (default range):** trailing 30 days for the four daily categories. This will
   routinely straddle two calendar months for vendor_saas by default — an accepted, visible
   consequence of decision 2, not hidden.
4. **OQ-A4 (per-model scope):** the per-model breakdown ships as a **vendor-wide, dashboard-wide
   aggregate only** this round — **not** per-org. Justification below; this is a genuine judgment
   call in a space the sponsor left open, not the only defensible reading.
5. **R16 (confidence distinction):** OpenAI's per-model rows carry a distinct, textual +
   glyph-based "best-effort" marker, reusing the existing muted "expected/calm, not an error"
   color semantics but with its **own glyph**, so it is never visually identical to — or
   confusable with — Anthropic's clean, unmarked per-model rows.

Two additional, unprompted risks are flagged in the Cross-cutting section (a job-status ambiguity
from the new two-cadence scheduler, and a historical grain-boundary gap) because they materially
affect whether this feature reads as honest once shipped — see Cross-cutting §5–§6.

---

## Scope and method

Spec 003 has 20 independently-numbered requirements (R1–R20, its own numbering — distinct from
001's and 002's). Several are backend/orchestrator/persistence requirements with no independent
dashboard surface of their own (R1–R3, R8, R19, R20); one (R2) has no surface of its own but
creates a **new** one (job-status ambiguity) that is not otherwise named anywhere. Following 002
design.md's own precedent (its "Scope note"), those are grouped at the end with a one-line
disposition each rather than given filler subsections — every requirement ID is still accounted
for, in the traceability table at the end, per the instruction that every flow trace to a spec.md
requirement ID.

## Inputs read

- `specs/003-daily-granularity-and-llm-vendor-split/spec.md` (full) — all 20 requirements, Goals,
  Non-Goals, Dependencies, Open Questions (resolved and unresolved).
- `specs/001-sonic-cost-dashboard/spec.md`, `specs/001-sonic-cost-dashboard/design.md` (full) —
  cross-cutting rendering model (Computed/Blocked/Not-yet-run), `pool_degraded`, vendor composite
  cell, KPI strip, trend row, job-status widget.
- `specs/002-azure-live-cost-source/spec.md`, `specs/002-azure-live-cost-source/design.md` (full)
  — the `pool_degraded` extension precedent, the disclosure/collapse-threshold precedent, and the
  "shared/non-per-org data must never render as if it were per-org" precedent this document reuses
  directly for the per-model breakdown call (OQ-A4).
- `constitution.md` (repo root).
- `app/web/totals_render.py`, `app/web/org_render.py`, `app/web/theme.py`, `app/web/gaps_render.py`,
  `app/web/costs_api.py` (current, real code) — the existing month-picker, cell-state rendering,
  vendor composite-cell chip pattern (ADR-0010), KPI-tile arithmetic, and job-status selection this
  document extends rather than replaces.
- `specs/001-sonic-cost-dashboard/adr/0020-read-api-date-range-contract.md` — the exact contract
  (`from_period`/`to_period`, snapping, 400-on-invalid, default-range framing) R5/R6 amend at day
  grain.

## Users / Personas (unchanged, confirmed against spec.md)

No new persona. Same unauthenticated internal Sonic staff on the trusted internal network; same
sponsor (FinOps engineer). Spec.md is explicit that "this feature introduces no new
persona and no new access surface." As in 001 design.md, desktop-browser use, no responsive/
localization/offline behavior is assumed from that framing — still unconfirmed by any spec/ADR,
carried forward as a standing gap, not newly introduced here.

**Assumption made explicit (not a fact):** everywhere below that assumes a FinOps viewer wants a
same-day or adjacent-day comparison to be meaningful, that is inferred from the "cost attribution"
persona already established in 001, not a stated spec.md need — flagged at the point it matters
(R5's day-over-day delta noise concern, below).

## Constitution-derived interaction constraints (extending 001/002 design.md, not re-deriving)

- **Secrets never committed (#2):** the two new credential env vars this feature introduces
  (`OPENAI_ADMIN_API_KEY`, `ANTHROPIC_ADMIN_API_KEY`, per Dependencies item 5) need blocked-reason
  copy on the same footing as the existing Fathom/Notion/Azure precedent — and per 002 design.md's
  own finding, **without** embedding an internal ticket token the way the original Fathom string
  did. Concretely: a missing-credential reason should name which vendor's Admin API is unavailable
  and for which day, in plain language, never a raw exception string.
- **Every requirement must be testable (#4):** R16's own test text requires the rendered copy to
  not claim OpenAI's per-model split has the same confidence as Anthropic's — this makes the
  confidence-distinction copy a literal, checkable pass/fail condition, not a soft design nicety.
  Design decision 5 above is written to satisfy that literally (distinct wording, not just a color
  difference a colorblind or copy-only consumer would miss).
- **No actor marks its own work as verified (#3):** this document is design guidance only; nothing
  below is asserted as built or correct.
- **Destructive actions require confirmation (#5):** not directly implicated — spec 003 introduces
  no new destructive dashboard action.

---

## Cross-cutting design decisions

### 1. The day-level period picker (R6)

**Recommendation:** replace the existing two `<input type="month">` fields with two day-level
date fields — "From" and "To" — submitted the same way (a plain GET form back to the current
view), producing `YYYY-MM-DD` values that flow straight into R5's now-day-level
`from_period`/`to_period` API parameters. This is the smallest change that satisfies R6's literal
test ("selecting individual days or day ranges") without inventing a new interaction family (no
calendar-grid widget, no week/range-slider) — same shape as today's picker, generalized in grain
only.

- A single day is simply `from == to` — no separate "single day" vs "range" mode.
- Recommend (not required) a small set of preset shortcuts next to the two fields — "Today,"
  "Yesterday," "Last 7 days," "Last 30 days," "This month (so far)" — since a FinOps viewer
  picking exact dates by hand every visit is real, avoidable friction that a month picker didn't
  have (a month picker only ever needed ~6 clicks of precision; a day picker inherently needs
  more). Flagged as a recommendation, not a requirement — spec.md is silent on presets.
- **What the picker does *not* do:** it does not expose a week/rolling-grouping toggle — Non-Goals
  is explicit that a granularity/grouping toggle is deferred; day is the only grain on offer for
  the four in-scope categories.
- **Alternative considered and rejected:** a single native calendar-range picker (drag-select a
  span). Rejected because it is a new interaction primitive this codebase has never used (same
  caution 002 design.md raised about introducing a first `<details>` disclosure), and the two-field
  from/to form already satisfies every literal test in R5/R6 without it.

```
 Range: [From: 2026-06-23] [To: 2026-07-22]  [Update range]
 Presets: [Today] [Yesterday] [Last 7 days] [Last 30 days] [This month]   <- recommended, optional
```

### 2. vendor_saas / daily-categories reconciliation (OQ-A5) — the crux of this document

**The problem, restated plainly:** four categories are now day-keyed; `vendor_saas` is
permanently month-keyed (G1, R1, Non-Goals — sponsor's "skip these 3" is final and is not being
re-litigated here). Every place these five categories share a view — the totals matrix, the org
detail summary/trend/KPI strip, the gaps view — now has to show a day-grain fact and a month-grain
fact side by side, without ever letting the month-grain fact be mistaken for "this day's cost."

**Resolution (this document's call), stated once, applied everywhere below:**

> vendor_saas's monthly figure is never split, interpolated, averaged, or repeated to produce a
> per-day value. It renders once per calendar month it actually has a row for, always labeled with
> that month, always in a slot that is visually and structurally distinct from the four daily
> figures next to it — never summed into a blended "total," never included in a cross-category
> ranking or share calculation, never given a day-over-day delta. When it's absent from a
> comparison for this reason, that's stated, not silently omitted.

Concretely, per existing view:

**Totals matrix.** The matrix keeps today's shape (`matrix_period = to_period`, generalized: the
latest day in the selected range, plus a day-over-day delta vs the previous day — R5's test is
literally "two adjacent days"). The Vendor/SaaS column is the one exception: instead of a
single-day value, it shows **one figure per calendar month the selected range overlaps**, each
independently in Computed/Blocked/Not-yet-run state (mirroring 001 R6's existing per-vendor-bill
independence, now generalized to per-month independence too — e.g., June's bill entered and
Computed, July's not yet entered and Blocked, shown side by side, never blended into one state).
If the range touches more than a small, tunable number of months (recommend 2, mirroring
`AZURE_DETAIL_COLLAPSE_THRESHOLD`'s existing precedent for a similar-shaped problem), the extra
months collapse behind an expandable disclosure rather than cramming N figures into one cell —
never truncated or silently dropped, "none silently missing" applied here as everywhere else in
this app.

```
                LLM ‡          Storage ‡   SharedInfra ‡  Pipeline ‡   Vendor/SaaS §
 Org A   $214 ·OpenAI blocked  $88          $60 degraded   Blocked      Jun: $310 · Jul (mtd): $140
 Org B   $980                  $115         $60            $410         Jun: $522 · Jul (mtd): $180
 Δ (day-over-day, vs 2026-07-21)                                        Δ (month-over-month, Jun→Jul,
                                                                          Jul incomplete)
```
`‡` = per-day figure. `§` = per-month figure, never a daily one — see the persistent grain legend
below, mirroring `theme.render_state_legend_html`'s existing "color AND glyph, never color alone"
doctrine, applied here to **grain** rather than state.

**Org detail — summary/KPI strip.** The existing "Total spend (computed)" KPI tile currently sums
all five categories' current-period amount (`compute_kpis`'s `total_computed`, read directly).
**This must not carry over unchanged to daily grain** — summing one day's llm/storage/shared/
pipeline spend with vendor_saas's *whole month's* bill would silently blend a day-figure and a
month-figure into one misleading "today's total," a direct violation of the project's own
never-fabricate ethic (this is flagged prominently in the calibration section below: it's a
concrete, present-tense risk in real, already-shipped code, not a hypothetical). Recommendation:
split into two figures — "Total spend today (4 daily categories)" as the primary KPI, and a
separate, distinctly-labeled "Vendor/SaaS this month" figure beside it, never summed together. The
same applies to the "largest category share" KPI (ranking a whole month's SaaS bill against one
day's LLM spend is not a meaningful ranking) and the MoM/day-over-day "delta" KPI (a blended
part-day/part-month percentage change is not a real number) — both should exclude vendor_saas from
the cross-category comparison and surface its own month-over-month change independently instead.

**Org detail — trend row / stacked chart.** The four daily categories' trend rows plot one point
per day, as today's trend rows plot one point per month. vendor_saas cannot plot a point per day —
it doesn't have one. Recommend rendering vendor_saas's trend as its own row in a **visually
different shape**: a stepped band spanning the day-columns that fall within one calendar month
(one flat segment per month, not per day), labeled once with that month's total — so a viewer's
first, glyph-level impression is "this behaves differently," not just "this line happens to be
flat." For the stacked monthly-spend chart specifically: **do not** include vendor_saas as a
per-day stacked segment (that would require silently allocating 1/30th of a bill to a single day,
exactly the "monthly bill standing in for a real daily figure" fabrication SC2 explicitly forbids).
Show it in a separate, clearly month-scoped strip/table beside the daily chart instead.

**Gaps view.** No structural change needed — a Blocked or degraded vendor_saas row already renders
with its own period; that period is simply a month-start date instead of a mid-range day, exactly
as it is today. The one addition: since the gaps view will now show entries at two different
grains in the same list, group headers should state the grain explicitly (e.g. "missing monthly
total: vendor_saas (Jul 2026)" vs "missing daily total: infra_storage (2026-07-21)") so a viewer
scanning the list isn't left inferring grain from the reason text alone.

**Read API (R5).** `from_period`/`to_period` accept day values for the four categories; the same
request's vendor_saas rows are resolved by month-start containment of the requested range (every
calendar month the `[from, to]` span touches, inclusive) — never interpolated, never fabricated
for a day that isn't a month-start. This is the API-shape half of design decision 2 above; flagged
for architect since it is a genuine new response-shape decision (an array of per-month vendor_saas
facts, not a single value) that R5's spec text does not itself specify.

### 3. Default display range (OQ-B5)

**Recommendation: trailing 30 days** (today back 29 days, inclusive) for the four daily
categories — a tunable display default in the same spirit as `DEFAULT_RANGE_MONTHS` today, not a
binding contract (mirrors ADR-0020 §5's own framing of its month-count default). This is a
**different tunable** from the scheduler's own trailing-recompute-window day count (OQ-B4,
architect's call) — the two must not be conflated, exactly as `DEFAULT_RANGE_MONTHS` and
`RECOMPUTE_BACKFILL_MONTHS` are already two independent constants today.

**Known, accepted consequence:** a 30-day trailing window will routinely straddle two calendar
months (e.g. today 2026-07-22 → default range 2026-06-23–2026-07-22 touches both June and July).
By design decision 2 above, this means the *default* view shows two vendor_saas monthly figures
side by side on first load, not one. This is presented here as a known, visible trade-off, not
hidden: the alternative (aligning the default to "1st of this month through today," which would
always show exactly one vendor_saas month) makes the *daily* window inconsistently sized across
the month (as thin as one day on the 1st) — worse for a trend view of the four daily categories,
which is the more frequently-consulted part of this view. Flagged as a judgment call a reviewer
could reasonably override.

### 4. Per-model breakdown scope (OQ-A4) and confidence distinction (R16)

**Call: vendor-wide/dashboard-wide aggregate only, not per-org, this round.**

Reasoning:
- Both vendors' Admin Cost APIs report **Sonic's single account-wide** usage — the per-model split
  (Anthropic's `aggregate_by_model()`, OpenAI's line-item text grouping) is inherently a
  vendor-wide fact today, not an org-scoped one. Producing a genuine **(org, model, day)** figure
  would require Langfuse to expose a *second*, finer proxy metric than the one R11's formula
  already needs — a per-(org, model) usage share, on top of the per-(org, vendor) share OQ-A2
  already flags as *unconfirmed* against Langfuse's live schema. Shipping a per-org model
  breakdown this round would silently compound one unconfirmed assumption with a second, finer,
  equally unconfirmed one — before the first has even been verified. That's a real risk, not a
  hypothetical one, and it's exactly the kind of API-shape dependency this document was told to
  flag rather than assume.
- R17's own reconciliation test ("per-model sums equal the vendor total, vendor totals equal the
  overall llm figure") is fully satisfiable at the vendor-wide level alone — nothing in R15–R17
  requires per-org to pass.
- This mirrors 002 design.md's own finding about Azure per-resource data: a fact that is
  genuinely shared/aggregate must never be rendered as if it belonged to one entity, or it
  misrepresents the data. A per-org model breakdown, if built by naively re-applying R11's
  org-share formula to the model split without confirming Langfuse can actually make that cut,
  would render a **fabricated-looking** org-level precision the underlying data doesn't support.

**Where it lives:** a new, dedicated, dashboard-wide view (parallel to Cost Gaps / Allocation
Methods / Unattributed Spend — reachable from top-level navigation, not buried), reusing the same
day-range picker from §1. It is explicitly **not** nested inside any org's detail page or attached
to any org's row in the totals matrix — doing either would visually imply a per-org fact that
doesn't exist. A compact link/expandable summary from the Totals view's LLM column (e.g. "▸ by
model") is recommended for discoverability, pointing to the same dashboard-wide page — not a
second, org-scoped rendering of the same data.

```
 LLM — model breakdown, 2026-07-22

 OpenAI — real vendor total: $214.30 (source: OpenAI Admin Cost API)
   gpt-4o input tokens ..........  $120.10  ≈ best-effort
   gpt-4o output tokens ..........  $58.20  ≈ best-effort
   (unlabeled/other line items) ..  $36.00  ≈ best-effort
   sum = $214.30 (reconciles to vendor total, R17)

 Anthropic — real vendor total: $340.55 (source: Anthropic Admin Cost API)
   Claude Opus ................... $210.00
   Claude Sonnet ................... $95.55
   Smaller models ................... $35.00
   sum = $340.55 (reconciles to vendor total, R17)

 ≈ = best-effort split, derived from OpenAI's line-item description text, not a vendor-verified
     per-model field (accepted limitation, R16). The TOTAL dollar figure is still the real,
     reconciled OpenAI Admin API total -- only its breakdown BY MODEL is approximate.

 This page shows vendor-wide totals only, not broken out per Sonic org (see note).
```

**R16's confidence distinction, concretely:**
- Anthropic's per-model rows render as plain, unmarked figures — a real, vendor-verified split,
  no caveat needed.
- OpenAI's per-model rows carry a distinct marker (glyph, e.g. "≈", *not* the same ring/warning
  marker `pool_degraded` uses, since it means a different thing: not "this total is incomplete,"
  but "this total is real and complete, only its allocation across models is approximate").
  Recommend reusing the existing muted "expected/calm, not an error" color semantics (the same
  tier already used for "awaiting data" — both are accepted, known, non-error conditions, not
  genuine faults), but with its own glyph, so it is never confusable at a glance with an existing
  state.
- Inline copy on the OpenAI section states explicitly, in words (not color alone, satisfying the
  constitution's "every requirement must be testable" bar literally): the split is best-effort,
  derived from line-item text, and that the vendor **total** (not the per-model split) is still a
  real, reconciled figure.
- OpenAI's model **labels** are rendered verbatim from whatever the line-item text yields (per
  R16's own wording) — never cleaned up, normalized, or merged across near-duplicate text variants
  by this document's own invention, since doing so would itself fabricate a precision the
  underlying data doesn't have. See Open Questions below for the un-resolved dedup question this
  creates.
- A small legend note near this page explains the "≈" marker once, mirroring
  `render_state_legend_html`'s existing "glyph + color + text, never color alone" doctrine, applied
  to a confidence distinction rather than a Computed/Blocked/Not-yet-run distinction.

### 5. New risk (not asked for, surfaced anyway): the shared job-status widget under two concurrent run cadences

Spec 003's own Dependencies item 9 says the scheduler now runs **two concurrent cadences** — a
daily sweep for the four in-scope categories, and the existing monthly sweep for vendor_saas —
and flags this as a structural consequence the original spec draft did not anticipate. 001's
existing job-status widget (R12, `fetch_job_status_response`) selects the single **newest**
`job_run` row and renders it as "the" last-run status. Once a daily sweep exists alongside a
monthly one, the daily sweep will run roughly 30× as often — meaning the newest row will almost
always be a daily-sweep row, and **the monthly vendor_saas sweep's own health becomes effectively
invisible** from the one widget a viewer is most likely to check first. This is structurally the
same shape of problem 001 design.md's own OQ-CROSS-5 already found for backfill-month visibility,
but here it is **permanent**, not an edge case — every single tick, not an occasional failure.

**Recommendation:** the job-status widget should show two lines, not one — "Daily categories: last
run completed `<ts>`" and "Vendor/SaaS (monthly): last run completed `<ts>`" — never collapsed
into a single "newest wins" status. This depends on `job_run` (or its equivalent) being able to
tell the two cadences apart at read time — a schema/API shape architect has not yet committed to
(Dependencies item 9 names the two-cadence coexistence as an open structural question, not a
solved one). Flagged here as a dependency, not assumed.

### 6. New risk (not asked for, surfaced anyway): the daily/monthly grain boundary for historical periods

R7 preserves existing month-start `cost_fact` history for the four now-daily categories,
unmodified; R1/R2 make *only new* rows for those categories day-keyed going forward. OQ-B2
(explicitly deferred, not resolved) leaves open whether historical months ever get backfilled to
real daily figures. That leaves a genuine, currently-unaddressed UX gap: if a viewer points the new
day-range picker at a date **before** this feature's cutover, what renders? There is no day-keyed
row there — structurally, not because "it hasn't run yet," but because the historical record for
that period only ever existed at month grain. Rendering that as an ordinary Not-yet-run cell would
be misleading (it reads as "this will compute soon," when in fact it structurally cannot, absent a
backfill decision that hasn't been made). This document does not resolve it — flagged as a genuine
open item for architect/product-owner, parallel in spirit to OQ-B2 but specifically about how the
**picker/matrix** should read for a pre-cutover date, not just whether backfill happens on the
backend.

---

## R4 — 6-hour recompute of the current day in place

### Flow
The existing "(month-to-date)" label pattern (`matrix_period_is_month_to_date`) generalizes to
"(day-to-date)" for the four daily categories' current-day cell, wherever that cell is the actual
current calendar day. Because vendor_saas keeps its own, independent "(month-to-date)" label for
its own current month (§2 above), a single matrix row can now legitimately show **both** labels at
once, on different cells — this must read as two distinct, correctly-scoped partial-period notices,
never one blended "still updating" banner across the whole row.

### States
- **Happy path** — a viewer reopens the dashboard after 6+ hours; the current day's cells for the
  four daily categories have recomputed in place; vendor_saas's current-month cell is unaffected
  unless the monthly sweep also just ran.
- **Error** — covered by 001's existing whole-run-failure/reaper handling (ADR-0016/0018/0019),
  now potentially split across two cadences — see Cross-cutting §5.
- **Empty** — a brand-new deployment with no run yet for either cadence; both "(day-to-date)" and
  "(month-to-date)" labels are simply absent, not fabricated as `$0`.
- **Edge** — a day-to-date figure updates mid-session while a viewer has the page open; no ADR/
  spec addresses live vs. stale-until-reload behavior (same open question 001 design.md already
  carries as OQ-R1-1, now applying at 30× the frequency given the daily cadence).

### Open Questions
- Carries 001 design.md's OQ-R1-1 (stale-until-reload), now more visible given daily (not monthly)
  recompute frequency.

---

## R5 — Day-level date-range API + day-over-day delta, alongside vendor_saas's month-grain figure

### Flow
Covered in full in Cross-cutting §2. `from_period`/`to_period` accept `YYYY-MM-DD` for the four
daily categories; every dashboard period-over-period comparison for those four computes
day-over-day; vendor_saas's own figure(s) and delta in the same response/view stay month-grain,
resolved by which calendar month(s) the requested day-range touches.

### States
- **Happy path** — a range spanning two adjacent days returns a day-over-day delta for the four
  categories; vendor_saas's figure(s) in the same response are independently month-grain, each with
  its own state.
- **Error** — an invalid range (inverted, unparseable, wholly outside retained history) returns an
  explicit 400, same discipline ADR-0020 §3 already established at month grain, carried to day
  grain.
- **Empty** — a valid day with no row yet renders Not-yet-run, same three-state vocabulary,
  distinct from a real `$0` — no new state introduced by day grain.
- **Edge — resolved (design call).** vendor_saas's delta is **never** silently interpolated into a
  day-over-day number just because the surrounding view is now day-grained — R5's own test text
  requires this explicitly ("confirm vendor_saas's figure... is still month-grain, not silently
  interpolated into a fabricated day figure").
- **Edge — flagged, not resolved.** Day-over-day deltas for infrastructure/LLM spend are likely to
  be considerably noisier (weekday/weekend effects, batch-job timing) than the month-over-month
  deltas this dashboard has shown until now — R5 mandates the day-over-day computation literally,
  so this isn't something to override, but a delta that swings wildly day to day risks being
  read as a real signal when it's mostly noise. **Assumption, not a spec fact:** a FinOps viewer
  benefits from a longer-horizon comparison alongside the mandated adjacent-day delta.
  Recommendation (not required by spec): additionally surface a secondary, non-binding comparison
  — e.g. "vs. same day last week" or a trailing 7-day average — so the mandated adjacent-day delta
  isn't the only comparison on offer. Flagged as a real usability risk worth a decision, not
  invented as a requirement.

### Open Questions
- Whether the secondary longer-horizon comparison above is worth building this round, or deferred
  — a genuine product call, not decided here.
- The multi-month vendor_saas collapse threshold (§2) — a tunable display default, not
  spec-mandated.

---

## R6 — The period-selection control

Fully covered in Cross-cutting §1. No content beyond that section — this subsection exists only
so R6 has an explicit heading of its own for traceability.

### Flow / States / Open Questions
See Cross-cutting §1.

---

## R7 — Historical month-start data preserved; the daily/monthly grain boundary

### Flow
Existing month-start `cost_fact` rows for the four now-daily categories remain queryable,
unmodified, per R7. From a UX standpoint, a viewer browsing backward in time with the new
day-range picker will, at some point, cross from "day-keyed data exists here" into "only
month-keyed history exists here" — a boundary this feature's own migration introduces and does not
resolve (Cross-cutting §6).

### States
- **Happy path** — a range entirely within the daily-grain era renders as designed throughout this
  document.
- **Error** — N/A, distinct from the edge case below.
- **Empty** — a genuinely pre-launch period with no data of any kind (predates even the old monthly
  regime) — unchanged from today's existing empty-state handling.
- **Edge — unresolved, flagged prominently (Cross-cutting §6).** A day-range request landing on a
  pre-cutover historical date for one of the four categories. Not-yet-run reads as "will compute
  soon" — false for this case. A distinct "no day-level data exists this far back (see the monthly
  history below)" state is one option; showing the old month-start figure instead when a requested
  day falls inside it is another (but risks the same "monthly figure standing in for a daily one"
  fabrication this whole document exists to prevent for vendor_saas specifically — applying it
  here too, even temporarily/historically, would be inconsistent). **Not resolved here** —
  genuinely dependent on OQ-B2's backfill decision, which spec.md itself defers.

### Open Questions
- The exact rendering for a pre-cutover historical day-level query — dependent on OQ-B2 (architect/
  sponsor), not decided in this document.

---

## R9 / R10 / R11 — LLM real-total + proxy-share sourcing (Admin API + Langfuse)

### Flow
None of R9/R10/R11 change what a Computed LLM cell *looks like* — the number is still a plain
dollar figure. What changes is its **provenance**, which is exactly what 001's existing read-only
Allocation Methods view (001 R10, `/allocation-rules`) exists to state in plain language. This is
the one concrete, required copy update spec 003 creates on an existing page: the LLM row's
`method_name`/`description` (whatever its exact current text — not independently re-verified
against the live seed data in this pass) needs to state the new mechanism: OpenAI's and
Anthropic's own Admin Cost APIs supply each vendor's real daily total; Langfuse's per-session usage
data determines each org's proportional share of that real total — no longer "Langfuse's own cost
estimate" framing.

### States
- **Happy path** — the Allocation Methods page states the new method in plain language, matching
  whatever the actual split formula (R11) does.
- **Error** — N/A; this is a static, read-only page (001's own existing invariant — "not computed
  per run" — is unaffected by this feature).
- **Empty** — N/A.
- **Edge** — a scripted `/api/allocation-rules` consumer (R18 parity, inherited) needs the same
  updated description text, not just the HTML page — same function backs both today
  (`fetch_allocation_rules_response`), so this should follow automatically once the underlying row
  is updated, not a separate edit.

### Open Questions
- **Depends on OQ-A2 (architect's, not this document's, to resolve):** R11's whole formula assumes
  Langfuse's per-session cost data can be split by vendor. If that assumption doesn't hold, the
  Allocation Methods copy above would need to state a different, weaker mechanism — flagged, not
  assumed resolved here.

---

## R12 / R13 / R14 — Per-vendor LLM blocking + the reshaped Unattributed view

### Flow
R12's own text says a vendor-unreachable slice "mirrors vendor_saas's 001 R6 per-vendor
independence" — this is a direct instruction to reuse the **existing** vendor/SaaS composite-cell
pattern (ADR-0010's compact-chip rendering, `_vendor_composite_cell`/`_vendor_qualifiers` in
`totals_render.py`), generalized from `{fathom, notion, hubspot}` to `{openai, anthropic}` for the
`llm` column. **This assumes architect's OQ-A3 resolves toward reusing/generalizing
`cost_fact.vendor_slice` for `llm` rather than an entirely separate dimension** — flagged
explicitly as a dependency on an API/schema shape not yet decided, per this document's brief. If
architect instead builds a structurally different shape, the underlying UI principle (compact,
per-vendor chips naming every distinct condition, never a single collapsed worst-case indicator)
still applies; only the exact field wiring would change.

R14 (unattributed spend preserved per-vendor) requires a real shape change to 001's existing
Unattributed page: today it is one blended figure per period; it must become **two independent
figures**, one per vendor, each independently Computed/Blocked — because R12/R13 make OpenAI's and
Anthropic's slices independently blockable (one vendor's Admin API down does not block the other's
unattributed figure; Langfuse itself down blocks both, per R13).

```
 Org A   LLM: $1,204.30                       (clean -- both vendors computed, no chips)
 Org B   LLM: $340 · OpenAI blocked · Anthropic degraded   (chips, same pattern as vendor/SaaS today)
 Org C   LLM: blocked -- Langfuse unreachable (blocks OpenAI AND Anthropic slices, R13)

 Unattributed LLM spend -- 2026-07-22
   OpenAI:     $12.40 / 5.8%
   Anthropic:  blocked -- Langfuse unreachable for this day
```

### States
- **Happy path** — both vendors' slices Computed for an org; the LLM cell reads as a clean figure,
  no chips, same as any other clean Computed cell today.
- **Error/Blocked (isolated, R12)** — one vendor's Admin API unreachable: that vendor's chip reads
  "blocked," the other vendor's contribution still shows, and the org's LLM total reflects only the
  computed vendor's amount (partial sum) — same partial-sum-plus-named-gap pattern the vendor/SaaS
  composite cell already uses today, not a new invention.
- **Error/Blocked (total, R13)** — Langfuse itself down: the **whole** LLM cell reads Blocked for
  every org, with reason text that makes clear this is a proxy-source outage affecting **both**
  vendors, not an isolated single-vendor issue — this distinction matters because R12's blast
  radius (one vendor) and R13's (both vendors, plus unattributed) look similar in the gaps view's
  existing `source_error` bucket unless the copy states which case applies.
- **Empty** — pre-first-run day, same Not-yet-run vocabulary, no new state.
- **Edge** — the Unattributed page's per-vendor split depends on the same OQ-A2 assumption R11
  does (a session's cost must already be resolvable to a vendor before it can be attributed to
  that vendor's unattributed bucket) — flagged, not assumed resolved.
- **Edge — excluded orgs (R18, inherited from 001 R5/ADR-0014).** A session resolving to org 65/780
  is dropped entirely, per vendor now, never folded into either vendor's unattributed figure —
  unchanged in kind from today, restated at the new per-vendor shape.

### Open Questions
- **Depends on OQ-A3** (architect's schema call) — the exact field shape the LLM composite cell
  reads from; flagged above, not assumed.
- **Depends on OQ-A2** — whether Langfuse's session data can be split by vendor at all, which both
  R11's core formula and this section's per-vendor Unattributed split rest on.
- Whether the gaps view needs a **new** classification bucket distinguishing "one LLM vendor's
  Admin API down" (R12) from "Langfuse itself down, both vendors affected" (R13) from the existing
  generic `source_error` bucket, or whether distinguishing copy within that bucket is sufficient —
  recommend the latter (no new bucket), but not settled by any spec text.

---

## R15 / R16 / R17 — Per-model LLM cost breakdown

Fully covered in Cross-cutting §4 (scope call, page design, confidence-distinction design). This
subsection restates States/Open Questions only.

### States
- **Happy path** — both vendors computed, multiple model lines each, summing exactly (within
  rounding) to each vendor's real total (R17).
- **Error/Blocked** — a vendor whose Admin API is blocked for the day (R12) shows its model
  breakdown section as Blocked too, with the same reason — never silently showing a stale,
  last-known model split as if it were current.
- **Empty** — a day where a vendor used exactly one model — degenerates to a single line, not an
  error.
- **Edge — rounding remainder (flagged, not resolved).** R17 permits "within rounding" — if a
  cent-level gap exists between the per-model sum and the vendor total, should it render as an
  explicit small "(rounding: $0.01)" line, or be silently absorbed into the last model's figure?
  Recommend the former (an explicit line), consistent with this project's "never silently reconcile
  away a discrepancy" ethic elsewhere — not settled by spec.
- **Edge — OpenAI label deduplication (flagged, not resolved).** OpenAI's line-item text may yield
  near-duplicate labels (casing/phrasing variants that plausibly mean the same model). This
  document recommends rendering every distinct text bucket verbatim, un-merged — inventing a
  normalization/merge rule would itself fabricate a precision the underlying data doesn't support.
  Not a spec-mandated rule either way.

### Open Questions
- OQ-A4 is resolved by this document's own call (vendor-wide only) — see Cross-cutting §4 for full
  justification and the explicit flag that a reviewer could reasonably choose per-org instead, once
  OQ-A2's session-level vendor-split question is independently confirmed.
- Rounding-remainder display and label-deduplication, both above — genuine open questions, not
  spec-settled.

---

## R18 — Org exclusion (65/780) at the new daily grain

### Flow
No change in kind from 001 R5/design.md's existing treatment — full disappearance from every
selector, matrix row, trend, and API response, now additionally covering the new per-vendor/
per-model LLM breakdowns and the shared-pool proxy denominators these introduce.

### States
Unchanged from 001 design.md's own R5 section — happy path (13 orgs, never 15, in every selector
including the new per-model page), no error/empty states apply, same "a viewer who knows these
IDs exist elsewhere finds nothing, with zero on-dashboard explanation" edge case already carried
there (OQ-R5-1/OQ-R5-2 from 001 design.md, unchanged, not re-litigated here).

### Open Questions
None new. Carries 001 design.md's OQ-R5-1/OQ-R5-2 unchanged.

---

## Requirements with no independent user-facing surface

Following 002 design.md's own precedent: these requirements are cadence, persistence, ADR-scope,
and read-only-boundary requirements with no dashboard surface of their own, beyond what is already
covered generically in the Cross-cutting model or 001/002's existing design docs. Not given their
own Flow/States/Open-Questions subsections so this isn't mistaken for an oversight:

- **R1** — daily persistence grain itself; underwrites every section above, not a UI surface on
  its own.
- **R2** — the orchestrator's daily run-target-period contract and the new two-cadence scheduler;
  its *consequence* (job-status ambiguity) is a real, new user-facing risk and is fully addressed
  in Cross-cutting §5, not skipped.
- **R3** — idempotent daily re-run; same "no duplicate rows" guarantee 001 R3 already established,
  restated at day grain, no new UI implication.
- **R8** — the ADR-supersession bookkeeping itself; a documentation/governance requirement, not a
  dashboard surface.
- **R19** — sole-writer persistence discipline; backend-only, no UI surface.
- **R20** — credential/read-only-boundary scope; backend-only, no UI surface.

---

## Traceability table

| Req | Disposition |
|---|---|
| R1 | No independent surface — underwrites Cross-cutting §2/§6 |
| R2 | No independent surface — its consequence covered in Cross-cutting §5 |
| R3 | No independent surface |
| R4 | Own section — day-to-date/month-to-date dual labeling |
| R5 | Own section — day-range API, day-over-day delta, vendor_saas reconciliation |
| R6 | Own section — Cross-cutting §1 (the picker) |
| R7 | Own section — Cross-cutting §6 (grain boundary) |
| R8 | No independent surface |
| R9/R10/R11 | Own section — Allocation Methods copy update, OQ-A2 dependency flagged |
| R12/R13/R14 | Own section — LLM composite cell, reshaped Unattributed view, OQ-A3 dependency flagged |
| R15/R16/R17 | Own section — Cross-cutting §4 (OQ-A4 scope call, R16 confidence distinction) |
| R18 | Own section — unchanged from 001 |
| R19 | No independent surface |
| R20 | No independent surface |
| OQ-A4 | Resolved by this document — Cross-cutting §4 |
| OQ-A5 | Resolved by this document — Cross-cutting §2 |
| OQ-B5 | Resolved by this document — Cross-cutting §3 |
| OQ-A2, OQ-A3 | Not this document's to resolve — flagged as dependencies wherever assumed |
| OQ-B2, OQ-B4 | Not this document's to resolve — OQ-B2 sharpened into a new UX edge case (Cross-cutting §6) |

---

## Self-assessed weaknesses of this revision (calibration)

1. **The KPI-tile grain-mixing risk (Cross-cutting §2) is the single highest-value finding in this
   document, and it is a concrete, present-tense risk in already-shipped code, not a hypothetical.**
   `org_render.py::compute_kpis` today sums all five categories' current-period amount into one
   "Total spend" figure with no grain-awareness at all, because it has never needed any — every
   category has always been month-keyed until now. If daily grain is wired in without also fixing
   this function, the very first KPI tile on the org-detail page would silently blend one day's
   infra/LLM spend with a whole month's vendor_saas bill into one number — exactly the class of
   quiet fabrication this entire project exists to prevent, on the page most likely to be a
   viewer's first stop.
2. **This document's OQ-A4 call (vendor-wide only, not per-org) is a genuine judgment call in a
   space the sponsor explicitly left open, not the only defensible answer.** A FinOps engineer
   sponsor could reasonably want per-org model attribution eventually; this document recommends
   against it *this round* specifically because it would compound an already-unconfirmed
   assumption (OQ-A2) with a second, finer one, not because per-org model data is undesirable in
   principle.
3. **Several concrete rendering recommendations here (the LLM composite cell reusing
   `_vendor_composite_cell`'s chip pattern, specifically) assume architect resolves OQ-A3 toward
   generalizing `vendor_slice` rather than a structurally different shape.** That assumption is
   flagged at each point it's made, but if architect goes the other way, the exact wiring
   recommended above would need rework — the higher-level UX principle (compact, per-vendor chips,
   never a collapsed worst-case indicator) would still hold, the specific reuse claim might not.
4. **The two-cadence job-status finding (Cross-cutting §5) and the historical grain-boundary
   finding (Cross-cutting §6) are both inferred from reading spec/ADR/code text, not from running
   this system against real daily data — because daily grain does not exist in this codebase yet.**
   Both are structural, foreseeable consequences of the spec's own stated design (the two-cadence
   scheduler is spec 003's own Dependencies item 9; the grain boundary is a direct consequence of
   R1+R7+OQ-B2 read together), not speculative — but neither has been observed, only reasoned
   through, and should be weighted accordingly until a real implementation exists to check against.
5. **The day-over-day delta noise concern (R5) is asserted from general cost/usage-volatility
   reasoning, not from Sonic's actual historical data** (no daily history exists yet to check this
   against). It may turn out day-over-day cost swings are small and this concern is overstated —
   flagged as a real risk worth a decision, not a confirmed defect.
