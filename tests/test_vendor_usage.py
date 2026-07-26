"""T2 (specs/004-gap-vendor-cost-sources) acceptance-criteria tests:
Parallel.ai + E2B direct usage x published rate compute.

Traces: spec 004 R1-R5, R9, R10, R11, R12; plan.md C5; ADR-0037.

Mirrors tests/test_vendor_saas.py's structure: hand-rolled fakes (no DB, no
mocking framework), no network. All pure unit tests against
`app.compute.vendor_usage`.
"""
from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal

import pytest

from app.compute.vendor_usage import (
    E2B_RATE_USD_PER_HOUR,
    PARALLEL_AI_RATE_USD,
    RATE_LAST_VERIFIED_DATE,
    RATE_STALENESS_LIMIT_DAYS,
    VENDOR_USAGE_SLICES,
    CostFactRow,
    compute_e2b_slice,
    compute_parallel_ai_slice,
    compute_vendor_usage_slices,
    resolve_e2b_uptime_hours,
    resolve_parallel_ai_task_counts,
)

PERIOD = date(2026, 7, 15)  # an arbitrary DAY, not a month-start -- vendor_usage is day-grain (R9)
ORGS = ["1", "2"]


# --------------------------------------------------------------------------
# Fakes
# --------------------------------------------------------------------------

class _FakeSonicDB:
    def __init__(
        self, *, parallel_ai_counts=None, parallel_ai_error=None,
        e2b_histories=None, e2b_error=None,
    ):
        self._parallel_ai_counts = parallel_ai_counts or {}
        self._parallel_ai_error = parallel_ai_error
        self._e2b_histories = e2b_histories or {}
        self._e2b_error = e2b_error
        self.parallel_ai_calls = []
        self.e2b_calls = []

    def get_parallel_ai_task_counts(self, day_start, day_end):
        self.parallel_ai_calls.append((day_start, day_end))
        if self._parallel_ai_error:
            raise RuntimeError(self._parallel_ai_error)
        return dict(self._parallel_ai_counts)

    def get_e2b_sandbox_histories(self, in_scope_org_ids):
        self.e2b_calls.append(list(in_scope_org_ids))
        if self._e2b_error:
            raise RuntimeError(self._e2b_error)
        return {oid: v for oid, v in self._e2b_histories.items() if oid in in_scope_org_ids}


def _real_entry(started_iso: str, killed_iso: str) -> dict:
    return {"sandbox_id": "iabc123", "started_at": started_iso, "killed_at": killed_iso, "kill_reason": "session_inactive"}


def _sweep_marker_entry(killed_iso: str) -> dict:
    return {"sandbox_id": None, "killed_at": killed_iso, "kill_reason": "session_inactive"}


# --------------------------------------------------------------------------
# AC1: rate constants + VENDOR_USAGE_SLICES
# --------------------------------------------------------------------------

def test_ac1_rate_constants_and_slices():
    assert PARALLEL_AI_RATE_USD == Decimal("0.30")
    assert E2B_RATE_USD_PER_HOUR == Decimal("0.1332")
    assert VENDOR_USAGE_SLICES == ("parallel_ai", "e2b")


def test_rates_have_not_gone_stale():
    """(#8, 2026-07-26 audit) Neither PARALLEL_AI_RATE_USD nor
    E2B_RATE_USD_PER_HOUR has a live-pollable pricing API behind it (unlike
    Azure's prices.azure.com adapter) -- see the module's own STALENESS GUARD
    comment. This is the backstop: once RATE_STALENESS_LIMIT_DAYS elapses
    since RATE_LAST_VERIFIED_DATE, this test fails on purpose, forcing a
    human to re-check docs.parallel.ai/getting-started/pricing and this org's
    e2b/build.prod.ts template spec, then bump RATE_LAST_VERIFIED_DATE --
    rather than a stale rate silently skewing cost_fact rows indefinitely."""
    age_days = (date.today() - RATE_LAST_VERIFIED_DATE).days
    assert age_days <= RATE_STALENESS_LIMIT_DAYS, (
        f"PARALLEL_AI_RATE_USD/E2B_RATE_USD_PER_HOUR (app/compute/vendor_usage.py) were last "
        f"manually verified {age_days}d ago, past the {RATE_STALENESS_LIMIT_DAYS}d limit -- "
        "re-check docs.parallel.ai/getting-started/pricing and e2b/build.prod.ts for rate "
        "drift, then bump RATE_LAST_VERIFIED_DATE."
    )


