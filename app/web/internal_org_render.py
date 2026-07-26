"""`/internal-orgs` -- Propel's own two internal orgs' (65 trypropelai, 780
propelbz) INFORMATIONAL cost figures.

Traces: Sonic Cost Monitoring project, the internal-org informational-figures
feature. A separate compute+persistence ticket wrote real rows for these two
orgs into `internal_org_cost_fact` (mirrors `cost_fact`'s shape but is a
DELIBERATELY SEPARATE table -- see `app/db/migrations/0014_internal_org_cost_
fact.sql`'s own header for why: several existing customer-facing queries read
`cost_fact` with no org filter at all and would silently pick up a row here
if it landed in that same table). A second, concurrently-running ticket
wires this computation into the regular scheduler; this page does not wait
for that and must degrade gracefully to an honest "not yet computed" state
when the table has no rows at all.

Presentation layer only: every figure here comes from `costs_api.
fetch_internal_org_costs_response` (new, this ticket) -- no new SQL in this
module, no re-derivation of any cell/state. This module never imports
`app.db`/`app.persistence` (tests/test_web_skeleton.py::
test_web_package_imports_nothing_from_persistence_or_db_layer enforces this
repo-wide for every file under app/web except costs_api.py itself).

**Critical labeling requirement (this ticket's own explicit design mandate):**
every figure on this page must be visibly, unambiguously marked
informational -- never confusable with real customer cost data or as part of
any customer-facing total. This is enforced two ways, not one:
  1. `INFORMATIONAL_BANNER_HTML` -- a persistent, impossible-to-miss banner
     at the very top of the page (rendered before the range picker, before
     the matrix, before anything else) stating plainly that these are
     Propel's own internal usage figures, computed informationally, and are
     NEVER subtracted from or added to any customer org's `cost_fact`
     figure. Every other page this dashboard ships reuses the SAME
     `theme.THEME_STYLE_BLOCKS` visual system (dark theme, `.pill`/state-
     legend classes) so this page looks like it belongs to the same
     dashboard, not a bolted-on afterthought -- while still being visually
     distinct (a persistent warning-colored banner, not just a caption)
     precisely where it matters most: telling a viewer these numbers are not
     real customer billing.
  2. Per-cell: reuses the IDENTICAL Computed/Blocked/Pool-degraded(inert
     here, see below)/Not-yet-run honesty-state system `/totals` already
     uses (`theme.classify_blocked`, the same `.pill` classes, the same
     state legend) -- these rows carry the identical state semantics as any
     other `cost_fact`-shaped row, so reusing rather than reinventing the
     rendering is the honest choice, not a shortcut.

`internal_org_cost_fact` has no `pool_degraded` column (see costs_api.py's
own section docstring for why) -- `costs_api.fetch_internal_org_costs_
response` hardcodes every cell's `pool_degraded` to `False`, so that marker
structurally never fires on this page; nothing here needs its own branch to
suppress it.
"""
from __future__ import annotations

import html as _html
from datetime import date
from decimal import Decimal
from typing import Dict, List, Optional, Sequence, Tuple

from app.web import theme
from app.web.costs_api import (
    DAY_GRAIN_COST_TYPES,
    LLM_VENDOR_SLICES,
    VENDOR_SLICES,
    current_month_start,
    fmt_period,
)

_CATEGORY_LABELS: Dict[str, str] = {
    "llm": "LLM",
    "infra_storage": "Storage",
    "infra_shared": "Shared Infra",
    "data_pipeline": "Data Pipeline",
    "vendor_saas": "Vendor / SaaS",
}

_VENDOR_LABELS: Dict[str, str] = {
    "fathom": "Fathom",
    "notion": "Notion",
    "hubspot": "HubSpot",
}

_LLM_VENDOR_LABELS: Dict[str, str] = {
    "openai": "OpenAI",
    "anthropic": "Anthropic",
}

