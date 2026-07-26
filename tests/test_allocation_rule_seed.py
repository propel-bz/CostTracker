"""F6 -- Seed allocation_rule text per category, incl. RK4 provisional-proxy disclosure.

Integration tests against a real Postgres instance (ADR-0001: never Sonic prod).
Skipped automatically when APP_DATABASE_URL isn't set -- see tests/conftest.py's
`requires_db` marker.

Covers F6's two acceptance criteria:
  AC1 -- allocation_rule holds exactly one ACTIVE row per (cost_type, vendor_slice)
         covering all 5 cost_types (vendor_saas across its 3 slices = 7 rows total),
         in plain language, with LLM's method text distinguishing it as direct
         usage from the four pooled/manual categories (infra_storage, infra_shared,
         data_pipeline, vendor_saas).
  AC2 -- the fathom/notion rows' `description` explicitly discloses the word-count
         proxy as PROVISIONAL and UNBENCHMARKED (RK4), so no reader can mistake it
         for a validated allocation key. hubspot's description must NOT carry that
         same disclosure (it is a spend-share method, not a content-usage proxy --
         design.md R10 Edge case), so the check is specific to fathom/notion only.
"""
from __future__ import annotations

import pytest

from app.db.migrate import run_migrations
from tests.conftest import APP_DATABASE_URL, requires_db

EXPECTED_ROWS = {
    ("llm", None),
    ("infra_storage", None),
    ("infra_shared", None),
    ("data_pipeline", None),
    ("vendor_saas", "fathom"),
    ("vendor_saas", "notion"),
    ("vendor_saas", "hubspot"),
}


@pytest.fixture()
def conn():
    run_migrations(dsn=APP_DATABASE_URL)
    import psycopg2

    c = psycopg2.connect(APP_DATABASE_URL)
    yield c
    c.close()


# ---------------------------------------------------------------------------
# AC1 -- one active row per category/slice, all 7 present, LLM vs. pooled/manual
# ---------------------------------------------------------------------------

@requires_db
def test_exactly_one_active_row_per_category_slice(conn):
    with conn.cursor() as cur:
        cur.execute(
            "SELECT cost_type, vendor_slice FROM allocation_rule WHERE active"
        )
        rows = {(r[0], r[1]) for r in cur.fetchall()}
    assert rows == EXPECTED_ROWS, f"unexpected active allocation_rule set: {rows}"


@requires_db
def test_no_category_slice_has_more_than_one_active_row(conn):
    """Schema-level enforcement (not just seed-time correctness): a second
    active row for an already-seeded category/slice must be rejected, not
    merely avoided by convention."""
    import psycopg2

    with conn.cursor() as cur:
        with pytest.raises(psycopg2.errors.UniqueViolation):
            cur.execute(
                "INSERT INTO allocation_rule (cost_type, vendor_slice, method_name, description) "
                "VALUES ('llm', NULL, 'dup', 'must be rejected by unique index')"
            )
    conn.rollback()


@requires_db
def test_llm_method_states_direct_usage(conn):
    with conn.cursor() as cur:
        cur.execute(
            "SELECT method_name, description FROM allocation_rule "
            "WHERE cost_type = 'llm' AND active"
        )
        method_name, description = cur.fetchone()
    text = f"{method_name} {description}".lower()
    assert "direct" in text


@requires_db
def test_four_non_llm_categories_state_pooled_or_manual(conn):
    with conn.cursor() as cur:
        cur.execute(
            "SELECT cost_type, vendor_slice, method_name, description FROM allocation_rule "
            "WHERE cost_type != 'llm' AND active"
        )
        rows = cur.fetchall()
    # infra_storage, infra_shared, data_pipeline (1 row each) + vendor_saas (3 slices) = 6.
    assert len(rows) == 6
    for cost_type, vendor_slice, method_name, description in rows:
        text = f"{method_name} {description}".lower()
        assert "pooled" in text or "manual" in text, (
            f"{cost_type}/{vendor_slice} description does not read as pooled/manual: {text!r}"
        )


# ---------------------------------------------------------------------------
# AC2 -- Fathom/Notion RK4 provisional-proxy disclosure
# ---------------------------------------------------------------------------

@requires_db
def test_fathom_and_notion_disclose_provisional_unbenchmarked_proxy(conn):
    with conn.cursor() as cur:
        cur.execute(
            "SELECT vendor_slice, description FROM allocation_rule "
            "WHERE cost_type = 'vendor_saas' AND vendor_slice IN ('fathom', 'notion') AND active"
        )
        rows = dict(cur.fetchall())
    assert set(rows) == {"fathom", "notion"}
    for slice_name, description in rows.items():
        lowered = description.lower()
        assert "provisional" in lowered, f"{slice_name} description missing 'provisional': {description!r}"
        assert "unbenchmarked" in lowered, f"{slice_name} description missing 'unbenchmarked': {description!r}"
        assert "word" in lowered and "count" in lowered


@requires_db
def test_hubspot_is_not_conflated_with_word_count_proxy(conn):
    """design.md R10 Edge case: HubSpot must read distinctly from Fathom/Notion --
    spend-share of already-allocated upstream cost, not a content-usage proxy."""
    with conn.cursor() as cur:
        cur.execute(
            "SELECT method_name, description FROM allocation_rule "
            "WHERE cost_type = 'vendor_saas' AND vendor_slice = 'hubspot' AND active"
        )
        method_name, description = cur.fetchone()
    text = f"{method_name} {description}".lower()
    assert "spend-share" in text or "spend share" in text
    assert "word count" not in text and "word-count" not in text


# ---------------------------------------------------------------------------
# Re-runnability (matches F1 AC6's discipline for every migration in this repo)
# ---------------------------------------------------------------------------

@requires_db
def test_seed_migration_is_rerunnable(conn):
    newly_applied = run_migrations(dsn=APP_DATABASE_URL)
    assert newly_applied == []
    with conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM allocation_rule")
        assert cur.fetchone()[0] == 7