def test_check_constraint_invariant_rejects_malformed_rows():
    with pytest.raises(ValueError):
        CostFactRow(
            org_id="1", period=PERIOD, vendor_slice="parallel_ai", state="blocked",
            amount_usd=Decimal("10.00"), method=None, proxy_metric=None, proxy_share=None,
            blocked_reason="x", run_id=None, computed_at="now",
        )
    with pytest.raises(ValueError):
        CostFactRow(
            org_id="1", period=PERIOD, vendor_slice="e2b", state="computed",
            amount_usd=None, method=None, proxy_metric=None, proxy_share=None,
            blocked_reason=None, run_id=None, computed_at="now",
        )
    with pytest.raises(ValueError):
        CostFactRow(
            org_id="1", period=PERIOD, vendor_slice="fathom", state="computed",
            amount_usd=Decimal("1.00"), method=None, proxy_metric=None, proxy_share=None,
            blocked_reason=None, run_id=None, computed_at="now",
        )


# --------------------------------------------------------------------------
# AC2: resolve_parallel_ai_task_counts / compute_parallel_ai_slice
# --------------------------------------------------------------------------

class TestParallelAI:
    def test_resolve_calls_sonic_db_with_day_bounds_and_returns_real_zero_for_missing_org(self):
        sonic_db = _FakeSonicDB(parallel_ai_counts={"1": 7})
        counts, reason = resolve_parallel_ai_task_counts(sonic_db, ORGS, PERIOD)
        assert reason is None
        assert counts == {"1": 7, "2": 0}  # org 2 has no rows: a real, measured 0 (R2)
        assert sonic_db.parallel_ai_calls == [(PERIOD, date(2026, 7, 16))]

    def test_resolve_read_error_blocks_with_reason(self):
        sonic_db = _FakeSonicDB(parallel_ai_error="connection reset")
        counts, reason = resolve_parallel_ai_task_counts(sonic_db, ORGS, PERIOD)
        assert counts == {}
        assert reason is not None and "connection reset" in reason

    def test_compute_hand_computed_rate_arithmetic(self):
        rows = compute_parallel_ai_slice(PERIOD, ORGS, {"1": 7, "2": 0})
        by_org = {r.org_id: r for r in rows}
        assert by_org["1"].state == "computed"
        assert by_org["1"].amount_usd == Decimal("2.10")  # 7 x 0.30
        assert by_org["1"].method == "usage_x_published_rate"
        assert by_org["1"].proxy_metric == "task_count"
        assert by_org["1"].proxy_share is None
        # AC2/R1/R10: zero usage is computed $0.00, never blocked.
        assert by_org["2"].state == "computed"
        assert by_org["2"].amount_usd == Decimal("0.00")

    def test_compute_odd_count_rounds_to_cents_half_up(self):
        # 3 x 0.30 = 0.90 exactly -- pick a count that needs rounding instead:
        # there is no fractional cent from an integer count x 0.30 that isn't
        # already exact to 2dp, so assert the quantize contract directly.
        rows = compute_parallel_ai_slice(PERIOD, ["1"], {"1": 5})
        assert rows[0].amount_usd == Decimal("1.50")

    def test_compute_blocked_when_source_unavailable_every_org(self):
        rows = compute_parallel_ai_slice(
            PERIOD, ORGS, {}, source_unavailable_reason="Sonic outage",
        )
        assert len(rows) == 2
        assert all(r.state == "blocked" and r.blocked_reason == "Sonic outage" for r in rows)
        assert all(r.amount_usd is None for r in rows)

    def test_r11_excluded_orgs_never_appear(self):
        rows = compute_parallel_ai_slice(PERIOD, ["1", "65", "780"], {"1": 1, "65": 999, "780": 999})
        assert {r.org_id for r in rows} == {"1"}


# --------------------------------------------------------------------------
# AC3: resolve_e2b_uptime_hours / compute_e2b_slice -- DG-E2B-SHAPE parser
# --------------------------------------------------------------------------

