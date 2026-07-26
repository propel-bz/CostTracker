"""tasks.md W2 -- Read API: costs, org-detail, gaps, allocation-rules,
job-status.

BW1 (spec 003; plan.md C7; design.md §2/§5; ADR-0031/ADR-0033) REWRITE note:
`app/web/costs_api.py`'s `/api/costs`-family contract changed from a single
month-granular series spanning all five categories to a MIXED-GRAIN
contract: a day series drives `llm`/`infra_storage`/`infra_shared`/
`data_pipeline`; `vendor_saas` stays month-grain, returned as an array of
per-month facts, never day-split. This file's `LiveApiTests`/
`UnattributedApiTests` fixtures and assertions are rewritten in lockstep
(see costs_api.py's own module docstring for the full BW1 contract). Also,
BF2 (migration 0012, ADR-0033 §1) now requires every `cost_fact` row with
`cost_type='llm'` to carry a real `vendor_slice` (`openai`/`anthropic`) --
never NULL -- so every `llm` fixture insert below is updated to the new
valid shape (this was flagging ~54 tests across this file/test_org_detail_
view.py/test_totals_view.py as failing with a CHECK-violation before this
fix; see this ticket's completion report).

Two groups, mirroring tests/test_t15_persistence.py's established split:
  - Pure-Python tests (no database): period parsing/snapping/validation,
    delta-state logic, vendor composite-cell shaping. Always run.
  - Live-DB tests (skipped unless APP_DATABASE_URL is set/reachable):
    exercise the real `/api/*` routes end-to-end via FastAPI's TestClient
    against a real Postgres, and the costs_api data functions directly.

Fixture hygiene for the shared standing environment (F8): this file only
ever touches rows it creates itself, keyed on a small set of sentinel
org_ids (90001-90099) and a period range (2031-01..2031-04) chosen to be
far outside both "today"'s default display window and every other test
file's own fixture periods/orgs (test_t15_persistence.py uses 2026-07/
2026-09 + org_ids 1/2/99/101/102; test_orchestrator.py TRUNCATEs cost_fact/
job_run/unattributed_llm wholesale, which is why job_run rows here are
inserted with explicit far-future `started_at` timestamps (year 2099) --
the ONLY way to make a "newest job_run" assertion robust against
concurrent/out-of-order test execution in a shared table, since
`start_job_run` always stamps `now()` server-side.
"""
from __future__ import annotations

import os
import unittest
from datetime import date, datetime, timezone
from decimal import Decimal

try:
    import psycopg2
except ImportError:  # pragma: no cover
    psycopg2 = None

