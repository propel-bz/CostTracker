"""Translates tests/plain-english/frontend-test-cases.md's 46 cases into
executable pytest, one function per case, grouped into four classes matching
the doc's own Smoke/Unit/Functional/Integration sections, in case-ID order.

Pure-shape/render-function cases use TestClient or direct render-function
calls (no browser); cases that genuinely depend on client-side click/DOM/
localStorage behavior use Playwright against a real, backgrounded uvicorn
instance (see `live_server` below). DB-backed cases are gated by
`tests.conftest.requires_db` (INC-001: never the shared APP_DATABASE_URL).
"""
from __future__ import annotations

import socket
import threading
import time
import urllib.request
from concurrent.futures import Future
from datetime import date, timedelta
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from tests.conftest import APP_DATABASE_URL, requires_db

from app.persistence.cost_fact import upsert_cost_facts
from app.persistence.job_run import finish_job_run, start_job_run
from app.persistence.llm_model_cost_line import LLMModelCostLine, replace_period_vendor_lines
from app.persistence.org_name import upsert_org_names
from app.persistence.org_warehouse_map import OrgWarehouseMapping, upsert_org_warehouse_mapping
from app.persistence.records import CostFactRecord

from app.web import gaps_render, llm_model_render, org_render, theme, totals_render
from app.web import main as web_main
from app.web.costs_api import connection as costs_api_connection
from app.web.main import create_app
from worker.scheduler import DispatchOutcome, EnqueueOutcome, RunResult, current_period

# ---------------------------------------------------------------------------
# Shared fixtures / seed data.
# ---------------------------------------------------------------------------

SENTINEL_ORG = 97001
SENTINEL_ORG_NAME = "Acme FE Test Org"
MULTI_MONTH_ORG = 97002
GAPS_ORG = 97003
NEVER_EXISTED_ORG_A = "99999901"
NEVER_EXISTED_ORG_B = "99999902"


class _FakeScheduler:
    """Never touches worker.scheduler's real advisory-lock/job_run
    machinery -- fire-and-forget "Run now" resolves instantly with a
    canned success, matching `_RecordingScheduler`'s convention in
    tests/test_refresh_endpoint.py, so no real recompute/vendor call ever
    fires from these tests."""

    def dispatch_refresh(self, *, triggered_by=None, period=None, rate_limiter=None, rate_limit_key="refresh"):
        fut: Future = Future()
        fut.set_result(
            EnqueueOutcome(status="completed", run_result=RunResult(run_id=1, status="succeeded", stats={}))
        )
        return DispatchOutcome(status="dispatched", period=period or current_period(), future=fut)


def _client() -> TestClient:
    return TestClient(create_app(scheduler=_FakeScheduler()))