class TestE2B:
    def test_confirmed_shape_entry_within_day_full_uptime(self):
        # started 01:00, killed 03:00 same day -> 2 hours.
        # `get_e2b_sandbox_histories` real shape: {org_id: [session, ...]}
        # where each session is itself a list of entries (one session here).
        histories = {"1": [[_real_entry("2026-07-15T01:00:00.000Z", "2026-07-15T03:00:00.000Z")]]}
        sonic_db = _FakeSonicDB(e2b_histories=histories)
        hours, reason = resolve_e2b_uptime_hours(sonic_db, ["1"], PERIOD)
        assert reason is None
        assert hours["1"] == Decimal("2")

    def test_session_spanning_day_boundary_contributes_only_within_day_portion(self):
        # Started the day before at 22:00, killed the target day at 02:00 --
        # only the 2 hours inside [day_start, day_end) count (R4 clip).
        histories = {"1": [[_real_entry("2026-07-14T22:00:00.000Z", "2026-07-15T02:00:00.000Z")]]}
        sonic_db = _FakeSonicDB(e2b_histories=histories)
        hours, reason = resolve_e2b_uptime_hours(sonic_db, ["1"], PERIOD)
        assert reason is None
        assert hours["1"] == Decimal("2")

    def test_session_spanning_past_day_end_clips_at_day_end(self):
        # Started 23:00 the target day, killed 04:00 the NEXT day -- only 1
        # hour (23:00-24:00) counts for the target day.
        histories = {"1": [[_real_entry("2026-07-15T23:00:00.000Z", "2026-07-16T04:00:00.000Z")]]}
        sonic_db = _FakeSonicDB(e2b_histories=histories)
        hours, reason = resolve_e2b_uptime_hours(sonic_db, ["1"], PERIOD)
        assert reason is None
        assert hours["1"] == Decimal("1")

    def test_dg_e2b_shape_sweep_marker_contributes_zero_uptime_not_blocked(self):
        histories = {"1": [[_sweep_marker_entry("2026-07-15T10:00:00.000Z")]]}
        sonic_db = _FakeSonicDB(e2b_histories=histories)
        hours, reason = resolve_e2b_uptime_hours(sonic_db, ["1"], PERIOD)
        assert reason is None
        assert hours["1"] == Decimal("0")

    def test_mixed_real_and_sweep_marker_entries_sum_correctly(self):
        # Two SEPARATE sessions (real shape: {org_id: [session, ...]}) to
        # also genuinely exercise summing uptime across multiple sessions,
        # not just multiple entries within one session.
        histories = {"1": [
            [
                _sweep_marker_entry("2026-07-15T05:00:00.000Z"),
                _real_entry("2026-07-15T06:00:00.000Z", "2026-07-15T07:30:00.000Z"),
            ],
            [
                _sweep_marker_entry("2026-07-15T09:00:00.000Z"),
            ],
        ]}
        sonic_db = _FakeSonicDB(e2b_histories=histories)
        hours, reason = resolve_e2b_uptime_hours(sonic_db, ["1"], PERIOD)
        assert reason is None
        assert hours["1"] == Decimal("1.5")

    def test_read_error_blocks(self):
        sonic_db = _FakeSonicDB(e2b_error="timeout")
        hours, reason = resolve_e2b_uptime_hours(sonic_db, ["1"], PERIOD)
        assert hours == {}
        assert reason is not None and "timeout" in reason

    def test_unclassified_null_sandbox_kill_reason_blocks_never_a_silent_zero(self):
        # sandbox_id=None with a kill_reason OTHER than 'session_inactive'
        # (never observed live) does not match either DG-E2B-SHAPE-confirmed
        # variant -- must block per R5, not silently treat as 0.
        histories = {"1": [[{"sandbox_id": None, "killed_at": "2026-07-15T10:00:00.000Z", "kill_reason": "operator_manual_kill"}]]}
        sonic_db = _FakeSonicDB(e2b_histories=histories)
        hours, reason = resolve_e2b_uptime_hours(sonic_db, ["1"], PERIOD)
        assert hours == {}
        assert reason is not None and "unparseable" in reason

    def test_sandbox_id_present_without_started_at_blocks(self):
        histories = {"1": [[{"sandbox_id": "iabc", "killed_at": "2026-07-15T10:00:00.000Z", "kill_reason": "session_inactive"}]]}
        sonic_db = _FakeSonicDB(e2b_histories=histories)
        hours, reason = resolve_e2b_uptime_hours(sonic_db, ["1"], PERIOD)
        assert hours == {}
        assert reason is not None

    def test_still_open_entry_on_historical_day_contributes_zero_not_blocked(self):
        # DG-E2B-SHAPE-STILL-OPEN fix (2026-07-24): sandbox_id + started_at
        # present, no killed_at at all -- a real, currently-running sandbox.
        # plan.md C5: clip `end` to `min(day_end, now)`. `PERIOD` (2026-07-15)
        # is a HISTORICAL day relative to `now`, and the sandbox started
        # AFTER that day's day_end, so the clipped overlap is naturally 0 --
        # this must be `computed`, never `blocked`.
        histories = {"1": [[{"sandbox_id": "iabc", "started_at": "2026-07-24T06:54:10.851Z", "kill_reason": "session_inactive"}]]}
        sonic_db = _FakeSonicDB(e2b_histories=histories)
        hours, reason = resolve_e2b_uptime_hours(sonic_db, ["1"], PERIOD)
        assert reason is None
        assert hours["1"] == Decimal("0")

    def test_still_open_entry_on_current_day_contributes_partial_uptime_to_now(self):
        # Same still-open shape, but the target day IS "today" (relative to
        # the injected `now_fn`) and the sandbox started 1 hour before `now`
        # -- must contribute a real, nonzero, `computed` (not blocked) figure
        # clipped to `now`, not to the (still-in-the-future) day_end.
        today = date(2026, 7, 24)
        now = datetime(2026, 7, 24, 6, 0, 0, tzinfo=timezone.utc)
        histories = {"1": [[{"sandbox_id": "iabc", "started_at": "2026-07-24T05:00:00.000Z", "kill_reason": "session_inactive"}]]}
        sonic_db = _FakeSonicDB(e2b_histories=histories)
        hours, reason = resolve_e2b_uptime_hours(sonic_db, ["1"], today, now_fn=lambda: now)
        assert reason is None
        assert hours["1"] == Decimal("1")

    def test_missing_killed_at_without_started_at_still_blocks(self):
        # Missing/null killed_at is only a confirmed "still alive" shape when
        # paired with sandbox_id + started_at (variant 3). Missing killed_at
        # with no started_at is not a confirmed shape of ANY kind -- must
        # still block per R5, never guessed.
        histories = {"1": [[{"sandbox_id": "iabc", "kill_reason": "session_inactive"}]]}
        sonic_db = _FakeSonicDB(e2b_histories=histories)
        hours, reason = resolve_e2b_uptime_hours(sonic_db, ["1"], PERIOD)
        assert hours == {}
        assert reason is not None

    def test_malformed_entry_blocks_whole_slice_not_just_one_org(self):
        histories = {
            "1": [[_real_entry("2026-07-15T01:00:00.000Z", "2026-07-15T02:00:00.000Z")]],
            "2": [[{"sandbox_id": None, "killed_at": "2026-07-15T10:00:00.000Z", "kill_reason": "bogus"}]],
        }
        sonic_db = _FakeSonicDB(e2b_histories=histories)
        hours, reason = resolve_e2b_uptime_hours(sonic_db, ["1", "2"], PERIOD)
        assert hours == {}
        assert reason is not None

    def test_compute_hand_computed_rate_arithmetic(self):
        rows = compute_e2b_slice(PERIOD, ["1"], {"1": Decimal("10")})
        assert rows[0].state == "computed"
        assert rows[0].amount_usd == Decimal("1.33")  # 10 x 0.1332 = 1.332 -> round-half-up to 1.33
        assert rows[0].method == "usage_x_published_rate"
        assert rows[0].proxy_metric == "uptime_hours"
        assert rows[0].proxy_share is None

    def test_compute_zero_uptime_is_computed_zero_not_blocked(self):
        rows = compute_e2b_slice(PERIOD, ["1"], {"1": Decimal("0")})
        assert rows[0].state == "computed"
        assert rows[0].amount_usd == Decimal("0.00")

    def test_compute_blocked_when_source_unavailable(self):
        rows = compute_e2b_slice(PERIOD, ORGS, {}, source_unavailable_reason="shape ambiguous")
        assert len(rows) == 2
        assert all(r.state == "blocked" and r.blocked_reason == "shape ambiguous" for r in rows)


