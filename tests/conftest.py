from __future__ import annotations

import atexit
import os
import subprocess
import sys
import time
import uuid
from typing import Optional

import pytest

from app.db.migrate import run_migrations
from worker.config import load_dotenv

# (#11, 2026-07-26 audit) `.env` must be loaded BEFORE `_resolve_test_database_url()`
# reads `os.environ.get("APP_DATABASE_URL")` as its "are DB-backed tests meant to run
# this session" signal (see that function's own docstring/comments below) -- otherwise
# a bare `pytest -q` with no manual `export` silently treats a real, `.env`-configured
# APP_DATABASE_URL as "not configured" and skips every DB-backed test with no hint why.
# Reusing `worker.config.load_dotenv` (not python-dotenv, no new dependency) matches
# every other module in this codebase's `.env` convention and, like all of them, only
# ever populates keys not already set in this process's environment -- an operator's
# real exported `APP_DATABASE_URL` still wins, and `.env` on disk is never written to.
load_dotenv()

# ---------------------------------------------------------------------------
# INC-001 (Symptom 2, 2026-07-20, specs/001-sonic-cost-dashboard/tasks.md):
# the shared standing `APP_DATABASE_URL` app-owned datastore is the SAME
# database the live `app.web`/`worker` processes read from. This file used
# to hand that literal DSN straight to every test in the suite
# (`APP_DATABASE_URL = os.environ.get("APP_DATABASE_URL")`, connected to
# directly by `db_conn`). Several test files' fixtures TRUNCATEd
# `cost_fact`/`job_run`/`manual_bill_total` with no teardown against that
# same DSN -- QA live-reproduced this during its own verification of an
# earlier, narrower fix (an `org_warehouse_map` leak): an ordinary
# `pytest -q` run wiped `cost_fact` from 13 real orgs to 0 rows and deleted
# the live succeeded `job_run` row, taking the live dashboard to 0 orgs / a
# `failed` job status until a manual `/api/refresh` restored it.
#
# Fix -- option (a) from that incident record, preferred over patching every
# test file's fixture individually with sentinel IDs (option (b), the
# fallback pattern `tests/test_org_warehouse_map.py` /
# `tests/test_storage_shared_infra.py` already use against the shared DB for
# a narrower, already-fixed symptom): this module resolves the test suite's
# database target to a genuinely separate, disposable Postgres instance --
# NEVER the live `APP_DATABASE_URL` value from `.env` -- and overrides
# `os.environ["APP_DATABASE_URL"]` (this pytest PROCESS's own in-memory env
# only; `.env` on disk is never touched, and the live `app.web`/`worker`
# processes each load `.env` independently at their own startup, so they are
# completely unaffected) before any sibling test module is imported.
#
# Every test file in this suite -- whether it imports
# `APP_DATABASE_URL`/`requires_db` from this module, or independently reads
# `os.environ.get("APP_DATABASE_URL")` itself (about a dozen files do, as of
# this fix, following the same pre-existing convention) -- transparently
# targets the isolated DB with ZERO per-file changes required, for every
# current AND future test file alike. This relies on one hard pytest
# guarantee: a directory's `conftest.py` is always imported before any
# sibling test module in that directory is collected, so the override below
# always lands before any test module's own module-level
# `os.environ.get("APP_DATABASE_URL")` executes. `worker.config.load_dotenv`
# (used by app/web/worker code paths some tests exercise) never overwrites
# an already-set os.environ key, so it cannot silently undo this override
# mid-run either.
#
# Resolution order:
#   1. `TEST_DATABASE_URL` already set -> use it verbatim, no docker spin-up
#      (CI, or an operator who already provisioned a separate test DB; no
#      such convention existed anywhere in this codebase before this fix --
#      grepped for it first, per the incident record's own instruction).
#   2. Otherwise, if a real `APP_DATABASE_URL` is configured at all (signals
#      "DB-backed tests are meant to run this session") and `docker` is on
#      PATH -> spin up a throwaway `postgres:16` container, uniquely named
#      per session (`trypropel-pytest-ephemeral-<uuid>`), with an
#      auto-assigned host port bound to 127.0.0.1 only
#      (`-p 127.0.0.1::5432`) so it can never collide with the many other
#      throwaway `trypropel-*`/`t*-qa-*` Postgres containers already
#      observed concurrently on this shared, non-worktree-isolated host --
#      see worker/DEPLOYMENT.md's F8 section -- and never reuses the named,
#      persistent `trypropel-standing-appdb` container that F8 provisions.
#      Torn down at interpreter exit (`atexit`) and at `pytest_unconfigure`.
#   3. If neither applies (no docker, or the container fails to come up and
#      accept connections within the timeout) -> resolve to NO dsn at all.
#      `requires_db`-marked tests skip, exactly like "APP_DATABASE_URL not
#      set" behaved before this fix. This path NEVER falls back to the real
#      `APP_DATABASE_URL` -- fail-closed, not fail-open, is the entire point
#      of this fix; a quieter skip is an acceptable cost, a live data wipe
#      is not.
# ---------------------------------------------------------------------------

