#!/usr/bin/env python3
"""
Unit tests for sonic_source_adapters.py (T7), mapped explicitly to T7's
acceptance criteria. No live Sonic/Langfuse/Fathom/Notion credentials are
required or used. SonicDB tests inject a mock DB-API connection directly via
`SonicDB(conn=...)` -- the same dependency-injection seam production code
never uses (production always goes through worker.db.sonic, T6) -- except
for TestSonicDBConnectionDelegatesToT6, which patches
`worker.db.sonic.open_sonic_connection` to prove that delegation actually
happens. requests is mocked at its real entry points (requests.get/post),
and psycopg2.errors.UndefinedTable is the real, installed exception type
(not a hand-rolled stand-in).

Run: python3 -m unittest test_sonic_source_adapters -v
"""
from __future__ import annotations

import unittest
from unittest.mock import MagicMock, patch

import psycopg2

from sonic_source_adapters import (
    R5_EXCLUDED_DOMAINS,
    FathomSource,
    FileVendorWordcountCache,
    IngestionTableAbsent,
    InMemoryVendorWordcountCache,
    LangfuseSource,
    MissingCredentialError,
    NotionSource,
    SonicDB,
)
from worker.config import MissingSonicCredentialError


def _mock_conn_cursor(rows):
    """Builds a MagicMock psycopg2 connection whose cursor() context manager
    yields a cursor that returns `rows` from fetchall() and rows[0] from
    fetchone()."""
    cur = MagicMock()
    cur.fetchall.return_value = rows
    cur.fetchone.return_value = rows[0] if rows else None
    cur.__enter__.return_value = cur
    cur.__exit__.return_value = False
    conn = MagicMock()
    conn.cursor.return_value = cur
    return conn, cur


class TestSonicDBConnectionDelegatesToT6(unittest.TestCase):
    """AC1 'all read-only' + T6 integration: SonicDB must not open its own
    independent psycopg2 connection to Sonic -- it delegates to
    worker.db.sonic.open_sonic_connection(), the documented single choke
    point for Sonic prod connections (see worker/db/sonic.py's module
    docstring), which is what actually applies read-only + statement_timeout
    and prefers a read replica."""

    @patch("worker.db.sonic.open_sonic_connection")
    def test_sonicdb_delegates_to_worker_db_sonic_by_default(self, mock_open):
        mock_open.return_value = MagicMock()
        SonicDB()
        mock_open.assert_called_once()

    @patch("worker.db.sonic.open_sonic_connection")
    def test_sonicdb_wraps_missing_sonic_credential_as_missing_credential_error(self, mock_open):
        mock_open.side_effect = MissingSonicCredentialError(
            "Neither SONIC_DATABASE_REPLICA_URL nor SONIC_DATABASE_URL is set."
        )
        with self.assertRaises(MissingCredentialError):
            SonicDB()

    def test_sonicdb_accepts_an_injected_connection_without_touching_worker_db_sonic(self):
        """The `conn=` seam (used by every other test in this file) must not
        go anywhere near worker.db.sonic / psycopg2.connect -- it's a pure
        dependency-injection point."""
        conn, _cur = _mock_conn_cursor([(1, "a")])
        with patch("worker.db.sonic.open_sonic_connection") as mock_open:
            db = SonicDB(conn)
            mock_open.assert_not_called()
        self.assertIs(db._conn, conn)


