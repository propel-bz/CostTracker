"""BC4 acceptance-criteria tests (part 2/2): `app.compute.llm_cost`'s rewrite
-- real-total (BC1/BC2) x per-vendor Langfuse proxy share (BC4's own
`langfuse_vendor_share.LangfuseVendorShareSource`), replacing the pre-BC4
"Langfuse's own totalCost sum is the dollar source" design.

Pure-logic tests need no live Sonic/Langfuse/Anthropic/OpenAI credentials --
vendor day-report functions and the session->org resolver are both injected
fakes, mirroring the mocking convention `test_anthropic_cost.py`/
`test_openai_cost.py`/`tests/test_sonic_source_adapters.py` already
established.

Persistence tests run against a real, disposable Postgres instance (same
convention as the pre-BC4 version of this file):

    docker run -d --name trypropel-bc4-test -p 5546:5432 \\
        -e POSTGRES_PASSWORD=test -e POSTGRES_DB=sonic_cost_dashboard_test \\
        postgres:16
    APP_DATABASE_URL=postgresql://postgres:test@localhost:5546/sonic_cost_dashboard_test \\
        .venv/bin/python -m pytest tests/test_llm_cost.py -v
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from app.compute.anthropic_cost import VendorDataNotYetAvailableError
from app.compute.anthropic_cost import VendorReportError as AnthropicVendorReportError
from app.compute.langfuse_vendor_share import LangfuseDayVendorShare
from app.compute.llm_cost import (
    LLMComputeResult,
    LLMCostFact,
    UnattributedLLM,
    compute_llm_cost_facts,
    merge_llm_data_quality_note,
    persist_llm_data_quality_note,
    persist_llm_model_lines,
    upsert_unattributed_llm,
)
from app.compute.openai_cost import VendorReportError as OpenAIVendorReportError
from app.persistence.llm_model_cost_line import LLMModelCostLine
from sonic_source_adapters import MissingCredentialError

DAY = date(2026, 7, 15)
IN_SCOPE = ["1", "2", "3"]  # excludes "65" / "780" deliberately, mirroring R5/R18


class _FakeVendorDayReport:
    """Minimal duck-typed stand-in for BC1/BC2's `VendorDayReport` --
    `.vendor`, `.day`, `.total_usd`, `.by_model` only, per this ticket's own
    instruction not to require either module's concrete class."""

    def __init__(self, vendor, total_usd, by_model=()):
        self.vendor = vendor
        self.day = DAY
        self.total_usd = total_usd
        self.by_model = by_model


class _FakeLangfuseVendorShare:
    """Deterministic stand-in for `LangfuseVendorShareSource` -- returns a
    fixed `LangfuseDayVendorShare` (or raises, to simulate an outage)."""

    def __init__(self, share=None, raise_exc=None):
        self._share = share
        self._raise_exc = raise_exc
        self.calls = []

    def day_session_vendor_costs(self, day):
        self.calls.append(day)
        if self._raise_exc is not None:
            raise self._raise_exc
        return self._share


_NOT_CONFIGURED = MissingCredentialError("test fixture: this vendor was not configured for this test")


def _vendor_fns(anthropic_report=None, anthropic_exc=None, openai_report=None, openai_exc=None):
    """A test whose focus is only one vendor still gets a fn for the OTHER
    vendor -- `compute_llm_cost_facts` always calls both (VENDORS is a fixed
    2-tuple). Defaulting an unspecified vendor to "not configured" (raises,
    same as a real missing Admin key) rather than returning `None` as a
    report keeps every test explicit about what each vendor's outcome is,
    and matches a real caller's shape (a provider always either returns a
    real report or raises -- never returns `None`)."""

    def _anthropic(day):
        if anthropic_exc is not None:
            raise anthropic_exc
        if anthropic_report is not None:
            return anthropic_report
        raise _NOT_CONFIGURED

    def _openai(day):
        if openai_exc is not None:
            raise openai_exc
        if openai_report is not None:
            return openai_report
        raise _NOT_CONFIGURED

    return {"anthropic": _anthropic, "openai": _openai}


def _by_vendor(**vendor_session_costs):
    """Builds a LangfuseDayVendorShare.session_costs_by_vendor dict, filling
    in an empty dict for any vendor not given."""
    return {
        "openai": vendor_session_costs.get("openai", {}),
        "anthropic": vendor_session_costs.get("anthropic", {}),
    }


# --------------------------------------------------------------------------
# AC2 (R11): org llm[V] = V's real Admin total x org's Langfuse V-share.
# --------------------------------------------------------------------------

class TestAC2RealTotalTimesProxyShare:
    def test_splits_a_vendors_real_total_by_langfuse_session_cost_share(self):
        anthropic_report = _FakeVendorDayReport("anthropic", Decimal("100.00"))
        share = LangfuseDayVendorShare(
            day=DAY,
            session_costs_by_vendor=_by_vendor(anthropic={"s1": 30.0, "s2": 70.0}),
        )
        result = compute_llm_cost_facts(
            in_scope_org_ids=IN_SCOPE,
            period=DAY,
            run_id=42,
            vendor_day_report_fns=_vendor_fns(anthropic_report=anthropic_report),
            langfuse_vendor_share=_FakeLangfuseVendorShare(share=share),
            session_org_resolver=lambda ids: {"s1": "1", "s2": "2"},
        )
        anthropic_facts = {f.org_id: f for f in result.cost_facts if f.vendor == "anthropic"}
        assert anthropic_facts["1"].amount_usd == Decimal("30.00")
        assert anthropic_facts["1"].state == "computed"
        assert anthropic_facts["1"].method == "admin_total_times_langfuse_share"
        assert anthropic_facts["1"].proxy_share == Decimal("0.300000")
        assert anthropic_facts["2"].amount_usd == Decimal("70.00")
        # org "3" had zero Langfuse activity for anthropic -- a measured $0, still Computed.
        assert anthropic_facts["3"].amount_usd == Decimal("0.00")
        assert anthropic_facts["3"].state == "computed"

    def test_emits_two_independent_vendor_slices_per_org(self):
        anthropic_report = _FakeVendorDayReport("anthropic", Decimal("50.00"))
        openai_report = _FakeVendorDayReport("openai", Decimal("20.00"))
        share = LangfuseDayVendorShare(
            day=DAY,
            session_costs_by_vendor=_by_vendor(
                anthropic={"s1": 1.0}, openai={"s1": 1.0},
            ),
        )
        result = compute_llm_cost_facts(
            in_scope_org_ids=["1"],
            period=DAY,
            run_id=1,
            vendor_day_report_fns=_vendor_fns(anthropic_report=anthropic_report, openai_report=openai_report),
            langfuse_vendor_share=_FakeLangfuseVendorShare(share=share),
            session_org_resolver=lambda ids: {"s1": "1"},
        )
        vendors_seen = {f.vendor for f in result.cost_facts}
        assert vendors_seen == {"anthropic", "openai"}
        by_vendor = {f.vendor: f for f in result.cost_facts}
        assert by_vendor["anthropic"].amount_usd == Decimal("50.00")
        assert by_vendor["openai"].amount_usd == Decimal("20.00")

    def test_a_session_mixing_both_vendors_is_divided_per_vendor_not_double_counted(self):
        """DG-LLM-A2's whole reason for existing: a session using BOTH
        Claude and GPT models in one day must contribute to EACH vendor's
        OWN share computation independently, not get double counted or
        merged."""
        anthropic_report = _FakeVendorDayReport("anthropic", Decimal("40.00"))
        openai_report = _FakeVendorDayReport("openai", Decimal("10.00"))
        share = LangfuseDayVendorShare(
            day=DAY,
            session_costs_by_vendor=_by_vendor(
                anthropic={"s1": 4.0}, openai={"s1": 1.0},
            ),
        )
        result = compute_llm_cost_facts(
            in_scope_org_ids=["1"],
            period=DAY,
            run_id=1,
            vendor_day_report_fns=_vendor_fns(anthropic_report=anthropic_report, openai_report=openai_report),
            langfuse_vendor_share=_FakeLangfuseVendorShare(share=share),
            session_org_resolver=lambda ids: {"s1": "1"},
        )
        by_vendor = {f.vendor: f for f in result.cost_facts}
        # org "1" is the only Langfuse-active org for BOTH vendors -> gets 100% of each real total.
        assert by_vendor["anthropic"].amount_usd == Decimal("40.00")
        assert by_vendor["openai"].amount_usd == Decimal("10.00")


