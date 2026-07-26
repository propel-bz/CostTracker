"""W3 regression test (live production bug found 2026-07-19, fixed
2026-07-20): `app/web/refresh.py::_production_produce_records_factory()`
built `default_produce_records_factory(sonic_db=..., fathom_source=...,
notion_source=..., langfuse=None)` WITHOUT `conn=`, so `run_orchestrator`
always received `conn=None` in production. `infra_storage`/`infra_shared`/
`data_pipeline`/`vendor_saas` (every category except `llm`) each need the
app-owned datastore connection internally (to read `org_warehouse_map`/
`manual_bill_total` -- a completely different connection than `sonic_db`,
which only ever talks to Sonic), so every one of those four producers
crashed immediately with `AttributeError: 'NoneType' object has no
attribute 'cursor'` on every real dispatched run. Live-reproduced against
org 11, period 2026-07, before this fix: `job_run.stats` read
`{"total": 1001, "blocked": 1001, "computed": 0}` -- every single cell
Blocked, with that exact `AttributeError` string as its `blocked_reason`.

W3's own QA pass (tasks.md, "### W3 --") never caught this because it never
ran one full real end-to-end refresh through this exact factory -- its own
completion report says so explicitly. This test closes precisely that
self-flagged, unclosed gap: it calls the REAL production wiring --
`_production_produce_records_factory` and `build_production_scheduler`,
the SAME functions `POST /api/refresh` uses in production, not a fake/mock
substitute -- against a REAL app-owned Postgres connection
(`APP_DATABASE_URL`) and a REAL Sonic dev-host connection
(`SONIC_DATABASE_URL`, F2/ADR-0024), and asserts that a non-`llm` category
actually reaches `state == "computed"` for at least one org. A test that
only asserted "construction succeeds" or "the call does not raise" would
NOT have caught this bug (`run_cells`'s own per-cell isolation swallows the
`AttributeError` into a Blocked record -- see app/compute/orchestrator.py --
so the crash never propagates as a Python exception at all); this test
inspects the actual per-record `state`/`blocked_reason` values instead, the
same way the live SQL proof that caught this bug in production did.

Requires (mirrors `worker/fixtures/run_f8_representative_equivalent.py`'s
own documented preconditions):
  - APP_DATABASE_URL reachable, F1's migrations applied (via `db_conn`).
  - SONIC_DATABASE_URL reachable (real dev-host credential, F2/ADR-0024).
  - FATHOM_API_KEY/NOTION_API_KEY set, pointed (via FATHOM_API_BASE_URL/
    NOTION_API_BASE_URL) at `worker/fixtures/mock_vendor_server.py` running
    locally (F8 AC2's representative-equivalent fixture server).
Skipped (not failed) when any of these are absent -- matching
`tests.conftest.requires_db`'s existing convention for this repo's other
real-infra integration tests (e.g. tests/test_vendor_saas.py's own
`@requires_db` `test_integration_compute_vendor_saas_slices_against_real_
manual_bill_gate`) -- rather than failing for an environment-shaped reason
unrelated to this regression.

NOTE for whoever next touches the shared standing DB (W6 QA's documented
concurrency hazard applies here too): this test uses the `db_conn` fixture,
which TRUNCATEs `manual_bill_total` (see tests/conftest.py) before seeding
its own fathom/notion rows for the CURRENT month -- so, like every other
`db_conn`-using test in this suite, running it wipes any other
manual_bill_total rows a human/operator may have entered for other
categories/periods in this environment. This is pre-existing suite
behavior (not introduced by this test), flagged here again because a human
was live-driving the dashboard against this exact standing DB while this
fix was verified.
"""
from __future__ import annotations

import os

import pytest

from tests.conftest import requires_db

_LIVE_WIRING_ENV_VARS = (
    "SONIC_DATABASE_URL",
    "FATHOM_API_KEY",
    "NOTION_API_KEY",
)

requires_live_production_wiring = pytest.mark.skipif(
    not all(os.environ.get(v) for v in _LIVE_WIRING_ENV_VARS),
    reason=(
        "requires a real SONIC_DATABASE_URL (F2/ADR-0024) plus "
        "FATHOM_API_KEY/NOTION_API_KEY pointed at a running "
        "worker/fixtures/mock_vendor_server.py -- see this module's own "
        "docstring and worker/fixtures/run_f8_representative_equivalent.py"
    ),
)


def _seed_vendor_saas_manual_totals(conn, period) -> None:
    from decimal import Decimal

    from app.cli.manual_bill_total import upsert_manual_bill_total

    upsert_manual_bill_total(
        conn, cost_type="vendor_saas", vendor_slice="fathom", period=period,
        amount_usd=Decimal("96.00"), entered_by="w3-regression-test@example.com",
        source="tests/test_refresh_production_wiring_e2e.py seed",
    )
    upsert_manual_bill_total(
        conn, cost_type="vendor_saas", vendor_slice="notion", period=period,
        amount_usd=Decimal("60.00"), entered_by="w3-regression-test@example.com",
        source="tests/test_refresh_production_wiring_e2e.py seed",
    )