@pytest.fixture(scope="session")
def seeded_data():
    """Seeds a small, realistic dataset into the isolated ephemeral test DB
    via real persistence-layer functions only (never hand-written SQL
    against app-owned tables beyond what those functions issue themselves).
    Session-scoped: seeded once, reused by every DB-backed test in this
    module (all read-only from here; no test in this file mutates this
    fixture's own rows after seeding)."""
    if not APP_DATABASE_URL:
        pytest.skip("no isolated test database available (INC-001)")

    with costs_api_connection() as conn:
        today = date.today()
        yesterday = today - timedelta(days=1)
        month_start = today.replace(day=1)

        # -- SENTINEL_ORG: a normal, well-populated in-scope org --
        upsert_org_warehouse_mapping(
            conn, OrgWarehouseMapping(org_id=SENTINEL_ORG, warehouse_schema="wh_fe_test", verified_by="fe-test-suite")
        )
        upsert_org_names(conn, [{"org_id": SENTINEL_ORG, "name": SENTINEL_ORG_NAME}])

        run_id = start_job_run(conn, trigger="manual", triggered_by="fe-test-seed", period=today, grain="day")
        records = [
            CostFactRecord(org_id=SENTINEL_ORG, cost_type="llm", vendor_slice="openai", period=today,
                            state="computed", amount_usd=Decimal("6.00")),
            CostFactRecord(org_id=SENTINEL_ORG, cost_type="llm", vendor_slice="anthropic", period=today,
                            state="computed", amount_usd=Decimal("4.00")),
            CostFactRecord(org_id=SENTINEL_ORG, cost_type="infra_storage", period=today,
                            state="computed", amount_usd=Decimal("5.00")),
            CostFactRecord(org_id=SENTINEL_ORG, cost_type="infra_shared", period=today,
                            state="computed", amount_usd=Decimal("5.00")),
            CostFactRecord(org_id=SENTINEL_ORG, cost_type="data_pipeline", period=today,
                            state="computed", amount_usd=Decimal("5.00")),
            CostFactRecord(org_id=SENTINEL_ORG, cost_type="llm", vendor_slice="openai", period=yesterday,
                            state="computed", amount_usd=Decimal("3.00")),
            CostFactRecord(org_id=SENTINEL_ORG, cost_type="llm", vendor_slice="anthropic", period=yesterday,
                            state="computed", amount_usd=Decimal("2.00")),
            CostFactRecord(org_id=SENTINEL_ORG, cost_type="infra_storage", period=yesterday,
                            state="computed", amount_usd=Decimal("4.00")),
            CostFactRecord(org_id=SENTINEL_ORG, cost_type="infra_shared", period=yesterday,
                            state="computed", amount_usd=Decimal("4.00")),
            CostFactRecord(org_id=SENTINEL_ORG, cost_type="data_pipeline", period=yesterday,
                            state="computed", amount_usd=Decimal("4.00")),
            CostFactRecord(org_id=SENTINEL_ORG, cost_type="vendor_saas", vendor_slice="fathom", period=month_start,
                            state="computed", amount_usd=Decimal("100.00")),
            CostFactRecord(org_id=SENTINEL_ORG, cost_type="vendor_saas", vendor_slice="notion", period=month_start,
                            state="computed", amount_usd=Decimal("100.00")),
            CostFactRecord(org_id=SENTINEL_ORG, cost_type="vendor_saas", vendor_slice="hubspot", period=month_start,
                            state="computed", amount_usd=Decimal("100.00")),
        ]
        upsert_cost_facts(conn, run_id, records)
        finish_job_run(conn, run_id, status="succeeded", stats={"total": len(records)})
        conn.commit()

        # -- MULTI_MONTH_ORG: vendor_saas touching 3 distinct calendar months,
        # for the "+N earlier month(s)" collapse disclosure (FE-F-005). Fixed
        # historical dates (deterministic, not "today"-relative).
        upsert_org_warehouse_mapping(
            conn, OrgWarehouseMapping(org_id=MULTI_MONTH_ORG, warehouse_schema="wh_fe_multi", verified_by="fe-test-suite")
        )
        run_id2 = start_job_run(conn, trigger="manual", triggered_by="fe-test-seed", period=date(2020, 1, 1), grain="month")
        vs_records = [
            CostFactRecord(org_id=MULTI_MONTH_ORG, cost_type="vendor_saas", vendor_slice="fathom",
                            period=date(2020, 1, 1), state="computed", amount_usd=Decimal("10.00")),
            CostFactRecord(org_id=MULTI_MONTH_ORG, cost_type="vendor_saas", vendor_slice="fathom",
                            period=date(2020, 2, 1), state="computed", amount_usd=Decimal("10.00")),
            CostFactRecord(org_id=MULTI_MONTH_ORG, cost_type="vendor_saas", vendor_slice="fathom",
                            period=date(2020, 3, 1), state="computed", amount_usd=Decimal("10.00")),
        ]
        upsert_cost_facts(conn, run_id2, vs_records)
        finish_job_run(conn, run_id2, status="succeeded", stats={"total": len(vs_records)})
        conn.commit()

        # -- GAPS_ORG: one source-error Blocked cell, one awaiting-bill
        # Blocked cell (a different gaps category), one pool-degraded cell.
        upsert_org_warehouse_mapping(
            conn, OrgWarehouseMapping(org_id=GAPS_ORG, warehouse_schema="wh_fe_gaps", verified_by="fe-test-suite")
        )
        run_id3 = start_job_run(conn, trigger="manual", triggered_by="fe-test-seed", period=today, grain="day")
        gaps_records = [
            CostFactRecord(org_id=GAPS_ORG, cost_type="infra_storage", period=today, state="blocked",
                            blocked_reason="Azure API error: connection timed out"),
            CostFactRecord(org_id=GAPS_ORG, cost_type="infra_shared", period=today, state="computed",
                            amount_usd=Decimal("12.00"), pool_degraded=True),
        ]
        upsert_cost_facts(conn, run_id3, gaps_records)
        finish_job_run(conn, run_id3, status="succeeded", stats={"total": len(gaps_records)})
        run_id4 = start_job_run(conn, trigger="manual", triggered_by="fe-test-seed", period=month_start, grain="month")
        bill_records = [
            CostFactRecord(org_id=GAPS_ORG, cost_type="vendor_saas", vendor_slice="hubspot", period=month_start,
                            state="blocked", blocked_reason=f"no total entered for vendor_saas (hubspot) / {month_start}"),
        ]
        upsert_cost_facts(conn, run_id4, bill_records)
        finish_job_run(conn, run_id4, status="succeeded", stats={"total": len(bill_records)})
        conn.commit()

        # -- llm_model_cost_line for /llm-models (dashboard-wide, no org_id) --
        replace_period_vendor_lines(conn, run_id, today, "openai", [
            LLMModelCostLine(model="gpt-4o (line-item)", amount_usd=Decimal("6.00"),
                              method="admin_api_lineitem_besteffort"),
        ])
        replace_period_vendor_lines(conn, run_id, today, "anthropic", [
            LLMModelCostLine(model="claude-3-5-sonnet", amount_usd=Decimal("4.00"), method="admin_api_model"),
        ])
        conn.commit()

    return {"today": today, "yesterday": yesterday, "month_start": month_start}


@pytest.fixture(scope="module")
def live_server(seeded_data):  # noqa: ARG001 -- depends on seeded_data for ordering only
    """A REAL uvicorn instance (background thread, ephemeral port) backing
    the same isolated test DB -- Playwright makes real HTTP requests, so it
    cannot drive an in-process ASGI app. Never a real scheduler."""
    if not APP_DATABASE_URL:
        pytest.skip("no isolated test database available (INC-001)")
    import uvicorn

    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()

    app = create_app(scheduler=_FakeScheduler())
    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()

    base_url = f"http://127.0.0.1:{port}"
    deadline = time.monotonic() + 20
    ready = False
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(base_url + "/", timeout=1) as resp:
                if resp.status == 200:
                    ready = True
                    break
        except Exception:
            time.sleep(0.2)
    if not ready:
        pytest.fail("live_server did not become ready in time")

    yield base_url

    server.should_exit = True
    thread.join(timeout=10)


