"""BC1 acceptance-criteria tests: `app.compute.anthropic_cost` -- the
Anthropic real-total + per-model day adapter, and the memoizing
`AnthropicDayReportProvider`.

Traces: R10, R12, R15, R17, R20 (specs/003-daily-granularity-and-llm-vendor-
split/spec.md); plan.md Component C3; ADR-0032 SS5. Structure/conventions
mirror tests/test_azure_infra_cost.py (AC1/AC7's own test classes) as
closely as the shape allows, per BC1's ticket instruction.

Pure unit tests only -- no DB, no network, no real Anthropic API call.
`AnthropicCostReportClient` is never invoked for real: either
`poc_anthropic_cost_usage.aggregate_total`/`aggregate_by_model` are exercised
directly (via a fake client that still returns real API-shaped `results`
dicts, so the cents->dollars conversion and grouping logic run for real, not
just a hand-summed number), or `AnthropicDayReportProvider` is given a
counting fake `day_report_builder`.
"""
from __future__ import annotations

import ast
import inspect
import time
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import pytest

import poc_anthropic_cost_usage as poc
import sonic_source_adapters
from app.compute.anthropic_cost import (
    ANTHROPIC_DAY_REPORT_TIMEOUT_SECONDS,
    METHOD_ADMIN_API_MODEL,
    AnthropicCostSource,
    AnthropicDayReportProvider,
    MissingCredentialError,
    ModelAmount,
    VendorDataNotYetAvailableError,
    VendorDayReport,
    VendorReportError,
)
from worker.config import MissingLLMAdminCredentialError

DAY = date(2026, 7, 15)


def _result(amount_cents: str, model=None, cost_type="tokens", workspace_id=None, description="d"):
    """One API-shaped Anthropic Cost Report result row -- same shape
    `poc_anthropic_cost_usage.py`'s own docstring documents (verbatim field
    set), so `aggregate_total`/`aggregate_by_model` run against it exactly as
    they would against a real response."""
    return {
        "amount": amount_cents,
        "context_window": "0-200k" if model else None,
        "cost_type": cost_type,
        "currency": "USD",
        "description": description,
        "inference_geo": "global" if model else None,
        "model": model,
        "service_tier": "standard" if model else None,
        "token_type": "uncached_input_tokens" if model else None,
        "workspace_id": workspace_id,
    }


def _make_fake_client_class(
    *, results=None, day_bucket_count=1, pages=1, raise_exc=None, sleep_seconds=0.0, captured=None
):
    """Builds a test-double class matching
    `AnthropicCostReportClient`'s public shape (`__init__(admin_api_key)`,
    `.get_cost_results(starting_at, ending_at, group_by, limit)`), capturing
    constructor/call args into `captured` for assertions -- the same
    monkeypatch-the-class technique tests/test_azure_infra_cost.py uses for
    `poc_azure_cost_usage.build_live_report`."""
    if captured is None:
        captured = {}

    class FakeAnthropicCostReportClient:
        def __init__(self, admin_api_key):
            captured["admin_api_key"] = admin_api_key

        def get_cost_results(self, starting_at, ending_at, group_by, limit):
            captured["call_args"] = (starting_at, ending_at, tuple(group_by), limit)
            if sleep_seconds:
                time.sleep(sleep_seconds)
            if raise_exc is not None:
                raise raise_exc
            return (results if results is not None else [], day_bucket_count, pages)

    return FakeAnthropicCostReportClient, captured


# --------------------------------------------------------------------------
# AC1 -- MissingCredentialError at construction when the Admin API key is absent.
# --------------------------------------------------------------------------

class TestAC1ConstructionRequiresAdminApiKey:
    def test_empty_key_raises_missing_credential_error(self):
        with pytest.raises(MissingCredentialError):
            AnthropicCostSource(admin_api_key="")

    def test_missing_credential_error_is_the_sonic_source_adapters_type(self):
        """R12: 'mirrors sonic_source_adapters.py's pure-live adapter
        contract' -- must be the same class FathomSource/NotionSource/
        AzureInfraCostSource raise, not a look-alike."""
        try:
            AnthropicCostSource(admin_api_key="")
        except MissingCredentialError as exc:
            assert isinstance(exc, sonic_source_adapters.MissingCredentialError)
        else:
            pytest.fail("expected MissingCredentialError")

    def test_none_key_also_raises(self):
        with pytest.raises(MissingCredentialError):
            AnthropicCostSource(admin_api_key=None)

    def test_genuine_key_constructs_without_raising(self):
        source = AnthropicCostSource(admin_api_key="sk-ant-admin01-fake-key")
        assert source.admin_api_key == "sk-ant-admin01-fake-key"


