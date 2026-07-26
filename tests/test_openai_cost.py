"""BC2 acceptance-criteria tests: `app.compute.openai_cost` -- the OpenAI
Admin Cost API source, its `parse_cost_buckets` reuse, and the memoizing
`OpenAIDayReportProvider`.

Traces: R9, R12, R16, R17, R20 (specs/003-daily-granularity-and-llm-vendor-
split/spec.md); plan.md Component C4; ADR-0032 s.5. Mirrors
tests/test_azure_infra_cost.py's structure/conventions exactly (same-shaped
production module).

Pure unit tests only -- no DB, no network, no real OpenAI call.
`OpenAICostsClient.get_cost_buckets` is monkeypatched at the class level so
`OpenAICostSource.day_report` is exercised end-to-end (including
`parse_cost_buckets` reuse) against hand-built bucket dicts, never against a
real HTTP call.
"""
from __future__ import annotations

import ast
import inspect
import time
from datetime import date, datetime, timezone
from decimal import Decimal

import pytest

import poc_openai_cost_usage as poc
import sonic_source_adapters
from app.compute.openai_cost import (
    DEFAULT_GROUP_BY,
    METHOD_LINEITEM_BESTEFFORT,
    OPENAI_DAY_REPORT_TIMEOUT_SECONDS,
    VENDOR,
    MissingCredentialError,
    OpenAICostSource,
    OpenAIDayReportProvider,
    VendorDayReport,
    VendorReportError,
    _day_bounds_unix,
    _verbatim_label,
)
from worker.config import MissingLLMAdminCredentialError

DAY = date(2026, 7, 15)


def _result(amount_value, line_item=None, currency="usd"):
    r = {"object": "organization.costs.result", "amount": {"value": amount_value, "currency": currency}}
    if line_item is not None:
        r["line_item"] = line_item
    return r


def _bucket(results, start_time=0, end_time=86400):
    return {"object": "bucket", "start_time": start_time, "end_time": end_time, "results": results}


# --------------------------------------------------------------------------
# AC1 (BC2 items 1-2,4-5 mirror BC1) -- MissingCredentialError at
# construction when OPENAI_ADMIN_API_KEY absent.
# --------------------------------------------------------------------------

class TestConstructionRequiresAdminApiKey:
    def test_empty_admin_api_key_raises_missing_credential_error(self):
        with pytest.raises(MissingCredentialError):
            OpenAICostSource(admin_api_key="")

    def test_missing_credential_error_is_the_sonic_source_adapters_type(self):
        """R12: reuses the exact same class FathomSource/NotionSource/
        AzureInfraCostSource raise, not a look-alike."""
        try:
            OpenAICostSource(admin_api_key="")
        except MissingCredentialError as exc:
            assert isinstance(exc, sonic_source_adapters.MissingCredentialError)
        else:
            pytest.fail("expected MissingCredentialError")

    def test_none_admin_api_key_also_raises(self):
        with pytest.raises(MissingCredentialError):
            OpenAICostSource(admin_api_key=None)

    def test_genuine_admin_api_key_constructs_without_raising(self):
        source = OpenAICostSource(admin_api_key="sk-admin-openai-xyz")
        assert source.admin_api_key == "sk-admin-openai-xyz"


# --------------------------------------------------------------------------
# AC2 -- day_report() calls get_cost_buckets with a single-day [day, day+1)
# window (F-1/F-2 -- never build_live_report), reuses parse_cost_buckets.
# --------------------------------------------------------------------------