from app.web.costs_api import (
    EARLIEST_SUPPORTED_PERIOD,
    GENUINE_F3_VERIFIED_BY,
    PeriodRangeError,
    STATE_BLOCKED,
    STATE_COMPUTED,
    STATE_NOT_YET_RUN,
    _delta_cell,
    _org_warehouse_map_org_ids,
    _vendor_composite_cell,
    day_series,
    fmt_period,
    month_series,
    org_is_known,
    parse_period_param,
    validate_and_resolve_range,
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
# Pure-Python: BW1 AC1/AC5 period parsing, snapping, range validation.
# ---------------------------------------------------------------------------

class PeriodParsingTests(unittest.TestCase):
    def test_ac6_year_month_parses_to_month_start(self):
        self.assertEqual(parse_period_param("2026-07"), date(2026, 7, 1))

    def test_snap_to_month_true_still_snaps_a_full_date_backward_compat(self):
        """Default (`snap_to_month=True`) preserves the OLD ADR-0020
        behavior `app/web/refresh.py`'s still-monthly `/api/refresh` period
        trigger depends on (BW1's own module docstring) -- BW1 does not
        silently change this shared function's default for every caller."""
        self.assertEqual(parse_period_param("2026-07-15"), date(2026, 7, 1))
        self.assertEqual(parse_period_param("2026-07-31"), date(2026, 7, 1))
        self.assertEqual(parse_period_param("2026-07-01"), date(2026, 7, 1))

    def test_ac1_snap_to_month_false_returns_the_exact_day_no_snap(self):
        """BW1 AC1's literal test: `parse_period_param` accepts a full
        `YYYY-MM-DD` day value with NO month-snap when the caller opts in
        via `snap_to_month=False` -- the path `validate_and_resolve_range`
        (below) always uses for the four day-grain categories."""
        self.assertEqual(parse_period_param("2026-07-15", snap_to_month=False), date(2026, 7, 15))
        self.assertEqual(parse_period_param("2026-07-31", snap_to_month=False), date(2026, 7, 31))
        self.assertEqual(parse_period_param("2026-07-01", snap_to_month=False), date(2026, 7, 1))

    def test_ac7_unparseable_value_raises(self):
        for bad in ["not-a-period", "2026", "2026-13", "2026-02-30", "", "   "]:
            with self.assertRaises(PeriodRangeError, msg=bad):
                parse_period_param(bad)
            with self.assertRaises(PeriodRangeError, msg=bad):
                parse_period_param(bad, snap_to_month=False)

    def test_month_series_is_inclusive_and_monthly(self):
        series = month_series(date(2026, 11, 1), date(2027, 2, 1))
        self.assertEqual(
            series, [date(2026, 11, 1), date(2026, 12, 1), date(2027, 1, 1), date(2027, 2, 1)]
        )

    def test_ac1_day_series_is_inclusive_and_daily(self):
        series = day_series(date(2026, 1, 30), date(2026, 2, 2))
        self.assertEqual(
            series,
            [date(2026, 1, 30), date(2026, 1, 31), date(2026, 2, 1), date(2026, 2, 2)],
        )

    def test_ac1_full_date_range_params_are_not_month_snapped(self):
        """BW1 AC1's own explicit test: a day-value from_period/to_period
        drives an actual day series, never silently snapped to month
        boundaries -- R5's requirement."""
        from_day, to_day = validate_and_resolve_range("2026-07-15", "2026-07-18")
        self.assertEqual((from_day, to_day), (date(2026, 7, 15), date(2026, 7, 18)))
        self.assertEqual(
            day_series(from_day, to_day),
            [date(2026, 7, 15), date(2026, 7, 16), date(2026, 7, 17), date(2026, 7, 18)],
        )

    def test_ac1_vendor_saas_month_touched_series_straddles_two_months(self):
        """design.md §3's own documented example: a range straddling a
        month boundary touches BOTH calendar months for vendor_saas, never
        just the one `to_period` happens to fall in."""
        from app.web.costs_api import current_month_start

        from_day, to_day = validate_and_resolve_range("2026-06-23", "2026-07-22")
        months = month_series(current_month_start(from_day), current_month_start(to_day))
        self.assertEqual(months, [date(2026, 6, 1), date(2026, 7, 1)])

    def test_ac7_inverted_range_raises(self):
        with self.assertRaises(PeriodRangeError):
            validate_and_resolve_range("2026-08", "2026-07")

    def test_ac7_unparseable_param_raises(self):
        with self.assertRaises(PeriodRangeError):
            validate_and_resolve_range("garbage", "2026-07")

    def test_ac7_wholly_outside_retained_history_raises(self):
        with self.assertRaises(PeriodRangeError):
            validate_and_resolve_range("1990-01", "1990-02")

    def test_ac7_range_touching_the_earliest_supported_period_is_valid(self):
        from_period, to_period = validate_and_resolve_range(
            fmt_period(EARLIEST_SUPPORTED_PERIOD), fmt_period(EARLIEST_SUPPORTED_PERIOD)
        )
        self.assertEqual(from_period, EARLIEST_SUPPORTED_PERIOD)
        self.assertEqual(to_period, EARLIEST_SUPPORTED_PERIOD)

    def test_ac5_default_range_omits_both_params_is_trailing_30_days(self):
        """design.md §3 / OQ-B5, resolved: trailing 30 days (today back 29
        days, inclusive) -- supersedes the pre-BW1 6-month default (ADR-0020
        §5) for this module's own `/api/costs`-family contract."""
        from_period, to_period = validate_and_resolve_range(None, None, today=date(2026, 7, 22))
        self.assertEqual(to_period, date(2026, 7, 22))
        self.assertEqual(from_period, date(2026, 6, 23))
        self.assertEqual((to_period - from_period).days, 29)


# ---------------------------------------------------------------------------
# Pure-Python: AC2 delta-state contract (ADR-0007 §1/§2). `_delta_cell`
# itself is grain-agnostic and UNCHANGED by BW1 -- these tests are unchanged.
# ---------------------------------------------------------------------------

class DeltaStateTests(unittest.TestCase):
    def test_both_computed_yields_numeric_delta(self):
        earlier = {"state": STATE_COMPUTED, "amount_usd": Decimal("10.00")}
        later = {"state": STATE_COMPUTED, "amount_usd": Decimal("15.00")}
        result = _delta_cell(earlier, later)
        self.assertEqual(result, {"delta_state": STATE_COMPUTED, "delta_usd": Decimal("5.00")})

    def test_ac2_blocked_operand_never_computed_against_implicit_zero(self):
        earlier = {"state": STATE_BLOCKED}
        later = {"state": STATE_COMPUTED, "amount_usd": Decimal("15.00")}
        result = _delta_cell(earlier, later)
        self.assertEqual(result["delta_state"], STATE_BLOCKED)
        self.assertNotIn("delta_usd", result, "a blocked operand must never produce a numeric delta")

    def test_ac2_not_yet_run_operand_never_computed_against_implicit_zero(self):
        earlier = {"state": STATE_NOT_YET_RUN}
        later = {"state": STATE_COMPUTED, "amount_usd": Decimal("15.00")}
        result = _delta_cell(earlier, later)
        self.assertEqual(result["delta_state"], STATE_NOT_YET_RUN)
        self.assertNotIn("delta_usd", result)

    def test_ac2_computed_blocked_not_yet_run_never_share_a_state_value(self):
        states = {
            _delta_cell({"state": STATE_COMPUTED, "amount_usd": Decimal("1")},
                        {"state": STATE_COMPUTED, "amount_usd": Decimal("2")})["delta_state"],
            _delta_cell({"state": STATE_BLOCKED}, {"state": STATE_COMPUTED, "amount_usd": Decimal("2")})["delta_state"],
            _delta_cell({"state": STATE_NOT_YET_RUN}, {"state": STATE_NOT_YET_RUN})["delta_state"],
        }
        self.assertEqual(states, {STATE_COMPUTED, STATE_BLOCKED, STATE_NOT_YET_RUN})


# ---------------------------------------------------------------------------
# Pure-Python: AC4 vendor/SaaS composite cell (ADR-0010), generalized by BW1
# (ADR-0033 §1) to also serve `llm`'s 2-vendor case.
# ---------------------------------------------------------------------------

class VendorCompositeCellTests(unittest.TestCase):
    def _row(self, state, amount=None, reason=None, pool_degraded=False,
             cost_type="vendor_saas", vendor_slice="x"):
        from app.web.costs_api import _Row

        return _Row(
            org_id=1, cost_type=cost_type, vendor_slice=vendor_slice, period=date(2026, 7, 1),
            state=state, amount_usd=amount, blocked_reason=reason, pool_degraded=pool_degraded,
        )

    def test_ac4_blocked_and_degraded_slices_are_separate_arrays_naming_different_vendors(self):
        slice_rows = {
            "fathom": self._row("computed", amount=Decimal("300.00"), pool_degraded=True),
            "notion": self._row("computed", amount=Decimal("40.00"), pool_degraded=False),
            "hubspot": self._row("blocked", reason="HUBSPOT_API_KEY not set"),
        }
        cell = _vendor_composite_cell(slice_rows)
        self.assertEqual(cell["state"], STATE_COMPUTED)
        self.assertEqual(cell["amount_usd"], Decimal("340.00"))
        self.assertEqual(cell["blocked_slices"], ["hubspot"])
        self.assertEqual(cell["degraded_slices"], ["fathom"])
        # The two arrays name DIFFERENT vendors in the same cell (AC4's
        # explicit requirement), never collapsed to one combined field.
        self.assertNotEqual(set(cell["blocked_slices"]), set(cell["degraded_slices"]))
        self.assertIsInstance(cell["blocked_slices"], list)
        self.assertIsInstance(cell["degraded_slices"], list)

    def test_all_slices_blocked_composite_is_blocked_not_a_fabricated_zero(self):
        slice_rows = {v: self._row("blocked", reason=f"{v} missing") for v in ("fathom", "notion", "hubspot")}
        cell = _vendor_composite_cell(slice_rows)
        self.assertEqual(cell["state"], STATE_BLOCKED)
        self.assertNotIn("amount_usd", cell)
        self.assertEqual(set(cell["blocked_slices"]), {"fathom", "notion", "hubspot"})

    def test_all_slices_not_yet_run_composite_is_not_yet_run(self):
        cell = _vendor_composite_cell({"fathom": None, "notion": None, "hubspot": None})
        self.assertEqual(cell["state"], STATE_NOT_YET_RUN)

    # -- BW1 AC4: the SAME function, reused/generalized for llm's 2-vendor
    #    case (ADR-0033 §1) -- no signature change, no hardcoded vendor list.

    def test_ac4_bw1_llm_two_vendor_composite_reuses_the_same_function(self):
        slice_rows = {
            "openai": self._row("computed", amount=Decimal("214.30"), cost_type="llm", vendor_slice="openai"),
            "anthropic": self._row(
                "blocked", reason="ANTHROPIC_ADMIN_API_KEY not set", cost_type="llm", vendor_slice="anthropic"
            ),
        }
        cell = _vendor_composite_cell(slice_rows)
        self.assertEqual(cell["state"], STATE_COMPUTED)
        self.assertEqual(cell["amount_usd"], Decimal("214.30"))
        self.assertEqual(cell["blocked_slices"], ["anthropic"])
        self.assertEqual(set(cell["slices"].keys()), {"openai", "anthropic"})

    def test_ac4_bw1_llm_both_vendors_blocked_is_blocked_never_a_fabricated_zero(self):
        slice_rows = {
            "openai": self._row(
                "blocked", reason="OPENAI_ADMIN_API_KEY not set", cost_type="llm", vendor_slice="openai"
            ),
            "anthropic": self._row(
                "blocked", reason="ANTHROPIC_ADMIN_API_KEY not set", cost_type="llm", vendor_slice="anthropic"
            ),
        }
        cell = _vendor_composite_cell(slice_rows)
        self.assertEqual(cell["state"], STATE_BLOCKED)
        self.assertNotIn("amount_usd", cell)

    def test_ac4_bw1_llm_both_vendors_not_yet_run_is_not_yet_run(self):
        cell = _vendor_composite_cell({"openai": None, "anthropic": None})
        self.assertEqual(cell["state"], STATE_NOT_YET_RUN)


# ---------------------------------------------------------------------------
# Pure-Python: BW1 / ADR-0033 Consequences -- `_llm_cell`'s explicit
# handling of a pre-cutover NULL-vendor_slice `llm` legacy aggregate row,
# coexisting with the new two-slice shape (never folded in, never dropped).
# ---------------------------------------------------------------------------

class LlmCellLegacyAggregateTests(unittest.TestCase):
    def _row(self, vendor_slice, state="computed", amount=None, reason=None):
        from app.web.costs_api import _Row

        return _Row(
            org_id=1, cost_type="llm", vendor_slice=vendor_slice, period=date(2026, 7, 1),
            state=state, amount_usd=amount, blocked_reason=reason, pool_degraded=False,
        )

    def test_legacy_null_slice_row_surfaces_as_an_explicit_legacy_aggregate(self):
        from app.web.costs_api import _llm_cell

        rows_by_key = {(1, "llm", None, date(2026, 7, 1)): self._row(None, amount=Decimal("50.00"))}
        cell = _llm_cell(rows_by_key, 1, date(2026, 7, 1))
        # Both real vendor slices are genuinely not_yet_run (no BC4 writer
        # has ever populated them for this legacy period) -- the composite
        # itself is honestly not_yet_run, NEVER a fabricated $50.
        self.assertEqual(cell["state"], STATE_NOT_YET_RUN)
        self.assertIn("legacy_aggregate", cell)
        self.assertEqual(
            cell["legacy_aggregate"],
            {"state": STATE_COMPUTED, "amount_usd": Decimal("50.00"), "pool_degraded": False},
        )

    def test_no_legacy_row_means_no_legacy_aggregate_key_at_all(self):
        from app.web.costs_api import _llm_cell

        cell = _llm_cell({}, 1, date(2026, 7, 1))
        self.assertNotIn("legacy_aggregate", cell)
        self.assertEqual(cell["state"], STATE_NOT_YET_RUN)

    def test_legacy_row_coexists_with_real_two_slice_rows_never_double_counted(self):
        from app.web.costs_api import _llm_cell

        rows_by_key = {
            (1, "llm", None, date(2026, 7, 1)): self._row(None, amount=Decimal("50.00")),
            (1, "llm", "openai", date(2026, 7, 1)): self._row("openai", amount=Decimal("10.00")),
            (1, "llm", "anthropic", date(2026, 7, 1)): self._row("anthropic", amount=Decimal("5.00")),
        }
        cell = _llm_cell(rows_by_key, 1, date(2026, 7, 1))
        self.assertEqual(cell["state"], STATE_COMPUTED)
        self.assertEqual(
            cell["amount_usd"], Decimal("15.00"),
            "the two-slice sum must never include the legacy aggregate figure",
        )
        self.assertEqual(cell["legacy_aggregate"]["amount_usd"], Decimal("50.00"))


# ---------------------------------------------------------------------------
# Pure-Python: tasks.md W9 AC1-4 -- `_unattributed_cell_from_row`'s
# state-shaping logic (no DB -- mirrors VendorCompositeCellTests' pattern
# above of exercising the pure cell-shaping helper directly with a
# hand-built row). `_UnattributedRow` gained a `vendor` field (BW1/
# ADR-0033 §3) with a default of `None`, placed LAST specifically so this
# class's own keyword-only construction below keeps working unchanged.
# ---------------------------------------------------------------------------

class UnattributedCellTests(unittest.TestCase):
    def _row(self, *, state="computed", amount=None, pct=None, reason=None):
        from app.web.costs_api import _UnattributedRow

        return _UnattributedRow(
            period=date(2032, 1, 1), state=state, amount_usd=amount, pct_of_llm=pct,
            blocked_reason=reason,
        )

    def test_no_row_at_all_is_not_yet_run(self):
        from app.web.costs_api import _unattributed_cell_from_row

        self.assertEqual(_unattributed_cell_from_row(None), {"state": STATE_NOT_YET_RUN})

    def test_ac3_blocked_row_surfaces_reason_carries_no_dollar_or_percent_field(self):
        from app.web.costs_api import _unattributed_cell_from_row

        row = self._row(state="blocked", amount=None, pct=None, reason="Langfuse unreachable")
        cell = _unattributed_cell_from_row(row)
        self.assertEqual(cell, {"state": STATE_BLOCKED, "blocked_reason": "Langfuse unreachable"})
        self.assertNotIn("amount_usd", cell)
        self.assertNotIn("pct_of_llm", cell)

    def test_ac2_computed_real_zero_pct_stays_a_real_zero_not_none(self):
        """100% attribution: unattributed $0 against a NONZERO total LLM
        spend -- `pct_of_llm` is a genuine computed `Decimal('0')`, not the
        DG-R11-PCT `None` case (AC2 vs AC4 -- must never be conflated)."""
        from app.web.costs_api import _unattributed_cell_from_row

        row = self._row(amount=Decimal("0.00"), pct=Decimal("0.000000"))
        cell = _unattributed_cell_from_row(row)
        self.assertEqual(cell["state"], STATE_COMPUTED)
        self.assertEqual(cell["amount_usd"], Decimal("0.00"))
        self.assertEqual(cell["pct_of_llm"], Decimal("0.000000"))
        self.assertIsNotNone(cell["pct_of_llm"])

    def test_ac4_computed_zero_denominator_pct_is_none_never_fabricated_zero(self):
        """DG-R11-PCT (ADR-0007 SS3, resolved): total LLM spend itself is
        genuinely $0 this period -- the ratio is undefined and must render
        as `None` (JSON `null`), never coerced to `0`/`"0%"`."""
        from app.web.costs_api import _unattributed_cell_from_row

        row = self._row(amount=Decimal("0.00"), pct=None)
        cell = _unattributed_cell_from_row(row)
        self.assertEqual(cell["state"], STATE_COMPUTED)
        self.assertEqual(cell["amount_usd"], Decimal("0.00"))
        self.assertIsNone(cell["pct_of_llm"])

    def test_ac1_no_severity_or_sla_key_on_any_cell_shape(self):
        from app.web.costs_api import _unattributed_cell_from_row

        cells = [
            _unattributed_cell_from_row(None),
            _unattributed_cell_from_row(self._row(state="blocked", reason="x")),
            _unattributed_cell_from_row(self._row(amount=Decimal("12.34"), pct=Decimal("0.05"))),
        ]
        for cell in cells:
            for key in cell:
                self.assertNotIn("severity", key.lower())
                self.assertNotIn("sla", key.lower())


# ---------------------------------------------------------------------------
# Pure-Python: BW1 AC4 -- `_unattributed_period_cell`'s per-(period, vendor)
# shaping, plus its own legacy_aggregate handling.
# ---------------------------------------------------------------------------

class UnattributedPeriodCellTests(unittest.TestCase):
    def _row(self, vendor, *, state="computed", amount=None, pct=None, reason=None):
        from app.web.costs_api import _UnattributedRow

        return _UnattributedRow(
            period=date(2032, 1, 1), state=state, amount_usd=amount, pct_of_llm=pct,
            blocked_reason=reason, vendor=vendor,
        )

    def test_both_vendors_present_are_independent_cells(self):
        from app.web.costs_api import _unattributed_period_cell

        rows_by_key = {
            (date(2032, 1, 1), "openai"): self._row("openai", amount=Decimal("42.50"), pct=Decimal("0.1")),
            (date(2032, 1, 1), "anthropic"): self._row(
                "anthropic", state="blocked", reason="Langfuse unreachable"
            ),
        }
        cell = _unattributed_period_cell(rows_by_key, date(2032, 1, 1))
        self.assertEqual(cell["openai"]["state"], STATE_COMPUTED)
        self.assertEqual(cell["openai"]["amount_usd"], Decimal("42.50"))
        self.assertEqual(cell["anthropic"]["state"], STATE_BLOCKED)
        self.assertNotIn("legacy_aggregate", cell)

    def test_no_rows_at_all_both_vendors_not_yet_run(self):
        from app.web.costs_api import _unattributed_period_cell

        cell = _unattributed_period_cell({}, date(2032, 1, 1))
        self.assertEqual(cell["openai"], {"state": STATE_NOT_YET_RUN})
        self.assertEqual(cell["anthropic"], {"state": STATE_NOT_YET_RUN})

    def test_legacy_null_vendor_row_surfaces_as_legacy_aggregate_not_split(self):
        from app.web.costs_api import _unattributed_period_cell

        rows_by_key = {(date(2032, 1, 1), None): self._row(None, amount=Decimal("15.00"), pct=Decimal("0.2"))}
        cell = _unattributed_period_cell(rows_by_key, date(2032, 1, 1))
        self.assertEqual(cell["openai"], {"state": STATE_NOT_YET_RUN})
        self.assertEqual(cell["anthropic"], {"state": STATE_NOT_YET_RUN})
        self.assertEqual(cell["legacy_aggregate"]["amount_usd"], Decimal("15.00"))


@unittest.skipUnless(DB_AVAILABLE, "APP_DATABASE_URL not set/reachable; skipping live-DB W2 tests")
class LiveApiTests(unittest.TestCase):
    """Exercises the five real `/api/*` FastAPI routes end-to-end via
    TestClient against a real Postgres, plus costs_api's data functions
    directly where a route-level assertion isn't the right layer.

    BW1 fixture (rewritten from the pre-BW1 single-month-series shape):
      - DAY_1/DAY_2 are two ADJACENT CALENDAR DAYS straddling a month
        boundary (2031-01-31 -> 2031-02-01) -- deliberately NOT a month
        apart, to prove the four day-grain categories' delta is genuinely
        day-over-day and independent of month boundaries (BW1 AC2).
      - MONTH_1/MONTH_2 (2031-01 / 2031-02) are `vendor_saas`'s own,
        separate month-start periods -- the SAME single request (whose
        `[from,to]` day range is DAY_1..DAY_2) touches both calendar months,
        so `vendor_saas`'s per-month fact array naturally covers both
        (design.md §2/§5).
    """

    ORG_A = 90001  # known, in-scope (has an org_warehouse_map row)
    ORG_B = 90002  # known, in-scope, no org_warehouse_map row -- only cost_fact
    ORG_NEVER_VALID = 90998
    ORG_NEVER_VALID_2 = 90999  # "excluded" stand-in -- same code path either way (AC3)

    DAY_1 = date(2031, 1, 31)
    DAY_2 = date(2031, 2, 1)
    MONTH_1 = date(2031, 1, 1)
    MONTH_2 = date(2031, 2, 1)
    DAY_EMPTY = date(2031, 4, 15)  # valid day, deliberately left with zero rows (AC7)

    JOB_RUN_SENTINEL_YEAR = 2099  # see module docstring: robust "newest run" isolation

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
                ([self.ORG_A, self.ORG_B, self.ORG_NEVER_VALID, self.ORG_NEVER_VALID_2],),
            )
            cur.execute(
                "DELETE FROM org_warehouse_map WHERE org_id = ANY(%s)", ([self.ORG_A, self.ORG_B],)
            )
            cur.execute(
                "DELETE FROM job_run WHERE started_at >= %s",
                (datetime(self.JOB_RUN_SENTINEL_YEAR, 1, 1, tzinfo=timezone.utc),),
            )
        self.conn.commit()

    def _insert_cost_fact(
        self, org_id, cost_type, period, *, vendor_slice=None, state="computed",
        amount=None, reason=None, pool_degraded=False,
    ):
        with self.conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO cost_fact
                    (org_id, cost_type, vendor_slice, period, state, amount_usd,
                     blocked_reason, pool_degraded)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (org_id, cost_type, vendor_slice, period, state, amount, reason, pool_degraded),
            )
        self.conn.commit()

    def _insert_job_run(self, *, started_at, finished_at, status, trigger="scheduled", period=None):
        period = period or date(2031, 1, 1)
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

    def _seed(self):
        # ORG_A: recognized via org_warehouse_map (F3 registry). Seeded with
        # the GENUINE F3 `verified_by` marker (not an arbitrary test string)
        # -- costs_api's org-scope readers now filter on this exact value
        # (see GENUINE_F3_VERIFIED_BY / the incident it closes), so a row
        # written with any other `verified_by` would NOT make this org
        # "recognized via org_warehouse_map" even with active=true. See
        # OrgWarehouseMapPollutionFilterTests below for that filter's own
        # dedicated coverage.
        with self.conn.cursor() as cur:
            cur.execute(
                "INSERT INTO org_warehouse_map (org_id, warehouse_schema, verified_by, active) "
                "VALUES (%s, %s, %s, true)",
                (self.ORG_A, "warehouse_a", GENUINE_F3_VERIFIED_BY),
            )
        self.conn.commit()

        # -- llm (BF2/ADR-0033 §1: ALWAYS two-slice, vendor_slice required) --
        # DAY_1: both vendors computed -> composite computed, sum=120.00.
        self._insert_cost_fact(self.ORG_A, "llm", self.DAY_1, vendor_slice="openai", amount=Decimal("100.00"))
        self._insert_cost_fact(self.ORG_A, "llm", self.DAY_1, vendor_slice="anthropic", amount=Decimal("20.00"))
        # DAY_2: openai computed, anthropic BLOCKED -> composite still
        # computed (partial sum=124.50), blocked_slices=["anthropic"] (R12:
        # one vendor blocked never blocks the other's slice).
        self._insert_cost_fact(self.ORG_A, "llm", self.DAY_2, vendor_slice="openai", amount=Decimal("124.50"))
        self._insert_cost_fact(
            self.ORG_A, "llm", self.DAY_2, vendor_slice="anthropic", state="blocked",
            reason="ANTHROPIC_ADMIN_API_KEY not set",
        )

        # -- infra_storage: computed+pool_degraded DAY_1, BLOCKED DAY_2
        #    (AC2's "verify with a range where one period is Blocked" --
        #    must NOT render as -$50.00, which is what "blocked treated as
        #    0" would produce).
        self._insert_cost_fact(
            self.ORG_A, "infra_storage", self.DAY_1, amount=Decimal("50.00"), pool_degraded=True
        )
        self._insert_cost_fact(
            self.ORG_A, "infra_storage", self.DAY_2, state="blocked", reason="monthly total not supplied"
        )

        # -- infra_shared: BLOCKED both days (proves blocked-vs-blocked never
        #    fabricates a numeric delta either).
        self._insert_cost_fact(
            self.ORG_A, "infra_shared", self.DAY_1, state="blocked", reason="monthly total not supplied"
        )
        self._insert_cost_fact(
            self.ORG_A, "infra_shared", self.DAY_2, state="blocked", reason="monthly total not supplied"
        )

        # data_pipeline deliberately left absent both days -> not_yet_run.

        # -- vendor_saas: MONTH_1 has one blocked + one degraded slice on
        #    DIFFERENT vendors (AC4); MONTH_2 is a clean, fully-computed
        #    month (proves vendor_saas's own independent month-over-month
        #    delta, BW1 AC2).
        self._insert_cost_fact(self.ORG_A, "vendor_saas", self.MONTH_1, vendor_slice="fathom",
                                amount=Decimal("300.00"), pool_degraded=True)
        self._insert_cost_fact(self.ORG_A, "vendor_saas", self.MONTH_1, vendor_slice="notion",
                                amount=Decimal("40.00"))
        self._insert_cost_fact(self.ORG_A, "vendor_saas", self.MONTH_1, vendor_slice="hubspot",
                                state="blocked", reason="HUBSPOT_API_KEY not set")
        self._insert_cost_fact(self.ORG_A, "vendor_saas", self.MONTH_2, vendor_slice="fathom",
                                amount=Decimal("310.00"))
        self._insert_cost_fact(self.ORG_A, "vendor_saas", self.MONTH_2, vendor_slice="notion",
                                amount=Decimal("45.00"))
        self._insert_cost_fact(self.ORG_A, "vendor_saas", self.MONTH_2, vendor_slice="hubspot",
                                amount=Decimal("50.00"))

        # ORG_B: NOT in org_warehouse_map at all -- only reachable via a
        # real cost_fact row (llm-only org, exercising the OR-based
        # existence check's real-world justification). Only openai present
        # -> anthropic is genuinely not_yet_run for this org.
        self._insert_cost_fact(self.ORG_B, "llm", self.DAY_1, vendor_slice="openai", amount=Decimal("9.99"))

    # -- AC1: R18 parity / single source of truth ---------------------

    def test_ac1_route_returns_exactly_what_the_shared_data_function_returns(self):
        from fastapi.testclient import TestClient

        from app.web.costs_api import fetch_allocation_rules_response
        from app.web.main import create_app

        client = TestClient(create_app())
        resp = client.get("/api/allocation-rules", headers={"Accept": "application/json"})
        self.assertEqual(resp.status_code, 200)

        direct = fetch_allocation_rules_response(self.conn)
        self.assertEqual(resp.json(), direct, "the route must not diverge from its own data function")

    def test_ac1_each_of_the_five_endpoints_is_reachable_and_json(self):
        from fastapi.testclient import TestClient

        from app.web.main import create_app

        client = TestClient(create_app())
        for path in [
            "/api/costs?from_period=2031-01-31&to_period=2031-02-01",
            f"/api/costs/{self.ORG_A}",
            "/api/gaps",
            "/api/allocation-rules",
            "/api/job-status",
        ]:
            resp = client.get(path, headers={"Accept": "application/json"})
            self.assertEqual(resp.status_code, 200, path)
            self.assertTrue(resp.headers["content-type"].startswith("application/json"), path)

    # -- BW1 AC1: day-level params are never month-snapped, live ---------

    def test_ac1_bw1_day_level_params_flow_through_the_route_unsnapped(self):
        from fastapi.testclient import TestClient

        from app.web.main import create_app

        client = TestClient(create_app())
        resp = client.get("/api/costs?from_period=2031-01-15&to_period=2031-01-18")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(
            resp.json()["day_periods"],
            ["2031-01-15", "2031-01-16", "2031-01-17", "2031-01-18"],
        )

    # -- AC2: delta contract (day-over-day for the four; BW1) ------------

    def test_ac2_daily_delta_with_blocked_operand_is_non_numeric_not_implicit_zero(self):
        from app.web.costs_api import fetch_costs_response

        data = fetch_costs_response(self.conn, from_param="2031-01-31", to_param="2031-02-01")
        org = next(o for o in data["orgs"] if o["org_id"] == str(self.ORG_A))
        self.assertEqual(len(org["daily_deltas"]), 1)
        delta = org["daily_deltas"][0]["categories"]

        # llm: composite computed both days (openai present both) -> real
        # numeric delta on the partial sums.
        self.assertEqual(delta["llm"]["delta_state"], STATE_COMPUTED)
        self.assertEqual(delta["llm"]["delta_usd"], 4.50)

        # infra_storage: computed DAY_1 ($50) vs blocked DAY_2 -- must NOT
        # render as -$50.00 (which is what "blocked treated as 0" would
        # produce).
        self.assertEqual(delta["infra_storage"]["delta_state"], STATE_BLOCKED)
        self.assertNotIn("delta_usd", delta["infra_storage"])

        # infra_shared: blocked both days.
        self.assertEqual(delta["infra_shared"]["delta_state"], STATE_BLOCKED)
        self.assertNotIn("delta_usd", delta["infra_shared"])

        # data_pipeline: not_yet_run both days.
        self.assertEqual(delta["data_pipeline"]["delta_state"], STATE_NOT_YET_RUN)

        # vendor_saas is NEVER a key in a daily delta's `categories` dict.
        self.assertNotIn("vendor_saas", delta)

    def test_ac2_vendor_saas_gets_its_own_independent_month_over_month_delta(self):
        """BW1 AC2's explicit test: vendor_saas NEVER shares the day-over-
        day delta series, and never gets a fabricated day delta -- it gets
        its OWN month-over-month delta from its own per-month fact array."""
        from app.web.costs_api import fetch_costs_response

        data = fetch_costs_response(self.conn, from_param="2031-01-31", to_param="2031-02-01")
        org = next(o for o in data["orgs"] if o["org_id"] == str(self.ORG_A))
        self.assertEqual(len(org["vendor_saas_deltas"]), 1)
        vd = org["vendor_saas_deltas"][0]
        self.assertEqual(vd["from_period"], "2031-01")
        self.assertEqual(vd["to_period"], "2031-02")
        self.assertEqual(vd["delta"]["delta_state"], STATE_COMPUTED)
        self.assertEqual(vd["delta"]["delta_usd"], 65.00)

    def test_ac2_computed_blocked_not_yet_run_never_share_a_json_state_value_live(self):
        from app.web.costs_api import fetch_costs_response

        data = fetch_costs_response(self.conn, from_param="2031-01-31", to_param="2031-02-01")
        org = next(o for o in data["orgs"] if o["org_id"] == str(self.ORG_A))
        seen_states = set()
        for day_cells in org["daily"].values():
            for cell in day_cells.values():
                seen_states.add(cell["state"])
        for fact in org["vendor_saas"]:
            seen_states.add(fact["cell"]["state"])
        self.assertEqual(seen_states, {STATE_COMPUTED, STATE_BLOCKED, STATE_NOT_YET_RUN})

    # -- AC3: excluded / never-valid org parity --------------------------

    def test_ac3_never_valid_org_returns_404(self):
        from fastapi.testclient import TestClient

        from app.web.main import create_app

        client = TestClient(create_app())
        resp = client.get(f"/api/costs/{self.ORG_NEVER_VALID}")
        self.assertEqual(resp.status_code, 404)

    def test_ac3_two_different_unknown_org_ids_get_the_identical_response_class(self):
        """AC3 / design.md OQ-R5-2: an excluded org and a never-valid org
        must be indistinguishable. This app never talks to Sonic at read
        time (ADR-0027's exclusion happens at WRITE time, C1/C6), so both
        an excluded org and a fictional org id hit the exact same
        org_is_known() == False path -- proven here with two distinct
        unknown ids, asserting byte-identical response shape."""
        from fastapi.testclient import TestClient

        from app.web.main import create_app

        client = TestClient(create_app())
        resp_1 = client.get(f"/api/costs/{self.ORG_NEVER_VALID}")
        resp_2 = client.get(f"/api/costs/{self.ORG_NEVER_VALID_2}")
        self.assertEqual(resp_1.status_code, resp_2.status_code, 404)
        self.assertEqual(resp_1.json().keys(), resp_2.json().keys())
        self.assertEqual(resp_1.json()["error"], resp_2.json()["error"])

    def test_ac3_known_org_returns_real_data_not_404(self):
        from fastapi.testclient import TestClient

        from app.web.main import create_app

        client = TestClient(create_app())
        resp = client.get(f"/api/costs/{self.ORG_A}?from_period=2031-01-31&to_period=2031-01-31")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["org_id"], str(self.ORG_A))

    def test_ac3_org_known_only_via_cost_fact_not_org_warehouse_map_still_resolves(self):
        """The OR-based existence check (org_warehouse_map OR cost_fact):
        ORG_B has real llm data but deliberately NO org_warehouse_map row
        (an F3-population-lag scenario) -- must still resolve, not 404."""
        from fastapi.testclient import TestClient

        from app.web.main import create_app

        client = TestClient(create_app())
        resp = client.get(f"/api/costs/{self.ORG_B}?from_period=2031-01-31&to_period=2031-01-31")
        self.assertEqual(resp.status_code, 200)
        llm_cell = resp.json()["current_day_categories"]["llm"]
        self.assertEqual(llm_cell["state"], "computed")
        self.assertEqual(llm_cell["amount_usd"], 9.99)
        self.assertEqual(llm_cell["not_yet_run_slices"], ["anthropic"])

    # -- AC4: pool_degraded + blocked_slices/degraded_slices -------------

    def test_ac4_pool_degraded_carried_on_single_slice_category(self):
        from app.web.costs_api import fetch_costs_response

        data = fetch_costs_response(self.conn, from_param="2031-01-31", to_param="2031-01-31")
        org = next(o for o in data["orgs"] if o["org_id"] == str(self.ORG_A))
        cell = org["daily"]["2031-01-31"]["infra_storage"]
        self.assertEqual(cell["state"], STATE_COMPUTED)
        self.assertTrue(cell["pool_degraded"])

    def test_ac4_vendor_composite_exposes_separate_blocked_and_degraded_arrays_live(self):
        from app.web.costs_api import fetch_costs_response

        data = fetch_costs_response(self.conn, from_param="2031-01-01", to_param="2031-01-01")
        org = next(o for o in data["orgs"] if o["org_id"] == str(self.ORG_A))
        fact = next(f for f in org["vendor_saas"] if f["period"] == "2031-01")
        composite = fact["cell"]
        self.assertEqual(composite["blocked_slices"], ["hubspot"])
        self.assertEqual(composite["degraded_slices"], ["fathom"])
        self.assertEqual(composite["amount_usd"], 340.0)
        self.assertIsInstance(composite["blocked_slices"], list)
        self.assertIsInstance(composite["degraded_slices"], list)

    # -- AC5: no bill-total / measured-pool-total field ------------------

    FORBIDDEN_FIELD_MARKERS = ("bill_total", "measured_pool_total", "pool_total", "bill_amount")

    def _assert_no_forbidden_keys(self, obj, path=""):
        if isinstance(obj, dict):
            for key, value in obj.items():
                lowered = str(key).lower()
                for marker in self.FORBIDDEN_FIELD_MARKERS:
                    self.assertNotIn(
                        marker, lowered,
                        f"AC5/DG-ZEROBILL-AUDIT: forbidden field-shaped key {key!r} at {path}.{key}",
                    )
                self._assert_no_forbidden_keys(value, f"{path}.{key}")
        elif isinstance(obj, list):
            for i, item in enumerate(obj):
                self._assert_no_forbidden_keys(item, f"{path}[{i}]")

    def test_ac5_no_bill_total_field_anywhere_in_costs_response(self):
        from app.web.costs_api import fetch_costs_response

        data = fetch_costs_response(self.conn, from_param="2031-01-31", to_param="2031-02-01")
        self._assert_no_forbidden_keys(data)

    def test_ac5_no_bill_total_field_anywhere_in_allocation_rules_response(self):
        from app.web.costs_api import fetch_allocation_rules_response

        data = fetch_allocation_rules_response(self.conn)
        self._assert_no_forbidden_keys(data)

    # -- AC7: range contract, live through the route ---------------------

    def test_ac7_inverted_range_is_400_never_200(self):
        from fastapi.testclient import TestClient

        from app.web.main import create_app

        client = TestClient(create_app())
        resp = client.get("/api/costs?from_period=2031-02&to_period=2031-01")
        self.assertEqual(resp.status_code, 400)

    def test_ac7_out_of_history_range_is_400_never_200(self):
        from fastapi.testclient import TestClient

        from app.web.main import create_app

        client = TestClient(create_app())
        resp = client.get("/api/costs?from_period=1990-01&to_period=1990-02")
        self.assertEqual(resp.status_code, 400)

    def test_ac7_valid_empty_range_is_not_yet_run_not_error_not_zero(self):
        """A syntactically valid, in-history day with zero cost_fact rows
        renders not_yet_run for the four AND for vendor_saas's touched
        month -- distinct from both the 400 above and a fabricated $0."""
        from fastapi.testclient import TestClient

        from app.web.main import create_app

        client = TestClient(create_app())
        resp = client.get(
            f"/api/costs/{self.ORG_A}?from_period=2031-04-15&to_period=2031-04-15"
        )
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        for cost_type in ("llm", "infra_storage", "infra_shared", "data_pipeline"):
            self.assertEqual(body["current_day_categories"][cost_type]["state"], STATE_NOT_YET_RUN)
        self.assertEqual(body["current_month_vendor_saas"]["state"], STATE_NOT_YET_RUN)

    # -- AC8: job-status selects the newest job_run -----------------------

    def test_ac8_newest_job_run_wins_over_a_failed_older_backfill_run(self):
        """ADR-0023 §3's stated test: seed an OLDER failed run and a NEWER
        succeeded run; the R12 headline reports the newer one, unaffected
        by the older failure."""
        from fastapi.testclient import TestClient

        from app.web.main import create_app

        older_failed_id = self._insert_job_run(
            started_at=datetime(2099, 1, 1, 10, 0, tzinfo=timezone.utc),
            finished_at=datetime(2099, 1, 1, 10, 5, tzinfo=timezone.utc),
            status="failed",
        )
        newer_succeeded_id = self._insert_job_run(
            started_at=datetime(2099, 1, 1, 12, 0, tzinfo=timezone.utc),
            finished_at=datetime(2099, 1, 1, 12, 5, tzinfo=timezone.utc),
            status="succeeded",
        )
        self.assertNotEqual(older_failed_id, newer_succeeded_id)

        client = TestClient(create_app())
        resp = client.get("/api/job-status")
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertEqual(body["status"], "succeeded")
        self.assertEqual(body["run_id"], newer_succeeded_id)

    def test_ac8_selects_strictly_the_newest_of_three_rows(self):
        from fastapi.testclient import TestClient

        from app.web.main import create_app

        self._insert_job_run(
            started_at=datetime(2099, 2, 1, 8, 0, tzinfo=timezone.utc),
            finished_at=datetime(2099, 2, 1, 8, 5, tzinfo=timezone.utc), status="succeeded",
        )
        self._insert_job_run(
            started_at=datetime(2099, 2, 2, 8, 0, tzinfo=timezone.utc),
            finished_at=None, status="running",
        )
        newest_id = self._insert_job_run(
            started_at=datetime(2099, 2, 3, 8, 0, tzinfo=timezone.utc),
            finished_at=datetime(2099, 2, 3, 8, 5, tzinfo=timezone.utc), status="failed",
        )
        client = TestClient(create_app())
        body = client.get("/api/job-status").json()
        self.assertEqual(body["run_id"], newest_id)
        self.assertEqual(body["status"], "failed")
        self.assertIn("Last run failed", body["message"])

    def test_ac1_succeeded_message_cites_finished_at_not_started_at(self):
        """W10 QA follow-up regression guard: R12/design.md's "last-
        completion time" is the run's FINISH time. `started_at` and
        `finished_at` are seeded 10 minutes apart (deliberately distinct,
        never equal) so a message that wrongly cited `started_at` under the
        "completed at" label -- the actual bug this test was added to catch
        -- would be caught here, not just by construction."""
        from fastapi.testclient import TestClient

        from app.web.costs_api import fetch_job_status_response
        from app.web.main import create_app

        started_at = datetime(2099, 4, 1, 10, 0, tzinfo=timezone.utc)
        finished_at = datetime(2099, 4, 1, 10, 10, tzinfo=timezone.utc)
        self.assertNotEqual(started_at, finished_at)
        run_id = self._insert_job_run(started_at=started_at, finished_at=finished_at, status="succeeded")

        data = fetch_job_status_response(self.conn)
        self.assertEqual(data["run_id"], run_id)
        self.assertIn(finished_at.isoformat(), data["message"])
        self.assertNotIn(started_at.isoformat(), data["message"])
        self.assertEqual(data["message"], f"Last run completed at {finished_at.isoformat()}.")

        client = TestClient(create_app())
        body = client.get("/api/job-status").json()
        self.assertEqual(body["run_id"], run_id)
        self.assertIn(finished_at.isoformat(), body["message"])
        self.assertNotIn(started_at.isoformat(), body["message"])

    def test_ac1_failed_message_cites_finished_at_not_started_at(self):
        """W2 follow-up QA fix regression guard: parallel to
        test_ac1_succeeded_message_cites_finished_at_not_started_at above --
        R12/design.md frames succeeded/failed in explicitly parallel form,
        so "failed at" must also cite the run's FINISH time, not its start.
        `started_at`/`finished_at` are seeded 10 minutes apart (deliberately
        distinct, never equal) so a message that wrongly cited `started_at`
        under the "failed at" label -- the actual bug this test was added to
        catch -- would be caught here, not just by construction."""
        from fastapi.testclient import TestClient

        from app.web.costs_api import fetch_job_status_response
        from app.web.main import create_app

        started_at = datetime(2099, 5, 1, 10, 0, tzinfo=timezone.utc)
        finished_at = datetime(2099, 5, 1, 10, 10, tzinfo=timezone.utc)
        self.assertNotEqual(started_at, finished_at)
        run_id = self._insert_job_run(started_at=started_at, finished_at=finished_at, status="failed")

        data = fetch_job_status_response(self.conn)
        self.assertEqual(data["run_id"], run_id)
        self.assertIn(finished_at.isoformat(), data["message"])
        self.assertNotIn(started_at.isoformat(), data["message"])
        self.assertEqual(
            data["message"],
            f"Last run failed at {finished_at.isoformat()}. See the cost-gaps view for detail.",
        )

        client = TestClient(create_app())
        body = client.get("/api/job-status").json()
        self.assertEqual(body["run_id"], run_id)
        self.assertIn(finished_at.isoformat(), body["message"])
        self.assertNotIn(started_at.isoformat(), body["message"])

    def test_ac1_reaped_failed_message_cites_the_reap_moments_finished_at_not_the_stale_started_at(self):
        """QA's live repro (the operationally largest instance of this bug):
        a `running` row whose `started_at` is hours in the past gets reaped
        by C10's `_reap_stale_running_job_runs` (already built, runs at read
        time inside `fetch_job_status_response`) to `status='failed'` with
        `finished_at=now()` -- the reap moment, NOT the original start. The
        rendered message must cite that reap-moment `finished_at`, never the
        stale `started_at`, or a viewer reads "when did this fail" and gets
        an answer hours wrong.

        Seeds a row with `started_at` well past `get_job_run_max_age_hours`
        (MAX_RUN_AGE) using a REAL (not sentinel-future) `started_at` --
        staleness is inherently relative to real `now()`, so a future
        timestamp cannot be made stale (same constraint documented in
        tests/test_job_status_view.py's own AC4 reaper test). Cleans up only
        the specific row id it inserts."""
        from fastapi.testclient import TestClient
        from datetime import timedelta

        from app.web import costs_api as costs_api_mod
        from app.web.main import create_app

        stale_started_at = datetime.now(timezone.utc) - timedelta(hours=6)
        run_id = self._insert_job_run(started_at=stale_started_at, finished_at=None, status="running")
        try:
            # This test's `started_at` is deliberately in the PAST (staleness
            # is relative to real `now()`, unlike every other job-status test
            # in this file which uses a far-future sentinel to guarantee
            # "newest row" deterministically). That means, uniquely for this
            # test, a genuinely concurrent writer inserting an ordinary
            # real-time row between this insert and the read below could
            # legitimately win the "newest job_run" race -- the same known
            # shared-DB seam tests/test_job_status_view.py's own AC4 reaper
            # test documents and guards against the same way: skip (never
            # falsely fail) rather than assert against a row this test didn't
            # seed.
            with self.conn.cursor() as cur:
                cur.execute("SELECT id FROM job_run ORDER BY started_at DESC LIMIT 1")
                (actual_newest_id,) = cur.fetchone()
            if actual_newest_id != run_id:
                self.skipTest(
                    "a concurrent writer inserted a newer job_run row between fixture "
                    "insert and read (known shared-DB race, not this ticket's "
                    f"regression); expected newest={run_id}, observed={actual_newest_id}"
                )

            reap_window_start = datetime.now(timezone.utc)
            data = costs_api_mod.fetch_job_status_response(self.conn)
            reap_window_end = datetime.now(timezone.utc)

            self.assertEqual(data["run_id"], run_id)
            self.assertEqual(data["status"], "failed", "a stale running row past MAX_RUN_AGE must reap to failed")

            # The message must NOT cite the stale started_at under the
            # "failed at" label -- this is the exact bug being regression-
            # guarded here.
            self.assertNotIn(
                stale_started_at.isoformat(), data["message"],
                "failed message wrongly cites the stale started_at instead of the reap moment's finished_at",
            )
            self.assertIn("Last run failed at", data["message"])
            self.assertIn("See the cost-gaps view for detail.", data["message"])

            # The cited timestamp must be the reap moment (finished_at),
            # bounded by when this test called fetch_job_status_response --
            # not the original stale started_at from 6 hours ago.
            self.assertIsNotNone(data["finished_at"])
            reap_finished_at = datetime.fromisoformat(data["finished_at"])
            self.assertGreaterEqual(reap_finished_at, reap_window_start - timedelta(seconds=2))
            self.assertLessEqual(reap_finished_at, reap_window_end + timedelta(seconds=2))
            self.assertIn(data["finished_at"], data["message"])

            client = TestClient(create_app())
            body = client.get("/api/job-status").json()
            self.assertEqual(body["run_id"], run_id)
            self.assertEqual(body["status"], "failed")
            self.assertNotIn(stale_started_at.isoformat(), body["message"])
            self.assertIn(body["finished_at"], body["message"])
        finally:
            with self.conn.cursor() as cur:
                cur.execute("DELETE FROM job_run WHERE id = %s", (run_id,))
            self.conn.commit()

    # -- AC9: job_run.period trustworthiness caveat (C14 now PASS) --------

    def test_ac9_period_not_claimed_trustworthy_while_c14_is_unbuilt(self):
        from app.web.costs_api import fetch_job_status_response

        self._insert_job_run(
            started_at=datetime(2099, 3, 1, tzinfo=timezone.utc),
            finished_at=datetime(2099, 3, 1, 0, 5, tzinfo=timezone.utc), status="succeeded",
            period=date(2099, 3, 1),
        )
        data = fetch_job_status_response(self.conn, c14_status_pass=False)
        self.assertEqual(data["period"], "2099-03")
        self.assertFalse(data["period_trustworthy"])
        self.assertNotIn("recomputed", data["message"].lower())

    def test_ac9_flag_is_wired_through_not_hardcoded(self):
        from app.web.costs_api import fetch_job_status_response

        self._insert_job_run(
            started_at=datetime(2099, 3, 2, tzinfo=timezone.utc),
            finished_at=datetime(2099, 3, 2, 0, 5, tzinfo=timezone.utc), status="succeeded",
        )
        data = fetch_job_status_response(self.conn, c14_status_pass=True)
        self.assertTrue(data["period_trustworthy"])

    def test_ac9_main_module_wires_true_matching_c14s_recorded_tasks_md_status(self):
        """Confirms app/web/main.py's own JOB_RUN_PERIOD_TRUSTWORTHY constant
        -- not just the data function's default -- is True now, matching
        tasks.md's recorded C14 "Status: PASS (all 6 ACs), 2026-07-19" line
        (independently QA-verified in the same session). This test PINS the
        flag to tasks.md's live C14 status; if C14 is ever downgraded/
        reopened in tasks.md, this constant (and this assertion) must flip
        back to False in lockstep."""
        from app.web.main import JOB_RUN_PERIOD_TRUSTWORTHY

        self.assertTrue(JOB_RUN_PERIOD_TRUSTWORTHY)

    def test_ac9_job_status_route_reports_period_trustworthy_true(self):
        """End-to-end: with C14 now PASS, the live `/api/job-status` route
        (not just the data function in isolation) must surface
        `period_trustworthy: true` -- confirming the flag is actually wired
        from app/web/main.py's constant through to the HTTP response, not
        just correct in the constant alone."""
        from fastapi.testclient import TestClient

        from app.web.main import create_app

        self._insert_job_run(
            started_at=datetime(2099, 3, 3, tzinfo=timezone.utc),
            finished_at=datetime(2099, 3, 3, 0, 5, tzinfo=timezone.utc),
            status="succeeded",
            period=date(2099, 3, 1),
        )
        client = TestClient(create_app())
        body = client.get("/api/job-status").json()
        self.assertTrue(body["period_trustworthy"])

    def test_job_status_no_run_yet_is_honest_not_fabricated(self):
        from app.web.costs_api import fetch_job_status_response

        with self.conn.cursor() as cur:
            cur.execute("SELECT count(*) FROM job_run")
            (n,) = cur.fetchone()
        if n == 0:
            data = fetch_job_status_response(self.conn)
            self.assertEqual(data["status"], "no_run_yet")
            self.assertIsNone(data["run_id"])

    # -- R9 gaps view parity ------------------------------------------

    def test_gaps_lists_every_blocked_cell_grouped_by_reason_none_missing(self):
        from app.web.costs_api import fetch_gaps_response

        data = fetch_gaps_response(self.conn)
        all_entries = [e for group in data["blocked_by_reason"] for e in group["entries"]]
        my_entries = [
            e for e in all_entries
            if e["org_id"] in (str(self.ORG_A),) and e["period"] in ("2031-01", "2031-02")
        ]
        # llm (DAY_2 anthropic) + infra_storage (DAY_2) + infra_shared
        # (DAY_1 AND DAY_2) + vendor_saas (MONTH_1 hubspot) = 5 blocked rows
        # seeded for ORG_A across this fixture's periods.
        self.assertEqual(len(my_entries), 5)
        reasons = {e["cost_type"] for e in my_entries}
        self.assertEqual(reasons, {"llm", "infra_shared", "vendor_saas", "infra_storage"})

    def test_gaps_pool_degraded_surfaced_separately_from_blocked(self):
        from app.web.costs_api import fetch_gaps_response

        data = fetch_gaps_response(self.conn)
        degraded_for_org_a = [
            d for d in data["pool_degraded"] if d["org_id"] == str(self.ORG_A) and d["period"] == "2031-01"
        ]
        self.assertEqual({d["cost_type"] for d in degraded_for_org_a}, {"infra_storage", "vendor_saas"})

    # -- W7 QA follow-up: `/api/gaps` must classify through the SAME
    #    `gaps_render.build_gaps_payload` the `/gaps` view's own JSON path
    #    uses (W2 AC1 R18 parity), not the older, thinner
    #    `fetch_gaps_response` shape directly -- established precedent:
    #    `test_ac1_route_returns_exactly_what_the_shared_data_function_
    #    returns` (allocation-rules) / `test_ac1_route_and_view_both_
    #    return_exactly_what_the_shared_data_function_returns` (unattributed).

    def test_ac1_api_gaps_returns_exactly_what_build_gaps_payload_returns(self):
        from fastapi.testclient import TestClient

        from app.web.costs_api import fetch_gaps_response
        from app.web.gaps_render import build_gaps_payload
        from app.web.main import create_app

        client = TestClient(create_app())
        resp = client.get("/api/gaps", headers={"Accept": "application/json"})
        self.assertEqual(resp.status_code, 200)

        direct = build_gaps_payload(fetch_gaps_response(self.conn))
        self.assertEqual(
            resp.json(), direct, "the route must not diverge from the SAME classification function /gaps uses"
        )
        # AC4 regression guard: W7's richer classification (not W2's raw
        # shape) must actually be present on `/api/gaps`, not just equal by
        # coincidence to some other function's return.
        for key in ("blocked_by_category", "honesty_note", "is_empty", "zero_state_note"):
            self.assertIn(key, resp.json(), f"missing W7 key {key!r} -- /api/gaps is not routed through build_gaps_payload")

    def test_ac1_api_gaps_and_gaps_view_json_render_identical_data(self):
        """R18 parity for gaps specifically: `/api/gaps` and `/gaps`'s own
        JSON response must carry byte-identical DATA for the same
        underlying query. `/gaps` (like `/totals`) wraps its JSON in the
        W4 shell envelope (`service`/`status`/`auth`/`view`/`nav`/
        `job_status`/`data`) -- a pre-existing, separately-flagged
        cross-ticket inconsistency (W8's QA report: W6/W7 wrap, W8/W9
        don't; tasks.md doesn't mandate an envelope shape) that is out of
        scope for this fix -- so the comparison is against `/gaps`'s own
        `data` field, exactly as `tests/test_gaps_view.py`'s live tests
        already do (`resp.json()["data"]`), not the whole envelope."""
        from fastapi.testclient import TestClient

        from app.web.main import create_app

        client = TestClient(create_app())
        api_resp = client.get("/api/gaps", headers={"Accept": "application/json"})
        view_resp = client.get("/gaps", headers={"Accept": "application/json"})
        self.assertEqual(api_resp.status_code, 200)
        self.assertEqual(view_resp.status_code, 200)

        self.assertIn("data", view_resp.json(), "/gaps JSON must still carry the W4 shell envelope's data field")
        self.assertEqual(
            api_resp.json(),
            view_resp.json()["data"],
            "/api/gaps and /gaps's own JSON data must never diverge in shape or content",
        )


