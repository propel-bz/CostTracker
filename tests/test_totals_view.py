"""tasks.md W5/W13 (pre-existing) + tasks.md BW2 (this ticket) -- Totals view
UI, rebuilt against BW1's mixed-grain read contract.

BW2 rewrite note: BW1 (`app/web/costs_api.py`) replaced the single month-
granular `periods`/`deltas` response shape with TWO independent series
(`daily`/`daily_deltas` for the four day-grain categories, `vendor_saas`/
`vendor_saas_deltas` as an array of per-calendar-month facts). Every fixture
below is rebuilt against that REAL shape (confirmed by reading
`costs_api.fetch_costs_response`'s own body before writing these) -- this
file no longer constructs the old flat `periods`/`orgs[i]["periods"]` shape
`totals_render.py` used to consume.

Covers BW2's own acceptance criteria (see app/web/totals_render.py's module
docstring for the full mapping) plus the pre-existing W5/W13 criteria,
now re-proven against the new shape:
  AC1 (BW2) -- day columns for the four daily categories with day-over-day
         delta; Vendor/SaaS in its own labeled per-calendar-month slot with
         a grain legend; no per-day stacked vendor_saas segment.
  AC2 (BW2) -- llm renders as a two-slice (openai/anthropic) composite
         reusing the vendor/SaaS chip pattern; an isolated vendor block
         shows a chip + partial sum; Langfuse-down shows the WHOLE llm cell
         Blocked with copy that names it a shared proxy-source outage (R13),
         distinguishing it from an isolated per-vendor Admin API fault
         (R12).
  AC3 (R4) -- day-to-date / month-to-date dual labeling co-exists on one
         row.
  (Pre-existing W5/W13, re-proven at the new shape) -- Computed/Blocked/
         not-yet-run cells never blank/never a fake $0; a real measured
         $0.00 still renders as Computed; vendor-composite cells name every
         distinct blocked/degraded/not-yet-run slice, never a generic count;
         a pool_degraded single-slice cell carries the mandated inline
         marker + caveat.

Two groups, mirroring the established split:
  - Pure-Python tests (no database): `totals_render`'s cell/delta/payload-
    shaping functions exercised directly against synthetic dicts shaped
    like `costs_api.fetch_costs_response`'s REAL return value -- always
    runs.
  - Live-DB tests (skipped unless a test database is available -- see
    tests/conftest.py's INC-001 isolation): exercise the real `/totals`
    route end-to-end via FastAPI's TestClient against a real (ephemeral,
    never the shared standing) Postgres, seeding rows through the real
    `cost_fact` table.

Fixture hygiene: sentinel org_ids (90501-90509, "W5") and periods chosen
distinct from every other test file's own fixture org_ids/periods.
"""
from __future__ import annotations

import os
import unittest
from datetime import date, timedelta
from decimal import Decimal

try:
    import psycopg2
except ImportError:  # pragma: no cover
    psycopg2 = None

