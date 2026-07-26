"""FastAPI app skeleton (tasks.md W1) + dashboard shell (tasks.md W4).

W1 acceptance criteria (unchanged, still the foundation every route below
builds on):
  1. A FastAPI app serves both the JSON API and server-rendered pages from
     the same handlers.
  2. NO login screen, NO session/role check, NO "authorized vs not
     authorized" response class anywhere in this module or this package
     (R14/R15 deferred; ADR-0005) -- only "data" vs "no data yet".
  3. Binding is resolved by app.web.config (WEB_HOST/WEB_PORT).
  4. The route table is introspectable via app.web.routes.route_table(app).
  5. This module reads/writes nothing under app/persistence or app/db --
     in particular never `login_session`/`finops_role_grant` (control 4).

W4 acceptance criteria (this revision):
  1. The shell lands DIRECTLY on the dashboard at `/` -- no login screen --
     and every page carries a persistent header (job-status element,
     design.md OQ-CROSS-4) plus top-level nav covering exactly the five
     in-scope views from app.web.nav.NAV_ITEMS (totals, org detail, gaps,
     allocation-rules, unattributed). Real per-view content is W2 (JSON)/
     W5-W10 (pages); this ticket ships the shell + working navigation, with
     each view's route rendering an honest "no data yet" placeholder rather
     than fabricated figures (same "data vs no data yet" discipline as W1
     AC2, applied to content, not just auth).
  2. NO route, nav entry, or placeholder anywhere in this module/package for
     the concept spec.md R17 rules out (see app/web/nav.py's scope note) --
     under any name. Guarded by the repo's R17 route/nav test suite.
  3. No mobile/responsive/localization/offline behavior: no viewport meta
     tag, no media queries, no i18n strings, no offline/manifest wiring --
     desktop-internal-network use only (ADR-0005).

W2 acceptance criteria (this revision -- read app/web/costs_api.py's module
docstring for the full data-layer contract; this module only wires the five
routes to it):
  1-9. `GET /api/costs`, `GET /api/costs/{org_id}`, `GET /api/gaps`,
     `GET /api/allocation-rules`, `GET /api/job-status` -- real read-only
     endpoints against the app-owned datastore (cost_fact/job_run/
     allocation_rule/org_warehouse_map), added alongside the W1/W4 shell's
     existing stub view routes (`/totals`, `/orgs`, `/gaps`,
     `/allocation-rules`, `/unattributed`), which this ticket deliberately
     does NOT modify -- their real per-view HTML content is W5-W10's scope,
     not this ticket's (see costs_api.py's module docstring for why "R18
     parity" is satisfied by a single shared data-computation function per
     view rather than a literal JSON-vs-already-built-HTML comparison that
     cannot exist yet).

W7 acceptance criteria (this revision -- see app/web/gaps_render.py's module
docstring for the presentation-layer contract this route renders to):
  1-7. `/gaps` replaces the W1/W4 stub with real content: every currently
     Blocked cell listed and grouped by reason (nested by a human-legible
     cause category), the R16 honesty copy, `pool_degraded` in a section
     visually/structurally distinct from Blocked, HubSpot's ADR-0013
     upstream-coupling cause named legibly and distinctly from a generic
     data gap, a source-error cause reading distinctly from an
     awaiting-data cause, a positive zero-entries state, and an always-live
     query (no caching) so a since-resolved cell drops out on the next
     request. Built ONLY against `costs_api.fetch_gaps_response` (W2,
     already QA-verified PASS) -- no new SQL in this route or in
     gaps_render.py.

W3 acceptance criteria (this revision -- see app/web/refresh.py's module
docstring for the dispatch-wiring/period-validation contract this route
renders to):
  1. `POST /api/refresh` is callable by anyone reaching the app (no role
     check, R13 amendment) and dispatches via `worker.scheduler
     .RecomputeScheduler.dispatch_refresh` (C8's already-built out-of-band
     seam) -- never the blocking `enqueue_run`/`trigger_now`. A refresh
     targets a single period (a one-run sweep, ADR-0023 SS1).
  2. Returns HTTP `202` promptly with exactly one of `accepted`/
     `skipped_concurrent`/`rate_limited` (ADR-0017/0018) -- see
     app/web/refresh.py's `dispatch_and_summarize` for how
     `skipped_concurrent` is detected without awaiting run completion.
  3. Accepts an optional `period` (query param or JSON body field,
     `YYYY-MM`), validated against C13's shared
     `validate_period_within_window` -- a period older than the trailing
     window is an explicit `400`, never a silent no-op.
  4. A `worker.rate_limit.FixedWindowRateLimiter` (wired in
     app/web/refresh.py) plus C8's single-flight advisory lock coalesce/
     refuse rapid-fire or parallel triggers.
  5. The "Run now" header control (`_run_now_control_html` below) is
     fire-and-forget: it POSTs and never renders a synchronous success
     banner from that response; state is surfaced by polling
     `GET /api/job-status`. No "recompute a specific month" affordance is
     offered (a deliberate scope call -- see this ticket's completion
     report), so ADR-0021's window-bounding clause for such an affordance
     does not apply here.

W11 acceptance criteria (this revision -- see app/web/org_render.py's module
docstring for the full presentation-layer contract this route renders to):
  1-6. `/orgs/{org_id}` gains report-level depth on top of W6's already-PASS
     content: a 4-tile KPI strip (total computed spend with a partial-total
     marker, a month-over-month delta that is explicitly non-numeric
     whenever either period isn't fully computed, data completeness, and
     the largest category's share of the computed total), a stacked
     monthly category-breakdown chart (Blocked = hatched placeholder,
     Not-yet-run = absent), and a ranked current-period category breakdown
     with a Fathom/Notion/HubSpot Vendor/SaaS sub-breakdown reusing the
     existing composite-cell fields as-is. Built ONLY against
     `costs_api.fetch_org_costs_response` (W2, already QA-verified PASS) --
     no new SQL, no re-derived range resolution. No narrative "Findings"
     section (out of scope). BW4 (org-name display ticket) lifts the
     original "no invented org display name" note: `app.persistence.
     org_name` now backs a real name, rendered via `totals_render.
     org_display_label` alongside the org_id, falling back to the bare
     "Org {id}" text W6 originally rendered wherever this local cache
     doesn't have a name yet (never fabricated).

BW3 acceptance criteria (this revision -- spec 003; plan.md C8; design.md
§4/§5; ADR-0031 §4; see app/web/llm_model_render.py and app/web/costs_api.py
for the full presentation/data-layer contracts these routes render to):
  1-2. `GET /llm-models` (+ its `GET /api/llm-models` JSON mirror) -- a NEW,
     SIXTH nav entry (app/web/nav.py), dashboard-wide (never per-org, OQ-A4)
     per-model LLM breakdown reading `llm_model_cost_line` via `costs_api.
     fetch_llm_model_breakdown_response` (BW3, new), grouped by vendor, over
     the same day-range picker contract BW1 already established. OpenAI's
     best-effort rows carry a distinct glyph + textual marker never applied
     to Anthropic's clean rows (R16).
  3. The job-status widget (`_job_status_html` below) now renders TWO grain
     lines -- "Daily categories: last run …" / "Vendor/SaaS (monthly): last
     run …" -- reading `costs_api.fetch_job_status_response`'s new
     `last_daily_run`/`last_monthly_run` blocks, never a single newest-wins
     status (design.md §5; ADR-0031 §4).
"""
from __future__ import annotations