# The load-bearing banner text (this ticket's own "critical labeling
# requirement"). Rendered first, before anything else on the page, in a
# visually distinct (warning-colored, bordered) block -- never merely a
# caption easy to scroll past.
INFORMATIONAL_BANNER_TEXT = (
    "INFORMATIONAL ONLY -- these are Propel's own internal usage figures for "
    "its two internal orgs (trypropelai, propelbz), computed the same way a "
    "customer org's costs are computed, purely for Propel's own visibility. "
    "They are NOT customer cost data, they are NEVER part of any customer "
    "org's total, and they are NEVER subtracted from or added to any "
    "customer org's cost_fact figure anywhere in this system. This page's "
    "numbers must never be quoted alongside or confused with the figures on "
    "/totals, /orgs, or any other customer-facing view."
)


def _esc(value: object) -> str:
    return _html.escape(str(value)) if value is not None else ""


def _fmt_amount(amount) -> str:
    return f"${Decimal(amount):,.2f}"


def org_display_label(org_id: object, org_name: Optional[str]) -> str:
    """Same dual-identifier convention `totals_render.org_display_label`
    uses (duplicated rather than imported -- this page's org set is a fixed
    two-element tuple, not worth a cross-module dependency for one small
    helper). `org_name` is exactly what `costs_api.get_org_names` returns:
    `None` for "never synced" (the honest, expected case for these two
    R5-excluded orgs, whose names never get synced by the customer-facing
    org-list resolution) -- falls back to the bare "Org {id}" text, never a
    fabricated name."""
    org_id_str = str(org_id)
    if org_name:
        return f"{org_name} (org {org_id_str})"
    return f"Org {org_id_str}"


# ---------------------------------------------------------------------------
# Cell rendering -- reuses the SAME Computed/Blocked/Not-yet-run vocabulary
# and the SAME `.pill`/state-legend classes `/totals` uses (via
# `theme.classify_blocked`), so a Blocked cell here reads identically to a
# Blocked cell anywhere else in this dashboard. `pool_degraded` is always
# `False` for this table (see module docstring), so no degraded-marker
# branch is needed here.
# ---------------------------------------------------------------------------

def _non_vendor_cell_html(cell: dict) -> str:
    state = cell["state"]
    if state == "not_yet_run":
        return '<span class="state not-yet-run">not yet run</span>'
    if state == "blocked":
        reason = cell.get("blocked_reason") or "(no reason recorded)"
        category, cls, label = theme.classify_blocked(cell.get("blocked_reason"))
        return (
            f'<span class="pill {cls}" data-blocked-cause="{_esc(category)}">'
            f'Blocked &mdash; {_esc(label)}</span> '
            f'<span class="reason-text">{_esc(reason)}</span>'
        )
    if state == "computed":
        return f'<span class="state computed">{_esc(_fmt_amount(cell["amount_usd"]))}</span>'
    return f'<span class="state unknown">unrecognized state: {_esc(state)}</span>'


def _vendor_qualifiers(cell: dict, slice_order: Sequence[str], labels: Dict[str, str]) -> List[str]:
    qualifiers: List[str] = []
    blocked = set(cell.get("blocked_slices") or [])
    not_yet_run = set(cell.get("not_yet_run_slices") or [])
    slices = cell.get("slices") or {}
    for vendor in slice_order:
        label = labels[vendor]
        if vendor in blocked:
            slice_reason = (slices.get(vendor) or {}).get("blocked_reason")
            _category, cls, _label = theme.classify_blocked(slice_reason, vendor_slice=vendor)
            qualifiers.append(f'<span class="chip pill {cls}">{label} blocked</span>')
        if vendor in not_yet_run:
            qualifiers.append(f'<span class="chip pill ghost">{label} not yet run</span>')
    return qualifiers


