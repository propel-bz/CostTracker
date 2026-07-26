"""tasks.md W6/W11 (pre-existing, month-grain) + tasks.md BW2 (this ticket) --
Org detail view UI (org selector `/orgs` + per-org detail `/orgs/{org_id}`),
rebuilt against BW1's mixed-grain read contract (`app/web/costs_api.py`).

BW2 (specs/003-daily-granularity-and-llm-vendor-split; plan.md C8;
design.md §2 -- the ux-designer's own "highest-value finding" -- plus
§R4/§R12/§R14). `costs_api.fetch_org_costs_response` (BW1, already built,
NOT touched by this ticket) no longer returns a single grain-blind
`periods`/`summary`/`trend`/`current_period` shape -- it returns TWO
independent series, never blended:

  - `current_day`/`current_day_categories`/`day_periods`/`daily`/
    `daily_deltas` -- the four now-DAY-grain categories (`llm`,
    `infra_storage`, `infra_shared`, `data_pipeline`), with a day-over-day
    delta.
  - `current_month`/`current_month_vendor_saas`/`vendor_saas_periods`/
    `vendor_saas`/`vendor_saas_deltas` -- `vendor_saas`, PERMANENTLY
    month-grain (R1/R8, sponsor carve-out, unchanged), an ARRAY of
    per-calendar-month facts with its OWN month-over-month delta.

This ticket's central correctness fix (design.md §2, quoted verbatim: "If
daily grain is wired in without also fixing this function, the very first
KPI tile on the org-detail page would silently blend one day's infra/LLM
spend with a whole month's vendor_saas bill into one number -- exactly the
class of quiet fabrication this entire project exists to prevent, on the
page most likely to be a viewer's first stop.") is `compute_kpis`: the old
single "Total spend (computed)" tile that summed all 5 categories'
current-period amount is REPLACED by two separate, distinctly-labeled
figures -- "Total spend today (4 daily categories)" and "Vendor/SaaS this
month" -- NEVER summed together, NEVER ranked/averaged against each other.
`vendor_saas` is excluded from the cross-category "largest share" and
"day-over-day delta" KPIs; its own month-over-month change is surfaced as
its own, independent tile instead. Every other rendering function in this
module (summary cells, trend rows, the stacked chart, the ranked
breakdown) is rebuilt the same way: the four daily categories get ordinary
day-grain treatment; `vendor_saas` gets its OWN, visually/structurally
separate section everywhere it appears -- never a per-day stacked segment,
never plotted against the four categories' day x-axis, never summed into
their ranked bars (design.md §2's explicit resolution, applied consistently
here to every view this module renders, not just the KPI strip).

`llm` renders as a two-slice (openai/anthropic) composite reusing the SAME
generalized chip-pattern helpers `app/web/totals_render.py` (BW2's sibling
change) already builds for this exact purpose (design.md §R12 -- "reuse the
existing vendor/SaaS composite-cell pattern... generalized to {openai,
anthropic}"): `totals_render.llm_blocked_composite_copy` for the R12-vs-R13
whole-cell-Blocked distinguishing text (see that function's own docstring
for the exact detection rule; this module does not re-derive or duplicate
that logic). A pre-cutover NULL-vendor-slice legacy `llm` row (ADR-0033,
surfaced by costs_api as an explicit `legacy_aggregate` field) renders as
its own extra note, never merged into the openai/anthropic sum.

R4 (day-to-date / month-to-date dual labeling co-existing correctly on one
row): the page's meta line states BOTH "today's" day-to-date status (when
`current_day` is the real current calendar day) AND vendor_saas's own
month-to-date status (when `current_month` is the real current calendar
month) in the SAME `<p>` element, each scoped to its own figure -- never
blended into one banner.

Deliberately excluded from this module (unchanged from W11's own scope
note): a narrative "Findings" section. BW4 (org-name display ticket) lifts
W11's original "no such column exists anywhere in the app-owned DB" note --
`app.persistence.org_name` now backs exactly that, and this module shows
the resolved name (via `totals_render.org_display_label`, shared with that
module and `app/web/main.py` so the format can never drift) alongside the
org_id, falling back to the bare "Org {id}" text W6 originally rendered for
any org this local cache hasn't caught up with yet (never fabricated). BW3
(a separate, sibling, NOT-YET-BUILT ticket) owns the
dashboard-WIDE (never per-org, per design.md §4/OQ-A4) per-model breakdown
view and the two-cadence job-status widget -- neither is built here, and
this module does not attempt either.

No `@media` query, no `viewport` meta tag, no responsive breakpoint appears
anywhere in this module's CSS (ADR-0005 / tasks.md W4 AC3's desktop-only
doctrine, unchanged by this ticket).
"""
from __future__ import annotations

import html as _html
from datetime import date
from decimal import Decimal
from typing import Dict, List, Optional, Sequence, Tuple

from app.web import charts, theme
from app.web.costs_api import current_month_start, fmt_period
from app.web.totals_render import (
    METHOD_LANGFUSE_ESTIMATE_PROVISIONAL,
    PROVISIONAL_ESTIMATE_GLYPH,
    PROVISIONAL_ESTIMATE_LEGEND_TEXT,
    llm_blocked_composite_copy,
    org_display_label,
    vendor_usage_blocked_composite_copy,
)

# ADR-0007 §2's fixed state vocabulary -- duplicated here (not imported from
# costs_api) only as literal string constants for readability; the actual
# values read from `data` below come verbatim from costs_api's own cells.
STATE_COMPUTED = "computed"
STATE_BLOCKED = "blocked"
STATE_NOT_YET_RUN = "not_yet_run"

# BW2 (extended by T4, specs/004-gap-vendor-cost-sources): the now-DAY-grain
# categories -- `vendor_saas` is deliberately NOT a member of this tuple
# (design.md §2: it must never share the same per-day summary grid / trend
# x-axis / ranked-bar list as these). `vendor_usage` (Parallel.ai + E2B,
# ADR-0037) joins the other four -- it is day-grain, so it gets ordinary
# day-grain treatment throughout this module, mirroring `llm`'s own
# two-slice composite wiring exactly.
DAILY_CATEGORIES: Tuple[str, ...] = ("llm", "infra_storage", "infra_shared", "data_pipeline", "vendor_usage")

CATEGORY_LABELS: Dict[str, str] = {
    "llm": "LLM",
    "infra_storage": "Storage",
    "infra_shared": "Shared Infra",
    "data_pipeline": "Data Pipeline",
    "vendor_saas": "Vendor / SaaS",
    "vendor_usage": "Vendor Usage",
}
CATEGORY_COLOR_VAR: Dict[str, str] = {
    "llm": "--c-llm",
    "infra_storage": "--c-storage",
    "infra_shared": "--c-shared",
    "data_pipeline": "--c-pipeline",
    "vendor_saas": "--c-vendor",
    "vendor_usage": "--c-vendor-usage",
}
# T4 (ADR-0038): `customer_io` is `vendor_saas`'s fourth slice -- the
# `vendor_saas` composite renders however many keys `VENDOR_SLICES` has, no
# view here assumes exactly three (verified by reading every iteration site
# in this module before making this change).
VENDOR_SLICES: Tuple[str, ...] = ("fathom", "notion", "hubspot", "customer_io")
VENDOR_LABELS: Dict[str, str] = {
    "fathom": "Fathom", "notion": "Notion", "hubspot": "HubSpot", "customer_io": "Customer.io",
}

# BF2/ADR-0033 §1: llm's two vendor slices -- duplicated as a literal
# constant here (not imported from costs_api), matching costs_api's own
# established "duplicated, not imported" convention for this exact constant
# (see that module's `LLM_VENDOR_SLICES` docstring note).
LLM_VENDOR_SLICES: Tuple[str, ...] = ("openai", "anthropic")
LLM_VENDOR_LABELS: Dict[str, str] = {"openai": "OpenAI", "anthropic": "Anthropic"}

# T4 (ADR-0037): `vendor_usage`'s two independently-blockable slices --
# duplicated, not imported, same convention as `LLM_VENDOR_SLICES` above.
VENDOR_USAGE_SLICES: Tuple[str, ...] = ("parallel_ai", "e2b")
VENDOR_USAGE_LABELS: Dict[str, str] = {"parallel_ai": "Parallel.ai", "e2b": "E2B"}


def _esc(value: object) -> str:
    return _html.escape(str(value)) if value is not None else ""


def fmt_amount(amount) -> str:
    return f"${amount:,.2f}"


# tasks.md W14: the 3-tier Blocked-cause classification/coloring this module
# relies on lives in `app.web.theme.classify_blocked`, shared with
# `totals_render.py` -- see `_blocked_pill_and_reason_html` below.

# ---------------------------------------------------------------------------
# Org selector, 404 body -- unaffected by BW1/BW2's shape change (these
# render off a bare org_id list, never off `fetch_org_costs_response`).
# ---------------------------------------------------------------------------