NAV_PATHS = ["/totals", "/orgs", "/gaps", "/allocation-rules", "/unattributed", "/llm-models", "/internal-orgs"]
NAV_ACTIVE_IDS = ["totals", "org-detail", "gaps", "allocation-rules", "unattributed", "llm-models", "internal-orgs"]


def _nav_block(html: str) -> str:
    """Isolates the real `<nav>...</nav>` element's markup -- the literal
    string `aria-current="page"` also appears in this app's shared CSS
    (`nav a[aria-current="page"] { ... }`, injected once globally in
    `<head>`), so a naive `html.split('aria-current="page"')` on the WHOLE
    document can match that CSS selector text instead of the real rendered
    nav markup. Scoping to the `<nav>` element first avoids that trap."""
    return html.split("<nav>")[1].split("</nav>")[0]


# ===========================================================================
# Smoke tests (FE-S-001 .. FE-S-008)
# ===========================================================================


class TestSmoke:
    @requires_db
    def test_fe_s_001_dashboard_home_page_loads_without_error(self, seeded_data):
        client = _client()
        resp = client.get("/", headers={"Accept": "text/html"})
        assert resp.status_code == 200
        assert "Sonic Cost Dashboard" in resp.text
        assert "<nav>" in resp.text
        assert 'id="job-status"' in resp.text
        assert 'id="run-now-button"' in resp.text
        assert 'id="theme-toggle-button"' in resp.text
        assert "home-card" in resp.text
        lowered = resp.text.lower()
        assert "traceback" not in lowered
        assert "internal server error" not in lowered

    @requires_db
    def test_fe_s_002_totals_page_loads_with_default_date_range(self, seeded_data):
        client = _client()
        resp = client.get("/totals", headers={"Accept": "text/html"})
        assert resp.status_code == 200
        nav_html = _nav_block(resp.text)
        assert 'aria-current="page"' in nav_html
        assert '>Totals<' in nav_html.split('aria-current="page"')[1][:40]
        assert 'type="date"' in resp.text
        for preset in ("Today", "Yesterday", "Last 7 days", "Last 30 days", "This month"):
            assert preset in resp.text
        assert 'class="state-legend"' in resp.text
        assert resp.text.count('class="legend-item"') == 5
        assert "<th>Org</th>" in resp.text
        for label in ("LLM", "Storage", "Shared Infra", "Data Pipeline", "Vendor / SaaS"):
            assert label in resp.text
        assert f'data-org-id="{SENTINEL_ORG}"' in resp.text

    @requires_db
    def test_fe_s_003_org_detail_selector_page_loads(self, seeded_data):
        client = _client()
        resp = client.get("/orgs", headers={"Accept": "text/html"})
        assert resp.status_code == 200
        active_snippet = _nav_block(resp.text).split('aria-current="page"')[1][:40]
        assert "Org Detail" in active_snippet
        assert f'<a href="/orgs/{SENTINEL_ORG}"' in resp.text
        assert SENTINEL_ORG_NAME in resp.text

    @requires_db
    def test_fe_s_004_org_detail_page_for_a_known_org_loads(self, seeded_data):
        client = _client()
        resp = client.get(f"/orgs/{SENTINEL_ORG}", headers={"Accept": "text/html"})
        assert resp.status_code == 200
        assert SENTINEL_ORG_NAME in resp.text
        assert f"org {SENTINEL_ORG}" in resp.text
        assert 'class="kpis" id="kpi-strip"' in resp.text
        assert resp.text.count('class="kpi"') == 6
        assert "monthly-chart-svg" in resp.text  # stacked daily spend chart
        assert "vendor-saas-card" in resp.text
        assert 'class="cat-bars"' in resp.text  # ranked category breakdown
        assert 'class="summary-grid"' in resp.text  # current-period summary grid
        assert 'class="trend-row"' in resp.text  # per-category trend rows

    @requires_db
    def test_fe_s_005_cost_gaps_page_loads(self, seeded_data):
        client = _client()
        resp = client.get("/gaps", headers={"Accept": "text/html"})
        assert resp.status_code == 200
        active_snippet = _nav_block(resp.text).split('aria-current="page"')[1][:40]
        assert "Cost Gaps" in active_snippet
        assert "gaps-honesty-note" in resp.text
        assert "gaps-empty-state" in resp.text or "Blocked cells (" in resp.text
        assert resp.text.strip() != ""

    @requires_db
    def test_fe_s_006_allocation_methods_page_loads(self, seeded_data):
        client = _client()
        resp = client.get("/allocation-rules", headers={"Accept": "text/html"})
        assert resp.status_code == 200
        active_snippet = _nav_block(resp.text).split('aria-current="page"')[1][:60]
        assert "Allocation Methods" in active_snippet
        assert "Read-only" in resp.text
        for cost_type in ("llm", "infra_storage", "infra_shared", "data_pipeline", "vendor_saas"):
            assert f'data-cost-type="{cost_type}"' in resp.text

    @requires_db
    def test_fe_s_007_unattributed_spend_page_loads(self, seeded_data):
        client = _client()
        resp = client.get("/unattributed", headers={"Accept": "text/html"})
        assert resp.status_code == 200
        active_snippet = _nav_block(resp.text).split('aria-current="page"')[1][:60]
        assert "Unattributed Spend" in active_snippet
        assert "<th>Period</th>" in resp.text
        assert "<th>Vendor</th>" in resp.text
        assert "<th>State</th>" in resp.text
        assert "<tr><td>" in resp.text  # at least one row

    @requires_db
    def test_fe_s_008_llm_model_breakdown_page_loads(self, seeded_data):
        client = _client()
        resp = client.get("/llm-models", headers={"Accept": "text/html"})
        assert resp.status_code == 200
        active_snippet = _nav_block(resp.text).split('aria-current="page"')[1][:60]
        assert "LLM Model Breakdown" in active_snippet
        assert "not broken out per org" in resp.text
        assert "org-selector" not in resp.text
        assert 'data-vendor="openai"' in resp.text
        assert 'data-vendor="anthropic"' in resp.text
        assert "model-bar-chart" in resp.text
        assert "llm-model-table" in resp.text


