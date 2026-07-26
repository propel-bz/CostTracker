"""tasks.md W8 -- Allocation-rules view UI (read-only).

Traces to: R10; RK4, `allocation_rule`, ADR-0015.

Covers W8's four acceptance criteria against the REAL `/allocation-rules`
route and the REAL `app.web.costs_api.render_allocation_rules_body_html`
helper it calls -- not a synthetic fixture -- reusing W2's already-QA-
verified `fetch_allocation_rules_response` (no re-derived SQL) and F6's
already-QA-verified seed content (migration `0010_seed_allocation_rule.sql`,
exactly 7 active rows: llm, infra_storage, infra_shared, data_pipeline,
vendor_saas/fathom, vendor_saas/notion, vendor_saas/hubspot).

  AC1 -- each of the five categories shows a stated method in plain
         language, distinguishing LLM (direct) from the four pooled/manual
         categories.
  AC2 -- Fathom/Notion method text explicitly states it is a provisional,
         unbenchmarked proxy (RK4).
  AC3 -- read-only: no control to edit a method.
  AC4 -- no bill-total/pool-total audit field is added (DG-ZEROBILL-AUDIT,
         resolved, ADR-0015).

Skipped (live-DB group) unless APP_DATABASE_URL is set/reachable, same
convention as tests/test_costs_api.py.
"""
from __future__ import annotations

import os
import re
import unittest

try:
    import psycopg2
except ImportError:  # pragma: no cover
    psycopg2 = None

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

EXPECTED_CATEGORIES = {
    "llm", "infra_storage", "infra_shared", "data_pipeline", "vendor_saas",
}
EXPECTED_VENDOR_SLICES = {"fathom", "notion", "hubspot"}

# A bill-total/pool-total AUDIT FIELD (the thing ADR-0015/DG-ZEROBILL-AUDIT
# forbids exposing) would read as a "bill total"/"pool total" PHRASE or a
# dollar figure -- deliberately space/hyphen-only (not `_`) so this does not
# false-positive on F6's already-QA-PASS `infra_storage` description, which
# legitimately names the `manual_bill_total` TABLE by identifier to explain
# the offline-entry mechanism (prose about how the method works, not a
# numeric audit value -- see AC4's structural key-set assertion below for
# the precise, exhaustive guarantee this regex is only defense-in-depth for).
BILL_TOTAL_TERMS = re.compile(r"bill[- ]total|pool[- ]total|measured[- ]pool", re.IGNORECASE)

WRITE_AFFORDANCE_TERMS = re.compile(r"<form\b|<button\b|<input\b|method=[\"']?post", re.IGNORECASE)


