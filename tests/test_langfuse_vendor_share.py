"""BC4 acceptance-criteria tests (part 1/2): `app.compute.langfuse_vendor_share`.

Pure unit tests only -- no live Langfuse credential, no real network call.
`requests.get` is mocked (mirroring `test_llm_cost.py`'s existing
`TestNonEmptyButInvalidLangfuseCredential`-style convention and
`test_sonic_source_adapters.py`'s `TestLangfuseSourceV1` mocking pattern).
"""
from __future__ import annotations

import ast
import inspect
import json
from datetime import date
from unittest.mock import MagicMock, patch

import pytest

from app.compute.langfuse_vendor_share import (
    DEFAULT_ROW_LIMIT,
    VENDOR_ANTHROPIC,
    VENDOR_OPENAI,
    VENDOR_UNMAPPED,
    LangfuseDayVendorShare,
    LangfuseVendorShareSource,
    map_model_to_vendor,
)
from sonic_source_adapters import LangfuseSource

DAY = date(2026, 7, 15)


def _langfuse():
    return LangfuseSource("https://fake.langfuse.test", "pk-fake", "sk-fake")


def _mock_response(rows):
    resp = MagicMock()
    resp.json.return_value = {"data": rows}
    resp.raise_for_status.return_value = None
    return resp


# --------------------------------------------------------------------------
# AC1: vendor <- model mapping. Explicit, never silent.
# --------------------------------------------------------------------------

class TestMapModelToVendor:
    @pytest.mark.parametrize("model", ["claude-opus-4-8", "claude-3-5-sonnet", "CLAUDE-INSTANT"])
    def test_claude_prefixed_models_map_to_anthropic(self, model):
        assert map_model_to_vendor(model) == VENDOR_ANTHROPIC

    @pytest.mark.parametrize(
        "model", ["gpt-4o-mini", "gpt-image-1", "o1-preview", "o3-mini", "GPT-4O", "chatgpt-4o-latest"]
    )
    def test_openai_prefixed_models_map_to_openai(self, model):
        assert map_model_to_vendor(model) == VENDOR_OPENAI

    @pytest.mark.parametrize("model", ["llama-3-70b", "mistral-large", "gemini-1.5-pro", ""])
    def test_unrecognized_models_map_to_unmapped_never_a_real_vendor(self, model):
        assert map_model_to_vendor(model) == VENDOR_UNMAPPED

    def test_none_model_maps_to_unmapped_not_a_crash(self):
        assert map_model_to_vendor(None) == VENDOR_UNMAPPED


# --------------------------------------------------------------------------
# AC1: the confirmed live query shape (DG-LLM-A2 Branch A).
# --------------------------------------------------------------------------

class TestConfirmedQueryShape:
    def test_query_uses_the_dg_llm_a2_confirmed_observations_view_and_provided_model_name(self):
        captured = {}

        def _fake_get(url, params=None, auth=None, timeout=None):
            captured["url"] = url
            captured["query"] = json.loads(params["query"])
            captured["auth"] = auth
            captured["timeout"] = timeout
            return _mock_response([])

        with patch("requests.get", side_effect=_fake_get):
            source = LangfuseVendorShareSource(_langfuse())
            source.day_session_vendor_costs(DAY)

        assert captured["url"] == "https://fake.langfuse.test/api/public/metrics"
        query = captured["query"]
        assert query["view"] == "observations"
        assert query["dimensions"] == [{"field": "sessionId"}, {"field": "providedModelName"}]
        assert query["metrics"] == [{"measure": "totalCost", "aggregation": "sum"}]
        assert query["fromTimestamp"] == "2026-07-15T00:00:00Z"
        assert query["toTimestamp"] == "2026-07-16T00:00:00Z"
        assert captured["auth"] == ("pk-fake", "sk-fake")
        assert captured["timeout"] == 30


# --------------------------------------------------------------------------
# AC1: per-(sessionId, vendor) aggregation from real-shaped response rows.
# --------------------------------------------------------------------------