class TestDayReportCallsSingleDayWindow:
    def test_calls_get_cost_buckets_with_exact_single_day_args(self, monkeypatch):
        captured = {}

        def fake_get_cost_buckets(self, start_time, end_time, group_by, limit):
            captured["args"] = (start_time, end_time, group_by, limit)
            return [_bucket([_result(1.23, "gpt-5.5")])]

        monkeypatch.setattr(poc.OpenAICostsClient, "get_cost_buckets", fake_get_cost_buckets)

        source = OpenAICostSource(admin_api_key="sk-admin")
        source.day_report(DAY)

        expected_start, expected_end = _day_bounds_unix(DAY)
        assert captured["args"] == (expected_start, expected_end, list(DEFAULT_GROUP_BY), 1)

    def test_day_bounds_are_exactly_one_utc_day_apart(self):
        start, end = _day_bounds_unix(DAY)
        assert end - start == 86400
        assert datetime.fromtimestamp(start, tz=timezone.utc) == datetime(2026, 7, 15, tzinfo=timezone.utc)
        assert datetime.fromtimestamp(end, tz=timezone.utc) == datetime(2026, 7, 16, tzinfo=timezone.utc)

    def test_never_calls_build_live_report(self, monkeypatch):
        """F-1/F-2: build_live_report flattens a whole month and destroys the
        per-day dimension -- this module must never call it."""

        def exploding_build_live_report(*args, **kwargs):
            raise AssertionError("day_report must never call build_live_report (F-1/F-2)")

        monkeypatch.setattr(poc, "build_live_report", exploding_build_live_report)

        def fake_get_cost_buckets(self, start_time, end_time, group_by, limit):
            return [_bucket([_result(5.0, "gpt-5.5")])]

        monkeypatch.setattr(poc.OpenAICostsClient, "get_cost_buckets", fake_get_cost_buckets)

        source = OpenAICostSource(admin_api_key="sk-admin")
        report = source.day_report(DAY)  # must not raise
        assert report.total_usd == Decimal("5.0")

    def test_returns_correct_total_and_verbatim_by_model_labels(self, monkeypatch):
        def fake_get_cost_buckets(self, start_time, end_time, group_by, limit):
            return [
                _bucket(
                    [
                        _result(10.5, "gpt-5.5"),
                        _result(2.25, "gpt-5.4-mini"),
                        _result(0.125, "gpt-5.4-nano"),
                    ]
                )
            ]

        monkeypatch.setattr(poc.OpenAICostsClient, "get_cost_buckets", fake_get_cost_buckets)

        source = OpenAICostSource(admin_api_key="sk-admin")
        report = source.day_report(DAY)

        assert report.vendor == "openai"
        assert report.day == DAY
        assert report.total_usd == Decimal("12.875")
        labels = {label: (amount, method) for label, amount, method in report.by_model}
        assert labels["gpt-5.5"] == (Decimal("10.5"), METHOD_LINEITEM_BESTEFFORT)
        assert labels["gpt-5.4-mini"] == (Decimal("2.25"), METHOD_LINEITEM_BESTEFFORT)
        assert labels["gpt-5.4-nano"] == (Decimal("0.125"), METHOD_LINEITEM_BESTEFFORT)
        # R17: sum(by_model) == total_usd within rounding.
        assert sum(a for _l, a, _m in report.by_model) == report.total_usd

    def test_line_item_missing_from_result_yields_none_placeholder_label(self, monkeypatch):
        """Defensive: a result missing the group_by dimension entirely (an
        organization-total row with no line_item) must not crash -- carries
        parse_cost_buckets's own "(none)" placeholder, not a KeyError."""

        def fake_get_cost_buckets(self, start_time, end_time, group_by, limit):
            return [_bucket([_result(3.0, line_item=None)])]

        monkeypatch.setattr(poc.OpenAICostsClient, "get_cost_buckets", fake_get_cost_buckets)

        source = OpenAICostSource(admin_api_key="sk-admin")
        report = source.day_report(DAY)
        assert report.by_model == [("(none)", Decimal("3.0"), METHOD_LINEITEM_BESTEFFORT)]


# --------------------------------------------------------------------------
# R16 -- verbatim, never normalized/merged line-item labels.
# --------------------------------------------------------------------------

