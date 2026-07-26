"""AC1 acceptance-criteria tests: `app.compute.azure_infra_cost` -- the Azure
source, `classify_line`, and the memoizing `AzureBucketReportProvider`.

Traces: R2, R3, R4, R7, R8, R9, R12 (specs/002-azure-live-cost-source/spec.md);
plan.md Component C1, D2, D3, D4; ADR-0030. Carries decision gates DG-AZ-MAP,
DG-AZ-AIRBYTE, DG-AZ-R3 (specs/002-azure-live-cost-source/tasks.md), all
sponsor-ratified 2026-07-20 -- these tests verify the ratified defaults as
implemented, not re-litigate them.

Pure unit tests only -- no DB, no network, no real Azure/azure-identity call.
`build_live_report` is never invoked for real: either `classify_and_aggregate`
is exercised directly against a hand-built `UsageCostReport`/`UsageCostLine`,
or `AzureBucketReportProvider` is given a counting fake `report_builder`.
"""
from __future__ import annotations

import ast
import inspect
from datetime import date
from decimal import Decimal

import pytest
import requests

import poc_azure_cost_usage as poc
import sonic_source_adapters
from app.compute.azure_infra_cost import (
    BUCKETS,
    RT_DATABRICKS,
    AzureBucketReportProvider,
    AzureDailyBucketReportProvider,
    AzureInfraCostSource,
    AzureLineDetail,
    AzureReportError,
    BucketBillState,
    MissingCredentialError,
    UnmappedAzureLineError,
    classify_and_aggregate,
    classify_line,
)
from poc_azure_cost_usage import (
    RT_AKS,
    RT_COGNITIVE_ACCOUNT,
    RT_CONTAINERAPP,
    RT_LOG_ANALYTICS_WORKSPACE,
    RT_POSTGRES_FLEXIBLE,
    RT_REDIS,
    RT_REDIS_ENTERPRISE,
    RT_SERVERFARM,
    RT_SITE,
    RT_STATIC_SITE,
    RT_STORAGE_ACCOUNT,
    RT_VM,
    RT_VMSS,
    RT_VMSS_VM,
    UsageCostLine,
    UsageCostReport,
)
from worker.config import MissingAzureCredentialError

PERIOD = date(2026, 7, 1)


def _line(
    resource_name="res",
    resource_group="rg",
    resource_type=RT_VM,
    category="Virtual Machine",
    method="computed",
    amount_usd=10.0,
    note="",
):
    return UsageCostLine(
        resource_name=resource_name,
        resource_group=resource_group,
        resource_type=resource_type,
        category=category,
        method=method,
        amount_usd=amount_usd,
        note=note,
    )


def _report(lines, mock=False):
    return UsageCostReport(
        subscription_id="sub-1",
        period="2026-07",
        period_start="2026-07-01T00:00:00Z",
        period_end="2026-08-01T00:00:00Z",
        mock=mock,
        lines=lines,
    )


# --------------------------------------------------------------------------
# AC1 -- MissingCredentialError at construction when AZURE_SUBSCRIPTION_ID absent.
# --------------------------------------------------------------------------

class TestAC1ConstructionRequiresSubscriptionId:
    def test_empty_subscription_id_raises_missing_credential_error(self):
        with pytest.raises(MissingCredentialError):
            AzureInfraCostSource(subscription_id="", resource_groups=None)

    def test_missing_credential_error_is_the_sonic_source_adapters_type(self):
        """R7: 'mirrors the adapter contract exactly' -- must be the same
        class FathomSource/NotionSource/SonicDB raise, not a look-alike."""
        try:
            AzureInfraCostSource(subscription_id="", resource_groups=None)
        except MissingCredentialError as exc:
            assert isinstance(exc, sonic_source_adapters.MissingCredentialError)
        else:
            pytest.fail("expected MissingCredentialError")

    def test_none_subscription_id_also_raises(self):
        with pytest.raises(MissingCredentialError):
            AzureInfraCostSource(subscription_id=None, resource_groups=None)

    def test_genuine_subscription_id_constructs_without_raising(self):
        source = AzureInfraCostSource(subscription_id="sub-123", resource_groups=None)
        assert source.subscription_id == "sub-123"
        assert source.resource_groups is None


# --------------------------------------------------------------------------
# AC2 -- build() calls poc_azure_cost_usage.build_live_report AS-IS;
# resource_groups defaults to None => whole subscription (R8).
# --------------------------------------------------------------------------

class TestAC2BuildCallsPocBuildLiveReportAsIs:
    def test_build_calls_build_live_report_with_exact_args(self, monkeypatch):
        captured = {}

        def fake_build_live_report(subscription_id, period, resource_groups):
            captured["args"] = (subscription_id, period, resource_groups)
            return _report([])

        monkeypatch.setattr(poc, "build_live_report", fake_build_live_report)
        source = AzureInfraCostSource(subscription_id="sub-1", resource_groups=["rg1", "rg2"])
        source.build("2026-07")
        assert captured["args"] == ("sub-1", "2026-07", ["rg1", "rg2"])

    def test_resource_groups_defaults_to_none_whole_subscription(self, monkeypatch):
        captured = {}

        def fake_build_live_report(subscription_id, period, resource_groups):
            captured["resource_groups"] = resource_groups
            return _report([])

        monkeypatch.setattr(poc, "build_live_report", fake_build_live_report)
        source = AzureInfraCostSource(subscription_id="sub-1")  # resource_groups omitted
        source.build("2026-07")
        assert captured["resource_groups"] is None

    def test_build_scrubs_blank_service_principal_env_vars_before_calling_poc(self, monkeypatch):
        """The DefaultAzureCredential empty-string landmine: a blank SP trio
        (AF1's documented 'leave blank' case) must be os.environ.pop()'d,
        exactly mirroring poc_azure_cost_usage.py::main()'s own fix, since
        build_live_report itself does not do this (verified by reading it)."""
        monkeypatch.setenv("AZURE_TENANT_ID", "")
        monkeypatch.setenv("AZURE_CLIENT_ID", "")
        monkeypatch.setenv("AZURE_CLIENT_SECRET", "")
        monkeypatch.setenv("AZURE_SUBSCRIPTION_ID", "sub-1")  # unrelated, left alone

        def fake_build_live_report(subscription_id, period, resource_groups):
            import os

            assert "AZURE_TENANT_ID" not in os.environ
            assert "AZURE_CLIENT_ID" not in os.environ
            assert "AZURE_CLIENT_SECRET" not in os.environ
            assert os.environ.get("AZURE_SUBSCRIPTION_ID") == "sub-1"
            return _report([])

        monkeypatch.setattr(poc, "build_live_report", fake_build_live_report)
        AzureInfraCostSource(subscription_id="sub-1").build("2026-07")

    def test_build_does_not_scrub_a_genuinely_set_service_principal_var(self, monkeypatch):
        monkeypatch.setenv("AZURE_TENANT_ID", "real-tenant")
        monkeypatch.setenv("AZURE_CLIENT_ID", "")
        monkeypatch.setenv("AZURE_CLIENT_SECRET", "")

        def fake_build_live_report(subscription_id, period, resource_groups):
            import os

            assert os.environ.get("AZURE_TENANT_ID") == "real-tenant"
            assert "AZURE_CLIENT_ID" not in os.environ
            return _report([])

        monkeypatch.setattr(poc, "build_live_report", fake_build_live_report)
        AzureInfraCostSource(subscription_id="sub-1").build("2026-07")


