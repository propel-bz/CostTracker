"""tasks.md BW-followup (this ticket, pure refactor, zero behavior change):
shared stacked-bar-chart rendering, extracted out of `app/web/org_render.py`'s
`render_daily_stacked_chart_html` so two future pages (not built in this
ticket) can reuse the same server-rendered static-SVG stacked-bar chart for a
different but structurally similar per-period/per-category dataset.

`org_render.render_daily_stacked_chart_html` is now a thin wrapper around
`render_stacked_day_chart_html` below, passing in its own `DAILY_CATEGORIES`/
`CATEGORY_LABELS`/`CATEGORY_COLOR_VAR` as a `series` list of
`(key, label, color_css_var)` tuples and `"cost-type"` as the `data-*`
attribute name -- its rendered output is unchanged, byte-for-byte, by this
extraction (verified against a live page fetch as part of this ticket).

Only the parts of `org_render.py`'s original chart function that were
EXCLUSIVELY used by that one chart moved here: its pixel-layout constants,
its "Blocked day" hatched-placeholder fraction/floor constants, and its
legend-building helper. `STATE_COMPUTED`/`STATE_BLOCKED`/`STATE_NOT_YET_RUN`
and the tiny `_esc`/`fmt_amount` formatting helpers are duplicated here as
literal constants/local helpers rather than imported back from
`org_render.py` -- matching this codebase's own already-established
"duplicated, not imported" convention for small state-vocabulary constants
used by more than one rendering module (see `org_render.py`'s own docstring
note next to its `STATE_COMPUTED` definition, and `costs_api`'s
`LLM_VENDOR_SLICES` docstring note)."""
from __future__ import annotations

import html as _html
from decimal import Decimal
from typing import Dict, List, Sequence, Tuple

# ADR-0007 §2's fixed state vocabulary -- duplicated (not imported) per this
# codebase's established convention noted above.
STATE_COMPUTED = "computed"
STATE_BLOCKED = "blocked"
STATE_NOT_YET_RUN = "not_yet_run"


def _esc(value: object) -> str:
    return _html.escape(str(value)) if value is not None else ""


def fmt_amount(amount) -> str:
    return f"${amount:,.2f}"


# Chart pixel-layout constants (tasks.md W6/BW2, unchanged by this
# extraction -- moved verbatim from `org_render.py`).
_CHART_COL_WIDTH = 70
_CHART_BAR_WIDTH = 40
_CHART_PAD_LEFT = 40
_CHART_PAD_RIGHT = 20
_CHART_PAD_TOP = 10
_CHART_PAD_BOTTOM = 24
_CHART_HEIGHT = 220
_CHART_PLOT_HEIGHT = _CHART_HEIGHT - _CHART_PAD_TOP - _CHART_PAD_BOTTOM

_PLACEHOLDER_FRACTION = Decimal("0.22")
_PLACEHOLDER_FLOOR = Decimal("1")


def _legend_html(series: Sequence[Tuple[str, str, str]]) -> str:
    swatches = "".join(
        f'<span><span class="swatch" style="background:var({color_var})"></span>{_esc(label)}</span>'
        for _key, label, color_var in series
    )
    return (
        f'<div class="legend">{swatches}'
        '<span><span class="swatch hatched"></span>Blocked this day '
        "(placeholder, not a value)</span></div>"
    )


