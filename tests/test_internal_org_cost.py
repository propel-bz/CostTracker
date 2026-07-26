"""Org 65/780 own INFORMATIONAL cost figures -- app.compute.internal_org_cost.

Verifies:
  1. Additive/informational design (a), NOT (b): every customer-facing
     denominator/amount is bit-for-bit unaffected by computing informational
     figures alongside them (llm's `compute_informational=True` path is the
     sharpest test of this, since it shares the most machinery).
  2. Each category's informational figure = real_bill * (org's own proxy
     metric / (existing customer denominator + org's own proxy metric)) --
     the extended-rate formula this ticket's own instructions specify.
  3. `internal_org_cost_fact` persistence: org_id is constrained to {65, 780}
     and the computed-XOR-blocked invariant holds, mirroring `cost_fact`'s
     own discipline.
  4. Idempotent upsert against a real, disposable Postgres instance, and that
     writing informational rows never touches `cost_fact` at all (grep-level
     guarantee: this module never imports `app.persistence.cost_fact`).
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Optional

import psycopg2
import pytest

from app.compute.azure_infra_cost import BucketBillState
from app.compute.internal_org_cost import (
    compute_data_pipeline_informational_records,
    compute_storage_shared_infra_informational_records,
    compute_vendor_saas_informational_records,
    llm_informational_records_from_result,
)
from app.compute.llm_cost import (
    METHOD_ADMIN_TOTAL_TIMES_LANGFUSE_SHARE,
    METHOD_ADMIN_TOTAL_TIMES_LANGFUSE_SHARE_INFORMATIONAL,
    compute_llm_cost_facts,
)
from app.compute.langfuse_vendor_share import LangfuseDayVendorShare
from app.persistence.internal_org_cost_fact import (
    InternalOrgCostFactRecord,
    InternalOrgCostFactValidationError,
    upsert_internal_org_cost_facts,
)
from tests.conftest import requires_db

PERIOD = date(2026, 7, 1)
PERIOD_YM = "2026-07"
DAY = date(2026, 7, 20)


# --------------------------------------------------------------------------
# llm -- shares the exact machinery test_llm_cost.py's R18 tests exercise,
# so this is the sharpest test that customer-facing rows never change.
# --------------------------------------------------------------------------

@dataclass(frozen=True)
class _FakeVendorDayReport:
    vendor: str
    total_usd: Decimal
    by_model: tuple = ()


def _vendor_fns(anthropic_report=None, openai_report=None):
    def _anthropic(period):
        if anthropic_report is None:
            raise RuntimeError("no report configured")
        return anthropic_report

    def _openai(period):
        if openai_report is None:
            raise RuntimeError("no report configured")
        return openai_report

    return {"anthropic": _anthropic, "openai": _openai}


class _FakeLangfuseVendorShare:
    def __init__(self, share):
        self._share = share

    def day_session_vendor_costs(self, period):
        return self._share


def _by_vendor(anthropic=None, openai=None):
    return {"anthropic": anthropic or {}, "openai": openai or {}}


class TestLLMInformational:
    def test_customer_facing_facts_identical_with_and_without_informational_flag(self):
        anthropic_report = _FakeVendorDayReport("anthropic", Decimal("100.00"))
        share = LangfuseDayVendorShare(
            day=DAY, session_costs_by_vendor=_by_vendor(anthropic={"s1": 10.0, "s65": 5.0}),
        )
        kwargs = dict(
            in_scope_org_ids=["1"],
            period=DAY,
            run_id=1,
            vendor_day_report_fns=_vendor_fns(anthropic_report=anthropic_report),
            langfuse_vendor_share=_FakeLangfuseVendorShare(share),
            session_org_resolver=lambda ids: {"s1": "1", "s65": "65"},
        )
        without = compute_llm_cost_facts(**kwargs)
        withinfo = compute_llm_cost_facts(**kwargs, compute_informational=True)

        assert without.cost_facts == withinfo.cost_facts
        assert without.unattributed == withinfo.unattributed
        assert without.informational_facts == []
        assert {f.org_id for f in withinfo.informational_facts} == {"65", "780"}
        # org 65/780 never appear in the customer-facing rows either way (R18).
        assert {f.org_id for f in withinfo.cost_facts} == {"1"}

    def test_informational_amount_uses_extended_denominator_not_customer_denominator(self):
        """customer denom = 10 (org 1's session cost); org 65's own session
        cost = 5. Customer org 1 still gets 100% of the real total (denom
        unchanged). org 65's informational share = 5 / (10 + 5) = 1/3."""
        anthropic_report = _FakeVendorDayReport("anthropic", Decimal("300.00"))
        share = LangfuseDayVendorShare(
            day=DAY, session_costs_by_vendor=_by_vendor(anthropic={"s1": 10.0, "s65": 5.0}),
        )
        result = compute_llm_cost_facts(
            in_scope_org_ids=["1"], period=DAY, run_id=1,
            vendor_day_report_fns=_vendor_fns(anthropic_report=anthropic_report),
            langfuse_vendor_share=_FakeLangfuseVendorShare(share),
            session_org_resolver=lambda ids: {"s1": "1", "s65": "65"},
            compute_informational=True,
        )
        customer_fact = next(f for f in result.cost_facts if f.vendor == "anthropic")
        assert customer_fact.org_id == "1"
        assert customer_fact.amount_usd == Decimal("300.00")  # unaffected -- 100% of real total
        assert customer_fact.method == METHOD_ADMIN_TOTAL_TIMES_LANGFUSE_SHARE

        org65_fact = next(
            f for f in result.informational_facts if f.org_id == "65" and f.vendor == "anthropic"
        )
        assert org65_fact.amount_usd == Decimal("100.00")  # 300 * (5/15)
        assert org65_fact.method == METHOD_ADMIN_TOTAL_TIMES_LANGFUSE_SHARE_INFORMATIONAL
        org780_fact = next(
            f for f in result.informational_facts if f.org_id == "780" and f.vendor == "anthropic"
        )
        assert org780_fact.amount_usd == Decimal("0.00")  # no session cost for org 780

        # NOT expected to reconcile to the real total -- explicitly additive.
        assert customer_fact.amount_usd + org65_fact.amount_usd > anthropic_report.total_usd

    def test_llm_informational_records_from_result_converts_cleanly(self):
        anthropic_report = _FakeVendorDayReport("anthropic", Decimal("100.00"))
        share = LangfuseDayVendorShare(
            day=DAY, session_costs_by_vendor=_by_vendor(anthropic={"s1": 10.0, "s65": 5.0}),
        )
        result = compute_llm_cost_facts(
            in_scope_org_ids=["1"], period=DAY, run_id=7,
            vendor_day_report_fns=_vendor_fns(anthropic_report=anthropic_report),
            langfuse_vendor_share=_FakeLangfuseVendorShare(share),
            session_org_resolver=lambda ids: {"s1": "1", "s65": "65"},
            compute_informational=True,
        )
        records = llm_informational_records_from_result(result)
        assert all(isinstance(r, InternalOrgCostFactRecord) for r in records)
        assert all(r.cost_type == "llm" for r in records)
        assert all(r.org_id in (65, 780) for r in records)

    def test_blocked_vendor_blocks_informational_too_with_same_reason(self):
        result = compute_llm_cost_facts(
            in_scope_org_ids=["1"], period=DAY, run_id=1,
            vendor_day_report_fns=_vendor_fns(anthropic_report=None),
            langfuse_vendor_share=_FakeLangfuseVendorShare(
                LangfuseDayVendorShare(day=DAY, session_costs_by_vendor=_by_vendor())
            ),
            session_org_resolver=lambda ids: {},
            compute_informational=True,
        )
        customer_blocked = [f for f in result.cost_facts if f.vendor == "anthropic"]
        info_blocked = [f for f in result.informational_facts if f.vendor == "anthropic"]
        assert all(f.state == "blocked" for f in customer_blocked)
        assert all(f.state == "blocked" for f in info_blocked)
        assert {f.blocked_reason for f in customer_blocked} == {f.blocked_reason for f in info_blocked}


# --------------------------------------------------------------------------
# storage/shared-infra
# --------------------------------------------------------------------------

class TestStorageSharedInfraInformational:
    def test_extended_denominator_and_blocked_bill(self, monkeypatch):
        import app.compute.internal_org_cost as mod

        def _fake_resolve_storage_metric(conn, sonic_db, org_ids, apply_r5_exclusion=True):
            assert apply_r5_exclusion is False
            return ({"65": Decimal("100"), "780": Decimal("0")}, {})

        monkeypatch.setattr(
            "app.compute.storage_shared_infra.resolve_storage_metric", _fake_resolve_storage_metric
        )

        records = compute_storage_shared_infra_informational_records(
            conn=None, sonic_db=None, period=PERIOD,
            customer_metric_by_org={"1": Decimal("300")},  # customer total = 300
            storage_bill_state=("computed", Decimal("400.00")),
            shared_bill_state=("blocked", "no manual_bill_total entered"),
            run_id=1,
        )
        by_type_org = {(r.cost_type, r.org_id): r for r in records}

        # extended_total = 300 + 100 + 0 = 400; org 65 share = 100/400 = 0.25
        storage_65 = by_type_org[("infra_storage", 65)]
        assert storage_65.state == "computed"
        assert storage_65.amount_usd == Decimal("100.00")  # 400 * 0.25
        storage_780 = by_type_org[("infra_storage", 780)]
        assert storage_780.amount_usd == Decimal("0.00")

        shared_65 = by_type_org[("infra_shared", 65)]
        assert shared_65.state == "blocked"
        assert shared_65.blocked_reason == "no manual_bill_total entered"

    def test_unmeasurable_informational_org_is_blocked_not_zero(self, monkeypatch):
        def _fake_resolve_storage_metric(conn, sonic_db, org_ids, apply_r5_exclusion=True):
            return ({"780": Decimal("50")}, {"65": "org 65 has no active org_warehouse_map row"})

        monkeypatch.setattr(
            "app.compute.storage_shared_infra.resolve_storage_metric", _fake_resolve_storage_metric
        )
        records = compute_storage_shared_infra_informational_records(
            conn=None, sonic_db=None, period=PERIOD,
            customer_metric_by_org={"1": Decimal("100")},
            storage_bill_state=("computed", Decimal("100.00")),
            shared_bill_state=("computed", Decimal("50.00")),
            run_id=1,
        )
        org65_rows = [r for r in records if r.org_id == 65]
        assert all(r.state == "blocked" for r in org65_rows)
        assert all("org_warehouse_map" in r.blocked_reason for r in org65_rows)


# --------------------------------------------------------------------------
# data_pipeline
# --------------------------------------------------------------------------

class TestDataPipelineInformational:
    def test_extended_denominator(self, monkeypatch):
        def _fake_resolve_org_row_counts(org_ids, period_ym, mapping_for_org, get_ingested_rows,
                                          apply_r5_exclusion=True):
            assert apply_r5_exclusion is False
            return ({"65": Decimal("50")}, {"780": "no org_warehouse_map entry"})

        monkeypatch.setattr(
            "app.compute.data_pipeline.resolve_org_row_counts", _fake_resolve_org_row_counts
        )

        class _FakeSonicDB:
            def get_ingested_rows(self, schema, period_ym):
                raise AssertionError("should not be called -- resolve_org_row_counts is monkeypatched")

        records = compute_data_pipeline_informational_records(
            conn=None, sonic_db=_FakeSonicDB(), period=PERIOD, period_ym=PERIOD_YM,
            customer_measured={"1": Decimal("150")},
            bill_state=("computed", Decimal("200.00")),
            run_id=1,
        )
        by_org = {r.org_id: r for r in records}
        # extended total = 150 + 50 = 200; org65 share = 50/200 = 0.25 -> $50.00
        assert by_org[65].state == "computed"
        assert by_org[65].amount_usd == Decimal("50.00")
        assert by_org[780].state == "blocked"


# --------------------------------------------------------------------------
# vendor_saas
# --------------------------------------------------------------------------

class TestVendorSaasInformational:
    def test_fathom_notion_extended_share_and_hubspot_extended_allocation(self, monkeypatch):
        def _fake_resolve_fathom_words(sonic_db, fathom_source, org_ids, period_ym, apply_r5_exclusion=True):
            assert apply_r5_exclusion is False
            return ({"65": Decimal("100"), "780": Decimal("0")}, None)

        def _fake_resolve_notion_words(sonic_db, notion_source, org_ids, period_ym, apply_r5_exclusion=True):
            assert apply_r5_exclusion is False
            return ({"65": Decimal("0"), "780": Decimal("0")}, [], None)

        monkeypatch.setattr("app.compute.vendor_saas.resolve_fathom_words", _fake_resolve_fathom_words)
        monkeypatch.setattr("app.compute.vendor_saas.resolve_notion_words", _fake_resolve_notion_words)

        records = compute_vendor_saas_informational_records(
            sonic_db=None, fathom_source=None, notion_source=None,
            period=PERIOD, period_ym=PERIOD_YM,
            customer_fathom_words={"1": Decimal("300")},
            customer_notion_words={"1": Decimal("100")},
            fathom_bill_state=("computed", Decimal("400.00")),
            notion_bill_state=("computed", Decimal("100.00")),
            hubspot_bill_state=("computed", Decimal("50.00")),
            informational_allocated_so_far={"65": Decimal("150.00"), "780": Decimal("0.00")},
            customer_hubspot_allocated_total=Decimal("450.00"),
            run_id=1,
        )
        by_key = {(r.vendor_slice, r.org_id): r for r in records}

        # fathom: extended total = 300+100+0=400; org65 share=100/400=0.25 -> 400*0.25=100.00
        assert by_key[("fathom", 65)].amount_usd == Decimal("100.00")
        assert by_key[("fathom", 780)].amount_usd == Decimal("0.00")
        # notion: org65/780 both 0 words -> $0.00 each
        assert by_key[("notion", 65)].amount_usd == Decimal("0.00")

        # hubspot: extended total = 450 + 150 + 0 = 600; org65 share = 150/600=0.25 -> 50*0.25=12.50
        assert by_key[("hubspot", 65)].amount_usd == Decimal("12.50")
        assert by_key[("hubspot", 780)].amount_usd == Decimal("0.00")

    def test_hubspot_blocked_bill_blocks_informational_slice(self):
        records = compute_vendor_saas_informational_records(
            sonic_db=None, fathom_source=None, notion_source=None,
            period=PERIOD, period_ym=PERIOD_YM,
            customer_fathom_words={}, customer_notion_words={},
            fathom_bill_state=("blocked", "no bill"),
            notion_bill_state=("blocked", "no bill"),
            hubspot_bill_state=("blocked", "no manual_bill_total entered for vendor_saas (hubspot)"),
            informational_allocated_so_far={"65": None, "780": None},
            run_id=1,
        )
        hubspot_rows = [r for r in records if r.vendor_slice == "hubspot"]
        assert all(r.state == "blocked" for r in hubspot_rows)


# --------------------------------------------------------------------------
# Persistence -- validation + real Postgres idempotency.
# --------------------------------------------------------------------------

class TestInternalOrgCostFactRecordValidation:
    def test_rejects_non_internal_org_id(self):
        with pytest.raises(InternalOrgCostFactValidationError):
            InternalOrgCostFactRecord(
                org_id=1, cost_type="infra_storage", period=PERIOD, state="computed",
                amount_usd=Decimal("10.00"),
            )

    def test_computed_xor_blocked_invariant(self):
        with pytest.raises(InternalOrgCostFactValidationError):
            InternalOrgCostFactRecord(
                org_id=65, cost_type="infra_storage", period=PERIOD, state="blocked",
                amount_usd=Decimal("10.00"),  # blocked must not carry an amount
            )


@requires_db
class TestPersistenceLiveDb:
    @pytest.fixture()
    def db_conn(self):
        from tests.conftest import APP_DATABASE_URL
        from app.db.migrate import run_migrations

        run_migrations(dsn=APP_DATABASE_URL)
        conn = psycopg2.connect(APP_DATABASE_URL)
        with conn.cursor() as cur:
            cur.execute("DELETE FROM internal_org_cost_fact WHERE period = %s", (PERIOD,))
        conn.commit()
        yield conn
        with conn.cursor() as cur:
            cur.execute("DELETE FROM internal_org_cost_fact WHERE period = %s", (PERIOD,))
        conn.commit()
        conn.close()

    def test_upsert_is_idempotent_and_never_touches_cost_fact(self, db_conn):
        records = [
            InternalOrgCostFactRecord(
                org_id=65, cost_type="infra_storage", period=PERIOD, state="computed",
                amount_usd=Decimal("42.00"), method="byte-share-informational",
                proxy_metric="storage_bytes", proxy_share=Decimal("0.25"),
            ),
            InternalOrgCostFactRecord(
                org_id=780, cost_type="infra_storage", period=PERIOD, state="blocked",
                blocked_reason="org 780 has no active org_warehouse_map row",
            ),
        ]
        stats1 = upsert_internal_org_cost_facts(db_conn, run_id=None, records=records)
        db_conn.commit()
        assert stats1["inserted"] == 2

        with db_conn.cursor() as cur:
            cur.execute("SELECT count(*) FROM cost_fact WHERE org_id IN (65, 780)")
            (leaked,) = cur.fetchone()
        assert leaked == 0, "informational rows must never appear in cost_fact"

        # Re-run: same batch, UPDATE not INSERT (R3-style idempotency).
        stats2 = upsert_internal_org_cost_facts(db_conn, run_id=None, records=records)
        db_conn.commit()
        assert stats2["inserted"] == 0
        assert stats2["updated"] == 2

        with db_conn.cursor() as cur:
            cur.execute("SELECT count(*) FROM internal_org_cost_fact WHERE period = %s", (PERIOD,))
            (total,) = cur.fetchone()
        assert total == 2

    def test_org_id_check_constraint_rejects_non_internal_org(self, db_conn):
        with db_conn.cursor() as cur:
            with pytest.raises(psycopg2.errors.CheckViolation):
                cur.execute(
                    """
                    INSERT INTO internal_org_cost_fact
                        (org_id, cost_type, period, state, amount_usd)
                    VALUES (1, 'infra_storage', %s, 'computed', 10.00)
                    """,
                    (PERIOD,),
                )
        db_conn.rollback()
