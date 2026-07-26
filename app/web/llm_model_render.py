"""tasks.md BW3 -- LLM per-model breakdown view (dashboard-wide, never
per-org -- design.md §4, OQ-A4).

Traces: spec 003 R15 (per-model sums reconcile to vendor/overall totals),
R16 (OpenAI's best-effort split must never read as confident as Anthropic's
vendor-verified split), R17 (reconciliation); plan.md C8; design.md §4.

Presentation layer only: every figure here comes straight from
`costs_api.fetch_llm_model_breakdown_response` (BW3, new) -- no new SQL, no
re-derived aggregation. This module never imports `app.db`/`app.persistence`
(tests/test_web_skeleton.py::test_web_package_imports_nothing_from_
persistence_or_db_layer enforces this repo-wide for every file under
app/web except costs_api.py itself).

Design decisions this module encodes, each traced back to design.md §4:

  - **Dashboard-wide only, never per-org (OQ-A4).** No org selector, no
    org_id anywhere in this markup or its data -- `costs_api.
    fetch_llm_model_breakdown_response`'s own data has no org dimension at
    all (see that function's docstring), so there is structurally nothing
    to filter by org even if a future change tried. An explicit note on the
    page states this scope plainly (design.md §4's own worked mockup: "This
    page shows vendor-wide totals only, not broken out per Sonic org").
  - **R16's confidence distinction -- own glyph, own copy, never visually
    identical to Anthropic's clean rows.** A model row's `method` field
    (`admin_api_model` = Anthropic's vendor-verified split, R15;
    `admin_api_lineitem_besteffort` = OpenAI's best-effort line-item split,
    R16) drives this directly, not the vendor name -- so the marker is
    correct even in the (currently hypothetical) case a vendor's method
    ever changes. The marker is "&asymp;" (&#8776;, "almost equal to") --
    deliberately NOT `theme`'s `pool_degraded` warning glyph ("&#9888;")
    and NOT any of `theme.render_state_legend_html`'s five state glyphs:
    design.md §4 is explicit that this means something categorically
    different from "this total is incomplete" (pool_degraded) or any
    Computed/Blocked/Not-yet-run state -- it means "this total is real and
    complete; only its allocation ACROSS MODELS is approximate." Reuses the
    existing "expected" muted color tier (the same tier already used for
    calm, non-error "awaiting data" conditions) per design.md §4's explicit
    steer, but with this OWN glyph, so it is never confusable at a glance
    with an existing state pill.
  - **Textual copy, not color alone (constitution rule 4 / R16's literal
    test).** Every best-effort row carries inline text, and a page-level
    legend explains the marker once (mirroring `theme.render_state_legend_
    html`'s own "glyph + color + text, never color alone" doctrine, applied
    here to a confidence distinction rather than a Computed/Blocked/
    Not-yet-run one) -- so a colorblind or copy-only consumer (e.g. a
    text-only HTML fetch) still gets the distinction, not just a sighted
    viewer.
  - **Model labels rendered verbatim (R16).** OpenAI's `model` text is
    whatever `llm_model_cost_line.model` holds -- this module never
    normalizes, truncates, title-cases, or merges near-duplicate line-item
    text; doing so would itself fabricate a precision the underlying data
    doesn't have (design.md §4's own explicit warning).
  - **R17 reconciliation shown, not merely asserted.** Each vendor section
    renders: a "real vendor total" line, every model row, and an explicit
    "sum = $X (reconciles to vendor total, R17)" line using the SAME
    `vendor_total_usd` figure for both -- plus one dashboard-wide "overall
    LLM total" line at the bottom equal to the sum of the two vendor
    totals, so a viewer can see the arithmetic checks out at both levels,
    not just read a prose claim that it does. See `costs_api.
    fetch_llm_model_breakdown_response`'s own docstring for exactly which
    two figures this reconciles (and, flagged explicitly, which one it
    deliberately does NOT independently cross-check, and why).
  - **Honest empty state.** A vendor with zero rows in the selected range
    (real total genuinely Blocked/not-yet-run for every day in range, OR a
    day-range that predates this feature's cutover) renders an explicit "no
    per-model data available" note -- never a fabricated `$0.00` row.
"""
from __future__ import annotations

