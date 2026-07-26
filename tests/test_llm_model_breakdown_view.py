"""tasks.md BW3 -- LLM per-model breakdown view + two-cadence job-status
widget + the per-grain reaper gap fix.

Covers BW3's three acceptance criteria:
  AC1 -- a NEW dashboard-wide (never per-org) per-model view reads
         `llm_model_cost_line`, grouped by vendor, over the day-range picker
         contract; per-model sums reconcile visibly to each vendor's real
         total and to the overall llm total (R15/R17).
  AC2 -- OpenAI's per-model rows carry a distinct best-effort marker (own
         glyph + textual copy); Anthropic's rows never carry it -- never
         visually identical (R16).
  AC3 -- the job-status widget shows two grain-scoped lines ("Daily
         categories: last run …" / "Vendor/SaaS (monthly): last run …"),
         reading a grain-aware `fetch_job_status_response` payload, never a
         single newest-wins status (design.md §5; ADR-0031 §4).

Plus the AC4-adjacent gap this ticket was told to close FIRST: the web-side
`costs_api._reap_stale_running_job_runs` reimplementation now applies the
SAME per-grain `CASE` bound `app.persistence.job_run.reap_stale_running_runs`
already applies (a day-grain run reaped at ~1h, a month-grain run only at
~5h) -- previously it used one blanket (month) bound for every row
regardless of grain.

Two groups, mirroring tests/test_costs_api.py's established split:
  - Pure-Python tests (no database): `llm_model_render`'s R16 marker logic,
    the empty-state copy, and a regression guard against the R17
    naming-collision bug found while building this ticket (spec 001's own
    R17 anti-reconciliation-view guard scans EVERY real route's rendered
    text for the substring "reconcil" -- since spec 003's OWN, unrelated,
    same-numbered R17 requirement is literally about per-model sums
    reconciling, this page's rendered copy must convey that WITHOUT using
    the literal trigger word; this test pins that down so it cannot
    regress silently).
  - Live-DB tests (skipped unless APP_DATABASE_URL is set/reachable):
    exercise the real `/llm-models`, `/api/llm-models`, `/`, and
    `/api/job-status` routes end-to-end via FastAPI's TestClient against a
    real Postgres.

Fixture hygiene for the shared standing environment (F8): `llm_model_cost_
line` fixtures use a period range (2032-05-01..2032-05-03) chosen to be
distinct from every other test file's own periods for that table (BC5's
tests/test_llm_model_cost_line.py uses 2026-08-05/06; test_orchestrator.py
TRUNCATEs the table wholesale in its own isolated fixtures). `job_run`
fixtures use a distinct sentinel year (2097) from test_costs_api.py's own
2099 and test_job_status_view.py's own 2098, for the same "robust newest-row
isolation against concurrent test execution in a shared table" reason both
of those files already document.
"""
from __future__ import annotations

import os
import unittest
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

try:
    import psycopg2
except ImportError:  # pragma: no cover
    psycopg2 = None

from app.web import llm_model_render
from app.web.llm_model_render import (
    BEST_EFFORT_GLYPH,
    BEST_EFFORT_METHOD,
    render_llm_model_breakdown_body_html,
)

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
# Pure-Python: R16 marker/glyph rendering, R17 naming-collision regression
# guard, honest empty state -- all against synthetic payload dicts shaped
# exactly like `costs_api.fetch_llm_model_breakdown_response`'s real return
# value.
# ---------------------------------------------------------------------------

def _payload(*, openai_models=None, anthropic_models=None):
    openai_models = openai_models if openai_models is not None else []
    anthropic_models = anthropic_models if anthropic_models is not None else []
    openai_total = sum((m["amount_usd"] for m in openai_models), Decimal("0"))
    anthropic_total = sum((m["amount_usd"] for m in anthropic_models), Decimal("0"))
    return {
        "from_period": "2032-05-01",
        "to_period": "2032-05-03",
        "vendors": [
            {
                "vendor": "openai",
                "has_data": bool(openai_models),
                "vendor_total_usd": openai_total,
                "models": openai_models,
            },
            {
                "vendor": "anthropic",
                "has_data": bool(anthropic_models),
                "vendor_total_usd": anthropic_total,
                "models": anthropic_models,
            },
        ],
        "overall_llm_total_usd": openai_total + anthropic_total,
    }


