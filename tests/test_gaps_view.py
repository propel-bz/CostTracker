"""tasks.md W7 -- Cost-gaps view UI + R16 honesty copy + pool_degraded surfacing.

Covers W7's seven acceptance criteria:
  AC1 -- every currently Blocked (org, category, period) cell is listed,
         grouped by stated reason; none silently missing.
  AC2 -- explicit copy states a heavily-populated blocked list at launch is
         expected/honest, not an error (R16's test = literal presence).
  AC3 -- `pool_degraded` cells surface here too, in a section VISUALLY/
         STRUCTURALLY distinct from genuinely Blocked entries; a composite
         cell Blocked on one vendor and degraded on another names both
         distinctly.
  AC4 -- HubSpot's blocked reason names the ADR-0013 upstream-coupling cause
         legibly, distinct from a generic "spend-share input missing".
  AC5 -- a source-error Blocked cause reads distinctly from an
         awaiting-data Blocked cause; R16's "expected, not an error" copy is
         never misapplied to a genuine error condition.
  AC6 -- zero blocked/degraded entries reads as a positive state, not blank.
  AC7 -- a cell whose bill has since arrived (state flips Blocked ->
         Computed) does not linger stale -- the view is always-live, not a
         cached snapshot.

Two groups, mirroring tests/test_costs_api.py's established split:
  - Pure-Python tests (no database): `classify_blocked_reason`,
    `build_gaps_payload`, `render_gaps_body` exercised directly against
    synthetic `raw` dicts shaped like `costs_api.fetch_gaps_response`'s
    real return value -- always runs, and is the RELIABLE way to test AC6's
    true zero-state (`fetch_gaps_response` has no period filter -- it is a
    genuinely global, whole-table query by design (W2, already PASS) -- so
    a literal "nothing anywhere is blocked" assertion against the shared
    live standing DB would be flaky/false-negative-prone whenever some
    OTHER fixture/run has live rows; this module tests that state
    deterministically instead).
  - Live-DB tests (skipped unless APP_DATABASE_URL is set/reachable):
    exercise the real `/gaps` route end-to-end via FastAPI's TestClient
    against a real Postgres, seeding rows through the real `cost_fact`
    table (never mocking `costs_api.fetch_gaps_response` itself, so this
    proves the whole path -- route -> W2's already-verified data layer ->
    this ticket's rendering -- not just this ticket's own code in
    isolation).

Fixture hygiene for the shared standing environment (F8): this file only
ever touches rows it creates itself, keyed on a small set of sentinel
org_ids (90701-90799, "W7") and a period range (2037-01..2037-03, "7") kept
distinct from every other test file's own fixture org_ids/periods
(test_costs_api.py: 90001-90099 / 2031; test_t15_persistence.py: 1/2/99/101/
102 / 2026-07..2026-09).
"""
from __future__ import annotations

import os
import unittest
from datetime import date
from decimal import Decimal

try:
    import psycopg2
except ImportError:  # pragma: no cover
    psycopg2 = None

from app.web.gaps_render import (
    AZURE_DETAIL_COLLAPSE_THRESHOLD,
    AZURE_DETAIL_OPEN_GROUP_CAP,
    CATEGORY_AWAITING_DATA,
    CATEGORY_DESCRIPTIONS,
    CATEGORY_LABELS,
    CATEGORY_MISSING_EXPECTED_TABLE,
    CATEGORY_MISSING_INPUT_DATA,
    CATEGORY_NO_WAREHOUSE_SCHEMA,
    CATEGORY_OTHER,
    CATEGORY_SOURCE_ERROR,
    CATEGORY_UPSTREAM_COUPLING,
    HONESTY_NOTE,
    ZERO_STATE_NOTE,
    _azure_group_defaults_collapsed,
    azure_bill_degraded_note,
    build_gaps_payload,
    classify_blocked_reason,
    render_gaps_body,
)

DSN = os.environ.get("APP_DATABASE_URL")


def _db_available() -> bool:
    if psycopg2 is None or not DSN:
        return False
    try:
        conn = psycopg2.connect(DSN)
        conn.close()
        return True
    except Exception:
        return False


DB_AVAILABLE = _db_available()


# ---------------------------------------------------------------------------
# Pure-Python: AC4/AC5 -- classification against the REAL production
# `blocked_reason` strings the compute layer emits today (surveyed directly
# from app/compute/{llm_cost,storage_shared_infra,data_pipeline,
# vendor_saas}.py -- see this ticket's completion report for the full
# survey). Never mutates or re-derives those strings; only classifies them.
# ---------------------------------------------------------------------------