# --------------------------------------------------------------------------
# AC4: parallel_ai and e2b block INDEPENDENTLY (R10)
# --------------------------------------------------------------------------

class TestPerSliceIndependence:
    def test_parallel_ai_fails_e2b_succeeds(self, monkeypatch):
        sonic_db = _FakeSonicDB(
            parallel_ai_error="parallel.ai outage",
            e2b_histories={"1": [[_real_entry("2026-07-15T01:00:00.000Z", "2026-07-15T03:00:00.000Z")]]},
        )
        monkeypatch.setattr(
            "app.compute.org_scope.resolve_in_scope_org_ids", lambda db: ["1"],
        )
        rows = compute_vendor_usage_slices(sonic_db, PERIOD, ["1"], run_id=1)
        by_slice = {r.vendor_slice: r for r in rows}
        assert by_slice["parallel_ai"].state == "blocked"
        assert "parallel.ai outage" in by_slice["parallel_ai"].blocked_reason
        assert by_slice["e2b"].state == "computed"
        assert by_slice["e2b"].amount_usd == Decimal("0.27")  # 2h x 0.1332 = 0.2664 -> 0.27

    def test_e2b_fails_parallel_ai_succeeds(self, monkeypatch):
        sonic_db = _FakeSonicDB(
            parallel_ai_counts={"1": 4},
            e2b_error="e2b read timeout",
        )
        monkeypatch.setattr(
            "app.compute.org_scope.resolve_in_scope_org_ids", lambda db: ["1"],
        )
        rows = compute_vendor_usage_slices(sonic_db, PERIOD, ["1"], run_id=1)
        by_slice = {r.vendor_slice: r for r in rows}
        assert by_slice["parallel_ai"].state == "computed"
        assert by_slice["parallel_ai"].amount_usd == Decimal("1.20")  # 4 x 0.30
        assert by_slice["e2b"].state == "blocked"
        assert "e2b read timeout" in by_slice["e2b"].blocked_reason


