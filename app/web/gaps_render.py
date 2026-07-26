"""tasks.md W7 -- Cost-gaps view UI + R16 honesty copy + pool_degraded surfacing.

Presentation layer only: every acceptance criterion here reads its data from
`app.web.costs_api.fetch_gaps_response` (tasks.md W2, already built and
independently QA-verified PASS against W2's own R9 test -- "every currently
blocked cell listed, grouped by blocked_reason, none silently missing"; see
tasks.md W2's PASS entry). This module issues NO new SQL and re-derives
NOTHING from `cost_fact` directly -- `app/web/main.py`'s `/gaps` route is the
only caller, and it is required to keep calling `fetch_gaps_response` for
its data (see that route for the wiring). This module only classifies and
renders the SAME rows that function already returns.

Why a classification layer at all (W7 AC3/AC4/AC5):
W2's grouping is a single flat list of `{reason: ..., entries: [...]}`
groups, grouped on the EXACT `blocked_reason` string. That is already
correct and sufficient for W2's own R9 test, but several distinct-by-cause
reasons happen to embed a per-org id inline (e.g. HubSpot's ADR-0013
upstream-coupling reason -- see `app.compute.vendor_saas._compute_pool`'s
per-unmeasurable-org loop), so a literal-string group can be as small as one
row -- correct, but NOT legible as "this is the same underlying cause as
those other rows" to a human scanning the page. This module adds a SECOND,
presentation-only grouping layer on top (by `category`, never altering the
underlying reason-grouped data or which rows were selected): every
reason-group W2 already built is bucketed into exactly one of a small, fixed
vocabulary of human-legible causes (AC4/AC5), and `pool_degraded` entries
are rendered in a section that is both visually (inline style, distinct
color) and structurally (a separate `<section>`, separate heading, never
merged into the same list) distinct from genuinely Blocked entries (AC3) --
a degraded cell IS Computed, with a caveat; conflating it with Blocked would
misrepresent both (ADR-0004/0009).

The classification below is a keyword match against the FIXED set of
`blocked_reason` strings the compute layer emits today
(`app/compute/{llm_cost,storage_shared_infra,data_pipeline,vendor_saas}.py`,
all independently QA-verified PASS -- tasks.md C2-C5). It is deliberately
NOT a claim of exhaustive coverage of every conceivable future reason
string; an unrecognized reason falls into the honest `other` bucket (never
silently dropped, never mislabeled as expected-and-honest) rather than
guessing. See this ticket's completion report for the exact reason-string
survey this was built against.
"""
from __future__ import annotations

import html as _html
import re
from dataclasses import dataclass
from typing import Dict, List, Optional

# NOTE: `app.web.theme` is intentionally NOT imported at module level here --
# `theme.py` itself imports FROM this module (`classify_blocked_reason`,
# `CATEGORY_LABELS`, etc. -- see theme.py's own module docstring), so a
# top-level `from app.web import theme` here would be a genuine import
# cycle (whichever module is imported first would see the other only
# partially initialized, before its own module-level constants are
# defined). `render_gaps_body` below imports `theme` lazily, INSIDE the
# function, which is safe because by the time any route actually calls it
# both modules have already finished loading.

# ---------------------------------------------------------------------------
# AC4/AC5: the fixed, human-legible cause vocabulary. Order matters -- it is
# both the priority order `classify_blocked_reason` checks in AND the
# on-page/JSON section order (most-actionable-first: a genuine error is
# surfaced before the expected/honest waiting states, so AC5's "never
# misapplied to a genuine error" reads correctly even skimming top-down).
# ---------------------------------------------------------------------------

CATEGORY_SOURCE_ERROR = "source_error"
CATEGORY_UPSTREAM_COUPLING = "upstream_coupling"
CATEGORY_AWAITING_DATA = "awaiting_data"
# 2026-07 split (standalone follow-up ticket): CATEGORY_DATA_INTEGRITY_GAP
# used to cover two genuinely different live conditions under one label --
# a live, read-only investigation against Sonic's production Postgres this
# session confirmed both are real and distinct (orgs 54/57/58 have ZERO
# tables in their warehouse-schema namespace; orgs 56/60/63/64/599 have a
# real, substantially-populated schema that is simply missing the one
# `reporting_ingestion_runs` tracking table). Replaced by the two constants
# below rather than kept as one parent label, so both `/gaps` and every
# per-cell `.pill` (via `theme.classify_blocked`, which reads
# `CATEGORY_LABELS` verbatim) say which of the two it actually is, instead
# of a single "mapping gap" label papering over the difference.
CATEGORY_NO_WAREHOUSE_SCHEMA = "no_warehouse_schema"
CATEGORY_MISSING_EXPECTED_TABLE = "missing_expected_table"
CATEGORY_MISSING_INPUT_DATA = "missing_input_data"
CATEGORY_OTHER = "other"