class ClassifyBlockedReasonTests(unittest.TestCase):
    # -- AC4: HubSpot's ADR-0013 upstream-coupling cause, ONLY for HubSpot,
    #    ONLY for the specific shape compute_hubspot_slice emits. --

    def test_ac4_hubspot_upstream_coupling_reason_is_its_own_category(self):
        reason = "no hubspot already_allocated_spend_usd data for org 42 in 2037-01"
        self.assertEqual(
            classify_blocked_reason(reason, vendor_slice="hubspot"), CATEGORY_UPSTREAM_COUPLING
        )

    def test_ac4_hubspot_missing_bill_is_awaiting_data_not_upstream_coupling(self):
        # A HubSpot cell can ALSO be blocked on a plain missing bill -- that
        # is the ordinary awaiting_data cause, never conflated with the
        # ADR-0013 upstream-coupling cause above.
        reason = "no manual_bill_total entered for vendor_saas (hubspot) / 2037-01"
        self.assertEqual(
            classify_blocked_reason(reason, vendor_slice="hubspot"), CATEGORY_AWAITING_DATA
        )

    def test_ac4_non_hubspot_vendor_never_classified_as_upstream_coupling(self):
        # The identical shape for Fathom/Notion is a different (per-org
        # unmeasurable input) cause, not HubSpot's ADR-0013 coupling.
        reason = "no fathom word_count data for org 42 in 2037-01"
        self.assertNotEqual(
            classify_blocked_reason(reason, vendor_slice="fathom"), CATEGORY_UPSTREAM_COUPLING
        )
        self.assertEqual(
            classify_blocked_reason(reason, vendor_slice="fathom"), CATEGORY_MISSING_INPUT_DATA
        )

    # -- AC5: a genuine source-error reads distinctly from awaiting-data. --

    def test_ac5_fathom_api_error_is_source_error(self):
        reason = "Fathom API error while fetching transcripts: boom"
        self.assertEqual(classify_blocked_reason(reason, vendor_slice="fathom"), CATEGORY_SOURCE_ERROR)

    def test_ac5_langfuse_unreachable_is_source_error(self):
        reason = "Langfuse/Sonic unreachable or query failed: ConnectionError(...)"
        self.assertEqual(classify_blocked_reason(reason, vendor_slice=None), CATEGORY_SOURCE_ERROR)

    def test_ac5_missing_credential_is_source_error(self):
        self.assertEqual(
            classify_blocked_reason(
                "FATHOM_API_KEY not set (T7 MissingCredentialError) -- Fathom source unavailable",
                vendor_slice="fathom",
            ),
            CATEGORY_SOURCE_ERROR,
        )
        self.assertEqual(
            classify_blocked_reason(
                "LANGFUSE_HOST/LANGFUSE_PUBLIC_KEY/LANGFUSE_SECRET_KEY not fully set "
                "-- cannot compute LLM cost.",
                vendor_slice=None,
            ),
            CATEGORY_SOURCE_ERROR,
        )

    def test_ac5_awaiting_data_reasons_never_classified_as_source_error(self):
        for reason in (
            "monthly total not supplied for infra_storage / 2037-01",
            "monthly pipeline total not supplied for data_pipeline / 2037-01",
            "no manual_bill_total entered for vendor_saas (fathom) / 2037-01",
        ):
            self.assertEqual(classify_blocked_reason(reason, vendor_slice=None), CATEGORY_AWAITING_DATA)
            self.assertNotEqual(
                classify_blocked_reason(reason, vendor_slice=None), CATEGORY_SOURCE_ERROR
            )

    # 2026-07 split (standalone follow-up ticket, direct consequence of
    # `gaps_render.py`'s CATEGORY_DATA_INTEGRITY_GAP split into two
    # constants): a live, read-only investigation against Sonic's
    # production Postgres confirmed "no schema at all" (orgs 54/57/58, ZERO
    # tables in their warehouse-schema namespace) and "schema exists but is
    # missing the one `reporting_ingestion_runs` tracking table" (orgs
    # 56/60/63/64/599, real/substantial data in every OTHER table) are
    # genuinely distinct causes -- no longer one combined test/category.

    def test_no_warehouse_schema_reasons(self):
        # Covers both the "not yet verified" (no `org_warehouse_map` row at
        # all) and "verified no schema" shapes -- both mean there is no
        # schema namespace to query, the case (a) split from case (b) below.
        for reason in (
            "org 42 has no org_warehouse_map entry (not yet verified, T4 AC2 gap) "
            "-- cannot compute data-pipeline row share, excluded from denominator",
            "org 42 has a verified 'no warehouse schema' state in org_warehouse_map "
            "-- cannot compute data-pipeline row share, excluded from denominator",
            "org 42 verified with no warehouse schema (RK3 / T4 AC2 no-schema state) "
            "-- storage/shared-infra unmeasurable",
        ):
            self.assertEqual(
                classify_blocked_reason(reason, vendor_slice=None), CATEGORY_NO_WAREHOUSE_SCHEMA
            )

    def test_missing_expected_table_reason(self):
        # Case (b): the schema itself exists and is genuinely populated --
        # only the one `reporting_ingestion_runs` tracking table is absent.
        # Must NOT collapse into CATEGORY_NO_WAREHOUSE_SCHEMA above; a
        # populated schema missing one table is a different, less severe
        # condition than having no schema at all.
        reason = (
            "warehouse_a.reporting_ingestion_runs does not exist for org 42 "
            "-- excluded from denominator, not counted as 0 rows (UndefinedTable)"
        )
        self.assertEqual(
            classify_blocked_reason(reason, vendor_slice=None), CATEGORY_MISSING_EXPECTED_TABLE
        )
        self.assertNotEqual(
            classify_blocked_reason(reason, vendor_slice=None), CATEGORY_NO_WAREHOUSE_SCHEMA
        )

    def test_unrecognized_reason_falls_to_other_not_silently_dropped(self):
        self.assertEqual(classify_blocked_reason("some future reason nobody wrote yet"), CATEGORY_OTHER)
        self.assertEqual(classify_blocked_reason(None), CATEGORY_OTHER)

    def test_ac5_source_error_description_never_uses_expected_honest_framing(self):
        # The R16 "expected, not an error" copy (AC2) must never attach to a
        # genuine error condition. The source_error description DOES use the
        # word "expected" (it explicitly says the condition is NOT one of
        # the expected states, to contrast it) -- the substantive check is
        # the affirmative "expected and honest" framing phrase itself (used
        # verbatim by the causes R16 actually applies to, below), which must
        # never appear in the source_error description.
        self.assertNotIn("expected and honest", CATEGORY_DESCRIPTIONS[CATEGORY_SOURCE_ERROR].lower())
        self.assertIn("expected and honest", CATEGORY_DESCRIPTIONS[CATEGORY_AWAITING_DATA].lower())
        self.assertIn("expected and honest", CATEGORY_DESCRIPTIONS[CATEGORY_UPSTREAM_COUPLING].lower())

    # -- AW1 (specs/002-azure-live-cost-source), design.md's "Required
    #    companion edit": CATEGORY_SOURCE_ERROR's description previously
    #    enumerated Fathom/Notion/Langfuse only, which would read as if
    #    Azure could never land in this bucket even though the classifier
    #    itself already correctly routes an Azure reason here (below). --

    def test_aw1_source_error_description_names_azure_too(self):
        self.assertIn("Azure", CATEGORY_DESCRIPTIONS[CATEGORY_SOURCE_ERROR])

    def test_aw1_real_azure_missing_credential_reason_is_source_error(self):
        # The EXACT reason text `app.compute.orchestrator.run_cells`'s
        # `_blocked_fallback` produces when `AzureInfraCostSource.__init__`
        # raises `MissingCredentialError` for a missing
        # `AZURE_SUBSCRIPTION_ID` (R7) -- read directly from
        # `app/compute/azure_infra_cost.py`'s own raise, not invented here.
        # No "T7"-style internal ticket token in this string (design.md's
        # R7 correction over the pre-existing Fathom/Notion precedent) --
        # asserted explicitly below, not just assumed.
        reason = (
            "infra_storage producer failed: MissingCredentialError: AZURE_SUBSCRIPTION_ID "
            "not set -- refusing to construct an Azure cost source without a genuine "
            "subscription id (R7; mirrors sonic_source_adapters.py's pure-live adapter "
            "contract -- see FathomSource/NotionSource)."
        )
        self.assertEqual(classify_blocked_reason(reason, vendor_slice=None), CATEGORY_SOURCE_ERROR)
        self.assertNotIn("T7 ", reason)
        self.assertNotIn("(T7", reason)