# --------------------------------------------------------------------------
# AC2 -- day_report() calls get_cost_results with a single-day [day, day+1)
# window (NOT build_live_report, per plan F-1), and asserts exactly one
# day-bucket, else raises VendorReportError.
# --------------------------------------------------------------------------

class TestAC2DayReportSingleDayWindow:
    def test_day_report_calls_get_cost_results_with_exact_single_day_window_args(self, monkeypatch):
        FakeClient, captured = _make_fake_client_class(results=[], day_bucket_count=1)
        monkeypatch.setattr(poc, "AnthropicCostReportClient", FakeClient)

        source = AnthropicCostSource(admin_api_key="sk-ant-admin01-fake")
        source.day_report(DAY)

        assert captured["admin_api_key"] == "sk-ant-admin01-fake"
        starting_at, ending_at, group_by, limit = captured["call_args"]
        assert starting_at == datetime(2026, 7, 15, tzinfo=timezone.utc)
        assert ending_at == datetime(2026, 7, 16, tzinfo=timezone.utc)
        assert (ending_at - starting_at) == timedelta(days=1)
        assert group_by == tuple(poc.DEFAULT_GROUP_BY)
        assert limit == 1

    def test_never_calls_build_live_report(self, monkeypatch):
        """F-1: build_live_report is month-aggregating and must not be the
        seam this module uses for a day report."""
        called = {"hit": False}

        def _poison(*args, **kwargs):
            called["hit"] = True
            raise AssertionError("day_report must not call build_live_report")

        monkeypatch.setattr(poc, "build_live_report", _poison)
        FakeClient, _captured = _make_fake_client_class(results=[], day_bucket_count=1)
        monkeypatch.setattr(poc, "AnthropicCostReportClient", FakeClient)

        AnthropicCostSource(admin_api_key="sk-ant-admin01-fake").day_report(DAY)
        assert called["hit"] is False

    def test_day_bucket_count_zero_raises_vendor_report_error(self, monkeypatch):
        FakeClient, _captured = _make_fake_client_class(results=[], day_bucket_count=0)
        monkeypatch.setattr(poc, "AnthropicCostReportClient", FakeClient)

        with pytest.raises(VendorReportError):
            AnthropicCostSource(admin_api_key="sk-ant-admin01-fake").day_report(DAY)

    def test_day_bucket_count_two_raises_vendor_report_error(self, monkeypatch):
        FakeClient, _captured = _make_fake_client_class(results=[], day_bucket_count=2)
        monkeypatch.setattr(poc, "AnthropicCostReportClient", FakeClient)

        with pytest.raises(VendorReportError):
            AnthropicCostSource(admin_api_key="sk-ant-admin01-fake").day_report(DAY)

    def test_day_bucket_count_one_succeeds(self, monkeypatch):
        FakeClient, _captured = _make_fake_client_class(
            results=[_result("1000.00", model="claude-opus-4-8")], day_bucket_count=1
        )
        monkeypatch.setattr(poc, "AnthropicCostReportClient", FakeClient)

        report = AnthropicCostSource(admin_api_key="sk-ant-admin01-fake").day_report(DAY)
        assert report.total_usd == Decimal("10.0000")

    def test_anthropic_cost_report_error_is_wrapped_as_vendor_report_error(self, monkeypatch):
        FakeClient, _captured = _make_fake_client_class(
            raise_exc=poc.AnthropicAuthError("401 Unauthorized: invalid x-api-key")
        )
        monkeypatch.setattr(poc, "AnthropicCostReportClient", FakeClient)

        with pytest.raises(VendorReportError):
            AnthropicCostSource(admin_api_key="sk-ant-admin01-fake").day_report(DAY)

    def test_unforeseen_exception_from_get_cost_results_is_unwrapped(self, monkeypatch):
        """Mirrors AzureInfraCostSource.build's contract: any exception other
        than the vendor's own cost-report error class is re-raised
        completely unwrapped at this layer (the memoizing provider is what
        normalizes it, tested separately below)."""
        FakeClient, _captured = _make_fake_client_class(raise_exc=RuntimeError("boom"))
        monkeypatch.setattr(poc, "AnthropicCostReportClient", FakeClient)

        with pytest.raises(RuntimeError):
            AnthropicCostSource(admin_api_key="sk-ant-admin01-fake").day_report(DAY)


