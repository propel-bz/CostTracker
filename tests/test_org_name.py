"""Org-name gap closure: sonic.organisation.name (a real column) is now
selected by SonicDB.get_all_orgs() (sonic_source_adapters.py) and persisted
locally via app.persistence.org_name -- as a side effect of the regular
in-scope-org sync in app.compute.orchestrator.run_orchestrator, not a new
standalone job.

Two groups:
  - Pure-logic tests (app.compute.org_scope.resolve_in_scope_orgs,
    app.compute.orchestrator.run_orchestrator's live-resolution wiring): no
    database, always run.
  - Live-DB tests (skipped unless APP_DATABASE_URL is set/reachable, same
    `requires_db` convention as tests/test_org_warehouse_map.py): exercise
    the actual upsert/read against org_name (0013_org_name.sql).
"""
from __future__ import annotations

from datetime import date

import psycopg2
import pytest

from app.compute.org_scope import resolve_in_scope_orgs
from app.persistence.org_name import get_org_names, upsert_org_names
from tests.conftest import APP_DATABASE_URL, requires_db

PERIOD = date(2026, 7, 1)


class _FakeSonicDB:
    def __init__(self, orgs):
        self._orgs = orgs

    def get_all_orgs(self):
        return self._orgs


# ---------------------------------------------------------------------------
# Pure-logic: resolve_in_scope_orgs (full rows, incl. name) vs.
# resolve_in_scope_org_ids (ids only) share the same R5/active filter.
# ---------------------------------------------------------------------------


class TestResolveInScopeOrgs:
    def test_returns_full_rows_including_name(self):
        fake_db = _FakeSonicDB([
            {"org_id": "52", "domain": "a", "name": "Acme"},
            {"org_id": "65", "domain": "trypropelai", "name": "Trypropel AI"},
            {"org_id": "780", "domain": "propelbz", "name": "Propel BZ"},
            {"org_id": "63", "domain": "b", "name": None},
        ])
        result = resolve_in_scope_orgs(fake_db)
        assert {o["org_id"] for o in result} == {"52", "63"}
        by_id = {o["org_id"]: o for o in result}
        assert by_id["52"]["name"] == "Acme"
        assert by_id["63"]["name"] is None  # unknown name preserved as None, not fabricated

    def test_r5_orgs_excluded_from_full_rows_too(self):
        fake_db = _FakeSonicDB([
            {"org_id": "4", "domain": "trypropelai", "name": "Trypropel AI"},
            {"org_id": "9", "domain": "propelbz", "name": "Propel BZ"},
        ])
        assert resolve_in_scope_orgs(fake_db) == []

    def test_ids_producer_matches_full_rows_producer(self):
        from app.compute.org_scope import resolve_in_scope_org_ids

        fake_db = _FakeSonicDB([
            {"org_id": "598", "domain": "a", "name": "X"},
            {"org_id": "52", "domain": "b", "name": None},
        ])
        ids_from_full_rows = sorted({o["org_id"] for o in resolve_in_scope_orgs(fake_db)}, key=int)
        assert ids_from_full_rows == resolve_in_scope_org_ids(fake_db)


# ---------------------------------------------------------------------------
# Pure-logic: run_orchestrator's live-resolution wiring calls upsert_org_names
# exactly once per run, isolated from a failure (never raises, recorded into
# cell_errors["org_name_sync"]).
# ---------------------------------------------------------------------------


