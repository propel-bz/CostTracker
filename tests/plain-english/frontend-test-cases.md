# Sonic Cost Monitoring — Frontend/UI Test Cases (Plain English)

This document covers the browser-facing surface of the Sonic Cost Monitoring
FinOps dashboard: the persistent page shell (header, navigation, job-status
pill, "Run now" control, light/dark theme toggle) and the nine pages it
serves — the Dashboard home (`/`), Totals (`/totals`), Org Detail selector
and per-org page (`/orgs`, `/orgs/{org_id}`), Cost Gaps (`/gaps`), Allocation
Methods (`/allocation-rules`), Unattributed Spend (`/unattributed`), LLM
Model Breakdown (`/llm-models`), and Internal Orgs — Informational
(`/internal-orgs`). The app is server-rendered HTML from a FastAPI backend
(no separate JS framework, no template directory — pages are built by Python
functions that return HTML strings), so "the frontend" here means: does the
right page load, does it show the right structure/labels/states for the data
it was given, does navigation and drill-down land in the right place, and do
controls (date-range pickers, preset links, disclosures, theme toggle, "Run
now") behave as expected in a browser.

**Out of scope for this document** (covered by other test suites):
- Whether a displayed dollar figure, percentage, or delta is *arithmetically
  correct* — i.e. backend compute/allocation logic (LLM cost split, pooled
  vendor shares, PoP deltas, reconciliation math). This document assumes the
  numbers handed to the rendering layer are already correct and tests only
  how they are *presented*.
- The data pipeline, scheduler, recompute sweep, or any job that actually
  produces `cost_fact`/`job_run` rows — this document only tests how the
  **job-status widget** reflects whatever status it is given, not whether a
  run genuinely succeeded.
- Persistence/database correctness, migrations, and API-level (non-HTML)
  contract details beyond what's needed to describe an HTML page's behavior.

---

## Smoke Tests

**FE-S-001 — Dashboard home page loads without error** (Priority: P0)
- Preconditions: Dashboard app is running and reachable in a browser.
- Steps: 1. Navigate to `/`. 2. Observe the page.
- Expected Result: Page returns HTTP 200 and renders directly on the
  dashboard shell — no login screen, no redirect. The header shows the
  "Sonic Cost Dashboard" title, the top navigation bar, the job-status pill,
  a "Run now" button, and a theme-toggle button. The body shows a short
  welcome card. No stack trace or raw error text appears anywhere on the
  page.

**FE-S-002 — Totals page loads with the default date range** (Priority: P0)
- Preconditions: Dashboard app is running; at least one in-scope org has
  some cost data.
- Steps: 1. Navigate to `/totals` with no query parameters. 2. Observe the
  page.
- Expected Result: Page returns HTTP 200. The persistent shell chrome is
  present, "Totals" is the highlighted nav item, a From/To date-range picker
  and preset links (Today, Yesterday, Last 7 days, Last 30 days, This month
  so far) are visible, the five-item state legend is visible, and a matrix
  table with an "Org" column plus one column per cost category (LLM, Storage,
  Shared Infra, Data Pipeline, Vendor / SaaS) is rendered with at least one
  row per in-scope org.

**FE-S-003 — Org Detail selector page loads** (Priority: P0)
- Preconditions: Dashboard app is running; at least one in-scope org exists.
- Steps: 1. Navigate to `/orgs`. 2. Observe the page.
- Expected Result: Page returns HTTP 200, "Org Detail" is the highlighted
  nav item, and a list of clickable org links is shown, each labeled with
  either "Name (org ID)" or the bare "Org {id}" fallback.

**FE-S-004 — Org Detail page for a known org loads** (Priority: P0)
- Preconditions: At least one org_id known to have cost data (e.g. the org
  used to produce `org-56.png`) is available.
- Steps: 1. Navigate to `/orgs/{known_org_id}`. 2. Observe the page.
- Expected Result: Page returns HTTP 200. The heading shows the org's
  display label. A six-tile KPI strip, a stacked daily spend chart, a
  Vendor/SaaS-this-month card, a ranked category breakdown, a current-period
  summary grid, and per-category trend rows are all present with no visible
  rendering error.

**FE-S-005 — Cost Gaps page loads** (Priority: P0)
- Preconditions: Dashboard app is running.
- Steps: 1. Navigate to `/gaps`. 2. Observe the page.
- Expected Result: Page returns HTTP 200, "Cost Gaps" is the highlighted nav
  item, the honesty note paragraph is visible, and either a positive
  zero-entries message or a "Blocked cells (N)" section with at least one
  category is shown — never a blank body.

**FE-S-006 — Allocation Methods page loads** (Priority: P1)
- Preconditions: Dashboard app is running.
- Steps: 1. Navigate to `/allocation-rules`. 2. Observe the page.
- Expected Result: Page returns HTTP 200, "Allocation Methods" is the
  highlighted nav item, and a read-only note plus five category sections
  (LLM, Storage, Shared Infra, Data Pipeline, Vendor / SaaS) are shown.

**FE-S-007 — Unattributed Spend page loads** (Priority: P1)
- Preconditions: Dashboard app is running.
- Steps: 1. Navigate to `/unattributed`. 2. Observe the page.
- Expected Result: Page returns HTTP 200, "Unattributed Spend" is the
  highlighted nav item, and a plain table (Period / Vendor / State / detail
  columns) is shown with at least one row.

**FE-S-008 — LLM Model Breakdown page loads** (Priority: P1)
- Preconditions: Dashboard app is running.
- Steps: 1. Navigate to `/llm-models`. 2. Observe the page.
- Expected Result: Page returns HTTP 200, "LLM Model Breakdown" is the
  highlighted nav item, a dashboard-wide scope note is visible (no org
  selector anywhere on the page), and two vendor sections (OpenAI,
  Anthropic) are rendered, each with a ranked bar chart and a model/amount
  table.

---

## Unit Tests

**FE-U-001 — Totals matrix renders an explicit empty state for zero orgs** (Priority: P1)
- Preconditions: The Totals page's rendering function is given a payload
  with an empty org list (no in-scope org has any data in the selected
  range).
- Steps: 1. Render the Totals page body with zero orgs. 2. Inspect the
  output.
- Expected Result: The output contains an explicit "No in-scope org has any
  data yet for this range" message. No `<table>` markup is produced, and no
  crash/exception occurs.

**FE-U-002 — Org display label shows both name and ID when a name is known** (Priority: P2)
- Preconditions: An org has a synced human-readable name (e.g. "Eden
  Health") for org_id 52.
- Steps: 1. Render the org display label for org_id 52 with name "Eden
  Health". 2. Inspect the output.
- Expected Result: The label reads "Eden Health (org 52)" — both the name
  and the numeric ID are present, never the name alone.

**FE-U-003 — Org display label falls back to the bare ID when no name is known** (Priority: P2)
- Preconditions: An org_id has never been synced a name (name is `None`).
- Steps: 1. Render the org display label for that org_id with no name. 2.
  Inspect the output.
- Expected Result: The label reads exactly "Org {id}" — no fabricated or
  placeholder name is ever substituted.

**FE-U-004 — Currency and delta figures format consistently** (Priority: P2)
- Preconditions: A set of sample amounts, including a value over 1,000, a
  value with a negative change, and a value of exactly zero.
- Steps: 1. Render each amount and each delta through the shared
  currency-formatting helper. 2. Inspect the output.
- Expected Result: Every dollar amount renders with a leading "$", a
  thousands separator where applicable, and exactly two decimal places
  (e.g. "$1,234.56"). A negative delta renders with an explicit leading
  minus sign on the absolute value (e.g. "Δ -$12.34"), and a positive delta
  renders with an explicit leading "+" (e.g. "Δ +$12.34") — the sign is
  never omitted or implied by color alone.

**FE-U-005 — Gaps page renders a positive message when nothing is blocked** (Priority: P1)
- Preconditions: The Gaps page's rendering function is given a payload
  where `blocked_count` and `pool_degraded_count` are both zero and there is
  no Azure detail.
- Steps: 1. Render the Gaps page body with this zero-entries payload. 2.
  Inspect the output.
- Expected Result: The output contains the literal statement that nothing is
  currently blocked or degraded and that every in-scope cell is either
  Computed or not yet run. The page does not render a blank body and does
  not render an empty "Blocked cells (0)" section with no explanation.

**FE-U-006 — HubSpot's upstream-coupling reason is classified distinctly from a missing bill** (Priority: P2)
- Preconditions: Two Blocked HubSpot cells exist — one blocked because its
  upstream categories (LLM/storage/shared-infra/data-pipeline) have not
  computed yet, one blocked because no manual bill total has been entered
  for HubSpot yet.
- Steps: 1. Render both cells' reason classification. 2. Compare the two
  resulting category labels.
- Expected Result: The upstream-dependency case renders under an "Awaiting
  upstream categories (HubSpot, ADR-0013)"-style label, and the
  missing-bill case renders under the separate "Awaiting monthly bill entry
  (expected)"-style label. The two never collapse into the same category or
  the same pill color.

**FE-U-007 — Navigation marks exactly one active tab** (Priority: P1)
- Preconditions: The shared navigation component and its list of seven
  entries (Totals, Org Detail, Cost Gaps, Allocation Methods, Unattributed
  Spend, LLM Model Breakdown, Internal Orgs (Informational)).
- Steps: 1. Render the navigation bar with `active_id="gaps"`. 2. Inspect
  every rendered link.
- Expected Result: Exactly one link ("Cost Gaps") carries the
  `aria-current="page"` marker. All six other links render as plain,
  unmarked links to their own paths. Re-rendering with a different
  `active_id` moves the marker to that one entry only.

**FE-U-008 — The state legend shows all five states with distinct glyphs, not color alone** (Priority: P2)
- Preconditions: The shared state-legend component.
- Steps: 1. Render the state legend. 2. Inspect the output.
- Expected Result: Exactly five legend items are present — Computed,
  Pool degraded (may overstate), Blocked/awaiting data (expected), Blocked —
  source/API error, and Not yet run — each pairing a distinct glyph
  character with its own text label. No item relies on color/CSS class
  alone to be distinguishable from the others in the underlying markup.

**FE-U-009 — Both LLM vendor slices blocked for the identical reason renders as one shared-outage message** (Priority: P2)
- Preconditions: An LLM composite cell where both the OpenAI and Anthropic
  slices are Blocked, each with the textually identical Langfuse-outage
  reason string.
- Steps: 1. Render this cell's blocked copy. 2. Inspect the output.
- Expected Result: A single "shared proxy-source outage" message is shown,
  naming that it blocks both vendor slices at once — not two separate,
  differently-worded per-vendor messages.

**FE-U-010 — LLM vendor slices blocked for different reasons render per-vendor detail, never a bare count** (Priority: P2)
- Preconditions: An LLM composite cell where the OpenAI slice is Blocked for
  one reason (e.g. its own Admin API error) and the Anthropic slice is
  Blocked for a different reason (or not yet run).
- Steps: 1. Render this cell's blocked copy. 2. Inspect the output.
- Expected Result: Each vendor's own reason is named individually in the
  output. The output never collapses to a generic "+2 blocked" style count
  with no detail about which vendor or why.

**FE-U-011 — The KPI strip never blends a day-grain figure with a month-grain figure** (Priority: P0)
- Preconditions: A synthetic org-detail data fixture where the current
  day's four daily categories sum to a small figure (e.g. $10) and
  Vendor/SaaS's current-month figure is large (e.g. $10,000).
- Steps: 1. Compute the KPI tiles for this fixture. 2. Inspect every tile's
  value.
- Expected Result: "Total spend today" reflects only the four daily
  categories' small figure. "Vendor/SaaS this month" is a separate tile
  showing the large monthly figure. No tile anywhere sums, averages, or
  otherwise blends the two into one number, and the "largest daily-category
  share" tile never includes Vendor/SaaS in its ranking.

**FE-U-012 — Only the best-effort (OpenAI) model row carries the confidence marker** (Priority: P1)
- Preconditions: Two per-model rows with the same shape — one whose method
  is the best-effort line-item split (OpenAI's), one whose method is the
  vendor-verified per-model field (Anthropic's).
- Steps: 1. Render both rows. 2. Compare their markup.
- Expected Result: The best-effort row carries the "≈" marker with an
  explanatory tooltip; the vendor-verified row carries no such marker. The
  two rows are visibly and structurally distinguishable, not just
  differently colored.

**FE-U-013 — Allocation Methods renders an honest placeholder for a category with no active rule** (Priority: P2)
- Preconditions: The Allocation Methods payload has zero active rule rows
  for one of the five categories.
- Steps: 1. Render that category's section. 2. Inspect the output.
- Expected Result: The section shows the literal text "No active method on
  record" for that category, rather than an empty list, a fabricated
  method, or a crash.

**FE-U-014 — Unattributed cell distinguishes "n/a" from a real zero percentage** (Priority: P2)
- Preconditions: Two computed unattributed cells — one where the LLM
  denominator for that vendor/period is genuinely $0 (undefined ratio), one
  where the ratio is a real, measured 0.00%.
- Steps: 1. Render both cells' detail text. 2. Compare.
- Expected Result: The undefined-denominator cell renders the literal word
  "n/a". The genuinely-zero cell renders "0.00%" as an ordinary computed
  percentage. The two are never rendered identically.

---

## Functional Tests

**FE-F-001 — Totals page: submitting a custom date range re-scopes the matrix** (Priority: P0)
- Preconditions: Totals page is loaded with its default range.
- Steps: 1. Set the "From" date field to a date roughly two weeks in the
  past. 2. Set the "To" date field to a date roughly one week in the past.
  3. Click "Update range". 4. Observe the reloaded page.
- Expected Result: The page reloads at `/totals?from_period=...&to_period=...`
  reflecting the two dates entered. The matrix caption and the day columns
  shown now reflect that exact range, not the original default range. The
  From/To fields on the reloaded page are pre-filled with the values just
  submitted.

**FE-F-002 — Totals page: the "Yesterday" preset link scopes to a single day** (Priority: P1)
- Preconditions: Totals page is loaded.
- Steps: 1. Click the "Yesterday" preset link. 2. Observe the reloaded page.
- Expected Result: The page reloads with both `from_period` and `to_period`
  set to yesterday's calendar date. The matrix shows exactly one day column
  for the four daily categories, and the "day-to-date" label is absent
  (since the shown day is not today).

**FE-F-003 — Totals page: the LLM column's "by model" link carries the current date range forward** (Priority: P1)
- Preconditions: Totals page is loaded with a non-default custom date range
  (e.g. via a preset or manual submission).
- Steps: 1. Note the From/To values currently shown. 2. Click the "▸ by
  model" link in the LLM column header. 3. Observe the destination page.
- Expected Result: The browser lands on `/llm-models` with the identical
  `from_period`/`to_period` values that were showing on the Totals page —
  never reset to the LLM Model Breakdown page's own default range.

**FE-F-004 — Totals page: an invalid date range shows an explicit error, not a blank page** (Priority: P0)
- Preconditions: Totals page is loaded.
- Steps: 1. Manually navigate to `/totals?from_period=2026-08-01&to_period=2026-07-01`
  (a "from" date after the "to" date). 2. Observe the page.
- Expected Result: The page still renders the full persistent shell
  (header, nav, job-status pill) with the "Totals" tab correctly
  highlighted, plus a visible, explicit "Invalid date range" error banner
  explaining the constraint. No blank body, no unstyled default-browser
  error page, and no partial/broken matrix table is shown.

**FE-F-005 — Totals page: Vendor/SaaS older months collapse behind a disclosure** (Priority: P2)
- Preconditions: A selected date range touches more than two distinct
  calendar months for Vendor/SaaS.
- Steps: 1. Load `/totals` with a range spanning at least three calendar
  months. 2. Observe an org row's Vendor/SaaS cell.
- Expected Result: Only the two most recent months' figures are shown
  inline; the older month(s) are hidden behind a "+N earlier month(s)"
  expandable disclosure. Clicking/expanding that disclosure reveals the
  older months' figures in full — none are silently dropped or truncated.

**FE-F-006 — Org Detail page: changing the date range updates the current-day summary and trend** (Priority: P1)
- Preconditions: Org Detail page is loaded for a known org with its default
  range.
- Steps: 1. Submit a narrower custom From/To range via the page's own date
  picker. 2. Observe the reloaded page.
- Expected Result: The "current day" reflected in the KPI strip and summary
  section is the new range's `to_period`. The daily stacked chart and trend
  rows now span only the days in the newly submitted range.

**FE-F-007 — Org Detail page: "View as table" disclosure reveals the chart's data as a table** (Priority: P2)
- Preconditions: Org Detail page is loaded for an org with at least one
  computed day in its daily chart.
- Steps: 1. Locate the "View as table" disclosure under the stacked daily
  spend chart. 2. Click/expand it.
- Expected Result: A data table appears showing one row per day with a
  column per category plus a "Total (computed)" column, containing the same
  figures as the chart above it (Blocked days shown as "Blocked", not-yet-run
  days shown as "Not yet run", never a blank cell).

**FE-F-008 — Cost Gaps page: category sections default to the correct open/closed state** (Priority: P1)
- Preconditions: Cost Gaps page has at least one Blocked cell in the
  "Source / API error" category and at least one in a different category
  (e.g. "Awaiting monthly bill entry").
- Steps: 1. Load `/gaps`. 2. Observe each category's `<details>` section
  without clicking anything.
- Expected Result: The "Source / API error" category section is expanded
  (open) by default, since it is the one genuinely actionable error
  category. Every other category section is collapsed by default. Clicking
  a collapsed section's heading expands it to reveal its full, untruncated
  list of entries.

**FE-F-009 — Cost Gaps page: the Degraded section is visually and structurally separate from Blocked** (Priority: P1)
- Preconditions: Cost Gaps page has at least one pool-degraded entry.
- Steps: 1. Load `/gaps`. 2. Compare the "Blocked cells" section and the
  "Degraded pools — NOT Blocked" section.
- Expected Result: The two are rendered as separate, differently-styled
  sections (the Degraded section has its own distinct visual treatment, e.g.
  a colored left border) — a degraded entry never appears mixed into the
  Blocked list, and the Degraded section's own heading explicitly states
  "NOT Blocked". The Degraded section is collapsed by default.

**FE-F-010 — LLM Model Breakdown page: its own date range is independent of the Totals page's range** (Priority: P1)
- Preconditions: Totals page was previously viewed with a specific custom
  date range.
- Steps: 1. Navigate directly to `/llm-models` with no query parameters
  (not via the Totals "by model" link). 2. Observe the range shown.
- Expected Result: The LLM Model Breakdown page shows its own default
  range, entirely independent of whatever range the Totals page last
  showed — the two pages' range state is not shared globally.

**FE-F-011 — "Run now" button is fire-and-forget and never claims success/failure synchronously** (Priority: P0)
- Preconditions: Any page with the persistent header is loaded.
- Steps: 1. Click the "Run now" button. 2. Immediately observe the
  feedback text next to the button. 3. Wait a few seconds and observe the
  job-status pill.
- Expected Result: Immediately after clicking, the button becomes disabled
  and a neutral message like "Refresh requested — polling job status..." is
  shown — never a synchronous "Refresh succeeded" or "Refresh failed"
  message. Over the following seconds, the job-status pill's label/dot color
  updates in place (via polling) to reflect the current run's real status,
  without a full page reload. The button re-enables itself after a few
  seconds.

**FE-F-012 — Theme toggle switches the page's appearance and persists the choice** (Priority: P1)
- Preconditions: Any dashboard page is loaded in its default (light)
  appearance.
- Steps: 1. Click the theme-toggle button in the header. 2. Observe the
  page's background/text colors and the toggle icon. 3. Reload the same
  page (a fresh navigation, not a soft refresh).
- Expected Result: After the click, the page switches to dark colors and
  the toggle icon flips (moon-to-sun or equivalent), with no visible flash
  of the old theme mid-transition. After reloading, the page loads directly
  in the dark appearance (no flash of light-then-dark) because the choice
  was persisted and restored before first paint.

**FE-F-013 — Job-status pill expands to reveal full message and both grain lines** (Priority: P2)
- Preconditions: Any dashboard page is loaded; the job-status pill is
  visible in its collapsed (summary-only) form.
- Steps: 1. Click/expand the job-status `<details>` element. 2. Observe the
  revealed content.
- Expected Result: The expanded body shows the full verbatim job-status
  message, plus two separate grain-scoped lines — one for "Daily
  categories" and one for "Vendor/SaaS (monthly)" — each with its own last
  run status, never merged into a single "newest wins" line.

**FE-F-014 — Unattributed Spend page shows one row per (period, vendor) with no severity coloring** (Priority: P1)
- Preconditions: Unattributed Spend page is loaded for a range spanning
  several days.
- Steps: 1. Load `/unattributed` with a multi-day range. 2. Inspect the
  table rows and their styling.
- Expected Result: The table contains exactly one row for every (period,
  vendor) combination in the range (plus an extra "aggregate
  (pre-vendor-split)" row for any period that still carries a legacy
  figure). No row uses a colored pill, badge, or severity-tinted background
  to imply urgency — every row is distinguished only by its plain state
  text ("computed", "blocked — …", "not yet run").

---

## Integration Tests

**FE-I-001 — The same seven-item navigation bar appears on every real page, with the correct tab active** (Priority: P0)
- Preconditions: Dashboard app is running with data for at least one org.
- Steps: 1. Visit each of `/totals`, `/orgs`, `/gaps`, `/allocation-rules`,
  `/unattributed`, `/llm-models`, and `/internal-orgs` in turn. 2. On each
  page, inspect the navigation bar.
- Expected Result: All seven pages render the identical seven nav entries
  (Totals, Org Detail, Cost Gaps, Allocation Methods, Unattributed Spend,
  LLM Model Breakdown, Internal Orgs (Informational)) in the same order,
  pointing at the same seven paths. On each page, exactly the one nav entry
  matching that page is visually marked active; no page shows zero or more
  than one active entry.

**FE-I-002 — Drilling down from a Totals org row lands on that org's detail page with matching identity** (Priority: P0)
- Preconditions: Totals page is loaded and shows at least one org row (e.g.
  "Eden Health (org 52)").
- Steps: 1. On `/totals`, click the org name link in one row. 2. Observe
  the destination page's heading.
- Expected Result: The browser lands on `/orgs/{that org's id}` and the
  page heading shows the identical org display label (same name, same org
  ID) that was shown in the Totals row just clicked — never a different
  org or a mismatched label.

**FE-I-003 — The "by model" drill-down lands on LLM Model Breakdown pre-scoped correctly** (Priority: P1)
- Preconditions: Totals page is loaded with a specific custom date range.
- Steps: 1. Click the "▸ by model" link in the LLM column header. 2. On the
  destination page, read the From/To values shown in its own range picker.
- Expected Result: The LLM Model Breakdown page's From/To fields show the
  exact same dates that were active on the Totals page at the moment of the
  click — confirming the range genuinely carried across the navigation, not
  just visually similar by coincidence.

**FE-I-004 — The job-status pill shows the identical status across every page visited in one session** (Priority: P2)
- Preconditions: No refresh is triggered during this test (job status is
  stable).
- Steps: 1. Visit `/totals`, note the job-status pill's label/dot color and
  message. 2. Visit `/gaps`, `/allocation-rules`, and `/llm-models` in
  turn, noting the same pill each time.
- Expected Result: The job-status pill's label, dot color, and full message
  are identical on every page — since every page fetches job status the
  same way for the same request, no page shows a different or stale status
  than another page loaded moments later.

**FE-I-005 — An unknown org ID and a real-but-excluded org ID both 404 identically** (Priority: P1)
- Preconditions: One org_id value known to have never existed in the
  system, and one org_id value known to be excluded by domain-based
  exclusion (if available in the test environment).
- Steps: 1. Navigate to `/orgs/{never-existed-id}`. 2. Note the response
  (status code, page content). 3. Navigate to `/orgs/{excluded-id}`. 4.
  Compare.
- Expected Result: Both requests return HTTP 404 with the same generic "Org
  {id} not found" body text and the same page shell. Nothing on either page
  reveals which of the two cases (never valid vs. excluded) actually
  occurred — a viewer cannot distinguish them.

**FE-I-006 — No reconciliation/correction page exists anywhere in the dashboard** (Priority: P0)
- Preconditions: Dashboard app is running.
- Steps: 1. Visit every page reachable from the top nav plus the home page.
  2. Inspect each page's rendered body text and every link's destination
  and label for any mention of "reconcile"/"reconciliation"/"correction".
- Expected Result: No page's nav, body copy, or link text anywhere mentions
  a reconciliation-to-actual-bills or attribution-correction feature. No
  route for such a page exists (attempting any plausible guessed URL for one
  returns 404, not a hidden page).

**FE-I-007 — No page offers a way to manually enter or write a dashboard bill total** (Priority: P0)
- Preconditions: Dashboard app is running.
- Steps: 1. Visit every page reachable from the top nav, especially
  Allocation Methods (which states category totals) and Totals (which shows
  dollar figures). 2. Look for any `<form>`, editable input, submit button,
  or "enter a bill"/"edit total" affordance.
- Expected Result: Every page is read-only with respect to cost data — the
  only interactive write-capable control anywhere in the dashboard is the
  "Run now" button (which only triggers a recompute, never accepts a
  figure). No form field, no "save"/"submit" button, and no bill-total entry
  UI exists on any page.

**FE-I-008 — Internal Orgs page is reachable from the nav and its informational banner is never unlabeled** (Priority: P1)
- Preconditions: Dashboard app is running.
- Steps: 1. Click "Internal Orgs (Informational)" in the top nav. 2.
  Observe the page. 3. Navigate to `/internal-orgs?from_period=2026-08-01&to_period=2026-07-01`
  (an invalid range) directly. 4. Observe that page too.
- Expected Result: In step 2, the page loads with the persistent
  "INFORMATIONAL ONLY" warning banner visible above the range picker and
  matrix, clearly stating these are Propel's own internal figures, never
  customer data. In step 4, even on the invalid-range error page, the same
  banner is still shown before the error message — the informational
  warning is never momentarily missing.

**FE-I-009 — A theme choice made on one page stays applied after navigating to a different page** (Priority: P2)
- Preconditions: Dashboard is currently in its default (light) appearance.
- Steps: 1. On `/totals`, click the theme toggle to switch to dark. 2.
  Click the "Cost Gaps" nav link to navigate to `/gaps` (a full page
  navigation, not a reload of the same page). 3. Observe `/gaps`'s
  appearance.
- Expected Result: `/gaps` loads directly in dark appearance, matching the
  choice made on `/totals` — the theme preference is shared dashboard-wide,
  not scoped to a single page's session.

**FE-I-010 — The same page/range returns consistent figures whether requested as JSON or HTML** (Priority: P1)
- Preconditions: Totals page has real data for a known date range.
- Steps: 1. Request `/totals?from_period=X&to_period=Y` with an
  `Accept: text/html` header (or `?format=html`) and note the figures shown
  in the rendered matrix for one org/category cell. 2. Request the identical
  URL with `Accept: application/json` (or `?format=json`) and find the same
  org/category cell in the JSON body.
- Expected Result: Both requests succeed (200), and the underlying figure
  (amount, state, blocked reason, etc.) for that org/category cell is
  identical between the HTML rendering and the JSON payload — the two
  formats are two views of the exact same underlying data, computed by the
  same request-time query, never two independently-drifting sources.