import html as _html
from typing import Optional

from fastapi import FastAPI, Request

from app.web import costs_api
from app.web import gaps_render
from app.web import internal_org_render
from app.web import llm_model_render
from app.web import org_render
from app.web import refresh as refresh_wiring
from app.web import theme
from app.web import totals_render
from app.web.nav import NAV_ITEMS, NavItem
from app.web.render import render

# ADR-0022/C14: whether `job_run.period` is currently a fully trustworthy
# label of "this month was actually recomputed" (tasks.md W2 AC9). This
# tracks tasks.md's OWN recorded C14 status, not source-code archaeology --
# do not infer it from run_job.py's signature alone (see this ticket's
# completion report for why the two can disagree). tasks.md now records
# C14 as "Status: PASS (all 6 ACs), 2026-07-19" (independently QA-verified,
# same session), so this is True: a single resolved period is confirmed to
# reach both `job_run.period` and every produced `cost_fact.period`, with a
# pre-persistence identity assertion guarding it. If C14's tasks.md status
# is ever downgraded/reopened, flip this back to False.
JOB_RUN_PERIOD_TRUSTWORTHY = True

APP_TITLE = "Sonic Cost Dashboard"

# ADR-0005: v1 ships with no access control of any kind. This is not an
# oversight to revisit inside this module -- it is a sponsor-ratified scope
# decision (spec.md "Deferred to next sprint"), compensated for by network-
# level controls (ADR-0005 controls 1-5), not by anything in this app.
NO_AUTH_NOTE = (
    "v1 ships with no login and no role check (ADR-0005); every response "
    "here is either data or 'no data yet' -- never 'authorized' vs 'not "
    "authorized'."
)

# Visual-refresh Ticket 2: the `/` landing body -- a short, real welcome
# instead of the earlier stub `<p>` placeholder. Kept intentionally plain
# (a heading + two sentences in an Apple-style card, styled entirely via
# `.home-card`/theme tokens in theme.py's SHELL_STYLE_CSS -- see that
# module) rather than duplicating any per-view content; the nav above is
# the actual navigation surface, this is just an entry point pointing at
# it. No `<meta viewport>`, no `@media`, no `lang=` attribute (W4 AC3).
_INDEX_BODY_HTML = (
    '<div class="home-card">'
    "<h3>Welcome</h3>"
    "<p>This dashboard surfaces Sonic's cost data across every in-scope "
    "view. Select a view from the navigation above to get started.</p>"
    f"<p>{NO_AUTH_NOTE}</p>"
    "</div>"
)

# tasks.md W10 -- the persistent job-status element design.md OQ-CROSS-4
# recommends in the header, now wired to real data (W4 shipped only the
# placeholder reserved below this comment's old text). Built ONLY against
# `costs_api.fetch_job_status_response` -- the SAME function `/api/job-status`
# calls (W2, already QA-verified PASS) -- so the JSON envelope's `job_status`
# key and the HTML header element can never diverge on the underlying data
# (ADR-0016 point 3 / R18 parity); this module adds no new SQL and re-derives
# no state, it only renders the four states (`succeeded`/`running`/`failed`/
# `no_run_yet`) that function already distinguishes.


