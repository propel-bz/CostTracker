"""BC3 (spec 003, specs/003-daily-granularity-and-llm-vendor-split/) acceptance
tests: `poc_azure_cost_usage.py`'s day_bounds`/`period_bounds` -- the narrow,
additive, period-MATH-ONLY extension `build_live_report` now uses (DG-AZ-DAYGRAIN
Option 5a; plan.md C5).

Traces: R1, R2, R4 (spec 003 acceptance criterion 1); plan.md C5, F-2; ADR-0031
SS1/SS2/SS7. Everything here is pure/mocked -- zero real network calls, zero
real Azure credentials -- mirroring
tests/test_poc_azure_cost_usage_build_live_report_concurrency.py's own
established convention for testing this script's internals directly (that
file's docstring explains why `build_live_report`'s own internals are fair
game for direct testing, unlike the fetch_*/calc_*/pricing logic which stays
untouched and is exercised only via a live run).

What this file proves:
  1. `month_bounds`/`PERIOD_RE` are byte-for-byte unchanged (every existing
     month-grain caller is unaffected) -- regression guard.
  2. `day_bounds` computes a genuine, exact 24h [day, day+1) UTC window for a
     valid `YYYY-MM-DD` string, and rejects anything else.
  3. `period_bounds` dispatches month vs. day correctly and delegates to the
     existing (unmodified) `month_bounds` for the month shape.
  4. `build_live_report`, given a day-shaped period, actually narrows the
     window every `calc_*` call receives to that single day -- not silently
     falling back to a whole month -- proving Option 5a's window-narrowing is
     real, not just a period-string label change.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

import poc_azure_cost_usage as poc


# ---------------------------------------------------------------------------
# 1. month_bounds / PERIOD_RE regression guard -- must be untouched.
# ---------------------------------------------------------------------------


class TestMonthBoundsUnchanged:
    def test_month_bounds_still_rejects_non_month_strings(self):
        with pytest.raises(ValueError):
            poc.month_bounds("2026-07-15")  # a day string must NOT satisfy month_bounds
        with pytest.raises(ValueError):
            poc.month_bounds("not-a-period")

    def test_month_bounds_regular_month(self):
        start, end = poc.month_bounds("2026-07")
        assert start == datetime(2026, 7, 1, tzinfo=timezone.utc)
        assert end == datetime(2026, 8, 1, tzinfo=timezone.utc)

    def test_month_bounds_december_rolls_into_next_year(self):
        start, end = poc.month_bounds("2026-12")
        assert start == datetime(2026, 12, 1, tzinfo=timezone.utc)
        assert end == datetime(2027, 1, 1, tzinfo=timezone.utc)


# ---------------------------------------------------------------------------
# 2. day_bounds -- the new function.
# ---------------------------------------------------------------------------


class TestDayBounds:
    def test_day_bounds_is_exactly_24_hours(self):
        start, end = poc.day_bounds("2026-07-15")
        assert start == datetime(2026, 7, 15, tzinfo=timezone.utc)
        assert end == datetime(2026, 7, 16, tzinfo=timezone.utc)
        assert end - start == timedelta(days=1)

    def test_day_bounds_month_end_rolls_into_next_month(self):
        start, end = poc.day_bounds("2026-07-31")
        assert start == datetime(2026, 7, 31, tzinfo=timezone.utc)
        assert end == datetime(2026, 8, 1, tzinfo=timezone.utc)

    def test_day_bounds_year_end_rolls_into_next_year(self):
        start, end = poc.day_bounds("2026-12-31")
        assert end == datetime(2027, 1, 1, tzinfo=timezone.utc)

    def test_day_bounds_rejects_a_month_shaped_string(self):
        with pytest.raises(ValueError):
            poc.day_bounds("2026-07")

    def test_day_bounds_rejects_an_invalid_day(self):
        with pytest.raises(ValueError):
            poc.day_bounds("2026-02-30")  # Feb 30 does not exist

    def test_day_bounds_rejects_garbage(self):
        with pytest.raises(ValueError):
            poc.day_bounds("garbage")


# ---------------------------------------------------------------------------
# 3. period_bounds -- the generalized dispatcher build_live_report now calls.
# ---------------------------------------------------------------------------


class TestPeriodBounds:
    def test_period_bounds_dispatches_month_shape_to_month_bounds(self):
        assert poc.period_bounds("2026-07") == poc.month_bounds("2026-07")

    def test_period_bounds_dispatches_day_shape_to_day_bounds(self):
        assert poc.period_bounds("2026-07-15") == poc.day_bounds("2026-07-15")

    def test_period_bounds_rejects_neither_shape(self):
        with pytest.raises(ValueError):
            poc.period_bounds("2026")
        with pytest.raises(ValueError):
            poc.period_bounds("garbage")


# ---------------------------------------------------------------------------
# 4. build_live_report actually narrows the window for a day-shaped period --
#    the real proof that Option 5a's per-day scan is genuine, not cosmetic.
# ---------------------------------------------------------------------------


def _no_databricks_network_call(monkeypatch):
    monkeypatch.delenv("DATABRICKS_HOST", raising=False)
    monkeypatch.delenv("DATABRICKS_TOKEN", raising=False)


class TestBuildLiveReportDayWindow:
    def test_build_live_report_with_a_day_period_scopes_calc_calls_to_that_single_day(self, monkeypatch):
        """The core BC3/Option-5a proof: a YYYY-MM-DD period must make it all
        the way through to the period_start/period_end a calc_* function
        receives, narrowed to [day, day+1) -- not the whole month the same
        resource would get under a YYYY-MM period."""
        _no_databricks_network_call(monkeypatch)

        captured_windows = []

        monkeypatch.setattr(
            poc, "list_resources_by_type",
            lambda arm, sub, rtype, rgs: [{"id": "vm-1", "name": "vm-1", "kind": ""}] if rtype == poc.RT_VM else [],
        )

        def fake_fetch_standalone_vm(arm, subscription_id, resource_id, period_start, period_end):
            return resource_id

        def fake_calc_vm_line(raw, retail, period_start, period_end):
            captured_windows.append((period_start, period_end))
            return poc.UsageCostLine(
                resource_name=raw, resource_group="rg", resource_type=poc.RT_VM,
                category="Virtual Machine", method="computed", amount_usd=1.0,
            )

        monkeypatch.setattr(poc, "fetch_standalone_vm", fake_fetch_standalone_vm)
        monkeypatch.setattr(poc, "calc_vm_line", fake_calc_vm_line)

        report = poc.build_live_report("sub-1", "2026-07-15", None)

        assert report.period == "2026-07-15"
        assert len(captured_windows) == 1
        start, end = captured_windows[0]
        assert start == datetime(2026, 7, 15, tzinfo=timezone.utc)
        assert end == datetime(2026, 7, 16, tzinfo=timezone.utc)
        assert end - start == timedelta(days=1), (
            "a day-period build_live_report call must narrow the window to exactly one day, "
            "not silently fall back to a whole month"
        )

    def test_build_live_report_with_a_month_period_is_unaffected_by_the_day_extension(self, monkeypatch):
        """Regression guard: the pre-existing month path must be byte-for-byte
        unaffected by adding day support -- same window a month period always
        produced."""
        _no_databricks_network_call(monkeypatch)

        captured_windows = []
        monkeypatch.setattr(
            poc, "list_resources_by_type",
            lambda arm, sub, rtype, rgs: [{"id": "vm-1", "name": "vm-1", "kind": ""}] if rtype == poc.RT_VM else [],
        )

        def fake_fetch_standalone_vm(arm, subscription_id, resource_id, period_start, period_end):
            return resource_id

        def fake_calc_vm_line(raw, retail, period_start, period_end):
            captured_windows.append((period_start, period_end))
            return poc.UsageCostLine(
                resource_name=raw, resource_group="rg", resource_type=poc.RT_VM,
                category="Virtual Machine", method="computed", amount_usd=1.0,
            )

        monkeypatch.setattr(poc, "fetch_standalone_vm", fake_fetch_standalone_vm)
        monkeypatch.setattr(poc, "calc_vm_line", fake_calc_vm_line)

        report = poc.build_live_report("sub-1", "2026-07", None)

        assert report.period == "2026-07"
        start, end = captured_windows[0]
        assert start == datetime(2026, 7, 1, tzinfo=timezone.utc)
        assert end == datetime(2026, 8, 1, tzinfo=timezone.utc)

    def test_build_live_report_rejects_a_malformed_period_neither_month_nor_day(self, monkeypatch):
        _no_databricks_network_call(monkeypatch)
        monkeypatch.setattr(poc, "list_resources_by_type", lambda *a, **kw: [])
        with pytest.raises(ValueError):
            poc.build_live_report("sub-1", "not-a-period", None)
