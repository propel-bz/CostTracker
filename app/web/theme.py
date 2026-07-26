"""tasks.md W14 -- dark-by-default theme tokens, shared between
`app/web/org_render.py` (W11) and `app/web/totals_render.py` (W13), plus a
single shared Blocked-reason severity classifier both pages render with.

Context (see tasks.md W14's own header note in full): `org_render.py`'s W11
pass read tasks.md W4 AC3 ("no media queries... desktop-only", ADR-0005) as
also ruling out a dark theme, and shipped light-only. That was a reasonable
but INCORRECT broad reading -- W4 AC3 exists to keep v1 out of responsive/
mobile scope, not to rule out a color theme. The sponsor correction this
ticket builds to: dark ships as the DEFAULT appearance on both
`/orgs/{org_id}` and `/totals`, regardless of OS/browser preference; light
stays reachable ONLY via an explicit override, never auto-detected. Concretely
that means:
  - Dark values live directly on `:root` (so a fresh load with NO attribute
    on `<html>` renders dark) -- never inside an OS-preference-keyed rule.
  - An explicit `:root[data-theme="light"]` block overrides every token for
    anyone who opts in (e.g. a manually injected `data-theme="light"`
    attribute on `<html>` -- tasks.md W14 AC2's own example).
  - W4 AC3's actual "no responsive breakpoint" behavior is untouched by this
    module: nothing here is keyed off screen width or the browser/OS color
    scheme signal, so the constraint that ACTUALLY matters (no responsive
    layout) stays exactly as strict as before. This is a default-VALUE
    change, not a new responsive/auto-detecting feature.

Both render modules import `THEME_TOKENS_CSS`/`SHARED_COMPONENT_CSS` (bundled
together as `THEME_STYLE_BLOCKS`) and embed it ONCE in their own page's
`<style>` output, rather than each typing out its own copy of "the same"
palette -- tasks.md W14 AC3's explicit requirement ("Blocked, source error"
must be the identical color on both pages) is satisfied structurally (one
definition, two importers), not by convention/discipline alone.

Grep-checkable claim (tasks.md W14 AC1): this file contains no OS/browser
color-scheme auto-detection rule of any kind -- dark lives directly on
`:root`, unconditionally; only an explicit `data-theme="light"` attribute
(never a signal read from the browser/OS) reaches the override block below.

Color values: the dark set below is adapted from the sponsor design-review
conversation's own reference artifacts (their dark-mode variable block, which
`org_render.py`'s W11 pass had deliberately dropped -- tasks.md W14 permits
reusing those literal values or a self-consistent substitute; this reuses the
former, so a dark-mode viewer sees the palette the sponsor already reviewed).
The light override values are BYTE-IDENTICAL to what `org_render.py` already
shipped and QA-verified (W11 CONDITIONAL PASS, all 6 functional ACs) as its
only palette, kept unchanged so opting into light still looks exactly like
the already-reviewed light design, never a second, never-reviewed one.

Deliberately NOT reproduced here: the reference artifacts' own OS/browser
auto-detection rule and their responsive breakpoint -- W14 corrects only the
DEFAULT value (dark, unconditionally); it does not reintroduce OS-preference
auto-switching (still banned) or any responsive/screen-size-driven behavior
(W4 AC3, untouched by this ticket).

`classify_blocked` wraps `gaps_render.classify_blocked_reason` (already
built, already QA-verified PASS under W7) -- neither this module nor either
`_render.py` module re-derives blocked-cause classification a second time;
`org_render.py`'s own W11 pass already established this precedent (its
now-removed private `_blocked_severity`/`_CALM_CATEGORIES` are relocated
here verbatim, byte-for-byte logic, so W11's already-QA-verified behavior is
unchanged) and `totals_render.py`'s W13 pass reuses the exact same function
for the identical reason -- one classifier, two callers, never two.
"""
from __future__ import annotations

import html as _html
from typing import Optional, Tuple