class TestAC2bTodayAndFutureDayGuard:
    """Live-reproduced 2026-07-22 (see anthropic_cost.py's day_report()
    comment): a real Anthropic Admin API probe against the current,
    still-in-progress UTC day fails with a misleading HTTP 400 ("Invalid date
    range: ending date must be after starting date") for EVERY ending_at
    tried (now, now+1min, tomorrow-midnight, a 2-day-forward window) -- the
    real cause is that bucket_width=1d has no bucket for a day that hasn't
    closed yet, not a date-ordering bug. day_report() now detects this
    up front and raises a clear VendorReportError WITHOUT ever calling the
    real client, rather than passing the vendor's confusing raw error
    through."""

    def test_today_raises_vendor_report_error_without_any_network_call(self, monkeypatch):
        FakeClient, captured = _make_fake_client_class(results=[], day_bucket_count=1)
        monkeypatch.setattr(poc, "AnthropicCostReportClient", FakeClient)

        today = datetime.now(timezone.utc).date()
        with pytest.raises(VendorReportError) as excinfo:
            AnthropicCostSource(admin_api_key="sk-ant-admin01-fake").day_report(today)

        assert "not closed" in str(excinfo.value) or "has not closed" in str(excinfo.value)
        assert "call_args" not in captured  # never reached get_cost_results

    def test_future_day_also_raises_vendor_report_error_without_any_network_call(self, monkeypatch):
        FakeClient, captured = _make_fake_client_class(results=[], day_bucket_count=1)
        monkeypatch.setattr(poc, "AnthropicCostReportClient", FakeClient)

        tomorrow = datetime.now(timezone.utc).date() + timedelta(days=1)
        with pytest.raises(VendorReportError):
            AnthropicCostSource(admin_api_key="sk-ant-admin01-fake").day_report(tomorrow)

        assert "call_args" not in captured

    def test_a_genuinely_past_day_is_unaffected_by_the_guard(self, monkeypatch):
        """DAY (2026-07-15) is safely in the past relative to any date this
        suite will run under for the foreseeable future -- the guard must not
        interfere with the normal, already-covered past-day path."""
        FakeClient, captured = _make_fake_client_class(
            results=[_result("1000.00", model="claude-opus-4-8")], day_bucket_count=1
        )
        monkeypatch.setattr(poc, "AnthropicCostReportClient", FakeClient)

        report = AnthropicCostSource(admin_api_key="sk-ant-admin01-fake").day_report(DAY)
        assert report.total_usd == Decimal("10.0000")
        assert "call_args" in captured

    def test_today_raises_the_distinct_not_yet_available_subclass(self, monkeypatch):
        """The crux of the narrow-fallback feature this guard exists to
        support (app.compute.llm_cost): the "day hasn't closed yet" guard
        must raise a DISTINCT, catchable subclass, not just the plain
        `VendorReportError` every other failure path raises."""
        FakeClient, _captured = _make_fake_client_class(results=[], day_bucket_count=1)
        monkeypatch.setattr(poc, "AnthropicCostReportClient", FakeClient)

        today = datetime.now(timezone.utc).date()
        with pytest.raises(VendorDataNotYetAvailableError):
            AnthropicCostSource(admin_api_key="sk-ant-admin01-fake").day_report(today)

    def test_a_genuine_api_failure_raises_the_plain_error_not_the_not_yet_available_subclass(self, monkeypatch):
        """Side-by-side control for the subclass test above: a genuine Admin
        API failure on a past (already-closed) day must NOT be the
        `VendorDataNotYetAvailableError` subclass -- only the specific
        "day hasn't closed yet" guard raises that -- so a caller catching
        the narrow subclass first never accidentally treats a real failure
        as the "safe to estimate" case."""
        FakeClient, _captured = _make_fake_client_class(raise_exc=poc.AnthropicCostReportError("HTTP 500"))
        monkeypatch.setattr(poc, "AnthropicCostReportClient", FakeClient)

        with pytest.raises(VendorReportError) as excinfo:
            AnthropicCostSource(admin_api_key="sk-ant-admin01-fake").day_report(DAY)
        assert not isinstance(excinfo.value, VendorDataNotYetAvailableError)


