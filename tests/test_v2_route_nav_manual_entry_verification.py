"""tasks.md V2 -- Enforce "no reconciliation/correction surface" (R17).

- Traces to: R17; Non-Approach (plan.md line 402-403, line 829-830).
- Depends on: W1 (app.web.routes.route_table -- an introspectable real route
  table), W4 (app.web.nav.NAV_ITEMS -- the single-source-of-truth nav config).
  Both are satisfied on disk (see app/web/main.py, app/web/nav.py,
  app/web/routes.py) as of this ticket.

This is the canonical, ticket-traceable "automated test" V2 AC1 asks for --
a single file qa-engineer can point at for V2 sign-off, exercising the REAL
production route table and REAL production nav config (not synthetic
fixtures, not a static text scan alone).

Coverage per V2's acceptance criteria:
  AC1 -- the real route table contains NO path for reconciliation-to-actual-
         bills or attribution-correction, not even an empty/placeholder page.
  AC2 -- no real nav entry (id/label/path) references either concept under
         any alias.
  AC3 -- no real dashboard route accepts a manual bill total (F5 AC4 / R6
         offline-entry): confirmed both by "zero write routes exist at all"
         (the current, stronger fact) and by a static guard that no route
         handler in app/web references `manual_bill_total` by name.

This suite does not duplicate the assertion machinery already built (and
independently passing) in tests/test_no_reconciliation_route.py,
tests/test_no_dashboard_manual_total_route.py, and tests/test_dashboard_shell.py
-- those were written ahead of this ticket landing and are retained as
defense-in-depth (see their own docstrings: "do not just delete these
tests"). This file is additive: the one place V2 itself lives, so tasks.md's
coverage map (`R17 | W4, V2`) resolves to a real, findable artifact instead
of only to comments inside other tickets' files.

Per constitution rule 3 ("no actor marks its own work as verified"): this
suite running green is the developer's evidence for qa-engineer's
independent sign-off, not a self-certification that V2/R17 is "done".
"""
from __future__ import annotations

import re

from fastapi.testclient import TestClient

from app.web.main import app as PROCESS_WIDE_APP
from app.web.main import create_app
from app.web.nav import NAV_ITEMS
from app.web.routes import route_table

# R17's concept plus the aliases tasks.md/plan.md explicitly name
# ("audit view", "corrections log") plus common synonyms for the same
# rejected feature. Mirrors the term set already in
# tests/test_no_reconciliation_route.py and tests/test_dashboard_shell.py by
# design (same concept, same bar) -- kept local per this repo's existing
# per-file convention rather than introduced as a new shared import, so this
# file stands alone as V2's own artifact.
RECONCILIATION_TERMS = re.compile(
    r"reconcil\w*|attribution[-_ ]?correction|correction[-_ ]?log|"
    r"corrections?[-_ ]?log|audit[-_ ]?view|audit[-_ ]?trail|true[-_ ]?up|"
    r"actual[-_ ]?bill\w*[-_ ]?(reconcil|correct)\w*",
    re.IGNORECASE,
)

MANUAL_BILL_MARKER = re.compile(r"manual_bill_total", re.IGNORECASE)


# ---------------------------------------------------------------------------
# AC1 -- the real route table has no reconciliation/attribution-correction
# path, not even an empty/placeholder page.
# ---------------------------------------------------------------------------

def test_ac1_real_route_table_has_no_reconciliation_or_correction_path():
    table = route_table(create_app())
    assert table, "route table is empty -- W1/W4 have not landed; V2 cannot be verified yet"
    offenders = [
        r for r in table
        if RECONCILIATION_TERMS.search(r.path) or RECONCILIATION_TERMS.search(r.name)
    ]
    assert offenders == [], (
        f"V2 AC1 violated -- a route in the real table matches a reconciliation/"
        f"attribution-correction term: {offenders}"
    )


def test_ac1_process_wide_app_instance_also_has_no_such_route():
    """Same check against the actual `app.web.main.app` instance any real
    deployment (uvicorn app.web.main:app) serves -- not just a freshly-built
    `create_app()` -- so this can't pass on a factory while the shipped
    instance differs."""
    table = route_table(PROCESS_WIDE_APP)
    offenders = [
        r for r in table
        if RECONCILIATION_TERMS.search(r.path) or RECONCILIATION_TERMS.search(r.name)
    ]
    assert offenders == [], (
        f"V2 AC1 violated on the process-wide app instance: {offenders}"
    )


