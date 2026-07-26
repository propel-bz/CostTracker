# Design: Sonic Cost Dashboard — User Flows & Interaction States (v1)

Owner: ux-designer · Status: DRAFT — Revision 5 (ADR-integrated, extended to 0022–0024). Supersedes
Revision 4's method only where new ADRs require it; Revision 4's already-settled citations are
carried forward unchanged except where noted below.

## Scope and method

Every accepted ADR under `adr/` is binding, not one recommendation among several. This revision
reads all 24 ADR files (`0001`–`0024`) — 23 `accepted`, one (`0002`) `deferred` — and, for every
place an earlier revision listed an Open Question, checks whether an accepted ADR already answers
it. Where one does, the item is written up below as a **Decision** citing the ADR directly, never
left as an Open Question, regardless of how `spec.md`'s own prose is worded. Where no ADR
addresses it, it stays an Open Question, stated plainly as unresolved. Every subsection still
traces to the `spec.md` requirement ID named in its heading. **R14 and R15 are not designed** —
`spec.md`'s own "Deferred to next sprint" section drops them from v1 by explicit sponsor decision;
see the note after R13.

**What's new since Revision 4 (which covered `0001`–`0021`):**
- `adr/0022` — a pure technical-correctness fix (the run's target period wasn't actually reaching
  the computation; it only reached `job_run.period`). No new user-facing behavior; it makes
  `adr/0021`'s already-designed behavior *actually true*. Cited below wherever Revision 4 described
  the trailing-window self-heal, because that description's reliability depended on this fix
  existing.
- `adr/0023` — reconciles `0021` and `0022` by ruling a scheduled tick is a **sweep of N
  single-period runs**, not one multi-period run, and rules which run R12 shows as "the last run."
  This has real, previously-undescribed user-facing consequences for R1/R9/R12, detailed below, and
  it surfaces a genuine new usability risk (see the new Open Question **OQ-CROSS-5**).
- `adr/0024` — scopes *where* F2's read-only-connection mechanism is verified during development
  (dev host now, named production host deferred to a later deployment-verification step). This is
  a build/deployment-process decision with no dashboard-facing surface at all — no flow, screen, or
  copy changes as a result. Noted here once so it isn't mistaken for an unreviewed ADR; it does not
  recur below.

Two ADRs are handled specially:
- `adr/0002` (finops role storage) is `Status: deferred` — its question is explicitly not decided,
  only postponed. Cited only where relevant to the R14/R15 deferral note, never as a resolution.
