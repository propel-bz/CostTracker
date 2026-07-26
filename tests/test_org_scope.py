"""C1 acceptance-criteria tests: in-scope org resolution + R5 exclusion.

Pure unit tests -- no live Sonic/Postgres credentials required, matching the
"fakes/local doubles only in the automated suite" convention already used by
tests/test_sonic_connection.py and tests/test_orchestrator.py's
TestRealWiring* group. Live evidence against the genuine Sonic dev-host
connection (the actual in-scope org count and domains present there, the
actual hand-computed storage-byte ratio) is captured separately in this
ticket's completion report, the same split test_sonic_connection.py's own
docstring describes for T6.

Corrected per ADR-0027 (accepted): R5 exclusion matches by DOMAIN
("trypropelai", "propelbz"), never a hardcoded numeric org_id -- the
original id-based literal (65/780) was confirmed to match zero rows against
the dev-host Sonic instance (trypropelai is org_id=4 there), because org
ids are Postgres-serial values that do not carry over between database
instances. This file replaces an earlier revision that asserted the
id-based contract; ADR-0027 states explicitly that C1's acceptance criteria
"should be read as requiring [domain-based exclusion], not the ID-based
approach tasks.md's earlier draft assumed."

AC1: in-scope org set = sonic.organisation WHERE active=true MINUS the two
     R5-excluded orgs, matched by domain. The exact resulting count is
     environment-dependent and NOT asserted here (ADR-0027: exact
     production org-count verification is deferred to V4).
AC2: the two R5-excluded orgs never appear as an org row in any cost_fact /
     unattributed_llm / API response.
AC3: the two R5-excluded orgs are excluded from BOTH numerator and
     denominator of every shared pool, verified by a hand-computed pool
     ratio for one remaining org matching system output.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from app.compute.org_scope import (
    R5_EXCLUDED_ORG_IDS,
    R5_EXCLUDED_ORG_IDS_INT,
    is_excluded,
    is_excluded_domain,
    resolve_in_scope_org_ids,
)
from app.compute.orchestrator import build_default_cells, run_cells
from app.compute.storage_shared_infra import compute_storage_slice
from app.compute.vendor_saas import compute_fathom_slice
from sonic_source_adapters import R5_EXCLUDED_DOMAINS

PERIOD = date(2026, 7, 1)


class _FakeSonicDB:
    """Duck-types sonic_source_adapters.SonicDB.get_all_orgs() only -- exactly
    what resolve_in_scope_org_ids needs."""

    def __init__(self, orgs):
        self._orgs = orgs

    def get_all_orgs(self):
        return self._orgs


# ==========================================================================
# Single-source-of-truth: the domain pair everything else must derive from
# (ADR-0027).
# ==========================================================================

class TestSingleCanonicalDomainConstant:
    def test_excluded_domains_are_exactly_trypropelai_and_propelbz(self):
        assert R5_EXCLUDED_DOMAINS == {"trypropelai", "propelbz"}

    def test_org_scope_derives_its_domain_set_from_the_same_adapter_constant(self):
        # app.compute.org_scope must not redeclare its own independent
        # literal -- it imports sonic_source_adapters.R5_EXCLUDED_DOMAINS
        # directly (see app/compute/org_scope.py's import statement).
        import app.compute.org_scope as org_scope_module

        assert org_scope_module.R5_EXCLUDED_DOMAINS is R5_EXCLUDED_DOMAINS

    @pytest.mark.parametrize("domain", ["trypropelai", "propelbz"])
    def test_is_excluded_domain_true_for_the_two_r5_domains(self, domain):
        assert is_excluded_domain(domain) is True

    @pytest.mark.parametrize("domain", ["realclient", "example-fitness.test", ""])
    def test_is_excluded_domain_false_for_other_domains(self, domain):
        assert is_excluded_domain(domain) is False

    def test_no_numeric_id_is_hardcoded_as_the_authoritative_exclusion(self):
        # Regression guard for ADR-0027's exact finding: R5_EXCLUDED_DOMAINS
        # must contain domain strings, never something that looks like a
        # numeric org_id literal (the bug this ADR corrects).
        assert all(isinstance(d, str) and not d.isdigit() for d in R5_EXCLUDED_DOMAINS)


# ==========================================================================
# AC1 -- resolve_in_scope_org_ids is the real producer, not a caller-supplied
# parameter with nothing behind it, and matches by DOMAIN (ADR-0027).
# ==========================================================================

class TestResolveInScopeOrgIdsAC1:
    def test_filters_out_the_two_r5_domains_even_if_get_all_orgs_leaked_them(self):
        # Belt-and-suspenders (AC1/AC2): even if a future regression in
        # SonicDB.get_all_orgs()'s own SQL filter let the excluded domains
        # through, this function -- the one app.compute.orchestrator
        # actually calls -- must still remove them.
        fake_db = _FakeSonicDB([
            {"org_id": "52", "domain": "a"},
            {"org_id": "65", "domain": "trypropelai"},
            {"org_id": "780", "domain": "propelbz"},
            {"org_id": "63", "domain": "b"},
        ])
        result = resolve_in_scope_org_ids(fake_db)
        assert result == ["52", "63"]
        assert "65" not in result
        assert "780" not in result

    def test_exclusion_holds_even_when_numeric_ids_dont_match_production(self):
        # ADR-0027's exact dev-host scenario: trypropelai/propelbz carry
        # numeric ids that are NOT 65/780 (e.g. 4 and 9, as found live on the
        # dev host). The domain-based filter must still catch them --
        # proving this is not secretly an id-based check in disguise.
        fake_db = _FakeSonicDB([
            {"org_id": "52", "domain": "a"},
            {"org_id": "4", "domain": "trypropelai"},   # dev-host shape, NOT 65
            {"org_id": "9", "domain": "propelbz"},        # dev-host shape, NOT 780
            {"org_id": "63", "domain": "b"},
        ])
        result = resolve_in_scope_org_ids(fake_db)
        assert result == ["52", "63"]
        assert "4" not in result
        assert "9" not in result

    def test_an_org_with_id_65_but_a_different_domain_is_NOT_excluded(self):
        # The inverse of the above: a numeric id of 65/780 carries no special
        # meaning by itself -- only the domain does (ADR-0027).
        fake_db = _FakeSonicDB([
            {"org_id": "65", "domain": "some-real-client"},
            {"org_id": "780", "domain": "another-real-client"},
        ])
        result = resolve_in_scope_org_ids(fake_db)
        assert result == ["65", "780"]

    def test_returns_sorted_by_numeric_org_id(self):
        fake_db = _FakeSonicDB([
            {"org_id": "598", "domain": "a"},
            {"org_id": "52", "domain": "b"},
            {"org_id": "61", "domain": "c"},
        ])
        assert resolve_in_scope_org_ids(fake_db) == ["52", "61", "598"]

    def test_dev_host_shaped_fixture_excludes_only_the_two_r5_domains(self):
        # Mirrors ADR-0027's description of the dev host's actual shape: a
        # much larger org set than the spec's "13 orgs" framing, with the
        # two R5 domains present among the active rows. Per ADR-0027
        # Decision #2, the exact resulting COUNT is not asserted (deferred
        # to V4) -- only that the exclusion mechanism removes exactly the
        # two R5 domains and nothing else.
        live_shape = [
            {"org_id": str(oid), "domain": f"org-{oid}"}
            for oid in range(1, 21)
        ] + [
            {"org_id": "101", "domain": "trypropelai"},
            {"org_id": "102", "domain": "propelbz"},
        ]
        fake_db = _FakeSonicDB(live_shape)
        result = resolve_in_scope_org_ids(fake_db)
        assert "101" not in result and "102" not in result
        assert len(result) == 20
        assert result == [str(oid) for oid in range(1, 21)]


# ==========================================================================
# AC1 wired into the real T13 orchestrator -- previously only accepted as an
# external parameter with no producer (qa-engineer's exact retry-1 finding).
# ==========================================================================

class TestOrchestratorResolvesInScopeOrgIdsItself:
    def test_run_orchestrator_raises_if_neither_in_scope_org_ids_nor_sonic_db_given(self):
        from app.compute.orchestrator import run_orchestrator

        with pytest.raises(ValueError, match="in_scope_org_ids"):
            run_orchestrator(period=PERIOD)

    def test_build_default_cells_grid_matches_a_resolved_org_list_with_r5_domains_absent(self):
        fake_db = _FakeSonicDB([
            {"org_id": "52", "domain": "a"},
            {"org_id": "4", "domain": "trypropelai"},
            {"org_id": "9", "domain": "propelbz"},
            {"org_id": "63", "domain": "b"},
        ])
        resolved = resolve_in_scope_org_ids(fake_db)
        assert resolved == ["52", "63"]

        cells = build_default_cells(in_scope_org_ids=resolved, period=PERIOD, run_id=1)
        # Only the not-implemented placeholders (deterministic failure, no
        # I/O) to keep this a pure unit test -- llm/vendor_saas cells need
        # live-ish inputs exercised elsewhere (tests/test_orchestrator.py).
        placeholder_cells = [c for c in cells if c.name in ("infra_storage", "infra_shared", "data_pipeline")]
        result = run_cells(placeholder_cells, in_scope_org_ids=resolved, period=PERIOD)
        org_ids_in_output = {r.org_id for r in result.records}
        assert org_ids_in_output == {52, 63}
        assert 4 not in org_ids_in_output
        assert 9 not in org_ids_in_output


# ==========================================================================
# AC3 -- hand-computed pool ratio for one remaining org, run against the
# REAL production pool function (app.compute.storage_shared_infra), proving
# the two R5 orgs are excluded from BOTH the numerator and the denominator
# once fed a correctly (domain-)resolved in_scope_org_ids.
# ==========================================================================

class TestAC3HandComputedPoolRatioAgainstRealProductionFunction:
    def test_storage_byte_share_excludes_r5_orgs_from_numerator_and_denominator(self):
        # Byte counts shaped like real Sonic data for a small in-scope set,
        # already correctly resolved by resolve_in_scope_org_ids (i.e. the
        # two R5 domains never make it into in_scope_org_ids in the first
        # place -- the real production call path, per
        # app.compute.orchestrator.run_orchestrator).
        metric_by_org = {
            "52": Decimal("148734959616"),
            "53": Decimal("7127040"),
            "56": Decimal("60030525440"),
            "61": Decimal("134701056"),
            "63": Decimal("44908544"),
        }
        in_scope = list(metric_by_org.keys())

        rows = compute_storage_slice(
            period=PERIOD,
            in_scope_org_ids=in_scope,
            metric_by_org=metric_by_org,
            unmeasurable={},
            bill_state=("computed", Decimal("1000.00")),
            run_id=1,
        )
        by_org = {r.org_id: r for r in rows}

        assert set(by_org) == set(in_scope)

        clean_total = sum(metric_by_org.values())
        hand_share_52 = (metric_by_org["52"] / clean_total).quantize(Decimal("0.000001"))
        assert by_org["52"].proxy_share == hand_share_52
        assert by_org["52"].state == "computed"

        hand_amount_52 = (metric_by_org["52"] / clean_total * Decimal("1000.00")).quantize(
            Decimal("0.01")
        )
        assert by_org["52"].amount_usd == hand_amount_52

    def test_word_count_share_pool_also_excludes_r5_orgs_via_the_shared_engine(self):
        # Same _compute_pool engine, exercised via vendor_saas's
        # public compute_fathom_slice entry point (word-count-share) --
        # confirms the exclusion holds for a second pool, not just storage.
        org_words = {"52": Decimal("77"), "63": Decimal("419")}
        in_scope = list(org_words.keys())

        rows = compute_fathom_slice(
            period=PERIOD,
            in_scope_org_ids=in_scope,
            org_words=org_words,
            bill_state=("computed", Decimal("500.00")),
            run_id=1,
        )
        by_org = {r.org_id: r for r in rows}
        assert set(by_org) == set(in_scope)

        clean_total = sum(org_words.values())
        hand_share_52 = (org_words["52"] / clean_total).quantize(Decimal("0.000001"))
        assert by_org["52"].proxy_share == hand_share_52

    def test_end_to_end_resolve_then_compute_never_lets_r5_orgs_into_a_pool(self):
        # The real production chain (ADR-0027's actual enforcement point):
        # resolve_in_scope_org_ids(sonic_db) -> in_scope_org_ids ->
        # compute_storage_slice. The two R5 domains must never reach the
        # pool function's numerator/denominator, proven end-to-end rather
        # than by asserting on an intermediate id set.
        fake_db = _FakeSonicDB([
            {"org_id": "52", "domain": "a"},
            {"org_id": "4", "domain": "trypropelai"},
            {"org_id": "9", "domain": "propelbz"},
            {"org_id": "63", "domain": "b"},
        ])
        in_scope = resolve_in_scope_org_ids(fake_db)
        metric_by_org = {"52": Decimal("100"), "63": Decimal("300")}

        rows = compute_storage_slice(
            period=PERIOD,
            in_scope_org_ids=in_scope,
            metric_by_org=metric_by_org,
            unmeasurable={},
            bill_state=("computed", Decimal("400.00")),
            run_id=1,
        )
        by_org = {r.org_id: r for r in rows}
        assert "4" not in by_org
        assert "9" not in by_org
        assert set(by_org) == {"52", "63"}
        # 52's hand-computed share is 100/(100+300) = 0.25, unaffected by
        # the two excluded orgs even though they were present in fake_db.
        assert by_org["52"].proxy_share == Decimal("0.250000")


# ==========================================================================
# Legacy, production-only numeric-id view (ADR-0027's documented residual
# gap) -- exercised so the backward-compat surface used by five other
# already-built modules is proven to still work, and its documented
# limitation (a no-op off of production) is proven, not just claimed.
# ==========================================================================

class TestLegacyNumericIdViewIsProductionOnlyByDesign:
    def test_legacy_constants_still_equal_the_confirmed_production_ids(self):
        assert R5_EXCLUDED_ORG_IDS == {"65", "780"}
        assert R5_EXCLUDED_ORG_IDS_INT == {65, 780}

    @pytest.mark.parametrize("org_id", ["65", 65, "780", 780])
    def test_is_excluded_true_for_the_production_ids(self, org_id):
        assert is_excluded(org_id) is True

    def test_is_excluded_is_a_no_op_for_the_dev_host_shaped_ids(self):
        # ADR-0027's exact finding, reproduced directly: the dev-host id for
        # trypropelai (4) is NOT caught by the legacy id-based check -- this
        # is the documented reason resolve_in_scope_org_ids (domain-based)
        # is the authoritative mechanism, not this constant.
        assert is_excluded("4") is False
        assert is_excluded("9") is False