CATEGORY_ORDER = [
    CATEGORY_SOURCE_ERROR,
    CATEGORY_UPSTREAM_COUPLING,
    CATEGORY_AWAITING_DATA,
    CATEGORY_NO_WAREHOUSE_SCHEMA,
    CATEGORY_MISSING_EXPECTED_TABLE,
    CATEGORY_MISSING_INPUT_DATA,
    CATEGORY_OTHER,
]

CATEGORY_LABELS: Dict[str, str] = {
    CATEGORY_SOURCE_ERROR: "Source / API error",
    CATEGORY_UPSTREAM_COUPLING: "Awaiting upstream categories (HubSpot, ADR-0013)",
    CATEGORY_AWAITING_DATA: "Awaiting monthly bill entry (expected)",
    CATEGORY_NO_WAREHOUSE_SCHEMA: "Org has no warehouse schema provisioned",
    CATEGORY_MISSING_EXPECTED_TABLE: "Warehouse schema exists, missing an expected table",
    CATEGORY_MISSING_INPUT_DATA: "Missing input data for this org",
    CATEGORY_OTHER: "Other blocked cause",
}

# AC5: the source_error description is deliberately the only one of the six
# that never uses "expected"/"honest" framing -- that framing (R16, AC2) is
# reserved for the causes it actually applies to, so it can never be
# misapplied to a genuine error condition.
CATEGORY_DESCRIPTIONS: Dict[str, str] = {
    CATEGORY_SOURCE_ERROR: (
        "A vendor or database call genuinely failed or was unreachable this run "
        "(a Fathom/Notion/Langfuse/Azure API error, or a missing credential). "
        "This is a REAL ERROR condition, not one of the expected/honest waiting "
        "states described above -- it should be investigated, not dismissed as "
        "launch noise."
    ),
    CATEGORY_UPSTREAM_COUPLING: (
        "HubSpot's spend-share cost depends on this org's four non-vendor "
        "categories (LLM, storage, shared-infra, data-pipeline) being computed "
        "first (ADR-0013). Until those land for this org/period, HubSpot stays "
        "correctly Blocked here -- expected and honest, not a real data gap."
    ),
    CATEGORY_AWAITING_DATA: (
        "No manual monthly total has been entered yet for this category/vendor/"
        "period. Expected and honest, not a system error -- the cell flips to "
        "Computed once the bill is entered and a run targets that month."
    ),
    CATEGORY_NO_WAREHOUSE_SCHEMA: (
        "This org has no warehouse-schema mapping yet, or `org_warehouse_map` "
        "has verified that no schema exists for it at all -- there is no "
        "namespace to query, so this is excluded from the denominator rather "
        "than counted as a fabricated zero. Expected and honest for an org "
        "that hasn't been provisioned a warehouse yet, not a system error."
    ),
    CATEGORY_MISSING_EXPECTED_TABLE: (
        "This org's warehouse schema exists and is genuinely populated, but "
        "one specific expected tracking table is absent from it -- excluded "
        "from the denominator rather than counted as a fabricated zero. This "
        "is NOT the same condition as having no schema at all: the rest of "
        "the schema's data is real, only this one table is missing."
    ),
    CATEGORY_MISSING_INPUT_DATA: (
        "The per-org fetch for this vendor did not return usable data this "
        "period; isolated to this org -- the rest of the run is unaffected."
    ),
    CATEGORY_OTHER: "See the reason text for detail; not yet classified into a named cause.",
}

# Matches the generic "no <vendor> <metric> data for org <id> in <period>"
# shape `app.compute.vendor_saas._compute_pool` emits for a per-org
# unmeasurable input (Fathom/Notion). Checked AFTER the HubSpot-specific
# upstream-coupling match below, which takes the *same* literal shape for
# HubSpot but means something different (ADR-0013), not this bucket.
_MISSING_INPUT_RE = re.compile(r"^no \S+ [\w-]+ data for org \S+ in ", re.IGNORECASE)

# Matches the manual-total presence-gate's "no <table> entered for
# vendor_saas (<slice>) / <period>" reason shape WITHOUT naming that table
# (tasks.md V2 AC3 forbids `app/web/*.py` referencing it by name) -- the
# `vendor_saas` anchor is specific enough that this never matches an
# unrelated reason (see the classifier's own reason-string survey in this
# ticket's completion report).
_MISSING_BILL_RE = re.compile(r"^no \S+ entered for vendor_saas", re.IGNORECASE)