# --------------------------------------------------------------------------
# AC3 -- VendorDayReport(vendor='anthropic', day, total_usd, by_model=[(model,
# amount, method='admin_api_model')]); sum(by_model) == total_usd within
# rounding (R15/R17).
# --------------------------------------------------------------------------

class TestAC3VendorDayReportShape:
    def _three_model_results(self):
        """Three distinct models reconciling exactly to the day total -- the
        exact model-name flavor (claude-opus-4-8 / claude-haiku-4-5-20251001
        / claude-sonnet-4-6) mirrors the live-probe-confirmed sample cited in
        this ticket's handoff (real day reconciled with these three models,
        no leftover); the dollar amounts here are this test's own synthetic
        round numbers, not the live sample's actual figures."""
        return [
            _result("1000.00", model="claude-opus-4-8"),
            _result("200.00", model="claude-haiku-4-5-20251001"),
            _result("50.00", model="claude-sonnet-4-6"),
        ]

    def test_returns_vendor_day_report_with_expected_fields(self, monkeypatch):
        FakeClient, _captured = _make_fake_client_class(
            results=self._three_model_results(), day_bucket_count=1
        )
        monkeypatch.setattr(poc, "AnthropicCostReportClient", FakeClient)

        report = AnthropicCostSource(admin_api_key="sk-ant-admin01-fake").day_report(DAY)

        assert isinstance(report, VendorDayReport)
        assert report.vendor == "anthropic"
        assert report.day == DAY
        assert report.total_usd == Decimal("12.5000")
        assert isinstance(report.total_usd, Decimal)

    def test_sum_by_model_equals_total_usd_within_rounding(self, monkeypatch):
        FakeClient, _captured = _make_fake_client_class(
            results=self._three_model_results(), day_bucket_count=1
        )
        monkeypatch.setattr(poc, "AnthropicCostReportClient", FakeClient)

        report = AnthropicCostSource(admin_api_key="sk-ant-admin01-fake").day_report(DAY)
        model_sum = sum((amount for _model, amount, _method in report.by_model), Decimal("0"))
        assert model_sum == report.total_usd
        assert {m for m, _a, _me in report.by_model} == {
            "claude-opus-4-8",
            "claude-haiku-4-5-20251001",
            "claude-sonnet-4-6",
        }

    def test_by_model_entries_carry_method_admin_api_model(self, monkeypatch):
        FakeClient, _captured = _make_fake_client_class(
            results=self._three_model_results(), day_bucket_count=1
        )
        monkeypatch.setattr(poc, "AnthropicCostReportClient", FakeClient)

        report = AnthropicCostSource(admin_api_key="sk-ant-admin01-fake").day_report(DAY)
        assert all(method == METHOD_ADMIN_API_MODEL for _m, _a, method in report.by_model)
        assert all(isinstance(entry, ModelAmount) for entry in report.by_model)

    def test_real_live_probe_cents_to_dollars_conversion(self, monkeypatch):
        """Regression-pins the exact live-probe-confirmed conversion cited in
        this ticket's handoff: amount="20.0152" (decimal cents) -> $0.2002
        after dividing by 100 and rounding to 4 places -- proving this module
        reuses the POC's OWN existing `_amount_usd` conversion unchanged
        rather than re-deriving a new one."""
        FakeClient, _captured = _make_fake_client_class(
            results=[_result("20.0152", model="claude-haiku-4-5-20251001")], day_bucket_count=1
        )
        monkeypatch.setattr(poc, "AnthropicCostReportClient", FakeClient)

        report = AnthropicCostSource(admin_api_key="sk-ant-admin01-fake").day_report(DAY)
        assert report.total_usd == Decimal("0.2002")
        assert report.by_model[0].amount_usd == Decimal("0.2002")

    def test_reconciliation_mismatch_raises_vendor_report_error(self):
        with pytest.raises(VendorReportError):
            VendorDayReport(
                vendor="anthropic",
                day=DAY,
                total_usd=Decimal("10.00"),
                by_model=(ModelAmount("claude-opus-4-8", Decimal("1.00"), METHOD_ADMIN_API_MODEL),),
            )

    def test_reconciliation_within_one_cent_tolerance_is_accepted(self):
        """'Within rounding' (R15/R17) -- a sub-cent drift from independent
        per-model rounding must not raise."""
        report = VendorDayReport(
            vendor="anthropic",
            day=DAY,
            total_usd=Decimal("10.0000"),
            by_model=(
                ModelAmount("claude-opus-4-8", Decimal("9.9951"), METHOD_ADMIN_API_MODEL),
                ModelAmount("claude-haiku-4-5-20251001", Decimal("0.0050"), METHOD_ADMIN_API_MODEL),
            ),
        )
        assert report.total_usd == Decimal("10.0000")

    def test_unknown_vendor_raises_value_error(self):
        with pytest.raises(ValueError):
            VendorDayReport(vendor="azure", day=DAY, total_usd=Decimal("0"), by_model=())

    def test_non_decimal_total_raises_value_error(self):
        with pytest.raises(ValueError):
            VendorDayReport(vendor="anthropic", day=DAY, total_usd=0.0, by_model=())  # type: ignore[arg-type]

    def test_non_decimal_model_amount_raises_value_error(self):
        with pytest.raises(ValueError):
            VendorDayReport(
                vendor="anthropic",
                day=DAY,
                total_usd=Decimal("1.0"),
                by_model=(ModelAmount("claude-opus-4-8", 1.0, METHOD_ADMIN_API_MODEL),),  # type: ignore[arg-type]
            )


