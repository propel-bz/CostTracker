"""T14 AC3: no route, form, or endpoint in the dashboard app may accept a
manual total -- manual_bill_total stays offline-entry-only (R6, I5).

Update (tasks.md W1): app/web now exists (a FastAPI skeleton -- see
app/web/main.py). Per this file's own prior instruction ("extend guard #1 to
import and inspect an actual route table... instead of relying on static
text scanning alone; do not just delete this test"), test #3 below now does
that: it inspects the REAL route table via app.web.routes.route_table
instead of asserting no web package exists. Tests #1-#2 (static scan) are
kept as a second line of defense -- still true, still cheap.

1. A static guard that scans every .py file under app/ for the combination
   of "looks like a web route/form handler" + "references manual_bill_total".
2. (retained) the same guard.
3. A real route-table guard: no route in app.web's actual FastAPI route
   table is a POST/PUT/PATCH handler. As of W1 there are zero non-GET
   routes at all, so this holds on real introspection, not absence of a
   package. The next ticket that adds a write route must extend this
   further (e.g. to also assert the handler doesn't touch
   manual_bill_total) rather than delete it.

Update (tasks.md V2): this AC ("No dashboard route/form/endpoint accepts a
manual total (enforced later by V2)" -- F5 AC4) is now also covered by
tests/test_v2_route_nav_manual_entry_verification.py's AC3 tests, which
re-run this same real-route-table check plus a static guard over app/web
specifically for `manual_bill_total`. Kept here as defense-in-depth.
"""
import pathlib
import re

APP_ROOT = pathlib.Path(__file__).resolve().parents[1] / "app"

# Anything that smells like a web-framework route/form/endpoint definition.
ROUTE_MARKERS = re.compile(
    r"@app\.(route|post|put|patch)\(|@router\.(post|put|patch)\(|APIRouter|Blueprint|"
    r"request\.form|request\.json|class .*\(BaseModel\)"
)

SANCTIONED_WRITE_PATHS = {
    APP_ROOT / "cli" / "manual_bill_total.py",
}


def test_no_web_route_writes_manual_bill_total():
    offenders = []
    for path in APP_ROOT.rglob("*.py"):
        if path in SANCTIONED_WRITE_PATHS:
            continue
        text = path.read_text()
        if "manual_bill_total" in text and ROUTE_MARKERS.search(text):
            offenders.append(str(path))
    assert offenders == [], (
        f"web route/form/endpoint code references manual_bill_total, violating T14 AC3: {offenders}"
    )


def test_no_write_route_in_the_real_route_table():
    """Update (tasks.md W3): `POST /api/refresh` is now the first, and so
    far only, sanctioned write route -- this ticket's own docstring
    anticipated exactly this ("The next ticket that adds a write route must
    extend this further ... rather than delete it"). It dispatches an
    on-demand recompute (ADR-0017/0018) and never touches
    `manual_bill_total` at all (confirmed both here structurally -- it is
    the ONLY write route allowed -- and by
    `test_no_web_route_writes_manual_bill_total` above, which scans every
    file under app/ for the combination of a route marker and the literal
    string `manual_bill_total`; app/web/main.py's and app/web/refresh.py's
    refresh-route code contains neither). Any OTHER write route remains
    forbidden."""
    from app.web.main import create_app
    from app.web.routes import route_table

    table = route_table(create_app())
    write_routes = [r for r in table if {"POST", "PUT", "PATCH"} & set(r.methods)]
    unexpected = [
        r for r in write_routes if not (r.path == "/api/refresh" and set(r.methods) == {"POST"})
    ]
    assert unexpected == [], (
        f"an unexpected write route exists in the real route table: {unexpected}; only "
        "POST /api/refresh (tasks.md W3, on-demand refresh dispatch) is sanctioned -- verify "
        "any new one doesn't touch manual_bill_total and extend this allow-list deliberately."
    )
    assert any(r.path == "/api/refresh" and "POST" in r.methods for r in table), (
        "expected POST /api/refresh (tasks.md W3) in the real route table"
    )