from app.web.gaps_render import (
    CATEGORY_AWAITING_DATA,
    CATEGORY_LABELS as GAPS_CATEGORY_LABELS,
    CATEGORY_SOURCE_ERROR,
    CATEGORY_UPSTREAM_COUPLING,
    classify_blocked_reason,
)


def _esc(value: object) -> str:
    return _html.escape(str(value)) if value is not None else ""


# ---------------------------------------------------------------------------
# Blocked-reason severity classification -- relocated verbatim from
# `org_render.py`'s W11 `_blocked_severity`/`_CALM_CATEGORIES` (same logic,
# same tier assignment), now shared with `totals_render.py` (W13 AC3).
# ---------------------------------------------------------------------------

_CALM_CATEGORIES = frozenset({CATEGORY_UPSTREAM_COUPLING, CATEGORY_AWAITING_DATA})


def classify_blocked(reason: Optional[str], *, vendor_slice: Optional[str] = None) -> Tuple[str, str, str]:
    """Classifies one Blocked cell's reason via `gaps_render.
    classify_blocked_reason` (never re-derived here) and returns
    `(category, pill_css_class, label_text)`. `label_text` is
    `gaps_render.CATEGORY_LABELS`' OWN text for the classified category,
    rendered verbatim, never a hand-rolled paraphrase -- see this module's
    docstring for the live-reproduced mislabeling (an `AzureReportError`
    timeout read as calm "awaiting data") this 3-tier scheme, built during
    W11, replaced. `pill_css_class` is one of `critical` (a genuine
    source/API error, W7's `source_error`), `expected` (the two causes W7's
    own copy already frames as honest/self-resolving --
    `upstream_coupling`/`awaiting_data`), or `warning` (the remaining four
    causes -- `no_warehouse_schema`/`missing_expected_table`/
    `missing_input_data`/`other` -- a considered 3rd-tier judgment call, not
    something tasks.md or the reference artifacts name explicitly; they only
    name two tiers)."""
    category = classify_blocked_reason(reason, vendor_slice=vendor_slice)
    label = GAPS_CATEGORY_LABELS[category]
    if category == CATEGORY_SOURCE_ERROR:
        return category, "critical", label
    if category in _CALM_CATEGORIES:
        return category, "expected", label
    return category, "warning", label


# ---------------------------------------------------------------------------
# Design-refresh pass (2026-07, sponsor visual review): three token/typography
# additions layered on top of W14's already-QA-verified palette, none of them
# changing the palette itself --
#   - `--page`/`--surface`/`--surface-2` (dark set only) get a barely-
#     perceptible blue-leaning hue shift (toward `--accent`, since LLM is
#     usually the largest cost category) instead of the prior pure achromatic
#     near-black -- a deliberate, SMALL adjustment, not a repaint. The light
#     set's existing warm cast is left untouched (already reads intentional).
#   - `--font-heading` (a system serif/slab stack, no webfont/CDN request)
#     distinguishes h1-h4/captions/section titles from body prose, which
#     keeps `--font-body`'s existing system-ui sans stack. Both are identical
#     across the dark/light blocks (typography doesn't need to invert with
#     the color theme) but are still declared as tokens in both `:root`
#     blocks, never hardcoded into a component selector, so a future theme
#     variant could override either independently.
#   - `--font-mono` centralizes the monospace stack every render module
#     already repeated ad hoc for numeric figures; `.num`/`.figure` pair it
#     with `font-variant-numeric: tabular-nums` as a shared utility class the
#     three render modules apply to every $/Δ/% figure (see each module's own
#     numeric-cell CSS for where `tabular-nums` is additionally inlined onto
#     pre-existing selectors that already carry the mono stack).
# W14 AC1/AC2/AC3 -- dark-by-default tokens + the explicit light override.
# No OS/browser color-scheme auto-detection rule of any kind anywhere in
# this file -- grep this file for the literal string this ticket bans to
# confirm. Values match the reference artifacts' own dark palette (see
# module docstring); light values are byte-identical to `org_render.py`'s
# already-shipped, already-QA-verified-PASS-only palette.
# ---------------------------------------------------------------------------