# --------------------------------------------------------------------------
# AC3 -- classify_line mapping table.
# --------------------------------------------------------------------------

class TestAC3ClassifyLineMappingTable:
    def test_postgres_storage_line_is_infra_storage(self):
        assert classify_line(RT_POSTGRES_FLEXIBLE, "PostgreSQL Flexible Server -- storage", "sonic") == "infra_storage"

    def test_postgres_compute_line_is_infra_shared(self):
        assert classify_line(RT_POSTGRES_FLEXIBLE, "PostgreSQL Flexible Server -- compute", "sonic") == "infra_shared"

    def test_postgres_unrecognized_category_raises_unmapped(self):
        with pytest.raises(UnmappedAzureLineError):
            classify_line(RT_POSTGRES_FLEXIBLE, "PostgreSQL Flexible Server -- backup", "sonic")

    def test_storage_account_blob_capacity_is_infra_storage(self):
        assert classify_line(RT_STORAGE_ACCOUNT, "Storage account -- Blob capacity (Hot)", "sonic") == "infra_storage"

    def test_storage_account_transactions_is_infra_storage(self):
        assert classify_line(RT_STORAGE_ACCOUNT, "Storage account -- read transactions", "sonic") == "infra_storage"

    @pytest.mark.parametrize(
        "resource_type,category",
        [
            (RT_REDIS, "Redis (time-based)"),
            (RT_REDIS_ENTERPRISE, "Redis (time-based)"),
            (RT_SERVERFARM, "App Service Plan"),
            (RT_SITE, "Function App -- executions"),
            (RT_CONTAINERAPP, "Container App -- vCPU/GiB-seconds"),
            (RT_VM, "Virtual Machine"),
            (RT_VMSS, "AKS node pool VM (cluster) -- discovery"),
            (RT_VMSS_VM, "AKS node pool VM (cluster/pool)"),
            (RT_AKS, "AKS control plane"),
            (RT_STATIC_SITE, "Static Web App -- tier"),
            (RT_LOG_ANALYTICS_WORKSPACE, "Log Analytics -- data ingestion"),
        ],
    )
    def test_infra_shared_types(self, resource_type, category):
        assert classify_line(resource_type, category, "sonic") == "infra_shared"

    def test_static_web_apps_is_infra_shared_dg_az_map_default(self):
        """DG-AZ-MAP ratified default: Static Web Apps, absent from R2's
        original table (F-A), routes to infra_shared."""
        assert classify_line(RT_STATIC_SITE, "Static Web App -- bandwidth overage", "sonic") == "infra_shared"

    def test_log_analytics_is_infra_shared_dg_az_map_default(self):
        """DG-AZ-MAP ratified default: Log Analytics, absent from R2's
        original table (F-A), routes to infra_shared."""
        assert classify_line(RT_LOG_ANALYTICS_WORKSPACE, "Log Analytics -- data ingestion", "propel-analytics") == "infra_shared"

    def test_databricks_is_data_pipeline(self):
        assert classify_line(RT_DATABRICKS, "Azure Databricks -- DBU consumption", "databricks") == "data_pipeline"

    def test_airbyte_rg_override_beats_aks_type_mapping(self):
        """DG-AZ-AIRBYTE ratified default: the airbyte RG override routes AKS
        control-plane/node-pool lines to data_pipeline even though the
        resource *type* (AKS) would otherwise land in infra_shared."""
        assert classify_line(RT_AKS, "AKS control plane", "airbyte") == "data_pipeline"
        assert classify_line(RT_VMSS_VM, "AKS node pool VM (airbyte-cluster-2/pool)", "MC_airbyte_airbyte-cluster-2_eastus") == "data_pipeline"

    def test_airbyte_rg_override_is_case_insensitive(self):
        assert classify_line(RT_AKS, "AKS control plane", "Airbyte") == "data_pipeline"
        assert classify_line(RT_VMSS_VM, "AKS node pool VM", "MC_AIRBYTE_airbyte-cluster-2_eastus") == "data_pipeline"

    def test_n8n_stays_infra_shared_no_override(self):
        """DG-AZ-AIRBYTE ratified default: n8n (another automation AKS
        cluster) does NOT join the data_pipeline override -- stays
        infra_shared by type alone, per the ratified default (do not add an
        n8n override)."""
        assert classify_line(RT_AKS, "AKS control plane", "n8n") == "infra_shared"
        assert classify_line(RT_VMSS_VM, "AKS node pool VM", "MC_n8n_n8n-cluster-standard-example_eastus") == "infra_shared"

    def test_azure_openai_returns_none_r3_exclude(self):
        assert classify_line(RT_COGNITIVE_ACCOUNT, "Azure OpenAI -- gpt-4o", "sonic") is None

    def test_azure_ai_foundry_agents_returns_none_r3_exclude(self):
        assert classify_line(RT_COGNITIVE_ACCOUNT, "Azure OpenAI -- Agents (project/model)", "sonic") is None

    def test_r3_exclusion_wins_over_airbyte_rg_override(self):
        """Regression guard for a qa-engineer finding against the first AC1
        pass: classify_line previously checked the Airbyte RG override BEFORE
        the R3 exclusion, so an Azure OpenAI/Agents-API resource sitting
        inside RG `airbyte` (or `MC_airbyte*`) would have been swept into
        `data_pipeline` instead of excluded -- the opposite of DG-AZ-R3's
        ratified intent (a hard, all-buckets exclusion specifically to avoid
        double-counting against the Langfuse-sourced `llm` category; DG-AZ-R3
        itself calls this exclusion "the largest scope risk in this
        feature"). R3 must win regardless of resource group."""
        assert classify_line(RT_COGNITIVE_ACCOUNT, "Azure OpenAI -- gpt-4o", "airbyte") is None
        assert classify_line(
            RT_COGNITIVE_ACCOUNT,
            "Azure OpenAI -- Agents (project/model)",
            "MC_airbyte_airbyte-cluster-2_eastus",
        ) is None
        # case-insensitivity of the (now-bypassed-for-R3) RG match shouldn't matter either
        assert classify_line(RT_COGNITIVE_ACCOUNT, "Azure OpenAI -- gpt-4o", "Airbyte") is None

    def test_unrecognized_type_raises_unmapped_azure_line_error(self):
        """Proves the fail-loud contract with a synthetic unknown-type line
        (RK-AZ-1's own required test)."""
        with pytest.raises(UnmappedAzureLineError):
            classify_line("Microsoft.Fake/thing", "Some Category", "sonic")

    def test_unrecognized_type_inside_airbyte_rg_still_routes_via_override(self):
        """The Airbyte override is stated as 'regardless of its underlying
        resource type' -- an unrecognized (non-R3) type inside the airbyte RG
        is still routed to data_pipeline, not raised: R3 only intercepts
        Microsoft.CognitiveServices/accounts specifically, so this case is
        unaffected by the R3-vs-Airbyte reordering above."""
        assert classify_line("Microsoft.Fake/thing", "Some Category", "airbyte") == "data_pipeline"