# --------------------------------------------------------------------------
# AC3 (R12/R13): independent per-vendor blocking; Langfuse-absent blocks all.
# --------------------------------------------------------------------------

class TestAC3IndependentBlocking:
    def test_one_vendors_admin_api_blocked_does_not_block_the_other(self):
        anthropic_report = _FakeVendorDayReport("anthropic", Decimal("10.00"))
        share = LangfuseDayVendorShare(day=DAY, session_costs_by_vendor=_by_vendor(anthropic={"s1": 1.0}))
        result = compute_llm_cost_facts(
            in_scope_org_ids=["1"],
            period=DAY,
            run_id=1,
            vendor_day_report_fns=_vendor_fns(
                anthropic_report=anthropic_report,
                openai_exc=MissingCredentialError("OPENAI_ADMIN_API_KEY not set"),
            ),
            langfuse_vendor_share=_FakeLangfuseVendorShare(share=share),
            session_org_resolver=lambda ids: {"s1": "1"},
        )
        assert result.blocked_vendors == ("openai",)
        by_vendor = {f.vendor: f for f in result.cost_facts}
        assert by_vendor["openai"].state == "blocked"
        assert by_vendor["openai"].amount_usd is None
        assert "OPENAI_ADMIN_API_KEY" in by_vendor["openai"].blocked_reason
        assert by_vendor["anthropic"].state == "computed"
        assert by_vendor["anthropic"].amount_usd == Decimal("10.00")
        # Model breakdown mirrors the same isolation: openai has none, anthropic keeps its own.
        assert result.model_lines_by_vendor["openai"] == []

    def test_admin_api_vendor_report_error_blocks_only_that_vendor(self):
        result = compute_llm_cost_facts(
            in_scope_org_ids=["1"],
            period=DAY,
            run_id=1,
            vendor_day_report_fns=_vendor_fns(
                anthropic_exc=AnthropicVendorReportError("day-bucket count was 0"),
                openai_report=_FakeVendorDayReport("openai", Decimal("5.00")),
            ),
            langfuse_vendor_share=_FakeLangfuseVendorShare(
                share=LangfuseDayVendorShare(day=DAY, session_costs_by_vendor=_by_vendor(openai={"s1": 1.0}))
            ),
            session_org_resolver=lambda ids: {"s1": "1"},
        )
        by_vendor = {f.vendor: f for f in result.cost_facts}
        assert by_vendor["anthropic"].state == "blocked"
        assert by_vendor["openai"].state == "computed"

    def test_openai_vendor_report_error_type_is_distinct_but_still_caught(self):
        result = compute_llm_cost_facts(
            in_scope_org_ids=["1"],
            period=DAY,
            run_id=1,
            vendor_day_report_fns=_vendor_fns(
                anthropic_report=_FakeVendorDayReport("anthropic", Decimal("5.00")),
                openai_exc=OpenAIVendorReportError("expected exactly one day-bucket, got 0"),
            ),
            langfuse_vendor_share=_FakeLangfuseVendorShare(
                share=LangfuseDayVendorShare(day=DAY, session_costs_by_vendor=_by_vendor(anthropic={"s1": 1.0}))
            ),
            session_org_resolver=lambda ids: {"s1": "1"},
        )
        by_vendor = {f.vendor: f for f in result.cost_facts}
        assert by_vendor["openai"].state == "blocked"
        assert by_vendor["anthropic"].state == "computed"

    def test_langfuse_absent_blocks_every_vendors_slice_even_with_a_real_total_present(self):
        """R13/SC5: never an even-split fallback, even though BOTH vendors'
        real Admin totals were successfully obtained."""
        result = compute_llm_cost_facts(
            in_scope_org_ids=IN_SCOPE,
            period=DAY,
            run_id=7,
            vendor_day_report_fns=_vendor_fns(
                anthropic_report=_FakeVendorDayReport("anthropic", Decimal("100.00")),
                openai_report=_FakeVendorDayReport("openai", Decimal("50.00")),
            ),
            langfuse_vendor_share=None,  # absent credentials
            session_org_resolver=lambda ids: {},
        )
        assert set(result.blocked_vendors) == {"anthropic", "openai"}
        for f in result.cost_facts:
            assert f.state == "blocked"
            assert f.amount_usd is None  # NEVER Decimal("100.00")/50 or any even-split
            assert f.blocked_reason and "LANGFUSE" in f.blocked_reason
        for row in result.unattributed:
            assert row.state == "blocked"
            assert row.amount_usd is None

    def test_langfuse_unreachable_blocks_every_vendor_not_a_fabricated_split(self):
        result = compute_llm_cost_facts(
            in_scope_org_ids=IN_SCOPE,
            period=DAY,
            run_id=7,
            vendor_day_report_fns=_vendor_fns(
                anthropic_report=_FakeVendorDayReport("anthropic", Decimal("100.00")),
                openai_report=_FakeVendorDayReport("openai", Decimal("50.00")),
            ),
            langfuse_vendor_share=_FakeLangfuseVendorShare(raise_exc=ConnectionError("Langfuse down")),
            session_org_resolver=lambda ids: {},
        )
        assert set(result.blocked_vendors) == {"anthropic", "openai"}
        for f in result.cost_facts:
            assert f.amount_usd is None

    def test_sonic_join_unreachable_also_blocks_every_vendor(self):
        def _exploding_resolver(ids):
            raise ConnectionError("simulated Sonic outage")

        result = compute_llm_cost_facts(
            in_scope_org_ids=IN_SCOPE,
            period=DAY,
            run_id=7,
            vendor_day_report_fns=_vendor_fns(
                anthropic_report=_FakeVendorDayReport("anthropic", Decimal("100.00")),
                openai_report=_FakeVendorDayReport("openai", Decimal("50.00")),
            ),
            langfuse_vendor_share=_FakeLangfuseVendorShare(
                share=LangfuseDayVendorShare(day=DAY, session_costs_by_vendor=_by_vendor(anthropic={"s1": 1.0}))
            ),
            session_org_resolver=_exploding_resolver,
        )
        assert set(result.blocked_vendors) == {"anthropic", "openai"}
        for f in result.cost_facts:
            assert f.amount_usd is None

    def test_real_psycopg2_operational_error_from_session_org_resolver_blocks_every_vendor_not_a_crash(self):
        """Live-crash regression test (2026-07-22): a sponsor's multi-day
        backfill crashed with an unhandled
        `psycopg2.OperationalError: could not translate host name
        "proddashboarddatabase.postgres.database.azure.com" to address:
        Temporary failure in name resolution` -- this reproduces that EXACT
        exception type/message (not the generic `ConnectionError` stand-in
        `test_sonic_join_unreachable_also_blocks_every_vendor` above uses) as
        what `session_org_resolver` (production: `SonicDB.get_session_org_map`)
        raises mid-run, and confirms `compute_llm_cost_facts` itself -- the
        call boundary directly named in this codebase's own R13-equivalent
        comment -- already converts it into a Blocked llm cell for every
        vendor that day, not a propagated crash."""
        import psycopg2

        def _resolver_raises_real_dns_failure(ids):
            raise psycopg2.OperationalError(
                'could not translate host name '
                '"proddashboarddatabase.postgres.database.azure.com" to address: '
                'Temporary failure in name resolution'
            )

        result = compute_llm_cost_facts(
            in_scope_org_ids=IN_SCOPE,
            period=DAY,
            run_id=7,
            vendor_day_report_fns=_vendor_fns(
                anthropic_report=_FakeVendorDayReport("anthropic", Decimal("100.00")),
                openai_report=_FakeVendorDayReport("openai", Decimal("50.00")),
            ),
            langfuse_vendor_share=_FakeLangfuseVendorShare(
                share=LangfuseDayVendorShare(day=DAY, session_costs_by_vendor=_by_vendor(anthropic={"s1": 1.0}))
            ),
            session_org_resolver=_resolver_raises_real_dns_failure,
        )
        assert set(result.blocked_vendors) == {"anthropic", "openai"}
        for f in result.cost_facts:
            assert f.state == "blocked"
            assert f.amount_usd is None
            assert "OperationalError" in f.blocked_reason
            assert "name resolution" in f.blocked_reason

    def test_unforeseen_vendor_exception_still_isolates_that_vendor_only(self):
        result = compute_llm_cost_facts(
            in_scope_org_ids=["1"],
            period=DAY,
            run_id=1,
            vendor_day_report_fns=_vendor_fns(
                anthropic_report=_FakeVendorDayReport("anthropic", Decimal("5.00")),
                openai_exc=RuntimeError("totally unforeseen bug"),
            ),
            langfuse_vendor_share=_FakeLangfuseVendorShare(
                share=LangfuseDayVendorShare(day=DAY, session_costs_by_vendor=_by_vendor(anthropic={"s1": 1.0}))
            ),
            session_org_resolver=lambda ids: {"s1": "1"},
        )
        by_vendor = {f.vendor: f for f in result.cost_facts}
        assert by_vendor["openai"].state == "blocked"
        assert "unexpectedly" in by_vendor["openai"].blocked_reason
        assert by_vendor["anthropic"].state == "computed"

    def test_zero_denominator_block_is_per_vendor_not_whole_run(self):
        """R12-style independence, applied to the zero-denominator Blocked
        fix: BOTH vendors have a real, nonzero Admin total this day, but only
        OpenAI's Langfuse proxy signal is genuinely zero -- only OpenAI's
        slice Blocks; Anthropic's own (nonzero) denominator means it computes
        normally via the `if denom > 0` branch, completely unaffected."""
        result = compute_llm_cost_facts(
            in_scope_org_ids=["1"],
            period=DAY,
            run_id=1,
            vendor_day_report_fns=_vendor_fns(
                anthropic_report=_FakeVendorDayReport("anthropic", Decimal("42.00")),
                openai_report=_FakeVendorDayReport("openai", Decimal("9.99")),
            ),
            langfuse_vendor_share=_FakeLangfuseVendorShare(
                share=LangfuseDayVendorShare(
                    day=DAY, session_costs_by_vendor=_by_vendor(anthropic={"s1": 1.0})  # openai: none
                )
            ),
            session_org_resolver=lambda ids: {"s1": "1"},
        )
        assert result.blocked_vendors == ("openai",)
        by_vendor = {f.vendor: f for f in result.cost_facts}
        assert by_vendor["openai"].state == "blocked"
        assert by_vendor["openai"].amount_usd is None
        assert "9.99" in by_vendor["openai"].blocked_reason
        assert by_vendor["anthropic"].state == "computed"
        assert by_vendor["anthropic"].amount_usd == Decimal("42.00")