def create_app(*, scheduler: Optional[refresh_wiring.RecomputeScheduler] = None) -> FastAPI:
    """Build the FastAPI application. A factory (rather than a bare module-
    level instance only) so tests can construct fresh app instances --
    e.g. to assert on the route table in isolation from whatever routers a
    later ticket (W2+) attaches to the process-wide `app` below.

    tasks.md W3: `scheduler` is the `worker.scheduler.RecomputeScheduler`
    instance `POST /api/refresh` dispatches through. Defaults to
    `app.web.refresh.default_scheduler()` (the real, lazily-built,
    process-wide production wiring -- see that function's own docstring for
    why this is safe to build even in a credential-less environment).
    Tests inject their own fake/fast scheduler instead of the real one --
    see tests/test_refresh_endpoint.py -- so this app never has to reach
    Sonic/Fathom/Notion just to build a route table.
    """
    application = FastAPI(title=APP_TITLE)
    active_scheduler = scheduler if scheduler is not None else refresh_wiring.default_scheduler()

    @application.get("/")
    def index(request: Request):
        job_status = _fetch_job_status()
        data = _shell_data(view_id="dashboard", view_title="Dashboard", job_status=job_status)
        return render(
            request,
            data=data,
            html=lambda: _shell_html(
                active_id="dashboard",
                title="Dashboard",
                body_html=_INDEX_BODY_HTML,
                job_status=job_status,
            ),
        )

    # tasks.md W5 -- real view (no longer a stub): built ONLY against the
    # SAME `costs_api.fetch_costs_response` the `/api/costs` endpoint below
    # calls (W2 AC1 "R18 parity", no re-derived SQL). See
    # app/web/totals_render.py's module docstring for the presentation-only
    # rendering (org x category matrix + PoP delta + vendor composite
    # qualifiers + pool_degraded caveat) this route wires up.
    @application.get("/totals")
    def totals_view(
        request: Request,
        from_period: Optional[str] = None,
        to_period: Optional[str] = None,
    ):
        job_status = _fetch_job_status()
        try:
            with costs_api.connection() as conn:
                raw = costs_api.fetch_costs_response(conn, from_param=from_period, to_param=to_period)
        except costs_api.PeriodRangeError as exc:
            return render(
                request,
                data={"error": "invalid_period_range", "detail": str(exc)},
                status_code=400,
                html=lambda: _shell_html(
                    active_id="totals",
                    title="Totals",
                    body_html=totals_render.render_range_error_html(str(exc)),
                    job_status=job_status,
                ),
            )
        payload = totals_render.build_totals_payload(raw)
        data = _shell_data(view_id="totals", view_title="Totals", job_status=job_status)
        # Real content, not the "not_yet_available" stub placeholder other
        # not-yet-built views still carry -- always re-queried per request
        # (no caching here or in costs_api/totals_render).
        data["data"] = payload
        return render(
            request,
            data=data,
            html=lambda: _shell_html(
                active_id="totals",
                title="Totals",
                body_html=totals_render.render_totals_body_html(payload),
                job_status=job_status,
            ),
        )

    @application.get("/orgs")
    def org_detail_view(request: Request):
        # tasks.md W6 AC1/AC5 -- the org selector. Reuses W2's already-
        # QA-verified `known_org_ids_in_range` (no new SQL): that function's
        # result is a UNION of `org_warehouse_map` and `cost_fact` org_ids,
        # neither of which ever contains the two R5-excluded orgs (C1/C6,
        # PASS-verified, ADR-0027 domain-based exclusion applied at WRITE
        # time) -- so this listing structurally never offers them (AC5),
        # with no re-derivation of that exclusion logic here.
        #
        # BW2 fix (found while implementing this ticket, not a silent
        # reinterpretation): BW1 repurposed `resolve_default_range` to
        # return a DAY range (trailing 30 days), not a month range. This
        # call site still passed that day-range straight into `month_series`
        # UNCHANGED -- `month_series` treats its first argument as an
        # already-month-start date and steps by whole months, so a bare day
        # value (e.g. 2026-06-23) produced a single-entry, mostly-nonsense
        # "periods" list instead of the four daily categories' real day span
        # AND vendor_saas's real touched-months span. Fixed to mirror
        # `costs_api.fetch_costs_response`'s own internal scope-periods
        # construction (day_series + month_series-of-touched-months) exactly,
        # rather than re-deriving a third, drift-prone version.
        job_status = _fetch_job_status()
        from_period, to_period = costs_api.resolve_default_range()
        days = costs_api.day_series(from_period, to_period)
        months = costs_api.month_series(
            costs_api.current_month_start(from_period), costs_api.current_month_start(to_period)
        )
        with costs_api.connection() as conn:
            org_ids = costs_api.known_org_ids_in_range(conn, list(days) + list(months))
            # BW4: ONE bulk name lookup for the whole selector list (never one
            # query per org) -- HTML-only (the JSON `data["orgs"]` shape below
            # stays the pre-existing bare org_id string list unchanged, per
            # tests/test_org_detail_view.py's existing assertions on it).
            org_names = costs_api.get_org_names(conn, org_ids)
        return _org_detail_selector_response(request, org_ids=org_ids, org_names=org_names, job_status=job_status)

    @application.get("/orgs/{org_id}")
    def org_detail_page(
        request: Request,
        org_id: str,
        from_period: Optional[str] = None,
        to_period: Optional[str] = None,
    ):
        # tasks.md W6 AC1-AC4 -- current-period summary + 5-category trend
        # for one org. Reuses W2's already-QA-verified
        # `fetch_org_costs_response` (no re-derived SQL) -- same function,
        # same optional `from_period`/`to_period` (ADR-0020) contract as
        # `GET /api/costs/{org_id}`, defaulting the same way when omitted.
        job_status = _fetch_job_status()
        try:
            with costs_api.connection() as conn:
                data = costs_api.fetch_org_costs_response(
                    conn, org_id, from_param=from_period, to_param=to_period
                )
        except costs_api.PeriodRangeError as exc:
            return render(
                request,
                data={"error": "invalid_period_range", "detail": str(exc)},
                status_code=400,
                html=lambda: _shell_html(
                    active_id="org-detail",
                    title="Org Detail",
                    body_html=totals_render.render_range_error_html(str(exc)),
                    job_status=job_status,
                ),
            )
        if data is None:
            # AC5 / W2 AC3 (design.md OQ-R5-2): an excluded org (R5) and a
            # never-valid org id render the IDENTICAL 404 response class --
            # same status code, same generic body, in both JSON and HTML --
            # so neither this page nor a caller can distinguish "excluded"
            # from "never existed". Never selectable, never appears (AC5).
            return render(
                request,
                data={"error": "org_not_found"},
                status_code=404,
                html=lambda: _shell_html(
                    active_id="org-detail",
                    title="Org Detail",
                    body_html=_org_detail_not_found_html(org_id),
                    job_status=job_status,
                ),
            )
        return _org_detail_page_response(request, data=data, job_status=job_status)

    # tasks.md W7 -- real view (no longer a stub): built against the SAME
    # `costs_api.fetch_gaps_response` the `/api/gaps` endpoint below calls
    # (R18 parity, no re-derived SQL). See app/web/gaps_render.py for the
    # presentation-only classification/rendering this route wires up.
    @application.get("/gaps")
    def gaps_view(request: Request):
        job_status = _fetch_job_status()
        with costs_api.connection() as conn:
            raw_gaps = costs_api.fetch_gaps_response(conn)
        payload = gaps_render.build_gaps_payload(raw_gaps)
        data = _shell_data(view_id="gaps", view_title="Cost Gaps", job_status=job_status)
        # Real content, not the "not_yet_available" stub placeholder other
        # not-yet-built views still carry -- always re-queried per request
        # (no caching here or in costs_api/gaps_render), so a since-resolved
        # Blocked cell is gone on the very next request (W7 AC7).
        data["data"] = payload
        return render(
            request,
            data=data,
            html=lambda: _shell_html(
                active_id="gaps",
                title="Cost Gaps",
                body_html=gaps_render.render_gaps_body(payload),
                job_status=job_status,
            ),
        )

    # tasks.md W8 -- real view (no longer a stub): built against the SAME
    # `costs_api.fetch_allocation_rules_response` the `/api/allocation-rules`
    # endpoint below calls, so the two can never diverge (R18 parity). Read-
    # only per R10/ADR-0015 -- no query params, no write path, no bill-total/
    # pool-total field anywhere (see costs_api.render_allocation_rules_body_html's
    # docstring for the DG-ZEROBILL-AUDIT contract this route renders).
    @application.get("/allocation-rules")
    def allocation_rules_view(request: Request):
        job_status = _fetch_job_status()
        with costs_api.connection() as conn:
            data = costs_api.fetch_allocation_rules_response(conn)
        return render(
            request,
            data=data,
            html=lambda: _shell_html(
                active_id="allocation-rules",
                title="Allocation Methods",
                body_html=costs_api.render_allocation_rules_body_html(data),
                job_status=job_status,
            ),
        )

    # tasks.md W9 -- real view (no longer a stub): built against the SAME
    # `costs_api.fetch_unattributed_response` the `/api/unattributed`
    # endpoint below calls, so the two can never diverge (R18 parity). See
    # that function's docstring for the ADR-0007 §3 / DG-R11-PCT contract
    # this route renders honestly (raw $/%, no severity field, an explicit
    # `null`/"n/a" over a genuinely $0 LLM-spend denominator, never a
    # fabricated "0%").
    @application.get("/unattributed")
    def unattributed_view(
        request: Request,
        from_period: Optional[str] = None,
        to_period: Optional[str] = None,
    ):
        job_status = _fetch_job_status()
        try:
            with costs_api.connection() as conn:
                data = costs_api.fetch_unattributed_response(
                    conn, from_param=from_period, to_param=to_period
                )
        except costs_api.PeriodRangeError as exc:
            return render(
                request,
                data={"error": "invalid_period_range", "detail": str(exc)},
                status_code=400,
                html=lambda: _shell_html(
                    active_id="unattributed",
                    title="Unattributed Spend",
                    body_html=totals_render.render_range_error_html(str(exc)),
                    job_status=job_status,
                ),
            )
        return render(
            request,
            data=data,
            html=lambda: _shell_html(
                active_id="unattributed",
                title="Unattributed Spend",
                body_html=costs_api.render_unattributed_body_html(data),
                job_status=job_status,
            ),
        )

    # tasks.md BW3 -- dashboard-wide (never per-org, OQ-A4), NEW per-model
    # LLM breakdown view. Built ONLY against `costs_api.fetch_llm_model_
    # breakdown_response` (no new SQL here or in llm_model_render.py); see
    # that function's own docstring for the R17 sums-match-the-total
    # contract this route renders, and app/web/llm_model_render.py for the
    # R16 confidence-distinction rendering (OpenAI best-effort marker vs
    # Anthropic's clean rows).
    @application.get("/llm-models")
    def llm_model_breakdown_view(
        request: Request,
        from_period: Optional[str] = None,
        to_period: Optional[str] = None,
    ):
        job_status = _fetch_job_status()
        try:
            with costs_api.connection() as conn:
                payload = costs_api.fetch_llm_model_breakdown_response(
                    conn, from_param=from_period, to_param=to_period
                )
        except costs_api.PeriodRangeError as exc:
            return render(
                request,
                data={"error": "invalid_period_range", "detail": str(exc)},
                status_code=400,
                html=lambda: _shell_html(
                    active_id="llm-models",
                    title="LLM Model Breakdown",
                    body_html=llm_model_render.render_range_error_html(str(exc)),
                    job_status=job_status,
                ),
            )
        data = _shell_data(view_id="llm-models", view_title="LLM Model Breakdown", job_status=job_status)
        data["data"] = payload
        return render(
            request,
            data=data,
            html=lambda: _shell_html(
                active_id="llm-models",
                title="LLM Model Breakdown",
                body_html=llm_model_render.render_llm_model_breakdown_body_html(payload),
                job_status=job_status,
            ),
        )

    # Sonic Cost Monitoring internal-orgs feature (2026-07-23) -- Propel's
    # own two internal orgs' (65 trypropelai, 780 propelbz) INFORMATIONAL
    # cost figures. A NEW, SEVENTH nav entry (app/web/nav.py). Built ONLY
    # against `costs_api.fetch_internal_org_costs_response` (new; reuses
    # every mixed-grain read-contract primitive BW1 already built, no new
    # SQL logic invented here or in internal_org_render.py). See that
    # function's docstring for why this always returns both orgs (65, 780),
    # even with zero rows, rather than an empty `orgs` list or an error --
    # the separate scheduler-wiring ticket may not have populated
    # `internal_org_cost_fact` yet, and this route must degrade to an
    # honest "not yet computed" page, not a crash.
    @application.get("/internal-orgs")
    def internal_orgs_view(
        request: Request,
        from_period: Optional[str] = None,
        to_period: Optional[str] = None,
    ):
        job_status = _fetch_job_status()
        try:
            with costs_api.connection() as conn:
                raw = costs_api.fetch_internal_org_costs_response(
                    conn, from_param=from_period, to_param=to_period
                )
        except costs_api.PeriodRangeError as exc:
            return render(
                request,
                data={"error": "invalid_period_range", "detail": str(exc)},
                status_code=400,
                html=lambda: _shell_html(
                    active_id="internal-orgs",
                    title="Internal Orgs (Informational)",
                    body_html=internal_org_render.render_range_error_html(str(exc)),
                    job_status=job_status,
                ),
            )
        payload = internal_org_render.build_internal_org_payload(raw)
        data = _shell_data(
            view_id="internal-orgs", view_title="Internal Orgs (Informational)", job_status=job_status
        )
        data["data"] = payload
        return render(
            request,
            data=data,
            html=lambda: _shell_html(
                active_id="internal-orgs",
                title="Internal Orgs (Informational)",
                body_html=internal_org_render.render_internal_orgs_body_html(payload),
                job_status=job_status,
            ),
        )

    # -----------------------------------------------------------------
    # tasks.md W2 -- JSON read API. See app/web/costs_api.py for the data
    # layer these five handlers call; each handler stays a thin
    # parse-request -> call-one-function -> render() wrapper (W1 AC1's
    # "one handler, one data source" discipline applied to real data).
    # -----------------------------------------------------------------

    @application.get("/api/costs")
    def api_costs(
        request: Request,
        from_period: Optional[str] = None,
        to_period: Optional[str] = None,
    ):
        try:
            with costs_api.connection() as conn:
                data = costs_api.fetch_costs_response(conn, from_param=from_period, to_param=to_period)
        except costs_api.PeriodRangeError as exc:
            return render(
                request,
                data={"error": "invalid_period_range", "detail": str(exc)},
                status_code=400,
            )
        return render(request, data=data)

    @application.get("/api/costs/{org_id}")
    def api_costs_org(
        request: Request,
        org_id: str,
        from_period: Optional[str] = None,
        to_period: Optional[str] = None,
    ):
        try:
            with costs_api.connection() as conn:
                data = costs_api.fetch_org_costs_response(
                    conn, org_id, from_param=from_period, to_param=to_period
                )
        except costs_api.PeriodRangeError as exc:
            return render(
                request,
                data={"error": "invalid_period_range", "detail": str(exc)},
                status_code=400,
            )
        if data is None:
            # AC3 / design.md OQ-R5-2: an excluded org and a never-valid org
            # id render the IDENTICAL response class -- same status code,
            # same generic body, no hint which case this was.
            return render(request, data={"error": "org_not_found"}, status_code=404)
        return render(request, data=data)

    # W2 AC1 / R18 parity follow-up (W7 QA pass): this handler must classify
    # through the SAME `gaps_render.build_gaps_payload` the `/gaps` view's
    # own JSON path calls (see the `/gaps` route above), not the older,
    # thinner `costs_api.fetch_gaps_response` shape directly -- otherwise
    # `/api/gaps` and `/gaps`'s own JSON diverge on the exact same
    # underlying data (one W2's raw reason-groups, one W7's richer
    # category/honesty-note classification), which is the regression this
    # fix closes. No new SQL, no change to `build_gaps_payload` itself.
    @application.get("/api/gaps")
    def api_gaps(request: Request):
        with costs_api.connection() as conn:
            raw_gaps = costs_api.fetch_gaps_response(conn)
        data = gaps_render.build_gaps_payload(raw_gaps)
        return render(request, data=data)

    @application.get("/api/allocation-rules")
    def api_allocation_rules(request: Request):
        with costs_api.connection() as conn:
            data = costs_api.fetch_allocation_rules_response(conn)
        return render(request, data=data)

    # tasks.md W9 -- `GET /api/unattributed` (R11). Same thin
    # parse-request -> call-one-function -> render() shape as the five W2
    # routes above; see costs_api.fetch_unattributed_response's docstring
    # for the data contract.
    @application.get("/api/unattributed")
    def api_unattributed(
        request: Request,
        from_period: Optional[str] = None,
        to_period: Optional[str] = None,
    ):
        try:
            with costs_api.connection() as conn:
                data = costs_api.fetch_unattributed_response(
                    conn, from_param=from_period, to_param=to_period
                )
        except costs_api.PeriodRangeError as exc:
            return render(
                request,
                data={"error": "invalid_period_range", "detail": str(exc)},
                status_code=400,
            )
        return render(request, data=data)

    # tasks.md BW3 -- `GET /api/llm-models` bare JSON mirror of `/llm-models`
    # (R18 parity), same thin parse-request -> call-one-function -> render()
    # shape as every other `/api/*` route above; see costs_api.
    # fetch_llm_model_breakdown_response's docstring for the data contract.
    @application.get("/api/llm-models")
    def api_llm_models(
        request: Request,
        from_period: Optional[str] = None,
        to_period: Optional[str] = None,
    ):
        try:
            with costs_api.connection() as conn:
                data = costs_api.fetch_llm_model_breakdown_response(
                    conn, from_param=from_period, to_param=to_period
                )
        except costs_api.PeriodRangeError as exc:
            return render(
                request,
                data={"error": "invalid_period_range", "detail": str(exc)},
                status_code=400,
            )
        return render(request, data=data)

    # Sonic Cost Monitoring internal-orgs feature -- `GET /api/internal-orgs`
    # bare JSON mirror of `/internal-orgs` (R18 parity), same thin
    # parse-request -> call-one-function -> render() shape as every other
    # `/api/*` route above.
    @application.get("/api/internal-orgs")
    def api_internal_orgs(
        request: Request,
        from_period: Optional[str] = None,
        to_period: Optional[str] = None,
    ):
        try:
            with costs_api.connection() as conn:
                data = costs_api.fetch_internal_org_costs_response(
                    conn, from_param=from_period, to_param=to_period
                )
        except costs_api.PeriodRangeError as exc:
            return render(
                request,
                data={"error": "invalid_period_range", "detail": str(exc)},
                status_code=400,
            )
        return render(request, data=data)

    # tasks.md W3 -- `POST /api/refresh` (R13, ADR-0005 control 3,
    # ADR-0017/0018/0021/0022/0023). See app/web/refresh.py's module
    # docstring for the full contract; this handler only parses the request
    # (query param first, then a JSON body field, either optional) and
    # renders whatever (status_code, body) `handle_refresh_request` returns
    # -- it never touches `worker.scheduler` directly.
    @application.post("/api/refresh")
    async def api_refresh(request: Request):
        period_raw = request.query_params.get("period")
        if period_raw is None:
            try:
                payload = await request.json()
            except Exception:  # noqa: BLE001 - no/invalid JSON body just means "no period supplied"
                payload = None
            if isinstance(payload, dict):
                period_raw = payload.get("period")
        status_code, body = refresh_wiring.handle_refresh_request(
            active_scheduler, period_raw=period_raw,
        )
        return render(request, data=body, status_code=status_code)

    @application.get("/api/job-status")
    def api_job_status(request: Request):
        with costs_api.connection() as conn:
            data = costs_api.fetch_job_status_response(
                conn, c14_status_pass=JOB_RUN_PERIOD_TRUSTWORTHY
            )
        return render(request, data=data)

    return application