# ---------------------------------------------------------------------------
# Live-incident regression: a non-F3 writer's `active=true` org_warehouse_map
# row (e.g. a test fixture writing `verified_by='test-suite'` against a real
# org_id, as tests/test_org_warehouse_map.py and tests/test_storage_shared_
# infra.py did against this exact shared APP_DATABASE_URL) must NOT be
# treated as a genuine F3-verified org by either org-scope reader in
# costs_api.py -- `active` alone is not sufficient, `verified_by` must match
# GENUINE_F3_VERIFIED_BY (the same constant app/cli/verify_org_warehouse_map.
# py's real tool writes). Own fixture class/org_ids (90010/90011), distinct
# from LiveApiTests' 90001/90002 above, to avoid any collision. UNCHANGED by
# BW1 (no cost_fact/period shape dependency).
# ---------------------------------------------------------------------------

@unittest.skipUnless(DB_AVAILABLE, "APP_DATABASE_URL not set/reachable; skipping live-DB org-scope filter tests")
class OrgWarehouseMapPollutionFilterTests(unittest.TestCase):
    ORG_TEST_SOURCED = 90010  # active=true, verified_by is NOT the genuine F3 marker
    ORG_GENUINE = 90011       # active=true, verified_by IS the genuine F3 marker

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
                "DELETE FROM org_warehouse_map WHERE org_id = ANY(%s)",
                ([self.ORG_TEST_SOURCED, self.ORG_GENUINE],),
            )
            cur.execute(
                "DELETE FROM cost_fact WHERE org_id = ANY(%s)",
                ([self.ORG_TEST_SOURCED, self.ORG_GENUINE],),
            )
        self.conn.commit()

    def _insert_mapping(self, org_id, verified_by, active=True):
        with self.conn.cursor() as cur:
            cur.execute(
                "INSERT INTO org_warehouse_map (org_id, warehouse_schema, verified_by, active) "
                "VALUES (%s, %s, %s, %s)",
                (org_id, "some_schema", verified_by, active),
            )
        self.conn.commit()

    def test_active_row_with_test_sourced_verified_by_is_excluded_from_known_org_ids(self):
        self._insert_mapping(self.ORG_TEST_SOURCED, "test-suite")
        org_ids = _org_warehouse_map_org_ids(self.conn)
        self.assertNotIn(
            self.ORG_TEST_SOURCED, org_ids,
            "a test-sourced verified_by row must not be treated as F3-verified even when active=true",
        )

    def test_active_row_with_genuine_f3_verified_by_is_included_in_known_org_ids(self):
        self._insert_mapping(self.ORG_GENUINE, GENUINE_F3_VERIFIED_BY)
        org_ids = _org_warehouse_map_org_ids(self.conn)
        self.assertIn(self.ORG_GENUINE, org_ids)

    def test_org_is_known_false_for_test_sourced_row_with_no_cost_fact(self):
        self._insert_mapping(self.ORG_TEST_SOURCED, "test-suite")
        self.assertFalse(
            org_is_known(self.conn, self.ORG_TEST_SOURCED),
            "a test-sourced org_warehouse_map row alone (no real cost_fact row) must not make "
            "org_is_known True -- this is the exact leak that let two fake orgs render on /totals",
        )

    def test_org_is_known_true_for_genuine_f3_row_with_no_cost_fact(self):
        self._insert_mapping(self.ORG_GENUINE, GENUINE_F3_VERIFIED_BY)
        self.assertTrue(org_is_known(self.conn, self.ORG_GENUINE))

    def test_arbitrary_non_f3_verified_by_string_is_excluded_not_just_the_literal_test_suite_value(self):
        """The filter matches the genuine F3 marker exactly -- any other
        writer (not only the literal 'test-suite' string QA reproduced with)
        is excluded, per the ticket's 'more robustly: anything NOT matching
        the real tool's verified_by' requirement."""
        self._insert_mapping(self.ORG_TEST_SOURCED, "some-other-ad-hoc-script")
        self.assertNotIn(self.ORG_TEST_SOURCED, _org_warehouse_map_org_ids(self.conn))
        self.assertFalse(org_is_known(self.conn, self.ORG_TEST_SOURCED))


