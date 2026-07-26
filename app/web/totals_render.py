"""tasks.md W5/W13/W14 (pre-existing, month-grain) + tasks.md BW2 (this
ticket) -- Totals view UI (org x category matrix + PoP delta), rebuilt
against BW1's mixed-grain read contract (`app/web/costs_api.py`).

BW2 (specs/003-daily-granularity-and-llm-vendor-split; plan.md C8;
design.md §2/§R4/§R12 -- the ux-designer's KPI/matrix grain-mixing finding):
`costs_api.fetch_costs_response` (BW1, already built) now returns TWO
independent series per org, never one: `daily` (day-keyed, the four
`llm`/`infra_storage`/`infra_shared`/`data_pipeline` categories) and
`vendor_saas` (an ARRAY of per-calendar-month facts). This module renders
BOTH, structurally kept apart, per design.md §2's own resolution:

  - The four day-grain categories get ordinary day columns with a
    day-over-day PoP delta -- the SAME per-cell rendering W5/W13 already
    built, just re-pointed at the day series instead of the month series.
  - `vendor_saas` gets its OWN column, showing one figure PER CALENDAR MONTH
    the selected range touches (never a single blended value, never
    day-split/interpolated -- design.md §2's explicit "OQ-A5" resolution),
    each independently Computed/Blocked/Not-yet-run, with its OWN
    month-over-month delta -- completely independent of the four daily
    categories' day-over-day delta. If more than
    `VENDOR_SAAS_MONTH_COLLAPSE_THRESHOLD` months are touched, the OLDER
    ones collapse behind a `<details>` disclosure (never truncated/dropped)
    -- mirrors `gaps_render.AZURE_DETAIL_COLLAPSE_THRESHOLD`'s existing
    precedent for the same shaped problem (design.md §2's own suggestion).
  - The day-dagger `‡` / month-section-mark `§` glyphs still mark each
    column header by grain, but the standalone prose legend explaining them
    (formerly `_grain_legend_html`) was deliberately removed (explicit
    product decision to de-clutter the header area) -- the glyphs are now
    unexplained inline marks rather than a legend-backed convention.
  - `llm` renders as a two-slice (openai/anthropic) composite, reusing the
    SAME generalized `_vendor_cell_html`/`_vendor_qualifiers` chip machinery
    `vendor_saas`'s 3-slice composite already used (design.md §R12 -- "reuse
    the existing vendor/SaaS composite-cell pattern... generalized to
    {openai, anthropic}"), parameterized by slice order + labels rather than
    hardcoded to `VENDOR_SLICES` (BW2's one non-trivial refactor to this
    module's existing W5/W13 code). One vendor blocked (R12, isolated) falls
    through the SAME "partial sum + named chip" path vendor_saas already
    uses -- not a new code path. Langfuse itself down (R13, both vendor
    slices Blocked) is a DIFFERENT, whole-cell-Blocked case; `costs_api.
    _vendor_composite_cell`'s own generic composite `blocked_reason` text is
    literally hardcoded to say "vendor/SaaS blocked: ..." regardless of
    caller (confirmed by reading that function -- BW2 does not edit
    costs_api.py per this ticket's scope boundary), so it would misleadingly
    read "vendor/SaaS blocked" on the LLM column. `llm_blocked_composite_
    copy` below renders this module's OWN distinguishing copy instead,
    trusting only the real per-slice `blocked_reason` text BC1/BC2/BC4
    already persist (never inventing new backend text) -- see that
    function's docstring for the exact detection rule and design.md's own
    worked R13 example this mirrors ("LLM: blocked -- Langfuse unreachable
    (blocks OpenAI AND Anthropic slices, R13)"). A pre-cutover NULL-vendor-
    slice legacy `llm` row (ADR-0033's grandfathered shape, surfaced by
    costs_api as an explicit `legacy_aggregate` field) renders as its own
    extra note line, never merged into the openai/anthropic sum.
  - R4 (day-to-date / month-to-date dual labeling co-existing on one row):
    the matrix caption states "(day-to-date)" once when `matrix_period` is
    the real current calendar day; independently, each org's OWN `<tr>`
    carries `data-day-to-date` AND each of that same row's Vendor/SaaS
    per-month facts independently carries `data-month-to-date` for the
    current calendar month -- both labels can be present on the SAME row at
    once, correctly scoped to their own cells, never blended into one
    banner (design.md R4).
  - Deviation flagged (not silently done): BW1/BW2's own traceability lists
    R6 (the day-range picker control) under BW1, not BW2 -- but the day-
    range picker UI itself is `render_range_picker_html`, defined in THIS
    file, and BW1 does not touch HTML. Left as `<input type="month">` this
    picker would still technically function (a bare "YYYY-MM" value still
    parses under BW1's relaxed `parse_period_param`), but would make the
    four now-day-grain categories' day columns UNREACHABLE via the UI (only
    ever able to request whole-month-aligned days) -- a real, material gap
    against design.md Cross-cutting §1's resolution. Updated to
    `type="date"` + design.md's own recommended preset shortcuts here as
    part of this ticket, even though it is not literally named in BW2's own
    AC list, because leaving it unfixed would leave the very feature this
    ticket exists to expose unreachable from this page. Flagged explicitly
    for qa-engineer: this is BW2 extending slightly past its literal AC text
    to keep the page functionally coherent, not scope creep into a
    different ticket's territory (no other file/route changed to do this).

Presentation layer only: every figure here still comes from
`costs_api.fetch_costs_response` (now BW1's rewritten shape) -- no new SQL,
no re-derivation of any cell/delta state.
"""
from __future__ import annotations

import html as _html
from datetime import date, timedelta
from decimal import Decimal
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from app.web import theme
from app.web.costs_api import (
    DAY_GRAIN_COST_TYPES,
    LLM_VENDOR_SLICES,
    VENDOR_SLICES,
    VENDOR_USAGE_SLICES,
    current_month_start,
    fmt_period,
)

_CATEGORY_LABELS: Dict[str, str] = {
    "llm": "LLM",
    "infra_storage": "Storage",
    "infra_shared": "Shared Infra",
    "data_pipeline": "Data Pipeline",
    "vendor_saas": "Vendor / SaaS",
    "vendor_usage": "Vendor Usage",
}

_VENDOR_LABELS: Dict[str, str] = {
    "fathom": "Fathom",
    "notion": "Notion",
    "hubspot": "HubSpot",
    "customer_io": "Customer.io",
}