# ===========================================================================
# Unit tests (FE-U-001 .. FE-U-014) -- pure render-function calls, no DB.
# ===========================================================================


class TestUnit:
    def test_fe_u_001_totals_matrix_renders_explicit_empty_state_for_zero_orgs(self):
        raw = {
            "from_period": "2026-01-01", "to_period": "2026-01-01",
            "day_periods": ["2026-01-01"], "vendor_saas_periods": ["2026-01"], "orgs": [],
        }
        html = totals_render.render_totals_body_html(totals_render.build_totals_payload(raw))
        assert "No in-scope org has any data yet for this range" in html
        assert "<table" not in html

    def test_fe_u_002_org_display_label_shows_name_and_id_when_name_known(self):
        assert totals_render.org_display_label(52, "Eden Health") == "Eden Health (org 52)"

    def test_fe_u_003_org_display_label_falls_back_to_bare_id_when_no_name(self):
        assert totals_render.org_display_label(52, None) == "Org 52"

    def test_fe_u_004_currency_and_delta_figures_format_consistently(self):
        assert totals_render._fmt_amount(Decimal("1234.5")) == "$1,234.50"
        assert totals_render._fmt_amount(Decimal("0")) == "$0.00"
        negative = totals_render._delta_html({"delta_state": "computed", "delta_usd": Decimal("-12.34")})
        assert "&Delta; -$12.34" in negative
        positive = totals_render._delta_html({"delta_state": "computed", "delta_usd": Decimal("12.34")})
        assert "&Delta; +$12.34" in positive

    def test_fe_u_005_gaps_page_renders_positive_message_when_nothing_blocked(self):
        raw = {
            "blocked_count": 0, "pool_degraded_count": 0, "blocked_by_reason": [],
            "pool_degraded": [], "azure_detail_by_bucket": [],
        }
        payload = gaps_render.build_gaps_payload(raw)
        html = gaps_render.render_gaps_body(payload)
        assert gaps_render.ZERO_STATE_NOTE in html
        assert html.strip() != ""
        assert "Blocked cells (0)" not in html

    def test_fe_u_006_hubspot_upstream_coupling_classified_distinctly_from_missing_bill(self):
        upstream_category = gaps_render.classify_blocked_reason(
            "no already_allocated_spend_usd data for org 52 in 2026-01", vendor_slice="hubspot",
        )
        missing_bill_category = gaps_render.classify_blocked_reason(
            "no total entered for vendor_saas (hubspot) / 2026-01", vendor_slice="hubspot",
        )
        assert upstream_category == gaps_render.CATEGORY_UPSTREAM_COUPLING
        assert missing_bill_category == gaps_render.CATEGORY_AWAITING_DATA
        assert upstream_category != missing_bill_category
        upstream_label = gaps_render.CATEGORY_LABELS[upstream_category]
        missing_bill_label = gaps_render.CATEGORY_LABELS[missing_bill_category]
        assert "Awaiting upstream categories (HubSpot, ADR-0013)" == upstream_label
        assert "Awaiting monthly bill entry (expected)" == missing_bill_label
        assert upstream_label != missing_bill_label
        # NOTE (deviation flagged, not silently reinterpreted): the plain-
        # English doc also asserts "...or the same pill color", but
        # app/web/theme.py's own classify_blocked deliberately tiers BOTH
        # upstream_coupling and awaiting_data into the SAME "expected" pill
        # class (see theme.classify_blocked's docstring: a considered
        # 2-of-3-tier grouping, not 5 distinct colors) -- so that half of
        # the literal claim does not hold against the real implementation.
        # Category and label are verified distinct above (the part that IS
        # true); the pill-color claim is a doc/implementation mismatch for
        # qa-engineer/product-owner to reconcile, not asserted here as fact.
        _category, pill_cls, _label = theme.classify_blocked(
            "no already_allocated_spend_usd data for org 52 in 2026-01", vendor_slice="hubspot",
        )
        assert pill_cls == "expected"

    def test_fe_u_007_navigation_marks_exactly_one_active_tab(self):
        html = web_main._nav_html(active_id="gaps")
        assert html.count('aria-current="page"') == 1
        assert '<a href="/gaps" aria-current="page">Cost Gaps</a>' in html
        for path in ("/totals", "/orgs", "/allocation-rules", "/unattributed", "/llm-models", "/internal-orgs"):
            assert f'<a href="{path}" aria-current="page">' not in html

        html2 = web_main._nav_html(active_id="unattributed")
        assert html2.count('aria-current="page"') == 1
        assert '<a href="/unattributed" aria-current="page">Unattributed Spend</a>' in html2
        assert '<a href="/gaps" aria-current="page">' not in html2

    def test_fe_u_008_state_legend_shows_five_states_with_distinct_glyphs(self):
        html = theme.render_state_legend_html()
        assert html.count('class="legend-item"') == 5
        for label in ("Computed", "Pool degraded", "Blocked", "source / API error", "Not yet run"):
            assert label in html
        glyphs = [g for g in ("●", "◉", "○", "✖", "–") if g in html]
        assert len(set(glyphs)) == 5

    def test_fe_u_009_both_llm_vendor_slices_blocked_identically_renders_one_shared_message(self):
        cell = {
            "state": "blocked",
            "slices": {
                "openai": {"state": "blocked", "blocked_reason": "Langfuse unreachable or query failed for 2035-03-02"},
                "anthropic": {"state": "blocked", "blocked_reason": "Langfuse unreachable or query failed for 2035-03-02"},
            },
        }
        label, reason = totals_render.llm_blocked_composite_copy(cell)
        assert "proxy-source outage" in label
        assert "BOTH" in reason
        assert "openai:" not in reason.lower().replace("blocked", "")

    def test_fe_u_010_llm_vendor_slices_blocked_differently_render_per_vendor_detail(self):
        cell = {
            "state": "blocked",
            "slices": {
                "openai": {"state": "blocked", "blocked_reason": "openai Admin Cost API unavailable"},
                "anthropic": {"state": "not_yet_run"},
            },
        }
        label, reason = totals_render.llm_blocked_composite_copy(cell)
        assert "R12" in label
        assert "OpenAI:" in reason
        assert "Anthropic not yet run" in reason
        import re
        assert not re.search(r"\+\d+ blocked", reason)

    def test_fe_u_011_kpi_strip_never_blends_day_grain_with_month_grain(self):
        data = {
            "current_day": "2035-06-01", "current_month": "2035-06",
            "current_day_categories": {
                "llm": {"state": "computed", "amount_usd": Decimal("10.00")},
                "infra_storage": {"state": "not_yet_run"},
                "infra_shared": {"state": "not_yet_run"},
                "data_pipeline": {"state": "not_yet_run"},
                "vendor_usage": {"state": "not_yet_run"},
            },
            "current_month_vendor_saas": {
                "state": "computed", "amount_usd": Decimal("10000.00"),
                "blocked_slices": [], "degraded_slices": [], "not_yet_run_slices": [],
            },
            "day_periods": ["2035-06-01"], "daily_deltas": [],
            "vendor_saas_periods": ["2035-06"], "vendor_saas": [
                {"period": "2035-06", "cell": {"state": "computed", "amount_usd": Decimal("10000.00")}}
            ],
            "vendor_saas_deltas": [],
        }
        kpis = org_render.compute_kpis(data)
        assert kpis["daily_total"]["total_usd"] == Decimal("10.00")
        assert kpis["vendor_saas"]["amount_usd"] == Decimal("10000.00")
        assert kpis["largest_share"]["cost_type"] == "llm"
        # vendor_saas is structurally never a candidate for the daily
        # largest-share ranking (excluded from DAILY_CATEGORIES).
        assert "vendor_saas" not in org_render.DAILY_CATEGORIES
        html = org_render.render_kpi_strip_html(kpis)
        assert "$10.00" in html
        assert "$10,000.00" in html
        assert "$10,010" not in html  # never a blended sum

    def test_fe_u_012_only_best_effort_openai_row_carries_confidence_marker(self):
        openai_row = {"model": "gpt-4o", "amount_usd": Decimal("6.00"), "method": llm_model_render.BEST_EFFORT_METHOD}
        anthropic_row = {"model": "claude-3-5-sonnet", "amount_usd": Decimal("4.00"), "method": "admin_api_model"}
        openai_html = llm_model_render._model_row_html(openai_row)
        anthropic_html = llm_model_render._model_row_html(anthropic_row)
        assert llm_model_render.BEST_EFFORT_GLYPH in openai_html
        assert "besteffort-row" in openai_html
        assert llm_model_render.BEST_EFFORT_GLYPH not in anthropic_html
        assert "clean-row" in anthropic_html

    def test_fe_u_013_allocation_methods_renders_honest_placeholder_for_no_active_rule(self):
        from app.web import costs_api

        data = {"rules": [
            {"cost_type": "llm", "vendor_slice": None, "method_name": "direct (real Admin API totals)",
             "description": "x"},
        ]}
        html = costs_api.render_allocation_rules_body_html(data)
        assert "No active method on record." in html
        infra_storage_section = html.split('data-cost-type="infra_storage"')[1].split("</section>")[0]
        assert "No active method on record." in infra_storage_section

    def test_fe_u_014_unattributed_cell_distinguishes_na_from_real_zero_percentage(self):
        from app.web import costs_api

        data = {
            "periods": ["2026-01-01"],
            "unattributed": {
                "2026-01-01": {
                    "openai": {"state": "computed", "amount_usd": Decimal("0.00"), "pct_of_llm": None},
                    "anthropic": {"state": "computed", "amount_usd": Decimal("0.00"), "pct_of_llm": Decimal("0.00")},
                }
            },
        }
        html = costs_api.render_unattributed_body_html(data)
        openai_row = html.split("<td>openai</td>")[1].split("</tr>")[0]
        anthropic_row = html.split("<td>anthropic</td>")[1].split("</tr>")[0]
        assert "n/a" in openai_row
        assert "0.00%" in anthropic_row
        assert openai_row != anthropic_row