def classify_blocked_reason(reason: Optional[str], *, vendor_slice: Optional[str] = None) -> str:
    """AC4/AC5: bucket one `blocked_reason` string into the fixed cause
    vocabulary above. Order is significant -- see module docstring."""
    r = reason or ""
    rl = r.lower()

    # AC4 / ADR-0013: ONLY the specific HubSpot upstream-coupling shape
    # `app.compute.vendor_saas.compute_hubspot_slice` emits (its
    # `proxy_metric="already_allocated_spend_usd"`) -- never every HubSpot
    # blocked reason. A HubSpot cell can ALSO be blocked on a plain missing
    # bill (`app.compute.manual_totals.resolve_category_total`'s "no ...
    # entered for vendor_saas (hubspot) / ..." presence-gate reason, matched
    # below by `_MISSING_BILL_RE` -- NOT by the table name it mentions;
    # tasks.md V2 AC3 forbids `app/web/*.py` naming that table at all), which
    # is the ordinary `awaiting_data` cause, not this one -- the two must not
    # be conflated.
    if vendor_slice == "hubspot" and "already_allocated_spend_usd" in rl:
        return CATEGORY_UPSTREAM_COUPLING

    if any(k in rl for k in ("api error", "unreachable", "query failed", "read failed")):
        return CATEGORY_SOURCE_ERROR
    if "not set" in rl or "not fully set" in rl:
        return CATEGORY_SOURCE_ERROR

    if (
        _MISSING_BILL_RE.search(r)
        or "monthly total not supplied" in rl
        or "monthly pipeline total not supplied" in rl
    ):
        return CATEGORY_AWAITING_DATA

    # Case (b) first, and specifically: the ONLY compute-layer reason shape
    # that says a table "does not exist" is `data_pipeline.py`'s
    # `IngestionTableAbsent` catch for `reporting_ingestion_runs` -- a
    # populated schema missing one expected table (verified live against
    # orgs 56/60/63/64/599, each with real, substantial data in other
    # tables). Checked BEFORE the no-schema-at-all match below because a
    # false match here would wrongly claim a real, populated schema doesn't
    # exist at all.
    if "does not exist" in rl:
        return CATEGORY_MISSING_EXPECTED_TABLE

    # Case (a): no `org_warehouse_map` row yet (not yet verified) OR a
    # verified "no warehouse schema" state -- either way there is no schema
    # namespace to query at all (verified live against orgs 54/57/58, each
    # with zero tables in their warehouse-schema namespace).
    if "org_warehouse_map" in rl or "warehouse schema" in rl:
        return CATEGORY_NO_WAREHOUSE_SCHEMA

    if _MISSING_INPUT_RE.search(r):
        return CATEGORY_MISSING_INPUT_DATA

    return CATEGORY_OTHER


# ---------------------------------------------------------------------------
# AC2: the literal honesty copy (R16's test = literal presence of this
# string). AC6: the literal positive zero-state copy. AC3: the copy framing
# the degraded section as distinct from Blocked.
# ---------------------------------------------------------------------------

HONESTY_NOTE = (
    "A heavily-populated blocked list at launch is expected and honest -- "
    "not a system error. HubSpot in particular is blocked-heavy until its "
    "upstream categories compute (ADR-0013), and any category awaiting a "
    "manual bill entry stays Blocked, on purpose, until that entry is made."
)

ZERO_STATE_NOTE = (
    "Nothing is currently blocked or degraded -- every in-scope cell for "
    "the current data is either Computed or not yet run."
)

DEGRADED_SECTION_NOTE = (
    "These pools are NOT Blocked -- they are Computed, but on a partial "
    "denominator because at least one sibling org in the same pool is "
    "unmeasurable this period (ADR-0004 'show-but-flag', extended to "
    "Fathom/Notion by ADR-0009). The figure may overstate this org's true "
    "share. This is a distinct condition from Blocked and is never merged "
    "into the list above."
)


# ---------------------------------------------------------------------------
# tasks.md AW1 (specs/002-azure-live-cost-source) -- R5/R6: a SECOND,
# structurally different degraded cause, added alongside (never replacing)
# DEGRADED_SECTION_NOTE above -- see design.md's "Cross-cutting finding"
# section. DEGRADED_SECTION_NOTE's cause is a sibling org's DENOMINATOR
# input being unmeasurable (proxy byte/row share); this one is the bill's
# own NUMERATOR being incomplete (an Azure resource line priced
# 'unavailable') -- an independent, orthogonal fact that can co-occur with
# the first on the same cell. Rendering DEGRADED_SECTION_NOTE verbatim for
# this cause would be factually WRONG: that note says "may overstate"; an
# excluded bill line makes the total, and every org's share of it, too LOW,
# never too high -- design.md flags getting this direction right as its
# single highest-value finding.
# ---------------------------------------------------------------------------