_LLM_VENDOR_LABELS: Dict[str, str] = {
    "openai": "OpenAI",
    "anthropic": "Anthropic",
}

# T4 (ADR-0037): `vendor_usage`'s two slices -- labels for the SAME
# generalized `_vendor_cell_html`/`_vendor_qualifiers` chip machinery
# `llm`/`vendor_saas` already use.
_VENDOR_USAGE_LABELS: Dict[str, str] = {
    "parallel_ai": "Parallel.ai",
    "e2b": "E2B",
}

# ADR-0004 SS2 / ADR-0009's mandated caveat, verbatim -- see module docstring
# AC4 for why this stays byte-identical to W6/W11's own rendering of it.
POOL_DEGRADED_CAVEAT = "pool incomplete -- may overstate"

# Single-slice pooled categories (AC4) -- vendor_saas/llm are deliberately
# excluded: their own pool_degraded handling is per-VENDOR-SLICE (AC3), not a
# single caveat on the whole composite cell.
_SINGLE_SLICE_POOLED_CATEGORIES = ("infra_storage", "infra_shared", "data_pipeline")

# BW2/design.md §2: "if the range touches more than a small, tunable number
# of months... the extra months collapse behind an expandable disclosure" --
# design.md itself recommends 2 (mirroring gaps_render.py's
# AZURE_DETAIL_COLLAPSE_THRESHOLD precedent for the analogous "don't cram N
# figures into one cell" problem there, which uses 3 for a differently-shaped
# list). A distinct, independently-tunable display default -- not read from
# that other constant, since the two problems are only similar in shape, not
# the same tunable.
VENDOR_SAAS_MONTH_COLLAPSE_THRESHOLD = 2

_DAY_GRAIN_GLYPH = "‡"  # ‡ -- a per-day figure (theme.render_state_legend_html's
# own "color AND glyph, never color alone" doctrine, applied to GRAIN here).
_MONTH_GRAIN_GLYPH = "§"  # § -- a per-calendar-month figure, never a daily one.

# Post-BC4 "day hasn't closed yet" provisional-Langfuse-estimate marker (see
# `app.compute.llm_cost`'s own module docstring, section of the same name).
# Duplicated as a literal string here (this module never imports
# `app.compute`, matching `llm_model_render.py`'s own `BEST_EFFORT_METHOD`
# duplication convention) -- `costs_api._llm_cell` copies this exact value
# onto a computed llm slice's own `slices[vendor]["method"]` whenever BC4's
# narrow fallback fired for that (vendor, day).
#
# Deliberately a DIFFERENT glyph from `llm_model_render.BEST_EFFORT_GLYPH`
# ("&asymp;"/"≈") -- these are two categorically different confidence
# caveats, never to be confused at a glance: "≈" means "this vendor's total
# IS the real, reconciled Admin API figure; only its allocation ACROSS
# MODELS is approximate" (R16). "⧗" here means something stronger -- "the
# WHOLE per-org dollar figure for this vendor/day is an unreconciled,
# same-day estimate; there is no real Admin API total for it yet at all."
# An hourglass ("time still running on this figure") rather than "almost
# equal to" (an allocation caveat on an otherwise-final total).
METHOD_LANGFUSE_ESTIMATE_PROVISIONAL = "langfuse_estimate_provisional"
PROVISIONAL_ESTIMATE_GLYPH = "⧗"
PROVISIONAL_ESTIMATE_LEGEND_TEXT = (
    "⧗ = provisional estimate (today only) -- Anthropic's Admin Cost API cannot "
    "report on the current, still-open day, so this figure is derived directly "
    "from Langfuse's own per-session cost estimate instead of a reconciled "
    "Admin API total. This will update automatically once today closes and the "
    "real Admin API total becomes available (tomorrow's recompute-in-place)."
)


def _esc(value: object) -> str:
    return _html.escape(str(value)) if value is not None else ""


def _fmt_amount(amount) -> str:
    return f"${Decimal(amount):,.2f}"


# BW4 (org-name display ticket): shared dual-identifier label, org_render.py
# and app/web/main.py both reuse this SAME function (imported, never
# reimplemented) so the two views can never drift onto two different
# formats for the same org. `org_id` is ALWAYS shown (the real stable
# identifier the rest of the UI/URLs key off of) alongside the human name
# WHEN one is known -- never in place of it. `org_name` is exactly what
# `costs_api.get_org_names` returns for this org_id: None for "never
# synced" and for "synced but nameless" alike (never fabricated) -- both
# fall back to the pre-existing bare "Org {id}" text unchanged, so this is
# purely additive to the already-shipped display, not a behavior change for
# any org this table hasn't caught up with yet.
def org_display_label(org_id: object, org_name: Optional[str]) -> str:
    org_id_str = str(org_id)
    if org_name:
        return f"{org_name} (org {org_id_str})"
    return f"Org {org_id_str}"


# ---------------------------------------------------------------------------
# Non-vendor day-grain cell (infra_storage/infra_shared/data_pipeline).
# Exactly one of the three ADR-0007 states, always rendered explicitly -- no
# branch here can fall through to a blank cell.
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
        amount_html = f'<span class="state computed">{_esc(_fmt_amount(cell["amount_usd"]))}</span>'
        if cell.get("pool_degraded"):
            return (
                amount_html
                + f' <span class="marker pool-degraded-marker" title="{_esc(POOL_DEGRADED_CAVEAT)}">'
                  '&#9888;</span>'
                + f'<p class="caveat pool-degraded">{_esc(POOL_DEGRADED_CAVEAT)}</p>'
            )
        return amount_html
    return f'<span class="state unknown">unrecognized state: {_esc(state)}</span>'


# ---------------------------------------------------------------------------
# Generalized vendor-composite cell (BW2): serves vendor_saas's pre-existing
# 3-slice case AND llm's new 2-slice case with the SAME function, matching
# `costs_api._vendor_composite_cell`'s own generalization (ADR-0033 §1;
# design.md §R12). Never collapses to a single indicator when more than one
# condition is present (ADR-0010).
# ---------------------------------------------------------------------------