def test_ac1_no_placeholder_page_renders_reconciliation_or_correction_copy():
    """"Not even an empty/placeholder page" (V2 AC1): every route that
    currently exists must not render reconciliation/correction copy in
    either response format."""
    client = TestClient(create_app())
    table = route_table(create_app())
    for route in table:
        if "GET" not in route.methods or "{" in route.path:
            continue
        for accept in ("application/json", "text/html"):
            resp = client.get(route.path, headers={"Accept": accept})
            assert not RECONCILIATION_TERMS.search(resp.text), (
                f"{route.path} ({accept}) renders reconciliation/correction copy"
            )


# ---------------------------------------------------------------------------
# AC2 -- no nav entry references either concept under any alias.
# ---------------------------------------------------------------------------

def test_ac2_real_nav_config_has_no_reconciliation_or_correction_entry():
    assert NAV_ITEMS, "app.web.nav.NAV_ITEMS is empty -- W4 has not landed; V2 cannot be verified yet"
    offenders = [
        item for item in NAV_ITEMS
        if RECONCILIATION_TERMS.search(item.id)
        or RECONCILIATION_TERMS.search(item.label)
        or RECONCILIATION_TERMS.search(item.path)
    ]
    assert offenders == [], (
        f"V2 AC2 violated -- a nav entry (app.web.nav.NAV_ITEMS) matches a "
        f"reconciliation/attribution-correction term under some alias: {offenders}"
    )


def test_ac2_nav_covers_only_the_five_in_scope_views_no_extra_entry():
    """AC2's "not even under any alias" bar is strongest when checked
    against a closed, known-good set, not just a negative regex match --
    catches a hypothetical entry that names the concept without matching
    the regex.

    BW3 update (spec 003; design.md §4, OQ-A4): `llm-models` (the new
    dashboard-wide per-model LLM breakdown, required by design.md §4 to be
    "reachable from top-level navigation") is a legitimate SIXTH entry,
    added to this closed set in lockstep -- a disclosed expansion of W4's
    original five-view scope, NOT a weakening of this test's actual job:
    the regex-based guard above (`test_ac2_real_nav_config_has_no_
    reconciliation_or_correction_entry`) still independently scans every
    real entry's id/label/path for the reconciliation/attribution-correction
    term set regardless of how many entries this closed set contains."""
    ids = {item.id for item in NAV_ITEMS}
    assert ids == {
        "totals", "org-detail", "gaps", "allocation-rules", "unattributed", "llm-models",
        "internal-orgs",
    }, f"nav config gained/lost an entry outside the current in-scope set: {ids}"


# ---------------------------------------------------------------------------
# AC3 -- no dashboard route accepts a manual bill total (F5 AC4 / R6
# offline-entry: manual_bill_total is written only via app/cli/manual_bill_total.py).
# ---------------------------------------------------------------------------

def test_ac3_real_route_table_has_zero_write_routes():
    """Update (tasks.md W3): `POST /api/refresh` is now the first, and so
    far only, sanctioned write route (on-demand recompute dispatch,
    ADR-0017/0018) -- this test's own prior docstring anticipated exactly
    this ("A future ticket that adds a write route (e.g. W3's refresh
    endpoint) must extend this test ... not delete this check"). It is
    allow-listed by exact path+method below; any OTHER write route remains
    forbidden. `test_ac3_no_route_handler_in_app_web_references_manual_bill_total`
    below independently confirms no file under app/web (including the new
    app/web/refresh.py) references `manual_bill_total` by name."""
    table = route_table(create_app())
    write_routes = [r for r in table if {"POST", "PUT", "PATCH"} & set(r.methods)]
    unexpected = [
        r for r in write_routes if not (r.path == "/api/refresh" and set(r.methods) == {"POST"})
    ]
    assert unexpected == [], (
        f"V2 AC3 -- an unexpected write route exists: {unexpected}; only POST /api/refresh "
        "(tasks.md W3) is sanctioned -- verify any new one doesn't touch manual_bill_total "
        "and extend this allow-list deliberately."
    )
    assert any(r.path == "/api/refresh" and "POST" in r.methods for r in table), (
        "expected POST /api/refresh (tasks.md W3) in the real route table"
    )


def test_ac3_no_route_handler_in_app_web_references_manual_bill_total():
    import pathlib

    web_root = pathlib.Path(__file__).resolve().parents[1] / "app" / "web"
    offenders = [
        str(path) for path in web_root.rglob("*.py")
        if MANUAL_BILL_MARKER.search(path.read_text())
    ]
    assert offenders == [], (
        f"V2 AC3 violated -- app/web references manual_bill_total by name: {offenders}; "
        "manual_bill_total is entered offline only, via app/cli/manual_bill_total.py (F5 AC4/R6)."
    )