def render_org_selector_body_html(org_ids: list, org_names: Optional[Dict[str, Optional[str]]] = None) -> str:
    """AC1/AC5: the org selector. `org_ids` is whatever
    `costs_api.known_org_ids_in_range` returns -- a set that structurally
    never contains the two R5-excluded orgs (C1/C6, PASS-verified), so
    there is nothing here to additionally filter.

    BW4: `org_names` is the caller's ONE bulk `costs_api.get_org_names(conn,
    org_ids)` lookup result (optional -- defaults to `{}` so any existing
    caller that hasn't been updated yet still renders the original bare-id
    text, never crashes). Each org's link text is `totals_render.
    org_display_label`, the SAME helper `totals_render.py`'s matrix rows and
    `app/web/main.py`'s per-org page title use, so all three can never
    render three different formats for the same org."""
    if not org_ids:
        return (
            "<p>No in-scope org has any data yet -- once a run completes, "
            "this list populates from the same data GET /api/costs returns "
            "(no separate org registry maintained here).</p>"
        )
    names = org_names or {}
    items = "".join(
        f'<li><a href="/orgs/{org_id}" data-org-id="{org_id}">'
        f'{_esc(org_display_label(org_id, names.get(str(org_id))))}</a></li>'
        for org_id in org_ids
    )
    return (
        "<p>Select an in-scope org for its current-day summary (4 daily "
        "categories) and Vendor/SaaS's own current-month figure, plus "
        "trend.</p>"
        f'<ul class="org-selector">{items}</ul>'
    )


def render_org_not_found_html(org_id_raw: str) -> str:
    return (
        f"<p>Org {org_id_raw} not found. An excluded org (R5) and a "
        "never-valid org id render this identical page -- by design, "
        "neither this view nor GET /api/costs/{org_id} can tell the two "
        "apart (ADR-0027 / W2 AC3).</p>"
    )


# ---------------------------------------------------------------------------
# BW2 -- vendor-composite slice sub-rows. vendor_saas keeps its ORIGINAL,
# already-QA-verified-PASS lowercase-vendor-name rendering unchanged; llm's
# two slices get their own function using proper vendor labels (`OpenAI`/
# `Anthropic`, brand names -- never lowercased).
# ---------------------------------------------------------------------------

def _vendor_slice_row_html(vendor: str, slice_cell: dict) -> str:
    state = slice_cell["state"]
    if state == "computed":
        degraded = (
            ' <span class="caveat pool-degraded">degraded</span>'
            if slice_cell.get("pool_degraded") else ""
        )
        return (
            f'<li data-vendor="{vendor}" data-state="computed">{vendor}: '
            f'{fmt_amount(slice_cell["amount_usd"])}{degraded}</li>'
        )
    if state == "blocked":
        reason = slice_cell.get("blocked_reason") or ""
        return f'<li data-vendor="{vendor}" data-state="blocked">{vendor}: blocked -- {reason}</li>'
    return f'<li data-vendor="{vendor}" data-state="not_yet_run">{vendor}: not yet run</li>'


def _llm_slice_row_html(vendor: str, slice_cell: dict) -> str:
    label = LLM_VENDOR_LABELS[vendor]
    state = slice_cell["state"]
    if state == "computed":
        degraded = (
            ' <span class="caveat pool-degraded">degraded</span>'
            if slice_cell.get("pool_degraded") else ""
        )
        # BC4-followup: this vendor/day's figure is Langfuse's own same-day
        # estimate, not a reconciled Anthropic Admin API total (see
        # `app.compute.llm_cost`'s "day hasn't closed yet" fallback, and
        # `totals_render.METHOD_LANGFUSE_ESTIMATE_PROVISIONAL`'s own
        # docstring for why this marker is deliberately distinct from
        # `llm_model_render.BEST_EFFORT_GLYPH` ("&asymp;")).
        provisional = (
            f' <span class="caveat provisional-estimate" '
            f'title="{_esc(PROVISIONAL_ESTIMATE_LEGEND_TEXT)}">'
            f'{PROVISIONAL_ESTIMATE_GLYPH} provisional estimate</span>'
            if slice_cell.get("method") == METHOD_LANGFUSE_ESTIMATE_PROVISIONAL else ""
        )
        return (
            f'<li data-vendor="{vendor}" data-state="computed" '
            f'data-method="{_esc(slice_cell.get("method") or "")}">{label}: '
            f'{fmt_amount(slice_cell["amount_usd"])}{degraded}{provisional}</li>'
        )
    if state == "blocked":
        reason = slice_cell.get("blocked_reason") or ""
        return f'<li data-vendor="{vendor}" data-state="blocked">{label}: blocked -- {reason}</li>'
    return f'<li data-vendor="{vendor}" data-state="not_yet_run">{label}: not yet run</li>'


def _vendor_usage_slice_row_html(vendor: str, slice_cell: dict) -> str:
    """T4 (ADR-0037): `vendor_usage`'s per-slice (parallel_ai/e2b) row --
    direct mirror of `_llm_slice_row_html` above minus its llm-only
    provisional-estimate marker (`vendor_usage` rows never carry that
    `cost_fact.method` value)."""
    label = VENDOR_USAGE_LABELS[vendor]
    state = slice_cell["state"]
    if state == "computed":
        degraded = (
            ' <span class="caveat pool-degraded">degraded</span>'
            if slice_cell.get("pool_degraded") else ""
        )
        return (
            f'<li data-vendor="{vendor}" data-state="computed">{label}: '
            f'{fmt_amount(slice_cell["amount_usd"])}{degraded}</li>'
        )
    if state == "blocked":
        reason = slice_cell.get("blocked_reason") or ""
        return f'<li data-vendor="{vendor}" data-state="blocked">{label}: blocked -- {reason}</li>'
    return f'<li data-vendor="{vendor}" data-state="not_yet_run">{label}: not yet run</li>'


def _legacy_aggregate_note_html(cell: dict) -> str:
    """ADR-0033 Consequences: a pre-cutover NULL-vendor-slice `llm` row
    surfaces as an explicit `legacy_aggregate` field -- rendered as its own
    extra caveat line, never merged into the openai+anthropic sum."""
    legacy = cell.get("legacy_aggregate")
    if not legacy:
        return ""
    state = legacy["state"]
    if state == "computed":
        detail = fmt_amount(legacy["amount_usd"])
    elif state == "blocked":
        detail = f'blocked -- {_esc(legacy.get("blocked_reason") or "")}'
    else:
        detail = "not yet run"
    return (
        '<p class="caveat legacy-aggregate" title="A pre-cutover row recorded before the '
        'openai/anthropic vendor split existed for this org/day -- never merged into either '
        f'vendor&#8217;s own figure (ADR-0033).">legacy pre-vendor-split aggregate: {detail}</p>'
    )


def _blocked_pill_and_reason_html(cell: dict, *, vendor_slice: Optional[str] = None) -> str:
    reason = cell.get("blocked_reason") or ""
    category, cls, label = theme.classify_blocked(reason, vendor_slice=vendor_slice)
    return (
        f'<span class="pill {cls}" data-blocked-cause="{_esc(category)}">'
        f'&#9679; Blocked -- {_esc(label)}</span> <span class="reason-text">{_esc(reason)}</span>'
    )


# ---------------------------------------------------------------------------
# BW2 -- one DAY-grain category's current-day summary cell (llm/infra_
# storage/infra_shared/data_pipeline). `vendor_saas` is deliberately handled
# by a SEPARATE function below (`render_vendor_saas_summary_cell_html`) --
# never rendered through this one (design.md §2).
# ---------------------------------------------------------------------------

def render_daily_summary_cell_html(cost_type: str, cell: dict) -> str:
    label = CATEGORY_LABELS[cost_type]
    state = cell["state"]
    if state == "not_yet_run":
        return (
            f'<div class="summary-cell" data-cost-type="{cost_type}" data-state="not_yet_run">'
            f'<h4>{label}</h4><p class="state not-yet-run">Not yet run</p></div>'
        )
    if state == "blocked":
        if cost_type == "llm":
            label_text, reason_text = llm_blocked_composite_copy(cell)
            return (
                '<div class="summary-cell" data-cost-type="llm" data-state="blocked">'
                f'<h4>{label}</h4><p class="state blocked">{_esc(label_text)}</p>'
                f'<p class="caveat">{_esc(reason_text)}</p></div>'
            )
        if cost_type == "vendor_usage":
            label_text, reason_text = vendor_usage_blocked_composite_copy(cell)
            return (
                '<div class="summary-cell" data-cost-type="vendor_usage" data-state="blocked">'
                f'<h4>{label}</h4><p class="state blocked">{_esc(label_text)}</p>'
                f'<p class="caveat">{_esc(reason_text)}</p></div>'
            )
        reason = cell.get("blocked_reason") or ""
        return (
            f'<div class="summary-cell" data-cost-type="{cost_type}" data-state="blocked">'
            f'<h4>{label}</h4><p class="state blocked">Blocked -- {reason}</p></div>'
        )
    # computed
    if cost_type == "llm":
        slice_rows = "".join(
            _llm_slice_row_html(vendor, cell["slices"][vendor]) for vendor in LLM_VENDOR_SLICES
        )
        legacy_html = _legacy_aggregate_note_html(cell)
        return (
            '<div class="summary-cell" data-cost-type="llm" data-state="computed" '
            f'data-blocked-slices="{",".join(cell.get("blocked_slices") or [])}" '
            f'data-degraded-slices="{",".join(cell.get("degraded_slices") or [])}">'
            f'<h4>{label}</h4><p class="state computed">{fmt_amount(cell["amount_usd"])}</p>'
            f'<ul class="vendor-slices">{slice_rows}</ul>{legacy_html}</div>'
        )
    if cost_type == "vendor_usage":
        slice_rows = "".join(
            _vendor_usage_slice_row_html(vendor, cell["slices"][vendor]) for vendor in VENDOR_USAGE_SLICES
        )
        return (
            '<div class="summary-cell" data-cost-type="vendor_usage" data-state="computed" '
            f'data-blocked-slices="{",".join(cell.get("blocked_slices") or [])}" '
            f'data-degraded-slices="{",".join(cell.get("degraded_slices") or [])}">'
            f'<h4>{label}</h4><p class="state computed">{fmt_amount(cell["amount_usd"])}</p>'
            f'<ul class="vendor-slices">{slice_rows}</ul></div>'
        )
    degraded_html = ""
    if cell.get("pool_degraded"):
        degraded_html = '<p class="caveat pool-degraded">pool incomplete -- may overstate</p>'
    return (
        f'<div class="summary-cell" data-cost-type="{cost_type}" data-state="computed" '
        f'data-pool-degraded="{"true" if cell.get("pool_degraded") else "false"}">'
        f'<h4>{label}</h4><p class="state computed">{fmt_amount(cell["amount_usd"])}</p>'
        f'{degraded_html}</div>'
    )