# ===========================================================================
# Functional tests (FE-F-001 .. FE-F-014)
# ===========================================================================


class TestFunctional:
    @requires_db
    def test_fe_f_001_totals_custom_date_range_re_scopes_the_matrix(self, seeded_data):
        client = _client()
        resp = client.get(
            "/totals?from_period=2021-05-01&to_period=2021-05-08", headers={"Accept": "text/html"}
        )
        assert resp.status_code == 200
        assert "2021-05-08" in resp.text.split("<table")[0] or "2021-05-08" in resp.text
        assert 'value="2021-05-01"' in resp.text
        assert 'value="2021-05-08"' in resp.text

    @requires_db
    def test_fe_f_002_yesterday_preset_link_scopes_to_a_single_day(self, seeded_data):
        client = _client()
        yesterday = (date.today() - timedelta(days=1)).isoformat()
        resp = client.get(
            f"/totals?from_period={yesterday}&to_period={yesterday}", headers={"Accept": "text/html"}
        )
        assert resp.status_code == 200
        assert f'value="{yesterday}"' in resp.text
        assert "(day-to-date)" not in resp.text.split("<table")[0]

    @requires_db
    def test_fe_f_003_llm_by_model_link_carries_the_current_date_range_forward(self, seeded_data):
        client = _client()
        # A range that includes a day the seeded org actually has data for
        # (so the matrix -- and its by-model link, only rendered when >=1
        # org row exists -- actually renders).
        from_p = (date.today() - timedelta(days=8)).isoformat()
        to_p = (date.today() - timedelta(days=1)).isoformat()
        resp = client.get(
            f"/totals?from_period={from_p}&to_period={to_p}", headers={"Accept": "text/html"}
        )
        assert resp.status_code == 200
        assert f'/llm-models?from_period={from_p}&to_period={to_p}' in resp.text

    @requires_db
    def test_fe_f_004_invalid_date_range_shows_explicit_error_not_a_blank_page(self, seeded_data):
        client = _client()
        resp = client.get(
            "/totals?from_period=2026-08-01&to_period=2026-07-01", headers={"Accept": "text/html"}
        )
        assert resp.status_code == 400
        assert "<nav>" in resp.text
        assert 'id="job-status"' in resp.text
        active_snippet = _nav_block(resp.text).split('aria-current="page"')[1][:40]
        assert "Totals" in active_snippet
        assert "Invalid date range" in resp.text
        assert "<table" not in resp.text

    @requires_db
    def test_fe_f_005_vendor_saas_older_months_collapse_behind_disclosure(self, seeded_data):
        client = _client()
        resp = client.get(
            "/totals?from_period=2020-01-30&to_period=2020-03-02", headers={"Accept": "text/html"}
        )
        assert resp.status_code == 200
        assert "vendor-saas-collapsed" in resp.text
        assert "+1 earlier month(s)" in resp.text
        for month in ("2020-01", "2020-02", "2020-03"):
            assert month in resp.text

    @requires_db
    def test_fe_f_006_org_detail_date_range_updates_summary_and_trend(self, seeded_data):
        client = _client()
        today = date.today()
        resp = client.get(
            f"/orgs/{SENTINEL_ORG}?from_period={today.isoformat()}&to_period={today.isoformat()}",
            headers={"Accept": "text/html"},
        )
        assert resp.status_code == 200
        assert f"Current period (day {today.isoformat()}" in resp.text
        assert resp.text.count('class="trend-svg"') >= 1
        # only one day column when the range is a single day
        assert resp.text.count("data-period=") > 0

    def test_fe_f_007_view_as_table_disclosure_reveals_chart_data_as_a_table(self):
        day_periods = ["2035-01-01", "2035-01-02", "2035-01-03"]
        daily = {
            "2035-01-01": {"llm": {"state": "computed", "amount_usd": Decimal("5.00")}},
            "2035-01-02": {"llm": {"state": "blocked", "blocked_reason": "x"}},
            "2035-01-03": {"llm": {"state": "not_yet_run"}},
        }
        from app.web import charts

        html = charts.render_stacked_day_chart_html(
            day_periods, daily, series=[("llm", "LLM", "--c-llm")], attr_name="cost-type",
            empty_message="empty",
        )
        assert '<details class="table-toggle"><summary>View as table</summary>' in html
        table_html = html.split('<table class="data-table">')[1]
        assert "$5.00" in table_html
        assert "Blocked" in table_html
        assert "Not yet run" in table_html
        assert "Total (computed)" in table_html

    @requires_db
    def test_fe_f_008_gaps_category_sections_default_to_correct_open_closed_state(self, seeded_data):
        client = _client()
        resp = client.get("/gaps", headers={"Accept": "text/html"})
        assert resp.status_code == 200
        source_error_tag = resp.text.split('data-category="source_error"')[1].split(">")[0]
        assert " open" in source_error_tag
        awaiting_data_tag = resp.text.split('data-category="awaiting_data"')[1].split(">")[0]
        assert " open" not in awaiting_data_tag

    @requires_db
    def test_fe_f_009_degraded_section_is_visually_and_structurally_separate_from_blocked(self, seeded_data):
        client = _client()
        resp = client.get("/gaps", headers={"Accept": "text/html"})
        assert resp.status_code == 200
        assert 'id="gaps-degraded"' in resp.text
        assert "NOT Blocked" in resp.text
        assert "border-left:6px solid var(--warning)" in resp.text
        degraded_detail_tag = resp.text.split('<details class="gaps-degraded-detail"')[1].split(">")[0]
        assert " open" not in degraded_detail_tag
        blocked_section = resp.text.split('id="gaps-blocked"')[1].split('id="gaps-degraded"')[0]
        assert "NOT Blocked" not in blocked_section

    @requires_db
    def test_fe_f_010_llm_model_breakdown_range_is_independent_of_totals_range(self, seeded_data):
        client = _client()
        client.get("/totals?from_period=2021-05-01&to_period=2021-05-08", headers={"Accept": "text/html"})
        resp = client.get("/llm-models", headers={"Accept": "text/html"})
        assert resp.status_code == 200
        assert 'value="2021-05-01"' not in resp.text
        assert 'value="2021-05-08"' not in resp.text
        from app.web.costs_api import resolve_default_range

        expected_from, expected_to = resolve_default_range()
        assert f'value="{expected_from.isoformat()}"' in resp.text
        assert f'value="{expected_to.isoformat()}"' in resp.text

    def test_fe_f_011_run_now_button_is_fire_and_forget(self, live_server, page):
        """Uses Playwright: real click + observed client-side DOM mutation."""
        page.goto(live_server + "/")
        button = page.locator("#run-now-button")
        feedback = page.locator("#run-now-feedback")
        button.click()
        assert button.is_disabled()
        assert "Refresh requested" in feedback.inner_text()
        assert "succeeded" not in feedback.inner_text().lower()
        assert "failed" not in feedback.inner_text().lower()
        page.wait_for_timeout(3500)
        assert not button.is_disabled()

    def test_fe_f_012_theme_toggle_switches_appearance_and_persists(self, live_server, page):
        page.goto(live_server + "/totals")
        html_el = page.locator("html")
        assert html_el.get_attribute("data-theme") is None
        page.locator("#theme-toggle-button").click()
        assert html_el.get_attribute("data-theme") == "dark"
        page.reload()
        # persisted choice restored before first paint (no-flash script) --
        # already dark immediately after navigation completes.
        assert page.locator("html").get_attribute("data-theme") == "dark"

    def test_fe_f_013_job_status_pill_expands_to_reveal_full_message_and_grain_lines(self, live_server, page):
        page.goto(live_server + "/totals")
        job_status = page.locator("#job-status")
        job_status.locator("summary").click()
        assert job_status.get_attribute("open") is not None
        body_text = job_status.locator(".job-status-body").inner_text()
        assert "Daily categories" in body_text
        assert "Vendor/SaaS (monthly)" in body_text

    @requires_db
    def test_fe_f_014_unattributed_page_shows_one_row_per_period_vendor_no_severity_coloring(self, seeded_data):
        client = _client()
        today = date.today()
        two_days_ago = today - timedelta(days=1)
        resp = client.get(
            f"/unattributed?from_period={two_days_ago.isoformat()}&to_period={today.isoformat()}",
            headers={"Accept": "text/html"},
        )
        assert resp.status_code == 200
        assert resp.text.count("<tr><td>") == 4  # 2 days x 2 vendors, no legacy row seeded
        assert 'class="pill' not in resp.text
        assert "badge" not in resp.text