def _nav_item(item_id: str) -> NavItem:
    for item in NAV_ITEMS:
        if item.id == item_id:
            return item
    raise KeyError(item_id)  # pragma: no cover -- programmer error, not a runtime path


def _stub_view_response(request: Request, *, item: NavItem):
    # Unused by any route today (tasks.md W5-W9 replaced all five stub views
    # with real content) -- kept only so a future ticket adding a sixth nav
    # item has a working stub to reuse; updated here to the current
    # `_shell_data`/`_shell_html` signatures (tasks.md W10 made `job_status`
    # a required, explicitly-threaded param) so it stays callable rather
    # than bit-rotting into a latent TypeError.
    job_status = _fetch_job_status()
    data = _shell_data(view_id=item.id, view_title=item.label, job_status=job_status)
    return render(
        request,
        data=data,
        html=lambda: _shell_html(
            active_id=item.id,
            title=item.label,
            body_html=_stub_body_html(item.label),
            job_status=job_status,
        ),
    )


def _fetch_job_status() -> dict:
    """tasks.md W10 -- the persistent job-status element's single data
    source, fetched fresh (no caching) every call, same discipline every
    other view route in this module already follows for its own data
    (e.g. `/gaps`, `/totals`: "always re-queried per request"). Opens its
    own short-lived connection via `costs_api.connection()` (never reuses
    a caller's already-closed `with` block) and delegates entirely to
    `costs_api.fetch_job_status_response` -- the SAME function
    `GET /api/job-status` calls, with the SAME `c14_status_pass` value
    `api_job_status` passes below (AC5 / W2 AC9) -- so this element's
    `period_trustworthy` can never drift from the JSON endpoint's.

    Callers fetch this ONCE per request and thread the single returned
    dict into both `_shell_data` (JSON) and `_shell_html` (HTML) so the
    two formats render the identical snapshot (R18 parity) rather than two
    independent reads that could observe two different newest `job_run`
    rows a moment apart.
    """
    with costs_api.connection() as conn:
        return costs_api.fetch_job_status_response(
            conn, c14_status_pass=JOB_RUN_PERIOD_TRUSTWORTHY
        )