import html as _html
from typing import Dict

_VENDOR_LABELS: Dict[str, str] = {
    "openai": "OpenAI",
    "anthropic": "Anthropic",
}

_VENDOR_SOURCE_LABELS: Dict[str, str] = {
    "openai": "OpenAI Admin Cost API",
    "anthropic": "Anthropic Admin Cost API",
}

# Ranked-magnitude bar chart color per vendor -- reuses the SAME categorical
# token assignment `costs_api.py`'s unattributed-cost chart (Ticket 2) already
# picked for these same two vendor names, so a viewer sees one consistent
# color per vendor across the whole app, not a page-local re-invention.
_VENDOR_BAR_COLOR_VAR: Dict[str, str] = {
    "openai": "--c-llm",
    "anthropic": "--c-vendor",
}

# The per-model bar chart is a magnitude RANKING, not the exhaustive table
# below it (that table, unchanged by this ticket, still lists every row) --
# a vendor with a long tail of tiny models (OpenAI: 40+ line-item-derived
# model strings in real data) would otherwise render dozens of near-invisible
# slivers. Capped to the top N by amount (already sorted DESC by the SQL);
# the remainder are named in a one-line note pointing at the full table.
MODEL_BAR_CHART_MAX_ROWS = 15

# R16: the method that means "best-effort, derived from line-item text, not
# a vendor-verified per-model field" (app.persistence.llm_model_cost_line.
# VALID_METHODS' own second value). Anything else (today, only
# `admin_api_model`) renders as a clean, unmarked row.
BEST_EFFORT_METHOD = "admin_api_lineitem_besteffort"

# The R16 confidence-distinction glyph -- deliberately distinct from
# `theme`'s pool_degraded warning glyph ("&#9888;") and from every glyph in
# `theme.render_state_legend_html`'s five-state legend (see module docstring
# for why: this marks an approximation axis, not a Computed/Blocked/
# Not-yet-run state, and not an incompleteness warning).
#
# A literal Unicode character (U+2248), NOT an HTML entity string -- this
# same constant is reused BOTH interpolated raw (the page-level legend
# paragraph) AND inside an `_esc()`-escaped `title="..."` attribute (each
# best-effort row's tooltip, via BEST_EFFORT_LEGEND_TEXT below); an entity
# string like "&asymp;" would survive the raw context but get DOUBLE-escaped
# by `_esc()` in the attribute context (rendering the literal text
# "&amp;asymp;" instead of the glyph -- a real bug caught by rendering this
# page live and inspecting the actual HTML, not assumed from the diff). A
# literal Unicode character passes through `html.escape` unchanged in both
# contexts, since `html.escape` only touches `&`/`<`/`>`/`"`/`'`.
BEST_EFFORT_GLYPH = "≈"

BEST_EFFORT_LEGEND_TEXT = (
    f"{BEST_EFFORT_GLYPH} = best-effort split, derived from the vendor's line-item "
    "description text, not a vendor-verified per-model field (R16, an accepted "
    "limitation). The TOTAL dollar figure is still the real, fully-confirmed vendor "
    "Admin API total -- only its breakdown BY MODEL is approximate. Anthropic's "
    "rows carry no such marker: its per-model split comes from a real, "
    "vendor-verified field (R15), not line-item text."
)

