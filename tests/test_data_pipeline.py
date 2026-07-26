"""T11 acceptance-criteria tests: Data-pipeline compute (row-count share).

Pure-logic tests (AC1-AC4) need no live Sonic/app-db connection --
`mapping_for_org` and `get_ingested_rows` are both injected fakes, mirroring
the mocking convention already established in test_llm_cost.py (T9) and
test_vendor_saas.py (T12). `IngestionTableAbsent` is imported and raised for
real from `sonic_source_adapters` (T7), not a locally-invented stand-in, so
these tests exercise the actual typed signal T11 depends on.

Persistence tests run against a real, disposable Postgres instance (same
convention as tests/test_manual_bill_total.py, T14/T15):

    docker run -d --name trypropel-t11-test -p 5546:5432 \\
        -e POSTGRES_PASSWORD=test -e POSTGRES_DB=sonic_cost_dashboard_test \\
        postgres:16
    APP_DATABASE_URL=postgresql://postgres:test@localhost:5546/sonic_cost_dashboard_test \\
        .venv/bin/python -m pytest tests/test_data_pipeline.py -v
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Optional

import psycopg2
import pytest

from app.compute.azure_infra_cost import BucketBillState
from app.compute.data_pipeline import (
    EXCLUDED_ORG_IDS,
    POOL_RULING_BLOCK_WHOLE_POOL,
    POOL_RULING_SHOW_BUT_FLAG,
    DataPipelineCostFact,
    compute_data_pipeline_cost_facts,
    resolve_org_row_counts,
)
from sonic_source_adapters import IngestionTableAbsent
from tests.conftest import requires_db

PERIOD = date(2026, 7, 1)
PERIOD_YM = "2026-07"
ORGS = ["1", "2", "3"]  # deliberately excludes "65"/"780" -- R5
BILL_COMPUTED = ("computed", Decimal("1000.00"))
BLOCKED_NO_BILL = ("blocked", "no manual_bill_total entered for data_pipeline / 2026-07-01")


@dataclass(frozen=True)
class _FakeMapping:
    warehouse_schema: Optional[str]


def _mapping_for(schemas: dict):
    """schemas: {org_id: warehouse_schema or None}. Orgs absent from the
    dict simulate 'no org_warehouse_map row at all' (mapping_for_org
    returns None)."""
    def _fn(oid: str):
        if oid not in schemas:
            return None
        return _FakeMapping(warehouse_schema=schemas[oid])
    return _fn


def _rows_fn(rows_by_schema: dict, absent_schemas: set = frozenset()):
    def _fn(schema_name: str, period_ym: str):
        if schema_name in absent_schemas:
            raise IngestionTableAbsent(schema_name)
        return rows_by_schema[schema_name]
    return _fn


# --------------------------------------------------------------------------
# AC1: data-pipeline cost = org_rows / total_rows(in-scope, measurable) x
# pipeline_bill, rows from reporting_ingestion_runs.
# --------------------------------------------------------------------------

class TestAC1RowCountShare:
    def test_hand_computed_share_all_orgs_measurable(self):
        """1:100, 2:300, 3:600 rows -> total 1000. Bill $1000.00. Shares
        0.1/0.3/0.6 -> amounts $100.00/$300.00/$600.00 (hand-computed, R5's
        stated verification style)."""
        mapping = _mapping_for({"1": "s1", "2": "s2", "3": "s3"})
        get_rows = _rows_fn({"s1": 100, "s2": 300, "s3": 600})
        rows = compute_data_pipeline_cost_facts(
            period=PERIOD, period_ym=PERIOD_YM, in_scope_org_ids=ORGS,
            mapping_for_org=mapping, get_ingested_rows=get_rows,
            bill_state=BILL_COMPUTED,
        )
        assert {r.org_id for r in rows} == set(ORGS)
        by_org = {r.org_id: r for r in rows}
        assert all(r.state == "computed" for r in rows)
        assert by_org["1"].amount_usd == Decimal("100.00")
        assert by_org["2"].amount_usd == Decimal("300.00")
        assert by_org["3"].amount_usd == Decimal("600.00")
        assert by_org["1"].proxy_share == Decimal("0.100000")
        assert by_org["1"].method == "row-count-share"
        assert by_org["1"].proxy_metric == "row_count"
        assert not any(r.pool_degraded for r in rows)

    def test_amounts_sum_to_bill_total_no_pool_degradation(self):
        mapping = _mapping_for({"1": "s1", "2": "s2"})
        get_rows = _rows_fn({"s1": 33, "s2": 67})
        rows = compute_data_pipeline_cost_facts(
            period=PERIOD, period_ym=PERIOD_YM, in_scope_org_ids=["1", "2"],
            mapping_for_org=mapping, get_ingested_rows=get_rows,
            bill_state=("computed", Decimal("500.00")),
        )
        assert sum(r.amount_usd for r in rows) == Decimal("500.00")

    def test_all_measured_orgs_zero_rows_is_computed_zero_not_blocked(self):
        """A genuine all-zero pool (table exists, summed to 0 this period)
        is Computed at $0.00, never Blocked -- distinct from a table that
        doesn't exist at all (AC2)."""
        mapping = _mapping_for({"1": "s1", "2": "s2"})
        get_rows = _rows_fn({"s1": 0, "s2": 0})
        rows = compute_data_pipeline_cost_facts(
            period=PERIOD, period_ym=PERIOD_YM, in_scope_org_ids=["1", "2"],
            mapping_for_org=mapping, get_ingested_rows=get_rows,
            bill_state=("computed", Decimal("500.00")),
        )
        assert all(r.state == "computed" for r in rows)
        assert all(r.amount_usd == Decimal("0.00") for r in rows)

    def test_r5_excludes_orgs_65_and_780_from_numerator_and_denominator(self):
        mapping = _mapping_for({"1": "s1", "65": "s65", "780": "s780"})
        get_rows = _rows_fn({"s1": 100, "s65": 9999, "s780": 9999})
        rows = compute_data_pipeline_cost_facts(
            period=PERIOD, period_ym=PERIOD_YM, in_scope_org_ids=["1", "65", "780"],
            mapping_for_org=mapping, get_ingested_rows=get_rows,
            bill_state=("computed", Decimal("100.00")),
        )
        assert {r.org_id for r in rows} == {"1"}
        assert rows[0].amount_usd == Decimal("100.00")  # org 1 gets the WHOLE bill
        assert EXCLUDED_ORG_IDS == frozenset({"65", "780"})


