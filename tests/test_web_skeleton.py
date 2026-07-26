"""tasks.md W1 -- Web app skeleton: FastAPI, NO auth gate, internal-bind,
route introspection.

Covers W1's five acceptance criteria:
  AC1 -- a FastAPI app serves both the JSON API and server-rendered pages
         from the same handler.
  AC2 -- no login screen / session / role check / "authorized vs not
         authorized" response class anywhere in the app.
  AC3 -- binds to an internal-only interface, config-enforced.
  AC4 -- the route table is introspectable.
  AC5 -- no auth tables (login_session/finops_role_grant) read or written
         anywhere in app/web.
"""
from __future__ import annotations

import importlib
import pathlib
import re

import pytest
from fastapi.testclient import TestClient

from app.web.config import (
    DEFAULT_WEB_HOST,
    DEFAULT_WEB_PORT,
    PublicBindRefusedError,
    resolve_bind_host,
    resolve_port,
)
from app.web.main import create_app
from app.web.routes import route_table

WEB_ROOT = pathlib.Path(__file__).resolve().parents[1] / "app" / "web"


# ---------------------------------------------------------------------------
# AC1 -- same handler serves both JSON and server-rendered HTML
# ---------------------------------------------------------------------------

def test_json_client_gets_json_from_index():
    client = TestClient(create_app())
    resp = client.get("/", headers={"Accept": "application/json"})
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("application/json")
    body = resp.json()
    assert body["status"] == "ok"


def test_browser_client_gets_html_from_the_same_index_route():
    client = TestClient(create_app())
    resp = client.get(
        "/", headers={"Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"}
    )
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/html")
    assert "Sonic Cost Dashboard" in resp.text


def test_format_query_param_overrides_accept_header_both_ways():
    client = TestClient(create_app())
    as_json = client.get("/?format=json", headers={"Accept": "text/html"})
    assert as_json.headers["content-type"].startswith("application/json")

    as_html = client.get("/?format=html", headers={"Accept": "application/json"})
    assert as_html.headers["content-type"].startswith("text/html")


def test_only_one_route_backs_both_response_formats():
    """AC1 requires ONE handler, not two parallel route trees for the same
    data -- confirm exactly one GET route exists at "/"."""
    table = route_table(create_app())
    root_get_routes = [r for r in table if r.path == "/" and "GET" in r.methods]
    assert len(root_get_routes) == 1


# ---------------------------------------------------------------------------
# AC2 -- no login screen / session / role check / auth response class
# ---------------------------------------------------------------------------

def test_index_reachable_with_zero_credentials():
    """No Authorization header, no cookie, no query token -- still 200 with
    real data. There is no "authorized vs not authorized" response class in
    v1 (ADR-0005): only "data" vs "no data yet"."""
    client = TestClient(create_app())
    resp = client.get("/")
    assert resp.status_code == 200
    assert resp.status_code not in (401, 403)


def test_no_route_path_or_name_resembles_login_or_auth():
    table = route_table(create_app())
    offenders = [
        r for r in table
        if re.search(r"login|logout|auth|session", r.path, re.IGNORECASE)
        or re.search(r"login|logout|auth|session", r.name, re.IGNORECASE)
    ]
    assert offenders == [], f"a login/auth/session-shaped route exists: {offenders}"


AUTH_BEHAVIOR_MARKERS = re.compile(
    r"require_auth|login_required|current_user|Depends\(.*auth|"
    r"HTTPBearer|OAuth2|WWW-Authenticate|status_code=401|status_code=403|"
    r"HTTP_401|HTTP_403",
)


def test_no_auth_check_code_anywhere_in_web_package():
    offenders = []
    for path in WEB_ROOT.rglob("*.py"):
        text = path.read_text()
        if AUTH_BEHAVIOR_MARKERS.search(text):
            offenders.append(str(path))
    assert offenders == [], f"auth-check-shaped code found under app/web: {offenders}"


# ---------------------------------------------------------------------------
# AC3 -- internal-only bind, config-enforced
# ---------------------------------------------------------------------------

def test_default_bind_host_is_loopback_not_public(monkeypatch):
    monkeypatch.delenv("WEB_HOST", raising=False)
    assert resolve_bind_host() == DEFAULT_WEB_HOST == "127.0.0.1"


def test_public_bind_is_refused_without_explicit_opt_out(monkeypatch):
    monkeypatch.setenv("WEB_HOST", "0.0.0.0")
    monkeypatch.delenv("WEB_ALLOW_PUBLIC_BIND", raising=False)
    with pytest.raises(PublicBindRefusedError):
        resolve_bind_host()


