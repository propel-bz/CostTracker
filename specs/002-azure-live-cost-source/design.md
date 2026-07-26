# Design: Azure Live Cost Source — Gaps-View Copy & Layout (R5/R6/R7)

Owner: ux-designer · Status: DRAFT — requires approved spec.md (spec.md itself is still
`Status: DRAFT — pending sponsor sign-off`, so this document is one layer downstream of an
unratified spec; every R5/R2's mapping/R3's exclusion caveats spec.md itself already flags as
open are inherited here, not re-litigated)

## Scope note

Spec 002 has thirteen requirements (R1–R13). This document designs only the three that introduce
a new user-facing surface on the existing gaps view, per the delegating brief: **R5** (pool_degraded
caveat for Azure-sourced buckets), **R6** (per-resource gaps-view detail), **R7** (blocked-cell copy
for missing Azure credentials). The remaining ten (R1–R4, R8–R13) are cadence, mapping,
non-duplication, discovery-scope, org-exclusion, write-path, and idempotency requirements with no
independent user-facing surface beyond what 001's existing design.md already covers generically
(Computed/Blocked/pool_degraded rendering, R9 gaps view, R18 JSON parity) — they are not given their
own subsections here, so this isn't mistaken for an oversight.

This is copy/layout guidance for the **existing** `/gaps` view (`app/web/gaps_render.py`,
`app/web/costs_api.py::fetch_gaps_response`, wired by `app/web/main.py`'s `/gaps` and `/api/gaps`
routes) — no new page, no new route, no new visual system. Every recommendation below is stated as
an extension of a named, existing function or constant, not a freestanding proposal.

## Inputs read

- `specs/002-azure-live-cost-source/spec.md` (full) — R2, R3, R4, R5, R6, R7, R9, Dependencies §6,
  Open Questions.
- `specs/001-sonic-cost-dashboard/spec.md`, `specs/001-sonic-cost-dashboard/design.md` (full) —
  cross-cutting rendering model, R9/R16 sections, constitution-derived interaction constraints.
- `/home/shreyash/VSCode/trypropel/constitution.md` (repo root).
- `app/web/gaps_render.py`, `app/web/costs_api.py::fetch_gaps_response`, `app/web/main.py`'s
  `/gaps`/`/api/gaps` routes (current, real code — not a stub).
- `app/compute/vendor_saas.py`, `app/compute/storage_shared_infra.py`, `app/compute/data_pipeline.py`
  (existing `blocked_reason`/`pool_degraded` copy conventions).
- `specs/001-sonic-cost-dashboard/adr/0004-...md`, `.../adr/0009-...md` (the pool_degraded mechanism
  and its literal caveat wording).
- `poc_azure_cost_usage.py` (the `UsageCostLine` shape R6 persists: `resource_name`,
  `resource_group`, `category`, `method`, `amount_usd`, `note`; `known_total_usd`'s
  exclude-unavailable behavior).

## Users / Personas (unchanged from 001, confirmed against spec.md)

No new persona. Same unauthenticated internal Sonic staff, same "without reading code or logs"
constraint (001 G4) applied to every string this document proposes. Azure resources are shared,
multi-tenant infrastructure with **no per-org identity** (spec.md Non-Goals) — a direct UX
consequence used repeatedly below: any Azure-resource-level fact (R6) is a property of
**(bucket, period)**, never of an individual org, and must not be rendered as if it were.

## Constitution-derived interaction constraints (extending 001 design.md's own section, not re-deriving)