def _vendor_cell_html(cell: dict, slice_order: Sequence[str], labels: Dict[str, str]) -> str:
    state = cell["state"]
    if state == "not_yet_run":
        return '<span class="state not-yet-run">not yet run</span>'
    if state == "blocked":
        reason = cell.get("blocked_reason") or "(no reason recorded)"
        category, cls, label = theme.classify_blocked(cell.get("blocked_reason"))
        return (
            f'<span class="pill {cls}" data-blocked-cause="{_esc(category)}">'
            f'Blocked &mdash; {_esc(label)}</span> '
            f'<span class="reason-text">{_esc(reason)}</span>'
        )
    if state == "computed":
        amount_text = _esc(_fmt_amount(cell["amount_usd"]))
        qualifiers = _vendor_qualifiers(cell, slice_order, labels)
        amount_html = f'<span class="state computed">{amount_text}</span>'
        if not qualifiers:
            return amount_html
        return amount_html + f'<span class="vendor-qualifiers">{"".join(qualifiers)}</span>'
    return f'<span class="state unknown">unrecognized state: {_esc(state)}</span>'


def _cell_html(cost_type: str, cell: dict) -> str:
    if cost_type == "vendor_saas":
        return _vendor_cell_html(cell, VENDOR_SLICES, _VENDOR_LABELS)
    if cost_type == "llm":
        return _vendor_cell_html(cell, LLM_VENDOR_SLICES, _LLM_VENDOR_LABELS)
    return _non_vendor_cell_html(cell)


def _delta_html(delta_cell: Optional[dict]) -> str:
    if delta_cell is None:
        return '<span class="delta delta-unavailable">no prior period in range</span>'
    state = delta_cell["delta_state"]
    if state == "blocked":
        return '<span class="delta delta-blocked">&Delta; blocked</span>'
    if state == "not_yet_run":
        return '<span class="delta delta-not-yet-run">&Delta; not yet run</span>'
    if state == "computed":
        amount = Decimal(delta_cell["delta_usd"])
        sign = "+" if amount >= 0 else "-"
        return f'<span class="delta delta-computed">&Delta; {sign}${abs(amount):,.2f}</span>'
    return f'<span class="delta delta-unknown">unrecognized delta_state: {_esc(state)}</span>'


def _find_daily_delta_categories(org: dict, pair: Optional[Tuple[str, str]]) -> Optional[dict]:
    if pair is None:
        return None
    for d in org["daily_deltas"]:
        if (d["from_period"], d["to_period"]) == pair:
            return d["categories"]
    return None


def _find_vendor_saas_delta(org: dict, pair: Optional[Tuple[str, str]]) -> Optional[dict]:
    if pair is None:
        return None
    for d in org["vendor_saas_deltas"]:
        if (d["from_period"], d["to_period"]) == pair:
            return d["delta"]
    return None


def _vendor_saas_column_html(org: dict, vendor_saas_periods: Sequence[str], current_month: str) -> str:
    facts_by_period = {fact["period"]: fact["cell"] for fact in org["vendor_saas"]}
    parts = []
    for period in vendor_saas_periods:
        cell = facts_by_period.get(period, {"state": "not_yet_run"})
        label = period + (" (month-to-date)" if period == current_month else "")
        value_html = _vendor_cell_html(cell, VENDOR_SLICES, _VENDOR_LABELS)
        parts.append(
            f'<div class="vendor-saas-fact" data-period="{_esc(period)}">'
            f'<span class="vsaas-period">{_esc(label)}:</span> {value_html}</div>'
        )
    return f'<div class="vendor-saas-cell">{"".join(parts)}</div>'


def _org_all_not_yet_run(org: dict) -> bool:
    """True iff every cell this org currently has in the selected range is
    `not_yet_run` -- i.e. this org genuinely has zero rows for this range
    (the honest "not yet computed" empty state this ticket requires, rather
    than an error)."""
    for day_categories in org["daily"].values():
        for cost_type in DAY_GRAIN_COST_TYPES:
            if day_categories[cost_type]["state"] != "not_yet_run":
                return False
    for fact in org["vendor_saas"]:
        if fact["cell"]["state"] != "not_yet_run":
            return False
    return True


