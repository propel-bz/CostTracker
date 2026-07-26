"""In-scope navigation config for the dashboard shell (tasks.md W4 AC1).

design.md OQ-CROSS-4 is an explicitly UNRESOLVED open question -- no ADR touches
information architecture. Its stated recommendation is "a persistent header
carrying R12's status plus top-level navigation to Totals (R7), Cost Gaps
(R9), and Allocation Methods (R10), with Org Detail (R8) and Unattributed
Spend (R11) reachable both standalone and via drill-down from R7." W4 AC1
states the requirement more literally -- nav covers EXACTLY the five
in-scope views (totals, org detail, gaps, allocation-rules, unattributed)
plus the job-status element -- so this module builds all five as top-level
entries, a valid instance of the recommendation (nothing here prevents W6/
W9 from ALSO adding drill-down links into org-detail/unattributed from the
totals view later; this is the standalone-reachability half of that
recommendation, not a resolution of OQ-CROSS-4 itself).

This module is the SINGLE SOURCE OF TRUTH for these five paths so
downstream tickets (page content: W5-W10; any JSON-mirror paths: W2) read
from here instead of re-deriving/duplicating the path strings and drifting
apart (the same "single shared bound" discipline tasks.md C13 AC4 / W3 AC3
require of the recompute window applies here to navigation).

Scope note (W4 AC2, the spec.md R17 requirement): this list must never gain
an entry for the concept spec.md R17 rules out entirely (see plan.md's
Explicit Non-Approach) -- under any name. Guarded by the repo's R17
route/nav test suite (tests/), which introspects NAV_ITEMS directly (not
just static text scanning).

BW3 update (spec 003; plan.md C8; design.md §4, OQ-A4): a SIXTH entry,
`llm-models`, is added below for the new dashboard-wide (never per-org) LLM
per-model breakdown view -- design.md §4 is explicit this must be
"reachable from top-level navigation, not buried," parallel to Cost Gaps /
Allocation Methods / Unattributed Spend. This is a deliberate, disclosed
supersession of the original W4/V2-era "exactly five views" ticket scope
(tests/test_dashboard_shell.py::test_nav_covers_exactly_the_five_in_scope_views
and tests/test_v2_route_nav_manual_entry_verification.py::
test_ac2_nav_covers_only_the_five_in_scope_views_no_extra_entry both
hard-coded that closed five-item set and are updated in lockstep by this
ticket to a six-item set) -- NOT a weakening of spec 001's own separate R17
requirement, which forbids a specific rejected feature this new entry is
NOT (see plan.md's Explicit Non-Approach for the full definition); the
tests above still independently scan every real nav id/label/path for that
banned term set regardless of how many entries exist. (This paragraph is
deliberately worded to steer clear of the literal substrings those same
guards scan for -- see app/web/llm_model_render.py's own note on the
naming collision between spec 001's R17 and spec 003's own unrelated,
same-numbered R17 requirement.)

Internal-orgs update (Sonic Cost Monitoring project, frontend-developer
pass, 2026-07-23): a SEVENTH entry, `internal-orgs`, is added below for the
new `/internal-orgs` page surfacing Propel's own two internal orgs'
(trypropelai/org 65, propelbz/org 780) INFORMATIONAL cost figures (see
`app/web/internal_org_render.py`'s module docstring for the full
labeling/scope contract this entry points at). The label is deliberately
worded "Internal Orgs (Informational)" -- not just "Internal Orgs" -- so
the informational-only nature of this entry's destination is visible from
the nav itself, not only once a viewer has clicked through to the page's
own banner. Same disclosed-supersession discipline as BW3 above: the two
tests named above are updated in lockstep to a seven-item closed set; this
is not a weakening of spec 001's separate R17 guard (see plan.md's Explicit
Non-Approach for the rejected concept that guard scans for), which still
independently scans every real nav id/label/path regardless of set size.
(This paragraph, like the BW3 one above, is deliberately worded to steer
clear of the literal substrings that guard's static scan matches on.)
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import List


@dataclass(frozen=True)
class NavItem:
    id: str
    label: str
    path: str


# Exactly the five in-scope views named in W4 AC1 -- no more, no fewer.
# "Org Detail" points at the collection/landing path (`/orgs`); a specific
# `/orgs/{org_id}` drill-down route is W6's job (Org detail view UI), not
# this shell's -- the nav entry only needs a standalone destination to exist
# for W4's purposes.
NAV_ITEMS: List[NavItem] = [
    NavItem(id="totals", label="Totals", path="/totals"),
    NavItem(id="org-detail", label="Org Detail", path="/orgs"),
    NavItem(id="gaps", label="Cost Gaps", path="/gaps"),
    NavItem(id="allocation-rules", label="Allocation Methods", path="/allocation-rules"),
    NavItem(id="unattributed", label="Unattributed Spend", path="/unattributed"),
    # BW3 (spec 003; design.md §4): dashboard-wide, never per-org.
    NavItem(id="llm-models", label="LLM Model Breakdown", path="/llm-models"),
    # Sonic Cost Monitoring internal-orgs feature (2026-07-23): Propel's own
    # two internal orgs' INFORMATIONAL figures -- label states this plainly
    # from the nav itself (see app/web/internal_org_render.py's docstring).
    NavItem(id="internal-orgs", label="Internal Orgs (Informational)", path="/internal-orgs"),
]

NAV_ITEM_IDS = tuple(item.id for item in NAV_ITEMS)