def _vendor_qualifiers(cell: dict, slice_order: Sequence[str], labels: Dict[str, str]) -> List[str]:
    """Names EVERY distinct condition and the specific vendor(s)/slice(s) it
    applies to -- iterates `slice_order` (a fixed, caller-supplied order) so
    the qualifier order is stable across requests, never a generic '+N
    blocked' count, never only the worst-case condition. Each qualifier is a
    small colored HTML chip, not plain text -- a blocked slice's chip color
    is the SAME 3-tier severity `app.web.theme.classify_blocked` gives every
    other Blocked cell in this matrix, read from that slice's own
    `blocked_reason` in the composite cell's `slices` sub-dict (never
    re-derived)."""
    qualifiers: List[str] = []
    blocked = set(cell.get("blocked_slices") or [])
    degraded = set(cell.get("degraded_slices") or [])
    not_yet_run = set(cell.get("not_yet_run_slices") or [])
    slices = cell.get("slices") or {}
    # BC4-followup: a Computed slice whose underlying `cost_fact.method` is
    # `langfuse_estimate_provisional` (costs_api._llm_cell's narrow, llm-only
    # surfacing -- never present for vendor_saas's slices) gets its own
    # distinct marker, independent of blocked/degraded/not_yet_run -- it is
    # never any of those three states, it is a Computed figure of a
    # categorically LOWER confidence than a reconciled real-Admin-API total.
    provisional = {
        vendor for vendor in slice_order
        if (slices.get(vendor) or {}).get("method") == METHOD_LANGFUSE_ESTIMATE_PROVISIONAL
    }
    for vendor in slice_order:
        label = labels[vendor]
        if vendor in blocked:
            slice_reason = (slices.get(vendor) or {}).get("blocked_reason")
            _category, cls, _label = theme.classify_blocked(slice_reason, vendor_slice=vendor)
            qualifiers.append(f'<span class="chip pill {cls}">{label} blocked</span>')
        if vendor in degraded:
            qualifiers.append(f'<span class="chip pill warning">{label} degraded</span>')
        if vendor in not_yet_run:
            qualifiers.append(f'<span class="chip pill ghost">{label} not yet run</span>')
        if vendor in provisional:
            qualifiers.append(
                f'<span class="chip pill provisional" title="{_esc(PROVISIONAL_ESTIMATE_LEGEND_TEXT)}">'
                f'{PROVISIONAL_ESTIMATE_GLYPH} {label} provisional estimate</span>'
            )
    return qualifiers


def _vendor_cell_html(
    cell: dict,
    slice_order: Sequence[str],
    labels: Dict[str, str],
    *,
    composite_blocked_copy_fn: Optional[Callable[[dict], Tuple[str, str]]] = None,
) -> str:
    """Renders one vendor-composite cell. `composite_blocked_copy_fn`, when
    given, overrides the WHOLE-CELL-Blocked branch's copy (BW2: llm's own
    R12-vs-R13 distinguishing text, see `llm_blocked_composite_copy` below) --
    `vendor_saas` passes nothing and keeps `costs_api`'s own generic composite
    `blocked_reason` text (accurate for vendor_saas, since that text
    literally says "vendor/SaaS blocked")."""
    state = cell["state"]
    if state == "not_yet_run":
        return '<span class="state not-yet-run">not yet run</span>'
    if state == "blocked":
        if composite_blocked_copy_fn is not None:
            label_text, reason_text = composite_blocked_copy_fn(cell)
            return (
                f'<span class="pill critical" data-blocked-cause="llm-composite">'
                f'{_esc(label_text)}</span> <span class="reason-text">{_esc(reason_text)}</span>'
            )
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


def llm_blocked_composite_copy(cell: dict) -> Tuple[str, str]:
    """BW2 AC3 (design.md §R12/§R13): distinguishing copy for a FULLY-Blocked
    `llm` composite cell -- i.e. NEITHER vendor slice computed this period.
    Returns `(short_label, full_reason_text)`.

    Trusts ONLY the real per-slice `blocked_reason` strings BC1/BC2 (vendor
    Admin API failures, R12) / BC4 (Langfuse/proxy-source failures, R13)
    already persist verbatim on `cost_fact` -- never invents new backend
    text. The one detection rule this applies: `app/compute/llm_cost.py`
    (read this pass) blocks BOTH vendor slices with the textually IDENTICAL
    reason string when Langfuse itself (or the Sonic session->org join) is
    the failure (R13) -- e.g. "LANGFUSE_HOST/... not fully set -- cannot
    compute any vendor's per-org llm proxy share... (R13)" or "Langfuse
    unreachable or query failed for ...". A per-vendor Admin API failure
    (R12) instead produces a reason naming THAT vendor specifically (e.g.
    "openai Admin Cost API unavailable for ..."), which necessarily differs
    between the two vendors even if both happen to be down at once. So:
    "every present slice blocked, all for the textually identical reason" =>
    R13's shared-outage copy (design.md's own worked example: "LLM: blocked
    -- Langfuse unreachable (blocks OpenAI AND Anthropic slices, R13)").
    Anything else (a single blocked slice, or multiple slices blocked for
    DIFFERENT reasons) => R12's isolated-fault copy, naming each vendor's own
    reason distinctly -- never relabeled as a shared outage it isn't."""
    slices = cell.get("slices") or {}
    blocked_reasons = {
        vendor: (slices.get(vendor) or {}).get("blocked_reason")
        for vendor in LLM_VENDOR_SLICES
        if (slices.get(vendor) or {}).get("state") == "blocked"
    }
    not_yet_run_vendors = [
        vendor for vendor in LLM_VENDOR_SLICES
        if (slices.get(vendor) or {}).get("state") == "not_yet_run"
    ]
    distinct_reasons = {r for r in blocked_reasons.values() if r}

    if len(blocked_reasons) == len(LLM_VENDOR_SLICES) and len(distinct_reasons) == 1:
        shared_reason = next(iter(distinct_reasons))
        return (
            "Blocked — proxy-source outage (R13)",
            f"{shared_reason} This is a shared proxy-source outage blocking BOTH the OpenAI "
            "and Anthropic slices at once for this period -- not an isolated single-vendor issue.",
        )

    bits = [f"{_LLM_VENDOR_LABELS[v]}: {r}" for v, r in blocked_reasons.items()]
    if not_yet_run_vendors:
        bits.append(f'{", ".join(_LLM_VENDOR_LABELS[v] for v in not_yet_run_vendors)} not yet run')
    return (
        "Blocked — vendor Admin API issue(s) (R12)",
        "; ".join(bits) or "no per-vendor detail recorded",
    )