def _org_row_html(
    org: dict,
    matrix_period: str,
    daily_delta_pair: Optional[Tuple[str, str]],
    vendor_saas_periods: Sequence[str],
    current_month: str,
) -> str:
    org_id = org["org_id"]
    org_label = org_display_label(org_id, org.get("org_name"))
    day_categories = org["daily"][matrix_period]
    daily_delta_categories = _find_daily_delta_categories(org, daily_delta_pair)

    cells_html = []
    for cost_type in DAY_GRAIN_COST_TYPES:
        cell = day_categories[cost_type]
        delta_cell = daily_delta_categories[cost_type] if daily_delta_categories is not None else None
        cells_html.append(
            f'<td class="totals-cell" data-org-id="{_esc(org_id)}" data-cost-type="{cost_type}" '
            f'data-state="{_esc(cell["state"])}">'
            f'{_cell_html(cost_type, cell)}{_delta_html(delta_cell)}</td>'
        )

    vendor_saas_html = _vendor_saas_column_html(org, vendor_saas_periods, current_month)
    cells_html.append(
        f'<td class="totals-cell vendor-saas-cell-td" data-org-id="{_esc(org_id)}" '
        f'data-cost-type="vendor_saas">{vendor_saas_html}</td>'
    )

    main_row_html = (
        f'<tr data-org-id="{_esc(org_id)}">'
        f'<th scope="row">{_esc(org_label)}</th>'
        + "".join(cells_html)
        + "</tr>"
    )

    if not _org_all_not_yet_run(org):
        return main_row_html

    empty_note = (
        '<p class="internal-org-not-yet-computed">Not yet computed for this org in this range -- '
        "the scheduled recompute for these informational figures has not run yet (or has not "
        "reached this range). This is expected, not an error.</p>"
    )
    note_row_html = (
        f'<tr class="internal-org-note-row" data-org-id="{_esc(org_id)}">'
        f'<td colspan="{len(DAY_GRAIN_COST_TYPES) + 2}">{empty_note}</td></tr>'
    )
    return main_row_html + note_row_html


def render_range_error_html(detail: str) -> str:
    """Mirrors `totals_render.render_range_error_html`'s shape (same
    ADR-0020 §3 / BW1 validation discipline) -- an invalid range never
    renders a blank page. The banner is included even on the error path, so
    this page's informational-only status is never momentarily unlabeled.
    The shared token palette is injected once, globally, by `main.
    _shell_html` (Ticket 2) -- this function no longer embeds it itself."""
    return (
        INTERNAL_ORG_STYLE_HTML
        + f'<p class="internal-org-banner">{_esc(INFORMATIONAL_BANNER_TEXT)}</p>'
        + '<p class="internal-org-range-error" style="background:var(--critical-bg);'
          "color:var(--critical);border:1px solid var(--critical);border-radius:8px;"
          'padding:10px 14px;max-width:70ch;">Invalid date range: '
        f"{_esc(detail)} (from_period/to_period must be valid calendar days -- "
        "YYYY-MM-DD -- with from_period on or before to_period, within retained "
        "history.)</p>"
    )


def render_range_picker_html(from_period: str, to_period: str) -> str:
    """Day-level range picker, a plain GET form back to `/internal-orgs` --
    same interaction shape as `totals_render.render_range_picker_html`
    (design.md Cross-cutting §1), pointed at this page's own path."""
    return (
        '<form method="get" action="/internal-orgs" class="internal-org-range-picker">'
        f'<label>From <input type="date" name="from_period" value="{_esc(from_period)}"></label> '
        f'<label>To <input type="date" name="to_period" value="{_esc(to_period)}"></label> '
        '<button type="submit">Update range</button>'
        "</form>"
    )


# ---------------------------------------------------------------------------
# Scoped, theme-token-driven CSS (mirrors totals_render.py/llm_model_render.py's
# own per-page `<style>` convention -- one shared token palette,
# `app.web.theme.THEME_STYLE_BLOCKS`, imported once per page). No screen-
# size-driven rule, no OS/browser color-scheme auto-detection rule.
# ---------------------------------------------------------------------------