# --------------------------------------------------------------------------
# AC4 (R14/R18): unattributed per (day, vendor); org 65/780 excluded.
# --------------------------------------------------------------------------

class TestAC4UnattributedAndExclusion:
    def test_unresolved_session_produces_a_nonzero_unattributed_row_never_folded_into_an_org(self):
        anthropic_report = _FakeVendorDayReport("anthropic", Decimal("100.00"))
        share = LangfuseDayVendorShare(
            day=DAY,
            session_costs_by_vendor=_by_vendor(anthropic={"s1": 90.0, "s-unknown": 10.0}),
        )
        result = compute_llm_cost_facts(
            in_scope_org_ids=["1"],
            period=DAY,
            run_id=1,
            vendor_day_report_fns=_vendor_fns(anthropic_report=anthropic_report),
            langfuse_vendor_share=_FakeLangfuseVendorShare(share=share),
            session_org_resolver=lambda ids: {"s1": "1"},
        )
        by_vendor = {f.vendor: f for f in result.cost_facts}
        assert by_vendor["anthropic"].amount_usd == Decimal("90.00")  # NOT 100.00
        unattributed_anthropic = next(u for u in result.unattributed if u.vendor == "anthropic")
        assert unattributed_anthropic.amount_usd == Decimal("10.00")
        assert unattributed_anthropic.state == "computed"
        # Conservation: org shares + unattributed == the vendor's real total (R14/R17-style).
        assert by_vendor["anthropic"].amount_usd + unattributed_anthropic.amount_usd == Decimal("100.00")

    def test_two_unattributed_rows_always_present_one_per_vendor(self):
        result = compute_llm_cost_facts(
            in_scope_org_ids=["1"],
            period=DAY,
            run_id=1,
            vendor_day_report_fns=_vendor_fns(
                anthropic_report=_FakeVendorDayReport("anthropic", Decimal("1.00")),
                openai_report=_FakeVendorDayReport("openai", Decimal("1.00")),
            ),
            langfuse_vendor_share=_FakeLangfuseVendorShare(
                share=LangfuseDayVendorShare(
                    day=DAY, session_costs_by_vendor=_by_vendor(anthropic={"s1": 1.0}, openai={"s2": 1.0})
                )
            ),
            session_org_resolver=lambda ids: {"s1": "1", "s2": "1"},
        )
        assert {u.vendor for u in result.unattributed} == {"anthropic", "openai"}
        assert len(result.unattributed) == 2

    def test_session_resolving_to_excluded_org_65_is_dropped_from_numerator_and_denominator(self):
        """R18/ADR-0014: dropped entirely -- never counted as unattributed,
        never inflating the remaining org's share."""
        anthropic_report = _FakeVendorDayReport("anthropic", Decimal("100.00"))
        share = LangfuseDayVendorShare(
            day=DAY,
            session_costs_by_vendor=_by_vendor(anthropic={"s-excluded": 999.0, "s1": 10.0}),
        )
        result = compute_llm_cost_facts(
            in_scope_org_ids=["1"],
            period=DAY,
            run_id=1,
            vendor_day_report_fns=_vendor_fns(anthropic_report=anthropic_report),
            langfuse_vendor_share=_FakeLangfuseVendorShare(share=share),
            session_org_resolver=lambda ids: {"s-excluded": "65", "s1": "1"},
        )
        by_vendor = {f.vendor: f for f in result.cost_facts}
        # org "1" is the ONLY remaining Langfuse-measured cost -> gets 100% of the real total.
        assert by_vendor["anthropic"].amount_usd == Decimal("100.00")
        unattributed_anthropic = next(u for u in result.unattributed if u.vendor == "anthropic")
        assert unattributed_anthropic.amount_usd == Decimal("0.00")  # NOT 999.0's share
        assert {f.org_id for f in result.cost_facts if f.vendor == "anthropic"} == {"1"}

    def test_org_780_also_excluded_from_in_scope_org_ids_belt_and_suspenders(self):
        anthropic_report = _FakeVendorDayReport("anthropic", Decimal("10.00"))
        share = LangfuseDayVendorShare(day=DAY, session_costs_by_vendor=_by_vendor(anthropic={"s1": 1.0}))
        result = compute_llm_cost_facts(
            in_scope_org_ids=["1", "780"],  # 780 should never receive a row (belt-and-suspenders)
            period=DAY,
            run_id=1,
            vendor_day_report_fns=_vendor_fns(anthropic_report=anthropic_report),
            langfuse_vendor_share=_FakeLangfuseVendorShare(share=share),
            session_org_resolver=lambda ids: {"s1": "1"},
        )
        assert {f.org_id for f in result.cost_facts if f.vendor == "anthropic"} == {"1"}

    def test_pct_of_llm_is_none_when_the_combined_denominator_is_zero(self):
        """ADR-0007-style: undefined, never fabricated as 0, when a vendor's
        real total is a genuine zero AND there is no Langfuse-measured
        activity at all for that vendor."""
        result = compute_llm_cost_facts(
            in_scope_org_ids=["1"],
            period=DAY,
            run_id=1,
            vendor_day_report_fns=_vendor_fns(anthropic_report=_FakeVendorDayReport("anthropic", Decimal("0.00"))),
            langfuse_vendor_share=_FakeLangfuseVendorShare(
                share=LangfuseDayVendorShare(day=DAY, session_costs_by_vendor=_by_vendor())
            ),
            session_org_resolver=lambda ids: {},
        )
        unattributed_anthropic = next(u for u in result.unattributed if u.vendor == "anthropic")
        assert unattributed_anthropic.amount_usd == Decimal("0.00")
        assert unattributed_anthropic.pct_of_llm is None

    def test_zero_denominator_with_nonzero_real_total_is_blocked_not_computed_zero(self):
        """R13-style fix (previously a fabricated-$0.00 defect, live-
        reproduced by qa-engineer against real production data: OpenAI had a
        nonzero real Admin API total on 2 of 5 sampled real days while
        Langfuse traced zero OpenAI sessions system-wide, e.g. $2.2518 on
        2026-07-19 and $4.6109 on 2026-07-18, yet the prior version of this
        branch rendered every org's slice as Computed $0.00 both days): a
        genuinely zero Langfuse proxy signal against a KNOWN NONZERO real
        Admin total renders Blocked for every org, never Computed $0.00 and
        never an even-split -- this vendor has real money with no honest
        proxy signal to split it by, the same situation R13 already Blocks
        at the whole-Langfuse-outage grain, just scoped per-vendor (R12)
        here. `openai`'s own real total is genuinely $0.00 in this fixture,
        so it is UNAFFECTED and stays Computed $0.00 (see
        test_pct_of_llm_is_none_when_the_combined_denominator_is_zero for
        that sub-case in isolation) -- proving the fix is per-vendor, not a
        blanket rule keyed off "denominator is zero" alone."""
        result = compute_llm_cost_facts(
            in_scope_org_ids=["1", "2"],
            period=DAY,
            run_id=1,
            vendor_day_report_fns=_vendor_fns(
                anthropic_report=_FakeVendorDayReport("anthropic", Decimal("77.00")),
                openai_report=_FakeVendorDayReport("openai", Decimal("0.00")),
            ),
            langfuse_vendor_share=_FakeLangfuseVendorShare(
                share=LangfuseDayVendorShare(day=DAY, session_costs_by_vendor=_by_vendor())
            ),
            session_org_resolver=lambda ids: {},
        )
        assert result.blocked_vendors == ("anthropic",)
        by_vendor = {f.vendor: [] for f in result.cost_facts}
        for f in result.cost_facts:
            by_vendor[f.vendor].append(f)
        for f in by_vendor["anthropic"]:
            assert f.state == "blocked"
            assert f.amount_usd is None
            assert f.blocked_reason and "nonzero real Admin API total" in f.blocked_reason
            assert "77.00" in f.blocked_reason
        # openai's real total is a genuine $0.00 -- unaffected by the fix, still Computed $0.00.
        for f in by_vendor["openai"]:
            assert f.state == "computed"
            assert f.amount_usd == Decimal("0.00")

        anthropic_unattributed = next(u for u in result.unattributed if u.vendor == "anthropic")
        assert anthropic_unattributed.state == "blocked"
        assert anthropic_unattributed.amount_usd is None
        assert anthropic_unattributed.pct_of_llm is None
        assert anthropic_unattributed.blocked_reason and "nonzero real Admin API total" in (
            anthropic_unattributed.blocked_reason
        )
        openai_unattributed = next(u for u in result.unattributed if u.vendor == "openai")
        assert openai_unattributed.state == "computed"
        assert openai_unattributed.amount_usd == Decimal("0.00")