def render_stacked_day_chart_html(
    day_periods: List[str],
    daily: dict,
    *,
    series: Sequence[Tuple[str, str, str]],
    attr_name: str,
    empty_message: str,
) -> str:
    """Generalized stacked-bar-chart renderer, extracted from
    `org_render.render_daily_stacked_chart_html` (BW2 AC2). `series` is an
    ordered list of `(key, label, color_css_var)` tuples -- replacing that
    function's hardcoded `DAILY_CATEGORIES`/`CATEGORY_LABELS`/
    `CATEGORY_COLOR_VAR` lookups. `attr_name` (e.g. `"cost-type"`) replaces
    the literal string used to build `data-{attr_name}="{key}"` attributes.
    `empty_message` is the exact text to render when no series has any
    content for any period in range.

    Total spend by category, stacked, across `day_periods`. A Blocked
    category-day is a visually distinct hatched placeholder, never a
    fabricated $0 and never silently omitted. A Not-yet-run category-day
    contributes NOTHING to that day's stack. Server-rendered static SVG (no
    client-side JS charting), matching this codebase's existing zero-JS-chart
    convention."""
    day_computed_totals: Dict[str, Decimal] = {}
    day_blocked_counts: Dict[str, int] = {}
    any_content = False
    for p in day_periods:
        cells = daily[p]
        computed_total = Decimal("0")
        blocked_count = 0
        for key, _label, _color_var in series:
            state = cells[key]["state"]
            if state == STATE_COMPUTED:
                computed_total += cells[key]["amount_usd"]
                any_content = True
            elif state == STATE_BLOCKED:
                blocked_count += 1
                any_content = True
        day_computed_totals[p] = computed_total
        day_blocked_counts[p] = blocked_count

    if not any_content:
        return f'<p class="chart-empty">{empty_message}</p>'

    overall_max_computed = max(day_computed_totals.values())
    placeholder_value = max(overall_max_computed * _PLACEHOLDER_FRACTION, _PLACEHOLDER_FLOOR)
    scale_totals = [day_computed_totals[p] + day_blocked_counts[p] * placeholder_value for p in day_periods]
    max_scale = max(scale_totals) * Decimal("1.05")
    if max_scale <= 0:
        max_scale = Decimal("1")

    width = _CHART_PAD_LEFT + len(day_periods) * _CHART_COL_WIDTH + _CHART_PAD_RIGHT

    def px(value: Decimal) -> float:
        return float(value / max_scale) * _CHART_PLOT_HEIGHT

    svg = [
        f'<svg class="monthly-chart-svg" width="{width}" height="{_CHART_HEIGHT}">',
        '<defs><pattern id="org-report-hatch" width="6" height="6" patternTransform="rotate(45)" '
        'patternUnits="userSpaceOnUse"><rect width="6" height="6" class="hatch-bg" />'
        '<line x1="0" y1="0" x2="0" y2="6" class="hatch-line" /></pattern></defs>',
    ]
    baseline_y = _CHART_PAD_TOP + _CHART_PLOT_HEIGHT
    for g in range(4):
        gy = _CHART_PAD_TOP + (_CHART_PLOT_HEIGHT * g) / 3
        svg.append(f'<line class="gridline" x1="{_CHART_PAD_LEFT}" x2="{width - _CHART_PAD_RIGHT}" y1="{gy:.1f}" y2="{gy:.1f}" />')
    svg.append(f'<line class="baseline" x1="{_CHART_PAD_LEFT}" x2="{width - _CHART_PAD_RIGHT}" y1="{baseline_y}" y2="{baseline_y}" />')

    for i, p in enumerate(day_periods):
        cx = _CHART_PAD_LEFT + i * _CHART_COL_WIDTH + _CHART_COL_WIDTH / 2
        x0 = cx - _CHART_BAR_WIDTH / 2
        y_cursor = baseline_y
        cells = daily[p]
        for key, label, color_var in series:
            cell = cells[key]
            state = cell["state"]
            if state == STATE_NOT_YET_RUN:
                continue
            if state == STATE_BLOCKED:
                seg_h = max(px(placeholder_value), 1.0)
                reason = cell.get("blocked_reason") or ""
                svg.append(
                    f'<rect class="seg seg-blocked" data-{attr_name}="{key}" data-period="{p}" '
                    f'x="{x0:.1f}" y="{y_cursor - seg_h:.1f}" width="{_CHART_BAR_WIDTH}" height="{seg_h:.1f}" '
                    'fill="url(#org-report-hatch)">'
                    f'<title>{_esc(label)} {p}: Blocked -- {_esc(reason)}</title></rect>'
                )
                y_cursor -= seg_h
            else:
                amount = cell["amount_usd"]
                seg_h = max(px(amount), 0.5) if amount > 0 else 0.0
                is_degraded = bool(cell.get("pool_degraded")) or bool(cell.get("degraded_slices"))
                degraded_cls = " seg-degraded" if is_degraded else ""
                degraded_note = " -- pool degraded" if is_degraded else ""
                svg.append(
                    f'<rect class="seg seg-computed{degraded_cls}" data-{attr_name}="{key}" data-period="{p}" '
                    f'data-pool-degraded="{"true" if is_degraded else "false"}" '
                    f'x="{x0:.1f}" y="{y_cursor - seg_h:.1f}" width="{_CHART_BAR_WIDTH}" height="{seg_h:.1f}" '
                    f'style="fill:var({color_var})">'
                    f'<title>{_esc(label)}: {fmt_amount(amount)}{degraded_note} ({p})</title></rect>'
                )
                y_cursor -= seg_h
        is_current = p == day_periods[-1]
        label_text = f"{_esc(p[5:])}{'*' if is_current else ''}"
        svg.append(
            f'<text class="axis-label" x="{cx:.1f}" y="{_CHART_HEIGHT - 6}" text-anchor="middle">{label_text}</text>'
        )
    svg.append("</svg>")

    table_rows = []
    header_cells = "".join(f'<th class="num">{_esc(label)}</th>' for _key, label, _color_var in series)
    for p in day_periods:
        cells = daily[p]
        row_cells = []
        for key, _label, _color_var in series:
            cell = cells[key]
            if cell["state"] == STATE_COMPUTED:
                row_cells.append(f'<td class="num">{fmt_amount(cell["amount_usd"])}</td>')
            elif cell["state"] == STATE_BLOCKED:
                row_cells.append('<td class="num blocked-cell">Blocked</td>')
            else:
                row_cells.append('<td class="num not-yet-run-cell">Not yet run</td>')
        partial = "*" if day_blocked_counts[p] else ""
        table_rows.append(
            f'<tr><td>{_esc(p)}{"&nbsp;(current)" if p == day_periods[-1] else ""}</td>'
            + "".join(row_cells)
            + f'<td class="num">{fmt_amount(day_computed_totals[p])}{partial}</td></tr>'
        )
    table_html = (
        '<table class="data-table"><thead><tr><th>Day</th>' + header_cells
        + '<th class="num">Total (computed)</th></tr></thead><tbody>'
        + "".join(table_rows) + "</tbody></table>"
    )

    return (
        _legend_html(series)
        + '<div class="chart-card"><div class="scroll-x">' + "".join(svg) + "</div>"
        + '<details class="table-toggle"><summary>View as table</summary>'
        + f'<div class="scroll-x">{table_html}</div></details></div>'
    )
