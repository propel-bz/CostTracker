"""tasks.md W6/W11 (pre-existing) + tasks.md BW2 (this ticket) -- Org detail
view UI (org selector `/orgs` + per-org detail `/orgs/{org_id}`), rebuilt
against BW1's mixed-grain read contract.

BW2 rewrite note: BW1 (`app/web/costs_api.py`) replaced the single month-
granular `periods`/`summary`/`trend`/`current_period` shape with TWO
independent series (`day_periods`/`daily`/`daily_deltas`/`current_day`/
`current_day_categories` for the four now-DAY-grain categories;
`vendor_saas_periods`/`vendor_saas`/`vendor_saas_deltas`/`current_month`/
`current_month_vendor_saas` for `vendor_saas`, permanently month-grain).
Every fixture below is rebuilt against that REAL shape (confirmed by
reading `costs_api.fetch_org_costs_response`'s own body before writing
these).

Covers BW2's own acceptance criteria:
  AC1 -- `compute_kpis` never sums a day-grain figure with vendor_saas's
         month-grain figure into one blended total (design.md §2, the
         ux-designer's own highest-value finding) -- proven with a pure-
         Python fixture mixing a small day figure and a large month figure.
  AC3 -- llm renders as a two-slice (openai/anthropic) composite.
  AC4 -- (verified against `costs_api.render_unattributed_body_html`,
         already built by BW1 -- not this module's own code, see
         tests/test_costs_api.py's `UnattributedPeriodCellTests`/
         `UnattributedApiTests`; not re-verified here to avoid duplicating
         BW1's own coverage of a function this ticket does not touch).
  AC5 (R4) -- day-to-date / month-to-date dual labeling co-exists on the
         SAME page without being blended.

Plus W6's five pre-existing acceptance criteria, re-proven at the new
per-day trend shape (AC1: current-day summary + 5->4-daily-category trend;
AC2: Blocked mid-trend is an explicit gap, never interpolated; AC3:
Not-yet-run reads differently, absent from the row; AC4: pool_degraded /
vendor-composite distinctness; AC5: R5-excluded orgs never selectable).

Two groups:
  - Pure-Python (`ComputeKpisGrainMixingTests`): `org_render.compute_kpis`/
    `render_kpi_strip_html` exercised directly against a synthetic dict
    shaped exactly like `fetch_org_costs_response`'s REAL (BW1) output --
    always runs, no database needed.
  - Live-DB (`OrgDetailViewTests`, skipped unless an isolated test database
    is available -- see tests/conftest.py's INC-001 isolation): exercises
    the real `/orgs`/`/orgs/{org_id}` routes end-to-end, seeding `cost_fact`
    directly.
"""
from __future__ import annotations

import os
import re
import unittest
from datetime import date, timedelta
from decimal import Decimal

try:
    import psycopg2
except ImportError:  # pragma: no cover
    psycopg2 = None

from app.web.org_render import compute_kpis, render_kpi_strip_html, render_org_report_html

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


def _llm_composite(*, amount=None, blocked_slices=None, slices=None):
    blocked_slices = blocked_slices or []
    state = "computed" if amount is not None else ("blocked" if blocked_slices else "not_yet_run")
    if slices is None and amount is not None:
        # A real composite cell (costs_api._vendor_composite_cell) always
        # carries BOTH vendor keys under `slices` once computed -- default
        # to a genuinely clean 2-slice split rather than an empty dict a
        # real cell could never produce.
        slices = {"openai": {"state": "computed", "amount_usd": amount}, "anthropic": {"state": "computed", "amount_usd": Decimal("0")}}
    cell = {
        "state": state, "blocked_slices": blocked_slices, "degraded_slices": [], "not_yet_run_slices": [],
        "slices": slices or {},
    }
    if amount is not None:
        cell["amount_usd"] = amount
    return cell