class TestVerbatimLineItemLabelNeverNormalized:
    def test_similar_but_distinct_line_items_stay_separate_never_merged(self, monkeypatch):
        def fake_get_cost_buckets(self, start_time, end_time, group_by, limit):
            return [
                _bucket(
                    [
                        _result(1.0, "gpt-4o-mini-2024-07-18"),
                        _result(2.0, "gpt-4o-mini-2024-05-13"),
                    ]
                )
            ]

        monkeypatch.setattr(poc.OpenAICostsClient, "get_cost_buckets", fake_get_cost_buckets)
        source = OpenAICostSource(admin_api_key="sk-admin")
        report = source.day_report(DAY)

        labels = sorted(label for label, _a, _m in report.by_model)
        assert labels == ["gpt-4o-mini-2024-05-13", "gpt-4o-mini-2024-07-18"]

    def test_label_is_not_case_folded_or_stripped(self, monkeypatch):
        def fake_get_cost_buckets(self, start_time, end_time, group_by, limit):
            return [_bucket([_result(1.0, "  Weird-CasedLineItem  ")])]

        monkeypatch.setattr(poc.OpenAICostsClient, "get_cost_buckets", fake_get_cost_buckets)
        source = OpenAICostSource(admin_api_key="sk-admin")
        report = source.day_report(DAY)
        assert report.by_model[0][0] == "  Weird-CasedLineItem  "

    def test_verbatim_label_strips_only_the_fixed_prefix(self):
        assert _verbatim_label("line_item=gpt-5.5") == "gpt-5.5"
        assert _verbatim_label("line_item=") == ""
        assert _verbatim_label("unexpected_shape") == "unexpected_shape"

    def test_by_model_method_is_always_admin_api_lineitem_besteffort(self, monkeypatch):
        def fake_get_cost_buckets(self, start_time, end_time, group_by, limit):
            return [_bucket([_result(1.0, "gpt-5.5"), _result(2.0, "gpt-5.4-mini")])]

        monkeypatch.setattr(poc.OpenAICostsClient, "get_cost_buckets", fake_get_cost_buckets)
        source = OpenAICostSource(admin_api_key="sk-admin")
        report = source.day_report(DAY)
        assert all(method == "admin_api_lineitem_besteffort" for _l, _a, method in report.by_model)


# --------------------------------------------------------------------------
# AC2 -- day-bucket-count sanity check: never trusts a 0- or 2-bucket day.
# --------------------------------------------------------------------------

class TestDayBucketCountAssertion:
    def test_zero_buckets_raises_vendor_report_error(self, monkeypatch):
        def fake_get_cost_buckets(self, start_time, end_time, group_by, limit):
            return []

        monkeypatch.setattr(poc.OpenAICostsClient, "get_cost_buckets", fake_get_cost_buckets)
        source = OpenAICostSource(admin_api_key="sk-admin")
        with pytest.raises(VendorReportError):
            source.day_report(DAY)

    def test_two_buckets_raises_vendor_report_error(self, monkeypatch):
        def fake_get_cost_buckets(self, start_time, end_time, group_by, limit):
            return [_bucket([_result(1.0, "gpt-5.5")]), _bucket([_result(2.0, "gpt-5.5")])]

        monkeypatch.setattr(poc.OpenAICostsClient, "get_cost_buckets", fake_get_cost_buckets)
        source = OpenAICostSource(admin_api_key="sk-admin")
        with pytest.raises(VendorReportError):
            source.day_report(DAY)

    def test_exactly_one_bucket_is_accepted(self, monkeypatch):
        def fake_get_cost_buckets(self, start_time, end_time, group_by, limit):
            return [_bucket([_result(1.0, "gpt-5.5")])]

        monkeypatch.setattr(poc.OpenAICostsClient, "get_cost_buckets", fake_get_cost_buckets)
        source = OpenAICostSource(admin_api_key="sk-admin")
        report = source.day_report(DAY)  # must not raise
        assert report.total_usd == Decimal("1.0")


# --------------------------------------------------------------------------
# VendorDayReport.__post_init__ invariants (mirrors BucketBillState's
# fail-loud construction-time validation).
# --------------------------------------------------------------------------

class TestVendorDayReportPostInitInvariants:
    def test_wrong_vendor_raises(self):
        with pytest.raises(ValueError):
            VendorDayReport(vendor="anthropic", day=DAY, total_usd=Decimal("1.0"), by_model=[])

    def test_mismatched_sum_raises(self):
        with pytest.raises(ValueError):
            VendorDayReport(
                vendor="openai",
                day=DAY,
                total_usd=Decimal("10.0"),
                by_model=[("gpt-5.5", Decimal("1.0"), METHOD_LINEITEM_BESTEFFORT)],
            )

    def test_wrong_method_raises(self):
        with pytest.raises(ValueError):
            VendorDayReport(
                vendor="openai",
                day=DAY,
                total_usd=Decimal("1.0"),
                by_model=[("gpt-5.5", Decimal("1.0"), "admin_api_model")],
            )

    def test_within_tolerance_sum_is_accepted(self):
        # Small compounding rounding noise (<= SUM_TOLERANCE_USD) must not raise.
        report = VendorDayReport(
            vendor="openai",
            day=DAY,
            total_usd=Decimal("1.0000"),
            by_model=[
                ("a", Decimal("0.3334"), METHOD_LINEITEM_BESTEFFORT),
                ("b", Decimal("0.3333"), METHOD_LINEITEM_BESTEFFORT),
                ("c", Decimal("0.3333"), METHOD_LINEITEM_BESTEFFORT),
            ],
        )
        assert report.total_usd == Decimal("1.0000")

    def test_exactly_matching_sum_of_zero_is_accepted(self):
        report = VendorDayReport(vendor="openai", day=DAY, total_usd=Decimal("0"), by_model=[])
        assert report.by_model == []