def render_vendor_saas_summary_cell_html(month: Optional[str], cell: dict) -> str:
    """BW2/design.md §2: Vendor/SaaS's OWN current-MONTH summary cell,
    visually/structurally distinct from the four daily categories' grid
    (never in the same `<div class="summary-grid">`, never captioned with
    the current DAY) -- always explicitly labeled with the calendar month
    it covers."""
    label = CATEGORY_LABELS["vendor_saas"]
    if month is None:
        return (
            '<div class="summary-cell vendor-saas-summary" data-cost-type="vendor_saas" '
            f'data-state="not_yet_run"><h4>{label}</h4>'
            '<p class="state not-yet-run">No calendar month in the requested range yet</p></div>'
        )
    state = cell["state"]
    if state == "not_yet_run":
        return (
            '<div class="summary-cell vendor-saas-summary" data-cost-type="vendor_saas" '
            f'data-state="not_yet_run" data-month="{_esc(month)}">'
            f'<h4>{label} &mdash; {_esc(month)}</h4><p class="state not-yet-run">Not yet run</p></div>'
        )
    if state == "blocked":
        reason = cell.get("blocked_reason") or ""
        return (
            '<div class="summary-cell vendor-saas-summary" data-cost-type="vendor_saas" '
            f'data-state="blocked" data-month="{_esc(month)}">'
            f'<h4>{label} &mdash; {_esc(month)}</h4><p class="state blocked">Blocked -- {_esc(reason)}</p></div>'
        )
    slice_rows = "".join(
        _vendor_slice_row_html(vendor, cell["slices"][vendor]) for vendor in VENDOR_SLICES
    )
    return (
        '<div class="summary-cell vendor-saas-summary" data-cost-type="vendor_saas" data-state="computed" '
        f'data-month="{_esc(month)}" '
        f'data-blocked-slices="{",".join(cell.get("blocked_slices") or [])}" '
        f'data-degraded-slices="{",".join(cell.get("degraded_slices") or [])}">'
        f'<h4>{label} &mdash; {_esc(month)}</h4><p class="state computed">{fmt_amount(cell["amount_usd"])}</p>'
        f'<ul class="vendor-slices">{slice_rows}</ul></div>'
    )


# Trend-row SVG layout constants (tasks.md W6 AC2/AC3/AC4, unchanged by
# BW2 -- this function is already grain-agnostic, see module docstring).
_ROW_HEIGHT = 60
_POINT_SPACING = 60
_BASELINE_Y = 40
_MARKER_R = 6
_ROW_MIN_WIDTH = 480
# Design-refresh pass: the floor a per-run area fill closes down to (a fixed
# offset below `_BASELINE_Y`, never value-scaled -- this sparkline has never
# encoded magnitude as vertical position, only presence/absence/state per
# period, see this function's own docstring; the fill is a "this run of
# periods is one continuous, honestly-connected computed stretch" visual
# cue, not a redrawn value axis).
_AREA_FLOOR_Y = _BASELINE_Y + 14
# The most-recent computed point per row gets a visibly larger marker (an
# outer ring in addition to its normal dot) so a viewer's eye lands on
# "today"/"this period" first, per row, without having to read every dot.
_LATEST_RING_R = _MARKER_R + 7


def render_trend_row_html(cost_type: str, periods: list, trend: dict) -> str:
    """AC1-AC4 (unchanged by BW2): one category's trend row across
    `periods`. Grain-agnostic by construction -- BW2 calls this with
    `day_periods`/`daily` for the four DAY-grain categories only (never
    `vendor_saas`, which gets its own visually distinct month-band rendering
    below, per design.md §2's "must read as 'this behaves differently', not
    just 'this line happens to be flat'" instruction). Already handles a
    vendor-composite cell's `blocked_slices`/`degraded_slices`/`slices`
    fields generically (no `cost_type == "vendor_saas"` special-case exists
    in this function's body), so it renders `llm`'s two-slice composite
    trend with zero changes -- confirmed by reading this function's own
    body before making any BW2 edits to this module.

    Rendering rules this function enforces (non-negotiable per R2/G2/
    ADR-0007 §2):
      - Blocked -> an explicit gap marker (a distinct "x" glyph, never a
        circle), placed on the row but NEVER a member of any connecting
        `<polyline>` point list -- so a run of Computed periods either side
        of a Blocked period is drawn as two SEPARATE line segments, never
        one line bridging/interpolating through the Blocked value.
      - Not-yet-run -> nothing is emitted for that period at all: no
        marker, no polyline point, no element carrying that period's
        `data-period` value anywhere in this row.
      - A Computed point with `pool_degraded` gets an additional ring
        marker a plain Computed point never has.
      - A vendor/llm-composite point additionally renders one distinct flag
        glyph PER present condition (`blocked_slices` / `degraded_slices`),
        layered on top of its own computed/blocked base glyph.
    """
    label = CATEGORY_LABELS[cost_type]
    x_of = {p: 40 + i * _POINT_SPACING for i, p in enumerate(periods)}
    width = max(_ROW_MIN_WIDTH, 40 + len(periods) * _POINT_SPACING + 40)

    polylines = []
    run = []
    for p in periods:
        if trend[p][cost_type]["state"] == "computed":
            run.append(p)
        else:
            if len(run) >= 2:
                polylines.append(list(run))
            run = []
    if len(run) >= 2:
        polylines.append(list(run))

    # Design-refresh pass: the single most recent Computed period across the
    # WHOLE row (not per-run) -- used below to give that one dot a visibly
    # larger marker. `None` if nothing in this row is Computed yet.
    last_computed_period = None
    for p in periods:
        if trend[p][cost_type]["state"] == "computed":
            last_computed_period = p

    svg = [f'<svg class="trend-svg" data-cost-type="{cost_type}" width="{width}" height="{_ROW_HEIGHT}">']
    svg.append(
        f'<line class="axis" x1="20" y1="{_BASELINE_Y}" '
        f'x2="{width - 20}" y2="{_BASELINE_Y}" />'
    )
    for run_periods in polylines:
        points = " ".join(f"{x_of[p]},{_BASELINE_Y}" for p in run_periods)
        # Design-refresh pass: a faint area fill under each connected run,
        # in the category's own accent color at low opacity (theme.py's
        # `--c-llm`/`--c-storage`/`--c-shared`/`--c-pipeline`, via this row's
        # existing `[data-cost-type="..."] .computed-dot` color mapping --
        # see the CSS block below). Closes at `_AREA_FLOOR_Y`, a fixed offset
        # below the line -- this row has never encoded magnitude as vertical
        # position (see module docstring), so the fill reads as "here is one
        # continuous computed stretch", not a redrawn value axis. Emitted
        # BEFORE the line/markers below so it always paints underneath them.
        first_x, last_x = x_of[run_periods[0]], x_of[run_periods[-1]]
        area_points = f"{first_x},{_AREA_FLOOR_Y} {points} {last_x},{_AREA_FLOOR_Y}"
        svg.append(f'<polygon class="value-area" data-cost-type="{cost_type}" points="{area_points}" />')
        svg.append(f'<polyline class="value-line" data-cost-type="{cost_type}" points="{points}" />')

    for p in periods:
        cell = trend[p][cost_type]
        state = cell["state"]
        if state == "not_yet_run":
            continue
        x = x_of[p]
        if state == "blocked":
            reason = cell.get("blocked_reason") or ""
            y0, y1 = _BASELINE_Y - 6, _BASELINE_Y + 6
            svg.append(
                f'<g class="trend-point marker blocked-gap" data-cost-type="{cost_type}" '
                f'data-period="{p}" data-state="blocked">'
                f'<title>{label} {p}: blocked -- {reason}</title>'
                f'<line x1="{x-6}" y1="{y0}" x2="{x+6}" y2="{y1}" />'
                f'<line x1="{x-6}" y1="{y1}" x2="{x+6}" y2="{y0}" />'
                '</g>'
            )
            continue
        degraded = bool(cell.get("pool_degraded"))
        blocked_slices = cell.get("blocked_slices") or []
        degraded_slices = cell.get("degraded_slices") or []
        is_latest = p == last_computed_period
        title_suffix = " (most recent computed period)" if is_latest else ""
        inner = [f'<title>{label} {p}: {fmt_amount(cell["amount_usd"])}{title_suffix}</title>']
        if is_latest:
            # Design-refresh pass: an emphasized ring on top of the most
            # recent Computed point, drawn OUTSIDE the degraded ring (if
            # both apply) so a viewer sees "this is Degraded" AND "this is
            # the latest point" as two distinct, non-overlapping cues.
            inner.append(
                f'<circle class="marker latest-ring" cx="{x}" cy="{_BASELINE_Y}" '
                f'r="{_LATEST_RING_R}" />'
            )
        if degraded:
            inner.append(
                f'<circle class="marker degraded-ring" cx="{x}" cy="{_BASELINE_Y}" '
                f'r="{_MARKER_R + 4}" />'
            )
        inner.append(
            f'<circle class="marker computed-dot{" is-latest" if is_latest else ""}" cx="{x}" '
            f'cy="{_BASELINE_Y}" r="{_MARKER_R + 2 if is_latest else _MARKER_R}" />'
        )
        if blocked_slices:
            inner.append(
                '<g class="slice-flag has-blocked-slice" '
                f'data-blocked-slices="{",".join(blocked_slices)}">'
                f'<title>blocked slice(s): {", ".join(blocked_slices)}</title>'
                f'<rect x="{x-3}" y="{_BASELINE_Y-18}" width="6" height="6" /></g>'
            )
        if degraded_slices:
            inner.append(
                '<g class="slice-flag has-degraded-slice" '
                f'data-degraded-slices="{",".join(degraded_slices)}">'
                f'<title>degraded slice(s): {", ".join(degraded_slices)}</title>'
                f'<rect x="{x-3}" y="{_BASELINE_Y+12}" width="6" height="6" /></g>'
            )
        svg.append(
            f'<g class="trend-point marker computed{" latest-point" if is_latest else ""}" '
            f'data-cost-type="{cost_type}" data-period="{p}" data-state="computed" '
            f'data-latest="{"true" if is_latest else "false"}" '
            f'data-pool-degraded="{"true" if degraded else "false"}">' + "".join(inner) + "</g>"
        )

    svg.append("</svg>")
    return (
        f'<div class="trend-row" data-cost-type="{cost_type}"><h4>{label}</h4>'
        '<div class="scroll-x">' + "".join(svg) + "</div>"
        + '<p class="trend-legend">computed = filled dot, connected by a line (never across a gap) '
          "&middot; pool degraded = dot with a ring &middot; largest ring = most recent computed "
          "period &middot; blocked = explicit &times; gap (never connected by a line through it) "
          "&middot; not-yet-run periods are omitted entirely, never sharing blocked's glyph</p></div>"
    )