INTERNAL_ORG_STYLE_HTML = """<style>
.internal-org-report { color:var(--ink); font-size:14px; }
.internal-org-report * { box-sizing:border-box; }
.internal-org-banner { background:var(--warning-bg); color:var(--warning); border:2px solid var(--warning);
  border-radius:var(--radius-card); box-shadow:var(--shadow-card); padding:12px 16px; margin:0 0 16px;
  font-weight:600; font-size:13.5px; max-width:92ch; }
.internal-org-range-picker { display:flex; flex-wrap:wrap; gap:14px; align-items:flex-end;
  margin-bottom:8px; font-size:13px; }
.internal-org-range-picker label { display:flex; flex-direction:column; gap:4px; color:var(--ink-2);
  font-size:12px; }
.internal-org-range-picker input[type="date"] { background:var(--surface); color:var(--ink);
  border:1px solid var(--border); border-radius:6px; padding:5px 8px; font:inherit; }
.internal-org-range-picker button { background:var(--ink); color:var(--page); border:0; border-radius:6px;
  padding:7px 14px; font:inherit; font-weight:600; cursor:pointer; }
.internal-org-report .internal-org-range-note { color:var(--ink-2); font-size:13px; max-width:88ch;
  margin:0 0 10px; }
.internal-org-report table.internal-org-matrix { border-collapse:collapse; width:100%; margin:14px 0 18px;
  font-size:13px; background:var(--surface); border:1px solid var(--border);
  border-radius:var(--radius-card); box-shadow:var(--shadow-card); overflow:hidden; }
.internal-org-report table.internal-org-matrix caption { caption-side:top; text-align:left;
  color:var(--muted); font-size:11.5px; text-transform:uppercase; letter-spacing:0.05em; margin-bottom:8px; }
.internal-org-report table.internal-org-matrix th, .internal-org-report table.internal-org-matrix td {
  padding:10px 14px; border-bottom:1px solid var(--border); text-align:left; vertical-align:top; }
.internal-org-report table.internal-org-matrix thead th { color:var(--muted); font-size:11px;
  text-transform:uppercase; letter-spacing:0.04em; font-weight:600; background:var(--surface-2); }
.internal-org-report table.internal-org-matrix tbody tr:last-child td { border-bottom:0; }
.internal-org-report table.internal-org-matrix th[scope="row"] { font-weight:600; color:var(--ink); }
.internal-org-report td.totals-cell { font-family:ui-monospace,"SF Mono",Menlo,Consolas,monospace;
  font-variant-numeric:tabular-nums; }
.internal-org-report .state.computed { color:var(--ink); font-weight:700; }
.internal-org-report .state.not-yet-run { color:var(--muted); font-style:italic;
  font-family:system-ui,sans-serif; }
.internal-org-report .state.unknown { color:var(--critical); font-family:system-ui,sans-serif; }
.internal-org-report .reason-text { display:block; font-family:system-ui,sans-serif; color:var(--ink-2);
  font-size:11px; margin-top:3px; max-width:38ch; }
.internal-org-report .vendor-qualifiers { display:inline-flex; flex-wrap:wrap; gap:4px; margin-top:4px; }
.internal-org-report .chip.pill { font-size:10px; padding:1px 7px; }
.internal-org-report .delta { display:block; margin-top:4px; font-size:11px; font-family:ui-monospace,monospace;
  color:var(--ink-2); font-variant-numeric:tabular-nums; }
.internal-org-report .delta-blocked, .internal-org-report .delta-not-yet-run,
.internal-org-report .delta-unavailable { color:var(--muted); font-style:italic; }
.internal-org-report .delta-unknown { color:var(--critical); }
.internal-org-report .vendor-saas-cell-td { min-width:220px; }
.internal-org-report .vendor-saas-fact { margin-bottom:6px; }
.internal-org-report .vendor-saas-fact:last-child { margin-bottom:0; }
.internal-org-report .vsaas-period { color:var(--ink-2); font-family:system-ui,sans-serif; font-size:11px;
  margin-right:4px; }
.internal-org-report .internal-org-not-yet-computed { color:var(--ink-2); font-style:italic; font-size:12px;
  font-family:system-ui,sans-serif; margin:0; padding:8px 0 2px; }
.internal-org-report .internal-org-empty { color:var(--ink-2); font-style:italic; }
</style>"""