# --------------------------------------------------------------------------
# AC4 -- BucketBillState.amount_usd sums only non-unavailable lines;
# excluded_line_count / numerator_degraded; R3-excluded line in no bucket sum.
# --------------------------------------------------------------------------

class TestAC4BucketAggregation:
    def test_amount_sums_only_non_unavailable_lines(self):
        lines = [
            _line(resource_type=RT_VM, category="Virtual Machine", method="computed", amount_usd=100.0),
            _line(resource_type=RT_VM, category="Virtual Machine", method="approximate", amount_usd=50.0),
            _line(resource_type=RT_VM, category="Virtual Machine", method="unavailable", amount_usd=None),
        ]
        states, _details = classify_and_aggregate(_report(lines))
        shared = states["infra_shared"]
        assert shared.amount_usd == Decimal("150.0000")
        assert shared.excluded_line_count == 1
        assert shared.numerator_degraded is True

    def test_excluded_line_count_counts_only_unavailable(self):
        lines = [
            _line(resource_type=RT_STORAGE_ACCOUNT, category="Storage account -- Blob capacity", method="computed", amount_usd=1.0),
            _line(resource_type=RT_STORAGE_ACCOUNT, category="Storage account -- Blob capacity", method="unavailable", amount_usd=None),
            _line(resource_type=RT_STORAGE_ACCOUNT, category="Storage account -- Blob capacity", method="unavailable", amount_usd=None),
        ]
        states, _details = classify_and_aggregate(_report(lines))
        storage = states["infra_storage"]
        assert storage.excluded_line_count == 2
        assert storage.amount_usd == Decimal("1.0000")

    def test_numerator_degraded_false_when_no_unavailable_lines(self):
        lines = [_line(resource_type=RT_VM, category="Virtual Machine", method="computed", amount_usd=5.0)]
        states, _details = classify_and_aggregate(_report(lines))
        assert states["infra_shared"].numerator_degraded is False
        assert states["infra_shared"].excluded_line_count == 0
        assert states["infra_shared"].note is None

    def test_r3_excluded_line_is_in_no_bucket_sum(self):
        lines = [
            _line(resource_type=RT_VM, category="Virtual Machine", method="computed", amount_usd=10.0),
            _line(resource_type=RT_COGNITIVE_ACCOUNT, category="Azure OpenAI -- gpt-4o", method="computed", amount_usd=999.0),
        ]
        states, details = classify_and_aggregate(_report(lines))
        totals = {b: s.amount_usd for b, s in states.items()}
        assert Decimal("999.0000") not in totals.values()
        assert totals["infra_shared"] == Decimal("10.0000")
        assert totals["infra_storage"] == Decimal("0")
        assert totals["data_pipeline"] == Decimal("0")
        # but it IS still present in the detail list, bucket=None, for R3/R6 audit
        excluded = [d for d in details if d.bucket is None]
        assert len(excluded) == 1
        assert excluded[0].amount_usd == Decimal("999.0000")

    def test_bucket_bill_state_outcome_is_always_computed(self):
        lines = [_line(resource_type=RT_VM, category="Virtual Machine", method="computed", amount_usd=1.0)]
        states, _details = classify_and_aggregate(_report(lines))
        for state in states.values():
            assert state.outcome == "computed"
            assert isinstance(state, BucketBillState)


# --------------------------------------------------------------------------
# BucketBillState.__post_init__ invariant enforcement -- qa-engineer finding
# against AC3's consumption of this dataclass: a malformed BucketBillState
# (e.g. outcome="computed" with amount_usd=None) previously crashed deep
# inside _compute_pool with an opaque `TypeError: conversion from NoneType to
# Decimal is not supported` instead of failing loudly at construction.
# Mirrors CostFactRow's / DataPipelineCostFact's own __post_init__ pattern.
# --------------------------------------------------------------------------

class TestBucketBillStatePostInitInvariants:
    def test_computed_with_none_amount_raises_value_error(self):
        """The exact reproduction from the qa-engineer report: outcome=
        'computed' with amount_usd=None must fail loudly at construction,
        never reach _compute_pool as a TypeError."""
        with pytest.raises(ValueError):
            BucketBillState(
                outcome="computed", amount_usd=None, numerator_degraded=False,
                excluded_line_count=0, note=None,
            )

    def test_blocked_with_non_none_amount_raises_value_error(self):
        with pytest.raises(ValueError):
            BucketBillState(
                outcome="blocked", amount_usd=Decimal("10.00"), numerator_degraded=False,
                excluded_line_count=0, note="some reason",
            )

    def test_blocked_without_a_note_raises_value_error(self):
        with pytest.raises(ValueError):
            BucketBillState(
                outcome="blocked", amount_usd=None, numerator_degraded=False,
                excluded_line_count=0, note=None,
            )

    def test_blocked_with_empty_string_note_raises_value_error(self):
        with pytest.raises(ValueError):
            BucketBillState(
                outcome="blocked", amount_usd=None, numerator_degraded=False,
                excluded_line_count=0, note="",
            )

    def test_unknown_outcome_raises_value_error(self):
        with pytest.raises(ValueError):
            BucketBillState(
                outcome="pending", amount_usd=None, numerator_degraded=False,
                excluded_line_count=0, note=None,
            )

    def test_numerator_degraded_inconsistent_with_excluded_line_count_raises(self):
        with pytest.raises(ValueError):
            BucketBillState(
                outcome="computed", amount_usd=Decimal("1.00"), numerator_degraded=True,
                excluded_line_count=0, note="claims degraded but nothing excluded",
            )
        with pytest.raises(ValueError):
            BucketBillState(
                outcome="computed", amount_usd=Decimal("1.00"), numerator_degraded=False,
                excluded_line_count=2, note=None,
            )

    def test_valid_blocked_state_constructs_without_raising(self):
        state = BucketBillState(
            outcome="blocked", amount_usd=None, numerator_degraded=False,
            excluded_line_count=0, note="AZURE_SUBSCRIPTION_ID not set",
        )
        assert state.outcome == "blocked"

    def test_valid_computed_degraded_state_with_note_constructs_without_raising(self):
        """A computed-but-degraded bucket legitimately carries a non-null
        note (the caveat text) -- this must NOT be treated as a violation,
        unlike CostFactRow's fully-symmetric is_blocked==bool(reason) check."""
        state = BucketBillState(
            outcome="computed", amount_usd=Decimal("0"), numerator_degraded=True,
            excluded_line_count=1, note="1 unavailable Azure resource line excluded ...",
        )
        assert state.outcome == "computed"
        assert state.note is not None

    def test_from_manual_blocked_still_constructs_via_post_init(self):
        """Regression guard: AC3's BucketBillState.from_manual adapter must
        still work under the new __post_init__ -- it already validates its
        own input strictly and produces internally-consistent states."""
        state = BucketBillState.from_manual(("blocked", "no manual_bill_total entered"))
        assert state.outcome == "blocked"
        assert state.amount_usd is None
        assert state.note == "no manual_bill_total entered"

    def test_from_manual_computed_still_constructs_via_post_init(self):
        state = BucketBillState.from_manual(("computed", Decimal("42.00")))
        assert state.outcome == "computed"
        assert state.amount_usd == Decimal("42.00")
        assert state.note is None