# --------------------------------------------------------------------------
# AC4 -- AnthropicDayReportProvider memoizes one Admin API call per
# (vendor, day) per run (cached success OR failure).
# --------------------------------------------------------------------------

class TestAC4AnthropicDayReportProviderMemoization:
    def _provider(self, day_report_builder, admin_api_key="sk-ant-admin01-fake"):
        return AnthropicDayReportProvider(
            admin_api_key_getter=lambda: admin_api_key,
            day_report_builder=day_report_builder,
        )

    def test_exactly_one_call_across_repeated_day_report_calls(self):
        calls = []

        def counting_builder(admin_api_key, day):
            calls.append((admin_api_key, day))
            return VendorDayReport(
                vendor="anthropic", day=day, total_usd=Decimal("1.0000"),
                by_model=(ModelAmount("claude-opus-4-8", Decimal("1.0000"), METHOD_ADMIN_API_MODEL),),
            )

        provider = self._provider(counting_builder)
        provider.day_report(DAY)
        provider.day_report(DAY)
        provider.day_report(DAY)
        assert len(calls) == 1
        assert calls[0] == ("sk-ant-admin01-fake", DAY)

    def test_missing_credential_error_is_reraised_without_rehitting_anthropic(self):
        calls = []

        def failing_key_getter():
            calls.append(1)
            raise MissingLLMAdminCredentialError("ANTHROPIC_ADMIN_API_KEY is not set")

        build_calls = []

        def builder(admin_api_key, day):
            build_calls.append(1)
            return VendorDayReport(vendor="anthropic", day=day, total_usd=Decimal("0"), by_model=())

        provider = AnthropicDayReportProvider(
            admin_api_key_getter=failing_key_getter, day_report_builder=builder
        )
        with pytest.raises(MissingCredentialError):
            provider.day_report(DAY)
        with pytest.raises(MissingCredentialError):
            provider.day_report(DAY)

        assert len(calls) == 1  # key getter only ever invoked once
        assert len(build_calls) == 0  # never got as far as the Admin API

    def test_worker_config_missing_llm_admin_credential_error_normalized_to_sonic_type(self):
        """The getter BC6 will actually wire in
        (worker.config.get_anthropic_admin_api_key) raises its OWN
        (non-Sonic) exception type on absence -- the provider must normalize
        it so every caller sees the same R12 contract regardless of which
        layer detected the absence."""

        def failing_key_getter():
            raise MissingLLMAdminCredentialError("ANTHROPIC_ADMIN_API_KEY is not set in .env.")

        provider = AnthropicDayReportProvider(admin_api_key_getter=failing_key_getter)
        with pytest.raises(MissingCredentialError) as excinfo:
            provider.day_report(DAY)
        assert not isinstance(excinfo.value, MissingLLMAdminCredentialError)

    def test_vendor_report_error_is_reraised_without_rehitting_anthropic(self):
        calls = []

        def flaky_builder(admin_api_key, day):
            calls.append(1)
            raise VendorReportError("Anthropic Cost Report API returned 503")

        provider = self._provider(flaky_builder)
        with pytest.raises(VendorReportError):
            provider.day_report(DAY)
        with pytest.raises(VendorReportError):
            provider.day_report(DAY)
        assert len(calls) == 1  # cached failure, no second hit

    def test_unexpected_exception_normalized_to_vendor_report_error_and_cached(self):
        calls = []

        def broken_builder(admin_api_key, day):
            calls.append(1)
            raise RuntimeError("some totally unforeseen failure")

        provider = self._provider(broken_builder)
        with pytest.raises(VendorReportError):
            provider.day_report(DAY)
        with pytest.raises(VendorReportError):
            provider.day_report(DAY)
        assert len(calls) == 1

    def test_different_days_are_not_conflated(self):
        calls = []

        def builder(admin_api_key, day):
            calls.append(day)
            amount = Decimal("10.0000") if day == DAY else Decimal("20.0000")
            return VendorDayReport(
                vendor="anthropic", day=day, total_usd=amount,
                by_model=(ModelAmount("claude-opus-4-8", amount, METHOD_ADMIN_API_MODEL),),
            )

        provider = self._provider(builder)
        other_day = DAY + timedelta(days=1)
        first = provider.day_report(DAY)
        second = provider.day_report(other_day)
        assert first.total_usd == Decimal("10.0000")
        assert second.total_usd == Decimal("20.0000")
        assert calls == [DAY, other_day]

    def test_credential_gate_runs_even_with_an_injected_builder(self):
        """Mirrors AzureBucketReportProvider's own regression guard: the R12
        credential gate must always run first, even when a test double
        supplies day_report_builder -- so a construction-time
        MissingCredentialError is never bypassed by the injected double."""

        def builder(admin_api_key, day):
            pytest.fail("day_report_builder must not be reached when the key is empty")

        provider = AnthropicDayReportProvider(
            admin_api_key_getter=lambda: "", day_report_builder=builder
        )
        with pytest.raises(MissingCredentialError):
            provider.day_report(DAY)