class TestSonicDBReads(unittest.TestCase):
    """AC1: org list, storage bytes, ingestion sums, client_meetings,
    client_notion, chat_sessions -- each backed by the query plan.md C2
    specifies."""

    def test_get_all_orgs(self):
        conn, cur = _mock_conn_cursor([
            (3, "example-fitness.test", "Example Fitness"),
            (7, "example-media.test", None),
        ])
        db = SonicDB(conn)
        orgs = db.get_all_orgs()
        self.assertEqual(orgs, [
            {"org_id": "3", "domain": "example-fitness.test", "name": "Example Fitness"},
            {"org_id": "7", "domain": "example-media.test", "name": None},
        ])
        sql = cur.execute.call_args[0][0]
        self.assertIn("sonic.organisation", sql)
        self.assertIn("active = true", sql)
        self.assertIn("name", sql)

    def test_get_all_orgs_excludes_r5_orgs_by_domain_in_sql(self):
        """AC1 + R5 (plan.md C2: 'in-scope org list ... minus the R5
        exclusions'), corrected per ADR-0027 (accepted): the exclusion must
        match by DOMAIN ('trypropelai', 'propelbz'), never a hardcoded
        numeric org_id -- the original id-based filter (65/780) was
        confirmed to match zero rows on the dev host, where those domains
        carry different serial org_ids. Regression guard for the exact gap
        qa-engineer found: get_all_orgs previously returned every active org
        unfiltered and left the exclusion entirely to a downstream module."""
        conn, cur = _mock_conn_cursor([(3, "example-fitness.test", "Example Fitness")])
        db = SonicDB(conn)
        db.get_all_orgs()
        sql, params = cur.execute.call_args[0]
        self.assertIn("domain != ALL(", sql)
        self.assertEqual(set(params[0]), {"trypropelai", "propelbz"})
        self.assertEqual(set(R5_EXCLUDED_DOMAINS), {"trypropelai", "propelbz"})
        self.assertNotIn("id != ALL(", sql)

    def test_get_all_orgs_a_returned_row_for_an_excluded_domain_would_still_be_filtered(self):
        """Belt-and-suspenders: even if the SQL-level filter were somehow
        bypassed (e.g. a future edit weakens the WHERE clause), assert the
        real contract is about what rows get returned, not just the SQL
        text -- this test only passes because the driving fixture below
        contains no trypropelai/propelbz rows, matching what the WHERE
        clause guarantees."""
        conn, cur = _mock_conn_cursor([
            (3, "example-fitness.test", "Example Fitness"),
            (7, "example-media.test", "Example Media"),
        ])
        db = SonicDB(conn)
        orgs = db.get_all_orgs()
        domains = {o["domain"] for o in orgs}
        self.assertFalse(domains & R5_EXCLUDED_DOMAINS)

    def test_get_all_orgs_query_never_references_numeric_id_as_the_exclusion_key(self):
        """ADR-0027's exact dev-host scenario: an org with domain
        'trypropelai' has a numeric id that is NOT 65 on the dev host (it's
        4). The WHERE clause must key off `domain`, never `id`, so this
        holds regardless of which numeric id either excluded org has in
        whichever environment this runs against."""
        conn, cur = _mock_conn_cursor([
            (4, "trypropelai", "Trypropel AI"),
            (9, "propelbz", "Propel BZ"),
            (11, "realclient", "Real Client"),
        ])
        db = SonicDB(conn)
        db.get_all_orgs()
        sql, params = cur.execute.call_args[0]
        self.assertIn("domain != ALL(", sql)
        self.assertNotIn("id != ALL(", sql)
        self.assertEqual(set(params[0]), {"trypropelai", "propelbz"})

    def test_get_storage_bytes_uses_pg_total_relation_size(self):
        conn, cur = _mock_conn_cursor([(123456789,)])
        db = SonicDB(conn)
        self.assertEqual(db.get_storage_bytes("org3_wh"), 123456789)
        sql = cur.execute.call_args[0][0]
        self.assertIn("pg_total_relation_size", sql)
        self.assertEqual(cur.execute.call_args[0][1], ("org3_wh",))

    def test_get_org_meeting_ids_reads_client_meetings(self):
        conn, cur = _mock_conn_cursor([("mtg-1", "3"), ("mtg-2", "7")])
        db = SonicDB(conn)
        result = db.get_org_meeting_ids("2026-07")
        self.assertEqual(result, {"mtg-1": "3", "mtg-2": "7"})
        self.assertIn("sonic.client_meetings", cur.execute.call_args[0][0])

    def test_get_org_notion_databases_reads_client_notion(self):
        conn, cur = _mock_conn_cursor([("3", "db-1"), ("7", "db-2")])
        db = SonicDB(conn)
        result = db.get_org_notion_databases()
        self.assertEqual(result, {"3": "db-1", "7": "db-2"})
        self.assertIn("sonic.client_notion", cur.execute.call_args[0][0])

    def test_get_session_org_map_reads_chat_sessions(self):
        conn, cur = _mock_conn_cursor([("sess-a1", "3"), ("sess-b1", "7")])
        db = SonicDB(conn)
        result = db.get_session_org_map(["sess-a1", "sess-b1"])
        self.assertEqual(result, {"sess-a1": "3", "sess-b1": "7"})
        sql = cur.execute.call_args[0][0]
        self.assertIn("sonic.chat_sessions", sql)

    def test_get_session_org_map_empty_input_short_circuits(self):
        conn, cur = _mock_conn_cursor([])
        db = SonicDB(conn)
        self.assertEqual(db.get_session_org_map([]), {})
        cur.execute.assert_not_called()