def azure_bill_degraded_note(excluded_count: int) -> str:
    """R5's templated Azure-bill-incomplete caveat. Deliberately the first
    PARAMETRIC caveat string in this module (every constant above never
    varied by count) -- design.md flags this as a real change of kind, not a
    drop-in constant, because R5's own test requires the rendered caveat to
    literally contain the excluded-line count and the word "understate"."""
    plural = "line" if excluded_count == 1 else "lines"
    return (
        f"This bucket's total for this period is Azure-sourced but excluded "
        f"{excluded_count} Azure resource {plural} priced 'unavailable' (see the "
        f"resource list below). The shown total, and every org's share of it, "
        f"may UNDERSTATE real spend -- not overstate it. This is a different "
        f"condition from the pool-incomplete caveat above: the bill itself is "
        f"incomplete, not one org's usage share."
    )


# design.md R6 Open Questions ("Collapse threshold... recommend a small
# fixed number, e.g. 3") -- a tunable display default, not an ADR-settled
# figure, mirroring costs_api.py's own DEFAULT_RANGE_MONTHS precedent.
AZURE_DETAIL_COLLAPSE_THRESHOLD = 3

# Ticket 4: a per-reason-group bullet-list cap, applied inside the
# already-collapsible category `<details>` (mainly matters for
# CATEGORY_SOURCE_ERROR, the one category that defaults open -- see
# `render_gaps_body`'s own comment on that). A tunable display default, not
# an ADR-settled figure, mirroring `AZURE_DETAIL_COLLAPSE_THRESHOLD` above.
SOURCE_ERROR_GROUP_COLLAPSE_THRESHOLD = 10

# Ticket 4: caps how many Azure-detail groups (`_azure_detail_group_html`)
# can default OPEN simultaneously -- a group individually eligible to be
# open (per `_azure_group_defaults_collapsed`) still renders open until this
# many have already been rendered open, then every subsequent otherwise-open
# group is forced closed instead. A tunable display default, not an
# ADR-settled figure, mirroring `AZURE_DETAIL_COLLAPSE_THRESHOLD` above.
AZURE_DETAIL_OPEN_GROUP_CAP = 3

# design.md R6 "Edge -- Databricks volume": a permanently-unavailable-by-
# design line (Databricks' own note text says exactly this -- see
# poc_azure_cost_usage.py::fetch_databricks_dbu_usage) should default to
# collapsed even when the group is small, so a viewer doesn't mistake a
# permanent, every-period fixture for a live incident to chase. Keyed off
# the NOTE text (not the resource name), so this generalizes to any future
# by-design-unavailable line, not just Databricks specifically -- a
# judgment call, flagged as such (design.md leaves this distinction to the
# `note` text, not a dedicated field).
#
# qa-engineer finding (post-implementation review): a plain substring check
# for "expected" also matches "unexpected"/"unexpectedly" -- a genuinely
# live, transient incident note (e.g. "priced unexpectedly -- investigate")
# would false-positive into "permanent, by-design" and wrongly default-
# collapse. Fixed with a word-boundary regex so only the standalone word
# "expected" (not as a suffix of "unexpected") matches -- see
# tests/test_gaps_view.py::AzureDetailRenderTests::
# test_note_containing_unexpectedly_does_not_false_positive_as_by_design.
_PERMANENT_BY_DESIGN_RE = re.compile(r"\bexpected\b", re.IGNORECASE)


def _azure_group_defaults_collapsed(lines: List[dict]) -> bool:
    if len(lines) > AZURE_DETAIL_COLLAPSE_THRESHOLD:
        return True
    return bool(lines) and all(
        _PERMANENT_BY_DESIGN_RE.search(line.get("note") or "") for line in lines
    )


def _esc(value: object) -> str:
    return _html.escape(str(value)) if value is not None else ""


def _entry_label(entry: dict) -> str:
    bits = [f"org {_esc(entry['org_id'])}", _esc(entry["cost_type"])]
    if entry.get("vendor_slice"):
        bits.append(_esc(entry["vendor_slice"]))
    bits.append(_esc(entry["period"]))
    return " &middot; ".join(bits)


@dataclass(frozen=True)
class _ReasonGroup:
    reason: Optional[str]
    count: int
    entries: List[dict]
    category: str


def _azure_detail_line_label(line: dict) -> str:
    """AW1 AC2 (R6): resource name, resource group, and note -- the three
    fields the ticket's own test names, plus `category` for context. design.md
    R6 States "Error" case: an upstream-missing `note` renders an explicit
    placeholder, never a silently-empty cell."""
    resource_name = _esc(line.get("resource_name") or "(unnamed resource)")
    resource_group = _esc(line.get("resource_group") or "(no resource group recorded)")
    category = _esc(line.get("category") or "")
    note = _esc(line["note"]) if line.get("note") else "no note recorded"
    category_bit = f" &mdash; {category}" if category else ""
    return f"<strong>{resource_name}</strong> ({resource_group}){category_bit}: {note}"