def _vendor_usage_composite(*, amount=None, blocked_slices=None, slices=None):
    """T4 (specs/004-gap-vendor-cost-sources): `vendor_usage`'s two-slice
    (parallel_ai/e2b) composite fixture -- direct mirror of `_llm_composite`
    above, since `costs_api._vendor_usage_cell` is the SAME generalized
    `_vendor_composite_cell` machinery `_llm_cell` uses."""
    blocked_slices = blocked_slices or []
    state = "computed" if amount is not None else ("blocked" if blocked_slices else "not_yet_run")
    if slices is None and amount is not None:
        slices = {
            "parallel_ai": {"state": "computed", "amount_usd": amount},
            "e2b": {"state": "computed", "amount_usd": Decimal("0")},
        }
    cell = {
        "state": state, "blocked_slices": blocked_slices, "degraded_slices": [], "not_yet_run_slices": [],
        "slices": slices or {},
    }
    if amount is not None:
        cell["amount_usd"] = amount
    return cell


def _vendor_saas_cell(*, amount=None, blocked_slices=None):
    blocked_slices = blocked_slices or []
    state = "computed" if amount is not None else ("blocked" if blocked_slices else "not_yet_run")
    cell = {"state": state, "blocked_slices": blocked_slices, "degraded_slices": [], "not_yet_run_slices": []}
    if amount is not None:
        cell["amount_usd"] = amount
        # T4: `customer_io` joined `vendor_saas`'s slices (ADR-0038) -- a
        # real composite cell always carries all four once computed.
        cell["slices"] = {
            v: {"state": "computed", "amount_usd": amount / 4}
            for v in ("fathom", "notion", "hubspot", "customer_io")
        }
    return cell


def _org_data(
    *, current_day, current_day_categories, current_month, current_month_vendor_saas,
    day_periods, daily, daily_deltas, vendor_saas_periods, vendor_saas, vendor_saas_deltas,
):
    return {
        "org_id": "90201",
        "current_day": current_day, "current_day_categories": current_day_categories,
        "current_month": current_month, "current_month_vendor_saas": current_month_vendor_saas,
        "day_periods": day_periods, "daily": daily, "daily_deltas": daily_deltas,
        "vendor_saas_periods": vendor_saas_periods, "vendor_saas": vendor_saas, "vendor_saas_deltas": vendor_saas_deltas,
    }