# --------------------------------------------------------------------------
# AC5 -- a bucket whose sum is $0 solely because >=1 line was unavailable is
# outcome="computed", amount_usd=0, numerator_degraded=True -- NOT blocked.
# Proven for data_pipeline with only the Databricks unavailable line (R9).
# --------------------------------------------------------------------------

class TestAC5UnavailableOnlyBucketIsComputedZeroDegraded:
    def test_data_pipeline_with_only_databricks_unavailable(self):
        databricks_line = _line(
            resource_name="(Databricks workspace)",
            resource_group="databricks",
            resource_type=RT_DATABRICKS,
            category="Azure Databricks -- DBU consumption",
            method="unavailable",
            amount_usd=None,
            note="Missing required env var(s): DATABRICKS_HOST, DATABRICKS_TOKEN",
        )
        other_bucket_line = _line(resource_type=RT_VM, category="Virtual Machine", method="computed", amount_usd=42.0)
        states, details = classify_and_aggregate(_report([databricks_line, other_bucket_line]))

        pipeline = states["data_pipeline"]
        assert pipeline.outcome == "computed"
        assert pipeline.amount_usd == Decimal("0")
        assert pipeline.numerator_degraded is True
        assert pipeline.excluded_line_count == 1
        assert pipeline.note is not None and "understate" in pipeline.note

        # named in resource_detail for the gaps view (R6) -- resource_name/note present
        pipeline_details = [d for d in details if d.bucket == "data_pipeline"]
        assert len(pipeline_details) == 1
        assert pipeline_details[0].resource_name == "(Databricks workspace)"
        assert pipeline_details[0].method == "unavailable"
        assert "DATABRICKS_TOKEN" in pipeline_details[0].note

    def test_single_empty_bucket_amid_nonempty_others_is_computed_zero_not_degraded(self):
        """D4: a bucket that legitimately has zero lines (while others don't)
        is Computed-$0, un-degraded -- distinct from AC5's degraded-$0 case."""
        lines = [_line(resource_type=RT_VM, category="Virtual Machine", method="computed", amount_usd=1.0)]
        states, _details = classify_and_aggregate(_report(lines))
        storage = states["infra_storage"]
        assert storage.outcome == "computed"
        assert storage.amount_usd == Decimal("0")
        assert storage.numerator_degraded is False
        assert storage.note is None

    def test_whole_report_empty_raises_azure_report_error_not_blocked_bucket_state(self):
        """D4: the WHOLE report returning zero lines (not just one bucket) is
        a discovery anomaly, not a real all-zero bill -- raises
        AzureReportError rather than returning any BucketBillState at all."""
        with pytest.raises(AzureReportError):
            classify_and_aggregate(_report([]))


# --------------------------------------------------------------------------
# AC6 -- exactly one build_live_report call per run, memoized across all
# three bucket calls; re-raises MissingCredentialError/AzureReportError
# without re-hitting Azure; resource_detail returns every mapped line PLUS
# the R3-excluded lines (bucket=None).
# --------------------------------------------------------------------------

class TestAC6MemoizingProvider:
    def _provider(self, report_builder, subscription_id="sub-1", resource_groups=None):
        return AzureBucketReportProvider(
            subscription_id_getter=lambda: subscription_id,
            resource_groups_getter=lambda: resource_groups,
            report_builder=report_builder,
        )

    def test_exactly_one_build_live_report_call_across_three_bucket_calls(self):
        calls = []

        def counting_report_builder(subscription_id, period_ym, resource_groups):
            calls.append((subscription_id, period_ym, resource_groups))
            return _report([_line(resource_type=RT_VM, category="Virtual Machine", method="computed", amount_usd=1.0)])

        provider = self._provider(counting_report_builder)
        for bucket in BUCKETS:
            provider.bill_state_for(PERIOD, bucket)
        assert len(calls) == 1
        assert calls[0] == ("sub-1", "2026-07", None)

    def test_resource_detail_does_not_trigger_a_second_call(self):
        calls = []

        def counting_report_builder(subscription_id, period_ym, resource_groups):
            calls.append(1)
            return _report([_line(resource_type=RT_VM, category="Virtual Machine", method="computed", amount_usd=1.0)])

        provider = self._provider(counting_report_builder)
        provider.bill_state_for(PERIOD, "infra_shared")
        provider.bill_state_for(PERIOD, "infra_storage")
        provider.resource_detail(PERIOD)
        assert len(calls) == 1

    def test_missing_credential_error_is_reraised_without_rehitting_azure(self):
        calls = []

        def failing_subscription_id_getter():
            calls.append(1)
            raise MissingAzureCredentialError("AZURE_SUBSCRIPTION_ID is not set")

        report_calls = []

        def report_builder(subscription_id, period_ym, resource_groups):
            report_calls.append(1)
            return _report([])

        provider = AzureBucketReportProvider(
            subscription_id_getter=failing_subscription_id_getter,
            resource_groups_getter=lambda: None,
            report_builder=report_builder,
        )
        with pytest.raises(MissingCredentialError):
            provider.bill_state_for(PERIOD, "infra_shared")
        with pytest.raises(MissingCredentialError):
            provider.bill_state_for(PERIOD, "infra_storage")
        with pytest.raises(MissingCredentialError):
            provider.resource_detail(PERIOD)

        assert len(calls) == 1  # subscription_id_getter only ever invoked once
        assert len(report_calls) == 0  # never got as far as build_live_report

    def test_worker_config_missing_azure_credential_error_normalized_to_sonic_type(self):
        """The getter AC4 will actually wire in (worker.config.get_azure_
        subscription_id) raises its OWN (non-Sonic) exception type on
        absence -- the provider must normalize it so every caller sees the
        same R7 contract regardless of which layer detected the absence."""

        def failing_subscription_id_getter():
            raise MissingAzureCredentialError("AZURE_SUBSCRIPTION_ID is not set in the environment or .env.")

        provider = AzureBucketReportProvider(
            subscription_id_getter=failing_subscription_id_getter,
            resource_groups_getter=lambda: None,
        )
        with pytest.raises(MissingCredentialError) as excinfo:
            provider.bill_state_for(PERIOD, "infra_shared")
        assert not isinstance(excinfo.value, MissingAzureCredentialError)

    def test_azure_report_error_is_reraised_without_rehitting_azure(self):
        calls = []

        def flaky_report_builder(subscription_id, period_ym, resource_groups):
            calls.append(1)
            raise RuntimeError("HTTP 503 from Azure Monitor")

        provider = self._provider(flaky_report_builder)
        with pytest.raises(AzureReportError):
            provider.bill_state_for(PERIOD, "infra_shared")
        with pytest.raises(AzureReportError):
            provider.bill_state_for(PERIOD, "data_pipeline")
        assert len(calls) == 1  # cached failure, no second hit

    def test_azure_report_error_raised_directly_is_preserved_and_cached(self):
        calls = []

        def report_builder(subscription_id, period_ym, resource_groups):
            calls.append(1)
            raise AzureReportError("Azure Monitor timeout")

        provider = self._provider(report_builder)
        with pytest.raises(AzureReportError):
            provider.bill_state_for(PERIOD, "infra_shared")
        with pytest.raises(AzureReportError):
            provider.bill_state_for(PERIOD, "infra_shared")
        assert len(calls) == 1

    def test_unmapped_azure_line_error_propagates_distinctly_and_is_cached(self):
        def report_builder(subscription_id, period_ym, resource_groups):
            return _report([_line(resource_type="Microsoft.Fake/thing", category="x", method="computed", amount_usd=1.0)])

        provider = self._provider(report_builder)
        with pytest.raises(UnmappedAzureLineError):
            provider.bill_state_for(PERIOD, "infra_shared")
        with pytest.raises(UnmappedAzureLineError):
            provider.bill_state_for(PERIOD, "infra_shared")

    def test_resource_detail_returns_every_mapped_line_plus_r3_excluded(self):
        lines = [
            _line(resource_type=RT_VM, category="Virtual Machine", method="computed", amount_usd=1.0),
            _line(resource_type=RT_STORAGE_ACCOUNT, category="Storage account -- Blob capacity", method="computed", amount_usd=2.0),
            _line(resource_type=RT_COGNITIVE_ACCOUNT, category="Azure OpenAI -- gpt-4o", method="computed", amount_usd=3.0),
        ]

        def report_builder(subscription_id, period_ym, resource_groups):
            return _report(lines)

        provider = self._provider(report_builder)
        details = provider.resource_detail(PERIOD)
        assert len(details) == 3
        buckets_seen = {d.bucket for d in details}
        assert buckets_seen == {"infra_shared", "infra_storage", None}
        assert all(isinstance(d, AzureLineDetail) for d in details)

    def test_bill_state_for_rejects_unknown_bucket(self):
        provider = self._provider(lambda *a: _report([_line()]))
        with pytest.raises(ValueError):
            provider.bill_state_for(PERIOD, "not_a_real_bucket")

    def test_different_periods_are_not_conflated(self):
        """Defensive: two distinct periods on the same provider instance each
        get their own cache slot rather than silently reusing stale data."""
        calls = []

        def report_builder(subscription_id, period_ym, resource_groups):
            calls.append(period_ym)
            amount = 10.0 if period_ym == "2026-07" else 20.0
            return _report([_line(resource_type=RT_VM, category="Virtual Machine", method="computed", amount_usd=amount)])

        provider = self._provider(report_builder)
        july_state = provider.bill_state_for(date(2026, 7, 1), "infra_shared")
        august_state = provider.bill_state_for(date(2026, 8, 1), "infra_shared")
        assert july_state.amount_usd == Decimal("10.0000")
        assert august_state.amount_usd == Decimal("20.0000")
        assert calls == ["2026-07", "2026-08"]