# --------------------------------------------------------------------------
# AC2: an org whose warehouse schema lacks reporting_ingestion_runs (or has
# no verified schema at all) is Blocked, not counted as 0 rows -- denominator
# protection.
# --------------------------------------------------------------------------

class TestAC2DenominatorProtection:
    def test_missing_ingestion_table_blocks_org_and_excludes_from_denominator(self):
        mapping = _mapping_for({"1": "s1", "2": "s2"})
        get_rows = _rows_fn({"s1": 100}, absent_schemas={"s2"})
        rows = compute_data_pipeline_cost_facts(
            period=PERIOD, period_ym=PERIOD_YM, in_scope_org_ids=["1", "2"],
            mapping_for_org=mapping, get_ingested_rows=get_rows,
            bill_state=BILL_COMPUTED, pool_ruling=POOL_RULING_SHOW_BUT_FLAG,
        )
        by_org = {r.org_id: r for r in rows}
        assert by_org["2"].state == "blocked"
        assert by_org["2"].amount_usd is None
        assert "reporting_ingestion_runs does not exist" in by_org["2"].blocked_reason
        # Denominator-corruption regression: org 1 gets the WHOLE bill
        # (org 2 excluded, NOT folded in as a 0-row denominator entry).
        assert by_org["1"].state == "computed"
        assert by_org["1"].amount_usd == Decimal("1000.00")

    def test_org_with_no_org_warehouse_map_row_is_blocked_not_zero(self):
        """T4 AC2 gap: an in-scope org absent from org_warehouse_map
        entirely must never be silently treated as 0 rows."""
        mapping = _mapping_for({"1": "s1"})  # org "2" has no row at all
        get_rows = _rows_fn({"s1": 50})
        measured, blocked = resolve_org_row_counts(["1", "2"], PERIOD_YM, mapping, get_rows)
        assert measured == {"1": Decimal("50")}
        assert "2" in blocked
        assert "no org_warehouse_map entry" in blocked["2"]

    def test_org_with_verified_no_schema_is_blocked_not_zero(self):
        mapping = _mapping_for({"1": "s1", "2": None})  # T4 verified "no schema"
        get_rows = _rows_fn({"s1": 50})
        measured, blocked = resolve_org_row_counts(["1", "2"], PERIOD_YM, mapping, get_rows)
        assert measured == {"1": Decimal("50")}
        assert "2" in blocked
        assert "no warehouse schema" in blocked["2"]

    def test_ingestion_table_absent_is_the_real_t7_exception_type(self):
        """Regression guard: this module must catch the actual
        sonic_source_adapters.IngestionTableAbsent, not a locally redefined
        lookalike."""
        def _raises(schema_name, period_ym):
            raise IngestionTableAbsent(schema_name)

        measured, blocked = resolve_org_row_counts(
            ["1"], PERIOD_YM, _mapping_for({"1": "sX"}), _raises
        )
        assert measured == {}
        assert "1" in blocked


# --------------------------------------------------------------------------
# ADR-0036: pg_stat_user_tables activity-proxy fallback for case (c) orgs
# (schema exists but reporting_ingestion_runs is absent). Covers the 4 cases
# qa-engineer specified as the one gap in this ticket's otherwise-verified
# implementation.
# --------------------------------------------------------------------------