# --------------------------------------------------------------------------
# BC2 "memoizes one Admin API call per (vendor, day) per run" -- mirrors
# tests/test_azure_infra_cost.py::TestAC6MemoizingProvider.
# --------------------------------------------------------------------------

class TestMemoizingProvider:
    def _provider(self, day_report_builder, admin_api_key="sk-admin"):
        return OpenAIDayReportProvider(
            admin_api_key_getter=lambda: admin_api_key,
            day_report_builder=day_report_builder,
        )

    def test_exactly_one_call_across_repeated_calls_for_same_day(self):
        calls = []

        def counting_builder(admin_api_key, day):
            calls.append((admin_api_key, day))
            return VendorDayReport(
                vendor="openai", day=day, total_usd=Decimal("1.0"),
                by_model=[("gpt-5.5", Decimal("1.0"), METHOD_LINEITEM_BESTEFFORT)],
            )

        provider = self._provider(counting_builder)
        for _ in range(3):
            provider.day_report_for(DAY)
        assert len(calls) == 1
        assert calls[0] == ("sk-admin", DAY)

    def test_different_days_are_not_conflated(self):
        calls = []

        def builder(admin_api_key, day):
            calls.append(day)
            amount = Decimal("10.0") if day == DAY else Decimal("20.0")
            return VendorDayReport(
                vendor="openai", day=day, total_usd=amount,
                by_model=[("gpt-5.5", amount, METHOD_LINEITEM_BESTEFFORT)],
            )

        provider = self._provider(builder)
        other_day = date(2026, 7, 16)
        first = provider.day_report_for(DAY)
        second = provider.day_report_for(other_day)
        assert first.total_usd == Decimal("10.0")
        assert second.total_usd == Decimal("20.0")
        assert calls == [DAY, other_day]

    def test_missing_credential_error_is_reraised_without_rehitting_openai(self):
        calls = []

        def failing_getter():
            calls.append(1)
            raise MissingLLMAdminCredentialError("OPENAI_ADMIN_API_KEY is not set")

        report_calls = []

        def builder(admin_api_key, day):
            report_calls.append(1)
            return VendorDayReport(vendor="openai", day=day, total_usd=Decimal("0"), by_model=[])

        provider = OpenAIDayReportProvider(admin_api_key_getter=failing_getter, day_report_builder=builder)
        with pytest.raises(MissingCredentialError):
            provider.day_report_for(DAY)
        with pytest.raises(MissingCredentialError):
            provider.day_report_for(DAY)

        assert len(calls) == 1  # getter only ever invoked once (cached failure)
        assert len(report_calls) == 0  # never got as far as building a report

    def test_worker_config_missing_credential_error_normalized_to_sonic_type(self):
        def failing_getter():
            raise MissingLLMAdminCredentialError("OPENAI_ADMIN_API_KEY is not set in the environment or .env.")

        provider = OpenAIDayReportProvider(admin_api_key_getter=failing_getter)
        with pytest.raises(MissingCredentialError) as excinfo:
            provider.day_report_for(DAY)
        assert not isinstance(excinfo.value, MissingLLMAdminCredentialError)

    def test_vendor_report_error_is_reraised_without_rehitting_openai(self):
        calls = []

        def flaky_builder(admin_api_key, day):
            calls.append(1)
            raise VendorReportError("expected exactly one day-bucket, got 0")

        provider = self._provider(flaky_builder)
        with pytest.raises(VendorReportError):
            provider.day_report_for(DAY)
        with pytest.raises(VendorReportError):
            provider.day_report_for(DAY)
        assert len(calls) == 1  # cached failure, no second hit

    def test_unforeseen_exception_normalized_to_vendor_report_error_and_cached(self):
        calls = []

        def exploding_builder(admin_api_key, day):
            calls.append(1)
            raise RuntimeError("connection reset by peer")

        provider = self._provider(exploding_builder)
        with pytest.raises(VendorReportError):
            provider.day_report_for(DAY)
        with pytest.raises(VendorReportError):
            provider.day_report_for(DAY)
        assert len(calls) == 1

    def test_credential_gate_runs_even_when_day_report_builder_is_injected(self):
        """Mirrors AzureBucketReportProvider's rationale: OpenAICostSource is
        constructed unconditionally so the R12 credential gate always runs,
        exactly as production, even when a test double bypasses the real
        network call via day_report_builder."""

        def failing_getter():
            raise MissingLLMAdminCredentialError("unset")

        never_called = []

        def builder(admin_api_key, day):
            never_called.append(1)
            return VendorDayReport(vendor="openai", day=day, total_usd=Decimal("0"), by_model=[])

        provider = OpenAIDayReportProvider(admin_api_key_getter=failing_getter, day_report_builder=builder)
        with pytest.raises(MissingCredentialError):
            provider.day_report_for(DAY)
        assert never_called == []