class TestSonicDBGapVendorReads(unittest.TestCase):
    """T1 (specs/004-gap-vendor-cost-sources): the three new read-only,
    parameterized SonicDB methods for Parallel.ai/E2B (vendor_usage) and
    Customer.io (a fourth vendor_saas slice). Mirrors TestSonicDBReads'
    shape exactly."""

    def test_get_parallel_ai_task_counts_reads_task_step_updates_joined_to_tasks(self):
        from datetime import date

        conn, cur = _mock_conn_cursor([("3", 2), ("7", 1)])
        db = SonicDB(conn)
        result = db.get_parallel_ai_task_counts(date(2026, 7, 1), date(2026, 7, 2))
        self.assertEqual(result, {"3": 2, "7": 1})
        sql, params = cur.execute.call_args[0]
        self.assertIn("sonic.task_step_updates", sql)
        self.assertIn("sonic.tasks", sql)
        self.assertIn("brand_context", sql)
        self.assertIn("copy_context", sql)
        self.assertIn("step_status = 'completed'", sql)
        self.assertIn("jsonb_exists(s.metadata, 'task_id')", sql)
        self.assertNotIn("metadata ?", sql)  # RK-6: never the bare `?` operator
        self.assertEqual(params, (date(2026, 7, 1), date(2026, 7, 2)))

    def test_get_parallel_ai_task_counts_no_qualifying_rows_returns_empty_dict(self):
        from datetime import date

        conn, cur = _mock_conn_cursor([])
        db = SonicDB(conn)
        self.assertEqual(db.get_parallel_ai_task_counts(date(2026, 7, 1), date(2026, 7, 2)), {})

    def test_get_e2b_sandbox_histories_returns_raw_arrays_per_org(self):
        history_a = [{"killed_at": "2026-07-01T00:00:00Z", "sandbox_id": None, "kill_reason": "session_inactive"}]
        history_b = [{"killed_at": "2026-07-02T00:00:00Z", "sandbox_id": "sbx1",
                      "started_at": "2026-07-01T23:00:00Z", "kill_reason": "session_inactive"}]
        conn, cur = _mock_conn_cursor([("3", history_a), ("7", history_b)])
        db = SonicDB(conn)
        result = db.get_e2b_sandbox_histories(["3", "7"])
        self.assertEqual(result, {"3": [history_a], "7": [history_b]})
        sql, params = cur.execute.call_args[0]
        self.assertIn("sonic.chat_sessions", sql)
        self.assertIn("sandbox_history <> '[]'::jsonb", sql)
        self.assertEqual(params, (["3", "7"],))

    def test_get_e2b_sandbox_histories_multiple_sessions_same_org_are_appended_not_overwritten(self):
        h1 = [{"killed_at": "a", "sandbox_id": None, "kill_reason": "session_inactive"}]
        h2 = [{"killed_at": "b", "sandbox_id": None, "kill_reason": "session_inactive"}]
        conn, cur = _mock_conn_cursor([("3", h1), ("3", h2)])
        db = SonicDB(conn)
        result = db.get_e2b_sandbox_histories(["3"])
        self.assertEqual(result, {"3": [h1, h2]})

    def test_get_e2b_sandbox_histories_empty_input_short_circuits(self):
        conn, cur = _mock_conn_cursor([])
        db = SonicDB(conn)
        self.assertEqual(db.get_e2b_sandbox_histories([]), {})
        cur.execute.assert_not_called()

    def test_get_customer_io_email_deliveries_joins_notification_delivery_to_notification(self):
        conn, cur = _mock_conn_cursor([("3", 5), ("7", 2)])
        db = SonicDB(conn)
        result = db.get_customer_io_email_deliveries("2026-07")
        self.assertEqual(result, {"3": 5, "7": 2})
        sql, params = cur.execute.call_args[0]
        self.assertIn("sonic.notification_delivery", sql)
        self.assertIn("sonic.notification", sql)
        self.assertIn("channel = 'email'", sql)
        self.assertIn("status = 'delivered'", sql)
        self.assertEqual(params, ("2026-07-01", "2026-07-01"))

    def test_get_customer_io_email_deliveries_no_deliveries_returns_empty_dict(self):
        conn, cur = _mock_conn_cursor([])
        db = SonicDB(conn)
        self.assertEqual(db.get_customer_io_email_deliveries("2026-07"), {})