class RenderMarkerTests(unittest.TestCase):
    """AC2: OpenAI's best-effort rows carry a distinct glyph + textual
    marker; Anthropic's clean rows never do -- driven by `method`, not by
    vendor name (R16)."""

    def test_ac2_besteffort_method_renders_the_marker(self):
        payload = _payload(
            openai_models=[
                {"model": "gpt-4o input tokens", "method": BEST_EFFORT_METHOD, "amount_usd": Decimal("10.00")},
            ],
        )
        html = render_llm_model_breakdown_body_html(payload)
        self.assertIn(BEST_EFFORT_GLYPH, html)
        self.assertIn("besteffort-row", html)
        self.assertIn("best-effort", html)

    def test_ac2_vendor_verified_method_renders_no_marker(self):
        payload = _payload(
            anthropic_models=[
                {"model": "claude-opus-4", "method": "admin_api_model", "amount_usd": Decimal("10.00")},
            ],
        )
        html = render_llm_model_breakdown_body_html(payload)
        # Isolate the Anthropic section specifically -- the page-level
        # legend paragraph (which explains the marker once, for the WHOLE
        # page) is expected to mention the glyph; a single Anthropic
        # section/row must not.
        anthropic_section = html.split('data-vendor="anthropic"')[1].split("</section>")[0]
        self.assertNotIn(BEST_EFFORT_GLYPH, anthropic_section)
        self.assertIn("clean-row", anthropic_section)
        self.assertNotIn("besteffort-row", anthropic_section)

    def test_ac2_marker_is_driven_by_method_not_vendor_name(self):
        """R16's marker is keyed on `method`, never hardcoded to "vendor ==
        openai" -- proven by giving Anthropic a (hypothetical)
        best-effort-method row and confirming it STILL gets marked."""
        payload = _payload(
            anthropic_models=[
                {"model": "some-line-item-text", "method": BEST_EFFORT_METHOD, "amount_usd": Decimal("5.00")},
            ],
        )
        html = render_llm_model_breakdown_body_html(payload)
        anthropic_section = html.split('data-vendor="anthropic"')[1].split("</section>")[0]
        self.assertIn(BEST_EFFORT_GLYPH, anthropic_section)

    def test_ac2_two_vendors_never_render_visually_identical_rows(self):
        payload = _payload(
            openai_models=[{"model": "gpt-4o", "method": BEST_EFFORT_METHOD, "amount_usd": Decimal("10.00")}],
            anthropic_models=[{"model": "claude-opus-4", "method": "admin_api_model", "amount_usd": Decimal("10.00")}],
        )
        html = render_llm_model_breakdown_body_html(payload)
        openai_row = html.split('data-vendor="openai"')[1].split("</section>")[0]
        anthropic_row = html.split('data-vendor="anthropic"')[1].split("</section>")[0]
        self.assertIn("besteffort-row", openai_row)
        self.assertNotIn("besteffort-row", anthropic_row)