class TestOrchestratorWiresOrgNameSync:
    def test_conn_none_skips_sync_without_erroring(self):
        # No conn supplied -- exactly like every other isolated persistence
        # side effect in run_orchestrator, org-name sync is simply skipped
        # (no cursor is ever opened) rather than raising.
        from app.compute.orchestrator import run_orchestrator

        fake_db = _FakeSonicDB([{"org_id": "52", "domain": "a", "name": "Acme"}])
        result = run_orchestrator(period=PERIOD, sonic_db=fake_db, conn=None)
        assert "org_name_sync" not in result.cell_errors

    def test_sync_failure_is_isolated_into_cell_errors_not_raised(self, monkeypatch):
        from app.compute.orchestrator import run_orchestrator

        def _boom(conn, orgs):
            raise RuntimeError("boom")

        monkeypatch.setattr(
            "app.persistence.org_name.upsert_org_names", _boom
        )

        class _FakeConn:
            def rollback(self):
                pass

        fake_db = _FakeSonicDB([{"org_id": "52", "domain": "a", "name": "Acme"}])
        result = run_orchestrator(period=PERIOD, sonic_db=fake_db, conn=_FakeConn())
        assert "org_name_sync" in result.cell_errors
        assert "boom" in result.cell_errors["org_name_sync"]

    def test_sync_called_with_the_resolved_in_scope_orgs_full_rows(self, monkeypatch):
        from app.compute.orchestrator import run_orchestrator

        captured = {}

        def _capture(conn, orgs):
            captured["orgs"] = list(orgs)

        monkeypatch.setattr("app.persistence.org_name.upsert_org_names", _capture)

        class _FakeConn:
            def rollback(self):
                pass

        fake_db = _FakeSonicDB([
            {"org_id": "52", "domain": "a", "name": "Acme"},
            {"org_id": "65", "domain": "trypropelai", "name": "Trypropel AI"},
        ])
        run_orchestrator(period=PERIOD, sonic_db=fake_db, conn=_FakeConn())
        assert {o["org_id"] for o in captured["orgs"]} == {"52"}  # R5 org never reaches the sync


# ---------------------------------------------------------------------------
# Live-DB: real upsert/read against org_name (0013_org_name.sql)
# ---------------------------------------------------------------------------

_ORG_A = 90601
_ORG_B = 90602
_ORG_NO_NAME = 90603
_SENTINEL_ORG_IDS = [_ORG_A, _ORG_B, _ORG_NO_NAME]


@pytest.fixture()
def db_conn():
    from app.db.migrate import run_migrations

    run_migrations(dsn=APP_DATABASE_URL)
    conn = psycopg2.connect(APP_DATABASE_URL)

    def _clean_sentinel_rows():
        with conn.cursor() as cur:
            cur.execute("DELETE FROM org_name WHERE org_id = ANY(%s)", (_SENTINEL_ORG_IDS,))
        conn.commit()

    _clean_sentinel_rows()
    yield conn
    _clean_sentinel_rows()
    conn.close()


@requires_db
class TestOrgNameLiveDB:
    def test_upsert_then_read_round_trips(self, db_conn):
        upsert_org_names(db_conn, [
            {"org_id": str(_ORG_A), "domain": "a", "name": "Acme Corp"},
            {"org_id": str(_ORG_B), "domain": "b", "name": "Beta Inc"},
        ])
        db_conn.commit()
        names = get_org_names(db_conn, [_ORG_A, _ORG_B])
        assert names == {str(_ORG_A): "Acme Corp", str(_ORG_B): "Beta Inc"}

    def test_unknown_null_name_stored_and_returned_as_none_not_fabricated(self, db_conn):
        upsert_org_names(db_conn, [{"org_id": str(_ORG_NO_NAME), "domain": "c", "name": None}])
        db_conn.commit()
        names = get_org_names(db_conn, [_ORG_NO_NAME])
        assert names == {str(_ORG_NO_NAME): None}

    def test_reupsert_updates_name_in_place_no_duplicate_row(self, db_conn):
        upsert_org_names(db_conn, [{"org_id": str(_ORG_A), "domain": "a", "name": "Old Name"}])
        db_conn.commit()
        upsert_org_names(db_conn, [{"org_id": str(_ORG_A), "domain": "a", "name": "New Name"}])
        db_conn.commit()

        with db_conn.cursor() as cur:
            cur.execute("SELECT count(*) FROM org_name WHERE org_id = %s", (_ORG_A,))
            (count,) = cur.fetchone()
        assert count == 1

        names = get_org_names(db_conn, [_ORG_A])
        assert names[str(_ORG_A)] == "New Name"

    def test_get_org_names_omits_org_ids_never_synced(self, db_conn):
        # An org_id genuinely absent from org_name (never synced) is simply
        # absent from the returned dict -- distinct from a synced-but-
        # nameless org (present with value None).
        names = get_org_names(db_conn, [999999999])
        assert names == {}

    def test_upsert_empty_list_is_a_noop(self, db_conn):
        upsert_org_names(db_conn, [])  # must not raise / open a cursor against no rows
        assert get_org_names(db_conn, []) == {}