# --------------------------------------------------------------------------
# AC5 (R15/R16/R17): per-(vendor, model) breakdown, Langfuse-independent.
# --------------------------------------------------------------------------

class TestAC5ModelBreakdown:
    def test_model_lines_reconcile_to_the_vendors_real_total(self):
        by_model = [("claude-opus-4-8", Decimal("60.00"), "admin_api_model"),
                    ("claude-haiku", Decimal("40.00"), "admin_api_model")]
        anthropic_report = _FakeVendorDayReport("anthropic", Decimal("100.00"), by_model=by_model)
        result = compute_llm_cost_facts(
            in_scope_org_ids=["1"],
            period=DAY,
            run_id=1,
            vendor_day_report_fns=_vendor_fns(anthropic_report=anthropic_report),
            langfuse_vendor_share=_FakeLangfuseVendorShare(
                share=LangfuseDayVendorShare(day=DAY, session_costs_by_vendor=_by_vendor(anthropic={"s1": 1.0}))
            ),
            session_org_resolver=lambda ids: {"s1": "1"},
        )
        lines = result.model_lines_by_vendor["anthropic"]
        assert len(lines) == 2
        assert all(isinstance(line, LLMModelCostLine) for line in lines)
        assert sum(line.amount_usd for line in lines) == Decimal("100.00")

    def test_model_lines_populated_even_when_langfuse_is_down_langfuse_independent(self):
        """Flagged design call (module docstring): the per-model breakdown
        comes purely from the vendor's own Admin API response and has no
        Langfuse dependency -- it must survive a Langfuse outage even though
        the per-org split cannot be computed that day."""
        by_model = [("gpt-4o input tokens", Decimal("5.00"), "admin_api_lineitem_besteffort")]
        openai_report = _FakeVendorDayReport("openai", Decimal("5.00"), by_model=by_model)
        result = compute_llm_cost_facts(
            in_scope_org_ids=["1"],
            period=DAY,
            run_id=1,
            vendor_day_report_fns=_vendor_fns(openai_report=openai_report),
            langfuse_vendor_share=None,  # Langfuse fully down
            session_org_resolver=lambda ids: {},
        )
        assert result.blocked_vendors and "openai" in result.blocked_vendors
        # Even though openai's ORG-level slice is blocked, its model breakdown survives.
        assert len(result.model_lines_by_vendor["openai"]) == 1
        assert result.model_lines_by_vendor["openai"][0].amount_usd == Decimal("5.00")

    def test_blocked_vendor_with_no_report_has_an_empty_model_line_list(self):
        result = compute_llm_cost_facts(
            in_scope_org_ids=["1"],
            period=DAY,
            run_id=1,
            vendor_day_report_fns=_vendor_fns(
                anthropic_report=_FakeVendorDayReport("anthropic", Decimal("1.00")),
                openai_exc=MissingCredentialError("no key"),
            ),
            langfuse_vendor_share=_FakeLangfuseVendorShare(
                share=LangfuseDayVendorShare(day=DAY, session_costs_by_vendor=_by_vendor(anthropic={"s1": 1.0}))
            ),
            session_org_resolver=lambda ids: {"s1": "1"},
        )
        assert result.model_lines_by_vendor["openai"] == []