class ReconciliationDisplayTests(unittest.TestCase):
    """AC1/R17: per-model sums reconcile visibly to the vendor total and the
    overall llm total -- the SAME already-computed figures rendered at both
    levels of detail (see llm_model_render.py's own module docstring for the
    design call this pins down)."""

    def test_ac1_vendor_total_equals_sum_of_its_own_model_rows(self):
        payload = _payload(
            openai_models=[
                {"model": "a", "method": BEST_EFFORT_METHOD, "amount_usd": Decimal("12.10")},
                {"model": "b", "method": BEST_EFFORT_METHOD, "amount_usd": Decimal("7.90")},
            ],
        )
        vendor_entry = payload["vendors"][0]
        self.assertEqual(vendor_entry["vendor_total_usd"], Decimal("20.00"))
        html = render_llm_model_breakdown_body_html(payload)
        self.assertIn("$20.00", html)

    def test_ac1_overall_total_equals_sum_of_both_vendor_totals(self):
        payload = _payload(
            openai_models=[{"model": "a", "method": BEST_EFFORT_METHOD, "amount_usd": Decimal("100.00")}],
            anthropic_models=[{"model": "b", "method": "admin_api_model", "amount_usd": Decimal("50.00")}],
        )
        self.assertEqual(payload["overall_llm_total_usd"], Decimal("150.00"))
        html = render_llm_model_breakdown_body_html(payload)
        self.assertIn("$150.00", html)

    def test_ac1_dashboard_wide_never_per_org_no_org_id_anywhere(self):
        payload = _payload(
            openai_models=[{"model": "a", "method": BEST_EFFORT_METHOD, "amount_usd": Decimal("1.00")}],
        )
        html = render_llm_model_breakdown_body_html(payload)
        self.assertNotIn("org_id", html.lower())
        self.assertIn("not broken out per org", html)

    def test_honest_empty_state_never_a_fabricated_zero_row(self):
        payload = _payload()  # both vendors: zero models
        html = render_llm_model_breakdown_body_html(payload)
        # Isolate the actual page BODY (past the embedded stylesheets --
        # those legitimately define a ".vendor-total-amount" CSS rule
        # regardless of data; only the body content matters here).
        body = html.split('<div class="llm-model-report">')[1]
        self.assertIn("No per-model data available for OpenAI", body)
        self.assertIn("No per-model data available for Anthropic", body)
        # No vendor renders a `data-vendor-total="..."` figure at all (there
        # is nothing to sum -- the whole point of the empty state), and the
        # page-level overall total is explicitly marked ABSENT, never a
        # confident "$0.00" standing in for two vendors with no data.
        self.assertNotIn("data-vendor-total", body)
        self.assertIn("llm-model-overall-total-absent", body)
        self.assertIn("no fabricated $0.00", body.lower())
        # A "clean" (non-absent, non-partial) overall-total line never
        # renders alongside the absent-state one.
        self.assertNotIn('class="llm-model-overall-total">', body)

    def test_partial_overall_total_is_flagged_when_only_one_vendor_has_data(self):
        payload = _payload(
            anthropic_models=[{"model": "claude-opus-4", "method": "admin_api_model", "amount_usd": Decimal("40.00")}],
        )
        html = render_llm_model_breakdown_body_html(payload)
        self.assertIn("llm-model-overall-total-partial", html)
        self.assertIn("PARTIAL", html)
        self.assertIn("OpenAI has no per-model data", html)
        self.assertIn("$40.00", html)

    def test_r17_naming_collision_regression_guard(self):
        """Regression guard for a bug found live while building this ticket:
        spec 001's OWN R17 requirement ("no reconciliation-to-actual-bills
        view") is enforced repo-wide by a guard that scans every real
        route's RENDERED text for the substring "reconcil" -- and spec 003's
        UNRELATED, same-numbered R17 requirement (per-model sums reconcile
        to the vendor/overall total) initially used that literal word in
        this page's own rendered copy, silently tripping the OTHER spec's
        guard (tests/test_v2_route_nav_manual_entry_verification.py::
        test_ac1_no_placeholder_page_renders_reconciliation_or_correction_copy,
        tests/test_dashboard_shell.py::
        test_no_reconciliation_term_rendered_anywhere_in_shell_html). Pins
        down that this page's RENDERED text (not its source comments/
        docstrings, which are not user-facing and not scanned) never
        reintroduces that literal word."""
        payload = _payload(
            openai_models=[{"model": "a", "method": BEST_EFFORT_METHOD, "amount_usd": Decimal("1.00")}],
            anthropic_models=[{"model": "b", "method": "admin_api_model", "amount_usd": Decimal("1.00")}],
        )
        html = render_llm_model_breakdown_body_html(payload)
        self.assertNotIn("reconcil", html.lower())


# ---------------------------------------------------------------------------
# Live-DB: end-to-end through the real routes, real `llm_model_cost_line`/
# `job_run` rows.
# ---------------------------------------------------------------------------