# --------------------------------------------------------------------------
# AC7 -- import audit (R12): no import of/reference to worker.db.sonic /
# open_sonic_connection / SONIC_DATABASE / psycopg2 in this module; reusing
# sonic_source_adapters.MissingCredentialError does not transitively load the
# Sonic connection helper (its import is function-local in SonicDB.__init__).
# --------------------------------------------------------------------------

class TestAC7ImportSafetyAudit:
    FORBIDDEN_SUBSTRINGS = (
        "worker.db.sonic",
        "open_sonic_connection",
        "SONIC_DATABASE",
        "psycopg2",
    )

    def test_azure_infra_cost_source_has_no_forbidden_sonic_references(self):
        import app.compute.azure_infra_cost as module

        source = inspect.getsource(module)
        for forbidden in self.FORBIDDEN_SUBSTRINGS:
            assert forbidden not in source, f"found forbidden reference {forbidden!r} in azure_infra_cost.py"

    def test_missing_credential_error_import_is_module_level_and_safe(self):
        """MissingCredentialError itself (the class we import) must be a
        module-level symbol in sonic_source_adapters.py -- confirms the name
        we import is the real class, not something requiring the Sonic
        connection machinery to resolve."""
        assert MissingCredentialError is sonic_source_adapters.MissingCredentialError

    def test_sonic_connection_import_is_function_local_not_module_level(self):
        """Statically verifies (via AST, not just 'it currently works') that
        sonic_source_adapters.py's `from worker.db.sonic import
        open_sonic_connection` / `from worker.config import
        MissingSonicCredentialError` are nested inside a function body (
        SonicDB.__init__), never at module top level -- which is exactly why
        importing MissingCredentialError from this module does not
        transitively import worker.db.sonic."""
        source = inspect.getsource(sonic_source_adapters)
        tree = ast.parse(source)

        module_level_imported_names = set()
        for node in tree.body:  # only true top-level statements
            if isinstance(node, ast.ImportFrom):
                for alias in node.names:
                    module_level_imported_names.add(f"{node.module}.{alias.name}")
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    module_level_imported_names.add(alias.name)

        assert "worker.db.sonic.open_sonic_connection" not in module_level_imported_names
        assert not any(name.startswith("worker.db.sonic") for name in module_level_imported_names)

        # Positive control: confirm the import genuinely exists somewhere in the file
        # (nested), so this isn't a false negative from the helper mis-parsing the file.
        assert "from worker.db.sonic import open_sonic_connection" in source

    def test_importing_azure_infra_cost_does_not_require_worker_db_sonic_module(self, monkeypatch):
        """Belt-and-suspenders dynamic check: force worker.db.sonic to fail
        to import, then re-import app.compute.azure_infra_cost fresh and
        confirm it still succeeds -- proving no code path in this module (or
        in the sonic_source_adapters.MissingCredentialError symbol it
        imports) touches worker.db.sonic at import time."""
        import importlib
        import sys

        poisoned = object()

        # Remove the already-imported real module and salt sys.modules so any
        # accidental `import worker.db.sonic` during re-import raises loudly.
        for name in list(sys.modules):
            if name == "worker.db.sonic" or name.startswith("worker.db.sonic."):
                monkeypatch.delitem(sys.modules, name, raising=False)

        class ExplodingFinder:
            def find_module(self, fullname, path=None):
                if fullname == "worker.db.sonic":
                    raise AssertionError(
                        "app.compute.azure_infra_cost must not import worker.db.sonic"
                    )
                return None

        finder = ExplodingFinder()
        sys.meta_path.insert(0, finder)
        try:
            for name in list(sys.modules):
                if name == "app.compute.azure_infra_cost":
                    monkeypatch.delitem(sys.modules, name, raising=False)
            module = importlib.import_module("app.compute.azure_infra_cost")
            assert module.MissingCredentialError is sonic_source_adapters.MissingCredentialError
        finally:
            sys.meta_path.remove(finder)
        del poisoned


# --------------------------------------------------------------------------
# QA regression fix (2026-07-20, AC4 completion pass): `AzureInfraCostSource
# .build()` bounds `poc_azure_cost_usage.build_live_report` with
# `AZURE_BUILD_TIMEOUT_SECONDS`, converting an indefinite hang (confirmed
# live in this environment: a real Azure network stall never returns and
# never raises) into a raised `AzureReportError` -- which run_cells's
# existing per-cell isolation (R7) already knows how to convert into a
# Blocked cell for the three Azure-fed categories. Both tests below patch
# `AZURE_BUILD_TIMEOUT_SECONDS` down to a tiny value so this test class
# itself stays fast (milliseconds), never actually waiting out the real
# production default.
# --------------------------------------------------------------------------

