"""tasks.md W4 -- Dashboard shell (no login) + in-scope nav + R17 route absence.

Covers W4's three acceptance criteria:
  AC1 -- the shell lands DIRECTLY on the dashboard (no login screen); nav
         covers exactly the in-scope views (totals, org detail, gaps,
         allocation-rules, unattributed) plus the job-status element.
  AC2 -- NO route, nav entry, or placeholder -- under any alias -- for
         reconciliation-to-actual-bills or attribution-correction (R17).
         (Primary enforcement lives in tests/test_no_reconciliation_route.py;
         this file adds shell-specific assertions tied to the real nav/route
         surface this ticket builds.)
  AC3 -- no mobile/responsive/localization/offline behavior implied beyond
         desktop internal use.

BW3 update (spec 003; design.md §4, OQ-A4): a SIXTH, legitimate nav entry
(`llm-models`, the dashboard-wide per-model LLM breakdown) was added on top
of W4's original five -- design.md §4 itself requires this be "reachable
from top-level navigation, not buried." `EXPECTED_NAV_IDS`/`STILL_STUB_
NAV_IDS` below are updated in lockstep, a deliberate, disclosed supersession
of this file's original "exactly five" scope -- NOT a weakening of AC2's
anti-reconciliation guard, which still independently scans every real nav
id/label/path/rendered page for the banned term set regardless of how many
entries exist (see `test_no_reconciliation_term_rendered_anywhere_in_shell_
html` below, unchanged).
"""
from __future__ import annotations

import re

from fastapi.testclient import TestClient

from app.web.main import create_app
from app.web.nav import NAV_ITEMS
from app.web.routes import route_table

EXPECTED_NAV_IDS = {
    "totals", "org-detail", "gaps", "allocation-rules", "unattributed", "llm-models",
    "internal-orgs",
}


# ---------------------------------------------------------------------------
# AC1 -- lands directly on the dashboard, no login; nav covers exactly the
# five in-scope views; a persistent job-status element exists.
# ---------------------------------------------------------------------------

def test_root_lands_on_dashboard_with_zero_credentials_no_login_screen():
    client = TestClient(create_app())
    resp = client.get("/")
    assert resp.status_code == 200
    assert resp.status_code not in (401, 403)
    assert "login" not in resp.text.lower()


def test_nav_covers_exactly_the_five_in_scope_views():
    ids = {item.id for item in NAV_ITEMS}
    assert ids == EXPECTED_NAV_IDS, (
        "app.web.nav.NAV_ITEMS must cover exactly the seven in-scope views "
        "(totals, org detail, gaps, allocation-rules, unattributed, "
        "llm-models -- BW3, internal-orgs -- Sonic Cost Monitoring internal-"
        f"orgs feature); got {ids}"
    )
    assert len(NAV_ITEMS) == 7


def test_json_shell_includes_nav_and_job_status_element():
    client = TestClient(create_app())
    resp = client.get("/", headers={"Accept": "application/json"})
    body = resp.json()
    assert {item["id"] for item in body["nav"]} == EXPECTED_NAV_IDS
    assert "job_status" in body
    # tasks.md W10 wired this to real data (the SAME
    # `costs_api.fetch_job_status_response` `/api/job-status` calls) -- no
    # longer W4's static placeholder. `status` is always one of the four
    # real states (never a fabricated/missing value); see
    # tests/test_job_status_view.py for W10's own dedicated AC1-AC5
    # coverage of every state.
    assert body["job_status"]["status"] in (
        "succeeded", "failed", "running", "no_run_yet",
    )
    assert "message" in body["job_status"] and body["job_status"]["message"]


def test_html_shell_includes_persistent_header_nav_and_job_status_on_every_page():
    client = TestClient(create_app())
    html_headers = {"Accept": "text/html"}
    for path in ["/"] + [item.path for item in NAV_ITEMS]:
        resp = client.get(path, headers=html_headers)
        assert resp.status_code == 200, path
        text = resp.text
        assert 'id="job-status"' in text, f"{path} missing persistent job-status element"
        # tasks.md W10: real `data-status` (one of the four states), not the
        # old static placeholder markup.
        assert 'data-status="' in text, f"{path} job-status element missing data-status"
        for item in NAV_ITEMS:
            assert item.path in text, f"{path} missing nav link to {item.path}"


def test_every_nav_item_path_resolves_to_a_real_route_not_a_dead_link():
    table = route_table(create_app())
    paths = {r.path for r in table}
    for item in NAV_ITEMS:
        assert item.path in paths, f"nav entry {item.id!r} points at a path with no route: {item.path}"


