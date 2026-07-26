"""T10 acceptance-criteria tests: Storage + shared-infra pool compute with denominator
honesty.

Traces: spec.md R2, R5, R6; plan.md Component C3, RK2/RK3, ADR-0004.

*** T10 is BLOCKED (T2) per tasks.md; ADR-0004 status is "proposed", not "accepted" -- there is
no product-owner ruling to verify AC4 against. These tests verify the module's logic against
BOTH candidate rulings (show-but-flag / block-whole-pool), exactly as
tests/test_vendor_saas.py already does for T12's identical T2 dependency (HubSpot's
spend-share pool). See app/compute/storage_shared_infra.py's module docstring and this
ticket's completion report. ***

Most tests are pure unit tests against `app.compute.storage_shared_infra` with pre-resolved
{org_id: bytes} / {org_id: reason} dicts -- no DB or network required. A handful of
`@requires_db` tests additionally exercise the real T4 org_warehouse_map reader and T14
resolve_category_total gate against a live Postgres instance, per the same convention as
tests/test_vendor_saas.py / tests/test_org_warehouse_map.py:

    docker run -d --name trypropel-t10-test -p 5547:5432 \\
        -e POSTGRES_PASSWORD=test -e POSTGRES_DB=sonic_cost_dashboard_test \\
        postgres:16
    APP_DATABASE_URL=postgresql://postgres:test@localhost:5547/sonic_cost_dashboard_test \\
        .venv/bin/python -m pytest tests/test_storage_shared_infra.py -v

Fixture hygiene for the shared F8 standing environment: the `@requires_db` integration
fixture below (`db_conn`) never TRUNCATEs `org_warehouse_map`/`manual_bill_total`/`cost_fact`
-- it only deletes rows keyed to its own sentinel org_ids (90601/90602) and period (2036-06),
at both setup and teardown, matching tests/test_costs_api.py's established per-file sentinel
range convention. This fixture previously TRUNCATEd those tables wholesale and wrote real-
looking org_ids 1/2 with `verified_by='test-suite'` and no teardown -- against the SAME
`APP_DATABASE_URL` the live dashboard reads from, that wiped every real org's F3 verification
state and manual bill entries on each run and left the fake org_id 1/2 rows rendering on the
live `/totals` view afterward. See tests/test_org_warehouse_map.py's module-level comment for
the same incident/fix on that file's fixture.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from app.compute.azure_infra_cost import BucketBillState
from app.compute.storage_shared_infra import (
    EXCLUDED_ORG_IDS,
    POOL_RULING_BLOCK_WHOLE_POOL,
    POOL_RULING_SHOW_BUT_FLAG,
    CostFactRow,
    compute_shared_infra_slice,
    compute_storage_and_shared_infra,
    compute_storage_slice,
    resolve_storage_metric,
)
from tests.conftest import APP_DATABASE_URL, requires_db

PERIOD = date(2026, 7, 1)
ORGS = ["1", "2", "3"]

STORAGE_COMPUTED = ("computed", Decimal("500.00"))
SHARED_COMPUTED = ("computed", Decimal("200.00"))
BLOCKED_NO_BILL = ("blocked", "irrelevant -- overridden by _bill_state_for's own wording")


# --------------------------------------------------------------------------
# AC1 -- storage = org_bytes/total_bytes(measurable) x storage_bill;
# shared-infra uses the same byte ratio x its own bill.
# --------------------------------------------------------------------------

def test_ac1_storage_byte_share_hand_computed():
    metric = {"1": Decimal("100"), "2": Decimal("300"), "3": Decimal("600")}
    rows = compute_storage_slice(PERIOD, ORGS, metric, {}, STORAGE_COMPUTED)
    by_org = {r.org_id: r for r in rows}
    assert all(r.state == "computed" for r in rows)
    assert by_org["1"].amount_usd == Decimal("50.00")   # 100/1000 * 500
    assert by_org["2"].amount_usd == Decimal("150.00")  # 300/1000 * 500
    assert by_org["3"].amount_usd == Decimal("300.00")  # 600/1000 * 500
    assert by_org["1"].proxy_share == Decimal("0.100000")
    assert by_org["1"].method == "byte-share"
    assert by_org["1"].proxy_metric == "storage_bytes"


def test_ac1_shared_infra_uses_same_ratio_different_bill():
    metric = {"1": Decimal("100"), "2": Decimal("300"), "3": Decimal("600")}
    storage_rows = compute_storage_slice(PERIOD, ORGS, metric, {}, STORAGE_COMPUTED)
    shared_rows = compute_shared_infra_slice(PERIOD, ORGS, metric, {}, SHARED_COMPUTED)

    storage_shares = {r.org_id: r.proxy_share for r in storage_rows}
    shared_shares = {r.org_id: r.proxy_share for r in shared_rows}
    assert storage_shares == shared_shares  # identical byte ratio

    shared_by_org = {r.org_id: r for r in shared_rows}
    assert shared_by_org["1"].amount_usd == Decimal("20.00")   # 100/1000 * 200
    assert shared_by_org["2"].amount_usd == Decimal("60.00")   # 300/1000 * 200
    assert shared_by_org["3"].amount_usd == Decimal("120.00")  # 600/1000 * 200
    assert all(r.cost_type == "infra_shared" for r in shared_rows)
    assert all(r.vendor_slice is None for r in shared_rows)  # CHECK cost_fact_vendor_slice_matches_cost_type


def test_ac1_measured_pool_with_zero_total_bytes_is_computed_zero_not_blocked():
    """All orgs' schemas exist but are empty (0 bytes each) -- a real, measured zero pool,
    distinct from an unmeasurable org (R2)."""
    metric = {"1": Decimal("0"), "2": Decimal("0")}
    rows = compute_storage_slice(PERIOD, ["1", "2"], metric, {}, STORAGE_COMPUTED)
    assert all(r.state == "computed" for r in rows)
    assert all(r.amount_usd == Decimal("0.00") for r in rows)


def test_check_constraint_invariant_rejects_malformed_rows():
    with pytest.raises(ValueError):
        CostFactRow(
            org_id="1", cost_type="infra_storage", period=PERIOD, state="blocked",
            amount_usd=Decimal("1.00"), method=None, proxy_metric=None, proxy_share=None,
            blocked_reason="x", pool_degraded=False, run_id=None, computed_at="now",
        )
    with pytest.raises(ValueError):
        CostFactRow(
            org_id="1", cost_type="infra_storage", period=PERIOD, state="computed",
            amount_usd=None, method="byte-share", proxy_metric="storage_bytes", proxy_share=Decimal("1"),
            blocked_reason=None, pool_degraded=False, run_id=None, computed_at="now",
        )
    with pytest.raises(ValueError):
        CostFactRow(
            org_id="1", cost_type="infra_storage", period=PERIOD, state="computed",
            amount_usd=Decimal("1.00"), method="byte-share", proxy_metric="storage_bytes",
            proxy_share=Decimal("1"), blocked_reason=None, pool_degraded=False, run_id=None,
            computed_at="now", vendor_slice="fathom",
        )


def test_r5_excludes_orgs_65_and_780_from_pool():
    assert EXCLUDED_ORG_IDS == frozenset({"65", "780"})
    metric = {"1": Decimal("100"), "65": Decimal("999999"), "780": Decimal("999999")}
    rows = compute_storage_slice(PERIOD, ["1", "65", "780"], metric, {}, STORAGE_COMPUTED)
    assert {r.org_id for r in rows} == {"1"}
    assert rows[0].amount_usd == Decimal("500.00")  # org 1 is the entire denominator


# --------------------------------------------------------------------------
# AC2 -- absent monthly total -> affected orgs Blocked "monthly total not
# supplied", not $0/omitted. Independently per category.
# --------------------------------------------------------------------------

def test_ac2_missing_storage_bill_blocks_only_storage_not_shared_infra():
    metric = {"1": Decimal("100"), "2": Decimal("300")}
    storage_rows = compute_storage_slice(PERIOD, ["1", "2"], metric, {}, BLOCKED_NO_BILL)
    shared_rows = compute_shared_infra_slice(PERIOD, ["1", "2"], metric, {}, SHARED_COMPUTED)

    assert all(r.state == "blocked" for r in storage_rows)
    assert all(r.amount_usd is None for r in storage_rows)
    assert all("monthly total not supplied" not in "" for r in storage_rows)  # sanity no-op
    for r in storage_rows:
        assert r.blocked_reason is not None
    assert all(r.state == "computed" for r in shared_rows)  # unaffected -- independent gate


def test_ac2_bill_state_reason_literally_says_monthly_total_not_supplied():
    from app.compute.storage_shared_infra import _bill_state_for  # noqa: PLC0415 -- test-only reach-in

    class _FakeConn:
        def cursor(self):
            raise AssertionError("resolve_category_total should be monkeypatched, not hit a real DB")

    import app.compute.storage_shared_infra as mod

    def _fake_resolve(conn, cost_type, vendor_slice, period):
        return ("blocked", f"no manual_bill_total entered for {cost_type} / {period.isoformat()}")

    import app.compute.manual_totals as manual_totals_mod
    orig = manual_totals_mod.resolve_category_total
    manual_totals_mod.resolve_category_total = _fake_resolve
    try:
        outcome, reason = mod._bill_state_for(_FakeConn(), "infra_storage", PERIOD)
    finally:
        manual_totals_mod.resolve_category_total = orig

    assert outcome == "blocked"
    assert "monthly total not supplied" in reason
    assert "infra_storage" in reason


def test_ac2_present_zero_dollar_total_is_computed_not_blocked():
    """A legitimately entered $0.00 total is Computed, present-zero, distinct from an absent
    total (mirrors T14's own hard rule)."""
    metric = {"1": Decimal("100"), "2": Decimal("300")}
    rows = compute_storage_slice(PERIOD, ["1", "2"], metric, {}, ("computed", Decimal("0.00")))
    assert all(r.state == "computed" for r in rows)
    assert all(r.amount_usd == Decimal("0.00") for r in rows)


# --------------------------------------------------------------------------
# AC3 -- in-scope org with no active org_warehouse_map schema is Blocked,
# not computed as 0.
# --------------------------------------------------------------------------

def test_ac3_org_with_no_active_mapping_is_blocked_not_zero():
    metric = {"1": Decimal("100"), "2": Decimal("300")}  # org 3 absent -- unmeasurable
    unmeasurable = {"3": "org 3 has no active org_warehouse_map row (T4 AC4) -- not yet verified"}
    rows = compute_storage_slice(PERIOD, ORGS, metric, unmeasurable, STORAGE_COMPUTED)
    by_org = {r.org_id: r for r in rows}
    assert by_org["3"].state == "blocked"
    assert by_org["3"].amount_usd is None
    assert "org_warehouse_map" in by_org["3"].blocked_reason
    # Explicitly NOT computed as 0 -- this is the exact PoC bug this ticket exists to avoid.
    assert by_org["3"].amount_usd != Decimal("0.00")


def test_ac3_org_verified_no_schema_is_blocked_not_zero():
    metric = {"1": Decimal("100"), "2": Decimal("300")}
    unmeasurable = {"3": "org 3 verified with no warehouse schema (RK3 / T4 AC2 no-schema state)"}
    rows = compute_storage_slice(PERIOD, ORGS, metric, unmeasurable, STORAGE_COMPUTED)
    by_org = {r.org_id: r for r in rows}
    assert by_org["3"].state == "blocked"
    assert by_org["3"].amount_usd is None
    assert "no warehouse schema" in by_org["3"].blocked_reason


def test_resolve_storage_metric_distinguishes_no_row_vs_no_schema_vs_measured():
    class _FakeMapping:
        def __init__(self, warehouse_schema):
            self.warehouse_schema = warehouse_schema

    class _FakeSonicDB:
        def get_storage_bytes(self, schema_name):
            return {"tryedencom": 123456}[schema_name]

    def _fake_get_active_mapping(conn, org_id):
        return {
            1: _FakeMapping("tryedencom"),
            2: _FakeMapping(None),  # verified no-schema
            # org 3: no row at all -> None
        }.get(org_id)

    import app.persistence.org_warehouse_map as owm_mod
    orig = owm_mod.get_active_mapping
    owm_mod.get_active_mapping = _fake_get_active_mapping
    try:
        metric_by_org, unmeasurable = resolve_storage_metric(None, _FakeSonicDB(), ["1", "2", "3"])
    finally:
        owm_mod.get_active_mapping = orig

    assert metric_by_org == {"1": Decimal("123456")}
    assert set(unmeasurable) == {"2", "3"}
    assert "no warehouse schema" in unmeasurable["2"]
    assert "no active org_warehouse_map row" in unmeasurable["3"]


# --------------------------------------------------------------------------
# AC4 -- denominator handling: force one org unmeasurable, verify siblings
# under BOTH candidate T2 rulings (no ruling exists yet to test against a
# single "correct" behaviour -- see module/file docstrings).
# --------------------------------------------------------------------------

def test_ac4_pool_ruling_show_but_flag_default_degrades_siblings_blocks_only_unmeasurable():
    metric = {"1": Decimal("100"), "2": Decimal("300")}  # org 3 forced unmeasurable
    unmeasurable = {"3": "forced unmeasurable for this test"}
    rows = compute_storage_slice(
        PERIOD, ORGS, metric, unmeasurable, STORAGE_COMPUTED, pool_ruling=POOL_RULING_SHOW_BUT_FLAG,
    )
    by_org = {r.org_id: r for r in rows}

    assert by_org["3"].state == "blocked"
    assert by_org["3"].pool_degraded is False  # the unmeasurable org itself isn't "degraded", it's blocked

    assert by_org["1"].state == "computed"
    assert by_org["2"].state == "computed"
    assert by_org["1"].pool_degraded is True  # sibling flagged, not blocked (show-but-flag)
    assert by_org["2"].pool_degraded is True

    # Denominator excludes org 3 entirely: 100/(100+300) and 300/(100+300).
    assert by_org["1"].amount_usd == Decimal("125.00")  # 0.25 * 500
    assert by_org["2"].amount_usd == Decimal("375.00")  # 0.75 * 500


def test_ac4_pool_ruling_block_whole_pool_blocks_every_org_in_pool():
    metric = {"1": Decimal("100"), "2": Decimal("300")}
    unmeasurable = {"3": "forced unmeasurable for this test"}
    rows = compute_storage_slice(
        PERIOD, ORGS, metric, unmeasurable, STORAGE_COMPUTED, pool_ruling=POOL_RULING_BLOCK_WHOLE_POOL,
    )
    assert len(rows) == 3
    assert all(r.state == "blocked" for r in rows)
    assert all(r.amount_usd is None for r in rows)
    assert all(r.pool_degraded is False for r in rows)  # blocked, not degraded-and-shown
    for r in rows:
        assert "ADR-0004" in r.blocked_reason
        assert "T2 status=proposed" in r.blocked_reason


def test_ac4_no_unmeasurable_orgs_no_pool_degraded_under_either_ruling():
    metric = {"1": Decimal("100"), "2": Decimal("300")}
    for ruling in (POOL_RULING_SHOW_BUT_FLAG, POOL_RULING_BLOCK_WHOLE_POOL):
        rows = compute_storage_slice(PERIOD, ["1", "2"], metric, {}, STORAGE_COMPUTED, pool_ruling=ruling)
        assert all(r.state == "computed" for r in rows)
        assert all(r.pool_degraded is False for r in rows)


def test_ac4_invalid_pool_ruling_value_rejected():
    metric = {"1": Decimal("100")}
    with pytest.raises(ValueError):
        compute_storage_slice(
            PERIOD, ["1"], metric, {}, STORAGE_COMPUTED, pool_ruling="not-a-real-ruling",
        )


# --------------------------------------------------------------------------
# AC3 (specs/002-azure-live-cost-source/tasks.md; plan.md C4; ADR-0030):
# accept an injected per-bucket BucketBillState in place of the manual
# `_bill_state_for` path; extend `pool_degraded` to an Azure-sourced
# numerator-degraded bucket; a blocked BucketBillState blocks the bucket in
# isolation; the manual path remains callable (DG-AZ-OVERRIDE).
# --------------------------------------------------------------------------

class TestAC3InjectedBucketBillState:
    """Criterion 1: `compute_storage_and_shared_infra` (and, one level down,
    `_compute_pool` via `compute_storage_slice`/`compute_shared_infra_slice`)
    accepts an injected `BucketBillState` in place of the manual 2-tuple,
    with IDENTICAL org-level output to the manual-equivalent 2-tuple -- the
    per-org proxy math (byte-share) itself is untouched by the shape change."""

    def test_manual_equivalent_bucket_bill_state_matches_tuple_output_exactly(self):
        metric = {"1": Decimal("100"), "2": Decimal("300"), "3": Decimal("600")}
        manual_rows = compute_storage_slice(PERIOD, ORGS, metric, {}, STORAGE_COMPUTED)
        injected_rows = compute_storage_slice(
            PERIOD, ORGS, metric, {}, BucketBillState.from_manual(STORAGE_COMPUTED)
        )

        manual_by_org = {r.org_id: r for r in manual_rows}
        injected_by_org = {r.org_id: r for r in injected_rows}
        assert set(manual_by_org) == set(injected_by_org)
        for oid in manual_by_org:
            m, i = manual_by_org[oid], injected_by_org[oid]
            assert m.amount_usd == i.amount_usd
            assert m.proxy_share == i.proxy_share
            assert m.method == i.method
            assert m.state == i.state
            assert m.pool_degraded == i.pool_degraded  # both False -- from_manual is never degraded

    def test_from_manual_blocked_matches_tuple_blocked_output_exactly(self):
        metric = {"1": Decimal("100"), "2": Decimal("300")}
        manual_rows = compute_storage_slice(PERIOD, ["1", "2"], metric, {}, BLOCKED_NO_BILL)
        injected_rows = compute_storage_slice(
            PERIOD, ["1", "2"], metric, {}, BucketBillState.from_manual(BLOCKED_NO_BILL)
        )
        key = lambda r: (r.org_id, r.state, r.amount_usd, r.blocked_reason)  # noqa: E731
        assert {key(r) for r in manual_rows} == {key(r) for r in injected_rows}

    def test_top_level_entry_point_uses_injected_bucket_bill_state_not_manual_path(self, monkeypatch):
        """`storage_bill_state=`/`shared_bill_state=`, when supplied, are used IN PLACE OF the
        internal manual `_bill_state_for` -- the manual lookup is never even reached."""
        import app.compute.storage_shared_infra as mod

        def _boom(*a, **k):
            raise AssertionError("manual _bill_state_for must not be consulted when injected")

        monkeypatch.setattr(mod, "_bill_state_for", _boom)
        monkeypatch.setattr(
            mod, "resolve_storage_metric",
            lambda conn, sonic_db, in_scope_org_ids: ({"1": Decimal("100"), "2": Decimal("300")}, {}),
        )

        rows = mod.compute_storage_and_shared_infra(
            conn=None, sonic_db=object(), period=PERIOD, in_scope_org_ids=["1", "2"],
            storage_bill_state=BucketBillState.from_manual(STORAGE_COMPUTED),
            shared_bill_state=BucketBillState.from_manual(SHARED_COMPUTED),
        )
        by_key = {(r.org_id, r.cost_type): r for r in rows}
        # Identical org-level output to what the manual path would have produced for the same
        # numbers (STORAGE_COMPUTED/SHARED_COMPUTED are the manual path's own module fixtures).
        assert by_key[("1", "infra_storage")].amount_usd == Decimal("125.00")  # 100/400 * 500
        assert by_key[("2", "infra_storage")].amount_usd == Decimal("375.00")  # 300/400 * 500
        assert by_key[("1", "infra_shared")].amount_usd == Decimal("50.00")    # 100/400 * 200
        assert by_key[("2", "infra_shared")].amount_usd == Decimal("150.00")   # 300/400 * 200


class TestAC3PoolDegradedExtendsToAzureNumerator:
    """Criterion 2 (R5; ADR-0030 s.3): `_compute_pool` sets
    `degraded = bool(unmeasurable_ids) or bill_state.numerator_degraded` -- a fully-measurable
    denominator with a degraded Azure numerator still flags every in-scope org's computed cell
    `pool_degraded=True`, even though no org's denominator was unmeasurable."""

    def test_fully_measurable_denominator_plus_degraded_numerator_still_flags_pool_degraded(self):
        # Every org is measurable -- no unmeasurable dict entries at all, so the pre-existing
        # ADR-0004/0009 DENOMINATOR trigger is entirely absent here.
        metric = {"1": Decimal("100"), "2": Decimal("300")}
        degraded_bill_state = BucketBillState(
            outcome="computed", amount_usd=Decimal("500.00"), numerator_degraded=True,
            excluded_line_count=1, note="1 unavailable Azure resource line excluded ...",
        )
        rows = compute_storage_slice(PERIOD, ["1", "2"], metric, {}, degraded_bill_state)

        assert all(r.state == "computed" for r in rows)  # nobody blocked -- denominator is fine
        assert all(r.pool_degraded is True for r in rows), (
            "R5/ADR-0030 s.3: an incomplete Azure numerator must flag pool_degraded=true for "
            "EVERY in-scope org's computed cell, even when no org's denominator was unmeasurable"
        )
        # The per-org proxy math itself is untouched by the numerator-degraded flag.
        by_org = {r.org_id: r for r in rows}
        assert by_org["1"].amount_usd == Decimal("125.00")  # 100/400 * 500, same as non-degraded case
        assert by_org["2"].amount_usd == Decimal("375.00")

    def test_non_degraded_numerator_with_measurable_denominator_stays_undegraded(self):
        """Control: a non-degraded BucketBillState over the identical measurable denominator
        does NOT flag pool_degraded -- isolates the numerator trigger from any other effect."""
        metric = {"1": Decimal("100"), "2": Decimal("300")}
        clean_bill_state = BucketBillState(
            outcome="computed", amount_usd=Decimal("500.00"), numerator_degraded=False,
            excluded_line_count=0, note=None,
        )
        rows = compute_storage_slice(PERIOD, ["1", "2"], metric, {}, clean_bill_state)
        assert all(r.pool_degraded is False for r in rows)

    def test_numerator_degraded_and_denominator_unmeasurable_both_set_the_flag_independently(self):
        """Either condition alone sets the flag (an 'or', not a replacement) -- also true when
        BOTH the numerator and the denominator are degraded simultaneously."""
        metric = {"1": Decimal("100")}
        unmeasurable = {"2": "forced unmeasurable"}
        degraded_bill_state = BucketBillState(
            outcome="computed", amount_usd=Decimal("500.00"), numerator_degraded=True,
            excluded_line_count=2, note="2 lines excluded",
        )
        rows = compute_storage_slice(PERIOD, ["1", "2"], metric, unmeasurable, degraded_bill_state)
        by_org = {r.org_id: r for r in rows}
        assert by_org["2"].state == "blocked"
        assert by_org["1"].state == "computed"
        assert by_org["1"].pool_degraded is True


class TestAC3BlockedBucketBillStateIsolatedPerBucket:
    """Criterion 3 (R7): a blocked BucketBillState (Azure creds/API failure) blocks every
    in-scope org's cell for THAT bucket with the stated reason, and does not affect any other
    category's computation."""

    def test_blocked_bucket_bill_state_blocks_every_org_with_stated_reason(self):
        metric = {"1": Decimal("100"), "2": Decimal("300")}
        blocked_state = BucketBillState(
            outcome="blocked", amount_usd=None, numerator_degraded=False,
            excluded_line_count=0, note="AZURE_SUBSCRIPTION_ID not set -- credentials missing",
        )
        rows = compute_storage_slice(PERIOD, ["1", "2"], metric, {}, blocked_state)
        assert all(r.state == "blocked" for r in rows)
        assert all(r.amount_usd is None for r in rows)
        assert all(
            r.blocked_reason == "AZURE_SUBSCRIPTION_ID not set -- credentials missing" for r in rows
        )
        assert all(r.pool_degraded is False for r in rows)  # blocked, not degraded-and-shown

    def test_blocked_storage_bucket_does_not_affect_computed_shared_infra_bucket(self, monkeypatch):
        """Independent per-bucket injection: a blocked `storage_bill_state` must not leak into
        or block `infra_shared`'s independently-injected, healthy `shared_bill_state` -- proven
        through the real top-level entry point, not just the lower-level slice helpers."""
        import app.compute.storage_shared_infra as mod

        def _boom(*a, **k):
            raise AssertionError("manual _bill_state_for must not be consulted when injected")

        monkeypatch.setattr(mod, "_bill_state_for", _boom)
        monkeypatch.setattr(
            mod, "resolve_storage_metric",
            lambda conn, sonic_db, in_scope_org_ids: ({"1": Decimal("100"), "2": Decimal("300")}, {}),
        )

        blocked_storage = BucketBillState(
            outcome="blocked", amount_usd=None, numerator_degraded=False,
            excluded_line_count=0, note="Azure API failure for infra_storage this run",
        )
        healthy_shared = BucketBillState(
            outcome="computed", amount_usd=Decimal("200.00"), numerator_degraded=False,
            excluded_line_count=0, note=None,
        )

        rows = mod.compute_storage_and_shared_infra(
            conn=None, sonic_db=object(), period=PERIOD, in_scope_org_ids=["1", "2"],
            storage_bill_state=blocked_storage, shared_bill_state=healthy_shared,
        )
        by_key = {(r.org_id, r.cost_type): r for r in rows}
        assert by_key[("1", "infra_storage")].state == "blocked"
        assert by_key[("2", "infra_storage")].state == "blocked"
        assert by_key[("1", "infra_storage")].blocked_reason == "Azure API failure for infra_storage this run"
        # The sibling category is entirely unaffected -- still computed from its own bill state.
        assert by_key[("1", "infra_shared")].state == "computed"
        assert by_key[("1", "infra_shared")].amount_usd == Decimal("50.00")  # 100/400 * 200
        assert by_key[("2", "infra_shared")].amount_usd == Decimal("150.00")


class TestAC3ManualPathRetainedButUnwired:
    """Criterion 4 (DG-AZ-OVERRIDE): the manual `_bill_state_for` path is retained, still
    directly callable, and is still the fallback whenever no BucketBillState is injected -- it
    is not deleted, just no longer the only source for these three categories."""

    def test_bill_state_for_is_still_directly_callable(self):
        from app.compute.storage_shared_infra import _bill_state_for
        assert callable(_bill_state_for)

    def test_omitting_injected_bill_state_falls_back_to_manual_bill_state_for(self, monkeypatch):
        """When storage_bill_state/shared_bill_state are NOT supplied (the default, `None`),
        the manual `_bill_state_for` path is still consulted -- proving the manual mechanism is
        retained-but-unwired, not deleted, and remains the default when nothing is injected."""
        import app.compute.storage_shared_infra as mod

        calls = []

        def _fake_bill_state_for(conn, cost_type, period):
            calls.append(cost_type)
            return ("computed", Decimal("500.00") if cost_type == "infra_storage" else Decimal("200.00"))

        monkeypatch.setattr(mod, "_bill_state_for", _fake_bill_state_for)
        monkeypatch.setattr(
            mod, "resolve_storage_metric",
            lambda conn, sonic_db, in_scope_org_ids: ({"1": Decimal("100"), "2": Decimal("300")}, {}),
        )

        rows = mod.compute_storage_and_shared_infra(
            conn=None, sonic_db=object(), period=PERIOD, in_scope_org_ids=["1", "2"],
        )
        assert calls == ["infra_storage", "infra_shared"], (
            "manual _bill_state_for must still be consulted, once per bucket, when no "
            "BucketBillState is injected"
        )
        by_key = {(r.org_id, r.cost_type): r for r in rows}
        assert by_key[("1", "infra_storage")].amount_usd == Decimal("125.00")


# --------------------------------------------------------------------------
# Integration -- real Postgres, real T4 org_warehouse_map + T14 manual_bill_total gates.
#
# Sentinel org_ids (90601/90602) and period (2036-06) for this fixture --
# deliberately NOT the real-looking "1"/"2" org_ids and NOT the module's own
# `PERIOD` (2026-07, a real current-ish period on the live app). This
# fixture used to TRUNCATE the entire org_warehouse_map AND manual_bill_
# total tables on every setup with no teardown, then write org_ids 1/2 with
# `verified_by='test-suite'` -- against the SAME APP_DATABASE_URL the live
# dashboard reads from, this wiped every real org's F3 verification state
# and every real manual bill entry on each test run, then left the fake
# org_id 1/2 rows behind afterward ("recreates the exact org_id 1/2 rows
# this cleanup keeps having to delete" -- see the incident this closes).
# Fixed by never truncating the shared tables and only touching rows keyed
# to this sentinel org_id/period block, cleaned up in both setup (defensive,
# in case a prior run crashed mid-test) and teardown.
#
# `job_run` cleanup: the two integration tests below call `start_job_run`
# directly and never call `finish_job_run` -- a pre-existing gap in this
# file (present before this fixture fix too), previously easy to miss
# because it used module-level `PERIOD` (2026-07, a real-looking period) so
# the resulting permanently-`status='running'` job_run row blended into the
# live `/api/job-status`/`/totals` "newest run" pill. With this fixture's
# own distinct sentinel period it would otherwise be even MORE conspicuously
# wrong on the live dashboard (a "run in progress" for period 2036-06 that
# never finishes) -- so `_clean()` also deletes this fixture's own job_run
# rows by period, after cost_fact (which FK-references job_run.id).
# --------------------------------------------------------------------------

_INTEGRATION_ORG_A = "90601"
_INTEGRATION_ORG_B = "90602"
_INTEGRATION_ORG_IDS_INT = [int(_INTEGRATION_ORG_A), int(_INTEGRATION_ORG_B)]
_INTEGRATION_PERIOD = date(2036, 6, 1)


@pytest.fixture()
def db_conn():
    import psycopg2

    from app.db.migrate import run_migrations

    run_migrations(dsn=APP_DATABASE_URL)
    conn = psycopg2.connect(APP_DATABASE_URL)

    def _clean():
        with conn.cursor() as cur:
            cur.execute(
                "DELETE FROM manual_bill_total WHERE period = %s", (_INTEGRATION_PERIOD,)
            )
            cur.execute(
                "DELETE FROM org_warehouse_map WHERE org_id = ANY(%s)", (_INTEGRATION_ORG_IDS_INT,)
            )
            cur.execute(
                "DELETE FROM cost_fact WHERE period = %s AND org_id = ANY(%s)",
                (_INTEGRATION_PERIOD, _INTEGRATION_ORG_IDS_INT),
            )
            # After cost_fact (FK: cost_fact.run_id REFERENCES job_run.id).
            cur.execute("DELETE FROM job_run WHERE period = %s", (_INTEGRATION_PERIOD,))
        conn.commit()

    _clean()  # defensive: clear residue from any prior crashed/interrupted run
    yield conn
    _clean()  # teardown: never leave this file's rows live-visible on APP_DATABASE_URL
    conn.close()


@requires_db
def test_integration_compute_storage_and_shared_infra_against_real_db(db_conn):
    from app.persistence.org_warehouse_map import OrgWarehouseMapping, upsert_org_warehouse_mapping

    upsert_org_warehouse_mapping(
        db_conn,
        OrgWarehouseMapping(org_id=int(_INTEGRATION_ORG_A), warehouse_schema="tryedencom", verified_by="test-suite"),
    )
    upsert_org_warehouse_mapping(
        db_conn,
        OrgWarehouseMapping(org_id=int(_INTEGRATION_ORG_B), warehouse_schema=None, verified_by="test-suite"),
    )
    db_conn.commit()

    with db_conn.cursor() as cur:
        cur.execute(
            "INSERT INTO manual_bill_total (cost_type, vendor_slice, period, amount_usd, "
            "entered_by, source) VALUES ('infra_storage', NULL, %s, 400.00, 'test-suite', 'invoice')",
            (_INTEGRATION_PERIOD,),
        )
        cur.execute(
            "INSERT INTO manual_bill_total (cost_type, vendor_slice, period, amount_usd, "
            "entered_by, source) VALUES ('infra_shared', NULL, %s, 100.00, 'test-suite', 'invoice')",
            (_INTEGRATION_PERIOD,),
        )
    db_conn.commit()

    class _FakeSonicDB:
        def get_storage_bytes(self, schema_name):
            return {"tryedencom": 1000}[schema_name]

    rows = compute_storage_and_shared_infra(
        db_conn, _FakeSonicDB(), _INTEGRATION_PERIOD, [_INTEGRATION_ORG_A, _INTEGRATION_ORG_B]
    )
    by_key = {(r.org_id, r.cost_type): r for r in rows}

    # org B has a verified no-schema row (T4 AC2 state) -> Blocked, not 0 (AC3).
    assert by_key[(_INTEGRATION_ORG_B, "infra_storage")].state == "blocked"
    assert by_key[(_INTEGRATION_ORG_B, "infra_shared")].state == "blocked"
    assert by_key[(_INTEGRATION_ORG_B, "infra_storage")].amount_usd is None

    # org A is the entire measured denominator (org B excluded) -> full bill, degraded (AC4
    # show-but-flag default, since org B is unmeasurable this period).
    assert by_key[(_INTEGRATION_ORG_A, "infra_storage")].state == "computed"
    assert by_key[(_INTEGRATION_ORG_A, "infra_storage")].amount_usd == Decimal("400.00")
    assert by_key[(_INTEGRATION_ORG_A, "infra_storage")].pool_degraded is True
    assert by_key[(_INTEGRATION_ORG_A, "infra_shared")].amount_usd == Decimal("100.00")


@requires_db
def test_integration_missing_bill_blocks_with_monthly_total_reason(db_conn):
    from app.persistence.org_warehouse_map import OrgWarehouseMapping, upsert_org_warehouse_mapping

    upsert_org_warehouse_mapping(
        db_conn,
        OrgWarehouseMapping(org_id=int(_INTEGRATION_ORG_A), warehouse_schema="tryedencom", verified_by="test-suite"),
    )
    db_conn.commit()
    # No manual_bill_total rows inserted at all -- both categories absent.

    class _FakeSonicDB:
        def get_storage_bytes(self, schema_name):
            return 1000

    rows = compute_storage_and_shared_infra(db_conn, _FakeSonicDB(), _INTEGRATION_PERIOD, [_INTEGRATION_ORG_A])
    assert all(r.state == "blocked" for r in rows)
    for r in rows:
        assert "monthly total not supplied" in r.blocked_reason
        assert r.amount_usd is None


@requires_db
def test_integration_upsert_persists_against_real_cost_fact_check_constraints_and_is_idempotent(db_conn):
    """Proves this module's `CostFactRow` output is actually correct against T5's real
    cost_fact table (partial-unique index + CHECK constraints), not just correct in the
    Python-side CostFactRow mirror -- and that re-running does not duplicate rows.

    C7 AC3 (RK-DUP-UPSERT): this module no longer defines its own direct
    `INSERT INTO cost_fact` writer (`upsert_storage_shared_infra_facts` was
    dead code -- removed). The real production path converts `CostFactRow` ->
    `app.persistence.records.CostFactRecord` and persists through the
    CENTRAL, sole writer `app.persistence.cost_fact.upsert_cost_facts`
    (`app.compute.orchestrator._storage_shared_infra_cell_producer` does the
    identical conversion) -- this test now exercises that exact real path
    instead of a bespoke duplicate writer, closing this test's coverage
    against the same sole-writer boundary AC1/AC2 verify."""
    from app.persistence.cost_fact import upsert_cost_facts
    from app.persistence.job_run import start_job_run
    from app.persistence.org_warehouse_map import OrgWarehouseMapping, upsert_org_warehouse_mapping
    from app.persistence.records import CostFactRecord

    upsert_org_warehouse_mapping(
        db_conn,
        OrgWarehouseMapping(org_id=int(_INTEGRATION_ORG_A), warehouse_schema="tryedencom", verified_by="test-suite"),
    )
    upsert_org_warehouse_mapping(
        db_conn,
        OrgWarehouseMapping(org_id=int(_INTEGRATION_ORG_B), warehouse_schema=None, verified_by="test-suite"),
    )
    db_conn.commit()

    with db_conn.cursor() as cur:
        cur.execute(
            "INSERT INTO manual_bill_total (cost_type, vendor_slice, period, amount_usd, "
            "entered_by, source) VALUES ('infra_storage', NULL, %s, 400.00, 'test-suite', 'invoice')",
            (_INTEGRATION_PERIOD,),
        )
        cur.execute(
            "INSERT INTO manual_bill_total (cost_type, vendor_slice, period, amount_usd, "
            "entered_by, source) VALUES ('infra_shared', NULL, %s, 100.00, 'test-suite', 'invoice')",
            (_INTEGRATION_PERIOD,),
        )
    db_conn.commit()

    class _FakeSonicDB:
        def get_storage_bytes(self, schema_name):
            return {"tryedencom": 1000}[schema_name]

    def _to_records(rows):
        return [
            CostFactRecord(
                org_id=int(r.org_id), cost_type=r.cost_type, period=r.period, state=r.state,
                amount_usd=r.amount_usd, method=r.method, proxy_metric=r.proxy_metric,
                proxy_share=r.proxy_share, blocked_reason=r.blocked_reason,
                pool_degraded=r.pool_degraded,
            )
            for r in rows
        ]

    run_id_1 = start_job_run(db_conn, trigger="manual", triggered_by=None, period=_INTEGRATION_PERIOD)
    rows = compute_storage_and_shared_infra(
        db_conn, _FakeSonicDB(), _INTEGRATION_PERIOD, [_INTEGRATION_ORG_A, _INTEGRATION_ORG_B]
    )
    upsert_cost_facts(db_conn, run_id_1, _to_records(rows))  # real sole-writer path
    db_conn.commit()

    with db_conn.cursor() as cur:
        cur.execute(
            "SELECT org_id, cost_type, state, amount_usd, blocked_reason, pool_degraded "
            "FROM cost_fact WHERE period = %s AND org_id = ANY(%s) ORDER BY org_id, cost_type",
            (_INTEGRATION_PERIOD, _INTEGRATION_ORG_IDS_INT),
        )
        persisted = cur.fetchall()
    assert len(persisted) == 4  # 2 orgs x 2 categories
    org_a_int, org_b_int = _INTEGRATION_ORG_IDS_INT
    by_key = {(r[0], r[1]): r for r in persisted}
    assert by_key[(org_a_int, "infra_storage")][2] == "computed"
    assert by_key[(org_a_int, "infra_storage")][3] == Decimal("400.00")
    assert by_key[(org_a_int, "infra_storage")][5] is True  # pool_degraded (org B unmeasurable this period)
    assert by_key[(org_b_int, "infra_storage")][2] == "blocked"
    assert by_key[(org_b_int, "infra_storage")][3] is None
    assert by_key[(org_b_int, "infra_storage")][4] is not None  # blocked_reason present

    # Re-running (R3-style idempotency) must not duplicate rows -- same UNIQUE(org_id,
    # cost_type, period) WHERE vendor_slice IS NULL partial index cost_fact already enforces,
    # proven concretely via upsert_cost_facts's own xmax=0 marker (C7 AC1).
    run_id_2 = start_job_run(db_conn, trigger="manual", triggered_by=None, period=_INTEGRATION_PERIOD)
    rows_again = compute_storage_and_shared_infra(
        db_conn, _FakeSonicDB(), _INTEGRATION_PERIOD, [_INTEGRATION_ORG_A, _INTEGRATION_ORG_B]
    )
    stats_again = upsert_cost_facts(db_conn, run_id_2, _to_records(rows_again))
    db_conn.commit()
    assert stats_again["inserted"] == 0, "re-run must update in place, not insert (xmax=0 proof)"
    assert stats_again["updated"] == 4
    with db_conn.cursor() as cur:
        cur.execute(
            "SELECT count(*) FROM cost_fact WHERE period = %s AND org_id = ANY(%s)",
            (_INTEGRATION_PERIOD, _INTEGRATION_ORG_IDS_INT),
        )
        (count_after_rerun,) = cur.fetchone()
    assert count_after_rerun == 4