# --------------------------------------------------------------------------
# AC6 (R20): only the injected session_org_resolver is used; no new Sonic
# query beyond it.
# --------------------------------------------------------------------------

class TestAC6SessionOrgResolverOnly:
    def test_resolver_called_with_exactly_the_session_ids_seen_across_both_vendors(self):
        captured = {}

        def _resolver(session_ids):
            captured["ids"] = sorted(session_ids)
            return {"s1": "1", "s2": "1"}

        result = compute_llm_cost_facts(
            in_scope_org_ids=["1"],
            period=DAY,
            run_id=1,
            vendor_day_report_fns=_vendor_fns(
                anthropic_report=_FakeVendorDayReport("anthropic", Decimal("1.00")),
                openai_report=_FakeVendorDayReport("openai", Decimal("1.00")),
            ),
            langfuse_vendor_share=_FakeLangfuseVendorShare(
                share=LangfuseDayVendorShare(
                    day=DAY, session_costs_by_vendor=_by_vendor(anthropic={"s1": 1.0}, openai={"s2": 1.0})
                )
            ),
            session_org_resolver=_resolver,
        )
        assert captured["ids"] == ["s1", "s2"]
        assert result  # sanity: computed without error

    def test_resolver_not_called_when_langfuse_is_down(self):
        calls = []

        def _resolver(session_ids):
            calls.append(session_ids)
            return {}

        compute_llm_cost_facts(
            in_scope_org_ids=["1"],
            period=DAY,
            run_id=1,
            vendor_day_report_fns=_vendor_fns(anthropic_report=_FakeVendorDayReport("anthropic", Decimal("1.00"))),
            langfuse_vendor_share=None,
            session_org_resolver=_resolver,
        )
        assert calls == []  # no wasted/unnecessary Sonic query when there's nothing to resolve

    def test_import_audit_no_sonic_db_import_in_llm_cost_module(self):
        import ast
        import inspect

        import app.compute.llm_cost as module

        source = inspect.getsource(module)
        # Mirrors tests/test_anthropic_cost.py::TestImportSafetyAudit's exact
        # forbidden-substring list -- deliberately does NOT include "SonicDB"
        # itself: naming that class in prose (e.g. "the existing SonicDB.
        # get_session_org_map resolver") is normal, accurate documentation
        # across this codebase (app/compute/openai_cost.py, app/compute/
        # org_scope.py both do it) -- only the CONNECTION-OPENING primitives
        # below are actually forbidden.
        for forbidden in ("worker.db.sonic", "open_sonic_connection", "SONIC_DATABASE", "psycopg2"):
            assert forbidden not in source, f"found forbidden reference {forbidden!r} in llm_cost.py"

        tree = ast.parse(source)
        module_level_names = set()
        for node in tree.body:
            if isinstance(node, ast.ImportFrom):
                for alias in node.names:
                    module_level_names.add(f"{node.module}.{alias.name}")
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    module_level_names.add(alias.name)
        assert not any("sonic" in name.lower() for name in module_level_names if "sonic_source_adapters" not in name)


# --------------------------------------------------------------------------
# AC4/AC5 merge-note helper -- unchanged from the pre-BC4 module (pure, no
# DB), still exercised directly.
# --------------------------------------------------------------------------

class TestMergeHelperPure:
    def test_no_op_when_note_is_none(self):
        stats = {"total": 3, "computed": 2, "blocked": 1}
        merged = merge_llm_data_quality_note(stats, data_quality_note=None)
        assert merged == stats

    def test_does_not_mutate_input_dict(self):
        stats = {"total": 3}
        merge_llm_data_quality_note(stats, data_quality_note="cap hit")
        assert stats == {"total": 3}

    def test_appends_note_without_dropping_existing_keys(self):
        stats = {"total": 3}
        merged = merge_llm_data_quality_note(stats, data_quality_note="2026-07-15: unmapped models")
        assert merged["total"] == 3
        assert merged["data_quality_notes"] == [
            {"category": "llm", "note": "2026-07-15: unmapped models"}
        ]


# --------------------------------------------------------------------------
# Persistence (requires a real Postgres instance -- see module docstring).
# --------------------------------------------------------------------------

import os  # noqa: E402

import psycopg2  # noqa: E402

from app.db.migrate import run_migrations  # noqa: E402

APP_DATABASE_URL = os.environ.get("APP_DATABASE_URL")

requires_db = pytest.mark.skipif(
    not APP_DATABASE_URL,
    reason="APP_DATABASE_URL not set -- integration tests need a real Postgres instance. "
    "See this file's module docstring for the docker command.",
)


@pytest.fixture()
def db_conn():
    run_migrations(dsn=APP_DATABASE_URL)
    conn = psycopg2.connect(APP_DATABASE_URL)
    with conn.cursor() as cur:
        cur.execute("TRUNCATE cost_fact, unattributed_llm, llm_model_cost_line, job_run RESTART IDENTITY CASCADE")
    conn.commit()
    yield conn
    conn.close()