def render_vendor_saas_month_band_html(vendor_saas_facts: List[dict]) -> str:
    """BW2/design.md §2: Vendor/SaaS's OWN trend, rendered as a visually
    DIFFERENT shape (a row of discrete per-month blocks) rather than the
    four daily categories' per-day dot/line sparkline -- "a viewer's first,
    glyph-level impression is 'this behaves differently', not just 'this
    line happens to be flat'" (design.md's own wording). Never plotted
    against the four categories' day-pixel x-axis, never given a per-day
    interpolated position."""
    if not vendor_saas_facts:
        return '<p class="chart-empty">No calendar month in this range yet.</p>'
    segments = []
    for fact in vendor_saas_facts:
        period = fact["period"]
        cell = fact["cell"]
        state = cell["state"]
        if state == STATE_COMPUTED:
            slice_rows = "".join(
                _vendor_slice_row_html(v, cell["slices"][v]) for v in VENDOR_SLICES
            )
            degraded = ' <span class="badge pill warning">degraded</span>' if cell.get("degraded_slices") else ""
            segments.append(
                f'<div class="vsaas-band-seg computed" data-period="{period}" data-state="computed">'
                f'<div class="vsaas-seg-period">{period}</div>'
                f'<div class="vsaas-seg-value">{fmt_amount(cell["amount_usd"])}{degraded}</div>'
                f'<ul class="vendor-slices">{slice_rows}</ul></div>'
            )
        elif state == STATE_BLOCKED:
            segments.append(
                f'<div class="vsaas-band-seg blocked" data-period="{period}" data-state="blocked">'
                f'<div class="vsaas-seg-period">{period}</div>'
                '<div class="vsaas-seg-value">Blocked</div>'
                f'<div class="vsaas-seg-reason">{_esc(cell.get("blocked_reason") or "")}</div></div>'
            )
        else:
            segments.append(
                f'<div class="vsaas-band-seg not-yet-run" data-period="{period}" data-state="not_yet_run">'
                f'<div class="vsaas-seg-period">{period}</div>'
                '<div class="vsaas-seg-value">Not yet run</div></div>'
            )
    return (
        '<div class="vsaas-band" data-shape="stepped-month-band">' + "".join(segments) + "</div>"
        '<p class="trend-legend">One flat block per calendar month (never per day) &mdash; '
        "Vendor/SaaS is permanently month-grain and is never split, interpolated, or plotted "
        "against the four daily categories&#8217; day axis (design.md &sect;2).</p>"
    )


# ---------------------------------------------------------------------------
# BW2 -- KPI strip (rewritten; W11 AC1's original single-grain version is
# REPLACED, not extended -- see module docstring for why).
# ---------------------------------------------------------------------------

def _category_list_note(blocked_cats: Sequence[str], not_yet_run_cats: Sequence[str]) -> str:
    bits = []
    if blocked_cats:
        bits.append(f'{", ".join(CATEGORY_LABELS[c] for c in blocked_cats)} blocked')
    if not_yet_run_cats:
        bits.append(f'{", ".join(CATEGORY_LABELS[c] for c in not_yet_run_cats)} not yet run')
    return "; ".join(bits)


def _vendor_saas_kpi(current_month: Optional[str], cell: dict) -> dict:
    if current_month is None:
        return {"available": False, "reason": "no calendar month in the requested range yet"}
    state = cell["state"]
    if state == STATE_COMPUTED:
        return {
            "available": True, "state": "computed", "month": current_month,
            "amount_usd": cell["amount_usd"], "degraded": bool(cell.get("degraded_slices")),
            "blocked_slices": cell.get("blocked_slices") or [],
            "not_yet_run_slices": cell.get("not_yet_run_slices") or [],
        }
    if state == STATE_BLOCKED:
        return {"available": True, "state": "blocked", "month": current_month, "reason": cell.get("blocked_reason")}
    return {"available": True, "state": "not_yet_run", "month": current_month}


def _daily_delta_kpi(day_periods: list, daily_deltas: list, categories: Sequence[str], current_total_usd: Decimal) -> dict:
    """Day-over-day delta for the four daily categories ONLY -- reuses
    `costs_api`'s OWN already-built `daily_deltas` entries (never re-derives
    comparability from raw prior-day cells), matching this module's stated
    "pure presentation-layer derivation over already-fetched cell states"
    discipline."""
    if len(day_periods) < 2 or not daily_deltas:
        return {"comparable": False, "reason": "no prior day in the requested range"}
    last_delta = daily_deltas[-1]
    cat_deltas = last_delta["categories"]
    incomparable = [ct for ct in categories if cat_deltas[ct]["delta_state"] != STATE_COMPUTED]
    if incomparable:
        return {
            "comparable": False,
            "reason": (
                f'{", ".join(CATEGORY_LABELS[ct] for ct in incomparable)} not comparable '
                f'(blocked or not yet run) for {last_delta["from_period"]} or {last_delta["to_period"]}'
            ),
            "prior_period": last_delta["from_period"],
        }
    total_delta = sum((cat_deltas[ct]["delta_usd"] for ct in categories), Decimal("0"))
    prior_total = current_total_usd - total_delta
    if prior_total == 0:
        return {
            "comparable": False,
            "reason": f'{last_delta["from_period"]} total is $0.00 -- the change ratio is undefined, not zero',
            "prior_period": last_delta["from_period"],
        }
    pct = (total_delta / prior_total) * Decimal("100")
    return {
        "comparable": True, "pct": pct, "delta_usd": total_delta,
        "prior_period": last_delta["from_period"], "prior_total_usd": prior_total,
    }