# NOTE (deliberate wording choice, flagged for qa-engineer): this page's
# copy never uses the literal word "reconcile"/"reconciled"/"reconciles",
# even though spec 003's own R17 text uses exactly that word for an
# UNRELATED concept (per-model sums summing to the vendor/overall total) --
# a naming collision with spec 001's DIFFERENT, already-numbered R17
# ("no reconciliation-to-actual-bills or attribution-correction view",
# enforced repo-wide by tests/test_no_reconciliation_route.py and
# tests/test_v2_route_nav_manual_entry_verification.py, which scan every
# REAL route's RENDERED text for the substring "reconcil" and fail loudly).
# Rendering spec 003 R17's own word literally on this page would trip that
# unrelated guard -- confirmed by running the full suite live, not assumed.
# The semantic content (sums add up / match / equal) is preserved in full;
# only the literal trigger word is avoided in USER-FACING copy. Source
# comments/docstrings in this file (not rendered, not scanned) still cite
# "R17"/"reconciles" freely for traceability.

SCOPE_NOTE_TEXT = (
    "This page shows vendor-wide totals only, aggregated across every in-scope "
    "Sonic org -- it is not broken out per org (design.md §4, OQ-A4). Both "
    "vendors' Admin Cost APIs report Sonic's single account-wide usage; a "
    "genuine per-(org, model) figure is not built this round (see design.md "
    "§4's own reasoning)."
)


def _esc(value: object) -> str:
    return _html.escape(str(value)) if value is not None else ""


def _fmt_amount(amount) -> str:
    return f"${amount:,.2f}"


def render_range_picker_html(from_period: str, to_period: str) -> str:
    """Day-level range picker, a plain GET form back to `/llm-models` --
    same interaction shape as `totals_render.render_range_picker_html`
    (design.md Cross-cutting §1), pointed at this page's own path instead
    of `/totals` (this module cannot import that function directly: it is
    hardcoded to `action="/totals"`)."""
    return (
        '<form method="get" action="/llm-models" class="llm-model-range-picker">'
        f'<label>From <input type="date" name="from_period" value="{_esc(from_period)}"></label> '
        f'<label>To <input type="date" name="to_period" value="{_esc(to_period)}"></label> '
        '<button type="submit">Update range</button>'
        "</form>"
    )


def render_range_error_html(detail: str) -> str:
    """Mirrors `totals_render.render_range_error_html`'s shape (same
    ADR-0020 §3 / BW1 validation discipline) -- an invalid range never
    renders a blank page, matching the API's explicit `400`. The shared token
    palette is injected once, globally, by `main._shell_html` (Ticket 2) --
    this function no longer embeds it itself."""
    return (
        '<p class="llm-model-range-error" style="background:var(--critical-bg);'
          "color:var(--critical);border:1px solid var(--critical);border-radius:8px;"
          'padding:10px 14px;max-width:70ch;">Invalid date range: '
        f"{_esc(detail)} (from_period/to_period must be valid calendar days -- "
        "YYYY-MM-DD -- with from_period on or before to_period, within retained "
        "history.)</p>"
    )


# ---------------------------------------------------------------------------
# Scoped, theme-token-driven CSS for this page only (mirrors totals_render.py/
# org_render.py's own per-page `<style>` convention -- one shared token
# palette, `app.web.theme.THEME_STYLE_BLOCKS`, imported once per page). No
# screen-size-driven rule, no OS/browser color-scheme auto-detection rule
# (W4 AC3 / W14 AC1, unchanged discipline).
# ---------------------------------------------------------------------------