def _start_run(conn, period=DAY):
    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO job_run (trigger, period, status, grain) VALUES ('manual', %s, 'running', 'day') "
            "RETURNING id",
            (period,),
        )
        (run_id,) = cur.fetchone()
    conn.commit()
    return run_id


@requires_db
def test_upsert_unattributed_llm_round_trips_per_vendor_row(db_conn):
    run_id = _start_run(db_conn)
    upsert_unattributed_llm(
        db_conn,
        UnattributedLLM(period=DAY, vendor="anthropic", amount_usd=Decimal("2.30"),
                         pct_of_llm=Decimal("0.186992"), run_id=run_id),
    )
    upsert_unattributed_llm(
        db_conn,
        UnattributedLLM(period=DAY, vendor="openai", amount_usd=Decimal("1.10"),
                         pct_of_llm=Decimal("0.05"), run_id=run_id),
    )
    with db_conn.cursor() as cur:
        cur.execute("SELECT vendor, amount_usd, pct_of_llm FROM unattributed_llm WHERE period=%s ORDER BY vendor", (DAY,))
        rows = cur.fetchall()
    assert rows == [
        ("anthropic", Decimal("2.30"), Decimal("0.186992")),
        ("openai", Decimal("1.10"), Decimal("0.050000")),
    ]


@requires_db
def test_upsert_unattributed_llm_is_idempotent_per_vendor_no_duplicate_row(db_conn):
    run_id_1 = _start_run(db_conn)
    upsert_unattributed_llm(
        db_conn,
        UnattributedLLM(period=DAY, vendor="anthropic", amount_usd=Decimal("2.30"), pct_of_llm=None, run_id=run_id_1),
    )
    run_id_2 = _start_run(db_conn)
    upsert_unattributed_llm(
        db_conn,
        UnattributedLLM(period=DAY, vendor="anthropic", amount_usd=Decimal("9.99"), pct_of_llm=None, run_id=run_id_2),
    )
    with db_conn.cursor() as cur:
        cur.execute("SELECT count(*), max(amount_usd) FROM unattributed_llm WHERE period=%s AND vendor='anthropic'", (DAY,))
        count, amount = cur.fetchone()
    assert count == 1, "re-running a (period, vendor) must update in place, never duplicate (R3)"
    assert amount == Decimal("9.99")


@requires_db
def test_upsert_unattributed_llm_flips_blocked_to_computed_in_place(db_conn):
    run_id_1 = _start_run(db_conn)
    upsert_unattributed_llm(
        db_conn,
        UnattributedLLM(period=DAY, vendor="openai", amount_usd=None, pct_of_llm=None, run_id=run_id_1,
                         state="blocked", blocked_reason="Langfuse unreachable"),
    )
    with db_conn.cursor() as cur:
        cur.execute("SELECT state, amount_usd FROM unattributed_llm WHERE period=%s AND vendor='openai'", (DAY,))
        assert cur.fetchone() == ("blocked", None)

    run_id_2 = _start_run(db_conn)
    upsert_unattributed_llm(
        db_conn,
        UnattributedLLM(period=DAY, vendor="openai", amount_usd=Decimal("4.20"), pct_of_llm=Decimal("1.0"), run_id=run_id_2),
    )
    with db_conn.cursor() as cur:
        cur.execute("SELECT count(*), state, amount_usd FROM unattributed_llm WHERE period=%s AND vendor='openai' "
                    "GROUP BY state, amount_usd", (DAY,))
        rows = cur.fetchall()
    assert rows == [(1, "computed", Decimal("4.20"))]


@requires_db
def test_unattributed_llm_check_constraint_rejects_blocked_with_amount(db_conn):
    run_id = _start_run(db_conn)
    with pytest.raises(psycopg2.errors.CheckViolation):
        with db_conn.cursor() as cur:
            cur.execute(
                "INSERT INTO unattributed_llm (period, vendor, amount_usd, state, blocked_reason, run_id) "
                "VALUES (%s, 'anthropic', 5.00, 'blocked', 'some reason', %s)",
                (DAY, run_id),
            )
    db_conn.rollback()


@requires_db
def test_persist_llm_model_lines_writes_per_vendor_and_reconciles(db_conn):
    run_id = _start_run(db_conn)
    model_lines_by_vendor = {
        "anthropic": [
            LLMModelCostLine(model="claude-opus-4-8", amount_usd=Decimal("60.00"), method="admin_api_model"),
            LLMModelCostLine(model="claude-haiku", amount_usd=Decimal("40.00"), method="admin_api_model"),
        ],
        "openai": [
            LLMModelCostLine(model="gpt-4o input tokens", amount_usd=Decimal("5.00"),
                              method="admin_api_lineitem_besteffort"),
        ],
    }
    stats = persist_llm_model_lines(db_conn, run_id, DAY, model_lines_by_vendor)
    db_conn.commit()

    assert stats["anthropic"]["inserted"] == 2
    assert stats["openai"]["inserted"] == 1

    with db_conn.cursor() as cur:
        cur.execute("SELECT vendor, sum(amount_usd) FROM llm_model_cost_line WHERE period=%s GROUP BY vendor ORDER BY vendor", (DAY,))
        rows = dict(cur.fetchall())
    assert rows == {"anthropic": Decimal("100.00"), "openai": Decimal("5.00")}


@requires_db
def test_persist_llm_model_lines_is_idempotent_delete_then_insert_per_vendor(db_conn):
    run_id_1 = _start_run(db_conn)
    persist_llm_model_lines(db_conn, run_id_1, DAY, {
        "anthropic": [LLMModelCostLine(model="claude-opus-4-8", amount_usd=Decimal("10.00"), method="admin_api_model")],
        "openai": [],
    })
    db_conn.commit()

    run_id_2 = _start_run(db_conn)
    persist_llm_model_lines(db_conn, run_id_2, DAY, {
        "anthropic": [LLMModelCostLine(model="claude-haiku", amount_usd=Decimal("3.00"), method="admin_api_model")],
        "openai": [],
    })
    db_conn.commit()

    with db_conn.cursor() as cur:
        cur.execute("SELECT model, amount_usd FROM llm_model_cost_line WHERE period=%s AND vendor='anthropic'", (DAY,))
        rows = cur.fetchall()
    assert rows == [("claude-haiku", Decimal("3.00"))], "re-run must replace, not accumulate stale rows"