class TestAzureBuildTimeoutGuard:
    """NOTE on how the timeout constant is patched: a plain `import
    app.compute.azure_infra_cost as azure_infra_cost_mod` followed by
    `monkeypatch.setattr(azure_infra_cost_mod, "AZURE_BUILD_TIMEOUT_SECONDS",
    ...)` is fragile IN THIS FILE specifically -- a sibling test
    (TestAC7ImportSafetyAudit::test_importing_azure_infra_cost_does_not_
    require_worker_db_sonic_module, above) deliberately deletes this module
    from `sys.modules` and re-imports it fresh (a NEW module object) as part
    of its own import-safety proof, and does not restore the original
    afterward. When these tests run as part of the whole file (not in
    isolation), a later plain `import ... as azure_infra_cost_mod` picks up
    that FRESH module object, while `AzureInfraCostSource` (imported at this
    file's top, before any test ran) still points at the ORIGINAL module's
    class -- so patching the fresh module's attribute would silently patch
    the WRONG namespace and this test would falsely pass/fail depending on
    run order (caught exactly this way while writing this fix: passed in
    isolation, failed as part of the full file). Patching
    `AzureInfraCostSource.build.__globals__` directly -- the literal dict
    Python resolves the bare `AZURE_BUILD_TIMEOUT_SECONDS` global name
    against at call time -- sidesteps the ambiguity entirely, regardless of
    which module object `sys.modules` currently holds.
    """

    def test_a_hung_build_live_report_raises_azurereporterror_instead_of_hanging(self, monkeypatch):
        """The core regression proof: a `build_live_report` stand-in that
        sleeps well past the (patched-down) timeout must result in
        `AzureInfraCostSource.build()` raising `AzureReportError` -- not
        hanging -- and must do so close to the timeout window, not close to
        the fake's full sleep duration (proving the call actually returned
        early rather than coincidentally finishing at the same time)."""
        import time

        monkeypatch.setitem(AzureInfraCostSource.build.__globals__, "AZURE_BUILD_TIMEOUT_SECONDS", 0.05)

        hang_seconds = 2.0

        def _hanging_build_live_report(subscription_id, period, resource_groups):
            time.sleep(hang_seconds)
            return _report([])  # never actually reached within the test's timeout window

        monkeypatch.setattr(poc, "build_live_report", _hanging_build_live_report)

        source = AzureInfraCostSource(subscription_id="sub-1", resource_groups=None)

        started = time.monotonic()
        with pytest.raises(AzureReportError) as excinfo:
            source.build("2026-07")
        elapsed = time.monotonic() - started

        assert "exceeded 0s" in str(excinfo.value)  # 0.05s timeout, formatted to whole seconds
        assert elapsed < (hang_seconds / 2), (
            f"build() took {elapsed:.3f}s -- expected it to return promptly at the ~0.05s "
            f"timeout boundary, not wait anywhere close to the fake's {hang_seconds}s sleep"
        )

    def test_successful_build_within_the_timeout_is_unaffected_no_added_latency(self, monkeypatch):
        """The happy path: a normal, fast `build_live_report` call must
        still return its real result through the timeout-guarded `build()`,
        with no material added latency and no change in return value --
        proving the wrapper is a pure bound, not a behavior change, on the
        path that matters for every real successful run."""
        import time

        # Patched down too (see the class docstring for why __globals__,
        # not a module attribute, is patched), so this test doesn't rely on
        # (or wait anywhere near) the real 120s production default to prove
        # "fast stays fast".
        monkeypatch.setitem(AzureInfraCostSource.build.__globals__, "AZURE_BUILD_TIMEOUT_SECONDS", 5.0)

        expected_report = _report(
            [_line(resource_type=RT_VM, category="Virtual Machine", method="computed", amount_usd=1.0)]
        )
        captured = {}

        def _fast_build_live_report(subscription_id, period, resource_groups):
            captured["args"] = (subscription_id, period, resource_groups)
            return expected_report

        monkeypatch.setattr(poc, "build_live_report", _fast_build_live_report)

        source = AzureInfraCostSource(subscription_id="sub-1", resource_groups=["rg1"])
        started = time.monotonic()
        result = source.build("2026-07")
        elapsed = time.monotonic() - started

        assert result is expected_report
        assert captured["args"] == ("sub-1", "2026-07", ["rg1"])
        assert elapsed < 1.0, f"build() took {elapsed:.3f}s on the happy path -- unexpected added latency"

    def test_azure_build_timeout_seconds_is_a_sane_positive_default(self):
        """Documentation-level sanity check on the shipped default (not the
        patched-down test values above): a positive, minutes-scale constant
        -- generous enough for a real multi-resource subscription scan
        (RK-AZ-4), not an accidental few-millisecond value that would make
        every real run spuriously Block."""
        default_timeout = AzureInfraCostSource.build.__globals__["AZURE_BUILD_TIMEOUT_SECONDS"]
        assert default_timeout > 10
        assert default_timeout < 3600  # sub-hour, not "forever"