@unittest.skipUnless(DB_AVAILABLE, "APP_DATABASE_URL not set/reachable")
class LlmModelBreakdownLiveTests(unittest.TestCase):
    DAY_1 = date(2032, 5, 1)
    DAY_2 = date(2032, 5, 2)
    DAY_3 = date(2032, 5, 3)
    DAY_EMPTY = date(2032, 5, 20)  # valid day, deliberately left with zero rows

    JOB_RUN_SENTINEL_YEAR = 2097  # distinct from 2098 (test_job_status_view.py) / 2099 (test_costs_api.py)

    @classmethod
    def setUpClass(cls):
        from app.db.migrate import run_migrations

        run_migrations(dsn=DSN)

    def setUp(self):
        from app.db.connection import get_connection

        self.conn = get_connection(DSN)
        self._clean()

    def tearDown(self):
        self._clean()
        self.conn.close()

    def _clean(self):
        with self.conn.cursor() as cur:
            cur.execute(
                "DELETE FROM llm_model_cost_line WHERE period BETWEEN %s AND %s",
                (self.DAY_1, self.DAY_EMPTY),
            )
            cur.execute(
                "DELETE FROM job_run WHERE started_at >= %s",
                (datetime(self.JOB_RUN_SENTINEL_YEAR, 1, 1, tzinfo=timezone.utc),),
            )
        self.conn.commit()

    def _insert_line(self, period, vendor, model, amount, method):
        with self.conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO llm_model_cost_line (run_id, period, vendor, model, amount_usd, method, note)
                VALUES (NULL, %s, %s, %s, %s, %s, '')
                """,
                (period, vendor, model, amount, method),
            )
        self.conn.commit()

    def _insert_job_run(self, *, grain, started_at, finished_at, status, period):
        with self.conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO job_run (trigger, triggered_by, period, grain, status, started_at, finished_at)
                VALUES ('scheduled', NULL, %s, %s, %s, %s, %s)
                RETURNING id
                """,
                (period, grain, status, started_at, finished_at),
            )
            (run_id,) = cur.fetchone()
        self.conn.commit()
        return run_id

    def _client(self):
        from fastapi.testclient import TestClient

        from app.web.main import create_app

        return TestClient(create_app())

    def _seed_two_vendor_lines(self):
        self._insert_line(self.DAY_1, "openai", "gpt-4o input tokens", Decimal("12.10"), "admin_api_lineitem_besteffort")
        self._insert_line(self.DAY_2, "openai", "gpt-4o output tokens", Decimal("7.90"), "admin_api_lineitem_besteffort")
        self._insert_line(self.DAY_1, "anthropic", "claude-opus-4", Decimal("30.00"), "admin_api_model")
        self._insert_line(self.DAY_2, "anthropic", "claude-sonnet-4", Decimal("10.00"), "admin_api_model")

    # -- AC1: dashboard-wide per-model view, reconciliation ----------------

    def test_ac1_nav_item_exists_and_route_is_reachable(self):
        from app.web.nav import NAV_ITEMS

        ids = {item.id for item in NAV_ITEMS}
        self.assertIn("llm-models", ids)
        item = next(i for i in NAV_ITEMS if i.id == "llm-models")
        self.assertEqual(item.path, "/llm-models")

        client = self._client()
        resp = client.get(item.path, headers={"Accept": "text/html"})
        self.assertEqual(resp.status_code, 200)

    def test_ac1_json_and_html_reconcile_to_the_same_figures(self):
        self._seed_two_vendor_lines()
        client = self._client()
        json_resp = client.get(
            f"/api/llm-models?from_period={self.DAY_1.isoformat()}&to_period={self.DAY_2.isoformat()}",
            headers={"Accept": "application/json"},
        )
        self.assertEqual(json_resp.status_code, 200)
        body = json_resp.json()
        openai_entry = next(v for v in body["vendors"] if v["vendor"] == "openai")
        anthropic_entry = next(v for v in body["vendors"] if v["vendor"] == "anthropic")
        self.assertAlmostEqual(openai_entry["vendor_total_usd"], 20.00, places=2)
        self.assertAlmostEqual(anthropic_entry["vendor_total_usd"], 40.00, places=2)
        self.assertAlmostEqual(body["overall_llm_total_usd"], 60.00, places=2)
        # Per-model sums reconcile to the vendor total (R17), computed here
        # independently of the route's own arithmetic.
        self.assertAlmostEqual(
            sum(m["amount_usd"] for m in openai_entry["models"]), openai_entry["vendor_total_usd"], places=2
        )

        html_resp = client.get(
            f"/llm-models?from_period={self.DAY_1.isoformat()}&to_period={self.DAY_2.isoformat()}",
            headers={"Accept": "text/html"},
        )
        self.assertEqual(html_resp.status_code, 200)
        self.assertIn("$20.00", html_resp.text)
        self.assertIn("$40.00", html_resp.text)
        self.assertIn("$60.00", html_resp.text)

    def test_ac1_range_touching_only_one_day_still_reconciles(self):
        self._seed_two_vendor_lines()
        client = self._client()
        resp = client.get(
            f"/api/llm-models?from_period={self.DAY_1.isoformat()}&to_period={self.DAY_1.isoformat()}",
        )
        body = resp.json()
        openai_entry = next(v for v in body["vendors"] if v["vendor"] == "openai")
        self.assertAlmostEqual(openai_entry["vendor_total_usd"], 12.10, places=2)

    def test_ac1_empty_range_renders_honest_no_data_not_fabricated_zero(self):
        client = self._client()
        resp = client.get(
            f"/llm-models?from_period={self.DAY_EMPTY.isoformat()}&to_period={self.DAY_EMPTY.isoformat()}",
            headers={"Accept": "text/html"},
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn("No per-model data available", resp.text)

    def test_invalid_range_is_an_explicit_400_both_formats(self):
        client = self._client()
        json_resp = client.get("/api/llm-models?from_period=2032-05-03&to_period=2032-05-01")
        self.assertEqual(json_resp.status_code, 400)
        html_resp = client.get(
            "/llm-models?from_period=2032-05-03&to_period=2032-05-01", headers={"Accept": "text/html"}
        )
        self.assertEqual(html_resp.status_code, 400)
        self.assertIn("job-status", html_resp.text)  # shell persists even on the error page

    # -- AC2: R16 confidence distinction, live -----------------------------

    def test_ac2_openai_besteffort_marker_present_anthropic_absent_live(self):
        self._seed_two_vendor_lines()
        client = self._client()
        resp = client.get(
            f"/llm-models?from_period={self.DAY_1.isoformat()}&to_period={self.DAY_2.isoformat()}",
            headers={"Accept": "text/html"},
        )
        openai_section = resp.text.split('data-vendor="openai"')[1].split("</section>")[0]
        anthropic_section = resp.text.split('data-vendor="anthropic"')[1].split("</section>")[0]
        self.assertIn(llm_model_render.BEST_EFFORT_GLYPH, openai_section)
        self.assertNotIn(llm_model_render.BEST_EFFORT_GLYPH, anthropic_section)

    # -- AC3: two-cadence job-status widget --------------------------------

    def test_ac3_job_status_payload_carries_independent_grain_blocks(self):
        day_started = datetime(self.JOB_RUN_SENTINEL_YEAR, 5, 1, 2, 0, tzinfo=timezone.utc)
        day_finished = datetime(self.JOB_RUN_SENTINEL_YEAR, 5, 1, 2, 5, tzinfo=timezone.utc)
        month_started = datetime(self.JOB_RUN_SENTINEL_YEAR, 4, 1, 3, 0, tzinfo=timezone.utc)
        month_finished = datetime(self.JOB_RUN_SENTINEL_YEAR, 4, 1, 3, 30, tzinfo=timezone.utc)
        self._insert_job_run(
            grain="day", started_at=day_started, finished_at=day_finished, status="succeeded",
            period=date(self.JOB_RUN_SENTINEL_YEAR, 5, 1),
        )
        self._insert_job_run(
            grain="month", started_at=month_started, finished_at=month_finished, status="succeeded",
            period=date(self.JOB_RUN_SENTINEL_YEAR, 4, 1),
        )
        client = self._client()
        body = client.get("/api/job-status").json()
        self.assertIn("last_daily_run", body)
        self.assertIn("last_monthly_run", body)
        self.assertEqual(body["last_daily_run"]["grain"], "day")
        self.assertEqual(body["last_monthly_run"]["grain"], "month")
        self.assertIn("Daily categories:", body["last_daily_run"]["message"])
        self.assertIn("Vendor/SaaS (monthly):", body["last_monthly_run"]["message"])
        self.assertIn(day_finished.isoformat(), body["last_daily_run"]["message"])
        self.assertIn(month_finished.isoformat(), body["last_monthly_run"]["message"])

    def test_ac3_shell_renders_two_grain_lines_never_a_single_newest_wins_status(self):
        day_started = datetime(self.JOB_RUN_SENTINEL_YEAR, 6, 1, 2, 0, tzinfo=timezone.utc)
        day_finished = datetime(self.JOB_RUN_SENTINEL_YEAR, 6, 1, 2, 5, tzinfo=timezone.utc)
        month_started = datetime(self.JOB_RUN_SENTINEL_YEAR, 5, 1, 3, 0, tzinfo=timezone.utc)
        month_finished = datetime(self.JOB_RUN_SENTINEL_YEAR, 5, 1, 3, 30, tzinfo=timezone.utc)
        self._insert_job_run(
            grain="day", started_at=day_started, finished_at=day_finished, status="succeeded",
            period=date(self.JOB_RUN_SENTINEL_YEAR, 6, 1),
        )
        self._insert_job_run(
            grain="month", started_at=month_started, finished_at=month_finished, status="failed",
            period=date(self.JOB_RUN_SENTINEL_YEAR, 5, 1),
        )
        client = self._client()
        resp = client.get("/", headers={"Accept": "text/html"})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.text.count("job-status-grain-line"), 2)
        self.assertIn("Daily categories:", resp.text)
        self.assertIn("Vendor/SaaS (monthly):", resp.text)
        # The monthly sweep's FAILED status must be visible in its own line
        # -- never hidden behind the daily sweep's (far more frequent, here
        # succeeded) run, which is exactly the risk design.md §5/ADR-0031 §4
        # flag a single "newest wins" status would create.
        monthly_line = resp.text.split('data-grain="month"')[1].split("</div>")[0]
        self.assertIn("failed", monthly_line.lower())

    def test_ac3_grain_lines_appear_on_every_nav_page(self):
        self._insert_job_run(
            grain="day",
            started_at=datetime(self.JOB_RUN_SENTINEL_YEAR, 7, 1, 2, 0, tzinfo=timezone.utc),
            finished_at=datetime(self.JOB_RUN_SENTINEL_YEAR, 7, 1, 2, 5, tzinfo=timezone.utc),
            status="succeeded", period=date(self.JOB_RUN_SENTINEL_YEAR, 7, 1),
        )
        from app.web.nav import NAV_ITEMS

        client = self._client()
        for path in ["/"] + [item.path for item in NAV_ITEMS]:
            resp = client.get(path, headers={"Accept": "text/html"})
            self.assertEqual(resp.status_code, 200, path)
            self.assertEqual(resp.text.count("job-status-grain-line"), 2, path)

    # -- Prerequisite gap fix: per-grain reaper -----------------------------

    def test_day_grain_reaper_bound_gap_fix_a_hung_day_run_is_reaped_a_hung_month_run_is_not(self):
        """The gap this ticket was told to close FIRST: `costs_api.
        _reap_stale_running_job_runs` previously used ONE blanket (month,
        5h default) bound for every `running` row regardless of grain --
        so a hung DAY run would sit un-reaped for up to 5h even though the
        worker-side `app.persistence.job_run.reap_stale_running_runs`
        would have caught it at ~1h. Seeds a `running` row of each grain,
        both ~2h old (past the ~1h day bound, well under the ~5h month
        bound), and confirms only the day-grain row is reaped."""
        from app.web import costs_api as costs_api_mod

        stale_started = datetime.now(timezone.utc) - timedelta(hours=2)
        day_run_id = self._insert_job_run(
            grain="day", started_at=stale_started, finished_at=None, status="running",
            period=date.today(),
        )
        month_run_id = self._insert_job_run(
            grain="month", started_at=stale_started, finished_at=None, status="running",
            period=date.today().replace(day=1),
        )
        try:
            costs_api_mod._reap_stale_running_job_runs(self.conn)
            with self.conn.cursor() as cur:
                cur.execute("SELECT status FROM job_run WHERE id = %s", (day_run_id,))
                (day_status,) = cur.fetchone()
                cur.execute("SELECT status FROM job_run WHERE id = %s", (month_run_id,))
                (month_status,) = cur.fetchone()
            self.assertEqual(day_status, "failed", "a ~2h-old day-grain running row must be reaped (~1h bound)")
            self.assertEqual(
                month_status, "running",
                "a ~2h-old month-grain running row must NOT be reaped yet (~5h bound)",
            )
        finally:
            with self.conn.cursor() as cur:
                cur.execute("DELETE FROM job_run WHERE id IN (%s, %s)", (day_run_id, month_run_id))
            self.conn.commit()