class TestADR0036ActivityProxyFallback:
    def test_fallback_not_invoked_when_warehouse_schema_is_none(self):
        """Case (b): mapping.warehouse_schema is None -- get_activity_proxy_rows
        must never be called (there is no schema to query activity against),
        and the org lands in the pre-existing 'no warehouse schema' blocked
        path exactly as before ADR-0036."""
        mapping = _mapping_for({"1": "s1", "2": None})

        def _boom(schema_name: str) -> int:
            raise AssertionError(
                "get_activity_proxy_rows must NOT be invoked for a verified "
                "no-schema org (case (b))"
            )

        get_rows = _rows_fn({"s1": 50})
        measured, blocked = resolve_org_row_counts(
            ["1", "2"], PERIOD_YM, mapping, get_rows,
            get_activity_proxy_rows=_boom,
        )
        assert measured == {"1": Decimal("50")}
        assert "2" in blocked
        assert "no warehouse schema" in blocked["2"]

    def test_fallback_invoked_and_substituted_on_ingestion_table_absent_with_positive_activity(self):
        """Case (c): schema exists but reporting_ingestion_runs is absent.
        get_activity_proxy_rows returns a positive pg_stat_user_tables
        activity sum (n_tup_ins+n_tup_upd+n_tup_del) -- that sum is
        substituted as the org's row-count-equivalent instead of exclusion,
        and the persisted cost_fact's proxy_metric reflects the substitution."""
        mapping = _mapping_for({"1": "s1", "2": "s2"})
        get_rows = _rows_fn({"s1": 100}, absent_schemas={"s2"})

        def _activity(schema_name: str) -> int:
            assert schema_name == "s2"
            return 42  # e.g. n_tup_ins=30 + n_tup_upd=10 + n_tup_del=2

        measured, blocked = resolve_org_row_counts(
            ["1", "2"], PERIOD_YM, mapping, get_rows,
            get_activity_proxy_rows=_activity,
        )
        assert measured == {"1": Decimal("100"), "2": Decimal("42")}
        assert blocked == {}

        rows = compute_data_pipeline_cost_facts(
            period=PERIOD, period_ym=PERIOD_YM, in_scope_org_ids=["1", "2"],
            mapping_for_org=mapping, get_ingested_rows=get_rows,
            bill_state=BILL_COMPUTED, get_activity_proxy_rows=_activity,
        )
        by_org = {r.org_id: r for r in rows}
        assert by_org["2"].state == "computed"
        assert by_org["2"].amount_usd is not None
        assert by_org["2"].proxy_metric == "activity_proxy_row_equivalent"
        # Hand-computed: total measured rows 100+42=142, org 2's share
        # 42/142 of the $1000.00 bill.
        expected_share = (Decimal("42") / Decimal("142")).quantize(Decimal("0.000001"))
        assert by_org["2"].proxy_share == expected_share

    def test_fallback_invoked_but_org_still_excluded_when_activity_sum_is_zero(self):
        """Case (c) with a zero activity-proxy sum: the fallback must NOT
        fabricate a nonzero signal -- the org stays excluded from the
        denominator, and the blocked reason text reflects the
        pg_stat_user_tables-shows-zero-activity wording (not the plain
        'reporting_ingestion_runs does not exist' wording used when no
        fallback is configured at all)."""
        mapping = _mapping_for({"1": "s1", "2": "s2"})
        get_rows = _rows_fn({"s1": 100}, absent_schemas={"s2"})

        def _activity(schema_name: str) -> int:
            assert schema_name == "s2"
            return 0

        measured, blocked = resolve_org_row_counts(
            ["1", "2"], PERIOD_YM, mapping, get_rows,
            get_activity_proxy_rows=_activity,
        )
        assert measured == {"1": Decimal("100")}
        assert "2" in blocked
        assert "2" not in measured  # never fabricated as a measured 0
        assert (
            "pg_stat_user_tables shows zero activity across every table"
            in blocked["2"]
        )

        rows = compute_data_pipeline_cost_facts(
            period=PERIOD, period_ym=PERIOD_YM, in_scope_org_ids=["1", "2"],
            mapping_for_org=mapping, get_ingested_rows=get_rows,
            bill_state=BILL_COMPUTED, get_activity_proxy_rows=_activity,
        )
        by_org = {r.org_id: r for r in rows}
        assert by_org["2"].state == "blocked"
        assert by_org["2"].amount_usd is None
        assert "pg_stat_user_tables shows zero activity" in by_org["2"].blocked_reason
        # Org 1, unaffected, gets the WHOLE bill -- org 2 excluded, not
        # folded in as a 0-row denominator entry.
        assert by_org["1"].state == "computed"
        assert by_org["1"].amount_usd == Decimal("1000.00")

    def test_proxy_metric_discriminates_activity_proxy_from_row_count(self):
        """A normal org measured via a genuine reporting_ingestion_runs read
        (no fallback involved at all -- get_activity_proxy_rows not even
        supplied) still gets proxy_metric="row_count" as before; the new
        field must not leak into the unaffected code path."""
        mapping = _mapping_for({"1": "s1", "2": "s2"})
        get_rows = _rows_fn({"s1": 100}, absent_schemas={"s2"})

        def _activity(schema_name: str) -> int:
            return 42

        rows = compute_data_pipeline_cost_facts(
            period=PERIOD, period_ym=PERIOD_YM, in_scope_org_ids=["1", "2"],
            mapping_for_org=mapping, get_ingested_rows=get_rows,
            bill_state=BILL_COMPUTED, get_activity_proxy_rows=_activity,
        )
        by_org = {r.org_id: r for r in rows}
        assert by_org["1"].proxy_metric == "row_count"
        assert by_org["2"].proxy_metric == "activity_proxy_row_equivalent"

        # And confirm omitting get_activity_proxy_rows entirely (the
        # pre-ADR-0036 call shape, still used by every other test in this
        # file) reproduces prior behavior: org 2 blocked, not measured.
        rows_no_fallback = compute_data_pipeline_cost_facts(
            period=PERIOD, period_ym=PERIOD_YM, in_scope_org_ids=["1", "2"],
            mapping_for_org=mapping, get_ingested_rows=get_rows,
            bill_state=BILL_COMPUTED,
        )
        by_org_no_fallback = {r.org_id: r for r in rows_no_fallback}
        assert by_org_no_fallback["1"].proxy_metric == "row_count"
        assert by_org_no_fallback["2"].state == "blocked"

    def test_activity_proxy_fallback_disabled_at_production_wiring_point(self, monkeypatch):
        """Correction ticket (2026-07-23): `resolve_org_row_counts` and
        `compute_data_pipeline_cost_facts` still support an injected
        `get_activity_proxy_rows` callable (the three tests above), but the
        SOLE production wiring point -- `compute_data_pipeline_for_period` --
        must never forward `sonic_db.get_activity_proxy_rows` even when the
        real `sonic_source_adapters.SonicDB` object exposes it. Confirms the
        5 previously-fallback-eligible orgs are back to full exclusion
        (pre-ADR-0036 behavior), and that the method is never even called."""
        import app.compute.data_pipeline as mod
        from app.persistence.org_warehouse_map import OrgWarehouseMapping

        monkeypatch.setattr(
            mod, "_bill_state_for", lambda conn, period: BILL_COMPUTED
        )
        monkeypatch.setattr(
            "app.persistence.org_warehouse_map.get_active_mapping",
            lambda conn, org_id: {
                1: OrgWarehouseMapping(org_id=1, warehouse_schema="s1", verified_by="qa"),
                2: OrgWarehouseMapping(org_id=2, warehouse_schema="s2", verified_by="qa"),
            }.get(org_id),
        )

        class _FakeSonicDBWithActivityProxy:
            """Mirrors the REAL `sonic_source_adapters.SonicDB` shape: exposes
            `get_activity_proxy_rows`. If the production wiring forwarded it,
            this would raise for org 2 (schema exists, ingestion table
            absent) instead of excluding it."""

            def get_ingested_rows(self, schema_name, period_ym):
                if schema_name == "s1":
                    return 100
                raise IngestionTableAbsent(schema_name)

            def get_activity_proxy_rows(self, schema_name):
                raise AssertionError(
                    "get_activity_proxy_rows must NOT be invoked via "
                    "compute_data_pipeline_for_period -- disabled at the "
                    "production wiring point pending a period-scoped signal"
                )

        rows = mod.compute_data_pipeline_for_period(
            conn=None, sonic_db=_FakeSonicDBWithActivityProxy(),
            period=PERIOD, in_scope_org_ids=["1", "2"],
        )
        by_org = {r.org_id: r for r in rows}
        assert by_org["1"].state == "computed"
        assert by_org["1"].amount_usd == Decimal("1000.00")
        assert by_org["2"].state == "blocked"
        assert by_org["2"].proxy_metric == "row_count"
        assert "reporting_ingestion_runs does not exist" in by_org["2"].blocked_reason