# --------------------------------------------------------------------------
# Timeout guard (RK-D4): a hung get_cost_results call raises VendorReportError
# instead of hanging, via a threading.Thread(daemon=True) bound -- mirrors
# tests/test_azure_infra_cost.py::TestAzureBuildTimeoutGuard exactly, same
# __globals__-patch technique for the same reason (see that class's own
# docstring: a sibling import-safety test in this same file reimports the
# module fresh, so patching a plain module attribute is fragile across full-
# file runs; patching AnthropicCostSource.day_report.__globals__ directly
# sidesteps that ambiguity regardless of which module object sys.modules
# currently holds).
# --------------------------------------------------------------------------

class TestTimeoutGuard:
    def test_a_hung_get_cost_results_raises_vendor_report_error_instead_of_hanging(self, monkeypatch):
        monkeypatch.setitem(
            AnthropicCostSource.day_report.__globals__, "ANTHROPIC_DAY_REPORT_TIMEOUT_SECONDS", 0.05
        )
        hang_seconds = 2.0
        FakeClient, _captured = _make_fake_client_class(
            results=[], day_bucket_count=1, sleep_seconds=hang_seconds
        )
        monkeypatch.setattr(poc, "AnthropicCostReportClient", FakeClient)

        source = AnthropicCostSource(admin_api_key="sk-ant-admin01-fake")
        started = time.monotonic()
        with pytest.raises(VendorReportError) as excinfo:
            source.day_report(DAY)
        elapsed = time.monotonic() - started

        assert "exceeded 0s" in str(excinfo.value)
        assert elapsed < (hang_seconds / 2), (
            f"day_report() took {elapsed:.3f}s -- expected it to return promptly at the ~0.05s "
            f"timeout boundary, not wait anywhere close to the fake's {hang_seconds}s sleep"
        )

    def test_successful_day_report_within_the_timeout_is_unaffected(self, monkeypatch):
        monkeypatch.setitem(
            AnthropicCostSource.day_report.__globals__, "ANTHROPIC_DAY_REPORT_TIMEOUT_SECONDS", 5.0
        )
        FakeClient, _captured = _make_fake_client_class(
            results=[_result("1000.00", model="claude-opus-4-8")], day_bucket_count=1
        )
        monkeypatch.setattr(poc, "AnthropicCostReportClient", FakeClient)

        source = AnthropicCostSource(admin_api_key="sk-ant-admin01-fake")
        started = time.monotonic()
        report = source.day_report(DAY)
        elapsed = time.monotonic() - started

        assert report.total_usd == Decimal("10.0000")
        assert elapsed < 1.0, f"day_report() took {elapsed:.3f}s on the happy path -- unexpected added latency"

    def test_default_timeout_is_a_sane_positive_default(self):
        default_timeout = AnthropicCostSource.day_report.__globals__["ANTHROPIC_DAY_REPORT_TIMEOUT_SECONDS"]
        assert default_timeout == ANTHROPIC_DAY_REPORT_TIMEOUT_SECONDS
        assert default_timeout > 10
        assert default_timeout < 3600  # sub-hour, not "forever"