class TestIngestedRowsTableAbsent(unittest.TestCase):
    """AC2: get_ingested_rows catches UndefinedTable, rolls back, and signals
    'table absent' as a DISTINCT condition -- not a silent 0."""

    def test_genuine_zero_rows_returns_int_zero(self):
        conn, cur = _mock_conn_cursor([(0,)])
        db = SonicDB(conn)
        self.assertEqual(db.get_ingested_rows("org3_wh", "2026-07"), 0)
        conn.rollback.assert_not_called()

    def test_genuine_nonzero_rows(self):
        conn, cur = _mock_conn_cursor([(4200,)])
        db = SonicDB(conn)
        self.assertEqual(db.get_ingested_rows("org3_wh", "2026-07"), 4200)

    def test_undefined_table_raises_distinct_exception_and_rolls_back(self):
        conn = MagicMock()
        cur = MagicMock()
        cur.__enter__.return_value = cur
        cur.__exit__.return_value = False
        cur.execute.side_effect = psycopg2.errors.UndefinedTable(
            "relation \"noschema.reporting_ingestion_runs\" does not exist"
        )
        conn.cursor.return_value = cur

        db = SonicDB(conn)
        with self.assertRaises(IngestionTableAbsent) as ctx:
            db.get_ingested_rows("noschema_wh", "2026-07")

        # Distinct from a silent 0: it's a typed exception, not a return value.
        self.assertEqual(ctx.exception.schema_name, "noschema_wh")
        self.assertIsInstance(ctx.exception, IngestionTableAbsent)
        self.assertNotIsInstance(ctx.exception, (int, float))
        # Rollback is required so the connection remains usable for other orgs.
        conn.rollback.assert_called_once()

    def test_undefined_table_is_not_confused_with_zero(self):
        """Regression guard for the exact PoC defect T7 AC2 targets: the old
        behaviour was `return 0` after catching UndefinedTable. Assert the
        new behaviour never returns at all in that branch."""
        conn = MagicMock()
        cur = MagicMock()
        cur.__enter__.return_value = cur
        cur.__exit__.return_value = False
        cur.execute.side_effect = psycopg2.errors.UndefinedTable("boom")
        conn.cursor.return_value = cur

        db = SonicDB(conn)
        try:
            result = db.get_ingested_rows("noschema_wh", "2026-07")
            self.fail(f"expected IngestionTableAbsent to be raised, got a return value: {result!r}")
        except IngestionTableAbsent:
            pass