_ephemeral_container_name: Optional[str] = None


def _docker_available() -> bool:
    from shutil import which

    return which("docker") is not None


def _discover_host_port(container_name: str) -> Optional[int]:
    for _ in range(20):
        try:
            result = subprocess.run(
                ["docker", "port", container_name, "5432/tcp"],
                check=True, capture_output=True, text=True, timeout=10,
            )
            line = result.stdout.strip().splitlines()[0]  # e.g. "127.0.0.1:54321"
            return int(line.rsplit(":", 1)[-1])
        except Exception:
            time.sleep(0.25)
    return None


def _wait_for_postgres_ready(dsn: str, timeout_seconds: int) -> bool:
    import psycopg2

    deadline = time.monotonic() + timeout_seconds
    last_exc: Optional[Exception] = None
    while time.monotonic() < deadline:
        try:
            conn = psycopg2.connect(dsn, connect_timeout=3)
            conn.close()
            return True
        except Exception as exc:
            last_exc = exc
            time.sleep(0.4)
    if last_exc:
        print(f"tests/conftest.py: last connection error while waiting for readiness: {last_exc}", file=sys.stderr)
    return False


def _stop_ephemeral_test_db() -> None:
    global _ephemeral_container_name
    name, _ephemeral_container_name = _ephemeral_container_name, None
    if not name:
        return
    subprocess.run(["docker", "rm", "-f", name], capture_output=True, text=True, timeout=30)