def vendor_usage_blocked_composite_copy(cell: dict) -> Tuple[str, str]:
    """T4 (ADR-0037, specs/004-gap-vendor-cost-sources): distinguishing copy
    for a FULLY-Blocked `vendor_usage` composite cell -- i.e. NEITHER
    parallel_ai nor e2b computed this period. Returns `(short_label,
    full_reason_text)`, mirroring `llm_blocked_composite_copy`'s override
    role (the generic `_vendor_composite_cell` `blocked_reason` text is
    literally hardcoded to say "vendor/SaaS blocked: ...", which would
    misleadingly render on this composite exactly as it would on `llm`'s).

    Unlike `llm`'s R12-vs-R13 split, `vendor_usage`'s two slices read from
    two structurally INDEPENDENT Sonic sources (Parallel.ai's `task_step_
    updates`/`tasks` join, E2B's `chat_sessions.sandbox_history`, ADR-0037
    §2) with no shared upstream dependency documented anywhere in plan.md/
    the ADR -- so this function does not attempt a "shared outage" detection
    that has no grounded mechanism behind it (never fabricating a narrative
    design.md/the ADR does not support); it always names each slice's own
    real reason, trusting only the verbatim `blocked_reason` text BC1/BC2-
    style per-slice blocking already persists on `cost_fact`."""
    slices = cell.get("slices") or {}
    blocked_reasons = {
        vendor: (slices.get(vendor) or {}).get("blocked_reason")
        for vendor in VENDOR_USAGE_SLICES
        if (slices.get(vendor) or {}).get("state") == "blocked"
    }
    not_yet_run_vendors = [
        vendor for vendor in VENDOR_USAGE_SLICES
        if (slices.get(vendor) or {}).get("state") == "not_yet_run"
    ]
    bits = [f"{_VENDOR_USAGE_LABELS[v]}: {r}" for v, r in blocked_reasons.items()]
    if not_yet_run_vendors:
        bits.append(f'{", ".join(_VENDOR_USAGE_LABELS[v] for v in not_yet_run_vendors)} not yet run')
    return (
        "Blocked — usage-source issue(s)",
        "; ".join(bits) or "no per-slice detail recorded",
    )


def _legacy_aggregate_note_html(cell: dict) -> str:
    """ADR-0033 Consequences / costs_api's own `_llm_cell` docstring: a
    pre-cutover NULL-vendor-slice `llm` row surfaces as an explicit
    `legacy_aggregate` field alongside the two-slice composite -- rendered
    here as its OWN extra note line, never merged into the openai+anthropic
    sum and never silently dropped."""
    legacy = cell.get("legacy_aggregate")
    if not legacy:
        return ""
    state = legacy["state"]
    if state == "computed":
        detail = _fmt_amount(legacy["amount_usd"])
    elif state == "blocked":
        detail = f'blocked -- {_esc(legacy.get("blocked_reason") or "")}'
    else:
        detail = "not yet run"
    return (
        '<p class="caveat legacy-aggregate" title="A pre-cutover row recorded before the '
        'openai/anthropic vendor split existed for this org/day -- never merged into either '
        f'vendor&#8217;s own figure (ADR-0033).">legacy pre-vendor-split aggregate: {detail}</p>'
    )


def _llm_cell_html(cell: dict) -> str:
    return _vendor_cell_html(
        cell, LLM_VENDOR_SLICES, _LLM_VENDOR_LABELS, composite_blocked_copy_fn=llm_blocked_composite_copy,
    ) + _legacy_aggregate_note_html(cell)


def _vendor_usage_cell_html(cell: dict) -> str:
    """T4 (ADR-0037): `vendor_usage`'s two-slice (parallel_ai/e2b) cell --
    direct mirror of `_llm_cell_html` above minus its llm-only
    `legacy_aggregate` note (`vendor_usage` never has a pre-cutover
    NULL-vendor-slice row; it did not exist before this slice split)."""
    return _vendor_cell_html(
        cell, VENDOR_USAGE_SLICES, _VENDOR_USAGE_LABELS,
        composite_blocked_copy_fn=vendor_usage_blocked_composite_copy,
    )


def _cell_html(cost_type: str, cell: dict) -> str:
    if cost_type == "vendor_saas":
        return _vendor_cell_html(cell, VENDOR_SLICES, _VENDOR_LABELS)
    if cost_type == "llm":
        return _llm_cell_html(cell)
    if cost_type == "vendor_usage":
        return _vendor_usage_cell_html(cell)
    return _non_vendor_cell_html(cell)


# ---------------------------------------------------------------------------
# PoP delta. Renders `_delta_cell`'s (costs_api) own output verbatim; never
# recomputes a numeric value from Blocked/Not-yet-run cells. Grain-agnostic
# by construction (BW2): the SAME function renders the four categories' day-
# over-day delta and vendor_saas's own month-over-month delta.
# ---------------------------------------------------------------------------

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


# ---------------------------------------------------------------------------
# BW2 -- Vendor/SaaS's own per-month column: one figure per calendar month
# the range touches, never blended/interpolated into the four daily
# categories' day columns (design.md §2). Older months (beyond
# VENDOR_SAAS_MONTH_COLLAPSE_THRESHOLD) collapse behind a <details>
# disclosure -- never truncated/dropped (R9's "none silently missing"
# doctrine, applied here to grain instead of blocked cells).
# ---------------------------------------------------------------------------

def _vendor_saas_fact_html(period: str, cell: dict, *, is_month_to_date: bool) -> str:
    label = period + (" (month-to-date)" if is_month_to_date else "")
    value_html = _vendor_cell_html(cell, VENDOR_SLICES, _VENDOR_LABELS)
    return (
        f'<div class="vendor-saas-fact" data-period="{_esc(period)}" '
        f'data-month-to-date="{"true" if is_month_to_date else "false"}">'
        f'<span class="vsaas-period">{_esc(label)}:</span> {value_html}</div>'
    )


def _vendor_saas_column_html(
    org: dict, vendor_saas_periods: Sequence[str], current_month: str,
    vendor_saas_delta_pair: Optional[Tuple[str, str]],
) -> str:
    facts_by_period = {fact["period"]: fact["cell"] for fact in org["vendor_saas"]}
    ordered = list(vendor_saas_periods)
    if len(ordered) > VENDOR_SAAS_MONTH_COLLAPSE_THRESHOLD:
        visible = ordered[-VENDOR_SAAS_MONTH_COLLAPSE_THRESHOLD:]
        hidden = ordered[: len(ordered) - VENDOR_SAAS_MONTH_COLLAPSE_THRESHOLD]
    else:
        visible, hidden = ordered, []

    def _fact(period: str) -> str:
        cell = facts_by_period.get(period, {"state": "not_yet_run"})
        return _vendor_saas_fact_html(period, cell, is_month_to_date=(period == current_month))

    parts = []
    if hidden:
        hidden_html = "".join(_fact(p) for p in hidden)
        parts.append(
            f'<details class="vendor-saas-collapsed"><summary>+{len(hidden)} earlier month(s)</summary>'
            f'{hidden_html}</details>'
        )
    parts.extend(_fact(p) for p in visible)

    delta_cell = _find_vendor_saas_delta(org, vendor_saas_delta_pair)
    if vendor_saas_delta_pair is not None:
        parts.append(f'<div class="vendor-saas-delta">{_delta_html(delta_cell)}</div>')

    return f'<div class="vendor-saas-cell">{"".join(parts)}</div>'