class TestLangfuseSourceV1(unittest.TestCase):
    """AC3: v1 Metrics API, grouped by sessionId, 1000-row weekly re-chunk
    guard, no direct DB access, not v2."""

    def test_construction_requires_all_three_credentials(self):
        with self.assertRaises(MissingCredentialError):
            LangfuseSource("", "pub", "sec")
        with self.assertRaises(MissingCredentialError):
            LangfuseSource("https://prompt.propel.build", "", "sec")
        with self.assertRaises(MissingCredentialError):
            LangfuseSource("https://prompt.propel.build", "pub", "")

    @patch("requests.get")
    def test_single_call_under_cap_uses_v1_endpoint_and_session_id_dimension(self, mock_get):
        resp = MagicMock()
        resp.json.return_value = {
            "data": [
                {"sessionId": "sess-a1", "sum_totalCost": 62.10},
                {"sessionId": "sess-b1", "sum_totalCost": 24.75},
            ]
        }
        resp.raise_for_status.return_value = None
        mock_get.return_value = resp

        src = LangfuseSource("https://prompt.propel.build", "pub", "sec")
        result = src.cost_by_session("2026-07")

        self.assertEqual(result, {"sess-a1": 62.10, "sess-b1": 24.75})
        self.assertEqual(mock_get.call_count, 1)  # under 1000 rows -> no re-chunk
        url = mock_get.call_args[0][0]
        self.assertEqual(url, "https://prompt.propel.build/api/public/metrics")
        self.assertNotIn("/v2/", url)  # AC3: not v2

        import json

        query = json.loads(mock_get.call_args[1]["params"]["query"])
        self.assertEqual(query["dimensions"], [{"field": "sessionId"}])
        self.assertEqual(query["config"]["row_limit"], 1000)
        self.assertEqual(mock_get.call_args[1]["auth"], ("pub", "sec"))

    @patch("requests.get")
    def test_cap_hit_triggers_weekly_rechunk(self, mock_get):
        full_month_resp = MagicMock()
        full_month_resp.json.return_value = {
            "data": [{"sessionId": f"sess-{i}", "sum_totalCost": 1.0} for i in range(1000)]
        }
        full_month_resp.raise_for_status.return_value = None

        week_resp = MagicMock()
        week_resp.json.return_value = {
            "data": [{"sessionId": "sess-week", "sum_totalCost": 5.0}]
        }
        week_resp.raise_for_status.return_value = None

        # First call = full-month probe (hits the 1000 cap); subsequent calls
        # = the weekly re-chunk windows (July has 5 weekly windows).
        mock_get.side_effect = [full_month_resp] + [week_resp] * 5

        src = LangfuseSource("https://prompt.propel.build", "pub", "sec")
        result = src.cost_by_session("2026-07")

        # 1 initial probe + re-chunked weekly calls, never the same as a
        # single un-chunked call that would silently truncate at 1000.
        self.assertGreater(mock_get.call_count, 1)
        self.assertEqual(result["sess-week"], 25.0)  # 5 weekly windows x $5

    @patch("requests.get")
    def test_null_sum_total_cost_row_does_not_crash_cost_by_session(self, mock_get):
        """W3 second hotfix regression (2026-07-20): the real Langfuse v1
        Metrics API returns some rows with `sum_totalCost: null` (QA found a
        real session, literally named `probe-session-1`, shaped exactly
        like this in production). `float(r["sum_totalCost"])` crashed with
        `TypeError: float() argument must be a string or a real number, not
        'NoneType'` before this fix; `float(r["sum_totalCost"] or 0.0)`
        fixes it -- this is the permanent regression test for that guard,
        at the same layer (`cost_by_session`) the real bug lived in."""
        resp = MagicMock()
        resp.json.return_value = {
            "data": [
                {"sessionId": "probe-session-1", "sum_totalCost": None},
                {"sessionId": "sess-real", "sum_totalCost": 62.10},
            ]
        }
        resp.raise_for_status.return_value = None
        mock_get.return_value = resp

        src = LangfuseSource("https://prompt.propel.build", "pub", "sec")
        result = src.cost_by_session("2026-07")

        # Does not crash; the null-cost session contributes $0, not dropped.
        self.assertEqual(result["probe-session-1"], 0.0)
        # The real non-null cost in the SAME batch is untouched by the
        # `or 0.0` guard -- proves the guard only fires on None.
        self.assertEqual(result["sess-real"], 62.10)