# --------------------------------------------------------------------------
# AC5 -- import audit (R20): no import of/reference to the Sonic connection
# helper anywhere in this new module; reusing MissingCredentialError does not
# transitively load it. Mirrors tests/test_azure_infra_cost.py::
# TestAC7ImportSafetyAudit.
# --------------------------------------------------------------------------

class TestImportSafetyAudit:
    FORBIDDEN_SUBSTRINGS = (
        "worker.db.sonic",
        "open_sonic_connection",
        "SONIC_DATABASE",
        "psycopg2",
    )

    def test_anthropic_cost_has_no_forbidden_sonic_references(self):
        import app.compute.anthropic_cost as module

        source = inspect.getsource(module)
        for forbidden in self.FORBIDDEN_SUBSTRINGS:
            assert forbidden not in source, f"found forbidden reference {forbidden!r} in anthropic_cost.py"

    def test_missing_credential_error_import_is_module_level_and_safe(self):
        assert MissingCredentialError is sonic_source_adapters.MissingCredentialError

    def test_sonic_connection_import_is_function_local_not_module_level(self):
        """Statically verifies (via AST) that sonic_source_adapters.py's
        `from worker.db.sonic import open_sonic_connection` is nested inside
        a function body (SonicDB.__init__), never at module top level --
        exactly why importing MissingCredentialError from that module does
        not transitively import worker.db.sonic. Same proof
        tests/test_azure_infra_cost.py's AC7 class already establishes for
        that module's identical reuse of this same symbol."""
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
        assert "from worker.db.sonic import open_sonic_connection" in source  # positive control

    def test_importing_anthropic_cost_does_not_require_worker_db_sonic_module(self, monkeypatch):
        """Belt-and-suspenders dynamic check: force worker.db.sonic to fail
        to import, then re-import app.compute.anthropic_cost fresh and
        confirm it still succeeds -- proving no code path in this module (or
        in the sonic_source_adapters.MissingCredentialError symbol it
        imports) touches worker.db.sonic at import time."""
        import importlib
        import sys

        for name in list(sys.modules):
            if name == "worker.db.sonic" or name.startswith("worker.db.sonic."):
                monkeypatch.delitem(sys.modules, name, raising=False)

        class ExplodingFinder:
            def find_module(self, fullname, path=None):
                if fullname == "worker.db.sonic":
                    raise AssertionError(
                        "app.compute.anthropic_cost must not import worker.db.sonic"
                    )
                return None

        finder = ExplodingFinder()
        sys.meta_path.insert(0, finder)
        try:
            for name in list(sys.modules):
                if name == "app.compute.anthropic_cost":
                    monkeypatch.delitem(sys.modules, name, raising=False)
            module = importlib.import_module("app.compute.anthropic_cost")
            assert module.MissingCredentialError is sonic_source_adapters.MissingCredentialError
        finally:
            sys.meta_path.remove(finder)
