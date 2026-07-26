"""db-safety-auditor fix (2026-07-24) -- behavioral proof that
poc_org_cost_allocation.py's own psycopg2.connect() calls against Sonic now
carry the IDENTICAL read-only + bounded-statement_timeout guarantees
worker/db/sonic.py::open_sonic_connection() enforces for every other Sonic
caller in this repo (mirrors tests/test_sonic_connection.py's pattern
exactly, same local disposable Postgres double, same test names/shape).

Before this fix, poc_org_cost_allocation.py's SonicDB.__init__ and
resolve_session_to_org() each opened their own bare `psycopg2.connect(dsn)`
against SONIC_DATABASE_URL, with no session-level read-only enforcement and
no statement_timeout -- a second, unenforced entry point to real Sonic
production credentials. Both now route through this file's
`_open_readonly_sonic_connection()` helper, which applies the same
`conn.set_session(readonly=True, autocommit=True)` and
`SET statement_timeout` worker/db/sonic.py applies, reusing
worker.config.get_statement_timeout_ms() (SONIC_STATEMENT_TIMEOUT_MS) as the
single source of truth for the bound.

These tests run against a local, disposable Postgres double (NOT Sonic
prod) so that proving "a write fails" never risks an actual write attempt
against the real Sonic production database. Tests are skipped automatically
if the double isn't reachable.
"""

from __future__ import annotations

import os
import sys

import psycopg2
import psycopg2.errors
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import poc_org_cost_allocation as poc  # noqa: E402

# Same local double as tests/test_sonic_connection.py -- a role that DOES
# have write grants (mimicking a misconfigured/over-permissioned Sonic
# role), so the read-only enforcement must be the thing blocking a write,
# not the double's own grants.
LOCAL_WRITABLE_DSN = os.environ.get(
    "T6_TEST_WRITABLE_DSN",
    "postgresql://t6_test_role:test_pw_only_local@localhost:5432/t6_readonly_test",
)


def _double_reachable() -> bool:
    try:
        conn = psycopg2.connect(LOCAL_WRITABLE_DSN, connect_timeout=3)
        conn.close()
        return True
    except Exception:
        return False


requires_local_double = pytest.mark.skipif(
    not _double_reachable(),
    reason=(
        "Local Postgres double (T6_TEST_WRITABLE_DSN) not reachable -- see "
        "tests/test_sonic_connection.py for the docker setup used to create it."
    ),
)


@requires_local_double
def test_open_readonly_sonic_connection_rejects_insert():
    conn = poc._open_readonly_sonic_connection(LOCAL_WRITABLE_DSN)
    try:
        with conn.cursor() as cur:
            with pytest.raises(psycopg2.errors.ReadOnlySqlTransaction):
                cur.execute("INSERT INTO scratch_writable (val) VALUES ('should not land');")
    finally:
        conn.close()

    # Confirm independently (fresh, unrestricted connection) that nothing
    # was actually written.
    verify_conn = psycopg2.connect(LOCAL_WRITABLE_DSN)
    try:
        with verify_conn.cursor() as cur:
            cur.execute("SELECT count(*) FROM scratch_writable;")
            assert cur.fetchone()[0] == 0
    finally:
        verify_conn.close()


@requires_local_double
def test_open_readonly_sonic_connection_rejects_ddl():
    conn = poc._open_readonly_sonic_connection(LOCAL_WRITABLE_DSN)
    try:
        with conn.cursor() as cur:
            with pytest.raises(psycopg2.errors.ReadOnlySqlTransaction):
                cur.execute("CREATE TABLE should_not_exist (id serial);")
    finally:
        conn.close()


@requires_local_double
def test_open_readonly_sonic_connection_allows_select():
    conn = poc._open_readonly_sonic_connection(LOCAL_WRITABLE_DSN)
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT 1;")
            assert cur.fetchone() == (1,)
    finally:
        conn.close()


@requires_local_double
def test_open_readonly_sonic_connection_reports_readonly_and_default_timeout(monkeypatch):
    monkeypatch.delenv("SONIC_STATEMENT_TIMEOUT_MS", raising=False)
    conn = poc._open_readonly_sonic_connection(LOCAL_WRITABLE_DSN)
    try:
        assert conn.readonly is True
        with conn.cursor() as cur:
            cur.execute("SHOW statement_timeout;")
            assert cur.fetchone()[0] == "30s"  # DEFAULT_STATEMENT_TIMEOUT_MS = 30_000ms
    finally:
        conn.close()


@requires_local_double
def test_open_readonly_sonic_connection_honors_statement_timeout_override(monkeypatch):
    # Non-round-second override so Postgres can't normalize the display,
    # keeping the assertion exact -- same trick test_sonic_connection.py uses.
    monkeypatch.setenv("SONIC_STATEMENT_TIMEOUT_MS", "12345")
    conn = poc._open_readonly_sonic_connection(LOCAL_WRITABLE_DSN)
    try:
        with conn.cursor() as cur:
            cur.execute("SHOW statement_timeout;")
            assert cur.fetchone()[0] == "12345ms"
    finally:
        conn.close()


@requires_local_double
def test_open_readonly_sonic_connection_enforces_timeout_on_slow_query(monkeypatch):
    monkeypatch.setenv("SONIC_STATEMENT_TIMEOUT_MS", "200")
    conn = poc._open_readonly_sonic_connection(LOCAL_WRITABLE_DSN)
    try:
        with conn.cursor() as cur:
            with pytest.raises(psycopg2.errors.QueryCanceled):
                cur.execute("SELECT pg_sleep(2);")
    finally:
        conn.close()


@requires_local_double
def test_sonic_db_class_routes_through_the_readonly_helper():
    """SonicDB.__init__(dsn) -- the exact path the db-safety-auditor gate
    flagged -- must produce a connection with the same guarantees, not a
    bare psycopg2.connect()."""
    db = poc.SonicDB(LOCAL_WRITABLE_DSN)
    try:
        assert db._conn.readonly is True
        with db._conn.cursor() as cur:
            with pytest.raises(psycopg2.errors.ReadOnlySqlTransaction):
                cur.execute("INSERT INTO scratch_writable (val) VALUES ('should not land');")
    finally:
        db._conn.close()
