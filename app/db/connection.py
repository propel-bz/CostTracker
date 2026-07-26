"""Connection helper for the app-owned datastore (ADR-0001).

This is a *separate* PostgreSQL database from Sonic production
(`SONIC_DATABASE_URL`, used by poc_org_cost_allocation.py / the future
ingestion worker). The app-owned datastore is configured exclusively via
APP_DATABASE_URL so the two are never confused.
"""
from __future__ import annotations

import os
from typing import Optional

import psycopg2
from psycopg2.extensions import connection as PGConnection


def get_app_db_url() -> str:
    url = os.environ.get("APP_DATABASE_URL")
    if not url:
        raise RuntimeError(
            "APP_DATABASE_URL is not set. This must point at the app-owned "
            "datastore (ADR-0001) -- a database separate from "
            "SONIC_DATABASE_URL. Refusing to guess or fall back to prod."
        )
    return url


def get_connection(dsn: Optional[str] = None) -> PGConnection:
    """Open a new connection to the app-owned datastore.

    Pass `dsn` explicitly in tests/tools; falls back to APP_DATABASE_URL.
    """
    return psycopg2.connect(dsn or get_app_db_url())
