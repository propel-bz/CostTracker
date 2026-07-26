"""T4 -- Verified org -> warehouse-schema mapping (org_warehouse_map).

Two groups:
  - Pure-logic tests (app.verification.org_warehouse_verification): no
    database, always run. Exercise the verification *decision* against
    fabricated SonicOrg/SchemaFacts, covering exactly the branches the T4
    completion report's live run hit (active mapping, no pg_namespace
    entry, empty/placeholder namespace, backlink corroboration, backlink
    contradiction) plus R5 exclusion.
  - Live-DB tests (skipped unless APP_DATABASE_URL is set/reachable, same
    `requires_db` convention as tests/test_app_datastore_schema.py):
    exercise the actual upsert against org_warehouse_map (T5's table,
    0006_org_warehouse_map.sql), proving T4 AC1/AC2/AC4 structurally:
    verified_by/verified_at are always set, every in-scope org gets exactly
    one active row (schema or no-schema), and re-running is idempotent.
"""
from __future__ import annotations

import psycopg2
import pytest

from app.persistence.org_warehouse_map import (
    GENUINE_F3_VERIFIED_BY,
    OrgWarehouseMapping,
    get_active_mapping,
    upsert_org_warehouse_mapping,
)
from app.verification.org_warehouse_verification import (
    EXCLUDED_ORG_IDS,
    SchemaFacts,
    SonicOrg,
    in_scope_orgs,
    verify_all,
    verify_org,
)
from tests.conftest import APP_DATABASE_URL, requires_db


def test_costs_api_and_cli_agree_on_the_genuine_f3_verified_by_marker():
    """`app/web/costs_api.py` deliberately duplicates this constant (rather
    than importing app.persistence -- forbidden for app/web by
    tests/test_web_skeleton.py::test_web_package_imports_nothing_from_
    persistence_or_db_layer) so its org-scope readers (`_org_warehouse_map_
    org_ids`/`org_is_known`) can filter out any non-F3 writer's row. This
    test is the structural guard against the two copies silently drifting
    apart -- if `app/cli/verify_org_warehouse_map.py`'s real tool ever
    changes what it writes without this one also changing, the live
    dashboard's filter would silently stop recognizing genuine F3 rows (or
    worse, keep accepting a now-stale marker)."""
    from app.cli.verify_org_warehouse_map import VERIFIED_BY as cli_verified_by
    from app.web.costs_api import GENUINE_F3_VERIFIED_BY as costs_api_verified_by

    assert cli_verified_by == GENUINE_F3_VERIFIED_BY == costs_api_verified_by

# ---------------------------------------------------------------------------
# Pure-logic tests -- no database
# ---------------------------------------------------------------------------


def _org(org_id: int, domain: str, active: bool = True) -> SonicOrg:
    return SonicOrg(org_id=org_id, domain=domain, name=f"Org {org_id}", active=active)


def test_in_scope_excludes_65_and_780():
    orgs = [_org(52, "tryedencom"), _org(65, "trypropelai"), _org(780, "propelbz")]
    scoped = in_scope_orgs(orgs)
    assert {o.org_id for o in scoped} == {52}
    assert EXCLUDED_ORG_IDS == frozenset({65, 780})


def test_in_scope_excludes_r5_domain_on_a_non_legacy_numeric_id():
    """Regression guard (qa-engineer retry-2 finding on C1): the dev-host
    Sonic instance assigns `trypropelai` org_id=4, not 65 -- a numeric-id-only
    filter matches zero rows there and lets the R5-excluded org leak into
    `in_scope_orgs`'s result for both real callers of this function
    (app/cli/verify_org_warehouse_map.py, app/cli/sc2_coverage_check.py).
    `in_scope_orgs` must exclude by DOMAIN regardless of numeric org_id."""
    orgs = [_org(52, "tryedencom"), _org(4, "trypropelai"), _org(9001, "propelbz")]
    scoped = in_scope_orgs(orgs)
    assert {o.org_id for o in scoped} == {52}


def test_in_scope_excludes_inactive_orgs():
    orgs = [_org(52, "tryedencom", active=True), _org(99, "inactiveco", active=False)]
    scoped = in_scope_orgs(orgs)
    assert {o.org_id for o in scoped} == {52}


def test_verify_org_active_mapping_when_schema_exists_with_tables():
    org = _org(52, "tryedencom")
    facts = {"tryedencom": SchemaFacts(exists_in_pg_namespace=True, table_count=36)}
    result = verify_org(org, facts)
    assert result.warehouse_schema == "tryedencom"
    assert "36 tables" in result.evidence


def test_verify_org_no_schema_when_pg_namespace_entry_absent():
    org = _org(54, "tradesmartonlinein")
    result = verify_org(org, schema_facts={})
    assert result.warehouse_schema is None
    assert "no pg_namespace schema" in result.evidence