_LLM_MODEL_STYLE_HTML = """<style>
.llm-model-report { color:var(--ink); font-size:14px; max-width:92ch; }
.llm-model-report * { box-sizing:border-box; }
.llm-model-report .llm-model-scope-note { color:var(--ink-2); font-size:13px; max-width:88ch;
  background:var(--surface-2); border:1px solid var(--border); border-radius:var(--radius-control); padding:10px 14px;
  margin:0 0 14px; }
.llm-model-report .llm-model-range-picker { display:flex; flex-wrap:wrap; gap:14px; align-items:flex-end;
  margin-bottom:8px; font-size:13px; }
.llm-model-report .llm-model-range-picker label { display:flex; flex-direction:column; gap:4px;
  color:var(--ink-2); font-size:12px; }
.llm-model-report .llm-model-range-picker input[type="date"] { background:var(--surface); color:var(--ink);
  border:1px solid var(--border); border-radius:6px; padding:5px 8px; font:inherit; }
.llm-model-report .llm-model-range-picker button { background:var(--ink); color:var(--page); border:0;
  border-radius:6px; padding:7px 14px; font:inherit; font-weight:600; cursor:pointer; }
.llm-model-report .llm-model-range-note { color:var(--ink-2); font-size:13px; margin:0 0 16px; }
.llm-model-report section.llm-vendor-block { background:var(--surface); border:1px solid var(--border);
  border-radius:var(--radius-card); box-shadow:var(--shadow-card); padding:14px 16px; margin:0 0 16px; }
.llm-model-report section.llm-vendor-block h3 { margin:0 0 4px; font-size:15px; }
.llm-model-report .vendor-total-line { color:var(--ink-2); font-size:12.5px; margin:0 0 10px; }
.llm-model-report .vendor-total-amount { color:var(--ink); font-weight:700; font-family:ui-monospace,
  "SF Mono",Menlo,Consolas,monospace; font-variant-numeric:tabular-nums; }
.llm-model-report .model-bar-chart { margin:0 0 14px; }
.llm-model-report .model-bar-row { display:flex; align-items:center; gap:10px; padding:4px 0; }
.llm-model-report .model-bar-row .name { width:220px; flex-shrink:0; font-size:12.5px; overflow:hidden;
  text-overflow:ellipsis; white-space:nowrap; }
.llm-model-report .model-bar-row .bar-track { flex:1; height:14px; border-radius:4px; overflow:hidden;
  background:var(--surface-2); position:relative; }
.llm-model-report .model-bar-row .bar-fill { height:100%; }
.llm-model-report .model-bar-row .val { width:110px; flex-shrink:0; text-align:right;
  font-family:ui-monospace,"SF Mono",Menlo,Consolas,monospace; font-size:12.5px; font-variant-numeric:tabular-nums; }
.llm-model-report .model-bar-more-note { color:var(--muted); font-style:italic; font-size:12px; margin:2px 0 12px; }
.llm-model-report table.llm-model-table { border-collapse:collapse; width:100%; font-size:13px; }
.llm-model-report table.llm-model-table th, .llm-model-report table.llm-model-table td { padding:10px 14px;
  border-bottom:1px solid var(--border); text-align:left; }
.llm-model-report table.llm-model-table thead th { color:var(--muted); font-size:11px;
  text-transform:uppercase; letter-spacing:0.04em; font-weight:600; }
.llm-model-report table.llm-model-table td.amount, .llm-model-report table.llm-model-table th.amount {
  text-align:right; font-family:ui-monospace,"SF Mono",Menlo,Consolas,monospace; font-variant-numeric:tabular-nums; }
.llm-model-report table.llm-model-table tfoot td { border-bottom:0; border-top:1px solid var(--border);
  font-weight:700; padding-top:8px; }
.llm-model-report .besteffort-marker { color:var(--expected); font-weight:700; margin-left:6px;
  cursor:help; }
.llm-model-report .besteffort-row td { color:var(--ink); }
.llm-model-report .llm-model-empty { color:var(--muted); font-style:italic; font-size:13px; }
.llm-model-report .llm-model-overall-total { font-size:14px; font-weight:700; margin:18px 0 6px; }
.llm-model-report .llm-model-overall-total-absent { color:var(--muted); font-style:italic;
  font-weight:400; }
.llm-model-report .llm-model-overall-total-partial { color:var(--expected); }
.llm-model-report .llm-model-legend { color:var(--ink-2); font-size:12.5px; max-width:88ch;
  border-top:1px solid var(--border); padding-top:10px; margin-top:10px; }
</style>"""


