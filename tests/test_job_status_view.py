"""tasks.md W10 -- Job status element (single overall run status, incl.
reaped stale-`running`, newest-run).

Covers W10's five acceptance criteria:
  AC1 -- a persistent element shows the overall job's status and last-
         completion timestamp; NO per-connector/per-vendor breakdown
         anywhere; reflects the NEWEST `job_run` (W2 AC8, already PASS) --
         a single status, never a per-month breakdown.
  AC2 -- states rendered: idle ("last run completed <ts>"), running,
         failed, and "never" on a fresh deployment -- no blank field ever.
  AC3 -- the `failed`-state copy is exactly ADR-0016's "last run failed at
         <ts>" (never blank, never a stale "succeeded"), and points/links
         to the gaps view; JSON (`/api/job-status`) and the UI render the
         SAME failed state (R18 parity).
  AC4 -- a `running` row past `MAX_RUN_AGE` (C10's reaper, already PASS)
         renders as `failed`, not a perpetual spinner; the terminal value
         is stable (no separate "stale" rendering branch to flap).
  AC5 -- `job_run.period` is only a trustworthy label once C14 lands
         (already PASS, `period_trustworthy` is currently True) -- the
         element must not imply a month was "recomputed" beyond what that
         flag actually supports.

Two groups, mirroring tests/test_gaps_view.py's / tests/test_costs_api.py's
established split:
  - Pure-Python tests (no database): exercise `app.web.main._job_status_html`
    directly against SYNTHETIC dicts shaped exactly like
    `costs_api.fetch_job_status_response`'s real return value (see that
    function's own docstring for the shape) -- always run, and are the
    RELIABLE way to prove AC2's "never" state and AC4's "no separate stale
    branch" claim deterministically (a literal "job_run table is empty"
    assertion against the shared live standing DB would be flaky/false-
    negative-prone).
  - Live-DB tests (skipped unless APP_DATABASE_URL is set/reachable):
    exercise the real routes end-to-end via FastAPI's TestClient against a
    real Postgres, seeding rows through the real `job_run` table (never
    mocking `costs_api.fetch_job_status_response` itself), proving the
    whole path -- route -> `_fetch_job_status` -> W2's already-verified
    data layer -> this ticket's rendering -- not just this ticket's own
    code in isolation.

Fixture hygiene for the shared standing environment (F8): the live-DB
succeeded/failed/running-newest-row tests use explicit far-future
`started_at` timestamps (year 2098 -- test_costs_api.py's own W2 job-status
tests already established this pattern with year 2099; 2098 is chosen to
stay distinct from that file's own sentinel rather than collide with it)
for the SAME reason test_costs_api.py documents: `start_job_run` always
stamps `now()` server-side, so a future timestamp is the only robust way to
guarantee "newest job_run" against concurrent/out-of-order test execution
in a shared table. The AC4 reaper test is the one exception -- staleness is
inherently relative to real `now()`, so a future timestamp cannot be made
stale; that test instead deletes only the specific row id it inserts (never
a broad DELETE) and gracefully skips (never falsely fails) if a genuinely
concurrent writer wins the "newest row" race in the narrow window between
insert and read, the same class of shared-DB race this project's own
plan.md/tasks.md documents as a known, accepted seam of F8's live
environment.
"""
from __future__ import annotations

import os
import unittest
from datetime import date, datetime, timedelta, timezone

try:
    import psycopg2
except ImportError:  # pragma: no cover
    psycopg2 = None

from app.web import main as main_mod

DSN = os.environ.get("APP_DATABASE_URL")


def _db_available() -> bool:
    if psycopg2 is None or not DSN:
        return False
    try:
        conn = psycopg2.connect(DSN)
        conn.close()
        return True
    except Exception:
        return False


DB_AVAILABLE = _db_available()


# ---------------------------------------------------------------------------
# Pure-Python: `_job_status_html` exercised directly against synthetic dicts
# shaped exactly like `costs_api.fetch_job_status_response`'s real return
# value -- no database required, always runs.
# ---------------------------------------------------------------------------