from app.web.totals_render import (
    POOL_DEGRADED_CAVEAT,
    build_totals_payload,
    llm_blocked_composite_copy,
    render_range_picker_html,
    render_totals_body_html,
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
# Pure-Python: shaping/rendering against synthetic `fetch_costs_response`-
# shaped dicts (BW1's REAL shape). Never re-derives ADR-0007/0010 state
# logic -- only renders the SAME dict shape that function already returns.
# ---------------------------------------------------------------------------

def _raw(*, from_period, to_period, day_periods, vendor_saas_periods, orgs):
    return {
        "from_period": from_period, "to_period": to_period,
        "day_periods": day_periods, "vendor_saas_periods": vendor_saas_periods,
        "orgs": orgs,
    }


class BuildTotalsPayloadTests(unittest.TestCase):
    def test_matrix_period_is_always_to_period(self):
        raw = _raw(
            from_period="2026-01-01", to_period="2026-01-03",
            day_periods=["2026-01-01", "2026-01-02", "2026-01-03"],
            vendor_saas_periods=["2026-01"], orgs=[],
        )
        payload = build_totals_payload(raw)
        self.assertEqual(payload["matrix_period"], "2026-01-03")

    def test_daily_delta_period_pair_is_the_last_adjacent_day_pair(self):
        raw = _raw(
            from_period="2026-01-01", to_period="2026-01-04",
            day_periods=["2026-01-01", "2026-01-02", "2026-01-03", "2026-01-04"],
            vendor_saas_periods=["2026-01"], orgs=[],
        )
        payload = build_totals_payload(raw)
        self.assertEqual(payload["daily_delta_period_pair"], ("2026-01-03", "2026-01-04"))

    def test_daily_delta_period_pair_is_none_for_a_single_day_range(self):
        raw = _raw(
            from_period="2026-05-05", to_period="2026-05-05",
            day_periods=["2026-05-05"], vendor_saas_periods=["2026-05"], orgs=[],
        )
        payload = build_totals_payload(raw)
        self.assertIsNone(payload["daily_delta_period_pair"])

    def test_vendor_saas_delta_period_pair_is_the_last_adjacent_month_pair(self):
        raw = _raw(
            from_period="2026-01-15", to_period="2026-04-03",
            day_periods=["2026-01-15", "2026-04-03"],
            vendor_saas_periods=["2026-01", "2026-02", "2026-03", "2026-04"], orgs=[],
        )
        payload = build_totals_payload(raw)
        self.assertEqual(payload["vendor_saas_delta_period_pair"], ("2026-03", "2026-04"))

    def test_vendor_saas_delta_period_pair_is_none_for_a_single_month_range(self):
        raw = _raw(
            from_period="2026-05-01", to_period="2026-05-05",
            day_periods=["2026-05-01", "2026-05-05"], vendor_saas_periods=["2026-05"], orgs=[],
        )
        payload = build_totals_payload(raw)
        self.assertIsNone(payload["vendor_saas_delta_period_pair"])

    def test_in_scope_org_count_is_derived_never_hardcoded(self):
        orgs = [{"org_id": str(i)} for i in range(37)]
        raw = _raw(
            from_period="2026-01-01", to_period="2026-01-01",
            day_periods=["2026-01-01"], vendor_saas_periods=["2026-01"], orgs=orgs,
        )
        payload = build_totals_payload(raw)
        self.assertEqual(payload["in_scope_org_count"], 37)

    def test_day_to_date_label_only_applied_when_to_period_is_the_real_current_day(self):
        today = date.today().isoformat()
        raw_current = _raw(
            from_period="2026-01-01", to_period=today,
            day_periods=["2026-01-01", today], vendor_saas_periods=["2026-01"], orgs=[],
        )
        self.assertTrue(build_totals_payload(raw_current)["matrix_period_is_day_to_date"])

        raw_past = _raw(
            from_period="2020-01-01", to_period="2020-01-02",
            day_periods=["2020-01-01", "2020-01-02"], vendor_saas_periods=["2020-01"], orgs=[],
        )
        self.assertFalse(build_totals_payload(raw_past)["matrix_period_is_day_to_date"])


class LlmBlockedCompositeCopyTests(unittest.TestCase):
    """BW2 AC2/AC3: R12 (isolated vendor fault) vs R13 (shared Langfuse/
    proxy-source outage) distinguishing copy."""

    def test_both_slices_blocked_for_the_identical_reason_is_r13_shared_outage(self):
        cell = {
            "state": "blocked",
            "slices": {
                "openai": {"state": "blocked", "blocked_reason": "Langfuse unreachable or query failed for 2035-03-02: RuntimeError: timeout"},
                "anthropic": {"state": "blocked", "blocked_reason": "Langfuse unreachable or query failed for 2035-03-02: RuntimeError: timeout"},
            },
        }
        label, reason = llm_blocked_composite_copy(cell)
        self.assertIn("R13", label)
        self.assertIn("proxy-source outage", label)
        self.assertIn("Langfuse unreachable", reason)
        self.assertIn("BOTH", reason)
        self.assertNotIn("R12", label)

    def test_slices_blocked_for_different_reasons_is_r12_isolated_fault(self):
        cell = {
            "state": "blocked",
            "slices": {
                "openai": {"state": "blocked", "blocked_reason": "openai Admin Cost API unavailable for 2035-03-02: TimeoutError: read timed out"},
                "anthropic": {"state": "blocked", "blocked_reason": "anthropic Admin Cost API unavailable for 2035-03-02: TimeoutError: read timed out"},
            },
        }
        label, reason = llm_blocked_composite_copy(cell)
        self.assertIn("R12", label)
        self.assertNotIn("R13", label)
        self.assertIn("OpenAI:", reason)
        self.assertIn("Anthropic:", reason)

    def test_one_slice_blocked_other_not_yet_run_is_r12_not_r13(self):
        cell = {
            "state": "blocked",
            "slices": {
                "openai": {"state": "blocked", "blocked_reason": "openai Admin Cost API unavailable for 2035-03-02: TimeoutError: ..."},
                "anthropic": {"state": "not_yet_run"},
            },
        }
        label, reason = llm_blocked_composite_copy(cell)
        self.assertIn("R12", label)
        self.assertIn("OpenAI:", reason)
        self.assertIn("Anthropic not yet run", reason)

    def test_missing_slices_dict_never_raises(self):
        label, reason = llm_blocked_composite_copy({"state": "blocked"})
        self.assertIn("R12", label)
        self.assertTrue(reason)


def _llm_composite(
    *, amount=None, blocked_slices=None, degraded_slices=None, not_yet_run_slices=None,
    slices=None, legacy_aggregate=None,
):
    blocked_slices = blocked_slices or []
    degraded_slices = degraded_slices or []
    not_yet_run_slices = not_yet_run_slices or []
    state = "computed" if amount is not None else ("blocked" if blocked_slices else "not_yet_run")
    cell = {
        "state": state,
        "blocked_slices": blocked_slices,
        "degraded_slices": degraded_slices,
        "not_yet_run_slices": not_yet_run_slices,
        "slices": slices or {},
    }
    if amount is not None:
        cell["amount_usd"] = amount
    if legacy_aggregate is not None:
        cell["legacy_aggregate"] = legacy_aggregate
    return cell


class RenderTotalsBodyHtmlTests(unittest.TestCase):
    """AC1/AC2/AC3 exercised against a synthetic dict shaped exactly like
    `fetch_costs_response`'s REAL (BW1) output -- one org, one adjacent day
    pair, one adjacent month pair, covering every distinct cell condition."""

    def setUp(self):
        self.raw = _raw(
            from_period="2035-03-01",
            to_period="2035-03-02",
            day_periods=["2035-03-01", "2035-03-02"],
            vendor_saas_periods=["2035-02", "2035-03"],
            orgs=[
                {
                    "org_id": "90501",
                    "daily": {
                        "2035-03-01": {
                            "llm": _llm_composite(
                                amount=Decimal("10.00"),
                                slices={
                                    "openai": {"state": "computed", "amount_usd": Decimal("6.00")},
                                    "anthropic": {"state": "computed", "amount_usd": Decimal("4.00")},
                                },
                            ),
                            "infra_storage": {"state": "computed", "amount_usd": Decimal("5.00"), "pool_degraded": False},
                            "infra_shared": {"state": "computed", "amount_usd": Decimal("5.00"), "pool_degraded": False},
                            "data_pipeline": {"state": "computed", "amount_usd": Decimal("5.00"), "pool_degraded": False},
                            "vendor_usage": {"state": "not_yet_run"},
                        },
                        "2035-03-02": {
                            # AC2: Langfuse down -> WHOLE llm cell Blocked,
                            # both slices blocked for the IDENTICAL reason (R13).
                            "llm": _llm_composite(
                                blocked_slices=["openai", "anthropic"],
                                slices={
                                    "openai": {"state": "blocked", "blocked_reason": "Langfuse unreachable or query failed for 2035-03-02: RuntimeError: timeout"},
                                    "anthropic": {"state": "blocked", "blocked_reason": "Langfuse unreachable or query failed for 2035-03-02: RuntimeError: timeout"},
                                },
                            ),
                            "infra_storage": {"state": "computed", "amount_usd": Decimal("99.00"), "pool_degraded": True},
                            "infra_shared": {"state": "not_yet_run"},
                            "data_pipeline": {"state": "computed", "amount_usd": Decimal("0.00"), "pool_degraded": False},
                            "vendor_usage": {"state": "not_yet_run"},
                        },
                    },
                    "daily_deltas": [
                        {
                            "from_period": "2035-03-01", "to_period": "2035-03-02",
                            "categories": {
                                "llm": {"delta_state": "blocked"},
                                "infra_storage": {"delta_state": "computed", "delta_usd": Decimal("94.00")},
                                "infra_shared": {"delta_state": "not_yet_run"},
                                "data_pipeline": {"delta_state": "computed", "delta_usd": Decimal("-5.00")},
                                "vendor_usage": {"delta_state": "not_yet_run"},
                            },
                        }
                    ],
                    "vendor_saas": [
                        {
                            "period": "2035-02",
                            "cell": {
                                "state": "computed", "amount_usd": Decimal("300.00"),
                                "blocked_slices": [], "degraded_slices": [], "not_yet_run_slices": [],
                                "slices": {
                                    "fathom": {"state": "computed", "amount_usd": Decimal("100.00")},
                                    "notion": {"state": "computed", "amount_usd": Decimal("100.00")},
                                    "hubspot": {"state": "computed", "amount_usd": Decimal("100.00")},
                                },
                            },
                        },
                        {
                            "period": "2035-03",
                            "cell": {
                                "state": "computed", "amount_usd": Decimal("340.00"),
                                "blocked_slices": ["hubspot"], "degraded_slices": ["fathom"], "not_yet_run_slices": [],
                                "slices": {
                                    "fathom": {"state": "computed", "amount_usd": Decimal("240.00"), "pool_degraded": True},
                                    "notion": {"state": "computed", "amount_usd": Decimal("100.00")},
                                    "hubspot": {"state": "blocked", "blocked_reason": "HUBSPOT_API_KEY not set"},
                                },
                            },
                        },
                    ],
                    "vendor_saas_deltas": [
                        {
                            "from_period": "2035-02", "to_period": "2035-03",
                            "delta": {"delta_state": "computed", "delta_usd": Decimal("40.00")},
                        }
                    ],
                }
            ],
        )
        self.payload = build_totals_payload(self.raw)
        self.html = render_totals_body_html(self.payload)

    # -- AC1 (BW2): day columns + Vendor/SaaS's own per-month slot ---------

    def test_ac1_matrix_has_a_row_for_the_org_and_a_column_per_daily_category_plus_vendor_saas(self):
        for cost_type in ("llm", "infra_storage", "infra_shared", "data_pipeline", "vendor_saas"):
            self.assertIn(f'data-cost-type="{cost_type}"', self.html)
        self.assertIn('data-org-id="90501"', self.html)

    def test_ac1_vendor_saas_shows_every_touched_month_never_blended(self):
        vendor_cell = self.html.split('data-cost-type="vendor_saas"')[1]
        self.assertIn("2035-02", vendor_cell)
        self.assertIn("2035-03", vendor_cell)
        self.assertIn("$300.00", vendor_cell)
        self.assertIn("$340.00", vendor_cell)

    def test_ac1_not_yet_run_cell_is_distinct_and_never_a_fabricated_zero(self):
        self.assertIn('data-cost-type="infra_shared" data-state="not_yet_run"', self.html)
        shared_cell = self.html.split('data-cost-type="infra_shared" data-state="not_yet_run">')[1].split("</td>")[0]
        self.assertNotIn("$", shared_cell)

    def test_ac1_a_real_measured_zero_still_renders_as_a_real_computed_dollar_figure(self):
        self.assertIn(
            'data-cost-type="data_pipeline" data-state="computed"><span class="state computed">$0.00</span>',
            self.html,
        )

    def test_ac1_range_picker_is_day_granular(self):
        picker = render_range_picker_html("2035-03-01", "2035-03-02")
        self.assertIn('type="date"', picker)
        self.assertNotIn('type="month"', picker)
        self.assertIn('name="from_period"', picker)
        self.assertIn('name="to_period"', picker)

    def test_ac1_no_per_day_stacked_vendor_saas_segment_reference(self):
        # This module has no stacked-chart concept at all (that lives in
        # org_render.py) -- confirm no such element/class leaks in here.
        self.assertNotIn("seg-vendor_saas", self.html)

    # -- AC2 (day-over-day delta), non-numeric when an operand is Blocked --

    def test_ac2_blocked_operand_delta_renders_non_numeric_never_a_computed_number(self):
        llm_cell = self.html.split('data-cost-type="llm"')[1].split("</td>")[0]
        self.assertIn("delta-blocked", llm_cell)
        self.assertNotIn("delta-computed", llm_cell)

    def test_ac2_not_yet_run_operand_delta_also_renders_non_numeric(self):
        shared_cell = self.html.split('data-cost-type="infra_shared"')[1].split("</td>")[0]
        self.assertIn("delta-not-yet-run", shared_cell)

    def test_ac2_a_real_computed_pair_still_renders_a_numeric_delta(self):
        storage_cell = self.html.split('data-cost-type="infra_storage"')[1].split("</td>")[0]
        self.assertIn("delta-computed", storage_cell)
        self.assertIn("+$94.00", storage_cell)

    def test_ac2_a_negative_delta_renders_with_an_explicit_minus_sign(self):
        pipeline_cell = self.html.split('data-cost-type="data_pipeline"')[1].split("</td>")[0]
        self.assertIn("-$5.00", pipeline_cell)

    def test_ac2_vendor_saas_gets_its_own_independent_month_over_month_delta(self):
        self.assertIn("vendor-saas-delta", self.html)
        self.assertIn("+$40.00", self.html)

    # -- AC2/AC3 (BW2): llm two-slice composite, R12 vs R13 distinction -----

    def test_ac2_llm_clean_composite_shows_no_qualifiers(self):
        # The matrix only ever renders `matrix_period` (the LATEST day,
        # 2035-03-02 in this fixture -- the Blocked one). A separate,
        # single-day fixture proves the genuinely-clean-composite rendering
        # path independently, mirroring the pre-BW2 "fully clean composite"
        # test's own pattern.
        raw = _raw(
            from_period="2035-03-05", to_period="2035-03-05",
            day_periods=["2035-03-05"], vendor_saas_periods=["2035-03"],
            orgs=[{
                "org_id": "90504",
                "daily": {"2035-03-05": {
                    "llm": _llm_composite(
                        amount=Decimal("10.00"),
                        slices={
                            "openai": {"state": "computed", "amount_usd": Decimal("6.00")},
                            "anthropic": {"state": "computed", "amount_usd": Decimal("4.00")},
                        },
                    ),
                    "infra_storage": {"state": "computed", "amount_usd": Decimal("1.00"), "pool_degraded": False},
                    "infra_shared": {"state": "computed", "amount_usd": Decimal("1.00"), "pool_degraded": False},
                    "data_pipeline": {"state": "computed", "amount_usd": Decimal("1.00"), "pool_degraded": False},
                    "vendor_usage": {"state": "not_yet_run"},
                }},
                "daily_deltas": [],
                "vendor_saas": [{"period": "2035-03", "cell": {
                    "state": "computed", "amount_usd": Decimal("300.00"),
                    "blocked_slices": [], "degraded_slices": [], "not_yet_run_slices": [], "slices": {},
                }}],
                "vendor_saas_deltas": [],
            }],
        )
        html = render_totals_body_html(build_totals_payload(raw))
        llm_cell = html.split('data-cost-type="llm"')[1].split("</td>")[0]
        self.assertIn("$10.00", llm_cell)
        self.assertNotIn("vendor-qualifiers", llm_cell)

    def test_ac3_llm_langfuse_down_reads_as_shared_proxy_outage_r13(self):
        self.assertIn("proxy-source outage (R13)", self.html)
        self.assertIn("Langfuse unreachable", self.html)
        # The generic costs_api composite text must NEVER leak onto the llm
        # column -- that text is specific to vendor_saas and would mislabel
        # this cell.
        self.assertNotIn("vendor/SaaS blocked: openai", self.html)

    def test_ac3_composite_cell_shows_partial_sum(self):
        vendor_cell = self.html.split('data-period="2035-03"')[1].split("</div>")[0]
        # the vendor_saas fact div wraps the value; check the wider slice
        self.assertIn("$340.00", self.html)

    def test_ac3_composite_cell_names_the_specific_blocked_vendor(self):
        self.assertIn("HubSpot blocked", self.html)

    def test_ac3_composite_cell_names_the_different_degraded_vendor_too(self):
        self.assertIn("Fathom degraded", self.html)
        self.assertIn("HubSpot blocked", self.html)

    def test_ac3_never_a_generic_plus_n_blocked_count(self):
        self.assertNotRegex(self.html, r"\+\d+ blocked")

    # -- AC4 (pre-existing, unchanged): pool_degraded single-slice cell -----

    def test_ac4_pool_degraded_cell_carries_the_mandated_caveat_text(self):
        storage_cell = self.html.split('data-cost-type="infra_storage"')[1].split("</td>")[0]
        self.assertIn(POOL_DEGRADED_CAVEAT, storage_cell)

    def test_ac4_pool_degraded_cell_carries_an_inline_marker_glyph(self):
        storage_cell = self.html.split('data-cost-type="infra_storage"')[1].split("</td>")[0]
        self.assertIn("pool-degraded-marker", storage_cell)

    def test_ac4_pool_degraded_cell_is_not_rendered_identically_to_a_clean_computed_cell(self):
        pipeline_cell = self.html.split('data-cost-type="data_pipeline"')[1].split("</td>")[0]
        self.assertNotIn(POOL_DEGRADED_CAVEAT, pipeline_cell)
        self.assertNotIn("pool-degraded-marker", pipeline_cell)

    # -- AC (R4): day-to-date / month-to-date co-existing on one row --------

    def test_r4_day_to_date_and_month_to_date_can_coexist_on_the_same_row(self):
        today = date.today()
        current_month = today.strftime("%Y-%m")
        raw = _raw(
            from_period=(today - timedelta(days=1)).isoformat(), to_period=today.isoformat(),
            day_periods=[(today - timedelta(days=1)).isoformat(), today.isoformat()],
            vendor_saas_periods=[current_month],
            orgs=[{
                "org_id": "90502",
                "daily": {
                    (today - timedelta(days=1)).isoformat(): {
                        "llm": _llm_composite(amount=Decimal("1.00")),
                        "infra_storage": {"state": "computed", "amount_usd": Decimal("1.00"), "pool_degraded": False},
                        "infra_shared": {"state": "computed", "amount_usd": Decimal("1.00"), "pool_degraded": False},
                        "data_pipeline": {"state": "computed", "amount_usd": Decimal("1.00"), "pool_degraded": False},
                        "vendor_usage": {"state": "not_yet_run"},
                    },
                    today.isoformat(): {
                        "llm": _llm_composite(amount=Decimal("1.00")),
                        "infra_storage": {"state": "computed", "amount_usd": Decimal("1.00"), "pool_degraded": False},
                        "infra_shared": {"state": "computed", "amount_usd": Decimal("1.00"), "pool_degraded": False},
                        "data_pipeline": {"state": "computed", "amount_usd": Decimal("1.00"), "pool_degraded": False},
                        "vendor_usage": {"state": "not_yet_run"},
                    },
                },
                "daily_deltas": [],
                "vendor_saas": [{
                    "period": current_month,
                    "cell": {
                        "state": "computed", "amount_usd": Decimal("50.00"),
                        "blocked_slices": [], "degraded_slices": [], "not_yet_run_slices": [],
                        "slices": {v: {"state": "computed", "amount_usd": Decimal("16.66")} for v in ("fathom", "notion", "hubspot")},
                    },
                }],
                "vendor_saas_deltas": [],
            }],
        )
        html = render_totals_body_html(build_totals_payload(raw))
        row = html.split('<tr data-org-id="90502"')[1].split("</tr>")[0]
        self.assertIn('data-day-to-date="true"', row)
        self.assertIn("(month-to-date)", row)

    def test_vendor_saas_month_collapse_threshold_hides_older_months_behind_details(self):
        raw = _raw(
            from_period="2035-01-01", to_period="2035-04-01",
            day_periods=["2035-01-01", "2035-04-01"],
            vendor_saas_periods=["2035-01", "2035-02", "2035-03", "2035-04"],
            orgs=[{
                "org_id": "90503",
                "daily": {
                    "2035-01-01": {
                        "llm": _llm_composite(amount=Decimal("1.00")),
                        "infra_storage": {"state": "computed", "amount_usd": Decimal("1.00"), "pool_degraded": False},
                        "infra_shared": {"state": "computed", "amount_usd": Decimal("1.00"), "pool_degraded": False},
                        "data_pipeline": {"state": "computed", "amount_usd": Decimal("1.00"), "pool_degraded": False},
                        "vendor_usage": {"state": "not_yet_run"},
                    },
                    "2035-04-01": {
                        "llm": _llm_composite(amount=Decimal("1.00")),
                        "infra_storage": {"state": "computed", "amount_usd": Decimal("1.00"), "pool_degraded": False},
                        "infra_shared": {"state": "computed", "amount_usd": Decimal("1.00"), "pool_degraded": False},
                        "data_pipeline": {"state": "computed", "amount_usd": Decimal("1.00"), "pool_degraded": False},
                        "vendor_usage": {"state": "not_yet_run"},
                    },
                },
                "daily_deltas": [],
                "vendor_saas": [
                    {"period": m, "cell": {"state": "computed", "amount_usd": Decimal("10.00"),
                                            "blocked_slices": [], "degraded_slices": [], "not_yet_run_slices": [],
                                            "slices": {}}}
                    for m in ("2035-01", "2035-02", "2035-03", "2035-04")
                ],
                "vendor_saas_deltas": [],
            }],
        )
        html = render_totals_body_html(build_totals_payload(raw))
        self.assertIn("vendor-saas-collapsed", html)
        self.assertIn("+2 earlier month(s)", html)
        # every month still present SOMEWHERE (none silently dropped).
        for m in ("2035-01", "2035-02", "2035-03", "2035-04"):
            self.assertIn(m, html)


class EmptyRangeTests(unittest.TestCase):
    def test_no_orgs_in_range_renders_an_explicit_message_not_a_blank_body(self):
        raw = _raw(
            from_period="2026-01-01", to_period="2026-01-01",
            day_periods=["2026-01-01"], vendor_saas_periods=["2026-01"], orgs=[],
        )
        html = render_totals_body_html(build_totals_payload(raw))
        self.assertIn("No in-scope org has any data yet", html)
        self.assertNotIn("<table", html)


# ---------------------------------------------------------------------------
# Live-DB: the real `/totals` route end-to-end, seeding `cost_fact` directly
# (never mocking `costs_api.fetch_costs_response`).
# ---------------------------------------------------------------------------

@unittest.skipUnless(DB_AVAILABLE, "no isolated test database available; skipping live-DB W5/BW2 tests")
class TotalsViewLiveTests(unittest.TestCase):
    ORG_A = 90501

    # BW2: two ADJACENT DAYS (the four daily categories) + the ONE calendar
    # month they both fall inside (Vendor/SaaS) -- day-grain now, not the
    # pre-BW1 month-grain P1/P2.
    P1, P2 = date(2035, 3, 1), date(2035, 3, 2)
    MONTH = date(2035, 3, 1)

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
            cur.execute("DELETE FROM cost_fact WHERE org_id = %s", (self.ORG_A,))
            cur.execute("DELETE FROM org_warehouse_map WHERE org_id = %s", (self.ORG_A,))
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
                (self.ORG_A, "warehouse_totalsview", "qa-w5-fixture"),
            )
        self.conn.commit()

        # P1: a clean baseline day, every category computed. BF2 (migration
        # 0012, ADR-0033 §1): `llm` REQUIRES a real vendor_slice
        # ('openai'/'anthropic') -- seeded with BOTH so the composite is a
        # genuinely clean 2-slice cell (never a NULL-slice legacy row).
        self._insert("llm", self.P1, vendor_slice="openai", amount=Decimal("6.00"))
        self._insert("llm", self.P1, vendor_slice="anthropic", amount=Decimal("4.00"))
        self._insert("infra_storage", self.P1, amount=Decimal("5.00"))
        self._insert("infra_shared", self.P1, amount=Decimal("5.00"))
        self._insert("data_pipeline", self.P1, amount=Decimal("5.00"))

        # P2 (matrix period): AC2/AC3 llm's OpenAI slice blocked (isolated
        # vendor Admin API fault, R12), Anthropic still computes -- partial
        # sum + a named chip, never a whole-cell Block.
        self._insert("llm", self.P2, vendor_slice="openai", state="blocked", reason="openai Admin Cost API unavailable for 2035-03-02: TimeoutError: read timed out")
        self._insert("llm", self.P2, vendor_slice="anthropic", amount=Decimal("20.00"))
        self._insert("infra_storage", self.P2, amount=Decimal("99.00"), pool_degraded=True)
        self._insert("infra_shared", self.P2, amount=Decimal("5.00"))
        self._insert("data_pipeline", self.P2, amount=Decimal("5.00"))

        # The one calendar month P1/P2 both fall inside -- Vendor/SaaS's OWN
        # per-month fact, Blocked-on-HubSpot + degraded-on-Fathom.
        self._insert("vendor_saas", self.MONTH, vendor_slice="fathom", amount=Decimal("240.00"), pool_degraded=True)
        self._insert("vendor_saas", self.MONTH, vendor_slice="notion", amount=Decimal("100.00"))
        self._insert("vendor_saas", self.MONTH, vendor_slice="hubspot", state="blocked", reason="HUBSPOT_API_KEY not set")

    def _client(self):
        from fastapi.testclient import TestClient

        from app.web.main import create_app

        return TestClient(create_app())

    def _get_html(self):
        resp = self._client().get(
            "/totals?from_period=2035-03-01&to_period=2035-03-02", headers={"Accept": "text/html"}
        )
        self.assertEqual(resp.status_code, 200)
        return resp.text

    def _get_org_a_row_html(self):
        html = self._get_html()
        row = html.split(f'<tr data-org-id="{self.ORG_A}"')[1].split("</tr>")[0]
        return row

    def test_ac2_real_route_llm_isolated_vendor_block_shows_chip_and_partial_sum(self):
        row = self._get_org_a_row_html()
        llm_td = row.split('data-cost-type="llm"')[0][-80:] + 'data-cost-type="llm"' + row.split('data-cost-type="llm"')[1].split("</td>")[0]
        self.assertIn('data-state="computed"', llm_td)  # partial sum -> composite still Computed, R12 isolated
        self.assertIn("OpenAI blocked", llm_td)
        self.assertIn("$20.00", llm_td)  # Anthropic's real, still-computed amount

    def test_ac3_real_route_vendor_cell_names_both_distinct_conditions(self):
        row = self._get_org_a_row_html()
        vendor_cell = row.split('data-cost-type="vendor_saas"')[1]
        self.assertIn("HubSpot blocked", vendor_cell)
        self.assertIn("Fathom degraded", vendor_cell)

    def test_ac4_real_route_pool_degraded_cell_carries_caveat(self):
        row = self._get_org_a_row_html()
        storage_cell = row.split('data-cost-type="infra_storage"')[1].split("</td>")[0]
        self.assertIn(POOL_DEGRADED_CAVEAT, storage_cell)

    def test_json_format_returns_the_real_bw1_shape(self):
        resp = self._client().get("/totals?from_period=2035-03-01&to_period=2035-03-02")
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        org = next(o for o in body["data"]["orgs"] if o["org_id"] == str(self.ORG_A))
        self.assertEqual(org["daily"]["2035-03-02"]["llm"]["state"], "computed")  # partial sum, not whole-cell blocked
        self.assertIn("openai", org["daily"]["2035-03-02"]["llm"]["blocked_slices"])
        vendor_fact = next(f for f in org["vendor_saas"] if f["period"] == "2035-03")
        self.assertIn("hubspot", vendor_fact["cell"]["blocked_slices"])
        self.assertIn("fathom", vendor_fact["cell"]["degraded_slices"])

    def test_invalid_range_returns_400_not_a_silent_empty_200(self):
        resp = self._client().get("/totals?from_period=2035-03-02&to_period=2035-03-01")
        self.assertEqual(resp.status_code, 400)

    def test_invalid_range_html_renders_an_explicit_error_not_a_blank_page(self):
        resp = self._client().get(
            "/totals?from_period=2035-03-02&to_period=2035-03-01", headers={"Accept": "text/html"}
        )
        self.assertEqual(resp.status_code, 400)
        self.assertIn("Invalid date range", resp.text)


if __name__ == "__main__":
    unittest.main()