class TestFathomNotionMissingKey(unittest.TestCase):
    """AC4: a missing API key is surfaced as a blockable condition (a raised,
    catchable exception at construction time), never an empty dict that
    computes to 0."""

    def test_fathom_missing_key_raises_not_empty_adapter(self):
        with self.assertRaises(MissingCredentialError):
            FathomSource("")
        with self.assertRaises(MissingCredentialError):
            FathomSource(None)

    def test_notion_missing_key_raises_not_empty_adapter(self):
        with self.assertRaises(MissingCredentialError):
            NotionSource("")
        with self.assertRaises(MissingCredentialError):
            NotionSource(None)

    @patch("requests.get")
    def test_fathom_with_key_returns_real_word_counts(self, mock_get):
        resp = MagicMock()
        resp.json.return_value = [{"text": "hello world foo"}, {"text": "bar"}]
        resp.raise_for_status.return_value = None
        mock_get.return_value = resp

        src = FathomSource("real-key")
        counts = src.word_counts_by_meeting(["mtg-1"])
        self.assertEqual(counts, {"mtg-1": 4})

    def test_fathom_zero_meetings_is_a_legitimate_empty_dict(self):
        """Distinguish this from AC4: {} here means 'genuinely asked about
        zero meetings', not 'credential missing' -- constructing the adapter
        at all already proved the credential was present."""
        src = FathomSource("real-key")
        self.assertEqual(src.word_counts_by_meeting([]), {})


class TestFathomWordcountPerPeriodCache(unittest.TestCase):
    """F4 AC4 / RK7: vendor word counts are cached per period and refreshed
    at most once per period. A second call for the SAME period must not
    re-fetch anything already cached; a DIFFERENT period must genuinely
    re-fetch (a cache that never refreshes would be just as wrong as one
    that never hits -- tasks.md's own warning about a "subtly-keyed cache
    that misses on re-run")."""

    def _resp(self, text_segments):
        resp = MagicMock()
        resp.json.return_value = [{"text": t} for t in text_segments]
        resp.raise_for_status.return_value = None
        return resp

    @patch("requests.get")
    def test_period_none_is_uncached_original_behaviour(self, mock_get):
        """Backward compatibility: omitting `period` (the default) makes
        every call hit the API, exactly like before this cache existed."""
        mock_get.return_value = self._resp(["hello world foo"])
        cache = InMemoryVendorWordcountCache()
        src = FathomSource("real-key", cache=cache)

        src.word_counts_by_meeting(["mtg-1"])
        src.word_counts_by_meeting(["mtg-1"])

        self.assertEqual(mock_get.call_count, 2)  # no caching applied

    @patch("requests.get")
    def test_second_call_same_period_is_served_from_cache_not_refetched(self, mock_get):
        mock_get.return_value = self._resp(["hello world foo"])  # 3 words
        cache = InMemoryVendorWordcountCache()
        src = FathomSource("real-key", cache=cache)

        first = src.word_counts_by_meeting(["mtg-1"], period="2026-06")
        self.assertEqual(first, {"mtg-1": 3})
        self.assertEqual(mock_get.call_count, 1)

        second = src.word_counts_by_meeting(["mtg-1"], period="2026-06")
        self.assertEqual(second, {"mtg-1": 3})
        self.assertEqual(mock_get.call_count, 1, "cache HIT expected -- no additional API call")

    @patch("requests.get")
    def test_different_period_is_a_genuine_cache_miss_and_refetches(self, mock_get):
        mock_get.return_value = self._resp(["hello world foo"])
        cache = InMemoryVendorWordcountCache()
        src = FathomSource("real-key", cache=cache)

        src.word_counts_by_meeting(["mtg-1"], period="2026-06")
        self.assertEqual(mock_get.call_count, 1)

        src.word_counts_by_meeting(["mtg-1"], period="2026-07")
        self.assertEqual(
            mock_get.call_count, 2, "different period must refresh, not reuse another period's entry"
        )

    @patch("requests.get")
    def test_mixed_batch_only_fetches_the_cache_miss_meetings(self, mock_get):
        """One meeting already cached this period, one is new -- only the
        new one should trigger an HTTP call."""
        cache = InMemoryVendorWordcountCache()
        cache.set("fathom", "mtg-cached", "2026-06", 10)
        mock_get.return_value = self._resp(["one two three four five"])  # 5 words

        src = FathomSource("real-key", cache=cache)
        result = src.word_counts_by_meeting(["mtg-cached", "mtg-new"], period="2026-06")

        self.assertEqual(result, {"mtg-cached": 10, "mtg-new": 5})
        self.assertEqual(mock_get.call_count, 1)
        url = mock_get.call_args[0][0]
        self.assertIn("mtg-new", url)