class TestAzureBuildRetryOnTransientError:
    """AUDIT_2026-07-26.md finding #9 fix: `build()` retries the ENTIRE
    `build_live_report(...)` call up to `AZURE_BUILD_MAX_ATTEMPTS` times, but
    ONLY for genuinely transient failures (`requests.exceptions.
    ConnectionError`/`Timeout`, or an `HTTPError` with a 429/5xx response) --
    everything else must raise immediately, on the first attempt, unchanged
    from this method's pre-fix behavior.

    Same `__globals__`-patching gotcha as `TestAzureBuildTimeoutGuard` above
    (read that class's docstring): a sibling test elsewhere in this file
    deletes this module from `sys.modules` and re-imports it, so module-level
    constants are patched via `AzureInfraCostSource.build.__globals__`, never
    a plain `monkeypatch.setattr(module, ...)`. Backoff constants are patched
    down to ~0 here so these tests don't actually sleep for real seconds.
    """

    def _zero_backoff(self, monkeypatch, max_attempts=3):
        monkeypatch.setitem(
            AzureInfraCostSource.build.__globals__, "AZURE_BUILD_MAX_ATTEMPTS", max_attempts
        )
        monkeypatch.setitem(
            AzureInfraCostSource.build.__globals__, "AZURE_BUILD_RETRY_BACKOFF_BASE_SECONDS", 0.0
        )
        # Generous enough to never fire in these tests (they don't hang) --
        # only the retry constants above are under test here.
        monkeypatch.setitem(AzureInfraCostSource.build.__globals__, "AZURE_BUILD_TIMEOUT_SECONDS", 5.0)

    def test_transient_error_is_retried_then_succeeds(self, monkeypatch):
        """A `build_live_report` stand-in that raises a transient
        `ConnectionError` (N-1) times then succeeds on the final attempt: the
        real report is eventually returned and the stand-in is called
        exactly `AZURE_BUILD_MAX_ATTEMPTS` times (2 failures + 1 success)."""
        self._zero_backoff(monkeypatch, max_attempts=3)

        expected_report = _report(
            [_line(resource_type=RT_VM, category="Virtual Machine", method="computed", amount_usd=1.0)]
        )
        calls = {"count": 0}

        def _flaky_build_live_report(subscription_id, period, resource_groups):
            calls["count"] += 1
            if calls["count"] < 3:
                raise requests.exceptions.ConnectionError("transient blip")
            return expected_report

        monkeypatch.setattr(poc, "build_live_report", _flaky_build_live_report)

        source = AzureInfraCostSource(subscription_id="sub-1", resource_groups=None)
        result = source.build("2026-07")

        assert result is expected_report
        assert calls["count"] == 3

    def test_non_transient_error_raises_immediately_with_no_retry(self, monkeypatch):
        """A stand-in that raises a plain `ValueError` (a permanent/logic
        error, not a transient one) must raise immediately on the first
        attempt -- no retry -- and the stand-in must be called exactly
        once."""
        self._zero_backoff(monkeypatch, max_attempts=3)

        calls = {"count": 0}

        def _permanently_broken_build_live_report(subscription_id, period, resource_groups):
            calls["count"] += 1
            raise ValueError("not a transient failure")

        monkeypatch.setattr(poc, "build_live_report", _permanently_broken_build_live_report)

        source = AzureInfraCostSource(subscription_id="sub-1", resource_groups=None)
        with pytest.raises(ValueError, match="not a transient failure"):
            source.build("2026-07")

        assert calls["count"] == 1

    def test_non_transient_http_403_raises_immediately_with_no_retry(self, monkeypatch):
        """A non-429 4xx `HTTPError` (e.g. a 403) is treated as permanent,
        not transient -- must raise immediately, no retry."""
        self._zero_backoff(monkeypatch, max_attempts=3)

        calls = {"count": 0}
        response = requests.Response()
        response.status_code = 403

        def _forbidden_build_live_report(subscription_id, period, resource_groups):
            calls["count"] += 1
            raise requests.exceptions.HTTPError("403 forbidden", response=response)

        monkeypatch.setattr(poc, "build_live_report", _forbidden_build_live_report)

        source = AzureInfraCostSource(subscription_id="sub-1", resource_groups=None)
        with pytest.raises(requests.exceptions.HTTPError, match="403 forbidden"):
            source.build("2026-07")

        assert calls["count"] == 1

    def test_transient_error_exhausting_all_attempts_raises_original_unwrapped(self, monkeypatch):
        """A stand-in that ALWAYS raises a transient error: after exhausting
        `AZURE_BUILD_MAX_ATTEMPTS` attempts, the original exception type and
        message are what's ultimately raised, completely unwrapped, and the
        stand-in was called exactly `AZURE_BUILD_MAX_ATTEMPTS` times."""
        self._zero_backoff(monkeypatch, max_attempts=3)

        calls = {"count": 0}

        def _always_transient_build_live_report(subscription_id, period, resource_groups):
            calls["count"] += 1
            raise requests.exceptions.Timeout("always times out")

        monkeypatch.setattr(poc, "build_live_report", _always_transient_build_live_report)

        source = AzureInfraCostSource(subscription_id="sub-1", resource_groups=None)
        with pytest.raises(requests.exceptions.Timeout, match="always times out"):
            source.build("2026-07")

        assert calls["count"] == 3

    def test_http_5xx_and_429_are_treated_as_transient(self, monkeypatch):
        """Direct unit check of the transient-classification helper itself
        for the boundary values this ticket calls out: 429 and the 5xx
        range are transient; other 4xx codes are not."""
        from app.compute.azure_infra_cost import _is_transient_azure_error

        def _http_error(status_code):
            response = requests.Response()
            response.status_code = status_code
            return requests.exceptions.HTTPError(f"{status_code}", response=response)

        assert _is_transient_azure_error(_http_error(429)) is True
        assert _is_transient_azure_error(_http_error(500)) is True
        assert _is_transient_azure_error(_http_error(503)) is True
        assert _is_transient_azure_error(_http_error(599)) is True
        assert _is_transient_azure_error(_http_error(404)) is False
        assert _is_transient_azure_error(_http_error(400)) is False
        assert _is_transient_azure_error(requests.exceptions.ConnectionError("x")) is True
        assert _is_transient_azure_error(requests.exceptions.Timeout("x")) is True
        assert _is_transient_azure_error(ValueError("x")) is False

    def test_azure_build_retry_constants_are_sane_defaults(self):
        """Documentation-level sanity check on the shipped defaults (not the
        patched-down test values above): a small, bounded attempt count and
        a short backoff base, comfortably inside `AZURE_BUILD_TIMEOUT_SECONDS`
        for a normal transient blip."""
        max_attempts = AzureInfraCostSource.build.__globals__["AZURE_BUILD_MAX_ATTEMPTS"]
        backoff_base = AzureInfraCostSource.build.__globals__["AZURE_BUILD_RETRY_BACKOFF_BASE_SECONDS"]
        assert 1 < max_attempts <= 5
        assert 0 < backoff_base <= 10


# --------------------------------------------------------------------------
# BC3 (spec 003, specs/003-daily-granularity-and-llm-vendor-split/) --
# `AzureDailyBucketReportProvider`, the day-grain sibling of
# `AzureBucketReportProvider` (DG-AZ-DAYGRAIN Option 5a; plan.md C5).
#
# Acceptance criterion 1: yields a per-DAY `BucketBillState` for each of
# infra_storage/infra_shared/data_pipeline, memoized per (day, bucket) per
# run, with the four-state honesty model (computed/approximate/assumed/
# unavailable) and the pool_degraded numerator extension (ADR-0030)
# preserved unchanged at day grain.
#
# These are pure unit tests -- no DB, no network, no real Azure call -- same
# convention as TestAC6MemoizingProvider above: a counting fake
# `report_builder` stands in for `poc_azure_cost_usage.build_live_report`.
# --------------------------------------------------------------------------