# --------------------------------------------------------------------------
# AC3: absent monthly pipeline total -> all affected orgs Blocked with
# reason (R6), not $0.
# --------------------------------------------------------------------------

class TestAC3AbsentMonthlyTotal:
    def test_blocked_bill_state_blocks_every_in_scope_org(self):
        mapping = _mapping_for({"1": "s1", "2": "s2"})
        get_rows = _rows_fn({"s1": 100, "s2": 200})
        rows = compute_data_pipeline_cost_facts(
            period=PERIOD, period_ym=PERIOD_YM, in_scope_org_ids=["1", "2"],
            mapping_for_org=mapping, get_ingested_rows=get_rows,
            bill_state=BLOCKED_NO_BILL,
        )
        assert {r.org_id for r in rows} == {"1", "2"}
        for r in rows:
            assert r.state == "blocked"
            assert r.amount_usd is None  # NEVER Decimal("0.00")
            assert r.blocked_reason == BLOCKED_NO_BILL[1]
        # Row-count sourcing (get_ingested_rows) must not even be consulted
        # for the amount when the bill itself is absent -- the module
        # short-circuits on AC3 before touching AC2's measurement.


# --------------------------------------------------------------------------
# AC4: denominator honesty follows the same T2 ruling as T10. T2/ADR-0004
# have NOT recorded a ruling (verified against tasks.md/ADR-0004 at
# implementation time); this module -- like T10 -- does not self-ratify that
# decision. It matches T10's precedent exactly: `pool_ruling` defaults to
# ADR-0004's architect-recommended "show_but_flag", and AC4 is verified
# against BOTH strategies since no single ruling exists yet to verify
# against (see module docstring's STATUS NOTE for why this is not a claim
# that AC4/T2 itself is resolved).
# --------------------------------------------------------------------------

class TestAC4DenominatorHonestyFollowsT10Precedent:
    def test_default_pool_ruling_matches_t10s_show_but_flag_default(self):
        from app.compute.storage_shared_infra import POOL_RULING_SHOW_BUT_FLAG as T10_DEFAULT
        assert POOL_RULING_SHOW_BUT_FLAG == T10_DEFAULT

    def test_non_degraded_pool_computes_cleanly_under_the_default_ruling(self):
        mapping = _mapping_for({"1": "s1", "2": "s2"})
        get_rows = _rows_fn({"s1": 40, "s2": 60})
        rows = compute_data_pipeline_cost_facts(
            period=PERIOD, period_ym=PERIOD_YM, in_scope_org_ids=["1", "2"],
            mapping_for_org=mapping, get_ingested_rows=get_rows,
            bill_state=BILL_COMPUTED,
        )
        assert all(r.state == "computed" and not r.pool_degraded for r in rows)

    def test_show_but_flag_is_the_default_and_computes_siblings_flagged_degraded(self):
        mapping = _mapping_for({"1": "s1", "2": "s2"})
        get_rows = _rows_fn({"s1": 100}, absent_schemas={"s2"})
        rows = compute_data_pipeline_cost_facts(
            period=PERIOD, period_ym=PERIOD_YM, in_scope_org_ids=["1", "2"],
            mapping_for_org=mapping, get_ingested_rows=get_rows,
            bill_state=BILL_COMPUTED,  # pool_ruling omitted -- exercises the default
        )
        by_org = {r.org_id: r for r in rows}
        assert by_org["2"].state == "blocked"
        assert by_org["1"].state == "computed"
        assert by_org["1"].amount_usd == Decimal("1000.00")
        assert by_org["1"].pool_degraded is True

    def test_show_but_flag_explicit_matches_default(self):
        mapping = _mapping_for({"1": "s1", "2": "s2"})
        get_rows = _rows_fn({"s1": 100}, absent_schemas={"s2"})
        rows = compute_data_pipeline_cost_facts(
            period=PERIOD, period_ym=PERIOD_YM, in_scope_org_ids=["1", "2"],
            mapping_for_org=mapping, get_ingested_rows=get_rows,
            bill_state=BILL_COMPUTED, pool_ruling=POOL_RULING_SHOW_BUT_FLAG,
        )
        by_org = {r.org_id: r for r in rows}
        assert by_org["1"].pool_degraded is True
        assert by_org["1"].amount_usd == Decimal("1000.00")

    def test_block_whole_pool_ruling_blocks_every_in_scope_org(self):
        mapping = _mapping_for({"1": "s1", "2": "s2"})
        get_rows = _rows_fn({"s1": 100}, absent_schemas={"s2"})
        rows = compute_data_pipeline_cost_facts(
            period=PERIOD, period_ym=PERIOD_YM, in_scope_org_ids=["1", "2"],
            mapping_for_org=mapping, get_ingested_rows=get_rows,
            bill_state=BILL_COMPUTED, pool_ruling=POOL_RULING_BLOCK_WHOLE_POOL,
        )
        assert {r.org_id for r in rows} == {"1", "2"}
        assert all(r.state == "blocked" for r in rows)
        assert all(r.amount_usd is None for r in rows)
        assert all("block-whole-pool ruling" in r.blocked_reason for r in rows)

    def test_invalid_pool_ruling_value_rejected(self):
        mapping = _mapping_for({"1": "s1", "2": "s2"})
        get_rows = _rows_fn({"s1": 100}, absent_schemas={"s2"})
        with pytest.raises(ValueError):
            compute_data_pipeline_cost_facts(
                period=PERIOD, period_ym=PERIOD_YM, in_scope_org_ids=["1", "2"],
                mapping_for_org=mapping, get_ingested_rows=get_rows,
                bill_state=BILL_COMPUTED, pool_ruling="not-a-real-ruling",
            )