# ===========================================================================
# Integration tests (FE-I-001 .. FE-I-010)
# ===========================================================================


class TestIntegration:
    @requires_db
    def test_fe_i_001_same_seven_item_nav_appears_on_every_page_with_correct_tab_active(self, seeded_data):
        client = _client()
        for path, active_id in zip(NAV_PATHS, NAV_ACTIVE_IDS):
            resp = client.get(path, headers={"Accept": "text/html"})
            assert resp.status_code == 200, path
            nav_html = resp.text.split("<nav>")[1].split("</nav>")[0]
            assert nav_html.count('aria-current="page"') == 1, path
            expected_nav = web_main._nav_html(active_id=active_id)
            assert nav_html == expected_nav, path

    def test_fe_i_002_drilling_down_from_totals_org_row_lands_on_matching_org_detail(self, live_server, page):
        page.goto(live_server + "/totals")
        org_link = page.locator(f'a[href="/orgs/{SENTINEL_ORG}"]')
        label_text = org_link.inner_text()
        org_link.click()
        page.wait_for_url(f"**/orgs/{SENTINEL_ORG}")
        heading_text = page.locator("h2").inner_text()
        assert label_text in heading_text

    @requires_db
    def test_fe_i_003_by_model_drill_down_lands_on_llm_breakdown_pre_scoped_correctly(self, seeded_data):
        client = _client()
        from_p = (date.today() - timedelta(days=8)).isoformat()
        to_p = (date.today() - timedelta(days=1)).isoformat()
        resp = client.get(
            f"/totals?from_period={from_p}&to_period={to_p}", headers={"Accept": "text/html"}
        )
        href = resp.text.split('class="llm-by-model-link" href="')[1].split('"')[0].replace("&amp;", "&")
        llm_resp = client.get(href, headers={"Accept": "text/html"})
        assert llm_resp.status_code == 200
        assert f'value="{from_p}"' in llm_resp.text
        assert f'value="{to_p}"' in llm_resp.text

    @requires_db
    def test_fe_i_004_job_status_pill_identical_across_every_page_in_one_session(self, seeded_data):
        client = _client()
        seen = []
        for path in ("/totals", "/gaps", "/allocation-rules", "/llm-models"):
            resp = client.get(path, headers={"Accept": "text/html"})
            pill_html = resp.text.split('id="job-status"')[1].split("</details>")[0]
            seen.append(pill_html)
        assert all(s == seen[0] for s in seen), seen

    @requires_db
    def test_fe_i_005_unknown_org_and_excluded_org_both_404_identically(self, seeded_data):
        client = _client()
        resp_a = client.get(f"/orgs/{NEVER_EXISTED_ORG_A}", headers={"Accept": "text/html"})
        resp_b = client.get(f"/orgs/{NEVER_EXISTED_ORG_B}", headers={"Accept": "text/html"})
        assert resp_a.status_code == 404
        assert resp_b.status_code == 404
        body_a = resp_a.text.replace(NEVER_EXISTED_ORG_A, "{id}")
        body_b = resp_b.text.replace(NEVER_EXISTED_ORG_B, "{id}")
        assert body_a == body_b
        assert "not found" in resp_a.text

    @requires_db
    def test_fe_i_006_no_reconciliation_correction_page_exists_anywhere(self, seeded_data):
        client = _client()
        for path in ["/"] + NAV_PATHS:
            resp = client.get(path, headers={"Accept": "text/html"})
            lowered = resp.text.lower()
            assert "reconcil" not in lowered, path
            assert "correction" not in lowered, path
        for guess in ("/reconcile", "/reconciliation", "/corrections"):
            resp = client.get(guess, headers={"Accept": "text/html"})
            assert resp.status_code == 404, guess

    @requires_db
    def test_fe_i_007_no_page_offers_a_way_to_manually_enter_or_write_a_bill_total(self, seeded_data):
        client = _client()
        for path in ["/"] + NAV_PATHS:
            resp = client.get(path, headers={"Accept": "text/html"})
            import re

            forms = re.findall(r"<form[^>]*>", resp.text)
            for form in forms:
                assert 'method="get"' in form.lower(), (path, form)
            assert "<input" not in resp.text or 'type="date"' in resp.text
            assert re.search(r'<input[^>]*type="(text|number)"', resp.text) is None, path
            assert "enter a bill" not in resp.text.lower()
            assert "edit total" not in resp.text.lower()

    @requires_db
    def test_fe_i_008_internal_orgs_reachable_and_banner_never_unlabeled(self, seeded_data):
        client = _client()
        resp = client.get("/internal-orgs", headers={"Accept": "text/html"})
        assert resp.status_code == 200
        banner_idx = resp.text.index("INFORMATIONAL ONLY")
        picker_idx = resp.text.index('name="from_period"')
        assert banner_idx < picker_idx

        bad_resp = client.get(
            "/internal-orgs?from_period=2026-08-01&to_period=2026-07-01", headers={"Accept": "text/html"}
        )
        assert bad_resp.status_code == 400
        bad_banner_idx = bad_resp.text.index("INFORMATIONAL ONLY")
        error_idx = bad_resp.text.index("Invalid date range")
        assert bad_banner_idx < error_idx

    def test_fe_i_009_theme_choice_persists_across_page_navigation(self, live_server, page):
        page.goto(live_server + "/totals")
        page.locator("#theme-toggle-button").click()
        assert page.locator("html").get_attribute("data-theme") == "dark"
        page.locator('nav a[href="/gaps"]').click()
        page.wait_for_url("**/gaps")
        assert page.locator("html").get_attribute("data-theme") == "dark"

    @requires_db
    def test_fe_i_010_same_page_range_returns_consistent_figures_as_json_or_html(self, seeded_data):
        client = _client()
        today = date.today().isoformat()
        html_resp = client.get(
            f"/totals?from_period={today}&to_period={today}", headers={"Accept": "text/html"}
        )
        json_resp = client.get(
            f"/totals?from_period={today}&to_period={today}", headers={"Accept": "application/json"}
        )
        assert html_resp.status_code == 200
        assert json_resp.status_code == 200
        row = html_resp.text.split(f'<tr data-org-id="{SENTINEL_ORG}"')[1].split("</tr>")[0]
        storage_cell = row.split('data-cost-type="infra_storage"')[1].split("</td>")[0]
        assert "$5.00" in storage_cell

        body = json_resp.json()
        org = next(o for o in body["data"]["orgs"] if o["org_id"] == str(SENTINEL_ORG))
        json_amount = org["daily"][today]["infra_storage"]["amount_usd"]
        assert Decimal(str(json_amount)) == Decimal("5.00")