def _no_run_yet() -> dict:
    """Byte-shape match to `costs_api.fetch_job_status_response`'s own
    `no_run_yet` branch (see that function's source -- this is not an
    independently-invented shape)."""
    return {
        "status": "no_run_yet",
        "run_id": None,
        "trigger": None,
        "period": None,
        "started_at": None,
        "finished_at": None,
        "period_trustworthy": False,
        "message": "No run has completed yet.",
    }


def _succeeded(*, period_trustworthy: bool = True, period: str = "2026-07") -> dict:
    return {
        "status": "succeeded",
        "run_id": 1,
        "trigger": "scheduled",
        "triggered_by": None,
        "period": period,
        "period_trustworthy": period_trustworthy,
        "started_at": "2026-07-19T02:00:00+00:00",
        "finished_at": "2026-07-19T02:05:00+00:00",
        # W10 QA follow-up fix: R12/design.md's "last-completion time" is
        # the run's FINISH time -- this fixture's `message` must cite
        # `finished_at` (02:05:00), distinct from `started_at` (02:00:00),
        # to byte-match `costs_api.fetch_job_status_response`'s real
        # (fixed) succeeded-branch output, not the prior mislabeled text
        # that cited `started_at` under a "completed at" label.
        "message": "Last run completed at 2026-07-19T02:05:00+00:00.",
    }


def _running() -> dict:
    return {
        "status": "running",
        "run_id": 2,
        "trigger": "manual",
        "triggered_by": "finops-admin@example.com",
        "period": "2026-07",
        "period_trustworthy": True,
        "started_at": "2026-07-19T09:00:00+00:00",
        "finished_at": None,
        "message": "A run is currently in progress (started 2026-07-19T09:00:00+00:00).",
    }


def _failed(*, organically: bool = True) -> dict:
    """`organically=False` models a row C10's reaper flipped to `failed`
    (AC4) -- the MESSAGE TEXT is identical either way (status-driven, not
    reap-reason-driven); `costs_api.fetch_job_status_response` never
    selects/exposes `stats.reap_reason` in its JSON, so there is nothing
    for this function to branch on even if it wanted to.

    W2 follow-up QA fix: `started_at`/`finished_at` are seeded 5 seconds
    apart (deliberately distinct) so the message cites `finished_at`
    (03:00:05), NOT `started_at` (03:00:00) -- byte-matching
    `costs_api.fetch_job_status_response`'s real (fixed) failed-branch
    output, parallel to the succeeded branch's own earlier fix. Previously
    this fixture (wrongly) hardcoded the started_at-based text, masking the
    bug QA's live reaper repro found."""
    return {
        "status": "failed",
        "run_id": 3 if organically else 4,
        "trigger": "scheduled",
        "triggered_by": None,
        "period": "2026-07",
        "period_trustworthy": True,
        "started_at": "2026-07-19T03:00:00+00:00",
        "finished_at": "2026-07-19T03:00:05+00:00",
        "message": "Last run failed at 2026-07-19T03:00:05+00:00. See the cost-gaps view for detail.",
    }