# --------------------------------------------------------------------------
# AC3 (specs/002-azure-live-cost-source/tasks.md; plan.md C4; ADR-0030):
# accept an injected per-bucket BucketBillState in place of the manual
# `_bill_state_for` path; extend `pool_degraded` to an Azure-sourced
# numerator-degraded bucket; a blocked BucketBillState blocks the bucket in
# isolation; the manual path remains callable (DG-AZ-OVERRIDE).
# --------------------------------------------------------------------------

class TestAC3InjectedBucketBillState:
    """Criterion 1: `compute_data_pipeline_cost_facts` (and the top-level
    `compute_data_pipeline_for_period`) accepts an injected `BucketBillState`
    in place of the manual 2-tuple, with IDENTICAL org-level output to the
    manual-equivalent 2-tuple -- the per-org proxy math (row-count-share)
    itself is untouched by the shape change."""

    def test_manual_equivalent_bucket_bill_state_matches_tuple_output_exactly(self):
        mapping = _mapping_for({"1": "s1", "2": "s2", "3": "s3"})
        get_rows = _rows_fn({"s1": 100, "s2": 300, "s3": 600})

        manual_rows = compute_data_pipeline_cost_facts(
            period=PERIOD, period_ym=PERIOD_YM, in_scope_org_ids=ORGS,
            mapping_for_org=mapping, get_ingested_rows=get_rows, bill_state=BILL_COMPUTED,
        )
        injected_rows = compute_data_pipeline_cost_facts(
            period=PERIOD, period_ym=PERIOD_YM, in_scope_org_ids=ORGS,
            mapping_for_org=mapping, get_ingested_rows=get_rows,
            bill_state=BucketBillState.from_manual(BILL_COMPUTED),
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
        mapping = _mapping_for({"1": "s1", "2": "s2"})
        get_rows = _rows_fn({"s1": 100, "s2": 200})
        manual_rows = compute_data_pipeline_cost_facts(
            period=PERIOD, period_ym=PERIOD_YM, in_scope_org_ids=["1", "2"],
            mapping_for_org=mapping, get_ingested_rows=get_rows, bill_state=BLOCKED_NO_BILL,
        )
        injected_rows = compute_data_pipeline_cost_facts(
            period=PERIOD, period_ym=PERIOD_YM, in_scope_org_ids=["1", "2"],
            mapping_for_org=mapping, get_ingested_rows=get_rows,
            bill_state=BucketBillState.from_manual(BLOCKED_NO_BILL),
        )
        key = lambda r: (r.org_id, r.state, r.amount_usd, r.blocked_reason)  # noqa: E731
        assert {key(r) for r in manual_rows} == {key(r) for r in injected_rows}

    def test_top_level_entry_point_uses_injected_pipeline_bill_state_not_manual_path(self, monkeypatch):
        """`pipeline_bill_state=`, when supplied, is used IN PLACE OF the internal manual
        `_bill_state_for` -- the manual lookup is never even reached."""
        import app.compute.data_pipeline as mod
        import app.persistence.org_warehouse_map as owm_mod

        def _boom(*a, **k):
            raise AssertionError("manual _bill_state_for must not be consulted when injected")

        monkeypatch.setattr(mod, "_bill_state_for", _boom)
        monkeypatch.setattr(
            owm_mod, "get_active_mapping",
            lambda conn, org_id: {1: _FakeMapping("s1"), 2: _FakeMapping("s2")}.get(org_id),
        )

        class _FakeSonicDB:
            def get_ingested_rows(self, schema_name, period_ym):
                return {"s1": 100, "s2": 300}[schema_name]

        rows = mod.compute_data_pipeline_for_period(
            conn=None, sonic_db=_FakeSonicDB(), period=PERIOD, in_scope_org_ids=["1", "2"],
            pipeline_bill_state=BucketBillState.from_manual(BILL_COMPUTED),
        )
        by_org = {r.org_id: r for r in rows}
        # Identical org-level output to what the manual path would have produced for the same
        # numbers (BILL_COMPUTED is the manual path's own module fixture).
        assert by_org["1"].amount_usd == Decimal("250.00")  # 100/400 * 1000
        assert by_org["2"].amount_usd == Decimal("750.00")  # 300/400 * 1000


class TestAC3PoolDegradedExtendsToAzureNumerator:
    """Criterion 2 (R5; ADR-0030 s.3): a fully-measurable denominator with a degraded Azure
    numerator still flags every in-scope org's computed cell `pool_degraded=True`, even though
    no org's denominator was unmeasurable."""

    def test_fully_measurable_denominator_plus_degraded_numerator_still_flags_pool_degraded(self):
        # Every org is measurable -- no unmeasurable/absent-table entries at all, so the
        # pre-existing ADR-0004/0009 DENOMINATOR trigger is entirely absent here.
        mapping = _mapping_for({"1": "s1", "2": "s2"})
        get_rows = _rows_fn({"s1": 100, "s2": 300})
        degraded_bill_state = BucketBillState(
            outcome="computed", amount_usd=Decimal("1000.00"), numerator_degraded=True,
            excluded_line_count=1, note="1 unavailable Azure resource line excluded (Databricks) ...",
        )
        rows = compute_data_pipeline_cost_facts(
            period=PERIOD, period_ym=PERIOD_YM, in_scope_org_ids=["1", "2"],
            mapping_for_org=mapping, get_ingested_rows=get_rows, bill_state=degraded_bill_state,
        )

        assert all(r.state == "computed" for r in rows)  # nobody blocked -- denominator is fine
        assert all(r.pool_degraded is True for r in rows), (
            "R5/ADR-0030 s.3: an incomplete Azure numerator must flag pool_degraded=true for "
            "EVERY in-scope org's computed cell, even when no org's denominator was unmeasurable"
        )
        by_org = {r.org_id: r for r in rows}
        assert by_org["1"].amount_usd == Decimal("250.00")  # 100/400 * 1000, unchanged by the flag
        assert by_org["2"].amount_usd == Decimal("750.00")

    def test_non_degraded_numerator_with_measurable_denominator_stays_undegraded(self):
        """Control: a non-degraded BucketBillState over the identical measurable denominator
        does NOT flag pool_degraded -- isolates the numerator trigger from any other effect."""
        mapping = _mapping_for({"1": "s1", "2": "s2"})
        get_rows = _rows_fn({"s1": 100, "s2": 300})
        clean_bill_state = BucketBillState(
            outcome="computed", amount_usd=Decimal("1000.00"), numerator_degraded=False,
            excluded_line_count=0, note=None,
        )
        rows = compute_data_pipeline_cost_facts(
            period=PERIOD, period_ym=PERIOD_YM, in_scope_org_ids=["1", "2"],
            mapping_for_org=mapping, get_ingested_rows=get_rows, bill_state=clean_bill_state,
        )
        assert all(r.pool_degraded is False for r in rows)

    def test_numerator_degraded_and_denominator_unmeasurable_both_set_the_flag_independently(self):
        """Either condition alone sets the flag (an 'or', not a replacement) -- also true when
        BOTH the numerator and the denominator are degraded simultaneously (here: org 2's
        ingestion table is absent, on top of a degraded Azure numerator)."""
        mapping = _mapping_for({"1": "s1", "2": "s2"})
        get_rows = _rows_fn({"s1": 100}, absent_schemas={"s2"})
        degraded_bill_state = BucketBillState(
            outcome="computed", amount_usd=Decimal("1000.00"), numerator_degraded=True,
            excluded_line_count=1, note="1 line excluded",
        )
        rows = compute_data_pipeline_cost_facts(
            period=PERIOD, period_ym=PERIOD_YM, in_scope_org_ids=["1", "2"],
            mapping_for_org=mapping, get_ingested_rows=get_rows, bill_state=degraded_bill_state,
        )
        by_org = {r.org_id: r for r in rows}
        assert by_org["2"].state == "blocked"
        assert by_org["1"].state == "computed"
        assert by_org["1"].pool_degraded is True


class TestAC3BlockedBucketBillStateIsolatedPerBucket:
    """Criterion 3 (R7): a blocked BucketBillState (Azure creds/API failure) blocks every
    in-scope org's cell for THIS bucket with the stated reason, and does not affect any other
    category's computation."""

    def test_blocked_bucket_bill_state_blocks_every_org_with_stated_reason(self):
        mapping = _mapping_for({"1": "s1", "2": "s2"})
        get_rows = _rows_fn({"s1": 100, "s2": 300})
        blocked_state = BucketBillState(
            outcome="blocked", amount_usd=None, numerator_degraded=False,
            excluded_line_count=0, note="AZURE_SUBSCRIPTION_ID not set -- credentials missing",
        )
        rows = compute_data_pipeline_cost_facts(
            period=PERIOD, period_ym=PERIOD_YM, in_scope_org_ids=["1", "2"],
            mapping_for_org=mapping, get_ingested_rows=get_rows, bill_state=blocked_state,
        )
        assert all(r.state == "blocked" for r in rows)
        assert all(r.amount_usd is None for r in rows)
        assert all(
            r.blocked_reason == "AZURE_SUBSCRIPTION_ID not set -- credentials missing" for r in rows
        )
        assert all(r.pool_degraded is False for r in rows)  # blocked, not degraded-and-shown

    def test_blocked_data_pipeline_bucket_does_not_affect_other_categories(self):
        """R7 isolation, proven cross-module: a blocked `data_pipeline` BucketBillState has
        zero effect on the entirely independent `infra_storage`/`infra_shared` computation (a
        different module, different bill_state instances, both injected independently)."""
        from app.compute.storage_shared_infra import compute_storage_slice

        mapping = _mapping_for({"1": "s1", "2": "s2"})
        get_rows = _rows_fn({"s1": 100, "s2": 300})
        blocked_pipeline_state = BucketBillState(
            outcome="blocked", amount_usd=None, numerator_degraded=False,
            excluded_line_count=0, note="Azure API failure for data_pipeline this run",
        )
        pipeline_rows = compute_data_pipeline_cost_facts(
            period=PERIOD, period_ym=PERIOD_YM, in_scope_org_ids=["1", "2"],
            mapping_for_org=mapping, get_ingested_rows=get_rows, bill_state=blocked_pipeline_state,
        )
        assert all(r.state == "blocked" for r in pipeline_rows)

        storage_metric = {"1": Decimal("100"), "2": Decimal("300")}
        storage_rows = compute_storage_slice(
            PERIOD, ["1", "2"], storage_metric, {}, ("computed", Decimal("500.00")),
        )
        assert all(r.state == "computed" for r in storage_rows)
        assert {r.amount_usd for r in storage_rows} == {Decimal("125.00"), Decimal("375.00")}


class TestAC3ManualPathRetainedButUnwired:
    """Criterion 4 (DG-AZ-OVERRIDE): the manual `_bill_state_for` path is retained, still
    directly callable, and is still the fallback whenever no BucketBillState is injected -- it
    is not deleted, just no longer the only source for data_pipeline."""

    def test_bill_state_for_is_still_directly_callable(self):
        from app.compute.data_pipeline import _bill_state_for
        assert callable(_bill_state_for)

    def test_omitting_injected_bill_state_falls_back_to_manual_bill_state_for(self, monkeypatch):
        """When `pipeline_bill_state` is NOT supplied (the default, `None`), the manual
        `_bill_state_for` path is still consulted -- proving the manual mechanism is
        retained-but-unwired, not deleted, and remains the default when nothing is injected."""
        import app.compute.data_pipeline as mod
        import app.persistence.org_warehouse_map as owm_mod

        calls = []

        def _fake_bill_state_for(conn, period):
            calls.append(period)
            return ("computed", Decimal("1000.00"))

        monkeypatch.setattr(mod, "_bill_state_for", _fake_bill_state_for)
        monkeypatch.setattr(
            owm_mod, "get_active_mapping",
            lambda conn, org_id: {1: _FakeMapping("s1"), 2: _FakeMapping("s2")}.get(org_id),
        )

        class _FakeSonicDB:
            def get_ingested_rows(self, schema_name, period_ym):
                return {"s1": 100, "s2": 300}[schema_name]

        rows = mod.compute_data_pipeline_for_period(
            conn=None, sonic_db=_FakeSonicDB(), period=PERIOD, in_scope_org_ids=["1", "2"],
        )
        assert calls == [PERIOD], (
            "manual _bill_state_for must still be consulted when no BucketBillState is injected"
        )
        by_org = {r.org_id: r for r in rows}
        assert by_org["1"].amount_usd == Decimal("250.00")


# --------------------------------------------------------------------------
# CHECK-constraint mirror -- regression guard against a malformed row ever
# being constructed (defense-in-depth alongside the real DB CHECK).
# --------------------------------------------------------------------------

class TestDataclassInvariant:
    def test_blocked_with_amount_rejected(self):
        with pytest.raises(ValueError):
            DataPipelineCostFact(
                org_id="1", period=PERIOD, state="blocked", amount_usd=Decimal("5.00"),
                method=None, proxy_metric="row_count", proxy_share=None,
                blocked_reason="x", pool_degraded=False, run_id=None, computed_at="now",
            )

    def test_computed_without_amount_rejected(self):
        with pytest.raises(ValueError):
            DataPipelineCostFact(
                org_id="1", period=PERIOD, state="computed", amount_usd=None,
                method="row-count-share", proxy_metric="row_count", proxy_share=Decimal("0.5"),
                blocked_reason=None, pool_degraded=False, run_id=None, computed_at="now",
            )


# --------------------------------------------------------------------------
# Persistence (requires a real Postgres instance -- see module docstring).
# --------------------------------------------------------------------------

import os  # noqa: E402

from app.db.migrate import run_migrations  # noqa: E402

APP_DATABASE_URL = os.environ.get("APP_DATABASE_URL")


@pytest.fixture()
def db_conn():
    run_migrations(dsn=APP_DATABASE_URL)
    conn = psycopg2.connect(APP_DATABASE_URL)
    with conn.cursor() as cur:
        cur.execute("TRUNCATE cost_fact, job_run, manual_bill_total, org_warehouse_map RESTART IDENTITY CASCADE")
    conn.commit()
    yield conn
    conn.close()


# C7 AC3 (RK-DUP-UPSERT): `upsert_data_pipeline_cost_facts` was dead code
# (this module's real entry point, `compute_data_pipeline_for_period`, only
# ever RETURNS `DataPipelineCostFact`s -- see that function's own docstring)
# and has been removed. The real production path converts
# `DataPipelineCostFact` -> `app.persistence.records.CostFactRecord` and
# persists through the CENTRAL, sole writer
# `app.persistence.cost_fact.upsert_cost_facts`
# (`app.compute.orchestrator._data_pipeline_cell_producer` does the identical
# conversion). The two tests below now exercise that exact real path instead
# of the removed bespoke writer, preserving the same round-trip/idempotency
# coverage against the sole-writer boundary.

def _to_cost_fact_record(f: DataPipelineCostFact):
    from app.persistence.records import CostFactRecord

    return CostFactRecord(
        org_id=int(f.org_id), cost_type=f.cost_type, period=f.period, state=f.state,
        amount_usd=f.amount_usd, method=f.method, proxy_metric=f.proxy_metric,
        proxy_share=f.proxy_share, blocked_reason=f.blocked_reason,
        pool_degraded=f.pool_degraded,
    )


@requires_db
def test_persist_computed_and_blocked_facts_round_trip(db_conn):
    from app.persistence.cost_fact import upsert_cost_facts

    with db_conn.cursor() as cur:
        cur.execute(
            "INSERT INTO job_run (trigger, period, status) VALUES ('manual', '2026-07-01', 'running') RETURNING id"
        )
        (run_id,) = cur.fetchone()
    db_conn.commit()

    facts = [
        DataPipelineCostFact(
            org_id="1", period=PERIOD, state="computed", amount_usd=Decimal("100.00"),
            method="row-count-share", proxy_metric="row_count", proxy_share=Decimal("0.5"),
            blocked_reason=None, pool_degraded=False, run_id=run_id, computed_at="now",
        ),
        DataPipelineCostFact(
            org_id="2", period=PERIOD, state="blocked", amount_usd=None,
            method=None, proxy_metric="row_count", proxy_share=None,
            blocked_reason="s2.reporting_ingestion_runs does not exist", pool_degraded=False,
            run_id=run_id, computed_at="now",
        ),
    ]
    upsert_cost_facts(db_conn, run_id, [_to_cost_fact_record(f) for f in facts])
    db_conn.commit()

    with db_conn.cursor() as cur:
        cur.execute(
            "SELECT org_id, state, amount_usd, blocked_reason FROM cost_fact "
            "WHERE cost_type='data_pipeline' ORDER BY org_id"
        )
        rows = cur.fetchall()
    assert rows == [
        (1, "computed", Decimal("100.00"), None),
        (2, "blocked", None, "s2.reporting_ingestion_runs does not exist"),
    ]


@requires_db
def test_persist_is_idempotent_upsert_not_duplicate(db_conn):
    from app.persistence.cost_fact import upsert_cost_facts

    with db_conn.cursor() as cur:
        cur.execute(
            "INSERT INTO job_run (trigger, period, status) VALUES ('manual', '2026-07-01', 'running') RETURNING id"
        )
        (run_id,) = cur.fetchone()
    db_conn.commit()

    fact_v1 = DataPipelineCostFact(
        org_id="1", period=PERIOD, state="computed", amount_usd=Decimal("10.00"),
        method="row-count-share", proxy_metric="row_count", proxy_share=Decimal("0.1"),
        blocked_reason=None, pool_degraded=False, run_id=run_id, computed_at="now",
    )
    fact_v2 = DataPipelineCostFact(
        org_id="1", period=PERIOD, state="computed", amount_usd=Decimal("25.00"),
        method="row-count-share", proxy_metric="row_count", proxy_share=Decimal("0.25"),
        blocked_reason=None, pool_degraded=False, run_id=run_id, computed_at="now",
    )
    stats_1 = upsert_cost_facts(db_conn, run_id, [_to_cost_fact_record(fact_v1)])
    db_conn.commit()
    stats_2 = upsert_cost_facts(db_conn, run_id, [_to_cost_fact_record(fact_v2)])
    db_conn.commit()
    assert stats_1["inserted"] == 1 and stats_1["updated"] == 0
    assert stats_2["inserted"] == 0 and stats_2["updated"] == 1, "xmax=0 proof: second write is an update"

    with db_conn.cursor() as cur:
        cur.execute(
            "SELECT count(*), max(amount_usd) FROM cost_fact WHERE cost_type='data_pipeline' AND org_id=1"
        )
        count, amount = cur.fetchone()
    assert count == 1, "re-running a period must update in place, not duplicate (R3)"
    assert amount == Decimal("25.00")


@requires_db
def test_integration_compute_against_real_manual_bill_gate_blocks_when_absent(db_conn):
    """T14 integration: compute_data_pipeline_cost_facts against a REAL
    resolve_category_total call (no manual_bill_total row inserted) blocks
    every in-scope org -- proves the AC3 wiring, not just a fake."""
    from app.compute.manual_totals import resolve_category_total

    bill_state = resolve_category_total(db_conn, "data_pipeline", None, PERIOD)
    assert bill_state[0] == "blocked"

    mapping = _mapping_for({"1": "s1", "2": "s2"})
    get_rows = _rows_fn({"s1": 100, "s2": 200})
    rows = compute_data_pipeline_cost_facts(
        period=PERIOD, period_ym=PERIOD_YM, in_scope_org_ids=["1", "2"],
        mapping_for_org=mapping, get_ingested_rows=get_rows, bill_state=bill_state,
    )
    assert all(r.state == "blocked" for r in rows)
    assert all(r.amount_usd is None for r in rows)


@requires_db
def test_integration_compute_data_pipeline_for_period_wires_t4_and_t14(db_conn):
    """Exercises `compute_data_pipeline_for_period` end-to-end against REAL
    org_warehouse_map (T4) and manual_bill_total (T14) rows -- not fakes --
    closing the gap that the rest of this file only exercises
    `compute_data_pipeline_cost_facts` with injected fakes directly. Only
    `get_ingested_rows` (T7, a live-Sonic call) is faked, since no live
    Sonic connection is available in this test environment."""
    from app.compute.data_pipeline import compute_data_pipeline_for_period
    from app.persistence.org_warehouse_map import OrgWarehouseMapping, upsert_org_warehouse_mapping

    upsert_org_warehouse_mapping(
        db_conn, OrgWarehouseMapping(org_id=1, warehouse_schema="s1", verified_by="qa")
    )
    upsert_org_warehouse_mapping(
        db_conn, OrgWarehouseMapping(org_id=2, warehouse_schema=None, verified_by="qa")
    )  # T4-verified "no warehouse schema" state
    with db_conn.cursor() as cur:
        cur.execute(
            "INSERT INTO manual_bill_total (cost_type, vendor_slice, period, amount_usd, entered_by, source) "
            "VALUES ('data_pipeline', NULL, %s, %s, 'qa', 'manual-test')",
            (PERIOD, Decimal("500.00")),
        )
    db_conn.commit()

    class _FakeSonicDB:
        def get_ingested_rows(self, schema_name, period_ym):
            assert schema_name == "s1" and period_ym == PERIOD_YM
            return 100

    rows = compute_data_pipeline_for_period(db_conn, _FakeSonicDB(), PERIOD, ["1", "2"])
    by_org = {r.org_id: r for r in rows}
    assert by_org["1"].state == "computed"
    assert by_org["1"].amount_usd == Decimal("500.00")  # org 2 excluded, org 1 gets the whole bill
    assert by_org["1"].pool_degraded is True  # show-but-flag default
    assert by_org["2"].state == "blocked"
    assert "no warehouse schema" in by_org["2"].blocked_reason


@requires_db
def test_cost_fact_check_constraint_rejects_blocked_with_amount(db_conn):
    """Regression guard on the shared cost_fact CHECK (T5 AC2): a raw INSERT
    that bypasses the compute layer entirely must still be rejected."""
    with db_conn.cursor() as cur:
        cur.execute(
            "INSERT INTO job_run (trigger, period, status) VALUES ('manual', '2026-07-01', 'running') RETURNING id"
        )
        (run_id,) = cur.fetchone()
    db_conn.commit()

    with pytest.raises(psycopg2.errors.CheckViolation):
        with db_conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO cost_fact (org_id, cost_type, vendor_slice, period, state, amount_usd, run_id)
                VALUES (1, 'data_pipeline', NULL, '2026-07-01', 'blocked', 5.00, %s)
                """,
                (run_id,),
            )
    db_conn.rollback()