- Every other ADR referenced below is `Status: accepted` (several via a distinct
  sponsor-ratification line, some self-ratified by the architect for purely technical,
  no-product-tradeoff decisions — both count as accepted for this document's purposes).

---

## Users / Personas (as stated in spec.md, confirmed against ADRs)

- **Internal Sonic staff on the trusted internal network** — the only functional persona with a
  dashboard flow in v1. No login, no role distinction: anyone who can reach the app can view every
  dashboard page and API response, and can trigger an on-demand refresh (R13). This persona does
  **not** enter monthly manual bill totals through the dashboard — `spec.md` places that in a
  separate offline process (Non-Goals; confirmed unchanged by any ADR).
- **Sponsor** — owns sign-off on the spec and on every ADR decision cited below. No
  distinct dashboard view or workflow is defined for this persona; none is invented here.
- *(Named in spec.md, explicitly out of v1)* **finops-admin / finops-read** — dropped from v1.
  `adr/0002` (deferred) and `adr/0005` (accepted) together confirm this was not silently dropped:
  `adr/0005` records mandatory compensating controls for shipping unauthenticated (network binding,
  read-only+bounded-timeout prod credential, rate-limited/single-flighted refresh, deferred auth
  tables kept out of the applied v1 schema). None of those controls are visible to a dashboard
  viewer — flagged again under R14/R15 below.

**Assumptions made explicit (not facts):**
- Desktop-browser use is assumed from the "internal staff" / "trusted internal network" framing. No
  ADR touches device, browser, responsive-layout, offline, keyboard-navigation, or localization
  behavior. Still a gap for product-owner to close in `spec.md`.
- "Internal Sonic staff" is not qualified anywhere by finance or data fluency. G4's framing —
  visibility "without reading code or logs" — is treated below as a hard constraint on every
  blocked-reason string and status label.

---

## Constitution-derived interaction constraints

- **Secrets never committed (#2)** extends to runtime copy: no blocked-reason string, error
  surface, or refresh-trigger response may expose credential material, a raw exception, or an
  internal table/column name. `adr/0001` and `adr/0005` give this teeth: the prod credential is
  read-only with a bounded `statement_timeout` (`adr/0001`), and `adr/0005` control 2 restates that
  boundary as a security control. `adr/0024` confirms the mechanism itself is currently verified
  against the dev host, not literal named production, during active development — a build-process
  detail, not a change to this copy-level constraint or to what a viewer sees.
- **No actor marks its own work as verified (#3)** applies to this document itself — every item
  below is either a direct quote/paraphrase of an accepted ADR's Decision text (cited) or an
  explicitly labeled Open Question, never asserted as "working."
- **Every requirement must be testable (#4)** — testable-at-the-data-level and
  buildable-without-guessing are different bars; this revision's Open Questions section is narrower
  than Revision 4's but gains one genuinely new item (OQ-CROSS-5) that Revision 4 could not have
  found, because it only exists as a consequence of `adr/0023`.
- **Destructive/irreversible actions require explicit sponsor confirmation (#5)** — R13's trigger is
  a recompute, not a deletion, so it doesn't fall under this rule's letter. `adr/0005` control 3
  mandates a rate limit and single-flight guard on `POST /api/refresh`; `adr/0017` §2 specifies the
  guard's user-visible contract (`accepted` / `skipped_concurrent` / `rate_limited`); `adr/0023` §2
  clarifies the lock is now held for a whole sweep, not re-acquired per month, which *tightens* this
  guarantee (an interleaving trigger mid-sweep still cleanly returns `skipped_concurrent`) rather
  than weakening it.

---

## Cross-cutting rendering model

R2 defines a binary: after a run, every `(org, category)` combination for a period is exactly one
of Computed or Blocked, never a fabricated `$0.00`. Several structural points recur across nearly
every view; each is resolved or narrowed below.

### Decisions (resolved by ADR)

1. **Not-yet-run is a distinct, mandatory third state — resolved by `adr/0007` §2, reinforced by
   `adr/0020` §3.** Computed / Blocked / Not-yet-run never share a glyph, a color, or a JSON state
   value. A Blocked point mid-trend renders as an explicit gap, never interpolated; a Not-yet-run
   period is simply absent from a trend/matrix row. A syntactically valid range with no rows yet
   returns each cell as `not_yet_run` at the API layer, distinct from both a `400` error and a real
   `$0`.
2. **Shared-pool denominator honesty ("show-but-flag") — resolved by `adr/0004` §3, extended to the
   Fathom/Notion word-count pools by `adr/0009`, and to HubSpot's derived spend-share pool by
   `adr/0013`.** An unmeasurable org's cell is Blocked; every other org sharing that pool for that
   period is marked `pool_degraded=true`, with mandated caveat copy ("pool incomplete — remaining
   shares computed on a partial denominator, and may overstate the shown orgs"), surfaced on the
   gaps view (R9). Sponsor chose this over "block the whole pool" so a fully-blocked pool at launch
   doesn't bury real signal. `adr/0013`: HubSpot's denominator is an org's own upstream
   `llm+storage+shared-infra+pipeline` allocation completeness, so an org with **any** non-Computed
   upstream category is itself unmeasurable for HubSpot — confirmed by the sponsor as the expected
   majority case at launch, not a HubSpot-specific defect.
3. **Period is a calendar month; a scheduled tick is a sweep of N single-period runs — resolved by
   `adr/0003`, `adr/0021`, and reconciled by `adr/0022`/`adr/0023` (all accepted).** `adr/0003`:
   stored as month-start, upserting on `UNIQUE(org_id, cost_type, vendor_slice, period)`. `adr/0021`
   §2: each scheduled tick *also* re-runs a bounded trailing window of recently-closed months
   (recommended 2), so a Blocked-for-missing-total cell for a just-closed month self-heals to
   Computed on the next tick with no manual targeting. **`adr/0022` matters here even though it adds
   no user-facing behavior of its own:** it fixes a verified latent bug where the period a caller
   requested only ever reached `job_run.period`, never the actual computation — meaning `adr/0021`'s
   self-heal, as originally wired, would have written a `succeeded` job row for month M while
   leaving M's `cost_fact` cells untouched and still stating a now-false "missing total" reason. Two
   ADR passes were needed to close this (`0022` fixes the seam; a hard assertion now raises *before*
   any write if a produced record's period ever diverges from its run's period, so a future
   regression fails loudly instead of silently). **`adr/0023` then rules how the trailing window is
   actually organized:** a scheduled tick is one *sweep* composed of **N separate single-period
   runs** (one `job_run` row per targeted month, oldest→newest, ending with the current month), all
   executed under **one** continuously-held single-flight lock — not one `job_run` row spanning
   multiple months. This is what makes R12's "last run" well-defined (see R12 below) and is the
   source of a new, real Open Question about backfill-month failure visibility (**OQ-CROSS-5**,
   below).
4. **Read-API date-range contract — resolved by `adr/0020`.** Month-granular, period-aligned
   parameters (`from_period`/`to_period` as `YYYY-MM`); a supplied day snaps deterministically to
   its enclosing month; an invalid/inverted/out-of-range request returns an explicit `400`, never a
   silent empty `200`; default range on load is the last several complete months plus current
   month-to-date (recommended 6 — a tunable display default, not part of the binding contract).
5. **Vendor/SaaS composite-cell rendering — resolved by `adr/0010`, building on R6's per-vendor
   blocking and `adr/0004`/`0009`'s `pool_degraded`.** A single vendor/SaaS cell can carry a
   Computed-partial sum, a named Blocked vendor, **and** a `pool_degraded` flag on a *different*
   vendor slice, all at once. The UI shows every distinct condition compactly, never collapsing to a
   single worst-case indicator (e.g. `$340 · HubSpot blocked · Fathom degraded`); the API exposes
   `blocked_slices` and `degraded_slices` as separate arrays.
6. **The zero-bill/zero-usage exception stays a known, sponsor-accepted gap — confirmed by
   `adr/0012` and `adr/0015`.** When a proxy-allocated pool has a real, nonzero bill but every
   in-scope org's measured usage is genuinely zero, every org's cell renders Computed `$0.00` —
   indistinguishable from a real, reconciling zero bill. `adr/0012` records the sponsor knowingly
   chose this over "Block the pool," flagged for Phase-3 reconsideration. `adr/0015`: the underlying
   bill total and measured pool total stay unexposed via API/UI in v1 — a determined viewer cannot
   reconstruct the gap by hand from this app alone.

```
 cell(org, category[, vendor slice], period)
        |
        +--> no run has ever attempted this period ------> NOT_YET_RUN (absent from
        |                                                    trend/matrix; distinct glyph
        |                                                    if shown at all — adr/0007 §2)
        |
        +--> a run attempted this cell and sourced
        |    a real figure -------------------------------> COMPUTED ("$4,213.50")
        |     (may carry pool_degraded=true if a sibling
        |      org in the same pool is unmeasurable —
        |      adr/0004 §2, adr/0009, adr/0013)
        |     (may be the zero-bill/zero-usage exception —
        |      accepted gap, adr/0012 + adr/0015, never
        |      distinguishable from a real zero)
        |
        +--> a run attempted this cell and could not ----> BLOCKED ("Blocked — missing March
                                                              storage total")
        |
        +--> this cell's period-run was itself never ----> INVISIBLE ON R12 (adr/0023 §3 —
             reached, or failed wholly, mid-sweep,           only the newest/current-month
             and the cell's stored reason predates it        run surfaces there); the cell
             (e.g. a backfill month's own job_run             keeps its old, possibly now-
             failed before writing anything this tick)        false, Blocked reason. See
                                                                OQ-CROSS-5.
```

### Open Questions (cross-cutting)
- **OQ-CROSS-4** — What is the app's overall navigation structure across R7–R13? No ADR touches
  information architecture. *Recommendation:* a persistent header carrying R12's status plus
  top-level navigation to Totals (R7), Cost Gaps (R9), and Allocation Methods (R10), with Org Detail
  (R8) and Unattributed Spend (R11) reachable both standalone and via drill-down from R7.
- **OQ-CROSS-5 (new this revision)** — When a scheduled sweep's *non-current-month* run (a
  backfill-window month, per `adr/0023`) fails wholly — not a per-cell Blocked-with-reason, but the
  entire single-period run erroring out before writing anything (Sonic prod unreachable, app DB
  unreachable, an unhandled exception) — does the dashboard surface this to a viewer *at all*?
  Working through the ADR chain says: no, not by default. `adr/0023` §3 rules R12 shows only the
  newest `job_run` row, which is the current-month run once the sweep completes as designed; a
  backfilled month's own failure "lives in its own `job_run` row (visible in run history...)" — but
  no ADR or spec requirement establishes that a run-history view exists anywhere in the v1
  dashboard, and R9's gaps view only lists a cell's *currently stored* Blocked reason, which for
  that backfill month is whatever it already said before this tick ran — unchanged, and now
  potentially **stale-false** in exactly the way `adr/0021` was written to eliminate (e.g. a real
  bill was entered for month M-1, the backfill run meant to pick it up failed wholly, and M-1's
  cells keep saying "missing total" even though a total now exists). This is not a hypothetical: it
  is the direct, foreseeable consequence of combining "R12 shows only the newest run" (`adr/0023`
  §3, deliberately, to avoid a false alarm on the headline) with "no run-history view is specified
  anywhere" (true of `spec.md` and all 24 ADRs). *This is flagged as a genuine, unresolved usability
  risk, not invented, and not resolved by any ADR* — see the top of "Highest-priority remaining Open
  Questions" below for why it's ranked where it is.

---

## R1 — Automatic recomputation every 6 hours, unattended

### Flow
No dedicated screen. Figures on R7/R8 change between visits with no user action; R12's
status/timestamp element advances roughly every 6 hours. Per `adr/0021`/`adr/0023`, each tick is a
**sweep**: an ordered list of target periods — the trailing `RECOMPUTE_BACKFILL_MONTHS` closed
months (recommended 2) plus the current month, oldest→newest — each executed as its own
single-period run (its own `job_run` row, per `adr/0022`/`adr/0023`), all under one continuously-held
single-flight lock. A manual bill entered for last month therefore flips its Blocked cells to
Computed on the next tick automatically, without a manually targeted re-run.

### States
- **Happy path** — a viewer reopens the dashboard after 6+ hours; figures reflect the latest sweep
  (current month plus the trailing backfill window); R12's timestamp has advanced to the
  current-month run's completion time (`adr/0023` §3).
- **Error (current-month run fails)** — resolved by `adr/0016`: R12 renders an explicit "Last run
  failed at `<timestamp>`" state — never blank, never the prior successful run's timestamp presented
  as current — with copy pointing to R9. `adr/0018` §4 and `adr/0019` cover a process crash mid-run:
  a `running` row older than a bounded `MAX_RUN_AGE` (sized per-single-month again, per `adr/0023`
  §4, correcting `adr/0021`'s earlier "multi-month" sizing) is reconciled to `failed`
  ("presumed-crashed") by a reaper, with a compare-and-set write guard (`adr/0019`) so that row can
  never later flap back to `succeeded`.
- **Error (a backfill-month run fails, current-month run still succeeds) — new, unresolved this
  revision.** Per `adr/0023` §3, this does **not** change the R12 headline (by design, to avoid a
  false alarm on an old month while the current month is fine). But nothing else surfaces it either
  — see **OQ-CROSS-5**. A viewer has no dashboard-visible signal that a backfill attempt failed, and
  the affected month's Blocked cells keep whatever reason they already had, which may now be false.
- **Error (whole process dies mid-sweep, before the current-month run starts)** — resolved by
  `adr/0023` §3, "the one honest exception": the newest row is a backfill month's `running`/`failed`,
  and R12 correctly reports the sweep did not complete (renders per `adr/0016`, still a single,
  non-per-connector status).
- **Empty** — pre-first-run state on a fresh deployment: no `job_run` row exists yet. The failure
  vocabulary is settled; the specific pre-first-run "no run yet" copy is not addressed by any ADR.
  See OQ-R12-1.
- **Edge** — a viewer has R7/R8 open at the exact moment a background run updates the underlying
  data. No ADR addresses client-side live-update vs. stale-until-reload. See OQ-R1-1.

### Decisions (resolved by ADR)
- Whole-run failure rendering: `adr/0016`.
- Crash detection and status-flap prevention: `adr/0018` §4, `adr/0019`.
- Trailing-window auto-backfill of recently-closed months: `adr/0021` §2.
- Period-threading correctness (a run's targeted period actually reaches `cost_fact`, not just
  `job_run`): `adr/0022` — background correctness, not a user-facing state itself, but load-bearing
  for the R1/R6 self-heal claim to be true.
- Sweep = N single-period runs under one lock; R12 = newest row = current-month run: `adr/0023`.
- Hosting model that makes "every 6 hours, unattended" actually true rather than silently stopping
  under scale-to-zero: `adr/0006` (always-on host, `minReplicas=1`) — background confidence, not a
  user-facing state.

### Open Questions
- **OQ-R1-1** — Does an open view auto-refresh mid-session when a background run completes, or is
  staleness-until-reload acceptable? Not addressed by any ADR.
- **OQ-CROSS-5** — carried from Cross-cutting model above; a backfill-month whole-run failure inside
  a sweep has no described dashboard-visible signal.

---

## R2 — Every (org, category) is Computed or Blocked, never a fabricated `$0.00`

### Flow
Not a standalone screen — the rendering contract every cell in R7/R8/R9/R10/R11 must obey. See
Cross-cutting rendering model above for the full state model.

### States
- **Happy path (Computed)** — a plain, sourced dollar figure, possibly carrying a `pool_degraded`
  caveat (Cross-cutting §2).
- **Error/Blocked** — explicit reason text, visually and textually distinct from any real `$0.00`.
- **Empty (Not-yet-run)** — its own distinct state, Cross-cutting §1.
- **Edge** — a cell being recomputed mid-run: does it keep showing the prior value until the update
  lands, or show a transient "recomputing" marker? Not resolved by any ADR. See OQ-R2-1.
- **Edge (confirmed, not a gap)** — the zero-bill/zero-usage exception, Cross-cutting §6.
- **Edge (new, sharpened by `adr/0023`)** — a cell's stored Blocked reason can now be provably stale
  if the backfill run meant to refresh it failed wholly rather than resolving to a new, accurate
  Blocked/Computed state. This is the same underlying condition as OQ-CROSS-5, viewed at the
  single-cell level rather than the run level.

### Open Questions
- **OQ-R2-1** — Should a mid-recomputation read show a transient state, or silently keep the prior
  value until the update completes? Not specified by spec.md or any ADR.
- **OQ-CROSS-5** — carried.

---

## R3 — Idempotent re-run: updates in place, no duplicate records

### Flow
Constrains R1's schedule and R13's trigger: after a re-run, the same
`(org, cost_type, vendor_slice, period)` cell updates in place (key confirmed by `adr/0003`).
`adr/0022` closes a real latent risk here: prior to that fix, a run's *recorded* period
(`job_run.period`) and the period its records actually carried could diverge, which — had it gone
unnoticed — risked exactly the kind of duplicate/mismatched-key write R3 exists to prevent. The
fix adds a hard assertion (raise before write on any mismatch), so R3's guarantee is now enforced
structurally, not just by the upsert key.

### States
- **Happy path** — a viewer triggers a refresh (R13) or the scheduled job runs; R8's trend shows one
  point per period, never a duplicate.
- **Error** — covered by R4 (isolated cell failure) and R13 (trigger failure).
- **Empty** — N/A.
- **Edge — resolved.** An R13 trigger firing while the scheduled sweep (or another trigger) is
  already recomputing. `adr/0017` §2: `POST /api/refresh` returns immediately with exactly one of
  `accepted`, `skipped_concurrent`, or `rate_limited` — never a silent accept-and-discard, never a
  blocking wait. `adr/0023` §2 confirms the lock now spans the **whole sweep**, so an interleaving
  trigger during a multi-month backfill still cleanly returns `skipped_concurrent` rather than racing
  a specific month.

### Open Questions
None — the surviving UX-presentation question (exact copy/visual treatment for
`skipped_concurrent` vs. `rate_limited`) is tracked under R13, not here.

---

## R4 — A single org/category failure is isolated, doesn't block the run

### Flow
One org/category source failure produces exactly one Blocked cell; every sibling cell renders
normally in the same run.

### States
- **Happy path** — 12 of 13 in-scope orgs (R5) compute normally; the 13th shows Blocked for exactly
  the one affected category.
- **Error/Blocked** — the isolated cell, with a stated reason.
- **Empty** — N/A.
- **Edge** — two independent categories fail for the same org in the same run — both must render
  independently (R9's "none silently missing" test).

### Decisions (resolved by ADR)
- Shared-pool sibling handling on a per-org failure: `adr/0004`/`0009`/`0013` — `pool_degraded=true`,
  not silent redistribution. See Cross-cutting §2.
- `adr/0011` wires `storage_shared_infra`/`data_pipeline` into the orchestrator as real producers and
  makes the orchestrator the sole `cost_fact` writer — not user-facing per se, but it's what makes
  R4's "isolated, not systemic" promise actually backed by working code for all five categories.

### Open Questions
None distinct from the Cross-cutting model (OQ-R2-1, OQ-CROSS-5 apply at the cell level as noted
above).

---

## R5 — Org 65 (trypropelai) and org 780 (propelbz) fully excluded

### Flow
No selector, list, chart, matrix row, or API response may ever surface these two orgs, in any state
— full disappearance.

### States
- **Happy path** — every org selector across every view lists 13 orgs, never 15.
- **Error / Empty** — N/A.
- **Edge** — a viewer who knows these org IDs exist elsewhere in Sonic looks for them here and finds
  nothing, with zero on-dashboard explanation.

### Decisions (resolved by ADR)
- **`adr/0014`** — an LLM session whose `sessionId` *does* resolve to org 65 or 780 is **dropped
  entirely**: it does not contribute to that org's total (already required by R5) **and does not get
  folded into R11's unattributed bucket either**, because it isn't a genuine attribution failure.
  Total LLM spend shown across all in-scope orgs plus unattributed will legitimately be less than
  Sonic's actual total Langfuse spend, by whatever 65/780 generated — consistent with, not a new gap
  beyond, R5's existing exclusion.

### Open Questions
- **OQ-R5-1** — Should any visible note (e.g. a help/about area) confirm orgs 65/780 are
  intentionally excluded, so a new viewer doesn't mistake full silent omission for a bug? Not
  addressed by any ADR. *Recommendation:* a single static line of copy closes this cheaply.
- **OQ-R5-2** — Should a direct, scripted lookup by ID (R18) for an excluded org return the same
  response class as a request for an org ID that never existed at all? Not addressed by any ADR —
  `adr/0014` settles the *data* question, not the *API response shape* for a direct lookup by
  excluded org ID. *Recommendation:* treat both as the same response class.

---

## R6 — Manual-total dependency (storage/shared-infra/pipeline) + per-vendor blocking (vendor/SaaS)

### Flow
**Storage / shared-infra / data-pipeline:** if the month's required manual total is absent, every
org sharing that pool shows Blocked, stating the total is missing. Per `adr/0021`, this is no longer
permanent-until-manually-retargeted for a closed month: the scheduler's trailing backfill window
automatically re-evaluates recently-closed months every tick, so a late-arriving total flips
Blocked→Computed within one scheduled cycle. **This claim's reliability rests on `adr/0022` and
`adr/0023`**: `adr/0022` fixes the seam that previously let a run's recorded period and its actual
computed period diverge (without it, the backfill month's `job_run` row could say `succeeded` while
`cost_fact` for that month stayed untouched — a false-positive success masking a still-stale-false
Blocked reason); `adr/0023` clarifies each backfilled month is its own single-period run inside one
sweep, which is what makes the per-month upsert key (R3) and the period-threading assertion
(`adr/0022` §3) apply cleanly per month. `POST /api/refresh` (R13) also accepts an optional `period`
parameter (bounded to the trailing window; an older period returns an explicit `400`) so a viewer can
force an immediate reflect of a just-entered bill rather than waiting for the next tick (`adr/0021`
§3) — and, per `adr/0023` §1, a manually-targeted single-period refresh is itself a one-run sweep, so
the same period-threading guarantee applies to it too.

**Vendor/SaaS:** the org's cell shows a Computed sum of whichever of Fathom/Notion/HubSpot bills are
present, plus a separate Blocked record naming any missing vendor(s) — both facts coexist in one
slot, alongside any `pool_degraded` caveat on a *different* vendor slice, all rendered distinctly
(Cross-cutting §5).

**Zero-bill/zero-usage exception:** confirmed, not open — Cross-cutting §6.

```
 vendor/SaaS cell, one org, one period
        |
        +--> all 3 bills present, no sibling-org gaps ---> Computed total, no qualifier
        |
        +--> HubSpot bill missing, other 2 present -------> Computed (Fathom + Notion)
        |                                                     + "HubSpot — bill not yet
        |                                                       supplied" (Blocked, same slot)
        |
        +--> Fathom computes fine for this org, but a
        |    different org's Fathom word-count was
        |    unmeasurable this period ---------------------> Computed Fathom slice, flagged
        |                                                     pool_degraded=true (adr/0009)
        |
        +--> both at once (different vendors) -------------> "$340 · HubSpot blocked ·
                                                                Fathom degraded" (adr/0010)
```

### States
- **Happy path (storage/shared-infra/pipeline)** — total present; all sharing orgs compute normally,
  with a visible allocation basis (R10).
- **Happy path (vendor/SaaS, all 3 bills present)** — one Computed total, no qualifier (barring a
  sibling-pool degradation).
- **Error/Blocked (storage/shared-infra/pipeline)** — total absent; every org drawing on that pool
  shows Blocked. Confirmed, expected majority state at launch for the current month (bills arrive
  after month close, `adr/0003`) — self-heals for closed months within one tick (`adr/0021`,
  `adr/0022`, `adr/0023`).
- **Error/Blocked (vendor/SaaS, partial)** — as above.
- **HubSpot-specific — resolved by `adr/0013`.** HubSpot's spend-share pool denominator is an org's
  own upstream allocation completeness, so an org with *any* incomplete upstream category is itself
  unmeasurable for HubSpot. Sponsor confirmed this means HubSpot legitimately Blocks/degrades for
  most orgs at launch, driven by sparse `reporting_ingestion_runs` coverage and incomplete
  warehouse-schema mapping — expected/honest per R16, widening automatically as upstream gaps close.
- **Zero-bill/zero-usage exception** — Cross-cutting §6.
- **Empty** — a month with zero manual totals entered anywhere; most of the dashboard reads Blocked
  and must not look broken (R16).
- **Edge — resolved.** An in-scope org's own usage within a pool is unmeasurable: that org is
  Blocked, remaining orgs are `pool_degraded=true` (Cross-cutting §2).
- **Edge — new, unresolved.** A backfill month's recompute (meant to pick up a just-entered total)
  fails wholly rather than resolving cleanly — the exact scenario OQ-CROSS-5 describes, concretized
  for this requirement specifically: the org's cell keeps saying "Blocked — missing total" even
  though a total now exists, with no dashboard signal that a refresh attempt for that month failed.

### Open Questions
- **OQ-R6-1** — Does an allocation-basis change apply retroactively to already-Computed historical
  periods, or only forward? Not addressed by any ADR.
- **OQ-CROSS-5** — carried; concretized above.

---

## R7 — Totals by org and category over a selectable date range, with period-over-period change

### Flow
1. Viewer lands on the totals view (default range: last several complete months plus current
   month-to-date — `adr/0020` §5).
2. Selects a date range, expressed as whole calendar months (`adr/0020` §1); a supplied day snaps to
   its enclosing month (`adr/0020` §2).
3. View renders an org × category matrix (plus a total column), each cell Computed / Blocked /
   Not-yet-run (Cross-cutting §1), with the vendor/SaaS column able to show a Computed figure, a
   named Blocked vendor, and a `pool_degraded` flag simultaneously (`adr/0010`).
4. View also shows a period-over-period (month-over-month) delta.

```
                LLM      DataPipe   Vendor/SaaS              Storage        SharedInfra  Total    Δ vs prior
 Org A          $1,204   Blocked    $340 · HubSpot blocked    Blocked        $88·degraded $1,632   +delta_state
                                       · Fathom degraded
 Org B          $980     $410       $522                      $115           $60          $2,087   -1.1%
 ...
 [month-range picker: YYYY-MM to YYYY-MM]  [Unattributed LLM spend: $212 / 3.1% — plain value] (R11)
```

### States
- **Happy path** — range spans two full periods; every cell populated, delta shown.
- **Error — resolved.** An invalid range (end before start, unparseable, wholly outside retained
  history) returns an explicit `400`, never a silent empty `200` (`adr/0020` §3).
- **Empty (Not-yet-run periods)** — its own state, distinct from "everything is Blocked"
  (Cross-cutting §1).
- **Edge — resolved.** A period-over-period delta where one side is Blocked or Not-yet-run renders
  as its own explicit non-numeric `delta_state`, never computed against an implicit `0` (`adr/0007`
  §1, `adr/0020` §4).
- **Edge — partially resolved.** The vendor/SaaS composite qualifier rendering is settled by
  `adr/0010` for the vendor/SaaS column specifically. Whether a **single-slice** `pool_degraded` cell
  (storage, shared-infra, data-pipeline) gets the same inline compact-qualifier treatment in this
  matrix, or only surfaces its caveat on R9, is **not explicitly ruled** by any ADR. See OQ-R7-1.
- **Edge — new.** A cell whose backfill-window recompute failed wholly this tick may show a stale
  figure/reason with no visible indication a refresh was attempted and failed (OQ-CROSS-5).

### Open Questions
- **OQ-R7-1** — Does a `pool_degraded` single-slice cell carry an inline visual caveat in R7's
  matrix (and R8's trend), or does it read as clean with the caveat visible only on R9? A real risk
  if unresolved: a "looks fully trustworthy, may not be" figure in the primary totals view is exactly
  the failure shape this project exists to prevent. *Recommendation:* extend `adr/0010`'s
  compact-qualifier pattern to single-slice degraded cells by the same logic — an extrapolation, not
  something any ADR states outright.
- Carries OQ-CROSS-4, OQ-CROSS-5.

---

## R8 — Per-org detail view (cost summary + trend across all five categories)

### Flow
1. Viewer selects one of the 13 in-scope orgs (R5).
2. View shows the org's current-period summary and a trend across all five categories over time.

```
 LLM        ●───●───●───●───●
 Pipeline   ●───●   ⋯   ●───●   <- Blocked/gap: explicit marker, never interpolated,
 Vendor     ●───●───●───●───●      never plotted at zero (adr/0007 §2)
 Storage    ●───●───●───●───●
 SharedInfr ●───●───●───●───●
            Jan Feb Mar Apr May
```

### States
- **Happy path** — all five categories Computed across the visible window; a clean five-series
  trend.
- **Error** — an org has zero computed data for any period yet (never run) — distinct from a
  fully-Blocked org, which has records, just all Blocked.
- **Empty** — pre-first-run state, or an org with literally zero periods processed. Not-yet-run
  periods are simply absent from the trend rather than plotted (`adr/0007` §2).
- **Edge — resolved.** A category flips between Computed and Blocked across periods (e.g. March
  blocked, April computed once the total arrived). `adr/0007` §2 settles the visual treatment: an
  explicit, visually distinct gap — never interpolated through, never plotted at zero.
- **Edge (same open question as R7)** — single-slice `pool_degraded` trend-point treatment. See
  OQ-R7-1.
- **Edge — new (same as R7)** — a trend point for a month whose backfill recompute failed wholly may
  silently keep a stale value/reason. OQ-CROSS-5.

### Open Questions
None distinct from OQ-R7-1, OQ-CROSS-4, and OQ-CROSS-5, all carried.

---

## R9 — Cost-gaps view: every blocked (category/org/period), grouped by reason

### Flow
1. Viewer opens the dedicated gaps view.
2. Every currently Blocked `(org, category, period)` is listed, grouped by stated reason — and,
   per `adr/0004`/`0009`/`0013`, every `pool_degraded` caveat is also surfaced here.
3. Per R16, copy explicitly frames a large list as expected/honest, not an error.

```
 Cost Gaps — 34 blocked · 11 pool-degraded, as of <run timestamp>
 "A populated list here reflects real data-availability gaps, not a system error." (R16 copy)

 v Missing monthly total: storage             (11 orgs)   [expand]
 v Missing monthly total: shared-infra          (9 orgs)  [expand]
 v Missing vendor bill: HubSpot                 (4 orgs)  [expand]
 v HubSpot blocked: incomplete upstream          (7 orgs) [expand]   <- adr/0013
 v Pool incomplete (degraded, not blocked)      (11 orgs) [expand]   <- adr/0004/0009
 v Source error: Langfuse unreachable            (1 org)  [expand]
```

### States
- **Happy path** — some blocked/degraded entries exist, grouped clearly, each traceable to a
  specific org/category/period and reason.
- **Error** — N/A; this view is the app's gap-reporting surface itself.
- **Empty** — zero blocked entries — must read as a positive state, not blank/broken.
- **Edge** — a heavily populated list at launch (R16's anticipated case, and — per `adr/0013` —
  specifically expected for HubSpot) needs to stay scannable: group headers should show a count and
  collapse individual rows by default.
- **Edge** — two independent categories failing for the same org must appear as separate entries
  (R4), never collapsed into one vague banner.
- **Edge (confirmed structural limit)** — the zero-bill/zero-usage exception (Cross-cutting §6) is,
  by construction, never listed here: the affected cell is genuinely Computed, not Blocked.
  `adr/0015` confirms this stays true in v1. R9's own test text ("none silently missing") is true as
  written and still doesn't cover this specific, sponsor-accepted honesty gap.
- **Edge (new, distinct from the zero-bill exception above) — a genuine structural limit surfaced by
  `adr/0023`.** A cell's Blocked reason can go stale-false when the backfill run meant to refresh it
  failed wholly (OQ-CROSS-5). Unlike the zero-bill exception, this is **not** a deliberate,
  sponsor-reviewed acceptance — it is an unreviewed gap this document is surfacing for the first
  time this revision.

### Decisions (resolved by ADR)
- `pool_degraded` caveats belong on this view: **yes** — `adr/0004` §2 names the gaps view as the
  surfacing mechanism, extended by `adr/0009` and `adr/0013`.

### Open Questions
- **OQ-R9-1** — Is "reason" a small, fixed taxonomy or closer to free text? Not settled by any ADR
  as an explicit grouping-mechanism decision. Every concrete reason string quoted across the ADRs is
  a fixed template, suggesting a structured/enumerable set in practice, but no ADR states this as a
  grouping rule for R9 specifically.
- **OQ-R16-1** — R4 names "an unreachable source... or API error" as one Blocked cause alongside
  genuinely missing manual totals. R16 requires gaps-view copy to frame a large list as "expected...
  not an error." No ADR reconciles the two. *Recommendation:* the gaps view should distinguish "we
  don't have this input yet" from "we tried and something broke."
- **OQ-CROSS-5** — carried, and arguably this view's most consequential open gap: R9 is the view
  chartered to make blocked states honest and complete, and it structurally cannot currently
  distinguish "this reason is still accurate" from "this reason predates a failed refresh attempt."

---

## R10 — Read-only allocation-method view, per category

### Flow
A static view listing each of the five categories with its current allocation method in plain
language.

### States
- **Happy path** — all five categories show a stated method.
- **Error** — N/A; static, not computed per run.
- **Empty** — a category's method undefined or mid-change; low-likelihood, still a real gap if it
  ever occurs.
- **Edge** — copy must clearly distinguish "LLM inference: direct, no allocation" from the four
  pooled/manual-total categories; HubSpot's method specifically should state it is spend-share of
  *already-allocated* upstream cost, not a content-usage proxy like Fathom/Notion, given `adr/0013`
  makes that distinction product-visible.

### Decisions (resolved by ADR)
- `adr/0015` confirms this view (`/api/allocation-rules`) does **not** gain a new field exposing the
  zero-bill/zero-usage exception's raw bill/pool-total numbers. See Cross-cutting §6.

### Open Questions
- **OQ-R10-1** — Can an allocation method change mid-flight such that this view needs a "method
  changed as of [date]" note? Not resolved by any ADR.

---

## R11 — Unattributed/unresolved LLM spend, no severity coloring

### Flow
A raw dollar amount and/or percentage of LLM spend that couldn't be attributed to a specific org,
shown as a plain value only — no color-coded threshold. Per `adr/0014`, this figure represents
genuine attribution failure only: a session resolving to org 65/780 is dropped entirely, never
folded in here.

### States
- **Happy path** — plain number/percentage, no color threshold. A real, correct `$0 / 0%` (100%
  attribution) is a legitimate Happy-path outcome, must still be visually distinguishable from the
  Error/Blocked state below.
- **Error — resolved by `adr/0007` §3 and `adr/0008`.** When Langfuse is unreachable for a period,
  `unattributed_llm` for that period is a persisted `state='blocked'` row with a reason — never a
  computed `$0` standing in for the outage. `adr/0008`: this required a real schema change
  (migration `0009` adds `state`, forward-only per `adr/0008`'s migration-discipline ruling) and a
  paired write-path change.
- **Empty** — a period predating any run — Not-yet-run, distinct from both the Happy and Error states
  above.
- **Edge — resolved by `adr/0007` §3.** Total LLM spend for the period is `$0`: the unattributed
  percentage is undefined (division by zero) and renders as an explicit `pct_of_llm: null` / "n/a" —
  never a fabricated `"0%"`. The dollar amount (`$0.00`) is unaffected.

### Decisions (resolved by ADR)
- Blockability of the unattributed metric: `adr/0007` §3, `adr/0008`.
- Division-by-zero percentage handling: `adr/0007` §3.
- Excluded-org sessions never inflate this figure: `adr/0014`.
- API/UI parity: `adr/0007` §4.

### Open Questions
- **OQ-R11-3 (low-stakes)** — R11's "raw dollar amount and/or percentage" phrasing: always both
  together, or a toggle? A display-layout question, not a fabricated-value risk.

---

## R12 — Overall job status and last-completion time (no per-connector breakdown)

### Flow
A persistent dashboard element shows the overall job's status and last-completion timestamp. No
per-source/connector breakdown anywhere. Per `adr/0023` §3, a scheduled tick is a **sweep** of N
single-period `job_run` rows; R12 selects and renders only the **single newest row** (`ORDER BY
started_at DESC LIMIT 1`) — which, because the sweep runs oldest→newest ending on the current month,
is the current-month run once the sweep completes normally. This is a genuine, previously-undecided
"which row is *the* status" question the prior revision could not have resolved (it predates
`adr/0022`/`adr/0023`). "Persistent" (global chrome vs. a single view) is still governed by
OQ-CROSS-4.

### States
- **Happy path** — "Last run completed `<timestamp>`," idle — the current-month run's own success,
  once the sweep has finished as intended.
- **Error — resolved by `adr/0016`.** "Last run failed at `<timestamp>`," copy pointing to R9,
  deliberately simple. `adr/0018` §4 / `adr/0019` extend this to a crash mid-run: reconciled to this
  same `failed` rendering by the reaper, "presumed-crashed" reason, guaranteed not to flap back to
  `succeeded` later (`adr/0019`'s compare-and-set).
- **Error — resolved, "the one honest exception" (`adr/0023` §3).** If the process dies mid-sweep
  *before* the current-month run starts, the newest row is a backfill month's `running`/`failed`, and
  R12 correctly (and intentionally) reports the sweep did not complete — this is the one case where a
  non-current-month row *does* legitimately drive the headline.
- **Error — deliberately NOT surfaced here, by design (`adr/0023` §3): a backfill-month run failing
  while the current-month run still succeeds afterward.** R12 shows "Last run completed," full stop
  — no trace of the earlier backfill failure in this element. This is a stated design choice (avoid a
  false alarm on the headline for an old month while the current month is fine), but it leaves a real
  gap in *where else* that failure is visible. See OQ-CROSS-5 — no ADR specifies a surface for it.
- **Empty** — no run has ever completed on a fresh deployment. Not resolved by any ADR — the
  `failed`/`running`/`succeeded` vocabulary is settled, but "no `job_run` row exists at all" isn't a
  status value any ADR gives copy for. See OQ-R12-1.
- **Edge — resolved.** A run in progress right now reads distinctly as `running`, never conflated
  with idle-success or failed.

### Open Questions
- **OQ-R12-1** — Exact copy/visual treatment for the pre-first-run "no run has ever completed" state.
  Not specified by any ADR.
- **OQ-CROSS-5** — carried, and this is its primary origin point: R12's deliberate newest-row-only
  design is exactly what makes a backfill-month failure invisible at the one place a viewer is most
  likely to look first.
- Carries OQ-CROSS-4.

---

## R13 — Any user triggers an immediate run (amended: no role restriction in v1)

### Flow
```
 any viewer on the dashboard
        |
        v
 click "Run now" [optional: period, bounded to current month + trailing backfill window, adr/0021 §3]
        |
        v
 POST /api/refresh returns 202 immediately with exactly one of:
   accepted (new run dispatched, run_id/period)   |   skipped_concurrent   |   rate_limited
        |                                                  (adr/0017 §2, adr/0005 control 3)
        v
 [if accepted] a single-period run (a one-run sweep, adr/0023 §1) executes out-of-band on the
        always-on worker's in-process executor (never inline on the request thread — adr/0017/0018),
        with the requested period reliably reaching both job_run and the actual computation
        (adr/0022's period-threading fix + assertion)
        |
        v
 [R12 status -> "running"] ... run completes (or is reaped as "presumed-crashed" past MAX_RUN_AGE,
        now single-month-sized per adr/0023 §4)
        |
        v
 [R12 status -> "Last run completed <timestamp>" or "Last run failed at <timestamp>" — but only
  if the triggered period IS the newest job_run row; see note below], each (org, category, period)
  updated in place (R3, no duplicates), failures isolated per R4
```

`spec.md`'s amendment removed R13's original admin-only gating — available to anyone who can reach
the app, same as every other view, because R14/R15 were dropped from v1 entirely.

**Note sharpened this revision:** because R12 always shows the newest `job_run` row (`adr/0023` §3),
a manually-triggered refresh of a **prior** period does not itself move the R12 headline unless it
happens to be the newest row at read time (i.e., it hasn't yet been superseded by the next scheduled
sweep's current-month run). A viewer who deliberately re-runs, say, last month's storage figure via
the optional `period` parameter, and then checks R12, may see the current month's unrelated status
rather than confirmation of the recompute they just triggered. Whether the UI needs a
trigger-specific confirmation distinct from the shared R12 status is folded into OQ-R13-1 below,
sharpened rather than newly introduced.

### States
- **Happy path** — trigger accepted, run completes out-of-band, timestamp/figures update, no
  duplicates.
- **Error — resolved at the API-contract level by `adr/0017` §2.** A trigger while a run is already
  in flight returns `skipped_concurrent`, distinct from `rate_limited`, distinct from `accepted`. Not
  resolved: the exact UI copy/visual differentiation a clicking viewer sees for these two
  non-accepted outcomes. See OQ-R13-1.
- **Empty** — N/A.
- **Edge — resolved.** A viewer triggers a run then navigates away. `adr/0017` §3: the client is
  expected to observe progress and completion via `GET /api/job-status` (R12) and the `adr/0016` job
  states, not via a response held open on the original request. There is no per-triggering-viewer
  identity in an unauthenticated app, so polling shared R12 status is the only mechanism.
- **Edge — sharpened this revision.** A trigger targeting a prior period, per the note above, may
  complete successfully without ever becoming visible as "the last run" on R12 if a scheduled sweep's
  current-month run lands afterward. See OQ-R13-1/OQ-CROSS-5.

### Decisions (resolved by ADR)
- Out-of-band execution, never inline in the HTTP request: `adr/0017`.
- Single-process/in-process-executor dispatch, no DB queue, no new schema: `adr/0018`.
- Rate limit + single-flight concurrency guard as mandatory deployment preconditions: `adr/0005`
  control 3.
- Zombie/crashed-run reconciliation so "running" never renders forever: `adr/0018` §4, `adr/0019`.
- Completion signal mechanism (poll R12, no bespoke per-viewer toast): `adr/0017` §3.
- Optional `period` parameter, bounded to the scheduler's trailing backfill window, an older period
  returns `400`: `adr/0021` §3.
- A manually-targeted refresh is itself a one-run sweep (single `job_run`, single period, same
  lock/dispatch machinery as a scheduled sweep's per-month run): `adr/0023` §1.
- Reliable period-threading so the requested period actually reaches the computation, not just
  `job_run.period`: `adr/0022`.

### Open Questions
- **OQ-R13-1 (sharpened)** — What does the clicking viewer actually see (copy, visual state) for
  `skipped_concurrent` vs. `rate_limited`? Now additionally: does a successful prior-period trigger
  get any confirmation distinct from R12's shared, newest-row-only status, given R12 may not reflect
  it at all once a later sweep runs? Neither is addressed by any ADR.
- **OQ-R13-2** — Given `adr/0021` §3 adds an optional `period` parameter to the refresh endpoint,
  does the dashboard's "Run now" control expose a period selector to a human viewer, or is
  period-targeting effectively API/script-only in v1? Not addressed by any ADR.

---

## R16 — Cost-gaps view copy: a heavily populated blocked list is expected, not an error

### Flow
N/A as a standalone flow — a content constraint on R9's view.

### States
Covered under R9. `adr/0013` gives this framing a concrete, sponsor-confirmed example: HubSpot
legitimately Blocking/degrading for *most* orgs at launch is exactly the kind of state R16's copy
must cover honestly. **This revision adds a caution:** R16's "expected, honest" framing was
sponsor-approved for data-availability gaps specifically (missing totals, unmapped warehouses, sparse
pipeline signal). It was not written with OQ-CROSS-5's stale-reason-after-a-failed-backfill scenario
in view, and that scenario is not a data-availability fact in the same sense — applying R16's blanket
reassurance copy to it uncritically would itself risk being misleading. See OQ-R16-1 (carried) and
OQ-CROSS-5.

### Open Questions
- **OQ-R16-1** — carried from R9 — still not reconciled by any ADR.
- **OQ-CROSS-5** — carried.

---

## R17 — No reconciliation/attribution-correction view exists, in any form

### Flow
None, by design. No ADR touches this requirement.

### States
N/A. Recorded here explicitly so this requirement isn't accidentally reintroduced later under a
different name without recognizing it falls under R17 and `spec.md`'s Non-Goals/Out-of-Scope.

### Open Questions
None.

---

## R18 — JSON API parity with every dashboard view

### Flow (behavioral, not a route/schema spec)
For totals (R7), org detail (R8), cost-gaps (R9), allocation methods (R10), unattributed spend
(R11) — an equivalent machine-readable response exists, carrying the same
Computed/Blocked/Not-yet-run state model as the UI.

### States
- **Happy path** — a caller requests data equivalent to a given view; the response matches the UI for
  the same parameters.
- **Error** — a malformed request; `adr/0020` §3 makes this concrete for date ranges (`400`, never a
  silent empty `200`).
- **Empty** — a valid request with no data yet: `not_yet_run` per cell (`adr/0020` §3), distinct from
  a malformed-request error.
- **Edge — resolved (partially).** A direct request for an excluded org (65/780): data-level handling
  is settled by `adr/0014` (dropped entirely); the response-*shape* question is still open — OQ-R5-2,
  carried.
- **Edge — resolved.** The vendor/SaaS composite response exposes `blocked_slices` and
  `degraded_slices` as separate machine-readable arrays (`adr/0010` §2).
- **Edge (confirmed, not resolved differently)** — a script cannot distinguish the zero-bill/
  zero-usage exception from a real, reconciling zero, any more than a human viewer can
  (`adr/0012`/`adr/0015`).
- **Edge — new.** A script polling `GET /api/job-status` inherits the same newest-row-only limitation
  as R12's UI element (`adr/0023` §3) — it cannot distinguish "everything in the last sweep succeeded"
  from "the current month succeeded but a backfill month failed" without a separate, unspecified
  run-history endpoint. Same root cause as OQ-CROSS-5, now stated at the API-parity level.

### Decisions (resolved by ADR)
- JSON parity extends to R12 and R13: both are natively API-first surfaces (`GET /api/job-status`,
  `POST /api/refresh`); `adr/0016` §3 and `adr/0017`/`adr/0018` specify these as API contracts with no
  separate UI-only behavior.
- Composite vendor/SaaS machine-readability: `adr/0010` §2.
- Date-range validation/error contract: `adr/0020` §3.

### Open Questions
- **OQ-R5-2** — carried, unresolved (excluded-org direct-lookup response shape).
- **OQ-R18-2 (narrowed)** — For R13, the friction posture is settled (same rate limit/single-flight
  guard regardless of caller). For the **read** endpoints (R7/R8/R9/R10/R11), whether the API surface
  is deliberately as easy to script against as the UI, or intentionally harder, is not addressed by
  any ADR.
- **OQ-CROSS-5** — carried, at the API-parity level as noted above.

---

## Deferred / explicitly not designed here: R14, R15, SC4

Per `spec.md`'s "Deferred to next sprint" section, R14/R15/SC4 are not in v1's Requirements. No flow,
screen, or state is designed for them here.

`adr/0002` (deferred, not accepted) records the actual blocker — `sonic.user_roles.role` is
`varchar(10)` and the mandated role names don't fit — and two candidate resolutions (prod DDL vs.
app-owned grant table), explicitly left undecided. `adr/0005` (accepted) records the compensating
controls shipped in the interim: network-only binding, read-only bounded prod credential,
rate-limited/single-flighted refresh, deferred auth tables kept out of the applied v1 schema.
`adr/0024` (accepted) additionally confirms the read-only mechanism itself is currently verified
against a **dev** database host, not the literal named production instance, during this
active-development phase — a further reason the compensating controls in `adr/0005` should be
treated as "designed and partially verified," not "fully proven in production," until `V4` per
`adr/0024` §2. **None of these controls are visible in the UI.** A first-time viewer has no way to
tell, from the dashboard itself, whether "no login screen" means "intentionally open, with real
backend mitigations in place" or "the login is broken." Neither `spec.md` nor any ADR requires an
on-screen indicator of this, and none is proposed as a requirement here — but it remains within this
document's job to flag as a usability/trust risk, independent of the sponsor's accepted decision to
ship this way.

---

## Highest-priority remaining Open Questions

1. **OQ-CROSS-5 (new this revision, ranked #1)** — A backfill-month whole-run failure inside a
   scheduled sweep has no described dashboard-visible signal: R12 deliberately shows only the newest
   (current-month) row (`adr/0023` §3, by design, to avoid a false headline alarm), and R9 only lists
   a cell's *currently stored* reason, which does not change when a refresh attempt for that cell's
   period fails wholly rather than resolving. The concrete failure mode — a real bill entered for a
   closed month, the backfill run meant to pick it up fails, the cell keeps saying "missing total"
   indefinitely with no visible sign a refresh was even attempted — is a structural recurrence of the
   exact silent-gap pathology this entire project exists to eliminate (per the Problem statement and
   G2), just relocated to a new seam that only exists because `adr/0023` introduced the
   multi-run-sweep model. Ranked above OQ-CROSS-4 because it's not merely undesigned, it's a
   demonstrated regression risk against the project's own stated purpose.
2. **OQ-CROSS-4** — No overall navigation/information architecture is specified anywhere, by
   `spec.md` or any of the 24 ADRs.
3. **OQ-R7-1** — Whether a single-slice `pool_degraded` cell gets the same inline compact-qualifier
   treatment `adr/0010` mandates for the vendor/SaaS composite cell, or reads as clean in R7/R8 with
   the caveat visible only on R9.
4. **R9/zero-bill interaction (Cross-cutting §6)** — not an open question (twice-confirmed,
   `adr/0012` + `adr/0015`), but the single most consequential *accepted, deliberate* residual gap,
   distinct from OQ-CROSS-5's *unreviewed* one: R9 structurally cannot and will not surface this
   specific, sponsor-accepted honesty exception.
5. **OQ-R16-1** — R4's "API error" as a Blocked cause vs. R16's "not an error" framing for the gaps
   view. Unaddressed by any ADR.
6. **OQ-R13-1** — UI differentiation between `skipped_concurrent` and `rate_limited`, now also
   whether a manually-triggered prior-period refresh gets any confirmation distinct from R12's
   shared, newest-row-only status.
7. **OQ-R12-1 / OQ-R2-1** — pre-first-run "no run yet" copy for the R12 widget, and whether a cell
   mid-recomputation shows a transient state.

---

## Self-assessed weaknesses of this revision (calibration)

1. **OQ-CROSS-5 is a real weakness this document is only surfacing now, three ADRs (`0021`→`0022`→
   `0023`) into the same seam being repeatedly corrected.** That pattern — a decision looking settled,
   then a later pass finding the code/mechanism didn't actually implement it, then a third pass
   finding the *fix* itself created a new undecided edge — is not hypothetical caution on my part; it
   is what actually happened on this exact seam, twice in a row, before I ever read it. The honest
   conclusion is that I should treat "resolved by ADR" claims on this specific seam (period-targeting,
   sweep composition, job-status selection) with less confidence than claims resolved by a single,
   unrevisited ADR elsewhere in this document, until a fourth pass (or real code verification)
   confirms `adr/0023` is where it actually stops.
2. **OQ-CROSS-4 remains completely unresolved even after reading all 24 ADRs.** No ADR touches
   information architecture at all — this document's method (check ADRs, cite what's resolved)
   structurally cannot make progress on a question no adjacent artifact has ever addressed.
3. **OQ-R7-1 is this document's own interpretive judgment call, not a clean ADR read.** I read
   `adr/0004`'s Decision text (naming R9 as the surfacing mechanism) and its Consequences text ("must
   be explicitly labeled... consumers must carry the flag") as being in tension rather than collapsing
   the latter into "therefore R7/R8 already show it too." A different, equally defensible reading
   would call this Decided rather than Open.
4. **This document is derived from ADR/spec text, not from re-reading the live code myself.** Several
   ADRs (`0008`, `0011`, `0013`, `0017`, `0019`, `0021`, `0022`) exist specifically because an earlier
   ADR, plan, or design document's claim didn't match what was actually shipped when someone checked
   the code directly — a demonstrated, repeated pattern in this project. `adr/0022` is itself an
   instance of this happening to `adr/0021`'s own "verified against the code" claim. This document
   inherits the same exposure and should be treated as one step removed from ground truth throughout,
   not just as a one-off disclaimer.
5. **Documentation-hygiene risk, unrelated to this revision's own changes, worth repeating.**
   `adr/0012`'s filename (`...-is-blocked.md`) reads as if the stricter "Block the pool" alternative
   were what got accepted, while its own body states plainly the sponsor kept the Computed-`$0.00`
   behavior and declined Blocked. Still uncorrected as of this revision.