# ---------------------------------------------------------------------------
# Pure-Python: AW1 AC2/AC3 -- the Azure-sourced-bucket detail rendering
# (design.md R5/R6): per-(cost_type, period) caveat + nested resource-line
# disclosure, against synthetic `azure_detail_by_bucket` groups shaped
# exactly like `costs_api._fetch_azure_detail_by_bucket`'s real output.
# ---------------------------------------------------------------------------

def _azure_line(
    *,
    resource_name="(Databricks workspace)",
    resource_group="databricks",
    resource_type="Microsoft.Databricks/workspaces",
    category="Azure Databricks -- DBU consumption",
    note="Missing required env var(s): DATABRICKS_HOST, DATABRICKS_TOKEN (see .env.example). "
    "This is EXPECTED and correct for now, not a bug to chase further.",
):
    return {
        "resource_name": resource_name,
        "resource_group": resource_group,
        "resource_type": resource_type,
        "category": category,
        "method": "unavailable",
        "note": note,
    }


def _azure_group(*, cost_type="data_pipeline", period="2037-01", lines=None):
    lines = lines if lines is not None else [_azure_line()]
    return {
        "cost_type": cost_type,
        "period": period,
        "excluded_line_count": len(lines),
        "lines": lines,
    }


class AzureDetailRenderTests(unittest.TestCase):
    # -- AC2/R6: the specific resource line(s) responsible are named, not
    #    merely "degraded". --

    def test_ac2_named_resource_line_rendered_under_degraded_bucket(self):
        raw = _raw(pool_degraded=[
            {"org_id": "90701", "cost_type": "data_pipeline", "vendor_slice": None, "period": "2037-01"}
        ])
        raw["azure_detail_by_bucket"] = [_azure_group()]
        payload = build_gaps_payload(raw)
        html = render_gaps_body(payload)
        self.assertIn('id="gaps-azure-detail"', html)
        self.assertIn("(Databricks workspace)", html)
        self.assertIn("databricks", html)
        self.assertIn("DATABRICKS_HOST, DATABRICKS_TOKEN", html)
        self.assertIn("1 line excluded", html)

    # -- AC3/R5: the caveat names the count and says "understate", never
    #    reuses DEGRADED_SECTION_NOTE's "overstate" direction for this cause. --

    def test_ac3_azure_caveat_names_count_and_says_understate_not_overstate(self):
        raw = _raw()
        raw["azure_detail_by_bucket"] = [_azure_group(lines=[_azure_line(), _azure_line(resource_name="res-2")])]
        payload = build_gaps_payload(raw)
        html = render_gaps_body(payload)
        note = azure_bill_degraded_note(2)
        self.assertIn("2 Azure resource lines", note)
        # The affirmative claim is "may UNDERSTATE"; the note also names and
        # explicitly REJECTS the opposite direction ("not overstate it") for
        # contrast -- both substrings are checked so a future edit can't
        # silently drop either half of the direction-correction. Checked
        # against the RENDERED html too (HTML-escaped, so "2 Azure resource
        # lines excluded" -- the part with no apostrophe -- is the safe
        # literal substring to assert there).
        self.assertIn("may UNDERSTATE", note)
        self.assertIn("not overstate it", note)
        self.assertIn("2 Azure resource lines priced", html)
        self.assertIn("may UNDERSTATE real spend", html)
        self.assertIn("not overstate it", html)
        # Reuses the SAME degraded-section container/styling as the
        # pre-existing sibling-unmeasurable cause -- both notes appear
        # inside the one `id="gaps-degraded"` section, never a second,
        # differently-styled surface. (DEGRADED_SECTION_NOTE/`note` both
        # contain apostrophes that `_esc` HTML-escapes on the way out, so
        # this checks an apostrophe-free substring of each rather than the
        # raw constant verbatim.)
        degraded_section = html[html.index('id="gaps-degraded"') :]
        self.assertIn("at least one sibling org in the same pool is unmeasurable", degraded_section)
        self.assertIn("may UNDERSTATE real spend", degraded_section)

    def test_azure_detail_json_parity_fields_present(self):
        raw = _raw()
        raw["azure_detail_by_bucket"] = [_azure_group()]
        payload = build_gaps_payload(raw)
        self.assertIn("azure_detail_by_bucket", payload)
        group = payload["azure_detail_by_bucket"][0]
        self.assertEqual(group["cost_type"], "data_pipeline")
        self.assertEqual(group["period"], "2037-01")
        self.assertEqual(group["excluded_line_count"], 1)
        self.assertEqual(group["degraded_note"], azure_bill_degraded_note(1))
        self.assertEqual(group["lines"][0]["resource_name"], "(Databricks workspace)")

    # -- design.md R6 "Edge -- Databricks volume": a permanently-unavailable
    #    -by-design group (its own note says "EXPECTED") defaults collapsed
    #    even with a single line, so it reads as background, not an incident. --

    def test_permanent_by_design_group_defaults_collapsed(self):
        raw = _raw()
        raw["azure_detail_by_bucket"] = [_azure_group(lines=[_azure_line()])]
        payload = build_gaps_payload(raw)
        html = render_gaps_body(payload)
        details_html = html[html.index('<details class="gaps-azure-lines"') :]
        details_tag = details_html[: details_html.index(">") + 1]
        self.assertNotIn(" open", details_tag)

    # -- qa-engineer finding: a plain substring check for "expected" also
    #    matches "unexpected"/"unexpectedly" -- a genuinely live, transient,
    #    single-line incident note must NOT false-positive into "permanent,
    #    by-design" and wrongly default-collapse (design.md's "Happy path":
    #    a handful of lines should just be visible). --

    def test_note_containing_unexpectedly_does_not_false_positive_as_by_design(self):
        note = "Monitor metric query returned a value that priced unexpectedly -- investigate."
        # Unit-level: the exact qa-engineer repro against the helper itself.
        self.assertFalse(
            _azure_group_defaults_collapsed(
                [{"resource_name": "vm-prod-1", "resource_group": "rg-infra", "note": note}]
            )
        )
        # Render-level: the SAME case must default-expanded (` open` present)
        # end to end through build_gaps_payload/render_gaps_body, not just
        # against the helper in isolation.
        raw = _raw()
        raw["azure_detail_by_bucket"] = [
            _azure_group(cost_type="infra_shared", lines=[_azure_line(resource_name="vm-prod-1", note=note)])
        ]
        payload = build_gaps_payload(raw)
        html = render_gaps_body(payload)
        details_html = html[html.index('<details class="gaps-azure-lines"') :]
        details_tag = details_html[: details_html.index(">") + 1]
        self.assertIn(" open", details_tag)

    # -- design.md R6 "Happy path": a handful of transient (non-by-design)
    #    lines is simply shown, not collapsed. --

    def test_transient_handful_of_lines_defaults_expanded(self):
        raw = _raw()
        lines = [_azure_line(resource_name=f"vm-{i}", note="Monitor metric query failed.") for i in range(2)]
        raw["azure_detail_by_bucket"] = [_azure_group(cost_type="infra_shared", lines=lines)]
        payload = build_gaps_payload(raw)
        html = render_gaps_body(payload)
        details_html = html[html.index('<details class="gaps-azure-lines"') :]
        details_tag = details_html[: details_html.index(">") + 1]
        self.assertIn(" open", details_tag)

    # -- design.md R6 Open Question ("collapse threshold"): a large,
    #    non-by-design group collapses by count alone. --

    def test_large_transient_group_collapses_by_count_threshold(self):
        raw = _raw()
        lines = [
            _azure_line(resource_name=f"vm-{i}", note="Monitor metric query failed.")
            for i in range(AZURE_DETAIL_COLLAPSE_THRESHOLD + 1)
        ]
        raw["azure_detail_by_bucket"] = [_azure_group(cost_type="infra_shared", lines=lines)]
        payload = build_gaps_payload(raw)
        html = render_gaps_body(payload)
        details_html = html[html.index('<details class="gaps-azure-lines"') :]
        details_tag = details_html[: details_html.index(">") + 1]
        self.assertNotIn(" open", details_tag)

    # -- design.md R6 "Error (upstream data gap)": a line missing its `note`
    #    renders an explicit placeholder, never a silently empty cell. --

    def test_missing_note_renders_explicit_placeholder_not_blank(self):
        raw = _raw()
        raw["azure_detail_by_bucket"] = [_azure_group(lines=[_azure_line(note="")])]
        payload = build_gaps_payload(raw)
        html = render_gaps_body(payload)
        self.assertIn("no note recorded", html)

    # -- AC6 extended: Azure detail present, but zero Blocked/pool_degraded
    #    cost_fact rows -- a defensive data-layer-drift edge, must still
    #    render (never silently absorbed into the positive empty state). --

    def test_azure_detail_alone_is_not_treated_as_the_positive_empty_state(self):
        raw = _raw()
        raw["azure_detail_by_bucket"] = [_azure_group()]
        payload = build_gaps_payload(raw)
        self.assertFalse(payload["is_empty"])
        html = render_gaps_body(payload)
        self.assertIn('id="gaps-azure-detail"', html)
        self.assertNotIn('id="gaps-empty-state"', html)

    def test_true_zero_state_still_has_no_azure_detail_markup(self):
        payload = build_gaps_payload(_raw())
        self.assertTrue(payload["is_empty"])
        html = render_gaps_body(payload)
        self.assertNotIn('id="gaps-azure-detail"', html)

    # -- Ticket 4: caps how many Azure-detail groups can default OPEN
    #    simultaneously (AZURE_DETAIL_OPEN_GROUP_CAP). All 5 groups below are
    #    individually eligible to be open (a single transient line each,
    #    well under AZURE_DETAIL_COLLAPSE_THRESHOLD and not by-design), so
    #    without the cap all 5 would render open -- only the first
    #    AZURE_DETAIL_OPEN_GROUP_CAP should. --

    def test_open_group_cap_limits_simultaneously_open_azure_groups(self):
        raw = _raw()
        num_groups = AZURE_DETAIL_OPEN_GROUP_CAP + 2
        raw["azure_detail_by_bucket"] = [
            _azure_group(
                cost_type="infra_shared",
                period=f"2037-0{i + 1}",
                lines=[_azure_line(resource_name=f"vm-{i}", note="Monitor metric query failed.")],
            )
            for i in range(num_groups)
        ]
        payload = build_gaps_payload(raw)
        html = render_gaps_body(payload)
        detail_html = html[html.index('id="gaps-azure-detail"') :]
        segments = detail_html.split('<details class="gaps-azure-lines"')[1:]
        self.assertEqual(len(segments), num_groups)
        open_flags = []
        for seg in segments:
            tag = seg[: seg.index(">") + 1]
            open_flags.append(" open" in tag)
        self.assertEqual(open_flags[:AZURE_DETAIL_OPEN_GROUP_CAP], [True] * AZURE_DETAIL_OPEN_GROUP_CAP)
        self.assertEqual(
            open_flags[AZURE_DETAIL_OPEN_GROUP_CAP:],
            [False] * (num_groups - AZURE_DETAIL_OPEN_GROUP_CAP),
        )