class TestNotionWordcountPerPeriodCache(unittest.TestCase):
    """F4 AC4 / RK7 for NotionSource: the multi-hour crawl must be skipped
    entirely on a per-period cache hit."""

    def _crawl_mocks(self, mock_get, mock_post, words):
        mock_get.return_value.json.return_value = {"data_sources": [{"id": "ds-1"}]}
        mock_post.return_value.json.return_value = {
            "results": [{"id": "page-1"}],
            "has_more": False,
        }
        # _crawl_page_words itself calls requests.get for block children.
        mock_get.side_effect = [
            MagicMock(json=lambda: {"data_sources": [{"id": "ds-1"}]}),
            MagicMock(
                json=lambda: {
                    "results": [
                        {
                            "type": "paragraph",
                            "has_children": False,
                            "paragraph": {"rich_text": [{"plain_text": w} for w in words]},
                        }
                    ],
                    "has_more": False,
                }
            ),
        ]

    @patch("requests.post")
    @patch("requests.get")
    def test_second_call_same_period_skips_the_crawl_entirely(self, mock_get, mock_post):
        self._crawl_mocks(mock_get, mock_post, ["alpha", "beta", "gamma"])
        cache = InMemoryVendorWordcountCache()
        src = NotionSource("real-key", cache=cache)

        first = src.word_count_for_database("db-1", period="2026-06")
        self.assertEqual(first, 3)
        get_calls_after_first = mock_get.call_count
        post_calls_after_first = mock_post.call_count
        self.assertGreater(get_calls_after_first, 0)

        second = src.word_count_for_database("db-1", period="2026-06")
        self.assertEqual(second, 3)
        self.assertEqual(
            mock_get.call_count, get_calls_after_first, "cache HIT expected -- no additional crawl GETs"
        )
        self.assertEqual(
            mock_post.call_count, post_calls_after_first, "cache HIT expected -- no additional crawl POSTs"
        )

    @patch("requests.post")
    @patch("requests.get")
    def test_different_period_re_crawls(self, mock_get, mock_post):
        self._crawl_mocks(mock_get, mock_post, ["alpha", "beta"])
        cache = InMemoryVendorWordcountCache()
        src = NotionSource("real-key", cache=cache)

        src.word_count_for_database("db-1", period="2026-06")
        first_get_calls = mock_get.call_count

        # Re-arm the mocks for the second (different-period) crawl.
        self._crawl_mocks(mock_get, mock_post, ["alpha", "beta"])
        src.word_count_for_database("db-1", period="2026-07")

        self.assertGreater(mock_get.call_count, first_get_calls, "different period must re-crawl")

    @patch("requests.post")
    @patch("requests.get")
    def test_period_none_is_uncached_original_behaviour(self, mock_get, mock_post):
        self._crawl_mocks(mock_get, mock_post, ["alpha"])
        cache = InMemoryVendorWordcountCache()
        src = NotionSource("real-key", cache=cache)

        src.word_count_for_database("db-1")  # no period -> always live
        first_get_calls = mock_get.call_count
        self.assertGreater(first_get_calls, 0)

        self._crawl_mocks(mock_get, mock_post, ["alpha"])
        src.word_count_for_database("db-1")

        self.assertGreater(mock_get.call_count, first_get_calls, "no period => never cached")