class JobStatusHtmlRenderingTests(unittest.TestCase):
    # -- AC2: four states, never blank -------------------------------------

    def test_ac2_no_run_yet_state_renders_never_blank(self):
        html = main_mod._job_status_html(_no_run_yet())
        self.assertIn('id="job-status"', html)
        self.assertIn('data-status="no_run_yet"', html)
        self.assertIn("No run has completed yet.", html)

    def test_ac2_idle_succeeded_state_renders_last_completion_timestamp(self):
        html = main_mod._job_status_html(_succeeded())
        self.assertIn('data-status="succeeded"', html)
        # `finished_at` (02:05:00), NOT `started_at` (02:00:00) -- W10 QA
        # follow-up fix regression guard.
        self.assertIn("Last run completed at 2026-07-19T02:05:00+00:00.", html)

    def test_ac2_running_state_renders_distinctly(self):
        html = main_mod._job_status_html(_running())
        self.assertIn('data-status="running"', html)
        self.assertIn("in progress", html)

    def test_ac2_failed_state_renders_never_blank_never_stale_succeeded(self):
        html = main_mod._job_status_html(_failed())
        self.assertIn('data-status="failed"', html)
        self.assertIn("Last run failed at", html)
        self.assertNotIn("Last run completed", html, "a failed run must never render a stale success message")

    def test_ac2_all_four_states_produce_distinct_non_blank_output(self):
        rendered = {
            state["status"]: main_mod._job_status_html(state)
            for state in (_no_run_yet(), _succeeded(), _running(), _failed())
        }
        for status, html in rendered.items():
            self.assertTrue(html.strip(), f"{status} rendered blank")
            self.assertIn(f'data-status="{status}"', html)
        self.assertEqual(len(set(rendered.values())), 4, "all four states must render distinguishably")

    # -- AC1: single overall status, no per-connector/per-vendor breakdown --

    def test_ac1_no_per_connector_or_per_vendor_breakdown_in_any_state(self):
        banned = ("fathom", "notion", "hubspot", "connector", "vendor_saas", "vendor saas")
        for state in (_no_run_yet(), _succeeded(), _running(), _failed()):
            html = main_mod._job_status_html(state).lower()
            for term in banned:
                self.assertNotIn(term, html, f"{state['status']} state leaked per-vendor/connector detail: {term!r}")

    # -- AC3: ADR-0016 failed copy, R18 parity, links to gaps view ----------

    def test_ac3_failed_state_message_renders_verbatim_from_the_api_shape(self):
        job_status = _failed()
        html = main_mod._job_status_html(job_status)
        # R18 parity: the UI renders the SAME message string
        # `/api/job-status` would return for this exact dict -- no separate
        # wording invented here.
        self.assertIn(job_status["message"], html)

    def test_ac3_failed_state_links_to_the_gaps_view(self):
        html = main_mod._job_status_html(_failed())
        self.assertIn('href="/gaps"', html)

    def test_ac3_non_failed_states_do_not_render_a_gaps_link(self):
        for state in (_no_run_yet(), _succeeded(), _running()):
            html = main_mod._job_status_html(state)
            self.assertNotIn('href="/gaps"', html, f"{state['status']} state must not render the failed-only gaps link")

    # -- AC4: a reaped `running` row renders exactly like any other failure,
    #         through the SAME branch (no separate "stale" state to flap) --

    def test_ac4_reaped_and_organic_failures_render_through_the_identical_branch(self):
        organic_html = main_mod._job_status_html(_failed(organically=True))
        reaped_html = main_mod._job_status_html(_failed(organically=False))
        # Both must carry the SAME data-status and the SAME gaps link --
        # this function has no reap-specific branch to diverge on.
        for html in (organic_html, reaped_html):
            self.assertIn('data-status="failed"', html)
            self.assertIn('href="/gaps"', html)
        self.assertNotIn("running", organic_html.lower().split("job-status-message")[1])
        self.assertNotIn("running", reaped_html.lower().split("job-status-message")[1])

    def test_ac4_running_status_never_renders_when_status_is_failed(self):
        """Guards the literal "not a perpetual spinner" wording of AC4: once
        `status` is `failed` (which is what a reaped row looks like by the
        time it reaches this function -- see costs_api.fetch_job_status_response's
        own docstring), nothing here re-introduces a running/spinner cue."""
        html = main_mod._job_status_html(_failed())
        self.assertNotIn("in progress", html)
        self.assertNotIn('data-status="running"', html)

    # -- AC5: period_trustworthy gates nothing here because the visible copy
    #         never makes a "recomputed" claim to gate -----------------------

    def test_ac5_period_never_asserted_as_recomputed_in_visible_copy(self):
        for trustworthy in (True, False):
            html = main_mod._job_status_html(_succeeded(period_trustworthy=trustworthy))
            self.assertNotIn("recomput", html.lower())

    def test_ac5_period_trustworthy_flag_carried_as_a_data_attribute_only(self):
        html_true = main_mod._job_status_html(_succeeded(period_trustworthy=True))
        html_false = main_mod._job_status_html(_succeeded(period_trustworthy=False))
        self.assertIn('data-period-trustworthy="true"', html_true)
        self.assertIn('data-period-trustworthy="false"', html_false)
        # The VISIBLE message text is identical either way -- the flag does
        # not change the human-readable claim, only the data attribute.
        self.assertEqual(
            _succeeded(period_trustworthy=True)["message"],
            _succeeded(period_trustworthy=False)["message"],
        )

    def test_ac5_period_value_carried_as_a_data_attribute_when_present(self):
        html = main_mod._job_status_html(_succeeded(period="2026-07"))
        self.assertIn('data-period="2026-07"', html)

    def test_ac5_no_run_yet_state_carries_an_empty_period_attribute_not_a_crash(self):
        html = main_mod._job_status_html(_no_run_yet())
        self.assertIn('data-period=""', html)