def _azure_detail_group_html(group: dict, *, force_collapsed: bool = False) -> str:
    """One `(cost_type, period)` group's disclosure -- design.md R6's
    recommended rendering: a `<details>/<summary>` nested under the Degraded
    section, collapsed by default per `_azure_group_defaults_collapsed`,
    every affected line listed in full (never truncated, never "and N
    more" -- R6's own "none silently missing" standard, same discipline as
    the Blocked section's `_ReasonGroup` rendering above).

    Ticket 4: `force_collapsed` is applied ON TOP of (never in place of)
    `_azure_group_defaults_collapsed`'s own verdict -- the caller (see
    `render_gaps_body`) sets it once the running count of already-open
    groups reaches `AZURE_DETAIL_OPEN_GROUP_CAP`, so a group that was
    already going to collapse on its own merits is unaffected either way."""
    cost_type = _esc(group["cost_type"])
    period = _esc(group["period"])
    count = group["excluded_line_count"]
    lines = group["lines"]
    note = group.get("degraded_note") or azure_bill_degraded_note(count)
    open_attr = "" if (_azure_group_defaults_collapsed(lines) or force_collapsed) else " open"
    lines_html = "".join(f"<li>{_azure_detail_line_label(line)}</li>" for line in lines)
    plural = "line" if count == 1 else "lines"
    return (
        f'<div class="gaps-azure-group" data-cost-type="{cost_type}" data-period="{period}">'
        f'<p>{_esc(note)}</p>'
        f'<details class="gaps-azure-lines"{open_attr}>'
        f'<summary>{cost_type} degraded ({period}) -- {count} {plural} excluded</summary>'
        f'<ul>{lines_html}</ul>'
        "</details></div>"
    )


# ---------------------------------------------------------------------------
# Design-refresh pass -- scoped, theme-token-driven CSS for this page only,
# mirroring `totals_render.py`/`org_render.py`/`llm_model_render.py`'s own
# per-page `<style>` convention (one shared token palette, `app.web.theme.
# THEME_STYLE_BLOCKS`, imported once per page). Before this pass, `/gaps` was
# the one already-real (non-stub) view that never imported `theme` at all --
# every color below replaces a previously-hardcoded inline `style="..."`
# attribute in `render_gaps_body`/`_azure_detail_group_html`/
# `_azure_detail_line_label` with the SAME theme tokens the other pages use,
# rather than a second, independently-chosen palette. No screen-size-driven
# rule, no OS/browser color-scheme auto-detection rule (W4 AC3 / W14 AC1,
# unchanged discipline).
# ---------------------------------------------------------------------------