# ---------------------------------------------------------------------------
# tasks.md W9 -- `GET /api/unattributed` + the real `/unattributed` view
# (R11/R14; ADR-0007 SS3; DG-R11-PCT resolved; BW1/ADR-0033 §3: day-grain +
# per-(period, vendor)). Own fixture class: `unattributed_llm` now keys
# uniquely on (period, vendor) once a real vendor is populated (migration
# 0012's two partial unique indexes). Sentinel period range chosen distinct
# from every other test file's own fixture periods (LiveApiTests above uses
# 2031-*; test_llm_cost.py/test_orchestrator.py/test_t15_persistence.py use
# 2026-*) so this class cannot collide with concurrent test runs against the
# shared F8 standing DB. Adjacent CALENDAR DAYS (not one-per-month, unlike
# pre-BW1) so a tight `from_period`/`to_period` day-range covers every
# sentinel without enumerating months of unseeded not_yet_run days.
# `started_at` uses a distinct far-future sentinel year (2098, vs LiveApi
# Tests' 2099) for the same "newest job_run" isolation reason documented in
# this module's own docstring.
# ---------------------------------------------------------------------------

@unittest.skipUnless(DB_AVAILABLE, "APP_DATABASE_URL not set/reachable; skipping live-DB W9 tests")
class UnattributedApiTests(unittest.TestCase):
    P_BOTH_VENDORS = date(2032, 1, 1)        # ordinary computed unattributed $, real % -- BOTH vendors present
    P_COMPUTED_REAL_ZERO = date(2032, 1, 2)  # AC2: $0/0% == 100% attribution, total LLM > 0 (openai only)
    P_ZERO_DENOMINATOR = date(2032, 1, 3)    # AC4/DG-R11-PCT: total LLM spend itself is $0 -> pct null (openai only)
    P_BLOCKED = date(2032, 1, 4)             # AC3: Langfuse outage, state='blocked' -- BOTH vendors (R13/SC5)
    P_NOT_YET_RUN = date(2032, 1, 5)         # no row at all for either vendor -- deliberately never seeded
    P_LEGACY = date(2032, 1, 6)              # BW1/ADR-0033 §3: pre-cutover NULL-vendor legacy aggregate row

    ALL_PERIODS = [
        P_BOTH_VENDORS, P_COMPUTED_REAL_ZERO, P_ZERO_DENOMINATOR, P_BLOCKED, P_NOT_YET_RUN, P_LEGACY,
    ]

    BLOCKED_REASON = (
        "LANGFUSE_HOST/LANGFUSE_PUBLIC_KEY/LANGFUSE_SECRET_KEY not fully set -- "
        "cannot compute LLM cost."
    )

    JOB_RUN_SENTINEL_YEAR = 2098

    @classmethod
    def setUpClass(cls):
        from app.db.migrate import run_migrations

        run_migrations(dsn=DSN)

    def setUp(self):
        from app.db.connection import get_connection

        self.conn = get_connection(DSN)
        self._clean()
        self.run_id = self._insert_job_run()
        self._seed()

    def tearDown(self):
        self._clean()
        self.conn.close()

    def _clean(self):
        with self.conn.cursor() as cur:
            cur.execute("DELETE FROM unattributed_llm WHERE period = ANY(%s)", (self.ALL_PERIODS,))
            cur.execute(
                "DELETE FROM job_run WHERE started_at >= %s",
                (datetime(self.JOB_RUN_SENTINEL_YEAR, 1, 1, tzinfo=timezone.utc),),
            )
        self.conn.commit()

    def _insert_job_run(self):
        with self.conn.cursor() as cur:
            cur.execute(
                "INSERT INTO job_run (trigger, triggered_by, period, status, started_at, finished_at) "
                "VALUES (%s, %s, %s, %s, %s, %s) RETURNING id",
                (
                    "scheduled", None, self.P_BOTH_VENDORS, "succeeded",
                    datetime(self.JOB_RUN_SENTINEL_YEAR, 1, 1, tzinfo=timezone.utc),
                    datetime(self.JOB_RUN_SENTINEL_YEAR, 1, 1, 1, tzinfo=timezone.utc),
                ),
            )
            (run_id,) = cur.fetchone()
        self.conn.commit()
        return run_id

    def _insert_unattributed(self, period, *, vendor=None, state="computed", amount=None, pct=None, reason=None):
        with self.conn.cursor() as cur:
            cur.execute(
                "INSERT INTO unattributed_llm (period, vendor, amount_usd, pct_of_llm, state, blocked_reason, run_id) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s)",
                (period, vendor, amount, pct, state, reason, self.run_id),
            )
        self.conn.commit()

    def _seed(self):
        # P_BOTH_VENDORS: BW1 AC4 -- two INDEPENDENT per-vendor figures.
        self._insert_unattributed(
            self.P_BOTH_VENDORS, vendor="openai", amount=Decimal("42.50"), pct=Decimal("0.186992")
        )
        self._insert_unattributed(
            self.P_BOTH_VENDORS, vendor="anthropic", amount=Decimal("10.00"), pct=Decimal("0.050000")
        )
        # P_COMPUTED_REAL_ZERO: openai only -- anthropic genuinely not_yet_run.
        self._insert_unattributed(
            self.P_COMPUTED_REAL_ZERO, vendor="openai", amount=Decimal("0.00"), pct=Decimal("0.000000")
        )
        # P_ZERO_DENOMINATOR: openai only, pct undefined.
        self._insert_unattributed(self.P_ZERO_DENOMINATOR, vendor="openai", amount=Decimal("0.00"), pct=None)
        # P_BLOCKED: R13/SC5 -- Langfuse outage blocks EVERY vendor, never an
        # even-split.
        self._insert_unattributed(
            self.P_BLOCKED, vendor="openai", state="blocked", amount=None, pct=None, reason=self.BLOCKED_REASON
        )
        self._insert_unattributed(
            self.P_BLOCKED, vendor="anthropic", state="blocked", amount=None, pct=None, reason=self.BLOCKED_REASON
        )
        # P_NOT_YET_RUN: deliberately left with zero rows.
        # P_LEGACY: pre-cutover NULL-vendor aggregate row (BW1/ADR-0033 §3).
        self._insert_unattributed(self.P_LEGACY, vendor=None, amount=Decimal("15.00"), pct=Decimal("0.10"))

    def _get(self, path):
        from fastapi.testclient import TestClient

        from app.web.main import create_app

        client = TestClient(create_app())
        return client.get(path, headers={"Accept": "application/json"})

    RANGE_QS = "from_period=2032-01-01&to_period=2032-01-06"

    # -- AC1: raw $/%, no severity field anywhere -------------------------

    def test_ac1_no_severity_or_sla_field_anywhere_in_api_response(self):
        import json

        resp = self._get(f"/api/unattributed?{self.RANGE_QS}")
        self.assertEqual(resp.status_code, 200)
        blob = json.dumps(resp.json()).lower()
        self.assertNotIn("severity", blob)
        self.assertNotIn("sla", blob)

    def test_ac1_route_and_view_both_return_exactly_what_the_shared_data_function_returns(self):
        """R18 parity, W2's established precedent (test_ac1_route_returns_
        exactly_what_the_shared_data_function_returns) extended to W9: BOTH
        `/api/unattributed` and the real `/unattributed` view call the
        SAME `fetch_unattributed_response` and must render byte-identical
        JSON for the same query -- not just "similar", identical."""
        from fastapi.encoders import jsonable_encoder

        from app.web.costs_api import fetch_unattributed_response

        api_resp = self._get(f"/api/unattributed?{self.RANGE_QS}")
        view_resp = self._get(f"/unattributed?{self.RANGE_QS}")
        direct = fetch_unattributed_response(self.conn, from_param="2032-01-01", to_param="2032-01-06")

        self.assertEqual(api_resp.json(), jsonable_encoder(direct))
        self.assertEqual(view_resp.json(), api_resp.json(), "API and view must render identical data")

    def test_ac1_html_view_has_no_severity_sla_or_color_coding_markup(self):
        """AC1's bar is on the RENDERED VALUE (the table of cells), not on
        whether the page is allowed to say in plain English that it
        deliberately carries no severity coding -- the view's own honesty
        disclaimer legitimately contains the word "severity" while
        disclaiming it, so this checks the `<table>` markup specifically,
        not the whole-page text."""
        import re

        from fastapi.testclient import TestClient

        from app.web.main import create_app

        client = TestClient(create_app())
        resp = client.get(f"/unattributed?{self.RANGE_QS}", headers={"Accept": "text/html"})
        self.assertEqual(resp.status_code, 200)
        table_match = re.search(r"<table>.*?</table>", resp.text, re.DOTALL)
        self.assertIsNotNone(table_match, "expected a <table> rendering the per-period cells")
        table_lower = table_match.group(0).lower()
        for marker in (
            "severity", "sla", "class=\"critical", "class=\"warning", "class=\"danger",
            "class=\"high", "class=\"low", "color:red", "color: red", "color:green", "color: green",
        ):
            self.assertNotIn(
                marker, table_lower, f"unexpected severity/color marker in the cell table: {marker!r}"
            )

    # -- BW1 AC4: two independent per-vendor figures -----------------------

    def test_ac4_bw1_two_vendors_are_independent_figures_in_the_json(self):
        resp = self._get(f"/api/unattributed?{self.RANGE_QS}")
        cell = resp.json()["unattributed"]["2032-01-01"]
        self.assertEqual(cell["openai"], {"state": STATE_COMPUTED, "amount_usd": 42.5, "pct_of_llm": 0.186992})
        self.assertEqual(cell["anthropic"], {"state": STATE_COMPUTED, "amount_usd": 10.0, "pct_of_llm": 0.05})
        self.assertNotIn("legacy_aggregate", cell)

    def test_ac4_bw1_langfuse_outage_blocks_every_vendor_never_an_even_split(self):
        resp = self._get(f"/api/unattributed?{self.RANGE_QS}")
        cell = resp.json()["unattributed"]["2032-01-04"]
        self.assertEqual(cell["openai"]["state"], STATE_BLOCKED)
        self.assertEqual(cell["anthropic"]["state"], STATE_BLOCKED)
        self.assertIn("LANGFUSE", cell["openai"]["blocked_reason"])
        self.assertIn("LANGFUSE", cell["anthropic"]["blocked_reason"])

    def test_ac4_bw1_one_vendor_present_the_other_is_genuinely_not_yet_run(self):
        resp = self._get(f"/api/unattributed?{self.RANGE_QS}")
        cell = resp.json()["unattributed"]["2032-01-02"]
        self.assertEqual(cell["openai"]["state"], STATE_COMPUTED)
        self.assertEqual(cell["anthropic"], {"state": STATE_NOT_YET_RUN})

    def test_ac4_bw1_not_yet_run_period_both_vendors_not_yet_run(self):
        resp = self._get(f"/api/unattributed?{self.RANGE_QS}")
        cell = resp.json()["unattributed"]["2032-01-05"]
        self.assertEqual(cell["openai"], {"state": STATE_NOT_YET_RUN})
        self.assertEqual(cell["anthropic"], {"state": STATE_NOT_YET_RUN})

    def test_ac4_bw1_legacy_null_vendor_row_surfaces_as_legacy_aggregate_never_split(self):
        """ADR-0033 §3 / Consequences: a pre-cutover NULL-vendor
        `unattributed_llm` row is surfaced as an explicit `legacy_aggregate`
        -- both real vendor keys stay honestly not_yet_run for that period,
        never silently divided across them."""
        resp = self._get(f"/api/unattributed?{self.RANGE_QS}")
        cell = resp.json()["unattributed"]["2032-01-06"]
        self.assertEqual(cell["openai"], {"state": STATE_NOT_YET_RUN})
        self.assertEqual(cell["anthropic"], {"state": STATE_NOT_YET_RUN})
        self.assertEqual(cell["legacy_aggregate"]["amount_usd"], 15.0)

    # -- AC2: a real $0/0% (100% attribution) is a normal computed zero ---

    def test_ac2_real_zero_period_renders_as_normal_computed_zero(self):
        resp = self._get(f"/api/unattributed?{self.RANGE_QS}")
        cell = resp.json()["unattributed"]["2032-01-02"]["openai"]
        self.assertEqual(cell["state"], STATE_COMPUTED)
        self.assertEqual(cell["amount_usd"], 0.0)
        self.assertEqual(cell["pct_of_llm"], 0.0)
        self.assertIsNotNone(cell["pct_of_llm"], "a real zero ratio must not be rendered as null")

    def test_ac2_html_view_shows_real_zero_as_a_plain_computed_dollar_and_percent(self):
        from fastapi.testclient import TestClient

        from app.web.main import create_app

        client = TestClient(create_app())
        resp = client.get(f"/unattributed?{self.RANGE_QS}", headers={"Accept": "text/html"})
        row = self._row_for_period_and_vendor(resp.text, "2032-01-02", "openai")
        self.assertIn("$0.00", row)
        self.assertIn("0.00%", row)
        self.assertNotIn("n/a", row.lower())

    # -- AC3: a Langfuse-outage blocked row is surfaced, not omitted/faked -

    def test_ac3_blocked_row_surfaced_with_its_real_reason_not_omitted_not_fake_zero(self):
        resp = self._get(f"/api/unattributed?{self.RANGE_QS}")
        cell = resp.json()["unattributed"]["2032-01-04"]["openai"]
        self.assertEqual(cell["state"], STATE_BLOCKED)
        self.assertIn("LANGFUSE", cell["blocked_reason"])
        self.assertNotIn("amount_usd", cell)
        self.assertNotIn("pct_of_llm", cell)

    def test_ac3_html_view_shows_blocked_reason_not_a_dollar_value(self):
        from fastapi.testclient import TestClient

        from app.web.main import create_app

        client = TestClient(create_app())
        resp = client.get(f"/unattributed?{self.RANGE_QS}", headers={"Accept": "text/html"})
        row = self._row_for_period_and_vendor(resp.text, "2032-01-04", "openai")
        self.assertIn("blocked", row.lower())
        self.assertIn("langfuse", row.lower())
        self.assertNotIn("$", row)

    # -- AC4 / DG-R11-PCT: $0-total-LLM period -> null, never "0%" --------

    def test_ac4_zero_denominator_period_renders_null_never_a_fabricated_zero_percent(self):
        resp = self._get(f"/api/unattributed?{self.RANGE_QS}")
        cell = resp.json()["unattributed"]["2032-01-03"]["openai"]
        self.assertEqual(cell["state"], STATE_COMPUTED)
        self.assertEqual(cell["amount_usd"], 0.0)
        self.assertIsNone(cell["pct_of_llm"], "undefined ratio must render as null, never a fabricated 0")

    def test_ac4_html_view_renders_explicit_na_not_zero_percent(self):
        from fastapi.testclient import TestClient

        from app.web.main import create_app

        client = TestClient(create_app())
        resp = client.get(f"/unattributed?{self.RANGE_QS}", headers={"Accept": "text/html"})
        row = self._row_for_period_and_vendor(resp.text, "2032-01-03", "openai")
        self.assertIn("n/a", row.lower())
        self.assertNotIn("0.00%", row, "the undefined ratio must never render as a fabricated 0%")
        self.assertNotIn("0%", row)

    # -- not_yet_run: a genuinely different, third condition --------------

    def test_not_yet_run_period_is_distinct_from_both_blocked_and_computed_zero(self):
        resp = self._get(f"/api/unattributed?{self.RANGE_QS}")
        cell = resp.json()["unattributed"]["2032-01-05"]["openai"]
        self.assertEqual(cell["state"], STATE_NOT_YET_RUN)
        self.assertNotIn("amount_usd", cell)
        self.assertNotIn("blocked_reason", cell)
        self.assertNotIn("pct_of_llm", cell)

    # -- ADR-0020 range contract carried over from /api/costs -------------

    def test_range_validation_reused_from_costs_api_400_on_inverted_range(self):
        resp = self._get("/api/unattributed?from_period=2032-01-06&to_period=2032-01-01")
        self.assertEqual(resp.status_code, 400)

    # -- helper -------------------------------------------------------------

    @staticmethod
    def _row_for_period_and_vendor(html_text, period_label, vendor_label):
        import re

        rows = re.findall(r"<tr>.*?</tr>", html_text, re.DOTALL)
        for row in rows:
            if period_label in row and vendor_label in row:
                return row
        raise AssertionError(
            f"no <tr> found for period {period_label} / vendor {vendor_label} in: {html_text}"
        )