# --------------------------------------------------------------------------
# R20 import audit -- no worker.db.sonic / open_sonic_connection /
# SONIC_DATABASE / psycopg2 anywhere in this module; reusing
# sonic_source_adapters.MissingCredentialError does not transitively load it.
# Mirrors tests/test_azure_infra_cost.py::TestAC7ImportSafetyAudit.
# --------------------------------------------------------------------------

class TestImportSafetyAudit:
    FORBIDDEN_SUBSTRINGS = (
        "worker.db.sonic",
        "open_sonic_connection",
        "SONIC_DATABASE",
        "psycopg2",
    )

    def test_openai_cost_has_no_forbidden_sonic_references(self):
        import app.compute.openai_cost as module

        source = inspect.getsource(module)
        for forbidden in self.FORBIDDEN_SUBSTRINGS:
            assert forbidden not in source, f"found forbidden reference {forbidden!r} in openai_cost.py"

    def test_missing_credential_error_import_is_module_level_and_safe(self):
        assert MissingCredentialError is sonic_source_adapters.MissingCredentialError

    def test_sonic_connection_import_is_function_local_not_module_level(self):
        """Statically verifies (via AST) that sonic_source_adapters.py's
        `from worker.db.sonic import open_sonic_connection` is nested inside
        a function body (SonicDB.__init__), never at module top level."""
        source = inspect.getsource(sonic_source_adapters)
        tree = ast.parse(source)

        module_level_imported_names = set()
        for node in tree.body:
            if isinstance(node, ast.ImportFrom):
                for alias in node.names:
                    module_level_imported_names.add(f"{node.module}.{alias.name}")
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    module_level_imported_names.add(alias.name)

        assert "worker.db.sonic.open_sonic_connection" not in module_level_imported_names
        assert not any(name.startswith("worker.db.sonic") for name in module_level_imported_names)
        assert "from worker.db.sonic import open_sonic_connection" in source

    def test_importing_openai_cost_does_not_require_worker_db_sonic_module(self, monkeypatch):
        """Belt-and-suspenders dynamic check: force worker.db.sonic to fail
        to import, then re-import app.compute.openai_cost fresh and confirm
        it still succeeds."""
        import importlib
        import sys

        for name in list(sys.modules):
            if name == "worker.db.sonic" or name.startswith("worker.db.sonic."):
                monkeypatch.delitem(sys.modules, name, raising=False)

        class ExplodingFinder:
            def find_module(self, fullname, path=None):
                if fullname == "worker.db.sonic":
                    raise AssertionError("app.compute.openai_cost must not import worker.db.sonic")
                return None

        finder = ExplodingFinder()
        sys.meta_path.insert(0, finder)
        try:
            for name in list(sys.modules):
                if name == "app.compute.openai_cost":
                    monkeypatch.delitem(sys.modules, name, raising=False)
            module = importlib.import_module("app.compute.openai_cost")
            assert module.MissingCredentialError is sonic_source_adapters.MissingCredentialError
        finally:
            sys.meta_path.remove(finder)


# --------------------------------------------------------------------------
# Timeout guard -- mirrors
# tests/test_azure_infra_cost.py::TestAzureBuildTimeoutGuard exactly, applied
# to OpenAICostSource.day_report's threading.Thread(daemon=True) guard.
# --------------------------------------------------------------------------