def _vendor_saas_delta_kpi(vendor_saas_periods: list, vendor_saas_facts: list, vendor_saas_deltas: list) -> dict:
    """Vendor/SaaS's OWN month-over-month change, entirely independent of
    the daily delta above -- never derived from or blended with it."""
    if len(vendor_saas_periods) < 2 or not vendor_saas_deltas:
        return {
            "comparable": False,
            "reason": "range needs 2+ calendar months for Vendor/SaaS's own month-over-month change",
        }
    last = vendor_saas_deltas[-1]
    delta = last["delta"]
    if delta["delta_state"] != STATE_COMPUTED:
        return {
            "comparable": False,
            "reason": f'{last["from_period"]} or {last["to_period"]} Vendor/SaaS is blocked or not yet run',
            "prior_period": last["from_period"], "period": last["to_period"],
        }
    facts_by_period = {f["period"]: f["cell"] for f in vendor_saas_facts}
    prior_cell = facts_by_period.get(last["from_period"])
    prior_total = prior_cell["amount_usd"] if prior_cell and prior_cell["state"] == STATE_COMPUTED else None
    pct = (delta["delta_usd"] / prior_total * Decimal("100")) if prior_total else None
    return {
        "comparable": True, "pct": pct, "delta_usd": delta["delta_usd"],
        "prior_period": last["from_period"], "period": last["to_period"], "prior_total_usd": prior_total,
    }


def compute_kpis(data: dict) -> dict:
    """BW2 AC1 (design.md §2, the ux-designer's highest-value finding): NO
    figure here ever sums a day-grain amount with vendor_saas's month-grain
    amount. Six tiles, two independent grains, each self-contained:
      1. `daily_total` -- "Total spend today (4 daily categories)".
      2. `vendor_saas` -- "Vendor/SaaS this month", ALWAYS separate.
      3. `daily_delta` -- day-over-day change, 4 daily categories only.
      4. `vendor_saas_delta` -- Vendor/SaaS's OWN month-over-month change.
      5. `completeness` -- data completeness, 4 daily categories only.
      6. `largest_share` -- largest daily category's share, vendor_saas
         EXCLUDED (ranking a whole month's SaaS bill against one day's LLM
         spend is not a meaningful ranking, design.md §2).
    Proven (this ticket's own fixture, see tests/test_org_detail_view.py) by
    a fixture mixing a $10,000 vendor_saas MONTH figure with a $10 llm DAY
    figure -- no blended total ever appears anywhere in this dict.
    """
    current_day = data["current_day"]
    current_day_cells = data["current_day_categories"]
    current_month = data["current_month"]
    current_month_vendor_saas_cell = data["current_month_vendor_saas"]
    day_periods = data["day_periods"]
    daily_deltas = data["daily_deltas"]
    vendor_saas_periods = data["vendor_saas_periods"]
    vendor_saas_facts = data["vendor_saas"]
    vendor_saas_deltas = data["vendor_saas_deltas"]

    computed = [ct for ct in DAILY_CATEGORIES if current_day_cells[ct]["state"] == STATE_COMPUTED]
    blocked = [ct for ct in DAILY_CATEGORIES if current_day_cells[ct]["state"] == STATE_BLOCKED]
    not_yet_run = [ct for ct in DAILY_CATEGORIES if current_day_cells[ct]["state"] == STATE_NOT_YET_RUN]
    total_daily_computed = sum((current_day_cells[ct]["amount_usd"] for ct in computed), Decimal("0"))

    daily_total_kpi = {
        "day": current_day,
        "computed_count": len(computed),
        "total_count": len(DAILY_CATEGORIES),
        "blocked_categories": blocked,
        "not_yet_run_categories": not_yet_run,
        "total_usd": total_daily_computed,
        "is_partial": bool(blocked or not_yet_run),
    }

    vendor_saas_kpi = _vendor_saas_kpi(current_month, current_month_vendor_saas_cell)
    daily_delta_kpi = _daily_delta_kpi(day_periods, daily_deltas, DAILY_CATEGORIES, total_daily_computed)
    vendor_saas_delta_kpi = _vendor_saas_delta_kpi(vendor_saas_periods, vendor_saas_facts, vendor_saas_deltas)

    completeness_pct = round(len(computed) / len(DAILY_CATEGORIES) * 100) if DAILY_CATEGORIES else 0
    completeness_kpi = {
        "computed_count": len(computed),
        "total_count": len(DAILY_CATEGORIES),
        "pct": completeness_pct,
        "blocked_categories": blocked,
        "not_yet_run_categories": not_yet_run,
    }

    if computed and total_daily_computed != 0:
        largest_ct = max(computed, key=lambda ct: current_day_cells[ct]["amount_usd"])
        largest_cell = current_day_cells[largest_ct]
        largest_share_pct = (largest_cell["amount_usd"] / total_daily_computed) * Decimal("100")
        is_degraded = bool(largest_cell.get("pool_degraded")) or bool(largest_cell.get("degraded_slices"))
        largest_kpi = {
            "available": True, "cost_type": largest_ct, "pct": largest_share_pct, "degraded": is_degraded,
        }
    elif computed and total_daily_computed == 0:
        largest_kpi = {"available": False, "reason": "computed total is $0.00 today -- share is undefined"}
    else:
        largest_kpi = {"available": False, "reason": "no daily category is computed yet today"}

    return {
        "daily_total": daily_total_kpi,
        "vendor_saas": vendor_saas_kpi,
        "daily_delta": daily_delta_kpi,
        "vendor_saas_delta": vendor_saas_delta_kpi,
        "completeness": completeness_kpi,
        "largest_share": largest_kpi,
    }


def _kpi_tile_html(*, label: str, value: str, note: Optional[str] = None,
                    pill: Optional[Tuple[str, str]] = None, data_attrs: Optional[dict] = None) -> str:
    attrs = "".join(f' {k}="{v}"' for k, v in (data_attrs or {}).items())
    bits = []
    if pill:
        cls, text = pill
        bits.append(f'<span class="pill {cls}">{text}</span>')
    if note:
        bits.append(f'<div class="note">{note}</div>')
    return (
        f'<div class="kpi"{attrs}><div class="label">{_esc(label)}</div>'
        f'<div class="value">{value}</div>{"".join(bits)}</div>'
    )