# --------------------------------------------------------------------------
# AC5: compute_vendor_usage_slices -- top-level entry point
# --------------------------------------------------------------------------

class TestComputeVendorUsageSlices:
    def test_returns_both_slices_full_grid(self, monkeypatch):
        sonic_db = _FakeSonicDB(
            parallel_ai_counts={"1": 2, "2": 0},
            e2b_histories={"1": [[_real_entry("2026-07-15T01:00:00.000Z", "2026-07-15T02:00:00.000Z")]]},
        )
        monkeypatch.setattr(
            "app.compute.org_scope.resolve_in_scope_org_ids", lambda db: ["1", "2"],
        )
        rows = compute_vendor_usage_slices(sonic_db, PERIOD, ["1", "2"], run_id=7)
        seen = {(r.org_id, r.vendor_slice) for r in rows}
        assert seen == {("1", "parallel_ai"), ("1", "e2b"), ("2", "parallel_ai"), ("2", "e2b")}
        assert all(r.state in ("computed", "blocked") for r in rows)
        assert all(r.run_id == 7 for r in rows)
        assert all(r.period == PERIOD for r in rows)

    def test_r11_excluded_orgs_never_appear_even_if_caller_supplies_them(self, monkeypatch):
        sonic_db = _FakeSonicDB(parallel_ai_counts={}, e2b_histories={})
        monkeypatch.setattr(
            "app.compute.org_scope.resolve_in_scope_org_ids", lambda db: ["1", "65", "780"],
        )
        rows = compute_vendor_usage_slices(sonic_db, PERIOD, ["1", "65", "780"], run_id=None)
        assert {r.org_id for r in rows} == {"1"}

    def test_domain_scoped_set_narrows_caller_supplied_org_ids(self, monkeypatch):
        # Belt-and-suspenders: an org the caller supplies but that
        # resolve_in_scope_org_ids does NOT return is dropped.
        sonic_db = _FakeSonicDB(parallel_ai_counts={}, e2b_histories={})
        monkeypatch.setattr(
            "app.compute.org_scope.resolve_in_scope_org_ids", lambda db: ["1"],
        )
        rows = compute_vendor_usage_slices(sonic_db, PERIOD, ["1", "2"], run_id=None)
        assert {r.org_id for r in rows} == {"1"}