_GAPS_STYLE_HTML = """<style>
.gaps-report { color:var(--ink); font-size:14px; max-width:96ch; }
.gaps-report * { box-sizing:border-box; }
.gaps-honesty-note, .gaps-empty-state { color:var(--ink-2); font-size:13.5px; max-width:88ch;
  background:var(--surface-2); border:1px solid var(--border); border-radius:var(--radius-control); padding:10px 14px;
  margin:0 0 16px; }
.gaps-blocked h3, .gaps-degraded h3 { margin:0 0 10px; }
.gaps-category { background:var(--surface); border:1px solid var(--border); border-radius:var(--radius-card);
  box-shadow:var(--shadow-card); padding:14px 16px; margin:0 0 14px; }
.gaps-category h4 { margin:0 0 4px; font-size:15px; }
.gaps-category-description { color:var(--ink-2); font-size:12.5px; max-width:84ch; margin:0 0 10px; }
.gaps-reason-group { margin:0 0 12px; padding-bottom:10px; border-bottom:1px solid var(--border); }
.gaps-reason-group:last-child { margin-bottom:0; padding-bottom:0; border-bottom:0; }
.gaps-reason-group h5 { display:flex; align-items:center; gap:8px; margin:0 0 6px; font-size:13px;
  font-weight:600; font-family:var(--font-body); }
.gaps-reason-group ul { margin:0; padding-left:20px; color:var(--ink-2); font-size:12.5px; }
.gaps-reason-group li { padding:4px 0; }
.gaps-degraded { border-left:6px solid var(--warning); background:var(--warning-bg); padding:14px 16px;
  border-radius:0 var(--radius-card) var(--radius-card) 0; margin:0 0 16px; box-shadow:var(--shadow-card); }
.gaps-degraded ul { color:var(--ink-2); font-size:12.5px; }
.gaps-azure-detail h4 { margin:0 0 8px; font-size:14px; }
.gaps-azure-group { margin:10px 0; padding:10px 14px; background:var(--surface); border:1px solid var(--border);
  border-radius:var(--radius-card); box-shadow:var(--shadow-card); }
.gaps-azure-group p { margin:0 0 8px; color:var(--ink-2); font-size:12.5px; }
.gaps-azure-lines { cursor:pointer; }
.gaps-azure-lines summary { font-weight:600; color:var(--ink); font-size:12.5px; }
.gaps-azure-lines ul { margin:8px 0 0; padding-left:20px; color:var(--ink-2); font-size:12.5px; }
.gaps-category { padding:0; }
.gaps-category > summary { list-style:none; cursor:pointer; padding:14px 16px; margin:0; border-radius:var(--radius-card);
  display:flex; align-items:center; }
.gaps-category > summary::-webkit-details-marker { display:none; }
.gaps-category > summary::before { content:""; display:inline-block; width:8px; height:8px; margin-right:10px;
  border-right:2px solid var(--ink-2); border-bottom:2px solid var(--ink-2); transform:rotate(-45deg);
  transition:transform 0.15s ease; flex:0 0 auto; }
.gaps-category[open] > summary::before { transform:rotate(45deg); }
.gaps-category > summary:hover { background:var(--surface-2); }
.gaps-category > summary h4 { margin:0; font-size:15px; display:inline; }
.gaps-category > p.gaps-category-description,
.gaps-category > div.gaps-reason-group { padding-left:16px; padding-right:16px; }
.gaps-category > p.gaps-category-description { margin:4px 0 10px; }
.gaps-category > div.gaps-reason-group:last-child { padding-bottom:14px; }
.gaps-degraded-detail { margin:0; }
.gaps-degraded-detail > summary { list-style:none; cursor:pointer; padding:0; margin:0 0 10px;
  display:flex; align-items:center; }
.gaps-degraded-detail > summary::-webkit-details-marker { display:none; }
.gaps-degraded-detail > summary::before { content:""; display:inline-block; width:8px; height:8px; margin-right:10px;
  border-right:2px solid var(--ink-2); border-bottom:2px solid var(--ink-2); transform:rotate(-45deg);
  transition:transform 0.15s ease; flex:0 0 auto; }
.gaps-degraded-detail[open] > summary::before { transform:rotate(45deg); }
.gaps-degraded-detail > summary h3 { margin:0; display:inline; }
.gaps-reason-group-lines { margin:0; }
.gaps-reason-group-lines > summary { list-style:none; cursor:pointer; padding:0; margin:0 0 6px;
  display:flex; align-items:center; }
.gaps-reason-group-lines > summary::-webkit-details-marker { display:none; }
.gaps-reason-group-lines > summary::before { content:""; display:inline-block; width:8px; height:8px; margin-right:10px;
  border-right:2px solid var(--ink-2); border-bottom:2px solid var(--ink-2); transform:rotate(-45deg);
  transition:transform 0.15s ease; flex:0 0 auto; }
.gaps-reason-group-lines[open] > summary::before { transform:rotate(45deg); }
.gaps-reason-group-lines > summary:hover { background:var(--surface-2); }
.gaps-reason-group-lines > summary h5 { margin:0; display:inline-flex; align-items:center; gap:8px; }
</style>"""


def _classified_groups(blocked_by_reason: List[dict]) -> List[_ReasonGroup]:
    groups = []
    for group in blocked_by_reason:
        entries = group["entries"]
        vendor_slice = entries[0].get("vendor_slice") if entries else None
        category = classify_blocked_reason(group["reason"], vendor_slice=vendor_slice)
        groups.append(
            _ReasonGroup(reason=group["reason"], count=group["count"], entries=entries, category=category)
        )
    return groups