- **Secrets never committed (root constitution.md #2)**, already read by 001 design.md as extending
  to runtime copy: no blocked-reason string may expose credential material, a raw exception, or
  internal-only jargon a non-technical Sonic staffer can't parse (G4). This is a concrete, actionable
  finding against the pattern R7 is asked to mirror — see R7 below: the existing Fathom/Notion
  precedent (`"FATHOM_API_KEY not set (T7 MissingCredentialError) -- Fathom source unavailable"`)
  embeds an internal ticket ID (`T7`) directly into copy that renders verbatim on the live page
  (`gaps_render.render_gaps_body`'s reason-group `<h5>`). That's a pre-existing, minor smell, not
  something this document fixes retroactively — but R7's new Azure string should not copy it.
- **Every requirement must be testable (#4)**: R5's own test text ("the gaps view shows the caveat
  naming the excluded-line count") requires the rendered caveat to literally contain a count and the
  word "understate" (or equivalent) — this makes the caveat a **templated string, not a static
  constant**, a real change of kind from every existing `gaps_render.py` copy constant (see R5
  below).
- **No actor marks its own work as verified (#3)**: this document is design guidance, not a claim
  that R5/R6/R7 are implemented or correct — same posture 001 design.md took throughout.

---

## Cross-cutting finding, read before R5/R6 below

`gaps_render.py`'s **Blocked** section already nests two levels (`by_category` → `_ReasonGroup`,
built in `_classified_groups`/`build_gaps_payload`) — this is exactly the shape a large, multi-cause
list needs to stay scannable, and it's why R9's "heavily populated list… must stay scannable" edge
case is already handled there.

`gaps_render.py`'s **Degraded** section has **no such nesting today**. `render_gaps_body` emits
one static caveat (`DEGRADED_SECTION_NOTE`) followed by a single flat `<ul>` of every
`payload["pool_degraded"]` entry, with no grouping by cause, bucket, or period at all:

```python
parts.append(f"<p>{_esc(DEGRADED_SECTION_NOTE)}</p>")
if payload["pool_degraded"]:
    parts.append("<ul>")
    for entry in payload["pool_degraded"]:
        parts.append(f"<li>{_entry_label(entry)}</li>")
    ...
```

That was correct when `pool_degraded` had exactly one possible cause (a sibling org's proxy metric
unmeasurable — ADR-0004/0009/0013). R5 introduces a **second, structurally different** cause (the
Azure-sourced bill *numerator* incomplete, not a sibling org's denominator input — spec.md
Dependencies §6 says this explicitly and calls for its own ADR rather than silently overloading
ADR-0004/0009's wording). Two consequences follow directly:

1. **The single static `DEGRADED_SECTION_NOTE` can no longer be the only degraded copy.** Its literal
   text — "at least one sibling org in the same pool is unmeasurable… may overstate this org's true
   share" — is **factually wrong** for the Azure cause: nothing about a sibling org is at issue, and
   the direction is **understate**, not overstate (excluding a resource line from the bill's
   numerator makes the total, and every org's proportional share of it, too *low*, not too high).
   Rendering the existing note verbatim on an Azure-caused degraded cell would misinform the exact
   viewer this project exists to keep honest. This is the single most important finding in this
   document — see "Self-assessed weaknesses" at the end for why it's flagged this prominently.
2. **The Degraded section needs the same category/group nesting the Blocked section already has**,
   keyed by *cause* first (sibling-unmeasurable vs. Azure-bill-incomplete), then by
   `(cost_type, period)` within the Azure cause specifically (see R5/R6 below) — never by
   individual org, since the underlying fact is never per-org.

**Recommendation:** add a `classify_degraded_cause`-style function alongside the existing
`classify_blocked_reason`, and give `build_gaps_payload`/`render_gaps_body` a `pool_degraded_by_cause`
structure parallel to `blocked_by_category`. This is additive to `gaps_render.py`'s existing
vocabulary/pattern, not a rewrite of it.

---

## R5 — `pool_degraded` caveat for Azure-sourced buckets

### Flow

1. A scheduled or triggered run prices Azure resources for a period; one or more lines in
   `infra_storage`/`infra_shared`/`data_pipeline` price as `unavailable` (R4).
2. That bucket's total for the period is the sum of only the non-`unavailable` lines (R4) — never
   `$0` for the excluded lines, never silently dropped.
3. Every in-scope org's cell for that bucket/period is `pool_degraded=true` (same mechanism as
   ADR-0004/0009, extended per spec.md Dependencies §6's flagged new-ADR need).
4. The gaps view's Degraded section shows, once per `(cost_type, period)` — not once per org — a
   caveat stating **how many** lines were excluded and that the total **may understate** real spend.
5. R6 (below) attaches the specific resource(s)/reason(s) to that same group.

### States

- **Happy path** — a period with zero `unavailable` lines in a bucket: `pool_degraded=false`
  everywhere for that bucket/period, no caveat rendered, no change from today's behavior.
- **Error** — N/A as its own condition; a degraded cell is, by definition (R2/ADR-0004), Computed
  with a caveat, never Blocked. **Boundary to state explicitly:** `pool_degraded` and `blocked` are
  mutually exclusive per cell. If the Azure adapter cannot construct at all (R7), the whole bucket is
  Blocked for that period and R5 does not apply — a bucket is never simultaneously "Blocked" and
  "degraded" for the same org/period. Worth stating on-page or at least in the caveat copy itself so
  a viewer doesn't go looking for a missing degraded flag on a cell that's actually Blocked.
- **Empty (unresolved by spec.md, carried here, not invented)** — a bucket with **zero Azure
  resources discovered at all** for a period (e.g., a future misconfigured filter, even though R8
  scopes discovery to the whole subscription this sprint). spec.md's own Open Questions section
  flags this explicitly and defers the ADR-0012 "genuinely $0" vs. some other reading to the
  architect — this document does not resolve it either. See Open Questions below.
- **Edge — multiple causes on one cell.** A cell can be `pool_degraded=true` for **both** reasons at
  once in principle (a sibling org's storage-byte share unmeasurable *and* this period's Azure bill
  excluded lines) — these are independent, orthogonal facts about the same cell. The caveat must show
  both notes, not just one (whichever the rendering code checks first), or a viewer reading only one
  caveat will believe the other condition doesn't exist.
- **Edge — count is a property of the group, not the org.** Every in-scope org sharing a bucket/period
  has the *same* excluded-line count; rendering the caveat once per org (13 near-identical sentences)
  would both clutter the page and misleadingly imply the count could differ per org. Group first.

### Decisions / concrete copy recommendation

- Add a **new degraded cause**, parallel to (not replacing) the existing ADR-0004/0009 cause. Keep
  `DEGRADED_SECTION_NOTE` exactly as-is for the sibling-unmeasurable cause; add a second, function
  (not constant) note for the Azure cause, e.g.:

  ```
  def azure_bill_degraded_note(excluded_count: int) -> str:
      return (
          f"This bucket's total for this period is Azure-sourced but excluded {excluded_count} "
          f"Azure resource line(s) priced 'unavailable' (see the resource list below). The shown "
          f"total, and every org's share of it, may UNDERSTATE real spend -- not overstate it. "
          f"This is a different condition from the pool-incomplete caveat above: the bill itself "
          f"is incomplete, not one org's usage share."
      )
  ```
  This is deliberately the **first parametric** caveat string in `gaps_render.py` — every existing
  one (`HONESTY_NOTE`, `ZERO_STATE_NOTE`, `DEGRADED_SECTION_NOTE`) is a fixed constant because their
  underlying facts never varied by count. Flagging this plainly since it's a real change of kind for
  whoever implements it, not a drop-in constant.
- Render one such note per `(cost_type, period)` group inside the Degraded section, with the
  affected org list nested underneath it — structurally identical to how a Blocked
  `_ReasonGroup`'s `<h5>` + `<ul>` of entries already renders today, just applied to Degraded for the
  first time (see Cross-cutting finding above).
- Reuse the *existing* `pool_degraded=true` flag and existing gaps-view section — spec.md is explicit
  that R5 "extends" the mechanism, not replaces it (Dependencies §6). No new top-level page section.

### Open Questions

- **Does the new ADR spec.md's Dependencies §6 calls for exist yet, and will it settle the exact
  caveat wording?** Not this document's job to write that ADR — it's flagged there as still needed.
  The copy above is a proposal for that ADR to ratify or correct, not a finished, sponsor-approved
  string (parallel to how 001 design.md treats every pre-ADR proposal).
- **Zero-resources-discovered edge case** (carried verbatim from spec.md's own Open Questions,
  not resolved here): does this render as Computed-`$0.00` (ADR-0012's existing "genuinely zero"
  reading) or some other explicit state? A determined viewer currently cannot distinguish "Azure
  genuinely has nothing here" from "Azure discovery quietly returned nothing" for any proxy-allocated
  category — this would be the same class of gap ADR-0015 already accepts for the vendor zero-bill
  case, but nothing has accepted it here yet.
- **Should the Azure-cause caveat name which of the three buckets it's for, inline, or is grouping by
  cost_type-then-period sufficient?** Recommend the latter (the group heading already carries
  cost_type/period) — flagged as a judgment call, not an ADR-settled fact.

---

## R6 — Per-resource gaps-view detail

### Flow

1. Within a degraded-by-Azure-cause group (R5) or a blocked-by-missing-credential group (R7), the
   gaps view can show the specific resource(s) responsible: `resource_name`, `resource_group`, the
   category label (`infra_storage`/`infra_shared`/`data_pipeline`'s Azure-side sub-category, e.g.
   "PostgreSQL Flexible Server — storage"), `method` (always literally `"unavailable"` for a line
   that surfaces here), and the `note` text explaining why (mirrors `poc_azure_cost_usage.py`'s
   `UsageCostLine` fields exactly — R6's own persistence requirement names these same five).
2. Rendering is **recommended as an expandable disclosure nested under each `(cost_type, period)`
   group** (e.g., a native, no-script-required `<details>/<summary>` element or an equivalent
   collapsed-by-default nested list) — collapsed by default when the line count is large (Databricks,
   below), simply present (no need to collapse) when it's a handful.

### Where this renders — explicit recommendation, not a menu

Four options were on the table; recommending **one**, with reasoning, not leaving this to the
implementer to pick:

- **Not inline in the R7/R8 totals matrix cell.** 001 design.md's own OQ-R7-1 already flags that
  matrix cells must stay compact; spec.md's own R6 wording scopes this to "the cost-gaps view (001
  R9)" specifically, not the totals view. Cramming a resource list into a dense org×category grid
  cell would recreate exactly the clutter risk the parent brief is asking this document to avoid.
- **Not a tooltip.** A tooltip is invisible to `/api/gaps`'s JSON consumer (001 R18 requires JSON
  parity for every dashboard view) and is not reliably copy-pasteable or screen-reader-navigable by
  default — both matter for an unauthenticated internal tool with no stated accessibility exemption.
- **Not a single flat detail line per resource with no grouping**, for the reason already stated in
  the Cross-cutting finding: 238 resources subscription-wide, "a handful" surfacing most periods,
  but at least the entire Databricks category every period (R9) — an ungrouped flat list degrades
  exactly the way R9's own "heavily populated list… must stay scannable" edge case already warns
  against for Blocked, and nothing currently protects Degraded from the same fate.
- **Recommended: an expandable, per-`(cost_type, period)`-group disclosure**, nested inside the
  Degraded (R5) or Blocked (R7) section exactly where that group already renders, listing every
  affected resource line in full (never truncated, never "and N more" — completeness is the whole
  point of R6; see R9's existing "none silently missing" standard). This is a genuinely **new**
  interaction primitive for this codebase (grep confirms zero existing `<details>`/collapse markup
  anywhere in `app/web`) — flagged plainly as such, not smuggled in as "just extending the existing
  pattern." If introducing any new interactive element is out of bounds for this ticket's scope, the
  fallback is: render every line always-expanded, and simply put the Databricks group last / visually
  deprioritized so a handful of *interesting* (non-permanent) unavailable lines aren't buried under
  a permanent, expected one. Both satisfy R6's literal text; the disclosure version scales better,
  the flat version needs zero new markup semantics.

### States

- **Happy path** — a handful (2–5) of named, unavailable resource lines for a bucket/period, each
  showing name/group/category/note; fully visible without needing to expand anything if the
  collapsed-by-default threshold is set above that count.
- **Error (upstream data gap, not this view's own error)** — a persisted resource line missing one of
  its five fields (e.g., `note` empty because of an upstream bug). Render an explicit placeholder
  ("no note recorded") rather than an empty cell or a silently dropped row — matches this codebase's
  existing discipline (e.g. `classify_blocked_reason`'s explicit `other` bucket for an unrecognized
  reason, never silently dropped).
- **Empty** — no bucket is currently degraded or blocked for an Azure cause: this sub-section simply
  doesn't render, folding into the existing `ZERO_STATE_NOTE` positive-empty-state framing
  (unchanged, reused, not redesigned here).
- **Edge — Databricks volume (R9 of spec.md).** Databricks DBU lines are `unavailable` **by design**,
  every period, indefinitely (deferred, not a bug). This means `data_pipeline` will show
  `pool_degraded=true` with at least the Databricks resource line(s) named, in *every* period, from
  launch onward — a permanent, expected fixture of this view, not a transient incident. Recommend the
  Databricks group's disclosure defaults to **collapsed**, and its note explicitly says "by design,
  deferred this sprint" so a viewer doesn't treat it as a live incident to chase (parallel to 001
  R16/ADR-0013's existing "expected, not an error" framing for HubSpot's launch-heavy Blocked state).
- **Edge — shared, not per-org.** The same resource-line list applies to every in-scope org sharing
  that bucket/period (Non-Goals: "no per-org identity anywhere in the source data"). The org-detail
  view (001 R8) must **not** attempt to show this per-org — R6's own text scopes it to the gaps view
  only, and inventing an org-scoped rendering here would misrepresent shared infrastructure as if it
  had per-org attribution, contradicting spec.md's Non-Goals directly.
- **Edge — resource-to-bucket mapping itself is uncertain.** spec.md's own Open Questions flag that
  R2's line-to-bucket mapping is a proposed, unconfirmed judgment call, and that Airbyte-hosted
  compute may need a resource-group-name override not yet designed. If a resource is later found to
  be mis-routed to the wrong bucket, R6's detail view would faithfully show it under the *wrong*
  bucket's degraded group — this document cannot resolve a mapping question that spec.md itself
  defers to sign-off/architect; flagged here only so it isn't lost.

### Open Questions

- **Permanently-unavailable-by-design vs. transiently-unavailable copy distinction.** Not one spec.md
  requirement distinguishes these two cases in the caveat/count itself (R5's test only asks for a
  count and "may understate" framing). Recommend the `note` text be the single place this
  distinction lives (as sketched above), rather than inventing a second flag/field not in R6's
  persistence list — but this is a recommendation, not a resolved requirement.
- **Collapse threshold.** What line count triggers "collapsed by default" vs. "just show it"? Not
  specified anywhere; recommend a small fixed number (e.g. 3) as a tunable display default, mirroring
  how 001 ADR-0020 §5's `DEFAULT_RANGE_MONTHS` is an explicitly tunable, non-binding default.

---

## R7 — Blocked-cell copy for missing Azure credentials

### Flow

1. `AZURE_SUBSCRIPTION_ID`/`AZURE_TENANT_ID`/`AZURE_CLIENT_ID`/`AZURE_CLIENT_SECRET` are absent; the
   Azure adapter raises at construction (mirrors `MissingCredentialError`, per spec.md R7).
2. 001 R4's per-category isolation catches this; `infra_storage`, `infra_shared`, and
   `data_pipeline` each render Blocked for every in-scope org, for that period — all three, not one
   (this is a wider blast radius than a single vendor slice, see States below).
3. The gaps view lists this exactly like any other Blocked reason: grouped, counted, never silently
   missing (R9's existing test, unchanged).

### Recommended copy (parallel to, not copied verbatim from, the Fathom/Notion precedent)

Existing precedent (`app/compute/vendor_saas.py`):
```
"FATHOM_API_KEY not set (T7 MissingCredentialError) -- Fathom source unavailable"
```
Proposed Azure parallel — **one reason string per bucket**, cost_type-suffixed, matching
`storage_shared_infra.py`'s own established convention (`"monthly total not supplied for {cost_type}
/ {period}"`) rather than one shared string across all three buckets, so each bucket still gets its
own reason-group heading in the Blocked section:

```
"AZURE_SUBSCRIPTION_ID/AZURE_TENANT_ID/AZURE_CLIENT_ID/AZURE_CLIENT_SECRET not set "
"(MissingCredentialError) -- Azure cost source unavailable for {cost_type} / {period}"
```

Deliberately **drops** the internal ticket-token (`T7`) the Fathom string carries — see
"Constitution-derived interaction constraints" above. This is a small, explicit improvement over the
precedent it's extending, not a silent deviation; flagged as such so it isn't mistaken for an
inconsistency.

This string already contains the literal substring `"not set"`, so `gaps_render.classify_blocked_reason`
routes it to `CATEGORY_SOURCE_ERROR` ("Source / API error") **with no code change to the classifier
itself** — only its description text needs a word added.

### Required companion edit (anchor named explicitly)

`gaps_render.py`'s `CATEGORY_DESCRIPTIONS[CATEGORY_SOURCE_ERROR]` currently reads: *"a Fathom/Notion/
Langfuse API error, or a missing credential"* — enumerates three sources by name and would read as
if Azure could never land in this bucket, even though the classifier itself would already correctly
route an Azure reason here. Needs "Azure" added to that enumeration; a one-word-class copy fix, not a
logic change.

### States

- **Happy path** — `AZURE_*` vars present and valid; no blocked rows from this cause at all.
- **Error/Blocked** — all three buckets, every in-scope org, for the affected period, share the same
  templated reason text; grouped into three separate reason-groups (one per cost_type) inside the
  existing "Source / API error" category, per the classifier behavior above.
- **Empty** — N/A; this is itself the description of an empty/absent-input condition.
- **Edge — largest expected reason-group at real launch.** If `AZURE_*` is simply not yet configured
  in a given deployment, this produces up to (13 in-scope orgs × 3 buckets =) 39 blocked rows every
  period until configured — a real, expected, deployment-stage fact, not a system error, parallel to
  001 R16/ADR-0013's existing framing for HubSpot's launch-heavy Blocked state. Recommend the same
  "expected, not an error" framing be extended to cover this specific cause explicitly, the same way
  ADR-0013 did for HubSpot, rather than assuming R16's existing blanket copy already covers it (001
  design.md's own OQ-R16-1 already warns against assuming R16's reassurance applies uncritically to
  every Blocked cause without checking).
- **Edge — historical periods stuck on the pre-Azure manual-total reason (real risk, grounded in
  001's own precedent, not invented).** Before this feature ships, these same three buckets render
  Blocked with `"monthly total not supplied for {cost_type} / {period}"` when a manual total is
  absent (001 R6/ADR-0004). After this feature ships, only the trailing backfill window + current
  month get recomputed on the next tick (001 ADR-0021/0023) — a period *outside* that window keeps
  its old, pre-Azure reason text indefinitely, never flipping to the new Azure-sourced reason (or to
  Computed) even if Azure would now happily price it. This is the **same structural pathology** 001
  design.md's OQ-CROSS-5 already identified and ranked as its #1 open risk (a stored Blocked reason
  going stale-false because only a bounded window gets refreshed) — recurring here as a direct
  consequence of this feature's own migration, not a new invention. Flagged, not resolved: whether a
  one-time backfill sweep beyond the normal trailing window is warranted when this feature ships is
  a `plan.md`/architect decision, not a UX one, but the gaps view has no way to distinguish "this
  reason is still true" from "this reason predates the Azure cutover" either way.
- **Edge — interaction with the undecided manual-entry-fallback question.** spec.md's own Open
  Questions leave open whether the pre-existing manual-entry mechanism for these three buckets is
  fully retired or kept as an operator override when Azure is blocked. If kept, a bucket/period could
  plausibly be blocked for **either** cause (Azure creds missing, or the fallback manual total also
  absent) — not resolved here; see Open Questions.

### Open Questions

- **One shared reason string across all three buckets, or three distinct (cost_type-suffixed) ones?**
  This document recommends the latter (above) for grouping/scannability reasons, but it's a judgment
  call, not something spec.md states either way.
- **If the manual-entry fallback is kept:** does the gaps view need copy that distinguishes "Azure
  itself isn't configured yet" from "the fallback manual total also wasn't entered" for the same
  bucket/period, or is a single generic Blocked reason sufficient? Not resolved by spec.md — explicitly
  deferred to `plan.md`/architect there, so it isn't resolved by invention here either.
- **Should the three per-bucket reason-groups be visually clustered** (so a viewer immediately reads
  "one root cause, three buckets" rather than investigating three separate-looking incidents), or is
  today's flat alphabetical-by-reason-text ordering sufficient? Not addressed by spec.md; recommend
  clustering, not required.

---

## Self-assessed weaknesses of this revision (calibration)

1. **The "may overstate" vs. "may understate" direction error is the single highest-value catch in
   this document, and it exists only because the existing code was actually read rather than assumed
   parallel.** If this document had simply said "extend `DEGRADED_SECTION_NOTE` to the Azure case,"
   as the delegating brief's phrasing could be read to invite, the shipped copy would have told every
   viewer the exact opposite of what's true about their own numbers. That the fix is a two-line note
   change doesn't make the risk of skipping this check small — it's precisely the kind of
   silently-wrong-in-a-plausible-sounding-way defect this whole project exists to eliminate.
2. **This document introduces one genuinely new interaction primitive (a collapsible disclosure) into
   a codebase that has never had one**, while the brief also says "not a new visual system." I've
   flagged this tension explicitly and given a no-new-markup fallback rather than picking one
   silently — but I can't rule out that "expandable" in the brief was meant more loosely than a
   literal new widget, and a reviewer may disagree with which reading I picked.
3. **The historical-stale-reason edge case (R7) is asserted with high confidence but not verified
   against real data** — it's a structural inference from how 001's own ADR-0021/0023 trailing-window
   mechanism is documented to work, cross-checked against this feature's own migration, not something
   observed in a live run (there is no live run: plan.md/tasks.md for 002 are still template stubs).
   If the architect's eventual plan.md adds an explicit one-time backfill for this cutover, this
   entire edge case may turn out moot — flagged as a real risk on paper, not a confirmed defect.
4. **This document, like 001's own design.md, is derived from spec/ADR/code text, not from running
   code against real Azure data or a real degraded period.** The exact resource-line field values
   quoted here (from `poc_azure_cost_usage.py`) are the standalone script's shape today; nothing
   guarantees the wired-in adapter (not yet built — plan.md/tasks.md are stubs) will persist them
   identically, only that spec.md R6 requires it to.