def _grain_status_line_html(block: Optional[dict]) -> str:
    """tasks.md BW3 AC3 (spec 003 R2's job-status consequence; design.md §5;
    ADR-0031 §4): one grain-scoped line ("Daily categories: last run …" /
    "Vendor/SaaS (monthly): last run …"), reading `costs_api.
    _grain_job_status_block`'s own already-label-prefixed `message` VERBATIM
    (R18 parity -- no separate wording invented in this render layer,
    matching this module's existing `_job_status_html` discipline for the
    single-line legacy field).

    Returns "" when `block` is `None` (old-shape callers/synthetic dicts
    that predate BW3 -- e.g. `tests/test_job_status_view.py`'s pure-Python
    fixtures -- so this degrades gracefully rather than crashing on a
    missing key)."""
    if block is None:
        return ""
    grain = block.get("grain", "")
    status = block["status"]
    message = block["message"]
    gaps_link = ""
    if status == "failed":
        gaps_link = ' <a href="/gaps" class="job-status-gaps-link">View cost gaps</a>'
    return (
        f'<div class="job-status-grain-line" data-grain="{grain}" data-status="{status}">'
        f"{message}{gaps_link}</div>"
    )


def _job_status_html(job_status: dict) -> str:
    """tasks.md W10 AC1-5 (single overall status) + BW3 AC3 (two grain-
    scoped lines, added on top): the persistent job-status element's markup.

    AC1: a SINGLE overall status -- `job_status` is one `job_run` row's
    view (already selected as the newest row by `fetch_job_status_response`,
    W2 AC8) -- nothing here iterates per-connector/per-vendor detail.

    AC2: renders `job_status["message"]` verbatim for every one of the four
    states `fetch_job_status_response` distinguishes (`succeeded` reads as
    the "idle" state design.md R12 describes, `running`, `failed`,
    `no_run_yet` on a fresh deployment) -- that field is never empty for any
    of the four (see costs_api.fetch_job_status_response), so this element
    never renders a blank value.

    AC3 (ADR-0016): the `failed` state's message is rendered EXACTLY as
    `/api/job-status` returns it (R18 parity -- this function makes no
    separate wording choice), plus an actual `<a href="/gaps">` link so a
    viewer can reach the gaps view in one click, not just read prose that
    mentions it.

    AC4: no reap/staleness logic lives here -- a `running` row already past
    MAX_RUN_AGE arrives at this function with `status == "failed"` (the
    reaper already ran, at read time, inside `fetch_job_status_response`
    before its SELECT), so it renders through the exact same `failed`
    branch as any other failure. This function has no separate "stale"
    branch to keep in sync with that one, by construction.

    AC5 (ADR-0022): `period`/`period_trustworthy` are exposed only as
    `data-*` attributes for a consumer to check explicitly -- the visible
    text never asserts "month `period` was recomputed" on the strength of a
    `succeeded` status alone; the message text is entirely status/timestamp
    based and never mentions `period` at all, so there is no claim here for
    `period_trustworthy` to gate.

    BW3 AC3 (design.md §5; ADR-0031 §4): appends TWO grain-scoped lines
    below the single-line legacy status above -- "Daily categories: last
    run …" and "Vendor/SaaS (monthly): last run …" -- reading `job_status
    ["last_daily_run"]`/`["last_monthly_run"]` (new keys `costs_api.
    fetch_job_status_response` now always populates). This is ADDITIVE: the
    single-line legacy status above is UNCHANGED (still "the newest
    `job_run` row of either grain", W2 AC8's original rule -- see costs_api.
    fetch_job_status_response's own module-docstring section for why that
    was deliberately NOT redefined here), so a caller/test that only checks
    the outer `data-status`/message is unaffected. The two new lines render
    only when the corresponding key is present in `job_status` (old-shape
    synthetic dicts that predate BW3 render neither, degrading gracefully
    rather than crashing) -- so this NEVER hides the monthly sweep's health
    behind the daily sweep's far-more-frequent runs (the exact risk design.md
    §5 flags: a single "newest wins" status would almost always show a daily
    row once both cadences exist).

    Header polish follow-up: the outer element is now a native
    `<details>` whose `<summary>` is a compact one-line status pill (a
    colored dot + short label, e.g. "Synced"/"Running"/"Failed"/"Not yet
    run") -- the SAME `id="job-status"`/`data-status`/`data-period`/
    `data-period-trustworthy` attributes still live on this one outer
    element (so `document.getElementById('job-status')` in
    `_RUN_NOW_SCRIPT` keeps resolving to it and keeps mutating it in
    place), and the full verbatim message + both grain lines are UNCHANGED
    in the DOM, just moved into the collapsed `<details>` body (closed by
    default) instead of being deleted -- nothing here shortens/rewords the
    underlying text, only how much of it is visible without expanding.
    """
    status = job_status["status"]
    message = job_status["message"]
    period = job_status.get("period")
    period_trustworthy = bool(job_status.get("period_trustworthy"))
    gaps_link = ""
    if status == "failed":
        gaps_link = ' <a href="/gaps" class="job-status-gaps-link">View cost gaps</a>'

    grain_lines_html = (
        _grain_status_line_html(job_status.get("last_daily_run"))
        + _grain_status_line_html(job_status.get("last_monthly_run"))
    )
    grains_html = f'<div class="job-status-grains">{grain_lines_html}</div>' if grain_lines_html else ""

    # Header polish follow-up: compact one-line pill (dot + short label) in
    # `<summary>`, same semantic tokens the state legend already uses
    # (theme.classify_blocked / theme's good/warning/critical/muted CSS
    # vars) -- "good" for succeeded, "warning" for running, "critical" for
    # failed, "muted" for the fresh-deployment no_run_yet state.
    dot_class = {
        "succeeded": "good",
        "running": "warning",
        "failed": "critical",
        "no_run_yet": "muted",
    }.get(status, "muted")
    short_label = {
        "succeeded": "Synced",
        "running": "Running",
        "failed": "Failed",
        "no_run_yet": "Not yet run",
    }.get(status, status)

    return (
        '<details id="job-status" class="job-status" '
        f'data-status="{status}" '
        f'data-period="{period or ""}" '
        f'data-period-trustworthy="{"true" if period_trustworthy else "false"}">'
        '<summary class="job-status-summary">'
        f'<span class="job-status-dot {dot_class}"></span>'
        f'<span class="job-status-label">{short_label}</span>'
        "</summary>"
        '<div class="job-status-body">'
        f'<span class="job-status-message">Job status: {message}</span>'
        f"{gaps_link}"
        f"{grains_html}"
        "</div>"
        "</details>"
    )