class TestDaySessionVendorCosts:
    def test_aggregates_rows_per_vendor_and_session(self):
        rows = [
            {"sessionId": "s1", "providedModelName": "claude-opus-4-8", "sum_totalCost": 10.0},
            {"sessionId": "s2", "providedModelName": "gpt-4o-mini", "sum_totalCost": 3.5},
            # s1 also used an OpenAI model in the same day -- must split independently, never merged.
            {"sessionId": "s1", "providedModelName": "gpt-4o", "sum_totalCost": 1.25},
        ]
        with patch("requests.get", return_value=_mock_response(rows)):
            source = LangfuseVendorShareSource(_langfuse())
            result = source.day_session_vendor_costs(DAY)

        assert result.costs_for(VENDOR_ANTHROPIC) == {"s1": 10.0}
        assert result.costs_for(VENDOR_OPENAI) == {"s2": 3.5, "s1": 1.25}
        assert result.unmapped_total_usd == 0.0
        assert result.row_count == 3

    def test_unmapped_model_accumulates_separately_never_assigned_to_a_vendor(self):
        rows = [
            {"sessionId": "s1", "providedModelName": "claude-3-5-sonnet", "sum_totalCost": 5.0},
            {"sessionId": "s2", "providedModelName": "llama-3-70b", "sum_totalCost": 2.0},
        ]
        with patch("requests.get", return_value=_mock_response(rows)):
            source = LangfuseVendorShareSource(_langfuse())
            result = source.day_session_vendor_costs(DAY)

        assert result.costs_for(VENDOR_ANTHROPIC) == {"s1": 5.0}
        assert result.costs_for(VENDOR_OPENAI) == {}
        assert "s2" not in result.costs_for(VENDOR_ANTHROPIC)
        assert "s2" not in result.costs_for(VENDOR_OPENAI)
        assert result.unmapped_total_usd == 2.0
        assert result.unmapped_models == ("llama-3-70b",)
        assert result.note is not None and "llama-3-70b" in result.note

    def test_null_sum_total_cost_row_does_not_crash_and_contributes_zero(self):
        """Same real-production null-row shape QA found for the pre-existing
        sessionId-only query (test_llm_cost.py's own regression test) --
        this new query must be equally defensive."""
        rows = [
            {"sessionId": "probe-session-1", "providedModelName": "claude-opus-4-8", "sum_totalCost": None},
            {"sessionId": "s-real", "providedModelName": "claude-opus-4-8", "sum_totalCost": 42.5},
        ]
        with patch("requests.get", return_value=_mock_response(rows)):
            source = LangfuseVendorShareSource(_langfuse())
            result = source.day_session_vendor_costs(DAY)

        assert result.costs_for(VENDOR_ANTHROPIC)["probe-session-1"] == 0.0
        assert result.costs_for(VENDOR_ANTHROPIC)["s-real"] == 42.5

    def test_row_with_no_session_id_is_skipped_not_crashed_on(self):
        rows = [{"sessionId": None, "providedModelName": "claude-opus-4-8", "sum_totalCost": 5.0}]
        with patch("requests.get", return_value=_mock_response(rows)):
            source = LangfuseVendorShareSource(_langfuse())
            result = source.day_session_vendor_costs(DAY)
        assert result.costs_for(VENDOR_ANTHROPIC) == {}

    def test_row_cap_hit_produces_a_data_quality_note_not_a_silent_truncation(self):
        rows = [
            {"sessionId": f"s{i}", "providedModelName": "claude-opus-4-8", "sum_totalCost": 1.0}
            for i in range(DEFAULT_ROW_LIMIT)
        ]
        with patch("requests.get", return_value=_mock_response(rows)):
            source = LangfuseVendorShareSource(_langfuse())
            result = source.day_session_vendor_costs(DAY)
        assert result.note is not None
        assert "truncation" in result.note.lower() or "row-cap" in result.note.lower()
        assert len(result.costs_for(VENDOR_ANTHROPIC)) == DEFAULT_ROW_LIMIT  # not silently dropped

    def test_under_cap_and_no_unmapped_models_has_no_note(self):
        rows = [{"sessionId": "s1", "providedModelName": "claude-opus-4-8", "sum_totalCost": 1.0}]
        with patch("requests.get", return_value=_mock_response(rows)):
            source = LangfuseVendorShareSource(_langfuse())
            result = source.day_session_vendor_costs(DAY)
        assert result.note is None

    def test_http_error_propagates_uncaught_so_the_caller_can_treat_langfuse_as_down(self):
        import requests

        resp = MagicMock()
        resp.raise_for_status.side_effect = requests.exceptions.HTTPError("401 Unauthorized")
        with patch("requests.get", return_value=resp):
            source = LangfuseVendorShareSource(_langfuse())
            with pytest.raises(requests.exceptions.HTTPError):
                source.day_session_vendor_costs(DAY)


# --------------------------------------------------------------------------
# LangfuseDayVendorShare.costs_for -- convenience accessor.
# --------------------------------------------------------------------------

class TestLangfuseDayVendorShareCostsFor:
    def test_costs_for_returns_empty_dict_for_a_vendor_with_no_activity(self):
        share = LangfuseDayVendorShare(day=DAY)
        assert share.costs_for(VENDOR_OPENAI) == {}
        assert share.costs_for(VENDOR_ANTHROPIC) == {}


# --------------------------------------------------------------------------
# R20 import-safety audit (mirrors tests/test_anthropic_cost.py::
# TestImportSafetyAudit / tests/test_openai_cost.py's equivalent class).
# --------------------------------------------------------------------------

class TestImportSafetyAudit:
    FORBIDDEN_SUBSTRINGS = (
        "worker.db.sonic",
        "open_sonic_connection",
        "SONIC_DATABASE",
        "psycopg2",
        "SonicDB",
    )

    def test_langfuse_vendor_share_has_no_forbidden_sonic_references(self):
        import app.compute.langfuse_vendor_share as module

        source = inspect.getsource(module)
        for forbidden in self.FORBIDDEN_SUBSTRINGS:
            assert forbidden not in source, f"found forbidden reference {forbidden!r}"

    def test_no_module_level_sonic_import(self):
        import app.compute.langfuse_vendor_share as module

        tree = ast.parse(inspect.getsource(module))
        module_level_names = set()
        for node in tree.body:
            if isinstance(node, ast.ImportFrom):
                for alias in node.names:
                    module_level_names.add(f"{node.module}.{alias.name}")
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    module_level_names.add(alias.name)
        assert not any("sonic" in name.lower() for name in module_level_names if name != "sonic_source_adapters.LangfuseSource")