# ---------------------------------------------------------------------------
# Range-total row (frontend-developer addition, 2026-07-23): a genuine SUM
# across every day in the selected [from_period, to_period] range, for each
# of the four day-grain categories -- ADDITIVE to the existing single-day
# "day-to-date" row above (`_org_row_html`), never a replacement for it. Data
# comes from `costs_api.fetch_costs_response`'s new `range_totals` field (see
# that module's `_range_totals_for_org` docstring for the exact honesty
# semantics this renders): a day only contributes to the sum if it was
# genuinely `state='computed'`; any blocked/not-yet-run day in range is
# always named explicitly alongside the sum, never silently dropped.
# ---------------------------------------------------------------------------

def _range_coverage_text(agg: dict) -> str:
    bits = [f'{agg["days_computed"]} of {agg["days_total"]} days computed']
    if agg["days_blocked"]:
        bits.append(f'{agg["days_blocked"]} blocked')
    if agg["days_not_yet_run"]:
        bits.append(f'{agg["days_not_yet_run"]} not yet run')
    return ", ".join(bits)


def _range_single_slice_html(agg: dict) -> str:
    """One of the three single-slice daily categories' range total. Zero
    computed days anywhere in range -> an explicit "no range total
    available" state, NEVER a fabricated $0.00 standing in for "nothing
    computed yet" (ADR-0007's own never-blank-never-$0.00 doctrine, applied
    here to a range instead of a single cell)."""
    if agg["days_computed"] == 0:
        return (
            '<span class="state blocked-range">no range total available</span> '
            f'<span class="reason-text">({_esc(_range_coverage_text(agg))})</span>'
        )
    amount_html = f'<span class="state computed">{_esc(_fmt_amount(agg["amount_usd"]))}</span>'
    partial_pill = (
        ' <span class="pill expected range-partial-pill">partial range total</span>'
        if agg["is_partial"] else ""
    )
    degraded_marker = (
        f' <span class="marker pool-degraded-marker" title="{_esc(POOL_DEGRADED_CAVEAT)}">&#9888;</span>'
        if agg.get("pool_degraded_any") else ""
    )
    return (
        amount_html + partial_pill + degraded_marker
        + f'<p class="caveat range-coverage-note">({_esc(_range_coverage_text(agg))})</p>'
    )


def _range_llm_html(range_llm: dict) -> str:
    """`llm`'s range total: each vendor slice summed and shown
    INDEPENDENTLY (R11/ADR-0033 §1 -- never blended into one number),
    reusing the SAME two-vendor composite structure/labels the single-day
    cell already uses (`_LLM_VENDOR_LABELS`/`LLM_VENDOR_SLICES`). If ANY day
    summed into a vendor's total used the provisional Langfuse-estimate
    fallback (BC8/ADR-0035), that vendor's line notes exactly how many days
    -- never silently blending a same-day estimate into a total that reads
    as fully reconciled."""
    slices = range_llm["slices"]
    any_computed = any(slices[v]["days_computed"] > 0 for v in LLM_VENDOR_SLICES)
    if not any_computed:
        combined = _EMPTY_RANGE_LLM_COVERAGE
        return (
            '<span class="state blocked-range">no range total available</span> '
            f'<span class="reason-text">({_esc(combined)})</span>'
        )

    total_amount = sum((slices[v]["amount_usd"] for v in LLM_VENDOR_SLICES), Decimal("0"))
    any_partial = any(slices[v]["is_partial"] for v in LLM_VENDOR_SLICES)
    amount_html = f'<span class="state computed">{_esc(_fmt_amount(total_amount))}</span>'
    partial_pill = (
        ' <span class="pill expected range-partial-pill">partial range total</span>' if any_partial else ""
    )

    vendor_lines = []
    for vendor in LLM_VENDOR_SLICES:
        agg = slices[vendor]
        label = _LLM_VENDOR_LABELS[vendor]
        provisional_days = sum(
            1 for m in agg["computed_methods"] if m == METHOD_LANGFUSE_ESTIMATE_PROVISIONAL
        )
        provisional_note = ""
        if provisional_days:
            provisional_note = (
                f' <span class="chip pill provisional" title="{_esc(PROVISIONAL_ESTIMATE_LEGEND_TEXT)}">'
                f'{PROVISIONAL_ESTIMATE_GLYPH} includes {provisional_days} day(s) of provisional '
                'estimate</span>'
            )
        vendor_amount = (
            _fmt_amount(agg["amount_usd"]) if agg["days_computed"] else "no range total available"
        )
        vendor_lines.append(
            f'<div class="range-vendor-slice"><span class="vsaas-period">{_esc(label)}:</span> '
            f'{_esc(vendor_amount)}{provisional_note}'
            f'<p class="caveat range-coverage-note">({_esc(_range_coverage_text(agg))})</p></div>'
        )

    return amount_html + partial_pill + "".join(vendor_lines)


_EMPTY_RANGE_LLM_COVERAGE = "no vendor slice computed for any day in range"
_EMPTY_RANGE_VENDOR_USAGE_COVERAGE = "no slice computed for any day in range"


def _range_vendor_usage_html(range_vendor_usage: dict) -> str:
    """T4 (ADR-0037): `vendor_usage`'s range total -- each slice summed and
    shown INDEPENDENTLY (mirrors `_range_llm_html` above exactly, minus that
    function's llm-only provisional-estimate note)."""
    slices = range_vendor_usage["slices"]
    any_computed = any(slices[v]["days_computed"] > 0 for v in VENDOR_USAGE_SLICES)
    if not any_computed:
        return (
            '<span class="state blocked-range">no range total available</span> '
            f'<span class="reason-text">({_esc(_EMPTY_RANGE_VENDOR_USAGE_COVERAGE)})</span>'
        )

    total_amount = sum((slices[v]["amount_usd"] for v in VENDOR_USAGE_SLICES), Decimal("0"))
    any_partial = any(slices[v]["is_partial"] for v in VENDOR_USAGE_SLICES)
    amount_html = f'<span class="state computed">{_esc(_fmt_amount(total_amount))}</span>'
    partial_pill = (
        ' <span class="pill expected range-partial-pill">partial range total</span>' if any_partial else ""
    )

    vendor_lines = []
    for vendor in VENDOR_USAGE_SLICES:
        agg = slices[vendor]
        label = _VENDOR_USAGE_LABELS[vendor]
        vendor_amount = (
            _fmt_amount(agg["amount_usd"]) if agg["days_computed"] else "no range total available"
        )
        vendor_lines.append(
            f'<div class="range-vendor-slice"><span class="vsaas-period">{_esc(label)}:</span> '
            f'{_esc(vendor_amount)}'
            f'<p class="caveat range-coverage-note">({_esc(_range_coverage_text(agg))})</p></div>'
        )

    return amount_html + partial_pill + "".join(vendor_lines)