def render_kpi_strip_html(kpis: dict) -> str:
    """BW2 AC1: 6 tiles, in two clearly-grained groups -- NEVER a single
    blended "total spend" tile summing a day figure with vendor_saas's
    whole-month figure (design.md §2)."""
    daily_total = kpis["daily_total"]
    vendor_saas = kpis["vendor_saas"]
    daily_delta = kpis["daily_delta"]
    vendor_saas_delta = kpis["vendor_saas_delta"]
    completeness = kpis["completeness"]
    largest = kpis["largest_share"]

    # Tile 1 -- total spend TODAY, 4 daily categories only.
    if daily_total["is_partial"]:
        note1 = (
            f'{daily_total["computed_count"]} of {daily_total["total_count"]} daily categories &mdash; '
            f'{_esc(_category_list_note(daily_total["blocked_categories"], daily_total["not_yet_run_categories"]))}'
        )
        pill1 = ("expected", "partial total")
    else:
        note1 = "all 4 daily categories computed"
        pill1 = None
    tile1 = _kpi_tile_html(
        label=f'Total spend today ({daily_total["day"]})', value=fmt_amount(daily_total["total_usd"]),
        note=note1, pill=pill1,
        data_attrs={
            "data-kpi": "daily-total", "data-grain": "day",
            "data-partial": "true" if daily_total["is_partial"] else "false",
        },
    )

    # Tile 2 -- Vendor/SaaS THIS MONTH -- ALWAYS a separate figure (AC1).
    if not vendor_saas["available"]:
        tile2 = _kpi_tile_html(
            label="Vendor/SaaS this month", value="n/a", note=_esc(vendor_saas["reason"]),
            pill=("expected", "not available"), data_attrs={"data-kpi": "vendor-saas-total", "data-grain": "month"},
        )
    elif vendor_saas["state"] == "computed":
        bits = []
        if vendor_saas["blocked_slices"]:
            bits.append(f'{", ".join(vendor_saas["blocked_slices"])} blocked')
        if vendor_saas["not_yet_run_slices"]:
            bits.append(f'{", ".join(vendor_saas["not_yet_run_slices"])} not yet run')
        note2 = "; ".join(bits) or "all vendor slices computed"
        pill2 = ("warning", "degraded") if vendor_saas["degraded"] else (("expected", "partial") if bits else None)
        tile2 = _kpi_tile_html(
            label=f'Vendor/SaaS this month ({vendor_saas["month"]})',
            value=fmt_amount(vendor_saas["amount_usd"]), note=note2, pill=pill2,
            data_attrs={"data-kpi": "vendor-saas-total", "data-grain": "month", "data-month": vendor_saas["month"]},
        )
    elif vendor_saas["state"] == "blocked":
        tile2 = _kpi_tile_html(
            label=f'Vendor/SaaS this month ({vendor_saas["month"]})', value="Blocked",
            note=_esc(vendor_saas.get("reason") or ""), pill=("critical", "blocked"),
            data_attrs={"data-kpi": "vendor-saas-total", "data-grain": "month"},
        )
    else:
        tile2 = _kpi_tile_html(
            label=f'Vendor/SaaS this month ({vendor_saas["month"]})', value="Not yet run",
            pill=("ghost", "not yet run"), data_attrs={"data-kpi": "vendor-saas-total", "data-grain": "month"},
        )

    # Tile 3 -- day-over-day delta, 4 daily categories ONLY.
    if daily_delta["comparable"]:
        pct = daily_delta["pct"]
        sign = "+" if pct >= 0 else ""
        tile3 = _kpi_tile_html(
            label="Day-over-day delta", value=f"{sign}{pct:.1f}%",
            note=f'vs {_esc(daily_delta["prior_period"])}',
            data_attrs={"data-kpi": "daily-delta", "data-grain": "day", "data-comparable": "true"},
        )
    else:
        tile3 = _kpi_tile_html(
            label="Day-over-day delta", value="n/a", note=_esc(daily_delta.get("reason")),
            pill=("expected", "not comparable"),
            data_attrs={"data-kpi": "daily-delta", "data-grain": "day", "data-comparable": "false"},
        )

    # Tile 4 -- Vendor/SaaS's OWN month-over-month delta.
    if vendor_saas_delta["comparable"]:
        pct = vendor_saas_delta["pct"]
        if pct is None:
            value4 = f'{"+" if vendor_saas_delta["delta_usd"] >= 0 else ""}{fmt_amount(vendor_saas_delta["delta_usd"])}'
        else:
            sign = "+" if pct >= 0 else ""
            value4 = f"{sign}{pct:.1f}%"
        tile4 = _kpi_tile_html(
            label="Vendor/SaaS month-over-month", value=value4,
            note=f'{_esc(vendor_saas_delta["prior_period"])} &rarr; {_esc(vendor_saas_delta["period"])}',
            data_attrs={"data-kpi": "vendor-saas-delta", "data-grain": "month", "data-comparable": "true"},
        )
    else:
        tile4 = _kpi_tile_html(
            label="Vendor/SaaS month-over-month", value="n/a", note=_esc(vendor_saas_delta.get("reason")),
            pill=("expected", "not comparable"),
            data_attrs={"data-kpi": "vendor-saas-delta", "data-grain": "month", "data-comparable": "false"},
        )

    # Tile 5 -- data completeness, 4 daily categories only.
    pct5 = completeness["pct"]
    if pct5 < 100:
        pill5 = ("expected", f'{completeness["total_count"] - completeness["computed_count"]} awaiting')
        note5 = _esc(_category_list_note(completeness["blocked_categories"], completeness["not_yet_run_categories"]))
    else:
        pill5 = None
        note5 = "all 4 daily categories present"
    tile5 = _kpi_tile_html(
        label="Data completeness (today)", value=f"{pct5}%", note=note5, pill=pill5,
        data_attrs={"data-kpi": "completeness", "data-grain": "day", "data-computed-count": completeness["computed_count"]},
    )

    # Tile 6 -- largest DAILY category's share -- vendor_saas EXCLUDED (AC1).
    if largest["available"]:
        label6 = CATEGORY_LABELS[largest["cost_type"]]
        value6 = f'{_esc(label6)} &middot; {largest["pct"]:.1f}%'
        pill6 = ("warning", "pool degraded &mdash; may overstate") if largest["degraded"] else None
        note6 = None if pill6 else "share of today's computed 4-category total (vendor_saas excluded)"
        tile6 = _kpi_tile_html(
            label="Largest daily-category share", value=value6, note=note6, pill=pill6,
            data_attrs={"data-kpi": "largest-share", "data-grain": "day", "data-cost-type": largest["cost_type"]},
        )
    else:
        tile6 = _kpi_tile_html(
            label="Largest daily-category share", value="n/a", note=_esc(largest.get("reason")),
            pill=("expected", "not available"), data_attrs={"data-kpi": "largest-share", "data-grain": "day"},
        )

    return (
        '<div class="kpis" id="kpi-strip">' + tile1 + tile2 + tile3 + tile4 + tile5 + tile6 + "</div>"
    )


# ---------------------------------------------------------------------------
# BW2 -- stacked DAY chart, 4 daily categories only. `vendor_saas` NEVER
# renders a per-day stacked segment here (design.md §2's explicit "would
# require silently allocating 1/30th of a bill to a single day -- exactly
# the fabrication SC2 forbids") -- it gets its own month-band section
# instead (`render_vendor_saas_month_band_html` above).
# ---------------------------------------------------------------------------

def render_daily_stacked_chart_html(day_periods: List[str], daily: dict) -> str:
    """BW2 AC2: total spend by category, stacked, across `day_periods` --
    the four daily categories ONLY. A Blocked category-day is a visually
    distinct hatched placeholder, never a fabricated $0 and never silently
    omitted. A Not-yet-run category-day contributes NOTHING to that day's
    stack. Server-rendered static SVG (no client-side JS charting), matching
    this codebase's existing zero-JS-chart convention.

    This ticket (pure refactor, zero behavior change): the actual rendering
    now lives in the shared, generalized `app.web.charts.
    render_stacked_day_chart_html`, so two future pages (not built in this
    ticket) can reuse the same chart for a different but structurally
    similar dataset. This wrapper supplies this page's own category
    ordering/labels/colors as a `series` list and `"cost-type"` as the
    `data-*` attribute name -- output is unchanged, byte-for-byte, by this
    extraction."""
    return charts.render_stacked_day_chart_html(
        day_periods,
        daily,
        series=[(ct, CATEGORY_LABELS[ct], CATEGORY_COLOR_VAR[ct]) for ct in DAILY_CATEGORIES],
        attr_name="cost-type",
        empty_message="No category has run yet for any day in this range.",
    )


# ---------------------------------------------------------------------------
# BW2 -- current-DAY ranked category breakdown (4 daily categories only) +
# a SEPARATE Vendor/SaaS-this-month section (never mixed into the ranking --
# design.md §2: "ranking a whole month's SaaS bill against one day's LLM
# spend is not a meaningful ranking").
# ---------------------------------------------------------------------------

def _computed_category_row_html(cost_type: str, cell: dict, max_amount: Decimal) -> str:
    label = CATEGORY_LABELS[cost_type]
    amount = cell["amount_usd"]
    pct = float(amount / max_amount * 100) if max_amount > 0 else 100.0
    is_degraded = bool(cell.get("pool_degraded")) or bool(cell.get("degraded_slices"))
    degraded_badge = ' <span class="badge pill warning">degraded</span>' if is_degraded else ""
    degraded_outline = " seg-degraded-outline" if is_degraded else ""
    return (
        f'<div class="cat-row" data-cost-type="{cost_type}" data-state="computed" '
        f'data-pool-degraded="{"true" if is_degraded else "false"}">'
        f'<div class="name">{_esc(label)}</div>'
        f'<div class="bar-track"><div class="bar-fill{degraded_outline}" '
        f'style="width:{pct:.1f}%;background:var({CATEGORY_COLOR_VAR[cost_type]})"></div></div>'
        f'<div class="val">{fmt_amount(amount)}{degraded_badge}</div></div>'
    )


def _blocked_category_row_html(cost_type: str, cell: dict) -> str:
    label = CATEGORY_LABELS[cost_type]
    if cost_type == "llm":
        label_text, reason_text = llm_blocked_composite_copy(cell)
        val_html = (
            f'<span class="pill critical">{_esc(label_text)}</span> '
            f'<span class="reason-text">{_esc(reason_text)}</span>'
        )
        # BW2: the `data-blocked-reason` attribute (a machine-readable data
        # attribute a screen reader/inspection tool could surface on its
        # own) must carry the SAME R12-vs-R13 distinguishing text as the
        # visible pill, never costs_api's generic "vendor/SaaS blocked: ..."
        # composite text (accurate for vendor_saas, mislabeled for llm).
        data_reason = f"{label_text}: {reason_text}"
    elif cost_type == "vendor_usage":
        # T4: same override rationale as the `llm` branch above -- costs_
        # api's generic composite `blocked_reason` text says "vendor/SaaS
        # blocked: ...", which is wrong for this composite too.
        label_text, reason_text = vendor_usage_blocked_composite_copy(cell)
        val_html = (
            f'<span class="pill critical">{_esc(label_text)}</span> '
            f'<span class="reason-text">{_esc(reason_text)}</span>'
        )
        data_reason = f"{label_text}: {reason_text}"
    else:
        val_html = _blocked_pill_and_reason_html(cell)
        data_reason = cell.get("blocked_reason") or ""
    return (
        f'<div class="cat-row" data-cost-type="{cost_type}" data-state="blocked" '
        f'data-blocked-reason="{_esc(data_reason)}">'
        f'<div class="name">{_esc(label)}</div>'
        '<div class="bar-track is-blocked"></div>'
        f'<div class="val">{val_html}</div></div>'
    )


def _not_yet_run_category_row_html(cost_type: str) -> str:
    label = CATEGORY_LABELS[cost_type]
    return (
        f'<div class="cat-row" data-cost-type="{cost_type}" data-state="not_yet_run">'
        f'<div class="name">{_esc(label)}</div>'
        '<div class="bar-track is-not-yet-run"></div>'
        '<div class="val"><span class="pill ghost">Not yet run</span></div></div>'
    )


