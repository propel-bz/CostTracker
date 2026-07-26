"""Read-only connection to Sonic production Postgres (`proddashboarddatabase`).

plan.md I1 / ADR-0001: the worker reads Sonic prod strictly read-only, using
a read-only role plus a bounded statement_timeout, preferring a read replica
if one is configured. This module is the single choke point for that
connection -- every future caller (T7's source adapters) must go through
`sonic_connection()` / `open_sonic_connection()` rather than opening its own
`psycopg2.connect()` to Sonic, so the guarantees below apply everywhere.

Defense in depth, applied on every connection this module opens, regardless
of what the underlying DSN's role actually grants:
  1. The DSN's Postgres role is expected to be provisioned read-only in
     Sonic prod itself (deploy precondition -- see DEPLOYMENT.md; this code
     cannot create/alter Sonic prod roles, that is Sonic's DBA's action).
  2. On top of that, this module puts every session into a read-only
     transaction mode itself (`conn.set_session(readonly=True)`), so a
     write fails even if the role's grants were ever misconfigured.
  3. A bounded `statement_timeout` (SONIC_STATEMENT_TIMEOUT_MS, default
     30s) is set on every session so a runaway read can never hang the
     worker or hold a lock on Sonic prod.
"""

from __future__ import annotations

import logging
from contextlib import contextmanager
from typing import Iterator

import psycopg2
from psycopg2.extensions import connection as PGConnection

from worker.config import get_sonic_dsn, get_statement_timeout_ms

logger = logging.getLogger(__name__)


def _redact(dsn: str) -> str:
    """Return `dsn` with any embedded user:password stripped, for logging."""
    if "://" not in dsn or "@" not in dsn:
        return dsn
    scheme, _, rest = dsn.partition("://")
    creds, sep, host_and_rest = rest.partition("@")
    if not sep:
        return dsn
    return f"{scheme}://***:***@{host_and_rest}"


def open_sonic_connection() -> PGConnection:
    """Open a single read-only connection to Sonic prod (or its replica).

    Raises worker.config.MissingSonicCredentialError if no DSN is
    configured, and whatever psycopg2 raises (e.g. OperationalError) if the
    connection itself fails. Any subsequent write attempt on the returned
    connection raises psycopg2.errors.ReadOnlySqlTransaction (or a
    permission error, if the role also lacks the grant) -- never succeeds.
    """
    dsn, is_replica = get_sonic_dsn()
    timeout_ms = get_statement_timeout_ms()

    conn = psycopg2.connect(dsn)
    # Must be called before any other query on the connection (psycopg2
    # requirement) -- this is the first thing done after connect().
    conn.set_session(readonly=True, autocommit=True)

    with conn.cursor() as cur:
        # statement_timeout takes an integer (ms) or an interval string;
        # SET does not support bind parameters, so the already-validated
        # int is interpolated directly -- get_statement_timeout_ms() only
        # ever returns an int, so this is not string/SQL injectable.
        cur.execute(f"SET statement_timeout = {int(timeout_ms)};")

    logger.info(
        "sonic_db.connected dsn=%s replica=%s statement_timeout_ms=%s readonly=%s",
        _redact(dsn), is_replica, timeout_ms, conn.readonly,
    )
    return conn


@contextmanager
def sonic_connection() -> Iterator[PGConnection]:
    """Context-manager form: `with sonic_connection() as conn: ...`.

    Closes the connection on exit (success or error) so the worker never
    accumulates idle connections against Sonic prod across runs.
    """
    conn = open_sonic_connection()
    try:
        yield conn
    finally:
        conn.close()