class TestBC3DailyBucketReportProvider:
    def _provider(self, report_builder, subscription_id="sub-1", resource_groups=None):
        return AzureDailyBucketReportProvider(
            subscription_id_getter=lambda: subscription_id,
            resource_groups_getter=lambda: resource_groups,
            report_builder=report_builder,
        )

    def test_is_a_subclass_of_the_month_grain_provider(self):
        """States the inheritance relationship this ticket chose (a sibling
        subclass, not a from-scratch reimplementation) as an explicit,
        checkable fact, not just prose."""
        assert issubclass(AzureDailyBucketReportProvider, AzureBucketReportProvider)

    def test_period_key_passed_to_build_live_report_is_day_shaped_not_month_shaped(self):
        """The core BC3 proof: a `date` handed to `bill_state_for` must reach
        the report_builder as a YYYY-MM-DD string (a single-day window,
        Option 5a) -- NOT the YYYY-MM month string the base class's
        `AzureBucketReportProvider` would produce for the exact same date."""
        calls = []

        def report_builder(subscription_id, period_str, resource_groups):
            calls.append(period_str)
            return _report([_line(resource_type=RT_VM, category="Virtual Machine", method="computed", amount_usd=1.0)])

        provider = self._provider(report_builder)
        provider.bill_state_for(date(2026, 7, 15), "infra_shared")
        assert calls == ["2026-07-15"]

    def test_two_different_days_in_the_same_month_are_not_conflated(self):
        """The whole point of the day-grain sibling: two distinct days that
        would collapse onto ONE cache entry / ONE build_live_report call
        under the month-grain base class must each get their own cache slot
        and their own scan here."""
        calls = []

        def report_builder(subscription_id, period_str, resource_groups):
            calls.append(period_str)
            amount = 10.0 if period_str == "2026-07-15" else 20.0
            return _report([_line(resource_type=RT_VM, category="Virtual Machine", method="computed", amount_usd=amount)])

        provider = self._provider(report_builder)
        day_15_state = provider.bill_state_for(date(2026, 7, 15), "infra_shared")
        day_16_state = provider.bill_state_for(date(2026, 7, 16), "infra_shared")

        assert day_15_state.amount_usd == Decimal("10.0000")
        assert day_16_state.amount_usd == Decimal("20.0000")
        assert calls == ["2026-07-15", "2026-07-16"], (
            "two distinct days in the same month must each trigger their own "
            "build_live_report call -- proving they are not conflated onto one "
            "month-wide cache entry the way the base class deliberately collapses them"
        )

    def test_same_day_is_memoized_across_all_three_bucket_calls_and_resource_detail(self):
        """AC1: 'memoized per (day, bucket) per run' -- exactly one
        build_live_report call for a given day, reused across every bucket
        AND resource_detail, mirroring the base class's AC6 guarantee."""
        calls = []

        def report_builder(subscription_id, period_str, resource_groups):
            calls.append(period_str)
            return _report([_line(resource_type=RT_VM, category="Virtual Machine", method="computed", amount_usd=1.0)])

        provider = self._provider(report_builder)
        day = date(2026, 7, 15)
        for bucket in BUCKETS:
            provider.bill_state_for(day, bucket)
        provider.resource_detail(day)

        assert len(calls) == 1
        assert calls[0] == "2026-07-15"

    def test_four_state_honesty_and_pool_degraded_preserved_at_day_grain(self):
        """R4/ADR-0030: a day-grain bucket whose total excludes an
        `unavailable` line must still be Computed (never Blocked/silently
        dropped) with `numerator_degraded=True` and a caveat note -- the
        identical rule `classify_and_aggregate` already enforces at month
        grain, now proven through the day-grain provider specifically (not
        just classify_and_aggregate in isolation)."""
        lines = [
            _line(resource_type=RT_VM, category="Virtual Machine", method="computed", amount_usd=100.0),
            _line(resource_type=RT_VM, category="Virtual Machine", method="approximate", amount_usd=50.0),
            _line(resource_type=RT_VM, category="Virtual Machine", method="unavailable", amount_usd=None),
        ]

        def report_builder(subscription_id, period_str, resource_groups):
            return _report(lines)

        provider = self._provider(report_builder)
        state = provider.bill_state_for(date(2026, 7, 15), "infra_shared")

        assert state.outcome == "computed"
        assert state.amount_usd == Decimal("150.0000")
        assert state.numerator_degraded is True
        assert state.excluded_line_count == 1
        assert state.note is not None and "understate" in state.note

    def test_data_pipeline_databricks_only_unavailable_stays_computed_zero_degraded_at_day_grain(self):
        """ADR-0030 s.4's specific $0-because-unavailable edge, re-proven at
        day grain through the day-grain provider (not just
        classify_and_aggregate directly, as TestAC5 above already does at
        month grain) -- data_pipeline's only line (Databricks) stays
        Computed-$0.00 + pool_degraded, never Blocked, never a silent $0."""
        databricks_line = _line(
            resource_name="(Databricks workspace)", resource_group="databricks",
            resource_type=RT_DATABRICKS, category="Azure Databricks -- DBU consumption",
            method="unavailable", amount_usd=None, note="Missing required env vars",
        )

        def report_builder(subscription_id, period_str, resource_groups):
            return _report([databricks_line])

        provider = self._provider(report_builder)
        state = provider.bill_state_for(date(2026, 7, 15), "data_pipeline")

        assert state.outcome == "computed"
        assert state.amount_usd == Decimal("0")
        assert state.numerator_degraded is True
        assert state.excluded_line_count == 1

    def test_missing_credential_error_is_reraised_and_cached_per_day(self):
        """Inherited failure-caching contract (AC6) must hold for the
        day-grain sibling too: a missing subscription id must Block that
        day's buckets, cached, without re-hitting Azure."""
        report_calls = []

        def report_builder(subscription_id, period_str, resource_groups):
            report_calls.append(1)
            return _report([])

        provider = AzureDailyBucketReportProvider(
            subscription_id_getter=lambda: "",
            resource_groups_getter=lambda: None,
            report_builder=report_builder,
        )
        with pytest.raises(MissingCredentialError):
            provider.bill_state_for(date(2026, 7, 15), "infra_shared")
        with pytest.raises(MissingCredentialError):
            provider.bill_state_for(date(2026, 7, 15), "infra_storage")
        assert len(report_calls) == 0

    def test_azure_report_error_is_reraised_and_cached_per_day_not_per_month(self):
        """A failure on one day must not poison a DIFFERENT day's cache slot
        -- proving the failure cache key is genuinely day-grained, not
        collapsed to month the way the base class's cache key is."""
        calls = []

        def report_builder(subscription_id, period_str, resource_groups):
            calls.append(period_str)
            if period_str == "2026-07-15":
                raise RuntimeError("HTTP 503 from Azure Monitor")
            return _report([_line(resource_type=RT_VM, category="Virtual Machine", method="computed", amount_usd=1.0)])

        provider = self._provider(report_builder)
        with pytest.raises(AzureReportError):
            provider.bill_state_for(date(2026, 7, 15), "infra_shared")
        # A different day in the same month must NOT be poisoned by day 15's failure.
        ok_state = provider.bill_state_for(date(2026, 7, 16), "infra_shared")
        assert ok_state.outcome == "computed"
        assert calls == ["2026-07-15", "2026-07-16"]

    def test_base_class_month_grain_behavior_is_unaffected_by_the_subclass(self):
        """Regression guard: the existing month-grain `AzureBucketReportProvider`
        must still collapse two days in the same month onto ONE cache entry /
        ONE build_live_report call, exactly as before this ticket -- proving
        the new subclass changed nothing about the base class it extends."""
        calls = []

        def report_builder(subscription_id, period_str, resource_groups):
            calls.append(period_str)
            return _report([_line(resource_type=RT_VM, category="Virtual Machine", method="computed", amount_usd=1.0)])

        provider = AzureBucketReportProvider(
            subscription_id_getter=lambda: "sub-1",
            resource_groups_getter=lambda: None,
            report_builder=report_builder,
        )
        provider.bill_state_for(date(2026, 7, 15), "infra_shared")
        provider.bill_state_for(date(2026, 7, 16), "infra_shared")

        assert calls == ["2026-07"], (
            "the base (month-grain) provider must still collapse both days onto the "
            "same '2026-07' cache entry -- unchanged by adding the day-grain sibling"
        )