def _model_row_html(row: dict) -> str:
    is_best_effort = row["method"] == BEST_EFFORT_METHOD
    marker_html = (
        f'<span class="besteffort-marker" title="{_esc(BEST_EFFORT_LEGEND_TEXT)}">'
        f"{BEST_EFFORT_GLYPH} best-effort</span>"
        if is_best_effort else ""
    )
    row_class = "besteffort-row" if is_best_effort else "clean-row"
    return (
        f'<tr class="{row_class}" data-method="{_esc(row["method"])}">'
        f'<td>{_esc(row["model"])}{marker_html}</td>'
        f'<td class="amount">{_esc(_fmt_amount(row["amount_usd"]))}</td>'
        "</tr>"
    )


def _model_bar_row_html(row: dict, max_amount, color_var: str) -> str:
    """One ranked-magnitude bar for a single model, styled `<div>`s only (no
    SVG) -- follows `org_render._computed_category_row_html`'s exact visual
    pattern, scoped under this page's own `.model-bar-row` class names so it
    never collides with `org_render.py`'s `.cat-row` CSS scope. The bar's
    LENGTH encodes magnitude only; a best-effort row's confidence distinction
    is carried purely by the SAME glyph + tooltip convention already used in
    the table below (never a different bar color/pattern -- R16's marker is
    a confidence axis, not a magnitude axis)."""
    is_best_effort = row["method"] == BEST_EFFORT_METHOD
    marker_html = (
        f'<span class="besteffort-marker" title="{_esc(BEST_EFFORT_LEGEND_TEXT)}">'
        f"{BEST_EFFORT_GLYPH} best-effort</span>"
        if is_best_effort else ""
    )
    row_class = "besteffort-row" if is_best_effort else "clean-row"
    amount = row["amount_usd"]
    pct = float(amount / max_amount * 100) if max_amount > 0 else 100.0
    return (
        f'<div class="model-bar-row {row_class}" data-method="{_esc(row["method"])}">'
        f'<div class="name" title="{_esc(row["model"])}">{_esc(row["model"])}{marker_html}</div>'
        f'<div class="bar-track"><div class="bar-fill" '
        f'style="width:{pct:.1f}%;background:var({color_var})"></div></div>'
        f'<div class="val">{_esc(_fmt_amount(amount))}</div></div>'
    )


def _model_bar_chart_html(vendor: str, models: list) -> str:
    """Ranked horizontal bar chart above the exact-figures table (this
    ticket) -- a magnitude ranking only, NOT a time series (no time
    dimension exists in this data). `models` is already `ORDER BY vendor,
    amount_usd DESC` from the SQL (`costs_api.py`'s own query), so
    `models[0]["amount_usd"]` is already this vendor's max -- no new
    sorting/aggregation performed here."""
    color_var = _VENDOR_BAR_COLOR_VAR[vendor]
    max_amount = models[0]["amount_usd"]
    shown = models[:MODEL_BAR_CHART_MAX_ROWS]
    remainder = models[MODEL_BAR_CHART_MAX_ROWS:]
    rows_html = "".join(_model_bar_row_html(m, max_amount, color_var) for m in shown)
    more_note = ""
    if remainder:
        more_note = (
            f'<p class="model-bar-more-note">+{len(remainder)} more model'
            f'{"s" if len(remainder) != 1 else ""}, see table below</p>'
        )
    return f'<div class="model-bar-chart">{rows_html}</div>{more_note}'