@requires_db
def test_end_to_end_compute_then_persist_cost_fact_unattributed_and_model_lines(db_conn):
    """The full ADR-0033 SS1/SS2/SS3 shape, round-tripped: cost_fact (via the
    sole writer), unattributed_llm, and llm_model_cost_line, all inside one
    run -- proving BC4's output really is consumable by BC5's writer and the
    generic cost_fact writer without any glue this ticket didn't build."""
    from app.persistence.cost_fact import upsert_cost_facts
    from app.persistence.records import CostFactRecord

    run_id = _start_run(db_conn)

    anthropic_report = _FakeVendorDayReport(
        "anthropic", Decimal("100.00"),
        by_model=[("claude-opus-4-8", Decimal("100.00"), "admin_api_model")],
    )
    result = compute_llm_cost_facts(
        in_scope_org_ids=["1", "2"],
        period=DAY,
        run_id=run_id,
        vendor_day_report_fns=_vendor_fns(anthropic_report=anthropic_report),
        langfuse_vendor_share=_FakeLangfuseVendorShare(
            share=LangfuseDayVendorShare(day=DAY, session_costs_by_vendor=_by_vendor(anthropic={"s1": 1.0}))
        ),
        session_org_resolver=lambda ids: {"s1": "1"},
    )

    upsert_cost_facts(db_conn, run_id, [
        CostFactRecord(
            org_id=int(f.org_id), cost_type="llm", vendor_slice=f.vendor, period=f.period,
            state=f.state, amount_usd=f.amount_usd, method=f.method,
            proxy_metric=f.proxy_metric, proxy_share=f.proxy_share, blocked_reason=f.blocked_reason,
        )
        for f in result.cost_facts
    ])
    for row in result.unattributed:
        upsert_unattributed_llm(db_conn, row)
    persist_llm_model_lines(db_conn, run_id, DAY, result.model_lines_by_vendor)
    db_conn.commit()

    with db_conn.cursor() as cur:
        cur.execute(
            "SELECT org_id, vendor_slice, amount_usd FROM cost_fact WHERE cost_type='llm' AND vendor_slice='anthropic' "
            "ORDER BY org_id"
        )
        cost_fact_rows = cur.fetchall()
        cur.execute("SELECT amount_usd FROM unattributed_llm WHERE period=%s AND vendor='anthropic'", (DAY,))
        (unattributed_amount,) = cur.fetchone()
        cur.execute("SELECT sum(amount_usd) FROM llm_model_cost_line WHERE period=%s AND vendor='anthropic'", (DAY,))
        (model_sum,) = cur.fetchone()

    assert cost_fact_rows == [(1, "anthropic", Decimal("100.00")), (2, "anthropic", Decimal("0.00"))]
    assert unattributed_amount == Decimal("0.00")
    assert model_sum == Decimal("100.00")
    # R17: per-model sum == vendor slice total (org 1 + org 2 + unattributed) == vendor's real Admin total.
    assert cost_fact_rows[0][2] + cost_fact_rows[1][2] + unattributed_amount == model_sum


@requires_db
def test_persist_llm_data_quality_note_survives_and_is_queryable(db_conn):
    run_id = _start_run(db_conn)
    note = "2026-07-15: $2.00 across 1 unrecognized providedModelName value(s) (llama-3-70b)"
    persist_llm_data_quality_note(db_conn, run_id, note)
    with db_conn.cursor() as cur:
        cur.execute("SELECT stats FROM job_run WHERE id = %s", (run_id,))
        (stats,) = cur.fetchone()
    assert stats["data_quality_notes"] == [{"category": "llm", "note": note}]


@requires_db
def test_persist_llm_data_quality_note_is_a_noop_when_note_is_none(db_conn):
    run_id = _start_run(db_conn)
    persist_llm_data_quality_note(db_conn, run_id, None)
    with db_conn.cursor() as cur:
        cur.execute("SELECT stats FROM job_run WHERE id = %s", (run_id,))
        (stats,) = cur.fetchone()
    assert stats is None


# --------------------------------------------------------------------------
# "Day hasn't closed yet" narrow provisional-Langfuse-estimate fallback
# (post-BC4 addition). The crux of the whole feature is the side-by-side
# contrast below: a genuine `VendorReportError` still Blocks exactly as
# before (R12), while `VendorDataNotYetAvailableError` -- and ONLY that
# specific subclass -- triggers the provisional-estimate path.
# --------------------------------------------------------------------------

class TestProvisionalLangfuseEstimateNarrowFallback:
    def test_genuine_vendor_report_error_still_blocks_not_the_provisional_path(self):
        """Side-by-side control: a real, non-"not yet available" Anthropic
        failure must keep Blocking exactly like before this fix -- no
        Langfuse-estimate substitution of any kind."""
        result = compute_llm_cost_facts(
            in_scope_org_ids=["1", "2"],
            period=DAY,
            run_id=1,
            vendor_day_report_fns=_vendor_fns(
                anthropic_exc=AnthropicVendorReportError("HTTP 500 from Anthropic Cost Report API"),
                openai_report=_FakeVendorDayReport("openai", Decimal("5.00")),
            ),
            langfuse_vendor_share=_FakeLangfuseVendorShare(
                share=LangfuseDayVendorShare(
                    day=DAY, session_costs_by_vendor=_by_vendor(anthropic={"s1": 30.0}, openai={"s1": 1.0})
                )
            ),
            session_org_resolver=lambda ids: {"s1": "1"},
        )
        assert result.blocked_vendors == ("anthropic",)
        by_vendor = {f.vendor: f for f in result.cost_facts}
        for f in result.cost_facts:
            if f.vendor == "anthropic":
                assert f.state == "blocked"
                assert f.amount_usd is None
                assert f.method is None
                assert "HTTP 500" in f.blocked_reason
        assert by_vendor["openai"].state == "computed"

    def test_not_yet_available_error_triggers_provisional_langfuse_estimate(self):
        """The narrow fallback: Anthropic's day hasn't closed yet, Langfuse
        IS reachable -> each org's llm[anthropic] figure becomes Langfuse's
        own per-org totalCost sum directly, tagged with a distinct method,
        never the normal `admin_total_times_langfuse_share` method and never
        Blocked."""
        result = compute_llm_cost_facts(
            in_scope_org_ids=["1", "2"],
            period=DAY,
            run_id=1,
            vendor_day_report_fns=_vendor_fns(
                anthropic_exc=VendorDataNotYetAvailableError(
                    "Anthropic Admin Cost Report API has no finalized cost data for "
                    f"{DAY.isoformat()} yet"
                ),
                openai_report=_FakeVendorDayReport("openai", Decimal("5.00")),
            ),
            langfuse_vendor_share=_FakeLangfuseVendorShare(
                share=LangfuseDayVendorShare(
                    day=DAY,
                    session_costs_by_vendor=_by_vendor(
                        anthropic={"s1": 12.34, "s2": 7.66, "s-unknown": 3.00}, openai={"s3": 1.0},
                    ),
                )
            ),
            session_org_resolver=lambda ids: {"s1": "1", "s2": "2", "s3": "1"},
        )
        # Never Blocked -- the whole point of the narrow fallback.
        assert "anthropic" not in result.blocked_vendors
        by_org = {f.org_id: f for f in result.cost_facts if f.vendor == "anthropic"}
        assert by_org["1"].state == "computed"
        assert by_org["1"].amount_usd == Decimal("12.34")
        assert by_org["1"].method == "langfuse_estimate_provisional"
        assert by_org["1"].method != "admin_total_times_langfuse_share"
        assert by_org["1"].proxy_metric == "langfuse_totalcost_estimate"
        assert by_org["1"].proxy_share is None
        assert by_org["2"].amount_usd == Decimal("7.66")
        # unresolved session's cost still shows up as an explicit unattributed figure,
        # never silently folded into org "1" or org "2".
        unattributed_anthropic = next(r for r in result.unattributed if r.vendor == "anthropic")
        assert unattributed_anthropic.state == "computed"
        assert unattributed_anthropic.amount_usd == Decimal("3.00")
        assert unattributed_anthropic.pct_of_llm is None
        # No per-model breakdown fabricated for this vendor/day.
        assert result.model_lines_by_vendor["anthropic"] == []
        # A clear, unambiguous provisional/estimated note is recorded.
        assert result.data_quality_note is not None
        assert "PROVISIONAL" in result.data_quality_note
        assert "anthropic" in result.data_quality_note
        # openai's slice is completely unaffected (independent failure axis).
        by_vendor = {f.vendor: f for f in result.cost_facts}
        assert by_vendor["openai"].state == "computed"
        assert by_vendor["openai"].method == "admin_total_times_langfuse_share"

    def test_not_yet_available_still_blocks_if_langfuse_itself_is_absent(self):
        """R13 takes priority even for the narrow fallback: with no Langfuse
        signal at all, there is nothing honest to build a provisional
        estimate from -- this vendor Blocks exactly like every other vendor
        that day, never a fabricated number."""
        result = compute_llm_cost_facts(
            in_scope_org_ids=["1"],
            period=DAY,
            run_id=1,
            vendor_day_report_fns=_vendor_fns(
                anthropic_exc=VendorDataNotYetAvailableError("day not closed yet"),
                openai_report=_FakeVendorDayReport("openai", Decimal("5.00")),
            ),
            langfuse_vendor_share=None,  # absent credentials
            session_org_resolver=lambda ids: {},
        )
        assert set(result.blocked_vendors) == {"anthropic", "openai"}
        by_vendor = {f.vendor: f for f in result.cost_facts}
        assert by_vendor["anthropic"].state == "blocked"
        assert by_vendor["anthropic"].amount_usd is None
        assert by_vendor["anthropic"].method is None

    def test_not_yet_available_is_a_vendor_report_error_subclass_so_a_broad_catch_still_isolates_it(self):
        """`VendorDataNotYetAvailableError` IS-A `anthropic_cost.VendorReportError`
        -- confirming it does not escape any EXISTING broad `except
        VendorReportError` handling elsewhere in the codebase (e.g.
        `AnthropicDayReportProvider.day_report`'s cache-and-reraise branch)."""
        assert issubclass(VendorDataNotYetAvailableError, AnthropicVendorReportError)


