"""T6 AC1 / AC3 -- behavioral proof that worker.db.sonic enforces read-only +
a bounded statement_timeout.

These tests run against a local, disposable Postgres double (NOT Sonic
prod) so that proving "a write fails" never risks an actual write attempt
against the real Sonic production database. The double is seeded by the T6
completion report's setup commands; see that report for the exact
CREATE ROLE/DATABASE statements. Tests are skipped automatically if the
double isn't reachable (e.g. in an environment without the local docker
Postgres container), so this suite is safe to run anywhere.

Real-Sonic-prod evidence (session actually goes read-only + timeout applies
on the genuine SONIC_DATABASE_URL) is captured separately in the T6
completion report via a read-only introspection query -- deliberately not
as an automated test, since that would require shipping the real DSN
through CI/test config.
"""

from __future__ import annotations

import os

import psycopg2
import psycopg2.errors
import pytest

from worker import config
from worker.db import sonic

# A local, disposable Postgres double whose role DOES have write grants
# (mimicking a misconfigured/over-permissioned Sonic role) -- the read-only
# enforcement must block writes regardless of the role's own grants.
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
        "T6 completion report for the docker setup used to create it."
    ),
)


@pytest.fixture()
def sonic_env(monkeypatch):
    monkeypatch.delenv("SONIC_DATABASE_URL", raising=False)
    monkeypatch.delenv("SONIC_DATABASE_REPLICA_URL", raising=False)
    monkeypatch.delenv("SONIC_STATEMENT_TIMEOUT_MS", raising=False)
    monkeypatch.setattr(config, "load_dotenv", lambda path=".env": None)
    monkeypatch.setenv("SONIC_DATABASE_URL", LOCAL_WRITABLE_DSN)


@requires_local_double
def test_insert_fails_even_though_role_has_write_grants(sonic_env):
    with sonic.sonic_connection() as conn:
        with conn.cursor() as cur:
            with pytest.raises(psycopg2.errors.ReadOnlySqlTransaction):
                cur.execute("INSERT INTO scratch_writable (val) VALUES ('should not land');")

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
def test_update_fails(sonic_env):
    with sonic.sonic_connection() as conn:
        with conn.cursor() as cur:
            with pytest.raises(psycopg2.errors.ReadOnlySqlTransaction):
                cur.execute("UPDATE scratch_writable SET val = 'x';")


@requires_local_double
def test_ddl_fails(sonic_env):
    with sonic.sonic_connection() as conn:
        with conn.cursor() as cur:
            with pytest.raises(psycopg2.errors.ReadOnlySqlTransaction):
                cur.execute("CREATE TABLE should_not_exist (id serial);")


@requires_local_double
def test_select_succeeds(sonic_env):
    with sonic.sonic_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT 1;")
            assert cur.fetchone() == (1,)


@requires_local_double
def test_statement_timeout_is_enforced(monkeypatch, sonic_env):
    monkeypatch.setenv("SONIC_STATEMENT_TIMEOUT_MS", "200")
    with sonic.sonic_connection() as conn:
        with conn.cursor() as cur:
            with pytest.raises(psycopg2.errors.QueryCanceled):
                cur.execute("SELECT pg_sleep(2);")


@requires_local_double
def test_connection_reports_readonly_and_timeout(monkeypatch, sonic_env):
    # Use a non-round-second override so Postgres can't normalize the
    # display (e.g. "30000ms" -> "30s"), keeping the assertion exact.
    monkeypatch.setenv("SONIC_STATEMENT_TIMEOUT_MS", "12345")
    with sonic.sonic_connection() as conn:
        assert conn.readonly is True
        with conn.cursor() as cur:
            cur.execute("SHOW statement_timeout;")
            assert cur.fetchone()[0] == "12345ms"


def test_missing_credential_raises_clear_error(monkeypatch):
    monkeypatch.delenv("SONIC_DATABASE_URL", raising=False)
    monkeypatch.delenv("SONIC_DATABASE_REPLICA_URL", raising=False)
    monkeypatch.setattr(config, "load_dotenv", lambda path=".env": None)
    with pytest.raises(config.MissingSonicCredentialError):
        sonic.open_sonic_connection()