def _start_ephemeral_test_db() -> Optional[str]:
    """Start a throwaway postgres:16 container and return its DSN, or None on
    any failure. NEVER raises and NEVER returns the real APP_DATABASE_URL --
    callers must treat None as "skip DB-backed tests this run", the safe
    default per INC-001."""
    global _ephemeral_container_name

    if not _docker_available():
        print(
            "tests/conftest.py: docker not found on PATH -- cannot start an isolated ephemeral "
            "test database. DB-backed tests will be SKIPPED this run rather than risk touching "
            "the shared APP_DATABASE_URL (INC-001). Set TEST_DATABASE_URL to point at an "
            "already-provisioned separate database to run them anyway.",
            file=sys.stderr,
        )
        return None

    name = f"trypropel-pytest-ephemeral-{uuid.uuid4().hex[:12]}"
    password = "pytest-ephemeral"
    dbname = "sonic_cost_dashboard_test"

    try:
        subprocess.run(
            [
                "docker", "run", "-d", "--rm",
                "--name", name,
                "-p", "127.0.0.1::5432",
                "-e", f"POSTGRES_PASSWORD={password}",
                "-e", f"POSTGRES_DB={dbname}",
                "postgres:16",
            ],
            check=True, capture_output=True, text=True, timeout=90,
        )
    except Exception as exc:
        print(
            f"tests/conftest.py: failed to start ephemeral test Postgres container: {exc}. "
            "DB-backed tests will be SKIPPED this run (never falling back to the shared "
            "APP_DATABASE_URL -- INC-001).",
            file=sys.stderr,
        )
        return None

    _ephemeral_container_name = name
    atexit.register(_stop_ephemeral_test_db)

    port = _discover_host_port(name)
    if port is None:
        print(
            f"tests/conftest.py: started {name} but could not discover its mapped host port. "
            "DB-backed tests will be SKIPPED this run.",
            file=sys.stderr,
        )
        _stop_ephemeral_test_db()
        return None

    dsn = f"postgresql://postgres:{password}@127.0.0.1:{port}/{dbname}"

    if not _wait_for_postgres_ready(dsn, timeout_seconds=30):
        print(
            f"tests/conftest.py: {name} did not become ready to accept connections within 30s. "
            "DB-backed tests will be SKIPPED this run.",
            file=sys.stderr,
        )
        _stop_ephemeral_test_db()
        return None

    print(
        f"tests/conftest.py: DB-backed tests will run against isolated ephemeral container "
        f"{name!r} (127.0.0.1:{port}), NOT the shared APP_DATABASE_URL (INC-001).",
        file=sys.stderr,
    )
    return dsn


def _resolve_test_database_url() -> Optional[str]:
    explicit = os.environ.get("TEST_DATABASE_URL")
    if explicit:
        print(
            f"tests/conftest.py: TEST_DATABASE_URL is set -- using it verbatim for DB-backed "
            f"tests, no ephemeral container started.",
            file=sys.stderr,
        )
        return explicit

    # Signal only -- the literal value is NEVER used to open a connection.
    # Snapshotted before this module overrides os.environ["APP_DATABASE_URL"]
    # below, so this reads whatever the invoking shell/.env actually set.
    real_app_db_configured = bool(os.environ.get("APP_DATABASE_URL"))
    if not real_app_db_configured:
        return None  # no DB configured at all -- preserves the pre-fix skip behavior

    dsn = _start_ephemeral_test_db()
    if dsn:
        os.environ["TEST_DATABASE_URL"] = dsn  # visible to any downstream tooling/subprocess
    return dsn


APP_DATABASE_URL = _resolve_test_database_url()

# The structural half of the fix: every OTHER test module in this suite that
# reads `os.environ.get("APP_DATABASE_URL")` directly (its own
# long-established, independent convention -- not something this fix
# rewrites file-by-file) must see this SAME isolated value, never the real
# one. Safe because it mutates only this pytest process's own os.environ,
# never `.env` on disk.
os.environ["APP_DATABASE_URL"] = APP_DATABASE_URL or ""

if APP_DATABASE_URL:
    run_migrations(dsn=APP_DATABASE_URL)  # fail fast here, not deep inside the first test's fixture

requires_db = pytest.mark.skipif(
    not APP_DATABASE_URL,
    reason="No isolated test database available -- either TEST_DATABASE_URL must be set, or "
    "docker must be on PATH to start an ephemeral postgres:16 container (INC-001: DB-backed "
    "tests never run against the shared APP_DATABASE_URL). See tests/README or the T14 "
    "completion report for background on the app-owned datastore itself.",
)


def pytest_unconfigure(config):  # noqa: ARG001 -- pytest hook signature
    _stop_ephemeral_test_db()


@pytest.fixture()
def db_conn():
    import psycopg2

    run_migrations(dsn=APP_DATABASE_URL)
    conn = psycopg2.connect(APP_DATABASE_URL)
    with conn.cursor() as cur:
        cur.execute("TRUNCATE manual_bill_total RESTART IDENTITY")
    conn.commit()
    yield conn
    conn.close()