@unittest.skipUnless(DB_AVAILABLE, "APP_DATABASE_URL not set/reachable; skipping live-DB T4 tests")
class T4VendorUsageAndCustomerIoLiveTests(unittest.TestCase):
    """T4 (specs/004-gap-vendor-cost-sources, plan.md C8): live-DB proof
    that `vendor_usage` (Parallel.ai + E2B) and `customer_io` (vendor_saas's
    fourth slice) are genuinely VISIBLE on the dashboard -- not merely
    present in `cost_fact` (SC4) -- and that neither figure ever blends
    across grain into the other's KPI.

    Fixture hygiene: sentinel org_id 90050 and periods in 2033-05/2033-06,
    chosen distinct from every other class in this file (90001/90002/90998/
    90999/90010/90011; 2031/2032 periods) and from test_org_detail_view.py/
    test_totals_view.py's own sentinel ranges.
    """

    ORG = 90050
    DAY_1 = date(2033, 5, 30)
    DAY_2 = date(2033, 5, 31)
    MONTH = date(2033, 5, 1)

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
            cur.execute("DELETE FROM cost_fact WHERE org_id = %s", (self.ORG,))
        self.conn.commit()

    def _insert_cost_fact(
        self, cost_type, period, *, vendor_slice=None, state="computed",
        amount=None, reason=None, pool_degraded=False,
    ):
        with self.conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO cost_fact
                    (org_id, cost_type, vendor_slice, period, state, amount_usd,
                     blocked_reason, pool_degraded)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (self.ORG, cost_type, vendor_slice, period, state, amount, reason, pool_degraded),
            )
        self.conn.commit()

    def _seed(self):
        # -- vendor_usage (ADR-0037): DAY_1 -- parallel_ai computed, e2b
        #    BLOCKED (R10: independent per-slice blocking) -> composite
        #    computed, PARTIAL sum = parallel_ai only (never dropped).
        self._insert_cost_fact(
            "vendor_usage", self.DAY_1, vendor_slice="parallel_ai", amount=Decimal("12.30")
        )
        self._insert_cost_fact(
            "vendor_usage", self.DAY_1, vendor_slice="e2b", state="blocked",
            reason="sandbox_history unparseable for org 90050",
        )
        # DAY_2 -- both slices computed (proves a real day-over-day delta on
        # the composite's sum, independent of `llm`'s own day series).
        self._insert_cost_fact(
            "vendor_usage", self.DAY_2, vendor_slice="parallel_ai", amount=Decimal("15.00")
        )
        self._insert_cost_fact(
            "vendor_usage", self.DAY_2, vendor_slice="e2b", amount=Decimal("3.33")
        )

        # -- vendor_saas customer_io (ADR-0038): all four slices computed
        #    except hubspot, deliberately blocked -- proves the composite's
        #    sum is the PARTIAL sum of the three computed slices (fathom +
        #    notion + customer_io), never a dropped category.
        self._insert_cost_fact("vendor_saas", self.MONTH, vendor_slice="fathom", amount=Decimal("100.00"))
        self._insert_cost_fact("vendor_saas", self.MONTH, vendor_slice="notion", amount=Decimal("50.00"))
        self._insert_cost_fact(
            "vendor_saas", self.MONTH, vendor_slice="hubspot", state="blocked",
            reason="HUBSPOT_API_KEY not set",
        )
        self._insert_cost_fact("vendor_saas", self.MONTH, vendor_slice="customer_io", amount=Decimal("7.00"))

    # -- AC2: vendor_usage 2-slice composite, day totals + day-over-day delta

    def test_vendor_usage_composite_shows_partial_sum_when_one_slice_blocked(self):
        from app.web.costs_api import fetch_org_costs_response

        data = fetch_org_costs_response(
            self.conn, str(self.ORG), from_param="2033-05-30", to_param="2033-05-31"
        )
        day1_cell = data["daily"]["2033-05-30"]["vendor_usage"]
        self.assertEqual(day1_cell["state"], STATE_COMPUTED)
        self.assertEqual(day1_cell["amount_usd"], Decimal("12.30"))  # e2b excluded, not fabricated as 0
        self.assertEqual(day1_cell["blocked_slices"], ["e2b"])
        self.assertEqual(day1_cell["slices"]["parallel_ai"]["state"], STATE_COMPUTED)
        self.assertEqual(day1_cell["slices"]["e2b"]["state"], STATE_BLOCKED)

    def test_vendor_usage_day_over_day_delta_is_real_and_numeric(self):
        from app.web.costs_api import fetch_org_costs_response

        data = fetch_org_costs_response(
            self.conn, str(self.ORG), from_param="2033-05-30", to_param="2033-05-31"
        )
        # DAY_1 composite = 12.30 (partial); DAY_2 composite = 15.00 + 3.33 = 18.33.
        delta = data["daily_deltas"][0]["categories"]["vendor_usage"]
        self.assertEqual(delta["delta_state"], STATE_COMPUTED)
        self.assertEqual(delta["delta_usd"], Decimal("18.33") - Decimal("12.30"))

    def test_vendor_usage_visible_in_multi_org_costs_listing(self):
        from app.web.costs_api import fetch_costs_response

        data = fetch_costs_response(self.conn, from_param="2033-05-30", to_param="2033-05-31")
        org = next(o for o in data["orgs"] if o["org_id"] == str(self.ORG))
        self.assertEqual(org["daily"]["2033-05-31"]["vendor_usage"]["amount_usd"], Decimal("18.33"))

    def test_vendor_usage_range_total_sums_both_slices_independently(self):
        from app.web.costs_api import fetch_costs_response

        data = fetch_costs_response(self.conn, from_param="2033-05-30", to_param="2033-05-31")
        org = next(o for o in data["orgs"] if o["org_id"] == str(self.ORG))
        range_vu = org["range_totals"]["vendor_usage"]["slices"]
        self.assertEqual(range_vu["parallel_ai"]["amount_usd"], Decimal("12.30") + Decimal("15.00"))
        self.assertEqual(range_vu["parallel_ai"]["days_computed"], 2)
        self.assertEqual(range_vu["e2b"]["amount_usd"], Decimal("3.33"))
        self.assertEqual(range_vu["e2b"]["days_blocked"], 1)

    def test_vendor_usage_rendered_html_shows_the_two_slice_composite(self):
        from app.web import org_render, totals_render

        from app.web.costs_api import fetch_org_costs_response, fetch_costs_response

        org_data = fetch_org_costs_response(
            self.conn, str(self.ORG), from_param="2033-05-31", to_param="2033-05-31"
        )
        org_html = org_render.render_org_report_html(str(self.ORG), org_data)
        self.assertIn('data-cost-type="vendor_usage"', org_html)
        self.assertIn("Parallel.ai", org_html)
        self.assertIn("E2B", org_html)
        self.assertIn("$18.33", org_html)

        totals_raw = fetch_costs_response(self.conn, from_param="2033-05-31", to_param="2033-05-31")
        totals_payload = totals_render.build_totals_payload(totals_raw)
        totals_html = totals_render.render_totals_body_html(totals_payload)
        self.assertIn('data-cost-type="vendor_usage"', totals_html)
        self.assertIn("$18.33", totals_html)

    # -- AC1: customer_io as vendor_saas's fourth chip, partial composite sum

    def test_customer_io_appears_as_fourth_vendor_saas_slice_with_partial_sum(self):
        from app.web.costs_api import fetch_org_costs_response

        data = fetch_org_costs_response(
            self.conn, str(self.ORG), from_param="2033-05-15", to_param="2033-05-15"
        )
        fact = next(f for f in data["vendor_saas"] if f["period"] == "2033-05")
        cell = fact["cell"]
        self.assertEqual(cell["state"], STATE_COMPUTED)
        # partial sum: fathom(100) + notion(50) + customer_io(7) -- hubspot
        # blocked and excluded, never fabricated as $0 or dropped silently.
        self.assertEqual(cell["amount_usd"], Decimal("157.00"))
        self.assertEqual(cell["blocked_slices"], ["hubspot"])
        self.assertEqual(cell["slices"]["customer_io"]["state"], STATE_COMPUTED)
        self.assertEqual(cell["slices"]["customer_io"]["amount_usd"], Decimal("7.00"))

    def test_customer_io_visible_in_rendered_org_detail_html(self):
        from app.web import org_render
        from app.web.costs_api import fetch_org_costs_response

        data = fetch_org_costs_response(
            self.conn, str(self.ORG), from_param="2033-05-15", to_param="2033-05-15"
        )
        html = org_render.render_org_report_html(str(self.ORG), data)
        self.assertIn("customer_io: $7.00", html)

    # -- AC3: NO cross-grain blend anywhere in compute_kpis --------------

    def test_no_cross_grain_blend_between_vendor_usage_day_and_vendor_saas_month(self):
        from app.web import org_render
        from app.web.costs_api import fetch_org_costs_response

        data = fetch_org_costs_response(
            self.conn, str(self.ORG), from_param="2033-05-31", to_param="2033-05-31"
        )
        kpis = org_render.compute_kpis(data)
        # vendor_usage (day-grain) is summed into daily_total; vendor_saas
        # (month-grain, 157.00) must NEVER be added to it.
        self.assertEqual(kpis["daily_total"]["total_usd"], Decimal("18.33"))
        self.assertEqual(kpis["vendor_saas"]["amount_usd"], Decimal("157.00"))

        blended = Decimal("18.33") + Decimal("157.00")

        def _walk(node):
            if isinstance(node, Decimal):
                self.assertNotEqual(node, blended, f"a vendor_usage+vendor_saas blend leaked: {node}")
            elif isinstance(node, dict):
                for v in node.values():
                    _walk(v)
            elif isinstance(node, (list, tuple)):
                for v in node:
                    _walk(v)

        _walk(kpis)


if __name__ == "__main__":
    unittest.main()