def _shell_data(*, view_id: str, view_title: str, job_status: dict) -> dict:
    """The JSON side of the shell (W1 AC1: same handler, same data, both
    formats). Real per-view figures are W2's job; `job_status` is now real
    data too (tasks.md W10), passed in by the caller (see `_fetch_job_status`)
    rather than fetched again here, so JSON and HTML never observe two
    different reads of `job_run` for the same request."""
    return {
        "service": APP_TITLE,
        "status": "ok",
        "auth": "none (ADR-0005)",
        "view": view_id,
        "view_title": view_title,
        "nav": [
            {"id": item.id, "label": item.label, "path": item.path} for item in NAV_ITEMS
        ],
        "job_status": job_status,
        "data": "not_yet_available",
    }


def _stub_body_html(label: str) -> str:
    return f"<p>{label}: no data yet -- this view's content ships in a later ticket.</p>"


def _nav_html(active_id: str) -> str:
    links = []
    for item in NAV_ITEMS:
        marker = ' aria-current="page"' if item.id == active_id else ""
        links.append(f'<a href="{item.path}"{marker}>{item.label}</a>')
    return "".join(links)


_RUN_NOW_SCRIPT = (
    "(function () {"
    "var btn = document.getElementById('run-now-button');"
    "var feedback = document.getElementById('run-now-feedback');"
    "var statusEl = document.getElementById('job-status');"
    "if (!btn) { return; }"
    "function pollJobStatus() {"
    "fetch('/api/job-status', {headers: {Accept: 'application/json'}})"
    ".then(function (r) { return r.json(); })"
    ".then(function (data) {"
    "if (!statusEl || !data || !data.message) { return; }"
    "var msgEl = statusEl.querySelector('.job-status-message');"
    "if (msgEl) { msgEl.textContent = 'Job status: ' + data.message; }"
    "statusEl.setAttribute('data-status', data.status || '');"
    "statusEl.setAttribute('data-period', data.period || '');"
    "statusEl.setAttribute('data-period-trustworthy', data.period_trustworthy ? 'true' : 'false');"
    "})"
    ".catch(function () {});"
    "}"
    "btn.addEventListener('click', function () {"
    "btn.disabled = true;"
    "if (feedback) { feedback.textContent = 'Refresh requested -- polling job status...'; }"
    "fetch('/api/refresh', {"
    "method: 'POST', headers: {'Content-Type': 'application/json'}, body: '{}'"
    "}).catch(function () {}).then(function () {"
    "setTimeout(function () { btn.disabled = false; }, 3000);"
    "});"
    "var polls = 0;"
    "var timer = setInterval(function () {"
    "polls += 1;"
    "pollJobStatus();"
    "if (polls >= 20) { clearInterval(timer); }"
    "}, 5000);"
    "});"
    "})();"
)