def build_gaps_payload(raw: dict) -> dict:
    """AC1/AC3/AC4/AC5/AC6, JSON side (R18 parity -- the SAME classification
    the HTML renders is present in the JSON too, never baked into markup
    only). Adds `category`/`category_label` grouping on top of every
    already-built W2 reason-group; changes NOTHING about which rows W2
    selected or how they were grouped -- still exactly `fetch_gaps_response`'s
    own selection, plus this presentation-only annotation. Always re-derived
    from whatever `raw` the caller just fetched (AC7: the caller re-queries
    on every request -- see `app/web/main.py`'s `/gaps` route -- so this
    function never caches or memoizes anything itself)."""
    classified = _classified_groups(raw["blocked_by_reason"])
    by_category: Dict[str, List[dict]] = {c: [] for c in CATEGORY_ORDER}
    for g in classified:
        by_category[g.category].append({"reason": g.reason, "count": g.count, "entries": g.entries})

    categories = []
    for cat in CATEGORY_ORDER:
        cat_groups = by_category[cat]
        if not cat_groups:
            continue
        categories.append(
            {
                "category": cat,
                "label": CATEGORY_LABELS[cat],
                "description": CATEGORY_DESCRIPTIONS[cat],
                "entry_count": sum(g["count"] for g in cat_groups),
                "groups": cat_groups,
            }
        )

    # AW1 (R5/R6, spec 002): the per-(cost_type, period) Azure detail groups,
    # each annotated with its own templated `degraded_note` (R18-style JSON
    # parity -- the same caveat text `render_gaps_body` puts in markup is
    # also a plain field here, never markup-only). `raw.get(...)` defaults to
    # `[]` so a caller that hasn't wired `azure_detail_by_bucket` into `raw`
    # yet (e.g. an older synthetic test fixture) degrades to "no Azure
    # detail" rather than raising a KeyError.
    azure_detail_by_bucket = [
        {
            "cost_type": group["cost_type"],
            "period": group["period"],
            "excluded_line_count": group["excluded_line_count"],
            "degraded_note": azure_bill_degraded_note(group["excluded_line_count"]),
            "lines": group["lines"],
        }
        for group in (raw.get("azure_detail_by_bucket") or [])
    ]

    # AC6, extended: a page with zero Blocked/degraded `cost_fact` rows but
    # >=1 Azure detail group (a defensive edge -- azure_cost_line drifting
    # ahead of cost_fact's own pool_degraded flag would be a real data-layer
    # bug, not something this view should hide) is NOT the positive empty
    # state -- there is something to show.
    is_empty = (
        raw["blocked_count"] == 0
        and raw["pool_degraded_count"] == 0
        and not azure_detail_by_bucket
    )

    return {
        "blocked_count": raw["blocked_count"],
        "pool_degraded_count": raw["pool_degraded_count"],
        "is_empty": is_empty,
        "honesty_note": HONESTY_NOTE,
        "zero_state_note": ZERO_STATE_NOTE if is_empty else None,
        "degraded_section_note": DEGRADED_SECTION_NOTE,
        "blocked_by_category": categories,
        "pool_degraded": raw["pool_degraded"],
        # AW1 AC1: JSON-parity field -- present whether or not any Azure
        # bucket is currently degraded (an empty list, not an absent key).
        "azure_detail_by_bucket": azure_detail_by_bucket,
        # Retained verbatim so a caller relying on W2's original flat shape
        # (e.g. a script consuming `/gaps?format=json` today) still finds it.
        "blocked_by_reason": raw["blocked_by_reason"],
    }