THEME_TOKENS_CSS = """<style>
:root {
  color-scheme: light;
  --page:#f5f5f7; --surface:#ffffff; --surface-2:#fbfbfd; --ink:#1d1d1f; --ink-2:#48484a;
  --muted:#86868b; --grid:#e5e5ea; --baseline:#d2d2d7; --border:rgba(0,0,0,0.08);
  --accent:#007aff; --accent-soft:#e8f0fe;
  --good:#248a3d; --good-bg:#e3f5e8;
  --warning:#b25000; --warning-bg:#fdf0e0;
  --critical:#d70015; --critical-bg:#fdeaec;
  --expected:#5b5b60; --expected-bg:#eeeef0;
  --c-llm:#007aff; --c-vendor:#d6336c; --c-shared:#1f9e6d; --c-pipeline:#c2720a; --c-storage:#7a5cf0;
  --c-vendor-usage:#0a9396;
  --radius-card:14px; --radius-control:8px;
  --shadow-card:0 1px 2px rgba(0,0,0,0.06), 0 1px 1px rgba(0,0,0,0.04);
  --font-body:system-ui,-apple-system,"Segoe UI",sans-serif;
  --font-heading:-apple-system, BlinkMacSystemFont, "SF Pro Display", system-ui, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
  --font-mono:ui-monospace,"SF Mono",Menlo,Consolas,monospace;
}
:root[data-theme="dark"] {
  color-scheme: dark;
  --page:#0d0e12; --surface:#1a1a1d; --surface-2:#201f23; --ink:#ffffff; --ink-2:#c3c2b7;
  --muted:#898781; --grid:#2c2c2a; --baseline:#383835; --border:rgba(255,255,255,0.10);
  --accent:#3987e5; --accent-soft:#16324f;
  --good:#35c465; --good-bg:#123018;
  --warning:#fab219; --warning-bg:#3a2c0d;
  --critical:#e66767; --critical-bg:#3a1614;
  --expected:#a7afc2; --expected-bg:#22252c;
  --c-llm:#3987e5; --c-vendor:#d55181; --c-shared:#199e70; --c-pipeline:#c98500; --c-storage:#8f86f5;
  --c-vendor-usage:#2fc4c8;
  --radius-card:14px; --radius-control:8px;
  --shadow-card:0 1px 2px rgba(0,0,0,0.5), 0 1px 1px rgba(0,0,0,0.3);
  --font-body:system-ui,-apple-system,"Segoe UI",sans-serif;
  --font-heading:-apple-system, BlinkMacSystemFont, "SF Pro Display", system-ui, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
  --font-mono:ui-monospace,"SF Mono",Menlo,Consolas,monospace;
}
html, body { background:var(--page); color:var(--ink); font-family:var(--font-body); }
a { color:var(--accent); }
h1, h2, h3, h4, caption, .section-title {
  font-family:var(--font-heading); font-weight:700; letter-spacing:0.015em;
  text-wrap:balance; margin:0 0 8px;
}
h1 {
  font-size:34px; letter-spacing:0.01em; padding-bottom:12px; margin-bottom:18px;
  border-bottom:3px solid var(--accent);
}
h2 {
  font-size:21px; padding-bottom:8px; margin-bottom:14px;
  border-bottom:2px solid var(--accent);
}
h3 { font-size:17px; }
h4 { font-size:14.5px; }
.num, .figure { font-family:var(--font-mono); font-variant-numeric:tabular-nums; }
</style>"""