# ---------------------------------------------------------------------------
# Live-DB: end-to-end through the real routes, real `job_run` rows, W2's
# real (already-PASS) `costs_api.fetch_job_status_response`.
# ---------------------------------------------------------------------------

@unittest.skipUnless(DB_AVAILABLE, "APP_DATABASE_URL not set/reachable")
class JobStatusViewLiveTests(unittest.TestCase):
    SENTINEL_YEAR = 2098  # distinct from test_costs_api.py's own 2099 sentinel

    @classmethod
    def setUpClass(cls):
        from app.db.migrate import run_migrations

        run_migrations(dsn=DSN)

    def setUp(self):
        from app.db.connection import get_connection

        self.conn = get_connection(DSN)
        self._clean()
        self._extra_ids: list = []

    def tearDown(self):
        self._clean()
        for run_id in getattr(self, "_extra_ids", []):
            with self.conn.cursor() as cur:
                cur.execute("DELETE FROM job_run WHERE id = %s", (run_id,))
            self.conn.commit()
        self.conn.close()

    def _clean(self):
        with self.conn.cursor() as cur:
            cur.execute(
                "DELETE FROM job_run WHERE started_at >= %s",
                (datetime(self.SENTINEL_YEAR, 1, 1, tzinfo=timezone.utc),),
            )
        self.conn.commit()

    def _insert_job_run(self, *, started_at, finished_at, status, trigger="scheduled", period=None):
        period = period or date(2026, 7, 1)
        with self.conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO job_run (trigger, triggered_by, period, status, started_at, finished_at)
                VALUES (%s, %s, %s, %s, %s, %s)
                RETURNING id
                """,
                (trigger, None, period, status, started_at, finished_at),
            )
            (run_id,) = cur.fetchone()
        self.conn.commit()
        return run_id

    def _client(self):
        from fastapi.testclient import TestClient

        from app.web.main import create_app

        return TestClient(create_app())

    # -- AC1/AC2/AC3: succeeded/failed newest-row rendering, live ----------

    def test_ac2_succeeded_newest_run_renders_idle_completed_on_the_live_route(self):
        run_id = self._insert_job_run(
            started_at=datetime(self.SENTINEL_YEAR, 1, 1, 10, 0, tzinfo=timezone.utc),
            finished_at=datetime(self.SENTINEL_YEAR, 1, 1, 10, 5, tzinfo=timezone.utc),
            status="succeeded",
        )
        client = self._client()
        resp = client.get("/", headers={"Accept": "text/html"})
        self.assertEqual(resp.status_code, 200)
        self.assertIn('data-status="succeeded"', resp.text)
        self.assertIn("Last run completed at", resp.text)
        # sanity: this really is the row we just inserted driving the headline
        api_body = client.get("/api/job-status").json()
        self.assertEqual(api_body["run_id"], run_id)
        self.assertEqual(api_body["status"], "succeeded")

    def test_ac3_failed_newest_run_renders_failed_with_gaps_link_live_and_json_parity(self):
        run_id = self._insert_job_run(
            started_at=datetime(self.SENTINEL_YEAR, 1, 2, 10, 0, tzinfo=timezone.utc),
            finished_at=datetime(self.SENTINEL_YEAR, 1, 2, 10, 5, tzinfo=timezone.utc),
            status="failed",
        )
        client = self._client()
        html_resp = client.get("/", headers={"Accept": "text/html"})
        self.assertIn('data-status="failed"', html_resp.text)
        self.assertIn("Last run failed at", html_resp.text)
        self.assertIn('href="/gaps"', html_resp.text)

        # R18 parity: `/api/job-status` and the shell's embedded JSON
        # `job_status` must carry the SAME status/message for the SAME
        # underlying row.
        api_body = client.get("/api/job-status").json()
        shell_body = client.get("/", headers={"Accept": "application/json"}).json()
        self.assertEqual(api_body["run_id"], run_id)
        self.assertEqual(shell_body["job_status"]["status"], api_body["status"])
        self.assertEqual(shell_body["job_status"]["message"], api_body["message"])
        self.assertEqual(shell_body["job_status"]["run_id"], api_body["run_id"])

    def test_ac2_running_newest_run_renders_running_live(self):
        self._insert_job_run(
            started_at=datetime(self.SENTINEL_YEAR, 1, 3, 10, 0, tzinfo=timezone.utc),
            finished_at=None,
            status="running",
        )
        client = self._client()
        resp = client.get("/", headers={"Accept": "text/html"})
        self.assertIn('data-status="running"', resp.text)
        self.assertIn("in progress", resp.text)

    def test_ac8_old_backfill_failure_does_not_hijack_the_headline_over_a_newer_succeeded_run(self):
        """W2 AC8 (already PASS) guarantees the data layer picks the newest
        row; this confirms the UI element renders whatever that already-
        correct selection returns, faithfully -- not a second, independent
        "which row wins" implementation."""
        self._insert_job_run(
            started_at=datetime(self.SENTINEL_YEAR, 1, 4, 8, 0, tzinfo=timezone.utc),
            finished_at=datetime(self.SENTINEL_YEAR, 1, 4, 8, 5, tzinfo=timezone.utc),
            status="failed",
        )
        self._insert_job_run(
            started_at=datetime(self.SENTINEL_YEAR, 1, 4, 12, 0, tzinfo=timezone.utc),
            finished_at=datetime(self.SENTINEL_YEAR, 1, 4, 12, 5, tzinfo=timezone.utc),
            status="succeeded",
        )
        client = self._client()
        resp = client.get("/", headers={"Accept": "text/html"})
        self.assertIn('data-status="succeeded"', resp.text)
        self.assertNotIn('data-status="failed"', resp.text)

    # -- Persistence across every page (W4 AC1 / W10 AC1 "persistent") -----

    def test_persistent_across_every_nav_page_with_the_same_status(self):
        from app.web.nav import NAV_ITEMS

        self._insert_job_run(
            started_at=datetime(self.SENTINEL_YEAR, 1, 5, 10, 0, tzinfo=timezone.utc),
            finished_at=datetime(self.SENTINEL_YEAR, 1, 5, 10, 5, tzinfo=timezone.utc),
            status="succeeded",
        )
        client = self._client()
        for path in ["/"] + [item.path for item in NAV_ITEMS]:
            resp = client.get(path, headers={"Accept": "text/html"})
            self.assertEqual(resp.status_code, 200, path)
            self.assertIn('id="job-status"', resp.text, path)
            self.assertIn('data-status="succeeded"', resp.text, path)

    # `/orgs/{org_id}` only reaches its `PeriodRangeError` branch AFTER
    # `costs_api.org_is_known` passes -- an org id the shared standing DB
    # doesn't currently recognize 404s before period validation even runs.
    # This sentinel is seeded/cleaned up by this test alone (distinct from
    # every other test file's own 900xx sentinel range -- see
    # tests/test_costs_api.py, tests/test_org_detail_view.py,
    # tests/test_totals_view.py, tests/test_gaps_view.py) so this test does
    # not depend on some OTHER test's fixture/org happening to still exist.
    ERROR_PATH_ORG_ID = 90910

    def test_persistent_on_the_validation_error_path_too_not_just_the_happy_path(self):
        """Regression (found live by qa-engineer during W10's independent
        verification, fixed here): `/unattributed` and `/orgs/{org_id}`'s
        `except costs_api.PeriodRangeError` branches used to omit `html=`
        when building the 400 response (unlike `/totals`'s equivalent
        branch, which always passed it) -- so `render()` silently fell back
        to bare JSON on THIS ONE PAGE STATE even when the caller asked for
        `text/html`, making the persistent job-status element (and the
        whole shell) disappear exactly on a validation-error page. AC1
        calls for the element on "every page"; an error page is still a
        page. Both routes now build the same `_shell_html(...,
        job_status=job_status)` on this branch that `/totals` already did."""
        self._insert_job_run(
            started_at=datetime(self.SENTINEL_YEAR, 1, 7, 10, 0, tzinfo=timezone.utc),
            finished_at=datetime(self.SENTINEL_YEAR, 1, 7, 10, 5, tzinfo=timezone.utc),
            status="succeeded",
        )
        with self.conn.cursor() as cur:
            # `verified_by` MUST be the genuine F3 marker, not an arbitrary
            # test string: costs_api.org_is_known now filters org_warehouse_
            # map rows on this exact value (defense-in-depth fix closing the
            # live incident where a test-sourced verified_by row rendered on
            # the live /totals dashboard as a real org) -- a non-genuine
            # value here would make this org unrecognized and 404 before
            # ever reaching the PeriodRangeError branch this test exercises.
            from app.web.costs_api import GENUINE_F3_VERIFIED_BY

            cur.execute(
                "INSERT INTO org_warehouse_map (org_id, warehouse_schema, verified_by, active) "
                "VALUES (%s, %s, %s, true)",
                (self.ERROR_PATH_ORG_ID, "warehouse_jobstatus_errorpath", GENUINE_F3_VERIFIED_BY),
            )
        self.conn.commit()
        try:
            client = self._client()
            bad_range_urls = [
                "/unattributed?from_period=zzzz&to_period=zzzz",
                f"/orgs/{self.ERROR_PATH_ORG_ID}?from_period=zzzz&to_period=zzzz",
            ]
            for url in bad_range_urls:
                resp = client.get(url, headers={"Accept": "text/html"})
                self.assertEqual(resp.status_code, 400, url)
                self.assertEqual(resp.headers["content-type"], "text/html; charset=utf-8", url)
                self.assertIn('id="job-status"', resp.text, f"{url} lost the persistent job-status element on its error page")
                self.assertIn('data-status="succeeded"', resp.text, url)

                # JSON must stay untouched by this fix -- still the bare
                # {"error", "detail"} shape, on the SAME underlying error, no
                # job_status key introduced as a side effect of this change.
                json_resp = client.get(url, headers={"Accept": "application/json"})
                self.assertEqual(json_resp.status_code, 400, url)
                self.assertEqual(json_resp.headers["content-type"], "application/json", url)
                json_body = json_resp.json()
                self.assertEqual(json_body["error"], "invalid_period_range", url)
                self.assertNotIn("job_status", json_body, url)
        finally:
            with self.conn.cursor() as cur:
                cur.execute(
                    "DELETE FROM org_warehouse_map WHERE org_id = %s", (self.ERROR_PATH_ORG_ID,)
                )
            self.conn.commit()

    def test_bare_shape_routes_omit_job_status_per_adr_0029_not_retrofitted(self):
        """ADR-0029: `/allocation-rules` and `/unattributed`'s JSON stays
        bare/`/api/*`-identical -- W10 does not retrofit an envelope onto
        them just to carry `job_status`. The element is still PERSISTENT in
        HTML (previous test); this locks in the JSON scope boundary."""
        self._insert_job_run(
            started_at=datetime(self.SENTINEL_YEAR, 1, 6, 10, 0, tzinfo=timezone.utc),
            finished_at=datetime(self.SENTINEL_YEAR, 1, 6, 10, 5, tzinfo=timezone.utc),
            status="succeeded",
        )
        client = self._client()
        for path in ("/allocation-rules", "/unattributed"):
            body = client.get(path, headers={"Accept": "application/json"}).json()
            self.assertNotIn("job_status", body, f"{path} must stay bare/api-identical (ADR-0029)")

    # -- AC4: a stale `running` row past MAX_RUN_AGE renders failed --------

    def test_ac4_stale_running_row_past_max_age_renders_failed_live_reaper_at_read_time(self):
        """C10's reaper (already PASS) runs at read time, inside
        `fetch_job_status_response`, before it selects the newest row. This
        proves THIS ticket's route actually observes that -- not just that
        the reaper works in isolation (C10's own test suite already proves
        that). Overrides `get_job_run_max_age_hours` down to ~0 so a row
        inserted moments ago is already stale, and inserts with a real
        (not sentinel-future) `started_at` -- the one case in this file
        where "newest row" cannot be made deterministic against a
        genuinely concurrent writer, so this test skips (never falsely
        fails) if it loses that race."""
        from app.web import costs_api as costs_api_mod

        real_get_max_age = costs_api_mod.get_job_run_max_age_hours
        costs_api_mod.get_job_run_max_age_hours = lambda: 0.0
        run_id = None
        try:
            run_id = self._insert_job_run(
                started_at=datetime.now(timezone.utc) - timedelta(seconds=2),
                finished_at=None,
                status="running",
                period=date(2026, 7, 1),
            )
            self._extra_ids.append(run_id)
            with self.conn.cursor() as cur:
                cur.execute("SELECT id FROM job_run ORDER BY started_at DESC LIMIT 1")
                (actual_newest_id,) = cur.fetchone()
            if actual_newest_id != run_id:
                self.skipTest(
                    "a concurrent writer inserted a newer job_run row between fixture "
                    "insert and read (known shared-DB race, not this ticket's "
                    f"regression); expected newest={run_id}, observed={actual_newest_id}"
                )
            client = self._client()
            resp = client.get("/", headers={"Accept": "text/html"})
            self.assertIn('data-status="failed"', resp.text, "a reaped running row must render failed, not running")
            self.assertNotIn('data-status="running"', resp.text)
            api_body = client.get("/api/job-status").json()
            self.assertEqual(api_body["run_id"], run_id)
            self.assertEqual(api_body["status"], "failed")
        finally:
            costs_api_mod.get_job_run_max_age_hours = real_get_max_age

    # -- AC2 "never" state: best-effort live confirmation ------------------

    def test_ac2_no_run_yet_state_is_honest_when_the_table_is_actually_empty(self):
        """Best-effort live confirmation, mirroring
        tests/test_costs_api.py::test_job_status_no_run_yet_is_honest_not_fabricated's
        own conditional pattern -- the shared standing DB is essentially
        never actually empty of `job_run` rows, so the deterministic
        pure-Python test above is this AC's real, reliable coverage; this
        only asserts the live route agrees WHEN the table happens to be
        empty, never forcing that precondition destructively."""
        with self.conn.cursor() as cur:
            cur.execute("SELECT count(*) FROM job_run")
            (n,) = cur.fetchone()
        if n != 0:
            self.skipTest("job_run is not empty on this shared standing DB right now")
        client = self._client()
        resp = client.get("/", headers={"Accept": "text/html"})
        self.assertIn('data-status="no_run_yet"', resp.text)
        self.assertIn("No run has completed yet.", resp.text)