# Visual-refresh Ticket 2: blocking, no-flash theme-restore script -- the
# very first thing in `<head>` (before any `<style>` tag), same plain-JS
# style as `_RUN_NOW_SCRIPT` below. Reads a previously-chosen `localStorage`
# preference and sets `data-theme="dark"` on `<html>` BEFORE first paint --
# no attribute means light (theme.py Ticket 1's new default). Wrapped in
# try/except so a `localStorage`-denying environment (e.g. some embedded
# browsers) degrades to the light default rather than throwing.
_THEME_NO_FLASH_SCRIPT = (
    "(function(){try{var t=localStorage.getItem('theme');"
    "if(t==='dark'){document.documentElement.setAttribute('data-theme','dark');}"
    "}catch(e){}})();"
)

# Visual-refresh Ticket 2: the header's light/dark toggle button. A plain
# click handler (no animated switch, per this ticket's own instruction) that
# flips `<html>`'s `data-theme` attribute between unset (light) and `"dark"`
# and persists the choice to `localStorage` so `_THEME_NO_FLASH_SCRIPT`
# above restores it on the next load.
#
# Header polish follow-up: the icon shows the MODE A CLICK WOULD SWITCH TO
# (moon while light -- "click to go dark"; sun while dark -- "click to go
# light"), matching the same convention `aria-label` uses ("Switch to dark
# mode" / "Switch to light mode"). `sync()` sets both from the CURRENT
# `data-theme` attribute and is called once immediately (this script tag is
# emitted right after the button by `_theme_toggle_control_html`, so it runs
# synchronously as soon as the button exists -- before the rest of the page
# finishes parsing) AND again on every click, so the icon is never stale.
# Note: `_THEME_NO_FLASH_SCRIPT` itself cannot set the button's icon
# directly -- it is a blocking `<head>` script that runs before `<body>`
# (and therefore the button) exists in the DOM at all; this script's own
# immediate `sync()` call is what makes the icon correct on first paint
# instead, reading the SAME `data-theme` attribute the no-flash script
# already set moments earlier.
_THEME_TOGGLE_SCRIPT = (
    "(function () {"
    "var btn = document.getElementById('theme-toggle-button');"
    "if (!btn) { return; }"
    "var icon = document.getElementById('theme-toggle-icon');"
    "function sync() {"
    "var isDark = document.documentElement.getAttribute('data-theme') === 'dark';"
    "if (icon) { icon.textContent = isDark ? '☀️' : '\U0001f319'; }"
    "btn.setAttribute('aria-label', isDark ? 'Switch to light mode' : 'Switch to dark mode');"
    "}"
    "sync();"
    "btn.addEventListener('click', function () {"
    "var root = document.documentElement;"
    "var isDark = root.getAttribute('data-theme') === 'dark';"
    "if (isDark) {"
    "root.removeAttribute('data-theme');"
    "try { localStorage.setItem('theme', 'light'); } catch (e) {}"
    "} else {"
    "root.setAttribute('data-theme', 'dark');"
    "try { localStorage.setItem('theme', 'dark'); } catch (e) {}"
    "}"
    "sync();"
    "});"
    "})();"
)


def _theme_toggle_control_html() -> str:
    return (
        '<button type="button" id="theme-toggle-button" aria-label="Switch to dark mode">'
        '<span id="theme-toggle-icon">\U0001f319</span></button>'
        f"<script>{_THEME_TOGGLE_SCRIPT}</script>"
    )