def _range_total_row_html(org: dict, from_period: str, to_period: str) -> str:
    org_id = org["org_id"]
    range_totals = org.get("range_totals") or {}
    cells_html = []
    for cost_type in DAY_GRAIN_COST_TYPES:
        if cost_type == "llm":
            value_html = _range_llm_html(
                range_totals.get("llm") or {"slices": {v: _EMPTY_RANGE_AGG for v in LLM_VENDOR_SLICES}}
            )
        elif cost_type == "vendor_usage":
            value_html = _range_vendor_usage_html(
                range_totals.get("vendor_usage")
                or {"slices": {v: _EMPTY_RANGE_AGG for v in VENDOR_USAGE_SLICES}}
            )
        else:
            value_html = _range_single_slice_html(range_totals.get(cost_type, _EMPTY_RANGE_AGG))
        cells_html.append(
            f'<td class="totals-cell range-total-cell" data-org-id="{_esc(org_id)}" '
            f'data-cost-type="{cost_type}">{value_html}</td>'
        )
    cells_html.append(
        '<td class="totals-cell vendor-saas-cell-td range-total-cell" '
        f'data-org-id="{_esc(org_id)}" data-cost-type="vendor_saas">'
        '<span class="range-vendor-saas-na">n/a &mdash; Vendor/SaaS is unaffected by this row; '
        "see its own per-calendar-month figures in the row above.</span></td>"
    )
    return (
        f'<tr class="range-total-row" data-org-id="{_esc(org_id)}">'
        '<th scope="row" class="range-total-label">Range total<br>'
        f'<span class="range-total-sub">{_esc(from_period)} &rarr; {_esc(to_period)}</span></th>'
        + "".join(cells_html)
        + "</tr>"
    )


_EMPTY_RANGE_AGG = {
    "days_total": 0, "days_computed": 0, "days_blocked": 0, "days_not_yet_run": 0,
    "amount_usd": Decimal("0"), "is_partial": False, "pool_degraded_any": False,
}