def render_gaps_body(payload: dict) -> str:
    """The `/gaps` page body (wrapped by `app/web/main.py`'s persistent
    shell chrome). AC1: every blocked cell listed, grouped by reason (nested
    inside its category). AC3: `pool_degraded` in a section that is both
    visually (inline style) and structurally (separate `<section>`) distinct
    from Blocked. AC6: a zero-entries page reads as a positive statement,
    never a blank body.

    AW1 (specs/002-azure-live-cost-source, R5/R6): the Degraded section also
    renders, per `(cost_type, period)` Azure-sourced group, a templated
    caveat naming the excluded-line count ("may UNDERSTATE", never
    DEGRADED_SECTION_NOTE's "may overstate" -- a different cause) plus a
    `<details>/<summary>` disclosure listing every excluded resource line
    (name, resource group, category, note) -- see `_azure_detail_group_html`.

    Design-refresh pass: this function's own `_GAPS_STYLE_HTML` styles
    `/gaps` (so it is no longer the one real view rendering as unstyled
    default-browser HTML) -- the shared `app.web.theme.THEME_STYLE_BLOCKS`
    token palette itself is now injected once, globally, by `main.
    _shell_html` (Ticket 2), not re-imported here. Every reason-group header
    also carries a `.pill` (via `theme.classify_blocked`, the SAME
    classifier `totals_render.py`/`org_render.py` already call per-cell --
    re-CALLED here at render time, not re-derived) instead of the previous
    bare bold `<h5>` text, so a Blocked reason's severity reads as
    color+glyph, not a wall of undifferentiated bold headings.
    """
    from app.web import theme  # noqa: PLC0415 -- deferred import, see module-top note

    parts = [
        _GAPS_STYLE_HTML,
        '<div class="gaps-report">',
        '<section id="gaps-honesty-note" class="gaps-honesty-note">'
        f"<p>{_esc(HONESTY_NOTE)}</p></section>",
    ]

    if payload["is_empty"]:
        parts.append(
            '<section id="gaps-empty-state" class="gaps-empty-state">'
            f"<p>{_esc(ZERO_STATE_NOTE)}</p></section></div>"
        )
        return "".join(parts)

    # -- Blocked, grouped by category then by W2's own literal reason text --
    parts.append('<section id="gaps-blocked" class="gaps-blocked">')
    parts.append(f"<h3>Blocked cells ({payload['blocked_count']})</h3>")
    if not payload["blocked_by_category"]:
        parts.append("<p>Nothing is currently Blocked.</p>")
    for cat in payload["blocked_by_category"]:
        # design.md-consistent judgment call (not spelled out verbatim
        # there): 769 flat entries render ~35,000px tall by default -- an
        # unusable wall of scrolling. Each category is now a native
        # `<details>` disclosure so only the genuinely-actionable category
        # (CATEGORY_SOURCE_ERROR -- the one whose own copy calls it a real
        # error, not expected/honest noise) defaults open; every other
        # category (expected/honest per HONESTY_NOTE) defaults collapsed.
        # Additive-only wrap: same class/data-attribute/heading/description
        # text as before, `<details>`/`<summary>` are the only new tags.
        open_attr = " open" if cat["category"] == CATEGORY_SOURCE_ERROR else ""
        parts.append(
            f'<details class="gaps-category gaps-category-{_esc(cat["category"])}" '
            f'data-category="{_esc(cat["category"])}"{open_attr}>'
        )
        parts.append(f"<summary><h4>{_esc(cat['label'])} ({cat['entry_count']})</h4></summary>")
        parts.append(f'<p class="gaps-category-description">{_esc(cat["description"])}</p>')
        for group in cat["groups"]:
            vendor_slice = group["entries"][0].get("vendor_slice") if group["entries"] else None
            _, pill_cls, pill_label = theme.classify_blocked(group["reason"], vendor_slice=vendor_slice)
            # Ticket 4: same collapse-by-count discipline as the Azure-detail
            # groups above (`AZURE_DETAIL_COLLAPSE_THRESHOLD`) applied here to
            # each reason-group's own bullet list -- never a truncation, only
            # a default-collapsed disclosure; every `<li>` entry still renders
            # in full inside the `<details>` body regardless of count.
            group_open_attr = "" if group["count"] > SOURCE_ERROR_GROUP_COLLAPSE_THRESHOLD else " open"
            parts.append('<div class="gaps-reason-group">')
            parts.append(f'<details class="gaps-reason-group-lines"{group_open_attr}>')
            parts.append(
                f'<summary><h5><span class="pill {pill_cls}">{_esc(pill_label)}</span> '
                f"{_esc(group['reason'])} ({group['count']})</h5></summary>"
            )
            parts.append("<ul>")
            for entry in group["entries"]:
                parts.append(f"<li>{_entry_label(entry)}</li>")
            parts.append("</ul></details></div>")
        parts.append("</details>")
    parts.append("</section>")

    # -- Degraded -- AC3: visually AND structurally distinct from Blocked --
    parts.append('<section id="gaps-degraded" class="gaps-degraded">')
    if payload["pool_degraded"]:
        # Same judgment call as the Blocked categories above: hundreds of
        # flat pool_degraded entries render an unusable wall of scrolling.
        # These are explicitly "NOT Blocked" -- lower priority than the
        # Blocked/error content above -- so this disclosure defaults
        # closed, consistent with the page's existing collapse pattern.
        # Additive-only wrap: same class/id/heading/description text as
        # before, `<details>`/`<summary>` are the only new tags.
        parts.append('<details class="gaps-degraded-detail">')
        parts.append(
            f"<summary><h3>Degraded pools ({payload['pool_degraded_count']}) -- NOT Blocked</h3></summary>"
        )
        parts.append(f"<p>{_esc(DEGRADED_SECTION_NOTE)}</p>")
        parts.append("<ul>")
        for entry in payload["pool_degraded"]:
            parts.append(f"<li>{_entry_label(entry)}</li>")
        parts.append("</ul>")
        parts.append("</details>")
    else:
        parts.append(f"<h3>Degraded pools ({payload['pool_degraded_count']}) -- NOT Blocked</h3>")
        parts.append(f"<p>{_esc(DEGRADED_SECTION_NOTE)}</p>")
        parts.append("<p>No pools are currently degraded.</p>")

    # -- AW1 (R5/R6): Azure-sourced-bucket detail, additive to the section
    # above (never replacing DEGRADED_SECTION_NOTE or the flat pool_degraded
    # list) -- same `<section id="gaps-degraded">` container, so it inherits
    # the section's own existing styling (AC3's "reusing the existing
    # degraded-section styling" requirement) rather than introducing a
    # second, differently-styled surface.
    azure_groups = payload.get("azure_detail_by_bucket") or []
    if azure_groups:
        parts.append('<div class="gaps-azure-detail" id="gaps-azure-detail">')
        parts.append('<h4>Azure-sourced bucket detail (R6)</h4>')
        # Ticket 4: cap how many groups can default OPEN simultaneously
        # (`AZURE_DETAIL_OPEN_GROUP_CAP`) -- only increments `open_count` when
        # a group actually rendered open (a group already collapsing on its
        # own merits, per `_azure_group_defaults_collapsed`, never consumes
        # the cap).
        open_count = 0
        for group in azure_groups:
            would_be_open = not _azure_group_defaults_collapsed(group["lines"])
            force_collapsed = would_be_open and open_count >= AZURE_DETAIL_OPEN_GROUP_CAP
            parts.append(_azure_detail_group_html(group, force_collapsed=force_collapsed))
            if would_be_open and not force_collapsed:
                open_count += 1
        parts.append("</div>")

    parts.append("</section>")
    parts.append("</div>")

    return "".join(parts)