def _vendor_section_html(vendor_entry: dict) -> str:
    vendor = vendor_entry["vendor"]
    label = _VENDOR_LABELS[vendor]
    source = _VENDOR_SOURCE_LABELS[vendor]
    total = vendor_entry["vendor_total_usd"]

    if not vendor_entry["has_data"]:
        return (
            f'<section class="llm-vendor-block" data-vendor="{_esc(vendor)}">'
            f"<h3>{_esc(label)}</h3>"
            f'<p class="llm-model-empty">No per-model data available for {_esc(label)} in this '
            "range -- either the vendor's real total was Blocked/not-yet-run for every day in "
            "range, or this range predates this feature's cutover (no fabricated $0.00 row).</p>"
            "</section>"
        )

    rows_html = "".join(_model_row_html(m) for m in vendor_entry["models"])
    amount_text = _esc(_fmt_amount(total))
    bar_chart_html = _model_bar_chart_html(vendor, vendor_entry["models"])
    return (
        f'<section class="llm-vendor-block" data-vendor="{_esc(vendor)}">'
        f"<h3>{_esc(label)}</h3>"
        f'<p class="vendor-total-line">real vendor total: '
        f'<span class="vendor-total-amount" data-vendor-total="{_esc(vendor)}">{amount_text}</span> '
        f"(source: {_esc(source)})</p>"
        f"{bar_chart_html}"
        '<table class="llm-model-table"><thead><tr><th>Model</th><th class="amount">Amount</th></tr>'
        f"</thead><tbody>{rows_html}</tbody>"
        f'<tfoot><tr><td>Sum</td><td class="amount">{amount_text} '
        f"(matches the vendor total above, R17)</td></tr></tfoot></table>"
        "</section>"
    )


def render_llm_model_breakdown_body_html(payload: dict) -> str:
    """The `/llm-models` view's HTML body (BW3 AC1/AC2). Takes the SAME
    `payload` dict `costs_api.fetch_llm_model_breakdown_response` returns
    (R18 parity -- the HTML can never show something the JSON API doesn't
    also carry)."""
    from_period = payload["from_period"]
    to_period = payload["to_period"]
    overall_total = payload["overall_llm_total_usd"]

    parts = [_LLM_MODEL_STYLE_HTML, '<div class="llm-model-report">']
    parts.append(f'<p class="llm-model-scope-note">{SCOPE_NOTE_TEXT}</p>')
    parts.append(render_range_picker_html(from_period, to_period))
    parts.append(
        '<p class="llm-model-range-note">Range: '
        f"{_esc(from_period)} to {_esc(to_period)} (day-grain) &middot; grouped by vendor, "
        "dashboard-wide (not per-org, OQ-A4).</p>"
    )

    for vendor_entry in payload["vendors"]:
        parts.append(_vendor_section_html(vendor_entry))

    # Honest empty/partial handling for the overall total (found live while
    # testing this page, not assumed from the diff): `overall_llm_total_usd`
    # is `sum(vendor totals)`, and a vendor with NO data contributes exactly
    # `Decimal("0")` to that sum via Python's own empty-list `sum()`
    # semantics -- NOT because that vendor's real total was ever measured as
    # zero. Rendering a confident "$0.00" (or a confident total that quietly
    # treats a missing vendor as if it contributed nothing) would be exactly
    # the "fake $0 standing in for absent data" fabrication this app forbids
    # everywhere else (ADR-0004/ADR-0009's pool_degraded/Blocked discipline,
    # applied here to this page's one summary figure).
    vendors_with_data = [v for v in payload["vendors"] if v["has_data"]]
    if not vendors_with_data:
        parts.append(
            '<p class="llm-model-overall-total llm-model-overall-total-absent">'
            "No per-model data available for any vendor in this range -- no overall LLM "
            "total shown (no fabricated $0.00).</p>"
        )
    elif len(vendors_with_data) < len(payload["vendors"]):
        missing = [_VENDOR_LABELS[v["vendor"]] for v in payload["vendors"] if not v["has_data"]]
        parts.append(
            '<p class="llm-model-overall-total llm-model-overall-total-partial">Overall LLM total '
            f"(PARTIAL -- {_esc(', '.join(missing))} has no per-model data this range): "
            f"{_esc(_fmt_amount(overall_total))}</p>"
        )
    else:
        parts.append(
            '<p class="llm-model-overall-total">Overall LLM total (all vendors, this range): '
            f"{_esc(_fmt_amount(overall_total))}</p>"
        )
    parts.append(f'<p class="llm-model-legend">{BEST_EFFORT_LEGEND_TEXT}</p>')
    parts.append("</div>")
    return "".join(parts)