def test_public_bind_allowed_only_with_explicit_override(monkeypatch):
    monkeypatch.setenv("WEB_HOST", "0.0.0.0")
    monkeypatch.setenv("WEB_ALLOW_PUBLIC_BIND", "1")
    assert resolve_bind_host() == "0.0.0.0"


def test_explicit_internal_interface_passes_through(monkeypatch):
    monkeypatch.setenv("WEB_HOST", "10.20.30.40")
    assert resolve_bind_host() == "10.20.30.40"


def test_port_falls_back_to_default_on_invalid_value(monkeypatch):
    monkeypatch.setenv("WEB_PORT", "not-a-port")
    assert resolve_port() == DEFAULT_WEB_PORT
    monkeypatch.setenv("WEB_PORT", "-1")
    assert resolve_port() == DEFAULT_WEB_PORT
    monkeypatch.setenv("WEB_PORT", "9100")
    assert resolve_port() == 9100


# ---------------------------------------------------------------------------
# AC4 -- route table is introspectable
# ---------------------------------------------------------------------------

def test_route_table_lists_the_index_route():
    table = route_table(create_app())
    assert any(r.path == "/" and "GET" in r.methods for r in table)


def test_route_table_is_sorted_and_stable():
    table = route_table(create_app())
    paths = [(r.path, r.methods) for r in table]
    assert paths == sorted(paths)


# ---------------------------------------------------------------------------
# AC5 -- no auth tables read or written anywhere in app/web
# ---------------------------------------------------------------------------

AUTH_TABLE_MARKERS = re.compile(r"login_session|finops_role_grant")
DB_ACCESS_MARKERS = re.compile(
    r"cur\.execute\(|cursor\(\)|psycopg2|get_connection\(|"
    r"from app\.db|from app\.persistence|import app\.db|import app\.persistence"
)


def test_no_auth_table_db_access_in_web_package():
    """Combined-marker guard (mirrors tests/test_no_dashboard_manual_total_route.py's
    pattern): a file is only an offender if it BOTH does something that looks
    like datastore access AND names an auth table -- so this doesn't false-
    positive on this ticket's own docstrings, which discuss the *absence* of
    auth-table access by name."""
    offenders = []
    for path in WEB_ROOT.rglob("*.py"):
        text = path.read_text()
        if AUTH_TABLE_MARKERS.search(text) and DB_ACCESS_MARKERS.search(text):
            offenders.append(str(path))
    assert offenders == [], f"app/web file both touches the datastore and names an auth table: {offenders}"


def test_web_package_imports_nothing_from_persistence_or_db_layer():
    """Stronger than AC5 strictly requires (AC5 only forbids the two named
    auth tables), but true and worth locking down for this ticket: the W1
    skeleton itself has zero reason to import app.db/app.persistence at
    all.

    tasks.md W2 (this repo's next ticket after W1/W4) is exactly the
    "later ticket that legitimately needs real data access" this test's
    prior revision anticipated and explicitly invited to relax it --
    `app/web/costs_api.py` now imports `app.db.connection.get_connection`
    to serve the five real `/api/*` read endpoints against the app-owned
    datastore (`app/web/main.py` itself deliberately does NOT import
    `app.db` directly -- it only calls `costs_api.connection()`, so this
    guard's DB-access surface stays confined to one file). This is a
    DELIBERATE, narrow relaxation (only `app.db`, only this one file), not
    a lapse: the guard still fails if ANY OTHER file under app/web imports
    app.db/app.persistence. AC5's real target (no auth-table access) is
    unaffected and still covered by `test_no_auth_table_db_access_in_web_
    package` above.

    app/web NEVER imports app.persistence, zero exceptions: a prior BW4
    (org-name display) pass briefly imported `app.persistence.org_name.
    get_org_names` from `costs_api.py` and punched a one-file allowlist
    exception into this guard for it -- reverted (see that follow-up
    ticket's completion report) in favor of `costs_api.py` carrying its own
    independent raw-SQL implementation of the identical lookup, matching how
    every other table it reads is already handled. This guard is back to its
    original, un-relaxed form for app.persistence: it fails if ANY file
    under app/web imports app.persistence, with no exceptions."""
    allowed_db_importers = {"costs_api.py"}
    offenders = []
    for path in WEB_ROOT.rglob("*.py"):
        text = path.read_text()
        imports_persistence = re.search(r"^\s*(from|import)\s+app\.persistence\b", text, re.MULTILINE)
        imports_db = re.search(r"^\s*(from|import)\s+app\.db\b", text, re.MULTILINE)
        if imports_persistence:
            offenders.append(str(path))
        elif imports_db and path.name not in allowed_db_importers:
            offenders.append(str(path))
    assert offenders == [], f"app/web imports app.db/app.persistence unexpectedly: {offenders}"