def _org_row_html(
    org: dict,
    matrix_period: str,
    daily_delta_pair: Optional[Tuple[str, str]],
    vendor_saas_periods: Sequence[str],
    current_month: str,
    vendor_saas_delta_pair: Optional[Tuple[str, str]],
    is_day_to_date: bool,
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

    vendor_saas_html = _vendor_saas_column_html(org, vendor_saas_periods, current_month, vendor_saas_delta_pair)
    cells_html.append(
        f'<td class="totals-cell vendor-saas-cell-td" data-org-id="{_esc(org_id)}" '
        f'data-cost-type="vendor_saas">{vendor_saas_html}</td>'
    )

    return (
        f'<tr data-org-id="{_esc(org_id)}" data-day-to-date="{"true" if is_day_to_date else "false"}">'
        f'<th scope="row"><a href="/orgs/{_esc(org_id)}">{_esc(org_label)}</a></th>'
        + "".join(cells_html)
        + "</tr>"
    )


# ---------------------------------------------------------------------------
# tasks.md W13/W14/BW2 -- scoped, theme-token-driven CSS for this page only.
# Every color reference here is one of `app.web.theme.THEME_TOKENS_CSS`'s
# shared custom properties (dark by default, `[data-theme="light"]`-
# overridable) -- no color is hardcoded outside that one shared module. No
# screen-size-driven rule and no OS/browser color-scheme auto-detection rule
# appears anywhere below (W4 AC3 / W14 AC1 -- grep this file to confirm).
# ---------------------------------------------------------------------------

_TOTALS_STYLE_HTML = """<style>
.totals-report { color:var(--ink); font-size:14px; }
.totals-report * { box-sizing:border-box; }
.totals-report .totals-range-picker { display:flex; flex-wrap:wrap; gap:14px; align-items:flex-end;
  margin-bottom:8px; font-size:13px; }
.totals-report .totals-range-picker label { display:flex; flex-direction:column; gap:4px;
  color:var(--ink-2); font-size:12px; }
.totals-report .totals-range-picker input[type="date"] { background:var(--surface); color:var(--ink);
  border:1px solid var(--border); border-radius:6px; padding:5px 8px; font:inherit; }
.totals-report .totals-range-picker button { background:var(--ink); color:var(--page); border:0;
  border-radius:6px; padding:7px 14px; font:inherit; font-weight:600; cursor:pointer; }
.totals-report .totals-range-presets { display:flex; flex-wrap:wrap; gap:8px; margin:0 0 14px; }
.totals-report .preset-link { font-size:11.5px; color:var(--ink-2); background:var(--surface-2);
  border:1px solid var(--border); border-radius:999px; padding:3px 10px; text-decoration:none; }
.totals-report .preset-link:hover { color:var(--ink); border-color:var(--accent); }
.totals-report .totals-range-note, .totals-report .totals-delta-note, .totals-report .totals-legend,
.totals-report .grain-legend { color:var(--ink-2); font-size:13px; max-width:88ch; margin:0 0 10px; }
.totals-report .grain-badge { display:inline-flex; align-items:center; justify-content:center;
  font-weight:700; font-family:ui-monospace,"SF Mono",Menlo,Consolas,monospace; color:var(--ink); font-variant-numeric:tabular-nums; }
.totals-report .matrix-period, .totals-report .in-scope-count { color:var(--ink); font-weight:600; }
.totals-report .totals-empty { color:var(--ink-2); font-style:italic; }
.totals-report table.totals-matrix { border-collapse:collapse; width:100%; margin:14px 0 18px;
  font-size:13px; background:var(--surface); border:1px solid var(--border);
  border-radius:var(--radius-card); box-shadow:var(--shadow-card); overflow:hidden; }
.totals-report table.totals-matrix caption { caption-side:top; text-align:left; color:var(--muted);
  font-size:11.5px; text-transform:uppercase; letter-spacing:0.05em; margin-bottom:8px; }
.totals-report table.totals-matrix th, .totals-report table.totals-matrix td { padding:10px 14px;
  border-bottom:1px solid var(--border); text-align:left; vertical-align:top; }
.totals-report table.totals-matrix thead th { color:var(--muted); font-size:11px; text-transform:uppercase;
  letter-spacing:0.04em; font-weight:600; background:var(--surface-2); }
.totals-report table.totals-matrix thead th a.llm-by-model-link { font-size:10.5px;
  text-transform:none; letter-spacing:normal; font-weight:600; margin-left:4px; text-decoration:none; }
.totals-report table.totals-matrix thead th a.llm-by-model-link:hover { text-decoration:underline; }
.totals-report table.totals-matrix tbody tr:last-child td { border-bottom:0; }
.totals-report table.totals-matrix tbody tr:hover td { background:var(--surface-2); }
.totals-report table.totals-matrix th[scope="row"] a { font-weight:600; text-decoration:none;
  color:var(--ink); }
.totals-report table.totals-matrix th[scope="row"] a:hover { text-decoration:underline; }
.totals-report td.totals-cell { font-family:ui-monospace,"SF Mono",Menlo,Consolas,monospace; font-variant-numeric:tabular-nums; }
.totals-report .state.computed { color:var(--ink); font-weight:700; }
.totals-report .state.not-yet-run { color:var(--muted); font-style:italic; font-family:system-ui,sans-serif; }
.totals-report .state.unknown { color:var(--critical); font-family:system-ui,sans-serif; }
.totals-report .reason-text { display:block; font-family:system-ui,sans-serif; color:var(--ink-2);
  font-size:11px; margin-top:3px; max-width:38ch; }
.totals-report .marker.pool-degraded-marker { color:var(--warning); cursor:help; }
.totals-report p.caveat.pool-degraded, .totals-report p.caveat.legacy-aggregate { color:var(--warning);
  font-size:11px; margin:4px 0 0; font-family:system-ui,sans-serif; }
.totals-report .vendor-qualifiers { display:inline-flex; flex-wrap:wrap; gap:4px; margin-top:4px; }
.totals-report .chip.pill { font-size:10px; padding:1px 7px; }
.totals-report .chip.pill.provisional { background:var(--expected-bg); color:var(--expected);
  border:1px dashed var(--expected); cursor:help; }
.totals-report .delta { display:block; margin-top:4px; font-size:11px; font-family:ui-monospace,monospace;
  color:var(--ink-2); font-variant-numeric:tabular-nums; }
.totals-report .delta-blocked, .totals-report .delta-not-yet-run, .totals-report .delta-unavailable {
  color:var(--muted); font-style:italic; }
.totals-report .delta-unknown { color:var(--critical); }
.totals-report .vendor-saas-cell-td { min-width:220px; }
.totals-report .vendor-saas-fact { margin-bottom:6px; }
.totals-report .vendor-saas-fact:last-child { margin-bottom:0; }
.totals-report .vsaas-period { color:var(--ink-2); font-family:system-ui,sans-serif; font-size:11px;
  margin-right:4px; }
.totals-report .vendor-saas-collapsed { margin-bottom:6px; }
.totals-report .vendor-saas-collapsed summary { cursor:pointer; font-size:11px; color:var(--ink-2);
  font-family:system-ui,sans-serif; }
.totals-report .vendor-saas-delta { margin-top:6px; padding-top:6px; border-top:1px dashed var(--border); }
.totals-report tr.range-total-row td, .totals-report tr.range-total-row th { background:var(--surface-2);
  border-top:1px dashed var(--border); }
.totals-report tr.range-total-row:hover td { background:var(--surface-2); }
.totals-report th.range-total-label { font-weight:600; color:var(--ink-2); font-size:11.5px;
  font-family:system-ui,sans-serif; text-transform:none; letter-spacing:normal; }
.totals-report .range-total-sub { display:block; font-weight:400; color:var(--muted); font-size:10.5px;
  margin-top:2px; }
.totals-report .range-total-cell { font-family:ui-monospace,"SF Mono",Menlo,Consolas,monospace;
  font-variant-numeric:tabular-nums; }
.totals-report .range-coverage-note { color:var(--ink-2); font-size:10.5px; margin:3px 0 0;
  font-family:system-ui,sans-serif; }
.totals-report .pill.range-partial-pill { font-size:10px; padding:1px 7px; margin-left:4px; }
.totals-report .state.blocked-range { color:var(--muted); font-style:italic; font-family:system-ui,sans-serif; }
.totals-report .range-vendor-slice { margin-top:6px; }
.totals-report .range-vendor-slice:first-of-type { margin-top:4px; }
.totals-report .range-vendor-saas-na { color:var(--muted); font-style:italic; font-size:11px;
  font-family:system-ui,sans-serif; }
</style>"""


# ---------------------------------------------------------------------------
# AC1 -- day-level range picker + the matrix itself.
# ---------------------------------------------------------------------------

def _range_presets_html() -> str:
    """design.md Cross-cutting §1: "recommend (not required) a small set of
    preset shortcuts... since a FinOps viewer picking exact dates by hand
    every visit is real, avoidable friction a month picker didn't have."""
    today = date.today()
    presets = [
        ("Today", today, today),
        ("Yesterday", today - timedelta(days=1), today - timedelta(days=1)),
        ("Last 7 days", today - timedelta(days=6), today),
        ("Last 30 days", today - timedelta(days=29), today),
        ("This month (so far)", current_month_start(today), today),
    ]
    return "".join(
        f'<a class="preset-link" href="/totals?from_period={f.isoformat()}&to_period={t.isoformat()}">'
        f"{_esc(label)}</a>"
        for label, f, t in presets
    )


def render_range_picker_html(from_period: str, to_period: str) -> str:
    """Day-level (HTML5 `<input type="date">`, design.md Cross-cutting §1 --
    "replace the month picker with a from/to day-range picker") range
    picker, a plain GET form back to `/totals`. A single day is simply
    `from == to` -- no separate "single day" vs "range" mode."""
    return (
        '<form method="get" action="/totals" class="totals-range-picker">'
        f'<label>From <input type="date" name="from_period" value="{_esc(from_period)}"></label> '
        f'<label>To <input type="date" name="to_period" value="{_esc(to_period)}"></label> '
        '<button type="submit">Update range</button>'
        "</form>"
        f'<div class="totals-range-presets">{_range_presets_html()}</div>'
    )


def render_range_error_html(detail: str) -> str:
    """AC1 / ADR-0020 SS3 (BW1-extended to day grain): an invalid range never
    renders a blank or silently-empty matrix -- the shell still carries the
    persistent chrome and this explicit error, matching the API's `400`
    rather than fabricating a `200` with nothing in it.

    tasks.md W14: this function's output is shared by THREE routes
    (`/totals`, `/orgs/{org_id}`, `/unattributed`). The shared token palette
    is now injected once, globally, by `main._shell_html` (Ticket 2), so this
    function styles only its own banner with an inline `style=`, relying on
    the tokens already being in scope by the time this HTML is placed inside
    the shell."""
    return (
        '<p class="totals-range-error" style="background:var(--critical-bg);'
          "color:var(--critical);border:1px solid var(--critical);border-radius:8px;"
          'padding:10px 14px;max-width:70ch;">Invalid date range: '
        f"{_esc(detail)} (from_period/to_period must be valid calendar days "
        "-- YYYY-MM-DD, or YYYY-MM for a whole month -- with from_period on "
        "or before to_period, within retained history. The four daily "
        "categories resolve day-by-day; Vendor/SaaS independently resolves "
        "every calendar month the range touches -- ADR-0020/ADR-0031.)</p>"
    )


def build_totals_payload(raw: dict) -> dict:
    """BW2: presentation-only annotation on top of the SAME `fetch_costs_
    response` output (BW1's rewritten shape) `/api/costs` returns (R18
    parity). Adds `matrix_period` (the latest day in the selected range --
    always `to_period`, generalized from the pre-BW1 month-grain version),
    `matrix_period_is_day_to_date` (day-grain analogue of the pre-BW1
    `matrix_period_is_month_to_date`), `daily_delta_period_pair` / `vendor_
    saas_delta_period_pair` (the two INDEPENDENT most-recent-adjacent-pair
    lookups the day columns and the Vendor/SaaS column each read their own
    delta from), and `current_vendor_saas_month` (today's real calendar
    month, for the per-fact "(month-to-date)" label -- R4). Changes NOTHING
    about which rows/periods/cells `costs_api` already selected -- `raw` is
    spread through unmodified."""
    day_periods = raw["day_periods"]
    vendor_saas_periods = raw["vendor_saas_periods"]
    matrix_period = raw["to_period"]
    daily_delta_period_pair = (day_periods[-2], day_periods[-1]) if len(day_periods) >= 2 else None
    vendor_saas_delta_period_pair = (
        (vendor_saas_periods[-2], vendor_saas_periods[-1]) if len(vendor_saas_periods) >= 2 else None
    )
    is_day_to_date = matrix_period == fmt_period(date.today(), "day")
    current_vendor_saas_month = fmt_period(current_month_start())
    return {
        **raw,
        "matrix_period": matrix_period,
        "matrix_period_is_day_to_date": is_day_to_date,
        "daily_delta_period_pair": daily_delta_period_pair,
        "vendor_saas_delta_period_pair": vendor_saas_delta_period_pair,
        "current_vendor_saas_month": current_vendor_saas_month,
        "in_scope_org_count": len(raw["orgs"]),
    }


def render_totals_body_html(payload: dict) -> str:
    from_period = payload["from_period"]
    to_period = payload["to_period"]
    matrix_period = payload["matrix_period"]
    is_day_to_date = payload["matrix_period_is_day_to_date"]
    daily_delta_pair = payload["daily_delta_period_pair"]
    vendor_saas_delta_pair = payload["vendor_saas_delta_period_pair"]
    vendor_saas_periods = payload["vendor_saas_periods"]
    current_vendor_saas_month = payload["current_vendor_saas_month"]
    orgs = payload["orgs"]

    matrix_period_label = matrix_period + (" (day-to-date)" if is_day_to_date else "")

    parts = [_TOTALS_STYLE_HTML, '<div class="totals-report">']
    parts.append(theme.render_state_legend_html())
    parts.append(render_range_picker_html(from_period, to_period))

    if not orgs:
        parts.append(
            '<p class="totals-empty">No in-scope org has any data yet for '
            "this range -- once a run completes, this grid populates from "
            "the same data GET /api/costs returns (no separate org "
            "registry maintained here).</p>"
        )
        parts.append("</div>")
        return "".join(parts)

    def _category_header_html(ct: str) -> str:
        label_html = f"{_esc(_CATEGORY_LABELS[ct])} {_DAY_GRAIN_GLYPH}"
        if ct != "llm":
            return f"<th>{label_html}</th>"
        # BW3 (design.md §4): a compact discoverability link from the LLM
        # column to the new dashboard-wide (never per-org) per-model
        # breakdown view -- design.md §4's own recommendation ("a compact
        # link/expandable summary from the Totals view's LLM column... is
        # recommended for discoverability, pointing to the same
        # dashboard-wide page"). Carries the SAME from_period/to_period this
        # matrix is already showing, so the linked page opens on the exact
        # range a viewer was just looking at, not a re-defaulted one.
        by_model_href = f"/llm-models?from_period={_esc(from_period)}&to_period={_esc(to_period)}"
        return (
            f'<th>{label_html} '
            f'<a class="llm-by-model-link" href="{by_model_href}">&#9656; by model</a></th>'
        )

    header_cells = "".join(_category_header_html(ct) for ct in DAY_GRAIN_COST_TYPES)
    header_cells += f'<th>{_esc(_CATEGORY_LABELS["vendor_saas"])} {_MONTH_GRAIN_GLYPH}</th>'
    rows_html = "".join(
        _org_row_html(
            org, matrix_period, daily_delta_pair, vendor_saas_periods,
            current_vendor_saas_month, vendor_saas_delta_pair, is_day_to_date,
        )
        + _range_total_row_html(org, from_period, to_period)
        for org in orgs
    )
    parts.append(
        '<table class="totals-matrix">'
        f"<caption>Totals for {_esc(matrix_period_label)} (four daily categories) &middot; "
        "Vendor/SaaS shown per calendar month, separately (never day-split) &middot; each org's second "
        f"row is its Range total, {_esc(from_period)}&ndash;{_esc(to_period)}</caption>"
        f"<thead><tr><th>Org</th>{header_cells}</tr></thead>"
        f"<tbody>{rows_html}</tbody></table>"
    )
    parts.append("</div>")
    return "".join(parts)