def test_verify_org_no_schema_when_namespace_is_empty_placeholder():
    """The exact case behind RK2/RK3: a namespace exists (so a naive
    'schema in pg_namespace => has a warehouse' check would wrongly treat
    this as mapped) but contains zero tables -- verified as no-schema so
    T10/T11 block instead of silently computing ~0 bytes."""
    org = _org(58, "xbnkapp")
    facts = {"xbnkapp": SchemaFacts(exists_in_pg_namespace=True, table_count=0)}
    result = verify_org(org, facts)
    assert result.warehouse_schema is None
    assert "0 tables" in result.evidence


def test_verify_org_corroborated_by_matching_org_id_backlink():
    org = _org(60, "fsale")
    facts = {"fsale": SchemaFacts(exists_in_pg_namespace=True, table_count=6, org_id_backlink=60)}
    result = verify_org(org, facts)
    assert result.warehouse_schema == "fsale"
    assert "corroborated by an org_id backlink" in result.evidence


def test_verify_org_refuses_mapping_when_backlink_contradicts_domain_match():
    """A domain-string match alone is never sufficient if the warehouse
    itself records a different org_id -- must not silently trust the
    string (T4 AC1's whole point)."""
    org = _org(52, "tryedencom")
    facts = {"tryedencom": SchemaFacts(exists_in_pg_namespace=True, table_count=36, org_id_backlink=999)}
    result = verify_org(org, facts)
    assert result.warehouse_schema is None
    assert "does NOT match" in result.evidence


def test_verify_all_covers_every_in_scope_org_exactly_once():
    orgs = [
        _org(52, "tryedencom"),
        _org(54, "tradesmartonlinein"),
        _org(65, "trypropelai"),  # excluded (R5)
        _org(780, "propelbz"),  # excluded (R5)
    ]
    facts = {
        "tryedencom": SchemaFacts(exists_in_pg_namespace=True, table_count=36),
        "tradesmartonlinein": SchemaFacts(exists_in_pg_namespace=True, table_count=0),
    }
    results = verify_all(orgs, facts)
    assert {r.org_id for r in results} == {52, 54}
    by_org = {r.org_id: r for r in results}
    assert by_org[52].warehouse_schema == "tryedencom"
    assert by_org[54].warehouse_schema is None  # no-schema state, still present (AC2)


# ---------------------------------------------------------------------------
# Live-DB tests -- require APP_DATABASE_URL (see tests/README / T14, T4
# completion reports for how to stand one up locally with Docker)
# ---------------------------------------------------------------------------


# Sentinel org_id block for this file's live-DB fixture, following the same
# per-file-range convention tests/test_costs_api.py's module docstring
# establishes (90001-90099/90201-90209/90501-90509/90701-90799 etc, each
# file getting its own non-overlapping block). Deliberately chosen to NEVER
# collide with a real Sonic org_id.
#
# This fixture used to write directly to REAL production org_ids
# 52/58/61/63/999 (Eden Health, Xbnk, Kiaora, Weglow, at the time this was
# written) with NO teardown, and TRUNCATEd the entire org_warehouse_map
# table on every setup -- silently destroying every other org's genuine F3
# verification state on the shared APP_DATABASE_URL the live dashboard
# reads from, then leaving these fake/overwritten rows behind for any
# concurrent or subsequent live request to render. qa-engineer live-
# reproduced this: a concurrent `pytest -q` run repopulated org_ids 1/2 with
# `verified_by='test-suite'` onto the live `/totals` view within minutes of
# them being manually cleaned up, and this file's `test_no_schema_state_is_
# recorded_not_absent` test in particular could overwrite a REAL org's
# genuine "has a warehouse schema" verification with a false "no schema"
# state. Fixed by (a) never truncating the shared table, only deleting rows
# this fixture's own tests write, and (b) using this sentinel block instead
# of real org_ids, so a stray/failed cleanup can never look like real F3
# data. See app/persistence/org_warehouse_map.py / app/web/costs_api.py for
# the companion read-side defense-in-depth fix (verified_by filtering).
_ORG_UPSERT = 90401
_ORG_NO_SCHEMA = 90402
_ORG_NEVER_VERIFIED = 90403
_ORG_IDEMPOTENT = 90404
_ORG_UNIQUE_INDEX = 90405
_SENTINEL_ORG_IDS = [_ORG_UPSERT, _ORG_NO_SCHEMA, _ORG_NEVER_VERIFIED, _ORG_IDEMPOTENT, _ORG_UNIQUE_INDEX]