def _llm_sub_breakdown_html(llm_cell: dict) -> str:
    slices = llm_cell.get("slices") or {}
    rows = "".join(
        _llm_slice_row_html(vendor, slices.get(vendor) or {"state": STATE_NOT_YET_RUN})
        for vendor in LLM_VENDOR_SLICES
    )
    legacy_html = _legacy_aggregate_note_html(llm_cell)
    # BW2 markup fix (found while wiring this exact function for llm, not
    # something newly introduced): the pre-existing `_vendor_slice_row_html`
    # helper emits bare `<li>` elements -- these must be wrapped in a `<ul>`
    # to be valid HTML/accessible list markup, which the pre-BW2 vendor_saas
    # version of this function never did either. Fixed here for both.
    return f'<div class="vendor-sub"><ul class="vendor-slices">{rows}</ul></div>{legacy_html}'


def _vendor_usage_sub_breakdown_html(vendor_usage_cell: dict) -> str:
    """T4 (ADR-0037): expands `vendor_usage`'s composite cell into its
    Parallel.ai/E2B sub-breakdown -- direct mirror of `_llm_sub_breakdown_
    html` above minus that function's llm-only `legacy_aggregate` note."""
    slices = vendor_usage_cell.get("slices") or {}
    rows = "".join(
        _vendor_usage_slice_row_html(vendor, slices.get(vendor) or {"state": STATE_NOT_YET_RUN})
        for vendor in VENDOR_USAGE_SLICES
    )
    return f'<div class="vendor-sub"><ul class="vendor-slices">{rows}</ul></div>'


def _vendor_sub_breakdown_html(vendor_cell: dict) -> str:
    """Expands Vendor/SaaS's composite cell into its Fathom/Notion/HubSpot
    sub-breakdown, reusing `vendor_cell["slices"]` AS-IS."""
    slices = vendor_cell.get("slices") or {}
    rows = "".join(
        _vendor_slice_row_html(vendor, slices.get(vendor) or {"state": STATE_NOT_YET_RUN})
        for vendor in VENDOR_SLICES
    )
    return f'<div class="vendor-sub"><ul class="vendor-slices">{rows}</ul></div>'


def render_category_breakdown_html(current_day_categories: dict) -> str:
    """BW2 AC3: the four DAY-grain categories, ranked by Computed spend
    TODAY; `llm`'s composite gets its own openai/anthropic sub-breakdown,
    same pattern vendor_saas's own section (below) uses for its 3 vendors."""
    computed = [ct for ct in DAILY_CATEGORIES if current_day_categories[ct]["state"] == STATE_COMPUTED]
    blocked = [ct for ct in DAILY_CATEGORIES if current_day_categories[ct]["state"] == STATE_BLOCKED]
    not_yet_run = [ct for ct in DAILY_CATEGORIES if current_day_categories[ct]["state"] == STATE_NOT_YET_RUN]
    computed_sorted = sorted(computed, key=lambda ct: current_day_categories[ct]["amount_usd"], reverse=True)
    max_amount = max((current_day_categories[ct]["amount_usd"] for ct in computed_sorted), default=Decimal("0"))

    rows: List[str] = []
    for ct in computed_sorted:
        rows.append(_computed_category_row_html(ct, current_day_categories[ct], max_amount))
        if ct == "llm":
            rows.append(_llm_sub_breakdown_html(current_day_categories[ct]))
        elif ct == "vendor_usage":
            rows.append(_vendor_usage_sub_breakdown_html(current_day_categories[ct]))
    for ct in blocked:
        rows.append(_blocked_category_row_html(ct, current_day_categories[ct]))
    for ct in not_yet_run:
        rows.append(_not_yet_run_category_row_html(ct))

    return '<div class="chart-card"><div class="cat-bars">' + "".join(rows) + "</div></div>"


def render_vendor_saas_section_html(month: Optional[str], cell: dict) -> str:
    """BW2/design.md §2: Vendor/SaaS's OWN this-month section, structurally
    and visually separate from the 4-category ranked breakdown above --
    never a member of that ranking, never summed into its total."""
    summary_html = render_vendor_saas_summary_cell_html(month, cell)
    sub_html = ""
    if month is not None and cell.get("state") == STATE_COMPUTED:
        sub_html = _vendor_sub_breakdown_html(cell)
    return f'<div class="chart-card vendor-saas-card">{summary_html}{sub_html}</div>'


# ---------------------------------------------------------------------------
# Scoped, non-responsive CSS (no @media, no viewport meta) for this page
# only.
# ---------------------------------------------------------------------------

_ORG_REPORT_STYLE_HTML = """<style>
.org-report { color:var(--ink); }
.org-report * { box-sizing:border-box; }
.org-report section { margin-bottom:36px; }
.org-report h3 { font-size:18px; font-weight:700; margin:0 0 4px; }
.org-report .section-sub { color:var(--ink-2); font-size:13.5px; margin:0 0 16px; max-width:74ch; }
.org-report .kpis { display:grid; grid-template-columns:repeat(3,1fr); gap:1px; background:var(--border);
  border:1px solid var(--border); border-radius:var(--radius-card); box-shadow:var(--shadow-card); overflow:hidden; }
.org-report .kpi { background:var(--surface); padding:16px 14px; display:flex; flex-direction:column; gap:6px; }
.org-report .kpi .label { font-size:11px; text-transform:uppercase; letter-spacing:0.05em; color:var(--muted); font-weight:600; }
.org-report .kpi .value { font-family:ui-monospace,"SF Mono",Menlo,Consolas,monospace; font-size:20px; font-weight:700; font-variant-numeric:tabular-nums; }
.org-report .kpi .note { font-size:12px; color:var(--ink-2); }
.org-report .kpi[data-grain="month"] { border-left:2px solid var(--c-vendor); }
.org-report .kpi[data-grain="day"] { border-left:2px solid var(--c-llm); }
.org-report .badge.pill { padding:1px 6px; font-size:10.5px; }
.org-report .legend { display:flex; flex-wrap:wrap; gap:12px; margin-bottom:12px; font-size:12px; color:var(--ink-2); }
.org-report .legend .swatch { width:10px; height:10px; border-radius:2px; display:inline-block; margin-right:5px; vertical-align:-1px; }
.org-report .legend .swatch.hatched { background:repeating-linear-gradient(45deg,var(--muted),var(--muted) 2px,transparent 2px,transparent 5px); border:1px solid var(--muted); }
.org-report .chart-card { background:var(--surface); border:1px solid var(--border); border-radius:var(--radius-card); box-shadow:var(--shadow-card); padding:16px 16px 8px; }
.org-report .scroll-x { overflow-x:auto; }
.org-report svg text { font-family:ui-monospace,"SF Mono",Menlo,Consolas,monospace; }
.org-report .axis-label { fill:var(--muted); font-size:10px; }
.org-report .gridline { stroke:var(--grid); stroke-width:1; }
.org-report .baseline { stroke:var(--muted); stroke-width:1; }
.org-report .hatch-bg { fill:var(--surface-2); }
.org-report .hatch-line { stroke:var(--muted); stroke-width:2; }
.org-report .seg-computed { }
.org-report .seg-degraded { stroke:var(--warning); stroke-width:1.5; stroke-dasharray:2,2; }
.org-report .seg-blocked { stroke:var(--muted); stroke-width:1; stroke-dasharray:3,2; }
.org-report details.table-toggle { margin-top:8px; }
.org-report details.table-toggle summary { cursor:pointer; font-size:12px; color:var(--ink-2); font-weight:600; width:fit-content; }
.org-report table.data-table { width:100%; border-collapse:collapse; margin-top:10px; font-size:12.5px;
  background:var(--surface); border:1px solid var(--border); border-radius:var(--radius-card);
  box-shadow:var(--shadow-card); overflow:hidden; }
.org-report table.data-table th, .org-report table.data-table td { text-align:left; padding:10px 14px; border-bottom:1px solid var(--border); }
.org-report table.data-table tbody tr:last-child td { border-bottom:0; }
.org-report table.data-table th { color:var(--muted); font-weight:600; font-size:11px; text-transform:uppercase; }
.org-report table.data-table td.num, .org-report table.data-table th.num { text-align:right; font-family:ui-monospace,monospace; font-variant-numeric:tabular-nums; }
.org-report table.data-table td.blocked-cell { color:var(--expected); font-style:italic; }
.org-report table.data-table td.not-yet-run-cell { color:var(--muted); font-style:italic; }
.org-report .cat-row { display:flex; align-items:center; gap:10px; padding:7px 0; }
.org-report .cat-row .name { width:140px; flex-shrink:0; font-size:13px; }
.org-report .cat-row .bar-track { flex:1; height:18px; border-radius:4px; overflow:hidden; background:var(--surface-2); position:relative; }
.org-report .cat-row .bar-fill { height:100%; }
.org-report .cat-row .bar-fill.seg-degraded-outline { outline:1.5px dashed var(--warning); outline-offset:-1.5px; }
.org-report .cat-row .bar-track.is-blocked { border:1.5px dashed var(--expected); background:transparent; }
.org-report .cat-row .bar-track.is-not-yet-run { border:1px dashed var(--grid); background:transparent; }
.org-report .cat-row .val { width:230px; flex-shrink:0; text-align:right; font-family:ui-monospace,monospace; font-size:13px; font-variant-numeric:tabular-nums; }
.org-report .cat-row .reason-text { display:block; font-family:system-ui,sans-serif; font-size:11px; color:var(--muted); text-align:right; }
.org-report .vendor-sub { margin:2px 0 6px 150px; padding:6px 0 2px; border-top:1px dashed var(--border); }
.org-report .vendor-sub .v-row { display:flex; align-items:center; gap:10px; padding:3px 0; font-size:12px; }
.org-report .vendor-sub .v-row .name { width:80px; color:var(--ink-2); flex-shrink:0; }
.org-report .vendor-sub .v-row .val { font-family:ui-monospace,monospace; text-align:right; flex:1; font-variant-numeric:tabular-nums; }
.org-report .vendor-sub li { list-style:none; padding:3px 0; font-size:12px; margin-left:150px; color:var(--ink-2); }
.org-report .vendor-saas-card { margin-top:14px; border-left:2px solid var(--c-vendor); }
.org-report .org-summary-legacy .summary-grid { display:flex; flex-wrap:wrap; gap:12px; }
.org-report .summary-cell { background:var(--surface); border:1px solid var(--border); border-radius:var(--radius-card);
  box-shadow:var(--shadow-card); padding:12px 14px; min-width:180px; }
.org-report .summary-cell.vendor-saas-summary { border-left:2px solid var(--c-vendor); }
.org-report .summary-cell h4 { margin:0 0 4px; font-size:13px; }
.org-report .state.computed { color:var(--ink); font-family:ui-monospace,monospace; font-weight:700; margin:0; font-variant-numeric:tabular-nums; }
.org-report .state.blocked { color:var(--expected); margin:0; font-size:12.5px; }
.org-report .state.not-yet-run { color:var(--muted); margin:0; font-style:italic; }
.org-report .caveat.pool-degraded, .org-report .caveat.legacy-aggregate { color:var(--warning); font-size:11.5px; margin:4px 0 0; }
.org-report .caveat.provisional-estimate { color:var(--expected); font-size:11.5px; cursor:help; }
.org-report ul.vendor-slices { list-style:none; margin:6px 0 0; padding:0; font-size:12px; color:var(--ink-2); }
.org-report .trend-row { margin-bottom:14px; }
.org-report .trend-row h4 { margin:0 0 2px; font-size:13px; }
.org-report .trend-svg .axis { stroke:var(--grid); stroke-width:1; }
.org-report .trend-svg .value-line { fill:none; stroke:var(--muted); stroke-width:1.5; }
.org-report .trend-svg .blocked-gap { stroke:var(--expected); stroke-width:2; }
.org-report .trend-svg .degraded-ring { fill:none; stroke:var(--warning); stroke-width:1.5; }
.org-report .trend-svg .slice-flag rect { fill:var(--warning); }
.org-report .trend-svg .value-area { stroke:none; opacity:0.14; }
.org-report .trend-svg .latest-ring { fill:none; stroke:var(--ink); stroke-width:1.5; opacity:0.65; }
.org-report [data-cost-type="llm"] .computed-dot { fill:var(--c-llm); }
.org-report [data-cost-type="infra_storage"] .computed-dot { fill:var(--c-storage); }
.org-report [data-cost-type="infra_shared"] .computed-dot { fill:var(--c-shared); }
.org-report [data-cost-type="data_pipeline"] .computed-dot { fill:var(--c-pipeline); }
.org-report [data-cost-type="llm"] .value-area { fill:var(--c-llm); }
.org-report [data-cost-type="infra_storage"] .value-area { fill:var(--c-storage); }
.org-report [data-cost-type="infra_shared"] .value-area { fill:var(--c-shared); }
.org-report [data-cost-type="data_pipeline"] .value-area { fill:var(--c-pipeline); }
.org-report .trend-legend { font-size:11px; color:var(--muted); margin:2px 0 0; }
.org-report .chart-empty { color:var(--ink-2); font-style:italic; }
.org-report .vsaas-band { display:flex; flex-wrap:wrap; gap:8px; }
.org-report .vsaas-band-seg { border-radius:var(--radius-card); box-shadow:var(--shadow-card); padding:10px 12px; min-width:140px; background:var(--surface-2);
  border-left:4px solid var(--c-vendor); }
.org-report .vsaas-band-seg.blocked { border-left-color:var(--expected); }
.org-report .vsaas-band-seg.not-yet-run { border-left-color:var(--grid); opacity:0.7; }
.org-report .vsaas-seg-period { font-size:11px; color:var(--muted); text-transform:uppercase; letter-spacing:0.04em; }
.org-report .vsaas-seg-value { font-family:ui-monospace,monospace; font-weight:700; font-size:15px; margin-top:2px; font-variant-numeric:tabular-nums; }
.org-report .vsaas-seg-reason { font-size:11px; color:var(--ink-2); margin-top:2px; }
</style>"""