class TestOpenAIDayReportTimeoutGuard:
    """See test_azure_infra_cost.py::TestAzureBuildTimeoutGuard's class
    docstring for why the timeout constant is patched via
    `OpenAICostSource.day_report.__globals__` rather than a plain module
    attribute: this file's own import-safety test (above) deletes and
    re-imports app.compute.openai_cost from sys.modules, which would make a
    later `monkeypatch.setattr(openai_cost_mod, ...)` silently target the
    wrong module object depending on run order. Patching `__globals__`
    sidesteps that ambiguity entirely."""

    def test_a_hung_get_cost_buckets_raises_vendor_report_error_instead_of_hanging(self, monkeypatch):
        monkeypatch.setitem(OpenAICostSource.day_report.__globals__, "OPENAI_DAY_REPORT_TIMEOUT_SECONDS", 0.05)

        hang_seconds = 2.0

        def _hanging_get_cost_buckets(self, start_time, end_time, group_by, limit):
            time.sleep(hang_seconds)
            return [_bucket([_result(1.0, "gpt-5.5")])]  # never actually reached in time

        monkeypatch.setattr(poc.OpenAICostsClient, "get_cost_buckets", _hanging_get_cost_buckets)

        source = OpenAICostSource(admin_api_key="sk-admin")

        started = time.monotonic()
        with pytest.raises(VendorReportError) as excinfo:
            source.day_report(DAY)
        elapsed = time.monotonic() - started

        assert "exceeded 0s" in str(excinfo.value)
        assert elapsed < (hang_seconds / 2), (
            f"day_report() took {elapsed:.3f}s -- expected it to return promptly at the ~0.05s "
            f"timeout boundary, not wait anywhere close to the fake's {hang_seconds}s sleep"
        )

    def test_successful_call_within_the_timeout_is_unaffected_no_added_latency(self, monkeypatch):
        monkeypatch.setitem(OpenAICostSource.day_report.__globals__, "OPENAI_DAY_REPORT_TIMEOUT_SECONDS", 5.0)

        captured = {}

        def _fast_get_cost_buckets(self, start_time, end_time, group_by, limit):
            captured["args"] = (start_time, end_time, group_by, limit)
            return [_bucket([_result(1.0, "gpt-5.5")])]

        monkeypatch.setattr(poc.OpenAICostsClient, "get_cost_buckets", _fast_get_cost_buckets)

        source = OpenAICostSource(admin_api_key="sk-admin")
        started = time.monotonic()
        report = source.day_report(DAY)
        elapsed = time.monotonic() - started

        assert report.total_usd == Decimal("1.0")
        assert captured["args"][2] == list(DEFAULT_GROUP_BY)
        assert elapsed < 1.0, f"day_report() took {elapsed:.3f}s on the happy path -- unexpected added latency"

    def test_a_non_timeout_exception_still_propagates_unwrapped(self, monkeypatch):
        monkeypatch.setitem(OpenAICostSource.day_report.__globals__, "OPENAI_DAY_REPORT_TIMEOUT_SECONDS", 5.0)

        def _raising_get_cost_buckets(self, start_time, end_time, group_by, limit):
            raise poc.OpenAIAuthError("401 -- not an Admin key")

        monkeypatch.setattr(poc.OpenAICostsClient, "get_cost_buckets", _raising_get_cost_buckets)

        source = OpenAICostSource(admin_api_key="sk-admin")
        with pytest.raises(poc.OpenAIAuthError):
            source.day_report(DAY)

    def test_openai_day_report_timeout_seconds_is_a_sane_positive_default(self):
        default_timeout = OpenAICostSource.day_report.__globals__["OPENAI_DAY_REPORT_TIMEOUT_SECONDS"]
        assert default_timeout > 5
        assert default_timeout < 3600
        assert default_timeout == OPENAI_DAY_REPORT_TIMEOUT_SECONDS  # imported constant matches module global


# --------------------------------------------------------------------------
# Module-level constants sanity (VENDOR / DEFAULT_GROUP_BY as the tasks/plan
# literally specify).
# --------------------------------------------------------------------------

def test_vendor_constant_is_openai():
    assert VENDOR == "openai"


def test_default_group_by_is_line_item_only():
    assert tuple(DEFAULT_GROUP_BY) == ("line_item",)