def build_internal_org_payload(raw: dict) -> dict:
    """Presentation-only annotation on top of `costs_api.fetch_internal_org_
    costs_response`'s output (same "spread raw through unchanged, add display
    helpers" discipline as `totals_render.build_totals_payload`)."""
    day_periods = raw["day_periods"]
    vendor_saas_periods = raw["vendor_saas_periods"]
    matrix_period = raw["to_period"]
    daily_delta_period_pair = (day_periods[-2], day_periods[-1]) if len(day_periods) >= 2 else None
    is_day_to_date = matrix_period == fmt_period(date.today(), "day")
    current_vendor_saas_month = fmt_period(current_month_start())
    return {
        **raw,
        "matrix_period": matrix_period,
        "matrix_period_is_day_to_date": is_day_to_date,
        "daily_delta_period_pair": daily_delta_period_pair,
        "current_vendor_saas_month": current_vendor_saas_month,
    }


def render_internal_orgs_body_html(payload: dict) -> str:
    from_period = payload["from_period"]
    to_period = payload["to_period"]
    matrix_period = payload["matrix_period"]
    is_day_to_date = payload["matrix_period_is_day_to_date"]
    daily_delta_pair = payload["daily_delta_period_pair"]
    vendor_saas_periods = payload["vendor_saas_periods"]
    current_vendor_saas_month = payload["current_vendor_saas_month"]
    orgs = payload["orgs"]

    matrix_period_label = matrix_period + (" (day-to-date)" if is_day_to_date else "")

    parts = [
        INTERNAL_ORG_STYLE_HTML, '<div class="internal-org-report">',
        f'<p class="internal-org-banner">{_esc(INFORMATIONAL_BANNER_TEXT)}</p>',
    ]
    parts.append(theme.render_state_legend_html())
    parts.append(render_range_picker_html(from_period, to_period))
    parts.append(
        '<p class="internal-org-range-note">Range: '
        f"{_esc(from_period)} to {_esc(to_period)} (day-grain). Showing "
        f'<span class="matrix-period">{_esc(matrix_period_label)}</span> for the four daily categories '
        "(with day-over-day change), and Vendor/SaaS per calendar month, for Propel's two internal orgs "
        "only -- trypropelai (org 65) and propelbz (org 780).</p>"
    )
    if daily_delta_pair is None:
        parts.append(
            '<p class="internal-org-range-note">Select a range spanning two or more days to see a '
            "day-over-day change.</p>"
        )

    if all(_org_all_not_yet_run(org) for org in orgs):
        parts.append(
            '<p class="internal-org-empty">Neither internal org has any informational figure computed '
            "yet for this range. This is expected if the scheduled recompute for this feature has not "
            "run yet (a separate, concurrently-wired ticket) -- not an error. Once it runs, this page "
            "populates from the same data GET /api/internal-orgs returns.</p>"
        )
        parts.append("</div>")
        return "".join(parts)

    header_cells = "".join(f"<th>{_esc(_CATEGORY_LABELS[ct])}</th>" for ct in DAY_GRAIN_COST_TYPES)
    header_cells += f'<th>{_esc(_CATEGORY_LABELS["vendor_saas"])}</th>'
    rows_html = "".join(
        _org_row_html(org, matrix_period, daily_delta_pair, vendor_saas_periods, current_vendor_saas_month)
        for org in orgs
    )
    parts.append(
        '<table class="internal-org-matrix">'
        f"<caption>Informational figures for {_esc(matrix_period_label)} (four daily categories) &middot; "
        "Vendor/SaaS shown per calendar month, separately &middot; INFORMATIONAL ONLY, see banner above"
        "</caption>"
        f"<thead><tr><th>Org (internal)</th>{header_cells}</tr></thead>"
        f"<tbody>{rows_html}</tbody></table>"
    )
    parts.append(
        '<p class="internal-org-range-note">Every cell is exactly one of Computed ($), Blocked (explicit '
        "reason), or not yet run -- never blank, never a stand-in $0.00 -- the same honesty-state system "
        "/totals uses. These figures are never summed into, subtracted from, or shown alongside any "
        "customer org's total anywhere in this dashboard.</p>"
    )
    parts.append("</div>")
    return "".join(parts)