@unittest.skipUnless(DB_AVAILABLE, "APP_DATABASE_URL not set/reachable; skipping live-DB W8 tests")
class AllocationRulesViewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from app.db.migrate import run_migrations

        run_migrations(dsn=DSN)

    def setUp(self):
        self.conn = psycopg2.connect(DSN)

    def tearDown(self):
        self.conn.close()

    def _get(self, accept: str):
        from fastapi.testclient import TestClient

        from app.web.main import create_app

        client = TestClient(create_app())
        return client.get("/allocation-rules", headers={"Accept": accept})

    # -- R18 parity: this route's data is the SAME shape/content as the
    #    dedicated JSON endpoint, not a second independently-shaped result.

    def test_json_response_matches_the_dedicated_api_endpoint_exactly(self):
        from fastapi.testclient import TestClient

        from app.web.costs_api import fetch_allocation_rules_response
        from app.web.main import create_app

        client = TestClient(create_app())
        view_resp = client.get("/allocation-rules", headers={"Accept": "application/json"})
        api_resp = client.get("/api/allocation-rules", headers={"Accept": "application/json"})
        self.assertEqual(view_resp.status_code, 200)
        self.assertEqual(api_resp.status_code, 200)
        self.assertEqual(view_resp.json(), api_resp.json())

        direct = fetch_allocation_rules_response(self.conn)
        self.assertEqual(view_resp.json(), direct)

    def test_seed_data_has_exactly_seven_active_rows_across_five_categories(self):
        # Sanity precondition for the rest of this file's assertions -- F6's
        # own QA-PASS status, reconfirmed live rather than assumed.
        with self.conn.cursor() as cur:
            cur.execute("SELECT cost_type, vendor_slice FROM allocation_rule WHERE active")
            rows = cur.fetchall()
        self.assertEqual(len(rows), 7, rows)
        cost_types = {r[0] for r in rows}
        self.assertEqual(cost_types, EXPECTED_CATEGORIES)
        vendor_rows = {r[1] for r in rows if r[0] == "vendor_saas"}
        self.assertEqual(vendor_rows, EXPECTED_VENDOR_SLICES)

    # -- AC1: each of the five categories shows a stated method in plain
    #    language, distinguishing LLM (direct) from the four pooled/manual
    #    categories.

    def test_ac1_html_page_shows_all_seven_category_slice_rows(self):
        resp = self._get("text/html")
        self.assertEqual(resp.status_code, 200)
        text = resp.text
        for cost_type in EXPECTED_CATEGORIES:
            self.assertIn(f'data-cost-type="{cost_type}"', text, cost_type)
        for slice_name in EXPECTED_VENDOR_SLICES:
            self.assertIn(f'data-vendor-slice="{slice_name}"', text, slice_name)

    def test_ac1_llm_is_rendered_direct_the_four_others_pooled(self):
        resp = self._get("text/html")
        text = resp.text

        llm_section = re.search(
            r'<section class="allocation-rule-category" data-cost-type="llm">.*?</section>',
            text, re.DOTALL,
        )
        self.assertIsNotNone(llm_section, "llm category section not found")
        self.assertIn('data-kind="direct"', llm_section.group(0))
        self.assertIn(">Direct<", llm_section.group(0))
        self.assertNotIn('data-kind="pooled"', llm_section.group(0))

        for cost_type in ("infra_storage", "infra_shared", "data_pipeline", "vendor_saas"):
            section = re.search(
                rf'<section class="allocation-rule-category" data-cost-type="{cost_type}">.*?</section>',
                text, re.DOTALL,
            )
            self.assertIsNotNone(section, cost_type)
            self.assertIn('data-kind="pooled"', section.group(0), cost_type)
            self.assertNotIn('data-kind="direct"', section.group(0), cost_type)

    def test_ac1_json_method_names_distinguish_direct_from_pooled(self):
        resp = self._get("application/json")
        rules = resp.json()["rules"]
        by_type = {(r["cost_type"], r["vendor_slice"]): r["method_name"] for r in rules}
        self.assertTrue(by_type[("llm", None)].lower().startswith("direct"))
        for key, method_name in by_type.items():
            if key == ("llm", None):
                continue
            self.assertIn("pooled", method_name.lower(), key)

    # -- AC2: Fathom/Notion method text explicitly states it is a
    #    provisional, unbenchmarked proxy (RK4).

    def test_ac2_fathom_and_notion_explicitly_flagged_provisional_unbenchmarked(self):
        resp = self._get("application/json")
        rules = resp.json()["rules"]
        by_slice = {r["vendor_slice"]: r for r in rules if r["cost_type"] == "vendor_saas"}
        for slice_name in ("fathom", "notion"):
            rule = by_slice[slice_name]
            combined = f"{rule['method_name']} {rule['description']}".upper()
            self.assertIn("PROVISIONAL", combined, slice_name)
            self.assertIn("UNBENCHMARKED", combined, slice_name)

    def test_ac2_hubspot_not_conflated_with_the_word_count_proxy_disclosure(self):
        # design.md R10 edge case: HubSpot is a spend-share method, not a
        # content-usage proxy -- must read distinctly from Fathom/Notion.
        resp = self._get("application/json")
        rules = resp.json()["rules"]
        hubspot = next(r for r in rules if r["vendor_slice"] == "hubspot")
        combined = f"{hubspot['method_name']} {hubspot['description']}".upper()
        self.assertNotIn("PROVISIONAL", combined)
        self.assertNotIn("WORD-COUNT", combined)
        self.assertNotIn("WORD COUNT", combined)

    def test_ac2_provisional_disclosure_visibly_rendered_in_html(self):
        resp = self._get("text/html")
        text = resp.text
        fathom_section = re.search(
            r'<li class="allocation-rule-row"[^>]*data-vendor-slice="fathom"[^>]*>.*?</li>',
            text, re.DOTALL,
        )
        self.assertIsNotNone(fathom_section, "fathom row not found")
        self.assertIn('data-provisional="true"', fathom_section.group(0))
        self.assertIn("Provisional", fathom_section.group(0))

        notion_section = re.search(
            r'<li class="allocation-rule-row"[^>]*data-vendor-slice="notion"[^>]*>.*?</li>',
            text, re.DOTALL,
        )
        self.assertIsNotNone(notion_section, "notion row not found")
        self.assertIn('data-provisional="true"', notion_section.group(0))

        llm_section = re.search(
            r'<li class="allocation-rule-row" data-cost-type="llm"[^>]*>.*?</li>',
            text, re.DOTALL,
        )
        self.assertIsNotNone(llm_section, "llm row not found")
        self.assertIn('data-provisional="false"', llm_section.group(0))

    # -- AC3: read-only -- no control to edit a method.

    def test_ac3_no_write_route_exists_for_allocation_rules(self):
        from app.web.main import create_app
        from app.web.routes import route_table

        table = route_table(create_app())
        allocation_routes = [r for r in table if r.path == "/allocation-rules"]
        self.assertEqual(len(allocation_routes), 1, allocation_routes)
        self.assertEqual(
            set(allocation_routes[0].methods) & {"POST", "PUT", "PATCH", "DELETE"}, set(),
        )

    def test_ac3_html_has_no_form_button_input_or_post_affordance(self):
        """Update (tasks.md W3): the persistent shell HEADER every view
        shares (app.web.main._shell_html) now legitimately carries a
        cross-view "Run now" `<button>` (on-demand refresh, ADR-0017/0018)
        -- that button is not specific to allocation-rules and is not an
        "edit a method" affordance (AC3's actual concern), so it must not
        make this check fail. Scoped to the `<main>...</main>` region (the
        view's own body, built by
        `costs_api.render_allocation_rules_body_html`) rather than the whole
        page -- the header/nav chrome around it is out of this AC's scope by
        construction, not something this ticket special-cased away."""
        resp = self._get("text/html")
        main_match = re.search(r"<main>.*</main>", resp.text, re.DOTALL)
        self.assertIsNotNone(main_match, "expected a <main>...</main> region in the rendered page")
        self.assertIsNone(
            WRITE_AFFORDANCE_TERMS.search(main_match.group(0)),
            "an edit/submit affordance was found in the read-only allocation-rules view body",
        )

    # -- AC4: no bill-total/pool-total audit field is added (DG-ZEROBILL-
    #    AUDIT, resolved against exposure, ADR-0015).

    def test_ac4_json_response_has_no_bill_or_pool_total_field(self):
        resp = self._get("application/json")
        body = resp.json()
        self.assertEqual(set(body.keys()), {"rules"})
        for rule in body["rules"]:
            self.assertEqual(
                set(rule.keys()), {"cost_type", "vendor_slice", "method_name", "description"},
            )

    def test_ac4_no_bill_or_pool_total_term_anywhere_in_the_rendered_html(self):
        resp = self._get("text/html")
        self.assertIsNone(
            BILL_TOTAL_TERMS.search(resp.text),
            "a bill-total/pool-total term was found on the allocation-rules page "
            "(DG-ZEROBILL-AUDIT / ADR-0015 must stay unexposed)",
        )

    def test_ac4_no_dollar_figure_anywhere_on_the_page(self):
        # This view states METHODS only -- it never shows a dollar amount of
        # any kind (not a per-org figure, not a bill total, not a pool
        # total). A stronger, structurally-obvious corroboration of AC4.
        resp = self._get("text/html")
        self.assertNotIn("$", resp.text)