# ---------------------------------------------------------------------------
# Pure-Python: AC1/AC3/AC6 against synthetic `raw` payloads shaped exactly
# like `costs_api.fetch_gaps_response`'s real return value.
# ---------------------------------------------------------------------------

def _raw(blocked_by_reason=None, pool_degraded=None):
    blocked_by_reason = blocked_by_reason or []
    pool_degraded = pool_degraded or []
    return {
        "blocked_count": sum(g["count"] for g in blocked_by_reason),
        "pool_degraded_count": len(pool_degraded),
        "blocked_by_reason": blocked_by_reason,
        "pool_degraded": pool_degraded,
    }


class BuildGapsPayloadAndRenderTests(unittest.TestCase):
    def test_ac6_zero_entries_is_positive_not_blank(self):
        payload = build_gaps_payload(_raw())
        self.assertTrue(payload["is_empty"])
        html = render_gaps_body(payload)
        self.assertIn(ZERO_STATE_NOTE, html)
        # AC6: a blank page never satisfies "positive state" -- the honesty
        # note plus the explicit zero-state note must both be present, and
        # neither the Blocked nor the Degraded section markup is emitted
        # when there is genuinely nothing to show.
        self.assertIn(HONESTY_NOTE, html)
        self.assertNotIn('id="gaps-blocked"', html)
        self.assertNotIn('id="gaps-degraded"', html)

    def test_ac2_honesty_copy_present_even_with_real_data(self):
        raw = _raw(
            blocked_by_reason=[
                {
                    "reason": "monthly total not supplied for infra_storage / 2037-01",
                    "count": 1,
                    "entries": [
                        {"org_id": "90701", "cost_type": "infra_storage", "vendor_slice": None, "period": "2037-01"}
                    ],
                }
            ]
        )
        payload = build_gaps_payload(raw)
        html = render_gaps_body(payload)
        self.assertIn(HONESTY_NOTE, html)
        self.assertFalse(payload["is_empty"])

    def test_ac1_every_seeded_reason_group_appears_none_missing(self):
        raw = _raw(
            blocked_by_reason=[
                {
                    "reason": "monthly total not supplied for infra_storage / 2037-01",
                    "count": 1,
                    "entries": [
                        {"org_id": "90701", "cost_type": "infra_storage", "vendor_slice": None, "period": "2037-01"}
                    ],
                },
                {
                    "reason": "monthly pipeline total not supplied for data_pipeline / 2037-01",
                    "count": 1,
                    "entries": [
                        {"org_id": "90702", "cost_type": "data_pipeline", "vendor_slice": None, "period": "2037-01"}
                    ],
                },
                {
                    "reason": "Fathom API error while fetching transcripts: boom",
                    "count": 1,
                    "entries": [
                        {"org_id": "90701", "cost_type": "vendor_saas", "vendor_slice": "fathom", "period": "2037-01"}
                    ],
                },
            ]
        )
        payload = build_gaps_payload(raw)
        html = render_gaps_body(payload)
        self.assertEqual(payload["blocked_count"], 3)
        rendered_reasons = {
            group["reason"] for cat in payload["blocked_by_category"] for group in cat["groups"]
        }
        self.assertEqual(
            rendered_reasons,
            {
                "monthly total not supplied for infra_storage / 2037-01",
                "monthly pipeline total not supplied for data_pipeline / 2037-01",
                "Fathom API error while fetching transcripts: boom",
            },
        )
        for org_id in ("90701", "90702"):
            self.assertIn(f"org {org_id}", html)

    def test_ac3_and_ac5_source_error_and_awaiting_data_render_in_different_categories(self):
        raw = _raw(
            blocked_by_reason=[
                {
                    "reason": "monthly total not supplied for infra_storage / 2037-01",
                    "count": 1,
                    "entries": [
                        {"org_id": "90701", "cost_type": "infra_storage", "vendor_slice": None, "period": "2037-01"}
                    ],
                },
                {
                    "reason": "Fathom API error while fetching transcripts: boom",
                    "count": 1,
                    "entries": [
                        {"org_id": "90702", "cost_type": "vendor_saas", "vendor_slice": "fathom", "period": "2037-01"}
                    ],
                },
            ]
        )
        payload = build_gaps_payload(raw)
        categories = {cat["category"] for cat in payload["blocked_by_category"]}
        self.assertEqual(categories, {CATEGORY_AWAITING_DATA, CATEGORY_SOURCE_ERROR})
        html = render_gaps_body(payload)
        source_idx = html.index(CATEGORY_LABELS[CATEGORY_SOURCE_ERROR])
        awaiting_idx = html.index(CATEGORY_LABELS[CATEGORY_AWAITING_DATA])
        self.assertNotEqual(source_idx, awaiting_idx)

    def test_ac3_composite_cell_blocked_on_one_vendor_degraded_on_another(self):
        raw = _raw(
            blocked_by_reason=[
                {
                    "reason": "no manual_bill_total entered for vendor_saas (fathom) / 2037-01",
                    "count": 1,
                    "entries": [
                        {"org_id": "90703", "cost_type": "vendor_saas", "vendor_slice": "fathom", "period": "2037-01"}
                    ],
                },
            ],
            pool_degraded=[
                {"org_id": "90703", "cost_type": "vendor_saas", "vendor_slice": "notion", "period": "2037-01"},
            ],
        )
        payload = build_gaps_payload(raw)
        html = render_gaps_body(payload)
        blocked_section = html[html.index('id="gaps-blocked"') : html.index('id="gaps-degraded"')]
        degraded_section = html[html.index('id="gaps-degraded"') :]
        self.assertIn("fathom", blocked_section)
        self.assertNotIn("notion", blocked_section)
        self.assertIn("notion", degraded_section)
        self.assertNotIn("fathom", degraded_section)