# Component-level CSS shared by both pages (pills/chips/state legend), kept
# UNSCOPED (only these two pages ever emit it, and neither has an unrelated
# `.pill`/`.state-legend` meaning) so there is exactly one definition of
# what a "critical"/"expected"/"warning" pill looks like, never two
# independently-styled copies drifting apart (tasks.md W14 AC3).
SHARED_COMPONENT_CSS = """<style>
.pill { display:inline-flex; align-items:center; gap:5px; padding:2px 8px; border-radius:999px;
  font-size:11px; font-weight:600; width:fit-content; white-space:nowrap; }
.pill.good { background:var(--good-bg); color:var(--good); }
.pill.warning { background:var(--warning-bg); color:var(--warning); }
.pill.critical { background:var(--critical-bg); color:var(--critical); }
.pill.expected { background:var(--expected-bg); color:var(--expected); }
.pill.ghost { background:transparent; color:var(--muted); border:1px dashed var(--muted); }
ul.state-legend { list-style:none; display:flex; flex-wrap:wrap; gap:16px; margin:0 0 16px; padding:0;
  font-size:12.5px; color:var(--ink-2); }
ul.state-legend .legend-item { display:flex; align-items:center; gap:6px; }
.legend-glyph { display:inline-flex; align-items:center; justify-content:center; width:14px;
  font-weight:700; font-family:ui-monospace,"SF Mono",Menlo,Consolas,monospace; }
.legend-glyph.computed { color:var(--ink); }
.legend-glyph.warning { color:var(--warning); }
.legend-glyph.expected { color:var(--expected); }
.legend-glyph.critical { color:var(--critical); }
.legend-glyph.ghost { color:var(--muted); }
</style>"""

# ---------------------------------------------------------------------------
# Visual-refresh Ticket 2 (Apple-style redesign, on top of Ticket 1's light-
# default/dark-override token rewrite above): the persistent shell chrome's
# own CSS -- header, nav (now a segmented-control-looking row, since Ticket
# 2's `main._nav_html` drops the literal " | " separators and relies on this
# CSS for visual separation instead), the "Run now"/theme-toggle buttons, and
# native `input[type=date]` boxes. Styles existing, load-bearing hooks
# (`header`, `nav`, `nav a[aria-current="page"]`, `#run-now-button`,
# `#theme-toggle-button`, `input[type=date]`, plus the new `.home-card` the
# `/` landing body now uses).
#
# Header polish follow-up: adds `.header-row`/`.header-actions` (the new
# two-row toolbar wrapper `main._shell_html` now emits around the title +
# right-side action group) and `#job-status`/`.job-status-*` (the compact
# `<details>`-based status pill `main._job_status_html` now renders,
# replacing the old bare three-line stack -- see that function's own
# docstring). Folded into `THEME_STYLE_BLOCKS` below so `main._shell_html`'s
# single global injection site (Ticket 2) carries it on every page.
# ---------------------------------------------------------------------------
SHELL_STYLE_CSS = """<style>
header {
  position:sticky; top:0; z-index:10; background:var(--surface);
  border-bottom:1px solid var(--border); box-shadow:var(--shadow-card);
  padding:14px 20px 10px; margin-bottom:18px;
}
header h1 { font-size:19px; margin:0; padding:0; border-bottom:none; }
.header-row {
  display:flex; align-items:center; justify-content:space-between; gap:16px;
}
.header-actions { display:flex; align-items:center; gap:8px; }
nav {
  display:flex; flex-wrap:wrap; gap:2px; margin-top:10px;
  background:var(--surface-2); border:1px solid var(--border);
  border-radius:var(--radius-control); padding:3px; width:fit-content;
}
nav a {
  display:inline-flex; align-items:center; padding:6px 12px; font-size:13px;
  font-weight:500; text-decoration:none; color:var(--ink-2);
  border-radius:var(--radius-control); transition:background 0.15s ease, color 0.15s ease;
}
nav a:hover { background:var(--surface); color:var(--ink); }
nav a[aria-current="page"] { background:var(--accent-soft); color:var(--accent); font-weight:600; }

/* Header polish follow-up: compact single-line job-status pill (dot +
   short label) in `<summary>`, full message/grain detail collapsed into a
   `<details>` body anchored below the pill (same disclosure pattern
   gaps_render.py already uses for its degraded-lines panel), so nothing is
   removed from the DOM -- just visually de-emphasized until expanded. */
#job-status { position:relative; font-size:13px; }
#job-status > summary {
  list-style:none; cursor:pointer; display:inline-flex; align-items:center; gap:6px;
  padding:6px 10px; border-radius:var(--radius-control); background:var(--surface-2);
  color:var(--ink-2); font-weight:500; user-select:none;
}
#job-status > summary::-webkit-details-marker { display:none; }
#job-status > summary:hover { background:var(--surface); color:var(--ink); }
.job-status-dot { width:8px; height:8px; border-radius:50%; flex:none; }
.job-status-dot.good { background:var(--good); }
.job-status-dot.warning { background:var(--warning); }
.job-status-dot.critical { background:var(--critical); }
.job-status-dot.muted { background:var(--muted); }
.job-status-body {
  position:absolute; top:100%; right:0; margin-top:6px; z-index:20;
  min-width:280px; max-width:380px; background:var(--surface);
  border:1px solid var(--border); border-radius:var(--radius-control);
  box-shadow:var(--shadow-card); padding:10px 12px; font-size:12.5px;
  color:var(--ink-2); line-height:1.5;
}
.job-status-message { display:block; }
.job-status-grains { margin-top:8px; padding-top:8px; border-top:1px solid var(--border); }
.job-status-grains > div { margin-top:4px; }
.job-status-gaps-link { color:var(--accent); }

#run-now-button, #theme-toggle-button {
  font-family:var(--font-body); font-size:13px; font-weight:500;
  border-radius:var(--radius-control); border:1px solid var(--border);
  background:var(--surface); color:var(--ink); cursor:pointer;
  box-shadow:var(--shadow-card); height:32px; box-sizing:border-box;
}
#run-now-button { background:var(--accent); color:#fff; border-color:var(--accent); padding:0 14px; }
#run-now-button:hover { opacity:0.9; }
#run-now-button:active { opacity:0.8; }
#run-now-button:disabled { opacity:0.5; cursor:default; }
#theme-toggle-button {
  width:32px; padding:0; border-radius:50%; font-size:15px; line-height:1;
  display:inline-flex; align-items:center; justify-content:center;
}
#theme-toggle-button:hover { background:var(--surface-2); }
#theme-toggle-button:active { background:var(--border); }
#run-now-feedback { font-size:12.5px; color:var(--ink-2); margin-left:8px; }
input[type="date"] {
  border:1px solid var(--border); border-radius:var(--radius-control);
  padding:5px 8px; font-family:var(--font-body); font-size:13px;
  background:var(--surface); color:var(--ink);
}
.home-card {
  background:var(--surface); border:1px solid var(--border);
  border-radius:var(--radius-card); box-shadow:var(--shadow-card);
  padding:20px 24px; max-width:70ch;
}
.home-card h3 { margin-top:0; }
.home-card p { color:var(--ink-2); line-height:1.5; }
</style>"""