@pytest.fixture()
def db_conn():
    from app.db.migrate import run_migrations

    run_migrations(dsn=APP_DATABASE_URL)
    conn = psycopg2.connect(APP_DATABASE_URL)

    def _clean_sentinel_rows():
        with conn.cursor() as cur:
            cur.execute(
                "DELETE FROM org_warehouse_map WHERE org_id = ANY(%s)", (_SENTINEL_ORG_IDS,)
            )
        conn.commit()

    _clean_sentinel_rows()  # defensive: clear residue from any prior crashed/interrupted run
    yield conn
    _clean_sentinel_rows()  # teardown: never leave this file's rows behind for a live request
    conn.close()


@requires_db
def test_upsert_writes_verified_by_and_verified_at(db_conn):
    mapping = OrgWarehouseMapping(org_id=_ORG_UPSERT, warehouse_schema="tryedencom", verified_by="test-suite")
    was_insert = upsert_org_warehouse_mapping(db_conn, mapping)
    db_conn.commit()
    assert was_insert is True

    with db_conn.cursor() as cur:
        cur.execute(
            "SELECT org_id, warehouse_schema, verified_by, verified_at, active "
            "FROM org_warehouse_map WHERE org_id = %s",
            (_ORG_UPSERT,),
        )
        row = cur.fetchone()
    assert row is not None, "sentinel org must not be silently absent from org_warehouse_map (T4 AC2)"
    org_id, warehouse_schema, verified_by, verified_at, active = row
    assert warehouse_schema == "tryedencom"
    assert verified_by == "test-suite"
    assert verified_at is not None
    assert active is True


@requires_db
def test_no_schema_state_is_recorded_not_absent(db_conn):
    """T4 AC2: an org with no warehouse schema still has a row -- NULL
    warehouse_schema, not a missing row."""
    mapping = OrgWarehouseMapping(org_id=_ORG_NO_SCHEMA, warehouse_schema=None, verified_by="test-suite")
    upsert_org_warehouse_mapping(db_conn, mapping)
    db_conn.commit()

    result = get_active_mapping(db_conn, _ORG_NO_SCHEMA)
    assert result is not None, "no-schema org must have a recorded row, not be absent (T4 AC2/AC4)"
    assert result.warehouse_schema is None


@requires_db
def test_get_active_mapping_returns_none_for_org_with_no_row_at_all(db_conn):
    """Distinguishes 'never verified' (None) from 'verified: no schema'
    (OrgWarehouseMapping(warehouse_schema=None)) -- callers must not
    conflate the two."""
    assert get_active_mapping(db_conn, _ORG_NEVER_VERIFIED) is None


@requires_db
def test_upsert_is_idempotent_and_updates_verified_at(db_conn):
    """Re-running verification for the same org updates the existing active
    row in place rather than duplicating it (mirrors the upsert discipline
    used for cost_fact/manual_bill_total elsewhere in this app)."""
    upsert_org_warehouse_mapping(
        db_conn, OrgWarehouseMapping(org_id=_ORG_IDEMPOTENT, warehouse_schema="kiaoracom", verified_by="pass-1")
    )
    db_conn.commit()
    with db_conn.cursor() as cur:
        cur.execute("SELECT verified_at FROM org_warehouse_map WHERE org_id = %s", (_ORG_IDEMPOTENT,))
        (first_verified_at,) = cur.fetchone()

    upsert_org_warehouse_mapping(
        db_conn, OrgWarehouseMapping(org_id=_ORG_IDEMPOTENT, warehouse_schema="kiaoracom", verified_by="pass-2")
    )
    db_conn.commit()

    with db_conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM org_warehouse_map WHERE org_id = %s", (_ORG_IDEMPOTENT,))
        (row_count,) = cur.fetchone()
        cur.execute("SELECT verified_by, verified_at FROM org_warehouse_map WHERE org_id = %s", (_ORG_IDEMPOTENT,))
        verified_by, second_verified_at = cur.fetchone()

    assert row_count == 1, "re-verification must update in place, never duplicate"
    assert verified_by == "pass-2"
    assert second_verified_at >= first_verified_at


@requires_db
def test_at_most_one_active_row_per_org(db_conn):
    """The partial unique index from T5's migration
    (org_warehouse_map_uniq_active_org) is what AC2's 'exactly one active
    row' actually rests on -- prove it rejects a second concurrent-active
    row for the same org inserted outside the upsert helper."""
    with db_conn.cursor() as cur:
        cur.execute(
            "INSERT INTO org_warehouse_map (org_id, warehouse_schema, verified_by, active) "
            "VALUES (%s, 'weglowapp', 'test-suite', true)",
            (_ORG_UNIQUE_INDEX,),
        )
    db_conn.commit()
    with pytest.raises(psycopg2.errors.UniqueViolation):
        with db_conn.cursor() as cur2:
            cur2.execute(
                "INSERT INTO org_warehouse_map (org_id, warehouse_schema, verified_by, active) "
                "VALUES (%s, 'weglowapp', 'test-suite-2', true)",
                (_ORG_UNIQUE_INDEX,),
            )
    db_conn.rollback()