def _run_now_control_html() -> str:
    """tasks.md W3 AC5: the fire-and-forget "Run now" control.

    POSTs to `/api/refresh` with an empty JSON body (no `period` -- the API
    defaults to the current month, ADR-0021) and NEVER renders a synchronous
    success/failure banner from that POST's own response body -- the only
    text shown immediately is a neutral "requested" message, never "refresh
    succeeded"/"refresh failed". State is instead surfaced by genuinely
    POLLING `GET /api/job-status` (the SAME data source `#job-status`
    already renders on every page load, W10) for a bounded number of cycles
    after a click, updating the existing job-status element in place.

    No "recompute a specific month" affordance is offered here -- a
    deliberate, narrow scope call (see this ticket's completion report), not
    an oversight: AC5 only requires such an affordance (if offered) to be
    bounded to the ADR-0021 window and to not overclaim from a bare
    succeeded `job_run`; omitting the affordance entirely trivially and
    honestly satisfies that clause rather than half-building it.
    """
    return (
        '<div id="run-now-control">'
        '<button type="button" id="run-now-button">Run now</button> '
        '<span id="run-now-feedback" aria-live="polite"></span>'
        "</div>"
        f"<script>{_RUN_NOW_SCRIPT}</script>"
    )


def _shell_html(*, active_id: str, title: str, body_html: str, job_status: dict) -> str:
    """The persistent shell chrome every page shares: header with the
    job-status element (design.md OQ-CROSS-4, wired to real data by tasks.md
    W10 -- see `_job_status_html`), the "Run now" control (tasks.md W3 AC5 --
    see `_run_now_control_html`), and top-level nav covering exactly the
    five in-scope views (W4 AC1), plus the view's own body. Desktop-only
    markup -- no viewport meta tag, no media queries, no i18n (W4 AC3).

    Visual-refresh Ticket 2: `<head>` now also carries (in order) the
    blocking no-flash theme-restore script (must run before any `<style>`
    tag so a previously-chosen dark preference applies before first paint),
    then `theme.THEME_STYLE_BLOCKS` ONCE, globally -- every page (including
    `/`) gets the shared token palette + shared component CSS from this one
    injection site; the per-page `_render.py`/`costs_api.py` modules no
    longer embed their own copy of it (see this ticket's completion report
    for the removed call sites).

    Header polish follow-up: `<header>` is now a clean two-row toolbar
    rather than a tall vertical stack. Row 1 (`.header-row`, a flex row
    with `justify-content:space-between`) holds the `<h1>` on the left and
    a `.header-actions` group on the right -- the compact job-status pill
    (`_job_status_html`), "Run now" (`_run_now_control_html`), then the
    theme toggle (`_theme_toggle_control_html`), in that order. Row 2 is
    the existing `<nav>` (`_nav_html`, untouched), still its own line below
    row 1."""
    return (
        "<!doctype html><html><head>"
        f"<script>{_THEME_NO_FLASH_SCRIPT}</script>"
        f"{theme.THEME_STYLE_BLOCKS}"
        "<title>"
        f"{APP_TITLE} - {title}</title></head><body>"
        "<header>"
        '<div class="header-row">'
        f"<h1>{APP_TITLE}</h1>"
        '<div class="header-actions">'
        f"{_job_status_html(job_status)}"
        f"{_run_now_control_html()}"
        f"{_theme_toggle_control_html()}"
        "</div>"
        "</div>"
        f'<nav>{_nav_html(active_id)}</nav>'
        "</header>"
        f"<main><h2>{title}</h2>{body_html}</main>"
        "</body></html>"
    )


# ---------------------------------------------------------------------------
# tasks.md W6 -- Org detail view UI (org selector `/orgs` + per-org detail
# `/orgs/{org_id}`): current-period summary + 5-category trend across
# month-granular periods (R8). tasks.md W11 -- Org Detail report depth: KPI
# strip + monthly category-breakdown chart + current-period ranked bars +
# Vendor/SaaS sub-breakdown, ADDED on top of W6's already-PASS content (no
# design.md revision exists for W11 -- see app/web/org_render.py's module
# docstring for the full rationale and the two reference design-concept
# artifacts it traces to).
#
# All the actual HTML-building logic lives in app/web/org_render.py (moved
# there from this module, byte-identical for the W6 portion -- see that
# module's docstring), keeping this file to route wiring only, matching the
# totals_render.py/gaps_render.py convention W5/W7 already established.
# This block reads `costs_api.known_org_ids_in_range` /
# `costs_api.fetch_org_costs_response` only -- it never issues its own SQL
# and never re-derives the R5 exclusion, the ADR-0007 state vocabulary, or
# the ADR-0010 vendor composite shape; all of that stays W2's single source
# of truth.
# ---------------------------------------------------------------------------

def _org_detail_selector_response(request: Request, *, org_ids: list, job_status: dict, org_names: Optional[dict] = None):
    data = _shell_data(view_id="org-detail", view_title="Org Detail", job_status=job_status)
    # Real content, not the "not_yet_available" stub placeholder other
    # not-yet-built views still carry -- an honest list of whatever org_ids
    # actually exist right now (possibly empty), never fabricated.
    data["data"] = {"orgs": [str(org_id) for org_id in org_ids]}
    return render(
        request,
        data=data,
        html=lambda: _shell_html(
            active_id="org-detail",
            title="Org Detail",
            body_html=org_render.render_org_selector_body_html(org_ids, org_names),
            job_status=job_status,
        ),
    )


def _org_detail_not_found_html(org_id_raw: str) -> str:
    return org_render.render_org_not_found_html(org_id_raw)


def _org_detail_page_response(request: Request, *, data: dict, job_status: dict):
    org_id = data["org_id"]
    # BW4: same `totals_render.org_display_label` helper the totals matrix
    # and org selector use, so the shell's `<title>`/`<h2>` heading can never
    # drift onto a third, differently-formatted display for the same org.
    # `view_title` (the JSON-visible field, `_shell_data` below) stays the
    # RAW label -- a JSON API response must never carry HTML-escaped text.
    # `_shell_html`'s `title` param, by contrast, is interpolated straight
    # into `<title>`/`<h2>` unescaped (a pre-existing pattern this ticket
    # doesn't otherwise touch), and `org_name` is external data (synced from
    # Sonic) -- so ONLY the HTML-rendering path below gets an escaped copy,
    # unlike the previously-static "Org {id}" text this replaces.
    org_label = totals_render.org_display_label(org_id, data.get("org_name"))
    shell_data = _shell_data(view_id="org-detail", view_title=org_label, job_status=job_status)
    shell_data["data"] = data
    return render(
        request,
        data=shell_data,
        html=lambda: _shell_html(
            active_id="org-detail",
            title=_html.escape(org_label),
            body_html=org_render.render_org_report_html(org_id, data),
            job_status=job_status,
        ),
    )


# Process-wide app instance -- the entry point app.web.__main__ (and any
# ASGI server invocation, e.g. `uvicorn app.web.main:app`) runs.
app = create_app()