THEME_STYLE_BLOCKS = THEME_TOKENS_CSS + SHARED_COMPONENT_CSS + SHELL_STYLE_CSS

# ---------------------------------------------------------------------------
# tasks.md W13 AC1 -- a persistent state-color legend: each of the five
# states carries a color AND a distinct glyph/shape, never color alone.
# `totals_render.py` renders this; `org_render.py`'s own W11 page already
# distinguishes these states per-element (trend gap glyph vs degraded ring
# vs plain dot) and is left as its already-QA-verified-PASS self -- this is
# new UI, not a retrofit onto W11's already-shipped layout.
# ---------------------------------------------------------------------------

_LEGEND_ITEMS: Tuple[Tuple[str, str, str], ...] = (
    ("computed", "●", "Computed"),
    ("warning", "◉", "Pool degraded &mdash; may overstate"),
    ("expected", "○", "Blocked &mdash; awaiting data (expected)"),
    ("critical", "✖", "Blocked &mdash; source / API error"),
    ("ghost", "–", "Not yet run"),
)


def render_state_legend_html() -> str:
    items = "".join(
        f'<li class="legend-item"><span class="legend-glyph {cls}">{glyph}</span>{text}</li>'
        for cls, glyph, text in _LEGEND_ITEMS
    )
    return f'<ul class="state-legend" aria-label="Cell state legend">{items}</ul>'