def render_org_report_html(org_id: str, data: dict) -> str:
    """BW2's composed page body, rebuilt against BW1's mixed-grain shape:
    KPI strip (6 tiles, two independent grains) -> daily stacked chart (4
    categories) -> Vendor/SaaS's own this-month card -> ranked current-day
    breakdown -> current-day/current-month summary grid (dual-labeled,
    R4) -> daily trend rows -> Vendor/SaaS's own month-band trend.
    """
    day_periods = data["day_periods"]
    daily = data["daily"]
    current_day = data["current_day"]
    current_day_categories = data["current_day_categories"]
    current_month = data["current_month"]
    current_month_vendor_saas = data["current_month_vendor_saas"]
    vendor_saas_facts = data["vendor_saas"]

    kpis = compute_kpis(data)
    computed_n = kpis["completeness"]["computed_count"]

    is_day_to_date = current_day == fmt_period(date.today(), "day")
    is_month_to_date = current_month is not None and current_month == fmt_period(current_month_start())

    # R4: BOTH labels stated explicitly, on the SAME row/element, each
    # correctly scoped to its own figure -- never blended into one banner.
    day_label = current_day + (" (day-to-date)" if is_day_to_date else "")
    month_label = (current_month or "n/a") + (" (month-to-date)" if is_month_to_date else "")

    summary_html = "".join(render_daily_summary_cell_html(ct, current_day_categories[ct]) for ct in DAILY_CATEGORIES)
    summary_html += render_vendor_saas_summary_cell_html(current_month, current_month_vendor_saas)
    trend_html = "".join(render_trend_row_html(ct, day_periods, daily) for ct in DAILY_CATEGORIES)

    return (
        '<div class="org-report">'
        + _ORG_REPORT_STYLE_HTML
        + '<section class="org-report-meta">'
        + f'<p class="section-sub" data-day-to-date="{"true" if is_day_to_date else "false"}" '
        + f'data-month-to-date="{"true" if is_month_to_date else "false"}">'
        + f'Day <b>{_esc(day_label)}</b>: {computed_n} of {len(DAILY_CATEGORIES)} daily categories '
        + f'computed &middot; Vendor/SaaS <b>{_esc(month_label)}</b>: '
        + f'{_esc(kpis["vendor_saas"].get("state", "n/a"))}.</p></section>'
        + '<section class="kpi-strip" aria-label="Key metrics">'
        + render_kpi_strip_html(kpis) + "</section>"
        + '<section class="monthly-chart">'
        + "<h3>Daily spend by category</h3>"
        + '<p class="section-sub">Stacked by category, '
        + f'{_esc(day_periods[0])}&ndash;{_esc(day_periods[-1])} (one column per DAY). A Blocked '
        "category-day contributes a hatched placeholder, never a fabricated $0. Vendor/SaaS is "
        "deliberately NOT a per-day stacked segment here -- see its own section below, shown once "
        "per calendar month (design.md &sect;2).</p>"
        + render_daily_stacked_chart_html(day_periods, daily) + "</section>"
        + '<section class="vendor-saas-month">'
        + "<h3>Vendor/SaaS &mdash; this month</h3>"
        + '<p class="section-sub">Always its own figure, per calendar month -- never summed, '
        "ranked, or day-split alongside the four daily categories above.</p>"
        + render_vendor_saas_section_html(current_month, current_month_vendor_saas) + "</section>"
        + '<section class="category-breakdown">'
        + f"<h3>{_esc(current_day)} &mdash; by daily category</h3>"
        + '<p class="section-sub">Ranked by computed spend, 4 daily categories only. Blocked and '
        "not-yet-run categories are listed, never omitted.</p>"
        + render_category_breakdown_html(current_day_categories) + "</section>"
        + f'<section class="org-summary-legacy org-summary" data-org-id="{org_id}" '
        f'data-current-period="{current_day}">'
        + f"<h3>Current period (day {current_day} &middot; month {current_month or 'n/a'})</h3>"
        + f'<div class="summary-grid">{summary_html}</div></section>'
        + f'<section class="org-trend" data-org-id="{org_id}">'
        + f"<h3>Daily trend ({day_periods[0]} to {day_periods[-1]})</h3>{trend_html}"
        + "<h3>Vendor/SaaS trend (per calendar month)</h3>"
        + render_vendor_saas_month_band_html(vendor_saas_facts)
        + "</section>"
        + f'<p class="section-sub provisional-legend">{_esc(PROVISIONAL_ESTIMATE_LEGEND_TEXT)}</p>'
        + "</div>"
    )