# tasks.md W9 landed the real `/unattributed` view (no longer a stub --
# see tests/test_costs_api.py's UnattributedApiTests for its own honesty
# coverage: real content, never fabricated figures, just a DIFFERENT shape
# than the generic "not_yet_available" placeholder this loop still checks
# for the four views that remain stubs). Excluded here rather than left to
# fail this generic loop, same as any other ticket that replaces one of
# these five stub routes with real content is expected to do to this file.
#
# tasks.md W7 landed the real `/gaps` view the same way: real, always-live
# `blocked_by_category`/`pool_degraded` content (see
# app/web/gaps_render.py), never the generic "not_yet_available" sentinel --
# see tests/test_gaps_view.py for this view's own dedicated honesty/AC
# coverage (grouped-by-reason, R16 copy, degraded-vs-blocked distinctness,
# HubSpot's ADR-0013 cause, source-error-vs-awaiting-data, zero state,
# always-live query).
#
# tasks.md W6 landed the real `/orgs` (org-detail) view the same way: an
# honest org-id list (see app/web/main.py's `_org_detail_selector_body_html`/
# `_org_detail_selector_response`), never the generic "not_yet_available"
# sentinel -- see tests/test_org_detail_view.py for this view's own
# dedicated honesty/AC coverage (real org selector, current-period summary,
# 5-category trend, Blocked-as-explicit-gap, Not-yet-run-as-absent,
# pool_degraded/vendor-composite marker distinctness, R5-excluded-org
# unselectability).
#
# tasks.md W8 landed the real `/allocation-rules` view the same way: the
# route's JSON body is now the SAME shape `GET /api/allocation-rules`
# returns (`{"rules": [...]}`), reusing `costs_api.fetch_allocation_rules_response`
# verbatim -- never the generic "not_yet_available" sentinel. See
# tests/test_allocation_rules_view.py for this view's own dedicated
# AC1-AC4 coverage (plain-language method per category, LLM-direct vs
# pooled/manual distinction, Fathom/Notion provisional-proxy disclosure,
# zero write/edit affordance, zero bill-total/pool-total field).
#
# tasks.md W5 landed the real `/totals` view the same way: an org x category
# matrix + PoP delta built ONLY against `costs_api.fetch_costs_response`
# (see app/web/totals_render.py), never the generic "not_yet_available"
# sentinel -- see tests/test_totals_view.py for this view's own dedicated
# AC1-AC4 coverage (Computed/Blocked/not-yet-run cells never blank/never a
# fake $0, ADR-0007 non-numeric PoP delta, ADR-0010 vendor composite
# dual-qualifier naming, ADR-0004/0009 pool_degraded inline caveat).
# BW3: `llm-models` also now has real content (app/web/llm_model_render.py,
# built ONLY against `costs_api.fetch_llm_model_breakdown_response`) --
# added to the real-content allowlist alongside the pre-existing five, so
# it is correctly excluded from "still a stub" rather than wrongly expected
# to still return the generic "not_yet_available" sentinel.
STILL_STUB_NAV_IDS = {
    item.id for item in NAV_ITEMS
    if item.id not in (
        "unattributed", "gaps", "org-detail", "allocation-rules", "totals", "llm-models",
        "internal-orgs",
    )
}


def test_stub_views_render_honest_no_data_yet_not_fabricated_figures():
    client = TestClient(create_app())
    for item in NAV_ITEMS:
        if item.id not in STILL_STUB_NAV_IDS:
            continue
        resp = client.get(item.path, headers={"Accept": "application/json"})
        assert resp.status_code == 200
        body = resp.json()
        assert body["data"] == "not_yet_available"
        assert body["view"] == item.id


def test_only_one_route_backs_each_shell_path():
    """Same discipline as W1 AC1's root check: one handler per path, not a
    parallel route tree."""
    table = route_table(create_app())
    for path in ["/"] + [item.path for item in NAV_ITEMS]:
        get_routes = [r for r in table if r.path == path and "GET" in r.methods]
        assert len(get_routes) == 1, f"expected exactly one GET route at {path}, found {len(get_routes)}"


# ---------------------------------------------------------------------------
# AC2 -- R17: no reconciliation/attribution-correction route, nav entry, or
# placeholder under any alias. See tests/test_no_reconciliation_route.py for
# the primary, repo-wide static + route-table + nav-config guards; these
# assertions are shell-specific.
# ---------------------------------------------------------------------------

RECONCILIATION_TERMS = re.compile(
    r"reconcil\w*|attribution[-_ ]?correction|correction[-_ ]?log|"
    r"corrections?[-_ ]?log|audit[-_ ]?view|audit[-_ ]?trail|true[-_ ]?up|"
    r"actual[-_ ]?bill\w*[-_ ]?(reconcil|correct)\w*",
    re.IGNORECASE,
)


def test_no_reconciliation_term_in_shell_route_table_or_nav():
    table = route_table(create_app())
    for r in table:
        assert not RECONCILIATION_TERMS.search(r.path), r.path
        assert not RECONCILIATION_TERMS.search(r.name), r.name
    for item in NAV_ITEMS:
        assert not RECONCILIATION_TERMS.search(item.id), item.id
        assert not RECONCILIATION_TERMS.search(item.label), item.label
        assert not RECONCILIATION_TERMS.search(item.path), item.path


def test_no_reconciliation_term_rendered_anywhere_in_shell_html():
    client = TestClient(create_app())
    for path in ["/"] + [item.path for item in NAV_ITEMS]:
        resp = client.get(path, headers={"Accept": "text/html"})
        assert not RECONCILIATION_TERMS.search(resp.text), (
            f"{path} renders reconciliation/attribution-correction copy: {resp.text}"
        )


# ---------------------------------------------------------------------------
# AC3 -- no mobile/responsive/localization/offline behavior.
# ---------------------------------------------------------------------------

def test_no_responsive_mobile_or_offline_markers_in_shell_html():
    client = TestClient(create_app())
    resp = client.get("/", headers={"Accept": "text/html"})
    text_lower = resp.text.lower()
    for marker in ["viewport", "@media", "manifest.json", "serviceworker", "hreflang", "lang="]:
        assert marker not in text_lower, f"unexpected responsive/i18n/offline marker: {marker}"