@requires_db
def test_provisional_estimate_day_is_overwritten_in_place_once_the_day_closes(db_conn):
    """R3-style idempotent recompute-in-place, applied to this fallback's
    self-correcting design: a run for a day that "hasn't closed yet" persists
    a provisional Langfuse-estimate `cost_fact` row; a LATER run for that
    SAME (org, cost_type, vendor_slice, period) key -- once the day has
    closed and Anthropic's real Admin API total is available -- must UPDATE
    that exact row in place with the real-total-based figure/method, never
    insert a second row alongside it."""
    from app.persistence.cost_fact import upsert_cost_facts
    from app.persistence.records import CostFactRecord

    def _facts_to_records(facts):
        return [
            CostFactRecord(
                org_id=int(f.org_id), cost_type="llm", vendor_slice=f.vendor, period=f.period,
                state=f.state, amount_usd=f.amount_usd, method=f.method,
                proxy_metric=f.proxy_metric, proxy_share=f.proxy_share, blocked_reason=f.blocked_reason,
            )
            for f in facts
        ]

    # Run 1: "today" -- Anthropic's day hasn't closed yet, provisional estimate persisted.
    run_id_1 = _start_run(db_conn)
    result_1 = compute_llm_cost_facts(
        in_scope_org_ids=["1"],
        period=DAY,
        run_id=run_id_1,
        vendor_day_report_fns=_vendor_fns(
            anthropic_exc=VendorDataNotYetAvailableError("day not closed yet"),
        ),
        langfuse_vendor_share=_FakeLangfuseVendorShare(
            share=LangfuseDayVendorShare(day=DAY, session_costs_by_vendor=_by_vendor(anthropic={"s1": 8.88}))
        ),
        session_org_resolver=lambda ids: {"s1": "1"},
    )
    upsert_cost_facts(db_conn, run_id_1, _facts_to_records(
        [f for f in result_1.cost_facts if f.vendor == "anthropic"]
    ))
    db_conn.commit()

    with db_conn.cursor() as cur:
        cur.execute(
            "SELECT amount_usd, method FROM cost_fact WHERE cost_type='llm' AND vendor_slice='anthropic' "
            "AND org_id=1 AND period=%s",
            (DAY,),
        )
        rows_after_run_1 = cur.fetchall()
    assert rows_after_run_1 == [(Decimal("8.88"), "langfuse_estimate_provisional")]

    # Run 2: the SAME day, now closed -- Anthropic's Admin API succeeds with a real total.
    run_id_2 = _start_run(db_conn)
    anthropic_report = _FakeVendorDayReport("anthropic", Decimal("100.00"))
    result_2 = compute_llm_cost_facts(
        in_scope_org_ids=["1"],
        period=DAY,
        run_id=run_id_2,
        vendor_day_report_fns=_vendor_fns(anthropic_report=anthropic_report),
        langfuse_vendor_share=_FakeLangfuseVendorShare(
            share=LangfuseDayVendorShare(day=DAY, session_costs_by_vendor=_by_vendor(anthropic={"s1": 1.0}))
        ),
        session_org_resolver=lambda ids: {"s1": "1"},
    )
    upsert_cost_facts(db_conn, run_id_2, _facts_to_records(
        [f for f in result_2.cost_facts if f.vendor == "anthropic"]
    ))
    db_conn.commit()

    with db_conn.cursor() as cur:
        cur.execute(
            "SELECT amount_usd, method FROM cost_fact WHERE cost_type='llm' AND vendor_slice='anthropic' "
            "AND org_id=1 AND period=%s",
            (DAY,),
        )
        rows_after_run_2 = cur.fetchall()
    # Exactly ONE row for this (org, cost_type, vendor_slice, period) key --
    # the SAME row, updated in place with the real total/method, not a
    # second row inserted alongside the provisional one.
    assert rows_after_run_2 == [(Decimal("100.00"), "admin_total_times_langfuse_share")]

    # Cleanup: this test is the only one in this file that commits `cost_fact`
    # rows (via `upsert_cost_facts`) without a subsequent `db_conn` fixture
    # invocation in THIS file to TRUNCATE them away again -- sibling test
    # modules' own DB fixtures (e.g. tests/test_llm_model_cost_line.py's
    # `conn` fixture) issue a plain `DELETE FROM job_run` with no CASCADE
    # awareness of `cost_fact.run_id`'s FK, so leaving these rows committed
    # would break THEIR fixture with a FK violation on the next full-suite
    # run. Delete what this test itself inserted, explicitly, rather than
    # relying on fixture ordering across files.
    with db_conn.cursor() as cur:
        cur.execute(
            "DELETE FROM cost_fact WHERE cost_type='llm' AND vendor_slice='anthropic' AND org_id=1 AND period=%s",
            (DAY,),
        )
    db_conn.commit()