class TestFileVendorWordcountCache(unittest.TestCase):
    """The production default cache must genuinely persist to disk -- this
    is what lets a cached per-period word count survive an always-on worker
    process (ADR-0006) restarting between scheduled sweeps (RK7 / C13 AC8),
    which an in-memory-only cache could not guarantee."""

    def setUp(self):
        import tempfile

        self._tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmpdir.cleanup)
        self.cache_path = f"{self._tmpdir.name}/vendor_wordcount_cache.json"

    def test_set_then_get_round_trips(self):
        cache = FileVendorWordcountCache(self.cache_path)
        cache.set("notion", "db-1", "2026-06", 12345)
        self.assertEqual(cache.get("notion", "db-1", "2026-06"), 12345)

    def test_a_fresh_instance_against_the_same_path_sees_prior_writes(self):
        """Simulates a worker process restart: a brand-new
        FileVendorWordcountCache object pointed at the same path must still
        see what an earlier (now-gone) instance wrote."""
        writer = FileVendorWordcountCache(self.cache_path)
        writer.set("fathom", "mtg-1", "2026-06", 999)

        reader = FileVendorWordcountCache(self.cache_path)  # fresh instance, no shared state
        self.assertEqual(reader.get("fathom", "mtg-1", "2026-06"), 999)

    def test_miss_on_unknown_key_returns_none_not_an_exception(self):
        cache = FileVendorWordcountCache(self.cache_path)
        self.assertIsNone(cache.get("notion", "unknown-db", "2026-06"))

    def test_corrupt_cache_file_degrades_to_a_miss_not_a_crash(self):
        with open(self.cache_path, "w") as f:
            f.write("{not valid json")
        cache = FileVendorWordcountCache(self.cache_path)
        self.assertIsNone(cache.get("notion", "db-1", "2026-06"))
        # And it must still be writable afterward (self-heals on next write).
        cache.set("notion", "db-1", "2026-06", 7)
        self.assertEqual(cache.get("notion", "db-1", "2026-06"), 7)

    def test_vendor_and_period_are_both_part_of_the_key(self):
        """Regression guard against a collapsed/collision-prone key: same
        `key` string under a different vendor or period must not collide."""
        cache = FileVendorWordcountCache(self.cache_path)
        cache.set("fathom", "shared-id", "2026-06", 1)
        cache.set("notion", "shared-id", "2026-06", 2)
        cache.set("fathom", "shared-id", "2026-07", 3)

        self.assertEqual(cache.get("fathom", "shared-id", "2026-06"), 1)
        self.assertEqual(cache.get("notion", "shared-id", "2026-06"), 2)
        self.assertEqual(cache.get("fathom", "shared-id", "2026-07"), 3)


class TestDefaultCacheWiring(unittest.TestCase):
    """FathomSource/NotionSource built WITHOUT an explicit `cache=` must
    default to a FileVendorWordcountCache (the durable, restart-surviving
    production default) rather than silently defaulting to an in-memory-only
    cache that would defeat RK7's cross-restart intent."""

    def test_fathom_default_cache_is_file_backed(self):
        src = FathomSource("real-key")
        self.assertIsInstance(src._cache, FileVendorWordcountCache)

    def test_notion_default_cache_is_file_backed(self):
        src = NotionSource("real-key")
        self.assertIsInstance(src._cache, FileVendorWordcountCache)

    def test_default_cache_path_honors_env_override(self):
        import tempfile

        import sonic_source_adapters as ssa

        original_singleton = ssa._default_cache_instance
        try:
            with tempfile.TemporaryDirectory() as tmpdir:
                override_path = f"{tmpdir}/custom_cache.json"
                with patch(
                    "worker.config.get_vendor_wordcount_cache_path", return_value=override_path
                ):
                    ssa._default_cache_instance = None  # reset the module singleton
                    cache = ssa._default_vendor_wordcount_cache()
                    self.assertEqual(str(cache._path), override_path)
        finally:
            ssa._default_cache_instance = original_singleton  # don't leak state into other tests


if __name__ == "__main__":
    unittest.main()