# ---------------------------------------------------------------------------
# Live-DB: end-to-end through the real `/gaps` route, real `cost_fact` rows,
# W2's real (already-PASS) `fetch_gaps_response`.
# ---------------------------------------------------------------------------

@unittest.skipUnless(DB_AVAILABLE, "APP_DATABASE_URL not set/reachable")
class GapsViewLiveTests(unittest.TestCase):
    ORG_A = 90701
    ORG_B = 90702
    ORG_C = 90703
    P1 = date(2037, 1, 1)

    @classmethod
    def setUpClass(cls):
        from app.db.migrate import run_migrations

        run_migrations(dsn=DSN)

    def setUp(self):
        from app.db.connection import get_connection

        self.conn = get_connection(DSN)
        self._clean()

    def tearDown(self):
        self._clean()
        self.conn.close()

    def _clean(self):
        with self.conn.cursor() as cur:
            cur.execute(
                "DELETE FROM cost_fact WHERE org_id = ANY(%s)",
                ([self.ORG_A, self.ORG_B, self.ORG_C],),
            )
            # AW1: scoped to this file's own sentinel period (P1 = 2037-01),
            # NEVER a blanket `DELETE FROM azure_cost_line` -- other test
            # files (test_azure_cost_line.py/test_orchestrator.py/
            # test_scheduler.py) own that table's real-period (2026-07) rows
            # within their own fixtures; this file must not clobber those.
            cur.execute("DELETE FROM azure_cost_line WHERE period = %s", (self.P1,))
        self.conn.commit()

    def _insert_azure_line(
        self, *, bucket, period=None, resource_name="res", resource_group="rg",
        resource_type="Microsoft.Storage/storageAccounts", category="storage",
        method="unavailable", amount_usd=None, note="",
    ):
        period = period or self.P1
        with self.conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO azure_cost_line
                    (period, bucket, resource_name, resource_group, resource_type,
                     category, method, amount_usd, note)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING id
                """,
                (period, bucket, resource_name, resource_group, resource_type,
                 category, method, amount_usd, note),
            )
            (row_id,) = cur.fetchone()
        self.conn.commit()
        return row_id

    def _insert(
        self, org_id, cost_type, period, *, vendor_slice=None, state="computed",
        amount=None, reason=None, pool_degraded=False,
    ):
        with self.conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO cost_fact
                    (org_id, cost_type, vendor_slice, period, state, amount_usd,
                     blocked_reason, pool_degraded)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING id
                """,
                (org_id, cost_type, vendor_slice, period, state, amount, reason, pool_degraded),
            )
            (row_id,) = cur.fetchone()
        self.conn.commit()
        return row_id

    def _client(self):
        from fastapi.testclient import TestClient
        from app.web.main import create_app

        return TestClient(create_app())

    # -- AC1 --

    def test_ac1_every_seeded_blocked_cell_appears_grouped_none_missing(self):
        self._insert(
            self.ORG_A, "infra_storage", self.P1, state="blocked",
            reason="monthly total not supplied for infra_storage / 2037-01",
        )
        self._insert(
            self.ORG_B, "data_pipeline", self.P1, state="blocked",
            reason="monthly pipeline total not supplied for data_pipeline / 2037-01",
        )
        self._insert(
            self.ORG_A, "vendor_saas", self.P1, vendor_slice="fathom", state="blocked",
            reason="Fathom API error while fetching transcripts: boom",
        )
        resp = self._client().get("/gaps", headers={"Accept": "application/json"})
        self.assertEqual(resp.status_code, 200)
        body = resp.json()["data"]
        all_entries = [e for cat in body["blocked_by_category"] for g in cat["groups"] for e in g["entries"]]
        mine = [e for e in all_entries if e["org_id"] in (str(self.ORG_A), str(self.ORG_B))]
        self.assertEqual(len(mine), 3, mine)

        html = self._client().get("/gaps", headers={"Accept": "text/html"}).text
        for org_id in (self.ORG_A, self.ORG_B):
            self.assertIn(f"org {org_id}", html)

    # -- AC2 --

    def test_ac2_honesty_copy_literally_present_with_real_blocked_heavy_data(self):
        self._insert(
            self.ORG_A, "infra_storage", self.P1, state="blocked",
            reason="monthly total not supplied for infra_storage / 2037-01",
        )
        html = self._client().get("/gaps", headers={"Accept": "text/html"}).text
        self.assertIn(HONESTY_NOTE, html)
        body = self._client().get("/gaps", headers={"Accept": "application/json"}).json()
        self.assertEqual(body["data"]["honesty_note"], HONESTY_NOTE)

    # -- AC3 --

    def test_ac3_composite_cell_blocked_one_vendor_degraded_another_distinct_sections(self):
        self._insert(
            self.ORG_C, "vendor_saas", self.P1, vendor_slice="fathom", state="blocked",
            reason="no manual_bill_total entered for vendor_saas (fathom) / 2037-01",
        )
        self._insert(
            self.ORG_C, "vendor_saas", self.P1, vendor_slice="notion", state="computed",
            amount=Decimal("12.34"), pool_degraded=True,
        )
        html = self._client().get("/gaps", headers={"Accept": "text/html"}).text
        self.assertIn('id="gaps-blocked"', html)
        self.assertIn('id="gaps-degraded"', html)
        blocked_section = html[html.index('id="gaps-blocked"') : html.index('id="gaps-degraded"')]
        degraded_section = html[html.index('id="gaps-degraded"') :]
        self.assertIn(f"org {self.ORG_C}", blocked_section)
        self.assertIn("fathom", blocked_section)
        self.assertIn(f"org {self.ORG_C}", degraded_section)
        self.assertIn("notion", degraded_section)
        # Never conflated -- the blocked slice name never appears inside the
        # degraded section's own entry list and vice versa.
        self.assertNotIn("notion", blocked_section)

    # -- AC4 --

    def test_ac4_hubspot_upstream_coupling_reads_legibly_distinct_from_missing_bill(self):
        self._insert(
            self.ORG_A, "vendor_saas", self.P1, vendor_slice="hubspot", state="blocked",
            reason=f"no hubspot already_allocated_spend_usd data for org {self.ORG_A} in 2037-01",
        )
        self._insert(
            self.ORG_B, "vendor_saas", self.P1, vendor_slice="hubspot", state="blocked",
            reason="no manual_bill_total entered for vendor_saas (hubspot) / 2037-01",
        )
        html = self._client().get("/gaps", headers={"Accept": "text/html"}).text
        self.assertIn("ADR-0013", html)
        self.assertIn(CATEGORY_LABELS[CATEGORY_UPSTREAM_COUPLING], html)
        self.assertIn(CATEGORY_LABELS[CATEGORY_AWAITING_DATA], html)
        upstream_idx = html.index(CATEGORY_LABELS[CATEGORY_UPSTREAM_COUPLING])
        awaiting_idx = html.index(CATEGORY_LABELS[CATEGORY_AWAITING_DATA])
        self.assertNotEqual(upstream_idx, awaiting_idx)

    # -- AC5 --

    def test_ac5_source_error_reads_distinctly_from_awaiting_data_live(self):
        self._insert(
            self.ORG_A, "vendor_saas", self.P1, vendor_slice="fathom", state="blocked",
            reason="Fathom API error while fetching transcripts: boom",
        )
        self._insert(
            self.ORG_B, "infra_storage", self.P1, state="blocked",
            reason="monthly total not supplied for infra_storage / 2037-01",
        )
        body = self._client().get("/gaps", headers={"Accept": "application/json"}).json()["data"]
        by_cat = {cat["category"]: cat for cat in body["blocked_by_category"]}
        self.assertIn(CATEGORY_SOURCE_ERROR, by_cat)
        self.assertIn(CATEGORY_AWAITING_DATA, by_cat)
        self.assertNotIn("expected and honest", by_cat[CATEGORY_SOURCE_ERROR]["description"].lower())
        self.assertIn("expected and honest", by_cat[CATEGORY_AWAITING_DATA]["description"].lower())

    # -- AC7 --

    def test_ac7_since_resolved_blocked_cell_drops_out_on_next_request(self):
        row_id = self._insert(
            self.ORG_A, "infra_storage", self.P1, state="blocked",
            reason="monthly total not supplied for infra_storage / 2037-01",
        )
        html_before = self._client().get("/gaps", headers={"Accept": "text/html"}).text
        self.assertIn(f"org {self.ORG_A}", html_before)
        self.assertIn('id="gaps-blocked"', html_before)

        # Simulate the trailing-window sweep flip (C13, not yet built) --
        # directly mutate the SAME row Blocked -> Computed, as C13 will.
        with self.conn.cursor() as cur:
            cur.execute(
                "UPDATE cost_fact SET state='computed', amount_usd=%s, blocked_reason=NULL "
                "WHERE id=%s",
                (Decimal("77.00"), row_id),
            )
        self.conn.commit()

        html_after = self._client().get("/gaps", headers={"Accept": "text/html"}).text
        # AC7's actual claim: THIS since-resolved cell is gone on the very
        # next request -- not a claim that the GLOBAL page is now empty
        # (this is a shared standing DB (F8); another concurrent
        # session/fixture may legitimately have its own live Blocked/
        # degraded rows at the same moment -- see this module's docstring).
        self.assertNotIn(f"org {self.ORG_A}", html_after)

    def test_ac7_since_resolved_degraded_cell_drops_out_on_next_request(self):
        row_id = self._insert(
            self.ORG_A, "infra_storage", self.P1, state="computed",
            amount=Decimal("5.00"), pool_degraded=True,
        )
        html_before = self._client().get("/gaps", headers={"Accept": "text/html"}).text
        self.assertIn(f"org {self.ORG_A}", html_before)
        self.assertIn('id="gaps-degraded"', html_before)

        with self.conn.cursor() as cur:
            cur.execute("UPDATE cost_fact SET pool_degraded=false WHERE id=%s", (row_id,))
        self.conn.commit()

        html_after = self._client().get("/gaps", headers={"Accept": "text/html"}).text
        # Same rationale as the Blocked case above -- assert THIS entry is
        # gone, not that the shared page is globally empty.
        self.assertNotIn(f"org {self.ORG_A}", html_after)

    # -- AW1 (specs/002-azure-live-cost-source) AC1/AC2/AC3: end-to-end
    #    through the real `/gaps` (HTML) and `/api/gaps` (JSON) routes, real
    #    `azure_cost_line` rows, this ticket's real
    #    `costs_api._fetch_azure_detail_by_bucket`. --

    def test_aw1_azure_detail_named_resource_appears_in_json_and_html(self):
        self._insert(
            self.ORG_A, "data_pipeline", self.P1, state="computed",
            amount=Decimal("0.00"), pool_degraded=True,
        )
        self._insert_azure_line(
            bucket="data_pipeline",
            resource_name="(Databricks workspace) AW1-LIVE",
            resource_group="databricks",
            resource_type="Microsoft.Databricks/workspaces",
            category="Azure Databricks -- DBU consumption",
            method="unavailable",
            amount_usd=None,
            note="AW1-LIVE-SENTINEL: DATABRICKS_HOST/DATABRICKS_TOKEN not set.",
        )

        body = self._client().get("/gaps", headers={"Accept": "application/json"}).json()["data"]
        groups = [g for g in body["azure_detail_by_bucket"] if g["period"] == "2037-01"]
        self.assertEqual(len(groups), 1, groups)
        group = groups[0]
        self.assertEqual(group["cost_type"], "data_pipeline")
        self.assertEqual(group["excluded_line_count"], 1)
        self.assertIn("may UNDERSTATE", group["degraded_note"])
        line = group["lines"][0]
        self.assertEqual(line["resource_name"], "(Databricks workspace) AW1-LIVE")
        self.assertEqual(line["resource_group"], "databricks")
        self.assertIn("AW1-LIVE-SENTINEL", line["note"])

        # JSON parity (R18-style discipline): `/api/gaps` -- the plain JSON
        # API route, not the HTML page's own JSON echo -- carries the SAME
        # field, proving this is never markup-only. `/api/gaps` returns the
        # payload at the TOP level (unlike `/gaps`'s JSON, which nests it
        # under `data["data"]` alongside shell/nav metadata -- see
        # `app/web/main.py`'s two route handlers).
        api_body = self._client().get("/api/gaps", headers={"Accept": "application/json"}).json()
        api_groups = [g for g in api_body["azure_detail_by_bucket"] if g["period"] == "2037-01"]
        self.assertEqual(api_groups, groups)

        html = self._client().get("/gaps", headers={"Accept": "text/html"}).text
        self.assertIn('id="gaps-azure-detail"', html)
        self.assertIn("(Databricks workspace) AW1-LIVE", html)
        self.assertIn("databricks", html)
        self.assertIn("AW1-LIVE-SENTINEL", html)
        self.assertIn("1 line excluded", html)

    def test_aw1_r3_excluded_bucket_null_line_never_appears_in_azure_detail(self):
        # DG-AZ-R3: an R3-excluded (Azure OpenAI/Agents-API) line is
        # persisted with `bucket=NULL` for audit -- it is never summed into
        # any bucket's total, so it must never be the reason a bucket reads
        # "degraded" here (out of THIS ticket's scope, per costs_api.py's
        # `_fetch_azure_detail_by_bucket` docstring).
        self._insert_azure_line(
            bucket=None,
            resource_name="openai-account-AW1-LIVE",
            resource_group="rg-ai",
            resource_type="Microsoft.CognitiveServices/accounts",
            category="ai",
            method="unavailable",
            amount_usd=None,
            note="AW1-LIVE-SENTINEL-R3: should never surface in the gaps view",
        )
        body = self._client().get("/gaps", headers={"Accept": "application/json"}).json()["data"]
        all_names = {
            line["resource_name"]
            for group in body["azure_detail_by_bucket"]
            for line in group["lines"]
        }
        self.assertNotIn("openai-account-AW1-LIVE", all_names)
        html = self._client().get("/gaps", headers={"Accept": "text/html"}).text
        self.assertNotIn("openai-account-AW1-LIVE", html)

    def test_aw1_since_resolved_azure_line_drops_out_on_next_request(self):
        # Mirrors AC7's freshness contract, extended to Azure detail: a
        # re-run that no longer excludes a resource (replace_period_lines'
        # delete-then-insert, AC2) must not leave it visible here on the
        # next request.
        row_id = self._insert_azure_line(
            bucket="infra_shared",
            resource_name="redis-AW1-LIVE",
            resource_group="rg-infra",
            note="AW1-LIVE-SENTINEL: transient Monitor metric query failure.",
        )
        html_before = self._client().get("/gaps", headers={"Accept": "text/html"}).text
        self.assertIn("redis-AW1-LIVE", html_before)

        with self.conn.cursor() as cur:
            cur.execute("DELETE FROM azure_cost_line WHERE id = %s", (row_id,))
        self.conn.commit()

        html_after = self._client().get("/gaps", headers={"Accept": "text/html"}).text
        self.assertNotIn("redis-AW1-LIVE", html_after)


if __name__ == "__main__":
    unittest.main()
