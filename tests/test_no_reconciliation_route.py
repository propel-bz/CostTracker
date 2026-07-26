"""T28 AC1 & AC2 (R17): no route, nav entry, or placeholder anywhere in the
app for reconciliation-to-actual-bills or attribution-correction -- rejected
entirely per plan.md's Explicit Non-Approach ("Any reconciliation-to-actual-
bills or attribution-correction view. Rejected entirely -- not even an empty
placeholder (R17), enforced by a route-table test"), not even an empty
placeholder.

Update (tasks.md W1): app/web now exists (a FastAPI skeleton whose route
table is introspectable -- W1 AC4, app.web.routes.route_table). Per this
file's own prior instruction ("extend ... to import and inspect the real
route table and nav config ... instead of relying on static text scanning
alone; do not just delete these tests"), two tests below now do that for
real.

Update (tasks.md V2): W4's nav has since landed (app.web.nav.NAV_ITEMS) and
tasks.md V2 ("Enforce 'no reconciliation/correction surface' (R17)") has been
implemented as tests/test_v2_route_nav_manual_entry_verification.py, which is
the canonical, ticket-traceable artifact for V2's three acceptance criteria.
The tests below remain as the defense-in-depth they always said they'd be
kept as -- not superseded, not stale busywork.

1. A static guard scanning every source file under app/ for the combination
   of "looks like a web route/endpoint handler" + a reconciliation /
   attribution-correction term, including the aliases T28 AC2 explicitly
   names ("audit view", "corrections log") plus common synonyms for the same
   rejected concept. (Retained as defense-in-depth alongside #4 below.)
2. A parallel guard scanning for the combination of "looks like a nav/menu
   entry" + the same term set, covering AC2 independently of AC1's route
   check (a nav entry with no live route behind it would still violate AC2).
3. An explicit assertion that no nav/templates/static package exists yet in
   app/ (W4's dashboard UI/nav is not built yet) -- forces a human to extend
   test #2 into real nav-config introspection once it lands, instead of
   silently passing forever for the wrong reason.
4. A REAL route-table guard (replacing the old "no web package exists yet"
   placeholder now that app/web exists): imports app.web's actual FastAPI
   app and asserts no route in the real route table matches a
   reconciliation/attribution-correction term.
"""
import pathlib
import re

APP_ROOT = pathlib.Path(__file__).resolve().parents[1] / "app"

# Anything that smells like a web-framework route/endpoint definition
# (same marker family as tests/test_no_dashboard_manual_total_route.py,
# extended with GET-style decorators and Flask's add_url_rule/url_for).
ROUTE_MARKERS = re.compile(
    r"@app\.(route|get|post|put|patch)\(|@router\.(get|post|put|patch)\(|"
    r"APIRouter|Blueprint|add_url_rule|url_for\("
)

# Anything that smells like a nav/menu/sidebar entry definition.
NAV_MARKERS = re.compile(
    r"nav_items|nav_links|NAV_LINKS|menu_item|MENU_ITEMS|sidebar|"
    r"navigation|nav_entry|navbar|breadcrumb",
    re.IGNORECASE,
)

# R17's concept, plus the aliases T28 AC2 explicitly names ("audit view",
# "corrections log") and other common synonyms for the same rejected
# feature (reconciliation-to-actual-bills / attribution-correction).
RECONCILIATION_TERMS = re.compile(
    r"reconcil\w*|attribution[-_ ]?correction|correction[-_ ]?log|"
    r"corrections?[-_ ]?log|audit[-_ ]?view|audit[-_ ]?trail|true[-_ ]?up|"
    r"actual[-_ ]?bill\w*[-_ ]?(reconcil|correct)\w*",
    re.IGNORECASE,
)

# File types that could plausibly carry route/nav definitions in a future
# backend or frontend for this app (backend is Python today; frontend stack
# for T17+ is not yet decided).
SCANNED_SUFFIXES = {
    ".py", ".html", ".htm", ".jinja", ".jinja2", ".j2",
    ".jsx", ".tsx", ".vue", ".js", ".ts", ".json", ".yaml", ".yml",
}


def _scanned_files():
    for path in APP_ROOT.rglob("*"):
        if path.is_file() and path.suffix in SCANNED_SUFFIXES:
            yield path


def test_no_route_for_reconciliation_or_correction():
    offenders = []
    for path in _scanned_files():
        text = path.read_text(errors="ignore")
        if ROUTE_MARKERS.search(text) and RECONCILIATION_TERMS.search(text):
            offenders.append(str(path))
    assert offenders == [], (
        "a route/endpoint definition references reconciliation-to-actual-bills "
        f"or attribution-correction, violating T28 AC1 / R17: {offenders}"
    )


def test_no_nav_entry_for_reconciliation_or_correction():
    offenders = []
    for path in _scanned_files():
        text = path.read_text(errors="ignore")
        if NAV_MARKERS.search(text) and RECONCILIATION_TERMS.search(text):
            offenders.append(str(path))
    assert offenders == [], (
        "a nav/menu entry references reconciliation/correction under some alias "
        f"(e.g. 'audit view', 'corrections log'), violating T28 AC2 / R17: {offenders}"
    )


def test_no_nav_or_template_package_exists_yet():
    """app/web (W1's skeleton) now legitimately exists, so it's dropped from
    this set; nav/templates/static are still W4+ territory."""
    candidate_dirs = {"nav", "templates", "static"}
    present = sorted(
        p.name for p in APP_ROOT.iterdir() if p.is_dir() and p.name in candidate_dirs
    )
    assert present == [], (
        f"A nav/templates package now exists ({present}) -- extend "
        "test_no_nav_entry_for_reconciliation_or_correction into real nav-config "
        "introspection instead of relying on static text scanning alone; do not "
        "just delete this test."
    )


def test_no_route_for_reconciliation_or_correction_in_real_route_table():
    from app.web.main import create_app
    from app.web.routes import route_table

    table = route_table(create_app())
    offenders = [
        r for r in table
        if RECONCILIATION_TERMS.search(r.path) or RECONCILIATION_TERMS.search(r.name)
    ]
    assert offenders == [], (
        f"a route in the real FastAPI route table matches a reconciliation/attribution-"
        f"correction term, violating T28 AC1 / R17: {offenders}"
    )


def test_no_reconciliation_entry_in_real_nav_config():
    """W4 landed app.web.nav.NAV_ITEMS -- the real, single-source-of-truth nav
    config test_no_nav_or_template_package_exists_yet anticipated. Per this
    file's own prior instruction, extend the nav guard into real
    introspection of that config (not just static text scanning) now that it
    exists, rather than relying on scanning alone."""
    from app.web.nav import NAV_ITEMS

    offenders = [
        item for item in NAV_ITEMS
        if RECONCILIATION_TERMS.search(item.id)
        or RECONCILIATION_TERMS.search(item.label)
        or RECONCILIATION_TERMS.search(item.path)
    ]
    assert offenders == [], (
        f"a real nav entry (app.web.nav.NAV_ITEMS) matches a reconciliation/attribution-"
        f"correction term, violating T28 AC2 / R17: {offenders}"
    )