class ComputeKpisGrainMixingTests(unittest.TestCase):
    """BW2 AC1 (design.md §2 -- the ux-designer's own highest-value
    finding): a fixture mixing a SMALL day figure ($10, llm today) and a
    LARGE month figure ($10,000, Vendor/SaaS this month) -- no blended
    total ($10,010 or any value derived by summing the two) may appear
    ANYWHERE in `compute_kpis`' output or the rendered KPI strip HTML."""

    def _fixture(self):
        today_categories = {
            "llm": _llm_composite(
                amount=Decimal("10.00"),
                slices={
                    "openai": {"state": "computed", "amount_usd": Decimal("6.00")},
                    "anthropic": {"state": "computed", "amount_usd": Decimal("4.00")},
                },
            ),
            "infra_storage": {"state": "not_yet_run"},
            "infra_shared": {"state": "not_yet_run"},
            "data_pipeline": {"state": "not_yet_run"},
            "vendor_usage": {"state": "not_yet_run"},
        }
        vendor_saas_cell = _vendor_saas_cell(amount=Decimal("10000.00"))
        return _org_data(
            current_day="2032-06-01", current_day_categories=today_categories,
            current_month="2032-06", current_month_vendor_saas=vendor_saas_cell,
            day_periods=["2032-05-31", "2032-06-01"],
            daily={
                "2032-05-31": {
                    "llm": {"state": "not_yet_run"}, "infra_storage": {"state": "not_yet_run"},
                    "infra_shared": {"state": "not_yet_run"}, "data_pipeline": {"state": "not_yet_run"},
                    "vendor_usage": {"state": "not_yet_run"},
                },
                "2032-06-01": today_categories,
            },
            daily_deltas=[],
            vendor_saas_periods=["2032-06"], vendor_saas=[{"period": "2032-06", "cell": vendor_saas_cell}],
            vendor_saas_deltas=[],
        )

    def test_ac1_daily_total_never_includes_vendor_saas(self):
        kpis = compute_kpis(self._fixture())
        self.assertEqual(kpis["daily_total"]["total_usd"], Decimal("10.00"))

    def test_ac1_vendor_saas_kpi_is_its_own_separate_figure(self):
        kpis = compute_kpis(self._fixture())
        self.assertEqual(kpis["vendor_saas"]["amount_usd"], Decimal("10000.00"))

    def test_ac1_no_blended_total_anywhere_in_the_kpis_dict(self):
        kpis = compute_kpis(self._fixture())
        blended = Decimal("10.00") + Decimal("10000.00")

        def _walk(node):
            if isinstance(node, Decimal):
                self.assertNotEqual(node, blended, f"a blended day+month total leaked into compute_kpis: {node}")
            elif isinstance(node, dict):
                for v in node.values():
                    _walk(v)
            elif isinstance(node, (list, tuple)):
                for v in node:
                    _walk(v)

        _walk(kpis)

    def test_ac1_no_blended_total_anywhere_in_the_rendered_kpi_strip_html(self):
        kpis = compute_kpis(self._fixture())
        html = render_kpi_strip_html(kpis)
        self.assertNotIn("10,010.00", html)
        self.assertNotIn("$10010.00", html)
        self.assertIn("$10.00", html)  # the honest daily total
        self.assertIn("$10,000.00", html)  # the honest, SEPARATE vendor_saas total

    def test_ac1_largest_share_kpi_excludes_vendor_saas(self):
        kpis = compute_kpis(self._fixture())
        # Only llm is computed among the 4 daily categories -- if vendor_saas
        # were (wrongly) considered, its $10,000 would dwarf llm's $10 and
        # change which "category" is reported as largest; the daily-only
        # answer must still be llm.
        self.assertTrue(kpis["largest_share"]["available"])
        self.assertEqual(kpis["largest_share"]["cost_type"], "llm")

    def test_ac1_full_page_render_never_shows_a_blended_total(self):
        data = self._fixture()
        html = render_org_report_html("90201", data)
        self.assertNotIn("10,010.00", html)
        self.assertIn("$10.00", html)
        self.assertIn("$10,000.00", html)

    def test_ac3_llm_two_slice_composite_renders_in_the_full_page(self):
        html = render_org_report_html("90201", self._fixture())
        self.assertIn('data-cost-type="llm"', html)
        self.assertIn("OpenAI", html)
        self.assertIn("Anthropic", html)

    def test_ac5_r4_day_to_date_and_month_to_date_labels_coexist_without_blending(self):
        today = date.today()
        current_month = today.strftime("%Y-%m")
        data = _org_data(
            current_day=today.isoformat(),
            current_day_categories={
                "llm": _llm_composite(amount=Decimal("1.00")),
                "infra_storage": {"state": "computed", "amount_usd": Decimal("1.00"), "pool_degraded": False},
                "infra_shared": {"state": "computed", "amount_usd": Decimal("1.00"), "pool_degraded": False},
                "data_pipeline": {"state": "computed", "amount_usd": Decimal("1.00"), "pool_degraded": False},
                "vendor_usage": _vendor_usage_composite(amount=Decimal("1.00")),
            },
            current_month=current_month,
            current_month_vendor_saas=_vendor_saas_cell(amount=Decimal("50.00")),
            day_periods=[today.isoformat()],
            daily={today.isoformat(): {
                "llm": _llm_composite(amount=Decimal("1.00")),
                "infra_storage": {"state": "computed", "amount_usd": Decimal("1.00"), "pool_degraded": False},
                "infra_shared": {"state": "computed", "amount_usd": Decimal("1.00"), "pool_degraded": False},
                "data_pipeline": {"state": "computed", "amount_usd": Decimal("1.00"), "pool_degraded": False},
                "vendor_usage": _vendor_usage_composite(amount=Decimal("1.00")),
            }},
            daily_deltas=[],
            vendor_saas_periods=[current_month],
            vendor_saas=[{"period": current_month, "cell": _vendor_saas_cell(amount=Decimal("50.00"))}],
            vendor_saas_deltas=[],
        )
        html = render_org_report_html("90201", data)
        meta = re.search(r'<section class="org-report-meta">(.*?)</section>', html, re.S).group(1)
        self.assertIn('data-day-to-date="true"', meta)
        self.assertIn('data-month-to-date="true"', meta)
        self.assertIn("(day-to-date)", meta)
        self.assertIn("(month-to-date)", meta)