def _assert_no_crash_shaped_blocked_reasons(records) -> None:
    crashed = [
        r for r in records
        if r.state == "blocked"
        and r.blocked_reason
        and ("AttributeError" in r.blocked_reason or "NoneType" in r.blocked_reason)
    ]
    assert crashed == [], (
        "a real orchestrated run through the production wiring produced "
        "crash-shaped Blocked cells -- this is the exact conn=None "
        f"regression this test exists to catch: {crashed[:5]!r}"
    )


@requires_db
@requires_live_production_wiring
def test_production_produce_records_factory_computes_a_non_llm_category_end_to_end(db_conn):
    """The core regression proof: call `_production_produce_records_factory()`
    directly (the exact function that carried the bug) and inspect its real
    output against a real app-owned conn + real Sonic conn + real (mock)
    vendor HTTP calls."""
    from worker.scheduler import current_period

    from app.web.refresh import _production_produce_records_factory

    period = current_period()
    _seed_vendor_saas_manual_totals(db_conn, period)

    produce = _production_produce_records_factory()
    records = produce(period, None)

    assert records, "expected at least one CostFactRecord from a real orchestrated run"
    _assert_no_crash_shaped_blocked_reasons(records)

    non_llm_computed = [r for r in records if r.cost_type != "llm" and r.state == "computed"]
    assert non_llm_computed, (
        "expected at least one non-llm category to reach state='computed' for at "
        "least one org against the real Sonic dev host + mock vendor fixture "
        f"server; full record set: {[(r.org_id, r.cost_type, r.vendor_slice, r.state, r.blocked_reason) for r in records][:20]!r}"
    )


@requires_db
@requires_live_production_wiring
def test_build_production_scheduler_dispatch_refresh_computes_end_to_end(db_conn):
    """Broader coverage of the SAME regression through the actual HTTP-route
    entry point's full call graph: `build_production_scheduler()` (used by
    `app.web.refresh.default_scheduler`, which `POST /api/refresh` dispatches
    through) -> `dispatch_refresh` -> the background executor ->
    `enqueue_run` -> `run_job` -> `produce_records(period, run_id)` ->
    `run_orchestrator`. This is the path a real `POST /api/refresh` call
    takes; the previous test isolates just the factory this ticket's bug
    lived in."""
    from worker.scheduler import current_period

    from app.web.refresh import build_production_scheduler

    period = current_period()
    _seed_vendor_saas_manual_totals(db_conn, period)

    scheduler = build_production_scheduler()
    try:
        outcome = scheduler.dispatch_refresh(triggered_by="w3-regression-test", period=period)
        assert outcome.status == "dispatched"
        assert outcome.future is not None
        # Margin fix (found by qa-engineer during the AC4 Azure-timeout-guard
        # verification, specs/002-azure-live-cost-source/tasks.md):
        # app.compute.azure_infra_cost.AZURE_BUILD_TIMEOUT_SECONDS (120s,
        # production default) bounds each of the infra_storage/infra_shared/
        # data_pipeline producers' Azure call -- but this dispatched run also
        # has to finish the REST of the pipeline afterward (the other 12 orgs,
        # llm/vendor_saas, DB round-trips, job_run bookkeeping) before its own
        # future resolves. A `timeout=` here equal to (or barely above) that
        # 120s Azure bound left ~zero margin for that remaining work: in this
        # environment Azure genuinely stalls intermittently (sometimes a fast
        # ~6s auth failure, sometimes a full ~120s stall), and whenever it hit
        # the slow case this call's own `future.result(timeout=120)` timed out
        # first -- a real, reproduced (2-of-3 attempts) `concurrent.futures.
        # TimeoutError` here, not a hang and not related to the timeout-guard
        # fix itself misbehaving. 240s gives a full worst-case 120s Azure
        # stall plus generous (~120s) headroom for everything after it, so
        # this test's own bound is never the thing that fails first. Widening
        # THIS test-side wait -- never shrinking the production
        # AZURE_BUILD_TIMEOUT_SECONDS default -- is the fix: the production
        # timeout is a real safety bound for a real live dependency, not a
        # knob to tune down just to make one test's margin work out.
        enqueue_outcome = outcome.future.result(timeout=240)
    finally:
        scheduler.shutdown(wait=True)

    assert enqueue_outcome.status in ("completed", "lost_race"), (
        f"expected the real dispatched run to finish cleanly, got status="
        f"{enqueue_outcome.status!r} error={enqueue_outcome.error!r}"
    )
    assert enqueue_outcome.run_result is not None
    stats = enqueue_outcome.run_result.stats
    assert stats.get("computed", 0) >= 1, (
        f"expected at least one computed cost_fact row from a real dispatched "
        f"refresh; got stats={stats!r}"
    )