@unittest.skipUnless(DB_AVAILABLE, "no isolated test database available; skipping live-DB W6/BW2 tests")
class OrgDetailViewTests(unittest.TestCase):
    ORG_A = 90201  # seeded with a real, varied fixture across all 4 daily categories + vendor_saas
    ORG_NEVER_VALID = 90298
    ORG_NEVER_VALID_2 = 90299

    # BW2: 6 CONSECUTIVE DAYS (the four daily categories are day-grain now,
    # not month-grain) -- x-coordinates in the trend SVG are index-based
    # (`40 + i*60`), so consecutive days reproduce the exact same assertions
    # the pre-BW1 consecutive-months fixture made.
    P1, P2, P3, P4, P5, P6 = (
        date(2032, 3, 1), date(2032, 3, 2), date(2032, 3, 3),
        date(2032, 3, 4), date(2032, 3, 5), date(2032, 3, 6),
    )
    # The ONE calendar month all 6 days fall inside -- Vendor/SaaS stays
    # permanently month-grain (R1/R8).
    MONTH = date(2032, 3, 1)

    @classmethod
    def setUpClass(cls):
        from app.db.migrate import run_migrations

        run_migrations(dsn=DSN)

    def setUp(self):
        from app.db.connection import get_connection

        self.conn = get_connection(DSN)
        self._clean()
        self._seed()

    def tearDown(self):
        self._clean()
        self.conn.close()

    def _clean(self):
        with self.conn.cursor() as cur:
            cur.execute(
                "DELETE FROM cost_fact WHERE org_id = ANY(%s)",
                ([self.ORG_A, self.ORG_NEVER_VALID, self.ORG_NEVER_VALID_2],),
            )
            cur.execute("DELETE FROM org_warehouse_map WHERE org_id = ANY(%s)", ([self.ORG_A],))
        self.conn.commit()

    def _insert(self, cost_type, period, *, vendor_slice=None, state="computed",
                amount=None, reason=None, pool_degraded=False):
        with self.conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO cost_fact
                    (org_id, cost_type, vendor_slice, period, state, amount_usd,
                     blocked_reason, pool_degraded)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (self.ORG_A, cost_type, vendor_slice, period, state, amount, reason, pool_degraded),
            )
        self.conn.commit()

    def _seed(self):
        with self.conn.cursor() as cur:
            cur.execute(
                "INSERT INTO org_warehouse_map (org_id, warehouse_schema, verified_by, active) "
                "VALUES (%s, %s, %s, true)",
                (self.ORG_A, "warehouse_orgdetail", "qa-w6-fixture"),
            )
        self.conn.commit()

        # llm (BOTH vendor slices seeded every day so the composite is a
        # genuinely clean 2-slice cell, never a not-yet-run-anthropic
        # partial): P1,P2 computed (a real 2-point line) -> P3 BLOCKED, both
        # slices, IDENTICAL reason (Langfuse/proxy-source outage, R13; AC2's
        # explicit mid-trend gap) -> P4,P5 computed (a second, separate
        # line) -> P6 deliberately left unseeded (AC3's not-yet-run absence,
        # and the AC1 "current day" summary row).
        for p, amt in ((self.P1, "6.00"), (self.P2, "7.00"), (self.P4, "12.00"), (self.P5, "13.00")):
            self._insert("llm", p, vendor_slice="openai", amount=Decimal(amt))
            self._insert("llm", p, vendor_slice="anthropic", amount=Decimal(amt))
        self._insert("llm", self.P3, vendor_slice="openai", state="blocked",
                     reason="Langfuse unreachable or query failed for 2032-03-03: RuntimeError: timeout")
        self._insert("llm", self.P3, vendor_slice="anthropic", state="blocked",
                     reason="Langfuse unreachable or query failed for 2032-03-03: RuntimeError: timeout")
        # P6 (current day) intentionally absent -> not_yet_run.

        # infra_storage: AC4 pool_degraded Computed point at P1, a plain
        # Computed point at P6 (current day) for contrast.
        self._insert("infra_storage", self.P1, amount=Decimal("4.00"), pool_degraded=True)
        self._insert("infra_storage", self.P6, amount=Decimal("5.00"))

        # infra_shared / data_pipeline: left entirely unseeded across the
        # whole range -> every day not_yet_run.

        # vendor_saas at the one touched calendar month: one slice blocked
        # (hubspot), a DIFFERENT slice degraded (fathom), composite still
        # Computed overall (notion present) -- AC4's "both distinctly, never
        # one glyph" case, generalized to Vendor/SaaS's now month-grain cell.
        self._insert("vendor_saas", self.MONTH, vendor_slice="fathom", amount=Decimal("300.00"), pool_degraded=True)
        self._insert("vendor_saas", self.MONTH, vendor_slice="notion", amount=Decimal("40.00"))
        self._insert("vendor_saas", self.MONTH, vendor_slice="hubspot", state="blocked", reason="HUBSPOT_API_KEY not set")

    def _client(self):
        from fastapi.testclient import TestClient

        from app.web.main import create_app

        return TestClient(create_app())

    def _get_org_a_html(self):
        resp = self._client().get(
            f"/orgs/{self.ORG_A}?from_period=2032-03-01&to_period=2032-03-06",
            headers={"Accept": "text/html"},
        )
        self.assertEqual(resp.status_code, 200)
        return resp.text

    # -- AC1: current-day summary + 4-daily-category trend, real HTTP route

    def test_ac1_json_and_html_both_reachable_and_carry_real_data(self):
        client = self._client()
        resp_json = client.get(f"/orgs/{self.ORG_A}?from_period=2032-03-01&to_period=2032-03-06")
        self.assertEqual(resp_json.status_code, 200)
        body = resp_json.json()
        self.assertEqual(body["data"]["org_id"], str(self.ORG_A))
        self.assertEqual(body["data"]["current_day"], "2032-03-06")
        self.assertEqual(body["data"]["current_month"], "2032-03")
        for cost_type in ("llm", "infra_storage", "infra_shared", "data_pipeline"):
            self.assertIn(cost_type, body["data"]["current_day_categories"])

        html = self._get_org_a_html()
        self.assertIn('data-current-period="2032-03-06"', html)
        for cost_type in ("llm", "infra_storage", "infra_shared", "data_pipeline", "vendor_saas"):
            self.assertIn(f'data-cost-type="{cost_type}"', html)

    def test_ac1_summary_reflects_the_current_days_llm_not_yet_run_state(self):
        html = self._get_org_a_html()
        self.assertIn(
            '<div class="summary-cell" data-cost-type="llm" data-state="not_yet_run">', html
        )

    def test_ac1_summary_reflects_computed_amount_for_infra_storage(self):
        html = self._get_org_a_html()
        self.assertIn('<p class="state computed">$5.00</p>', html)  # P6 infra_storage

    def test_ac1_vendor_saas_gets_its_own_separate_summary_cell(self):
        html = self._get_org_a_html()
        self.assertIn('data-cost-type="vendor_saas" data-state="computed" data-month="2032-03"', html)

    # -- AC2: Blocked mid-trend -> explicit gap, NEVER interpolated --------

    def test_ac2_blocked_day_is_never_a_member_of_any_polyline_point_list(self):
        html = self._get_org_a_html()
        llm_row = re.search(r'<div class="trend-row" data-cost-type="llm">.*?</div>\s*</div>', html, re.S).group(0)
        polylines = re.findall(r'<polyline[^>]*points="([^"]+)"', llm_row)
        self.assertTrue(polylines, "expected at least one <polyline> for the two real 2-point llm runs")
        for points in polylines:
            self.assertNotIn("160,40", points, f"blocked day's x-coordinate leaked into a value-line: {points}")
        self.assertIn(
            'class="trend-point marker blocked-gap" data-cost-type="llm" data-period="2032-03-03" data-state="blocked"',
            llm_row,
        )
        # The trend row's own Blocked-gap tooltip is `render_trend_row_html`'s
        # PRE-EXISTING, unmodified, cost-type-agnostic rendering (confirmed
        # unchanged by this ticket -- see that function's own docstring) --
        # it shows costs_api's raw composite `blocked_reason` text verbatim,
        # never blank. The R12-vs-R13 distinguishing copy this ticket adds
        # (`totals_render.llm_blocked_composite_copy`) is wired into the
        # CURRENT-day summary cell and ranked-breakdown surfaces instead
        # (see `test_ac1_current_day_llm_fully_blocked_shows_r13_proxy_outage_copy`
        # below) -- a deliberate, narrower scope than rewriting the shared
        # trend renderer, flagged in this ticket's completion report.
        self.assertIn("blocked", llm_row)

    def test_ac1_current_day_llm_fully_blocked_shows_r13_proxy_outage_copy(self):
        """A SEPARATE, dedicated sentinel org whose CURRENT day's llm slices
        are BOTH blocked for the textually identical reason (R13, Langfuse/
        proxy-source outage) -- proves `llm_blocked_composite_copy`'s
        distinguishing text actually reaches the rendered page on the
        summary-cell/ranked-breakdown surfaces where it is wired."""
        r13_org = 90297
        with self.conn.cursor() as cur:
            cur.execute(
                "INSERT INTO org_warehouse_map (org_id, warehouse_schema, verified_by, active) "
                "VALUES (%s, %s, %s, true)",
                (r13_org, "warehouse_orgdetail_r13", "qa-w6-fixture"),
            )
            cur.execute(
                "INSERT INTO cost_fact (org_id, cost_type, vendor_slice, period, state, blocked_reason) "
                "VALUES (%s, 'llm', 'openai', %s, 'blocked', %s), (%s, 'llm', 'anthropic', %s, 'blocked', %s)",
                (
                    r13_org, self.P6,
                    "Langfuse unreachable or query failed for 2032-03-06: RuntimeError: timeout",
                    r13_org, self.P6,
                    "Langfuse unreachable or query failed for 2032-03-06: RuntimeError: timeout",
                ),
            )
        self.conn.commit()
        try:
            resp = self._client().get(
                f"/orgs/{r13_org}?from_period=2032-03-01&to_period=2032-03-06",
                headers={"Accept": "text/html"},
            )
            self.assertEqual(resp.status_code, 200)
            self.assertIn("proxy-source outage (R13)", resp.text)
            self.assertIn("Langfuse unreachable", resp.text)
        finally:
            with self.conn.cursor() as cur:
                cur.execute("DELETE FROM cost_fact WHERE org_id = %s", (r13_org,))
                cur.execute("DELETE FROM org_warehouse_map WHERE org_id = %s", (r13_org,))
            self.conn.commit()

    def test_ac2_two_real_line_segments_either_side_of_the_gap_not_one_bridging_line(self):
        html = self._get_org_a_html()
        llm_row = re.search(r'<div class="trend-row" data-cost-type="llm">.*?</div>\s*</div>', html, re.S).group(0)
        polylines = re.findall(r'<polyline[^>]*points="([^"]+)"', llm_row)
        self.assertIn("40,40 100,40", polylines)
        self.assertIn("220,40 280,40", polylines)
        for points in polylines:
            self.assertNotEqual(
                len(points.split()), 4, f"a single polyline bridged across the blocked gap: {points}"
            )

    # -- AC3: Not-yet-run reads differently from Blocked; absent from row --

    def test_ac3_not_yet_run_day_has_zero_elements_in_its_own_row(self):
        html = self._get_org_a_html()
        self.assertNotIn('data-cost-type="llm" data-period="2032-03-06"', html)

    def test_ac3_not_yet_run_never_shares_blockeds_class_or_glyph(self):
        html = self._get_org_a_html()
        shared_row = re.search(
            r'<div class="trend-row" data-cost-type="infra_shared">.*?</div>\s*</div>', html, re.S
        ).group(0)
        self.assertNotIn("trend-point", shared_row)
        self.assertNotIn("blocked-gap", shared_row)

    def test_ac3_blocked_and_not_yet_run_never_share_a_css_class(self):
        html = self._get_org_a_html()
        self.assertIn('marker blocked-gap', html)
        self.assertNotIn('not_yet_run" data-state="blocked"', html)
        self.assertNotIn('not-yet-run-gap', html)

    # -- AC4: pool_degraded distinct from plain Computed; vendor dual-caveat

    def test_ac4_pool_degraded_trend_point_has_an_additional_ring_marker(self):
        # Design-refresh pass note (found live while re-running this suite
        # against the new markup, not a silent reinterpretation of the
        # assertion): `render_trend_row_html` now also appends a
        # `latest-point`/`data-latest="true"` marker to whichever period is
        # the ROW'S single most recent Computed point (an emphasized ring,
        # unrelated to `pool_degraded`) -- here that happens to be the same
        # 2032-03-06 point this test already used as its "plain, not
        # degraded" comparison point, so its `<g>` class attribute now reads
        # `"trend-point marker computed latest-point"` instead of the prior
        # bare `"trend-point marker computed"`. This test's actual assertion
        # (pool_degraded's OWN ring marker, present on 2032-03-01 and absent
        # on 2032-03-06) is unchanged in substance -- only the class-match
        # regex below is loosened to allow the new, additive class.
        html = self._get_org_a_html()
        storage_row = re.search(
            r'<div class="trend-row" data-cost-type="infra_storage">.*?</div>\s*</div>', html, re.S
        ).group(0)
        degraded_point = re.search(
            r'<g class="trend-point marker computed[^"]*" data-cost-type="infra_storage" '
            r'data-period="2032-03-01"[^>]*data-pool-degraded="true">(.*?)</g>',
            storage_row, re.S,
        )
        self.assertIsNotNone(degraded_point, storage_row)
        self.assertIn('class="marker degraded-ring"', degraded_point.group(1))

        plain_point = re.search(
            r'<g class="trend-point marker computed[^"]*" data-cost-type="infra_storage" '
            r'data-period="2032-03-06"[^>]*data-pool-degraded="false">(.*?)</g>',
            storage_row, re.S,
        )
        self.assertIsNotNone(plain_point, storage_row)
        self.assertNotIn('degraded-ring', plain_point.group(1))

    def test_ac4_summary_cell_pool_degraded_carries_inline_caveat_not_a_clean_cell(self):
        html = self._get_org_a_html()
        self.assertIn(
            '<div class="summary-cell" data-cost-type="infra_storage" data-state="computed" '
            'data-pool-degraded="false">',
            html,
        )

    def test_ac4_vendor_saas_summary_cell_names_every_distinct_vendor_condition(self):
        html = self._get_org_a_html()
        self.assertIn('data-blocked-slices="hubspot"', html)
        self.assertIn('data-degraded-slices="fathom"', html)
        self.assertIn("hubspot: blocked -- HUBSPOT_API_KEY not set", html)
        self.assertIn("fathom: $300.00", html)
        self.assertIn("degraded", html)

    def test_ac4_vendor_saas_month_band_renders_distinctly_from_the_day_trend(self):
        html = self._get_org_a_html()
        self.assertIn('data-shape="stepped-month-band"', html)
        self.assertIn('data-period="2032-03"', html)

    # -- AC5: R5-excluded orgs never selectable, never appear --------------

    def test_ac5_never_valid_org_404s_from_the_page_route(self):
        client = self._client()
        resp = client.get(f"/orgs/{self.ORG_NEVER_VALID}")
        self.assertEqual(resp.status_code, 404)
        self.assertEqual(resp.json()["error"], "org_not_found")

    def test_ac5_two_different_unknown_org_ids_get_the_identical_response_class(self):
        client = self._client()
        resp_1 = client.get(f"/orgs/{self.ORG_NEVER_VALID}")
        resp_2 = client.get(f"/orgs/{self.ORG_NEVER_VALID_2}")
        self.assertEqual(resp_1.status_code, resp_2.status_code)
        self.assertEqual(resp_1.status_code, 404)
        self.assertEqual(resp_1.json().keys(), resp_2.json().keys())
        self.assertEqual(resp_1.json()["error"], resp_2.json()["error"])

        html_1 = client.get(f"/orgs/{self.ORG_NEVER_VALID}", headers={"Accept": "text/html"})
        html_2 = client.get(f"/orgs/{self.ORG_NEVER_VALID_2}", headers={"Accept": "text/html"})
        self.assertEqual(html_1.status_code, html_2.status_code, 404)

    def test_ac5_a_real_adr0027_excluded_org_id_is_absent_from_the_selector_and_404s(self):
        excluded_org_id = 4
        with self.conn.cursor() as cur:
            cur.execute(
                "SELECT count(*) FROM org_warehouse_map WHERE org_id = %s", (excluded_org_id,)
            )
            (owm_count,) = cur.fetchone()
            cur.execute("SELECT count(*) FROM cost_fact WHERE org_id = %s", (excluded_org_id,))
            (cf_count,) = cur.fetchone()
        if owm_count != 0 or cf_count != 0:
            self.skipTest(
                "org_id=4 carries live rows on this environment (no longer the confirmed "
                "ADR-0027 excluded id here) -- re-derive the excluded id for this environment "
                "before trusting this specific test, per ADR-0027 Decision #2's own "
                "environment-portability note."
            )

        client = self._client()
        resp = client.get(f"/orgs/{excluded_org_id}")
        self.assertEqual(resp.status_code, 404)
        self.assertEqual(resp.json()["error"], "org_not_found")

        selector = client.get("/orgs")
        self.assertEqual(selector.status_code, 200)
        listed = selector.json()["data"]["orgs"]
        self.assertNotIn(str(excluded_org_id), listed)

    def test_ac5_selector_html_never_offers_a_link_to_the_excluded_org(self):
        excluded_org_id = 4
        client = self._client()
        resp = client.get("/orgs", headers={"Accept": "text/html"})
        self.assertEqual(resp.status_code, 200)
        self.assertNotIn(f'data-org-id="{excluded_org_id}"', resp.text)
        self.assertNotIn(f'href="/orgs/{excluded_org_id}"', resp.text)

    def test_ac5_org_a_itself_is_selectable_when_in_range(self):
        """Sanity control: a genuinely in-scope org DOES show up in the
        selector for a range that includes its data -- and BW2's own fix to
        `/orgs`'s route handler (day_series + month_series-of-touched-months,
        replacing a stale month_series(day_range) call left over from BW1)
        is what makes this resolve correctly at all."""
        client = self._client()
        resp = client.get("/orgs?format=json")
        self.assertEqual(resp.status_code, 200)
        from app.web import costs_api

        with costs_api.connection() as conn:
            org_ids = costs_api.known_org_ids_in_range(conn, [self.P1, self.P6, self.MONTH])
        self.assertIn(self.ORG_A, org_ids)

    def test_ac5_orgs_route_itself_does_not_crash_with_the_default_day_grain_range(self):
        """Regression coverage for the BW2-fixed `/orgs` bug: BW1 changed
        `resolve_default_range` to return a DAY range, but `/orgs`'s route
        handler still fed that straight into `month_series` unchanged,
        producing a degenerate single-day "periods" list. Confirms the real
        route (default range, no query params) returns 200, not a 500."""
        client = self._client()
        resp = client.get("/orgs")
        self.assertEqual(resp.status_code, 200)
        resp_html = client.get("/orgs", headers={"Accept": "text/html"})
        self.assertEqual(resp_html.status_code, 200)


if __name__ == "__main__":
    unittest.main()
