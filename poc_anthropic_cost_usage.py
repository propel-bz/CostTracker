#!/usr/bin/env python3
"""
Anthropic Organization Cost Usage -- Proof of Concept
========================================================

Fetches Anthropic's own REAL dollar cost for a given calendar month, straight
from Anthropic's Admin Cost Report API (`/v1/organizations/cost_report`).
Like poc_openai_cost_usage.py, this is much thinner than
poc_azure_cost_usage.py: there is no proxy/estimate spectrum here -- the
endpoint returns Anthropic's own authoritative billed dollar amount directly,
already split out by cost_type/model/workspace. This script's only job is to
call it correctly, paginate it correctly, and report exactly why not if it
can't.

STATUS: proof of concept, not production code.

DOCS VERIFICATION -- CONFIRMED LIVE 2026-07-20 (read this before trusting the
live path, and before assuming this hasn't changed since)
------------------------------------------------------------------------------
Unlike poc_openai_cost_usage.py (written with no web-browsing tool available),
this script's contract WAS independently re-verified today against
Anthropic's own current documentation (docs.claude.com/en/api/usage-cost-api
and its linked Cost Report reference at
docs.claude.com/en/api/admin-api/usage-cost/get-cost-report, both fetched
2026-07-20) and against one live unauthenticated/bad-key probe of the real
endpoint (confirms the endpoint exists and the error envelope shape -- see
below). What that verification actually covers, and its limits:

  CONFIRMED against current docs text + a real (unauthenticated) HTTP probe:
    - Endpoint path: GET /v1/organizations/cost_report
    - Auth headers: `x-api-key: <ANTHROPIC_ADMIN_API_KEY>` (confirmed live:
      omitting it returns 401 "x-api-key header is required"; a garbage key
      returns 401 "invalid x-api-key") plus `anthropic-version: 2023-06-01`
      (this exact version string appears in every current example on both
      docs pages fetched today -- if Anthropic bumps it, update
      ANTHROPIC_API_VERSION below).
    - Admin key prefix: `sk-ant-admin01-...`, distinct from a regular
      `sk-ant-api03-...` key used for chat completions. Only an org member
      with the 'admin' role can create one: Console -> Settings -> Admin keys.
    - Query params: `starting_at` (required, RFC 3339, inclusive of buckets
      starting on/after it), `ending_at` (optional, RFC 3339), `bucket_width`
      (optional, ONLY accepts "1d" for this endpoint), `group_by[]` (optional,
      repeatable, values "workspace_id" and/or "description" -- passing BOTH
      populates every parseable field on every result row, per the docs'
      own basic example), `limit` (optional, max time buckets per response
      page), `page` (optional, the `next_page` cursor from a prior response).
    - Response shape (copied verbatim from Anthropic's own reference, not
      guessed): `{"data": [{"starting_at", "ending_at", "results": [{"amount",
      "context_window", "cost_type", "currency", "description",
      "inference_geo", "model", "service_tier", "token_type",
      "workspace_id"}]}], "has_more": bool, "next_page": str|null}`.
    - CRITICAL, easy to get wrong: `amount` is a decimal STRING in the
      LOWEST currency unit (cents for USD), not dollars -- Anthropic's own
      example states `"123.45"` in `"USD"` represents `$1.23`
      (i.e. dollars = float(amount) / 100). This script divides by 100
      everywhere `amount` is read; get this wrong and every total is 100x off.
    - Error envelope (confirmed live via direct probe today, unauthenticated):
      `{"type":"error","error":{"type":"authentication_error","message":
      "..."}}`. 403/429 are assumed to share this envelope with a different
      `error.type` (Anthropic's documented standard error-type vocabulary
      elsewhere in their API is `permission_error` / `rate_limit_error`
      respectively) -- NOT independently confirmed live (would need a real
      key with insufficient scope, or an actual rate-limit trigger, neither
      reproducible in this environment). This script parses `error.type`/
      `error.message` defensively either way and never depends on the exact
      string to decide behavior beyond the HTTP status code itself.
    - Priority Tier costs are explicitly documented as NOT included in this
      endpoint (different billing model -- track via the separate Usage API
      instead). Claude Enterprise (claude.ai) organizations are invisible to
      this endpoint entirely -- they use a different Analytics API + key type.
      Both are surfaced as an explicit caveat in this script's output, not a
      silent gap.

  NOT CONFIRMED -- flagged explicitly, not guessed past:
    - The exact `starting_at`/`ending_at` boundary semantics for the LAST day
      of a month. `starting_at` is documented as inclusive ("start on or
      after"). `ending_at` is documented only as "buckets that end before
      this timestamp" (no "or at"), which read literally could exclude a
      bucket whose own `ending_at` exactly equals the query's `ending_at` --
      i.e. a naive `starting_at=<month start>, ending_at=<same month start>`
      pairing (which is literally what Anthropic's OWN "basic example" on the
      overview page uses: 2025-01-01 to 2025-01-31 for what reads like a
      "get January" example) would be a 30-bucket, not 31-bucket, month --
      MISSING the last calendar day. This script instead uses the
      already-established repo convention from poc_azure_cost_usage.py's
      month_bounds() -- `ending_at` = the first instant of the FOLLOWING
      month -- on the theory that the filter most likely keys off each
      bucket's *start* time (matching `starting_at`'s own "start on or
      after" wording), which would make this safe. But this is a
      best-inference choice, not a live-confirmed one -- see
      fetch_cost_report()'s day-bucket-count sanity check below, which
      raises a loud (non-fatal) warning if the returned bucket count doesn't
      match the calendar month's actual day count, rather than silently
      trusting an incomplete total. CONFIRM AGAINST A REAL ADMIN KEY before
      relying on a live total for a 31-day month in particular.
    - Whether the Usage API overview page's "Time granularity limits" table
      (1d bucket_width: default limit 7, MAX limit 31) applies identically to
      this Cost Report endpoint's own `limit` param -- that table appears
      under the Usage API section of the overview page and is not restated
      under the Cost Report section specifically. This script requests
      `limit=31` (safe upper bound for any calendar month) but does not
      assume that number is exactly right -- it always follows
      `has_more`/`next_page` to a stable conclusion regardless.
    - The exact status code for "not an admin key" (401) vs. "admin key but
      insufficient role" (403) -- both are handled with a specific, distinct
      message in this script, but neither path was exercised against a real
      key of the wrong type live (no admin key exists in this dev
      environment at all -- see CREDENTIALS below).

  NEVER EXERCISED AT ALL: the full authenticated live request/response round
  trip. No ANTHROPIC_ADMIN_API_KEY exists in this environment. Only the
  request-shape construction (headers/params) and the response-parsing logic
  were sanity-checked locally (a monkeypatched `requests.get`, never a real
  network call to the authenticated endpoint -- see this ticket's handoff
  notes for exactly what was and wasn't run).

CREDENTIALS
------------
Reads a `.env` file in the working directory if present (no python-dotenv
dependency -- see load_dotenv() below, copied verbatim from
poc_org_cost_allocation.py / poc_azure_cost_usage.py / poc_openai_cost_usage.py).
Real environment variables always win over the file. Copy .env.example to
.env and fill in what you have.

  ANTHROPIC_ADMIN_API_KEY   REQUIRED for any live run. This is a DIFFERENT,
                            higher-privilege credential from a regular
                            Anthropic API key (the sk-ant-api03-... style key
                            used elsewhere for chat completions) -- prefix
                            sk-ant-admin01-... . It can ONLY be created by an
                            org member holding the 'admin' role, via
                            Console -> Settings -> Admin keys -> Create Key.
                            A regular API key cannot call this endpoint at
                            all (expect a 401 -- see AnthropicAuthError
                            below); it is not a scope difference on the same
                            key, it is a fundamentally different credential.
                            Sent as the `x-api-key` header (NOT `Authorization:
                            Bearer`, unlike poc_openai_cost_usage.py's OpenAI
                            client -- Anthropic's own docs' most common
                            examples use x-api-key; see docstring's
                            verification section for the one example that
                            instead showed an OAuth Bearer token, not used
                            here).
                            Missing this (and --mock not passed) -> the
                            script refuses to run live and says exactly
                            what's missing and how to get it, before making
                            any network call. It never silently reports $0.

  (live mode needs `pip install requests` -- already a dependency of this
  repo, see requirements.txt; --mock mode needs nothing beyond the standard
  library and makes ZERO network calls.)

THIS PoC's CORE HONESTY PRINCIPLE
------------------------------------
A result is either computed from real data, or it explicitly says why not --
never a silent/misleading $0.00. Concretely:
  - No ANTHROPIC_ADMIN_API_KEY and no --mock -> clean exit explaining exactly
    what's missing and how to get it, before any network call.
  - A successful API response -> every dollar figure printed is labeled
    `[API]`, since this IS Anthropic's own authoritative billed number (not a
    price-multiplication estimate this script computed itself -- contrast
    poc_azure_cost_usage.py's COMPUTED/APPROXIMATE/ASSUMED spectrum, which
    exists ONLY because Azure Cost Management is confirmed dead for that
    subscription and there is no equivalent "just ask the vendor" path there).
  - A genuine zero-cost period is still labeled `[API]` (a real, measured
    zero) and distinguished in the output from a response that returned no
    day-buckets at all (which could mean zero usage OR a malformed
    request/boundary bug -- flagged explicitly, never silently assumed to be
    "definitely zero").
  - An API error (401/403 wrong key/role, 429 rate limited, or anything else
    unexpected) -> a distinct, explicit error message. Never treated as
    "$0 spent this period."
  - --mock -> clearly synthetic data, clearly labeled, zero network calls.

Usage:
  python poc_anthropic_cost_usage.py --mock
  python poc_anthropic_cost_usage.py --mock --json
  python poc_anthropic_cost_usage.py --period 2026-06
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from typing import Optional


# --------------------------------------------------------------------------
# .env loading -- minimal, dependency-free. Real env vars always win.
# Copied verbatim from poc_org_cost_allocation.py / poc_azure_cost_usage.py /
# poc_openai_cost_usage.py so every PoC in this repo behaves identically; do
# not let them drift apart.
# --------------------------------------------------------------------------

def load_dotenv(path: str = ".env") -> None:
    if not os.path.exists(path):
        return
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            key, value = key.strip(), value.strip().strip('"').strip("'")
            if key:
                os.environ.setdefault(key, value)


# --------------------------------------------------------------------------
# Period math -- same YYYY-MM / UTC-day-boundary convention as
# poc_azure_cost_usage.py's month_bounds() / poc_openai_cost_usage.py's.
# See the docstring's "NOT CONFIRMED" section for the one open question about
# whether this exact end-boundary choice is provably correct against a live
# account for a 31-day month.
# --------------------------------------------------------------------------

PERIOD_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")


def default_period() -> str:
    """Last calendar month relative to today, as YYYY-MM."""
    today = date.today()
    first_of_this_month = today.replace(day=1)
    last_month_end = first_of_this_month - timedelta(days=1)
    return last_month_end.strftime("%Y-%m")


def month_bounds(period: str) -> tuple[datetime, datetime]:
    """(start, end_exclusive) as timezone-aware UTC datetimes for `period`
    (YYYY-MM) -- end_exclusive is the first instant of the FOLLOWING month."""
    if not PERIOD_RE.match(period):
        raise ValueError(f"--period must look like YYYY-MM, got: {period!r}")
    year, month = (int(p) for p in period.split("-"))
    start = datetime(year, month, 1, tzinfo=timezone.utc)
    end = (
        datetime(year + 1, 1, 1, tzinfo=timezone.utc)
        if month == 12
        else datetime(year, month + 1, 1, tzinfo=timezone.utc)
    )
    return start, end


def _iso(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


# --------------------------------------------------------------------------
# Data model
# --------------------------------------------------------------------------

@dataclass
class GroupedAmount:
    label: str
    amount_usd: float

    def render(self) -> str:
        return f"    [API]  {self.label:<48} ${self.amount_usd:>14,.4f}"

    def to_dict(self) -> dict:
        return {"label": self.label, "amount_usd": round(self.amount_usd, 4)}


@dataclass
class AnthropicCostReport:
    period: str
    period_start: str
    period_end: str
    mock: bool
    total_usd: float
    by_model: list[GroupedAmount] = field(default_factory=list)
    by_workspace: list[GroupedAmount] = field(default_factory=list)
    result_row_count: int = 0
    day_bucket_count: int = 0
    pages_fetched: int = 0
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "source": "mock" if self.mock else "anthropic_admin_cost_report_api",
            "period": self.period,
            "period_start": self.period_start,
            "period_end": self.period_end,
            "mock": self.mock,
            "anthropic_api_version_header": ANTHROPIC_API_VERSION,
            "total_usd": round(self.total_usd, 4),
            "by_model": [g.to_dict() for g in self.by_model],
            "by_workspace": [g.to_dict() for g in self.by_workspace],
            "result_row_count": self.result_row_count,
            "day_bucket_count": self.day_bucket_count,
            "pages_fetched": self.pages_fetched,
            "warnings": self.warnings,
        }


# --------------------------------------------------------------------------
# Errors -- one class per failure mode this script wants callers to be able
# to distinguish. Never collapsed into a generic exception higher up, so
# main() can print a message that actually explains what to do next. Same
# separation-of-concerns pattern as OpenAICostError/OpenAIAuthError/
# OpenAIRateLimitError in poc_openai_cost_usage.py.
# --------------------------------------------------------------------------

class AnthropicCostReportError(Exception):
    """Base class for this script's own errors talking to the Cost Report API."""


class AnthropicAuthError(AnthropicCostReportError):
    """401 -- key missing/malformed/revoked, or a regular (non-admin) API key
    was used where an Admin key (sk-ant-admin01-...) is required."""


class AnthropicPermissionError(AnthropicCostReportError):
    """403 -- a real Admin key was presented but is not authorized for this
    operation, most likely because the org member who owns it does not (or
    no longer does) hold the 'admin' role."""


class AnthropicRateLimitError(AnthropicCostReportError):
    """429 -- rate limited. Anthropic's own docs say this API supports
    polling at most once per minute for sustained use; a real, distinct
    failure mode, never treated as "$0 spent this period."""


# --------------------------------------------------------------------------
# Live client -- "pure live": every method assumes admin_api_key is genuinely
# present. The None/blocked decision belongs to main(), not here (same
# separation of concerns as SonicDB/LangfuseSource in
# poc_org_cost_allocation.py, AzureAuth/ARMClient in poc_azure_cost_usage.py,
# and OpenAICostsClient in poc_openai_cost_usage.py).
# --------------------------------------------------------------------------

ANTHROPIC_API_BASE = "https://api.anthropic.com"
COST_REPORT_PATH = "/v1/organizations/cost_report"
ANTHROPIC_API_VERSION = "2023-06-01"  # confirmed current in every live example on
# docs.claude.com/en/api/usage-cost-api and .../admin-api/usage-cost/get-cost-report,
# both fetched 2026-07-20 -- see module docstring's verification section.

ADMIN_KEY_PREFIX_HINT = "sk-ant-admin"  # loose prefix check (no hard-coded "01" suffix
# version, in case Anthropic bumps that suffix later) -- advisory only, never blocks a
# live call on its own; the API's own 401/403 response is the actual authority.


class AnthropicCostReportClient:
    def __init__(self, admin_api_key: str, max_retries: int = 5):
        self.admin_api_key = admin_api_key
        self.max_retries = max_retries

    def get_cost_results(
        self, starting_at: datetime, ending_at: datetime, group_by: list[str], limit: int
    ) -> tuple[list[dict], int, int]:
        """Returns (flattened results, distinct day-bucket count, pages fetched)
        for [starting_at, ending_at), transparently following has_more/next_page
        pagination. `limit` (buckets per page) is set by the caller to try to
        cover the whole requested window in a single page -- but this still
        loops on has_more/next_page defensively, since this PoC would rather
        loop once too often than silently truncate a month's data."""
        all_results: list[dict] = []
        seen_bucket_starts: set[str] = set()
        page_cursor: Optional[str] = None
        pages = 0
        while True:
            data = self._request_page(starting_at, ending_at, group_by, limit, page_cursor)
            pages += 1
            for bucket in data.get("data", []):
                seen_bucket_starts.add(bucket.get("starting_at", f"(unlabeled-bucket-{pages})"))
                all_results.extend(bucket.get("results", []))
            if not data.get("has_more"):
                break
            page_cursor = data.get("next_page")
            if not page_cursor:
                # has_more=True but no cursor to follow -- can't continue safely.
                # Surfaced as a hard error rather than silently under-reporting a
                # partial total without saying so (mirrors
                # OpenAICostsClient.get_cost_buckets in poc_openai_cost_usage.py).
                raise AnthropicCostReportError(
                    "Anthropic's Cost Report API reported has_more=true but did not return a "
                    "next_page cursor -- cannot safely continue pagination. Partial data would "
                    "silently understate the real total, so this run has stopped instead of "
                    "guessing. This may indicate the response shape has changed since this PoC "
                    "was verified against the docs (2026-07-20) -- re-check the module docstring's "
                    "verification section."
                )
            if pages > 50:
                # Sanity guard against a runaway/looping cursor -- a calendar month should
                # need at most a small handful of pages even under a pessimistic per-page cap.
                raise AnthropicCostReportError(
                    f"Stopped after {pages} pages without has_more=false -- this looks like a "
                    f"runaway pagination loop, not a real month's worth of data. Aborting rather "
                    f"than silently returning a partial or looping forever."
                )
        return all_results, len(seen_bucket_starts), pages

    def _request_page(
        self,
        starting_at: datetime,
        ending_at: datetime,
        group_by: list[str],
        limit: int,
        page_cursor: Optional[str],
    ) -> dict:
        import requests

        params: list[tuple[str, str]] = [
            ("starting_at", _iso(starting_at)),
            ("ending_at", _iso(ending_at)),
            ("bucket_width", "1d"),
            ("limit", str(limit)),
        ]
        for dim in group_by:
            params.append(("group_by[]", dim))
        if page_cursor:
            params.append(("page", page_cursor))

        headers = {
            "x-api-key": self.admin_api_key,
            "anthropic-version": ANTHROPIC_API_VERSION,
            "User-Agent": "trypropel-poc-anthropic-cost-usage/1.0",
        }

        attempt = 0
        while True:
            attempt += 1
            resp = requests.get(
                f"{ANTHROPIC_API_BASE}{COST_REPORT_PATH}", headers=headers, params=params, timeout=60
            )
            if resp.status_code == 200:
                return resp.json()

            if resp.status_code == 429:
                if attempt > self.max_retries:
                    raise AnthropicRateLimitError(
                        f"Rate limited (429) by Anthropic's Cost Report API after {self.max_retries} "
                        f"retries: {_error_detail(resp)}\nAnthropic's own docs say this API supports "
                        f"polling at most once per minute for sustained use -- back off and retry later, "
                        f"or narrow --period."
                    )
                time.sleep(_parse_retry_after(resp.headers.get("retry-after")))
                continue

            if resp.status_code == 401:
                raise AnthropicAuthError(
                    f"401 Unauthorized: {_error_detail(resp)}\n"
                    f"ANTHROPIC_ADMIN_API_KEY was rejected outright -- either it's missing/malformed, "
                    f"revoked, or this is a REGULAR API key (prefix sk-ant-api03-...) rather than an "
                    f"Admin API key (prefix sk-ant-admin01-...). Admin keys can only be created by an "
                    f"org member with the 'admin' role, via Console -> Settings -> Admin keys."
                )

            if resp.status_code == 403:
                raise AnthropicPermissionError(
                    f"403 Forbidden: {_error_detail(resp)}\n"
                    f"The key was accepted as a real Admin API key but is not authorized for this "
                    f"operation -- most likely the org member who created it does not hold (or no "
                    f"longer holds) the 'admin' role. Ask an org admin to re-issue the key, or grant "
                    f"your account the admin role, via Console -> Settings -> Admin keys / Members."
                )

            if resp.status_code in (500, 502, 503, 504) and attempt <= self.max_retries:
                time.sleep(min(2 ** attempt, 30))
                continue

            raise AnthropicCostReportError(
                f"Anthropic's Cost Report API returned unexpected HTTP {resp.status_code}: "
                f"{_error_detail(resp)}"
            )


def _parse_retry_after(value: Optional[str]) -> float:
    if not value:
        return 5.0
    try:
        return max(float(value), 0.5)
    except ValueError:
        return 5.0


def _error_detail(resp) -> str:
    try:
        body = resp.json()
        return body.get("error", {}).get("message") or resp.text[:300]
    except Exception:
        return resp.text[:300]


# --------------------------------------------------------------------------
# Aggregation -- shared by both the live and mock paths, so mock mode
# genuinely exercises the same parsing/aggregation logic a live response
# would go through (same pattern as parse_cost_buckets in
# poc_openai_cost_usage.py).
# --------------------------------------------------------------------------

def _amount_usd(result: dict) -> float:
    """`amount` is a decimal string in the LOWEST currency unit (cents for
    USD) per Anthropic's own docs -- "123.45" in "USD" represents $1.23.
    Dividing by 100 is not optional; get this wrong and every total below is
    100x off. See module docstring's verification section."""
    return float(result["amount"]) / 100.0


def aggregate_total(results: list[dict]) -> float:
    return sum(_amount_usd(r) for r in results)


def aggregate_by_model(results: list[dict]) -> list[GroupedAmount]:
    """Keys off `model` when present (token costs, description grouping);
    falls back to `description` or `cost_type` for non-token cost items
    (e.g. code_execution, web_search), which the docs say carry model=null
    even when grouping by description. Never silently dropped into an
    unlabeled bucket."""
    totals: dict[str, float] = {}
    for r in results:
        key = r.get("model") or r.get("description") or r.get("cost_type") or "(unspecified)"
        totals[key] = totals.get(key, 0.0) + _amount_usd(r)
    return [
        GroupedAmount(label=k, amount_usd=v) for k, v in sorted(totals.items(), key=lambda kv: -kv[1])
    ]


def aggregate_by_workspace(results: list[dict]) -> list[GroupedAmount]:
    """workspace_id is null for the default workspace per the docs -- labeled
    explicitly rather than folded silently into an empty-string key."""
    totals: dict[str, float] = {}
    for r in results:
        key = r.get("workspace_id") or "(default workspace)"
        totals[key] = totals.get(key, 0.0) + _amount_usd(r)
    return [
        GroupedAmount(label=k, amount_usd=v) for k, v in sorted(totals.items(), key=lambda kv: -kv[1])
    ]


# --------------------------------------------------------------------------
# Live report
# --------------------------------------------------------------------------

# group_by[]=workspace_id AND group_by[]=description together, per Anthropic's own
# "basic example" for this endpoint -- populates every parseable field (model,
# cost_type, service_tier, token_type, workspace_id, ...) on every result row in a
# SINGLE fetch, letting this script derive both the by-model and by-workspace
# breakdowns without querying twice.
DEFAULT_GROUP_BY = ["workspace_id", "description"]

# Max buckets per page this script requests -- see module docstring's "NOT CONFIRMED"
# section on whether the Usage API's documented 1d/31-bucket max applies identically
# here. No calendar month exceeds 31 days, so this covers any single month in one
# page if the true max is >= 31; has_more/next_page pagination handles it either way.
REQUEST_LIMIT = 31


def build_live_report(admin_api_key: str, period: str) -> AnthropicCostReport:
    period_start, period_end = month_bounds(period)
    expected_days = (period_end - period_start).days

    client = AnthropicCostReportClient(admin_api_key)
    results, day_bucket_count, pages = client.get_cost_results(
        period_start, period_end, DEFAULT_GROUP_BY, REQUEST_LIMIT
    )

    warnings: list[str] = []
    if day_bucket_count != expected_days:
        warnings.append(
            f"Expected {expected_days} daily bucket(s) for {period} but the API returned "
            f"{day_bucket_count} -- the starting_at/ending_at boundary semantics for the last day "
            f"of a month are NOT confirmed live (see module docstring). Cross-check this total "
            f"against Console's own Cost page for {period} before relying on it."
        )

    total = aggregate_total(results)
    return AnthropicCostReport(
        period=period,
        period_start=_iso(period_start),
        period_end=_iso(period_end),
        mock=False,
        total_usd=total,
        by_model=aggregate_by_model(results),
        by_workspace=aggregate_by_workspace(results),
        result_row_count=len(results),
        day_bucket_count=day_bucket_count,
        pages_fetched=pages,
        warnings=warnings,
    )


# --------------------------------------------------------------------------
# Mock report -- entirely synthetic, zero network calls. Built as API-shaped
# `results` dicts (cents-string amounts, full field set) so it's run through
# the EXACT SAME aggregate_by_model/aggregate_by_workspace/aggregate_total
# functions the live path uses -- this exercises the cents->dollars
# conversion and grouping-fallback logic in mock mode too, not just a
# hand-summed number.
#
# Dollar figures are flavored to roughly resemble the Opus/Sonnet/smaller-model
# split already known from this project's Langfuse trace log (notes.md /
# poc_org_cost_allocation.py's MOCK_LLM_COST_BY_SESSION neighborhood): ~$133.57
# Opus, ~$6.00 Sonnet, ~$0.37 smaller model, across 3 mock days and 2 mock
# workspaces (plus a null "default workspace" for the smaller model), with one
# extra small code_execution line included to also exercise the non-token
# (model=null) aggregation-fallback path -- an addition beyond the three
# reference figures, not itself from the Langfuse log.
# --------------------------------------------------------------------------

MOCK_WORKSPACE_PROD = "wrkspc_01MOCKPRODteamworkspace"
MOCK_WORKSPACE_DEV = "wrkspc_01MOCKDEVteamworkspace"


def _mock_result(
    amount_cents: str, model: Optional[str], cost_type: str, workspace_id: Optional[str], description: str
) -> dict:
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


def build_mock_report(period: str) -> AnthropicCostReport:
    period_start, period_end = month_bounds(period)

    # Three synthetic day-buckets -- deliberately fewer than the calendar month's
    # real day count, so day_bucket_count/result_row_count in the output are
    # honestly small numbers, not a hand-wave "one bucket per day" simulation.
    results: list[dict] = [
        _mock_result("4452.34", "claude-opus-4-6", "tokens", MOCK_WORKSPACE_PROD, "Claude Opus 4.6 Usage - Input Tokens"),
        _mock_result("200.00", "claude-sonnet-4-6", "tokens", MOCK_WORKSPACE_DEV, "Claude Sonnet 4.6 Usage - Input Tokens"),
        _mock_result("4452.33", "claude-opus-4-6", "tokens", MOCK_WORKSPACE_PROD, "Claude Opus 4.6 Usage - Input Tokens"),
        _mock_result("200.00", "claude-sonnet-4-6", "tokens", MOCK_WORKSPACE_DEV, "Claude Sonnet 4.6 Usage - Input Tokens"),
        _mock_result("4452.33", "claude-opus-4-6", "tokens", MOCK_WORKSPACE_PROD, "Claude Opus 4.6 Usage - Input Tokens"),
        _mock_result("200.00", "claude-sonnet-4-6", "tokens", MOCK_WORKSPACE_DEV, "Claude Sonnet 4.6 Usage - Input Tokens"),
        _mock_result("37.00", "claude-haiku-4-6", "tokens", None, "Claude Haiku 4.6 Usage - Input Tokens"),
        _mock_result("5.00", None, "code_execution", None, "Code Execution Usage"),
    ]

    total = aggregate_total(results)
    return AnthropicCostReport(
        period=period,
        period_start=_iso(period_start),
        period_end=_iso(period_end),
        mock=True,
        total_usd=total,
        by_model=aggregate_by_model(results),
        by_workspace=aggregate_by_workspace(results),
        result_row_count=len(results),
        day_bucket_count=3,
        pages_fetched=0,  # zero network calls -- see class docstring / --mock contract
        warnings=[],
    )


# --------------------------------------------------------------------------
# Rendering
# --------------------------------------------------------------------------

def render_human(report: AnthropicCostReport) -> str:
    tag = "  [MOCK DATA]" if report.mock else "  [LIVE]"
    out = [
        f"\nAnthropic organization cost -- {report.period} ({report.period_start} to {report.period_end}){tag}",
        "=" * 78,
        f"  [API] TOTAL for period: ${report.total_usd:,.2f}",
    ]
    if report.mock:
        out.append(
            f"        ({report.result_row_count} synthetic cost-item row(s) across "
            f"{report.day_bucket_count} mock day-bucket(s) -- zero network calls made)"
        )
    else:
        out.append(
            f"        ({report.result_row_count} cost-item row(s) across {report.day_bucket_count} "
            f"day-bucket(s), {report.pages_fetched} API page(s) fetched)"
        )
    out.append("-" * 78)
    out.append("  By model (parsed from the `description`/`model` grouping):")
    if not report.by_model:
        out.append("    (no cost rows returned for this period)")
    for g in report.by_model:
        out.append(g.render())
    out.append("-" * 78)
    out.append("  By workspace_id:")
    if not report.by_workspace:
        out.append("    (no cost rows returned for this period)")
    for g in report.by_workspace:
        out.append(g.render())
    out.append("=" * 78)

    if report.warnings:
        out.append("  WARNINGS:")
        for w in report.warnings:
            out.append(f"    - {w}")
        out.append("=" * 78)

    if report.mock:
        out.append(
            "\nAll figures above are synthetic (--mock), flavored to roughly resemble this project's "
            "known Langfuse Opus/Sonnet/smaller-model cost split for illustration only. No real "
            "Anthropic data was read and zero network calls were made."
        )
    else:
        out.append(
            "\n[API] = Anthropic's own authoritative billed dollar figure from the real Admin Cost "
            "Report API -- not an estimate computed by this script (contrast poc_azure_cost_usage.py, "
            "which must estimate via Retail Prices because Azure Cost Management is confirmed dead for "
            "that subscription)."
        )
        out.append(
            "\nNOTE: Priority Tier costs are NOT included in this endpoint (different billing model, "
            "per Anthropic's own docs) and Claude Enterprise (claude.ai) organizations are invisible to "
            "it entirely (separate Analytics API + key type). This total can therefore UNDERSTATE real "
            "spend if either applies to this organization."
        )
        if report.day_bucket_count == 0:
            out.append(
                "\nNOTE: the API returned ZERO daily buckets for this entire period. That can mean "
                "genuinely zero recorded cost activity, but it can also indicate a malformed request "
                "(see this script's docstring verification section) -- sanity-check the period/"
                "credentials before trusting a $0.00 here."
            )
        elif report.total_usd == 0.0:
            out.append(
                "\nNOTE: total is $0.00 with real bucket data present (day_bucket_count > 0) -- this is "
                "a genuine measured zero from the API, not a silent/missing-data stub."
            )

    return "\n".join(out)


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------

def main():
    load_dotenv()

    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--period", default=None, help="YYYY-MM. Default: last calendar month relative to today.")
    parser.add_argument("--mock", action="store_true", help="force synthetic data, zero network calls, ignore all env vars")
    parser.add_argument("--json", action="store_true", help="machine-readable JSON output instead of a table")
    args = parser.parse_args()

    period = args.period or default_period()
    if not PERIOD_RE.match(period):
        sys.exit(f"--period must look like YYYY-MM, got: {period!r}")

    if args.mock:
        report = build_mock_report(period)
    else:
        admin_key = os.environ.get("ANTHROPIC_ADMIN_API_KEY")
        if not admin_key:
            sys.exit(
                "ANTHROPIC_ADMIN_API_KEY is not set.\n\n"
                "This script needs an org-level Admin API key to call Anthropic's Cost Report API -- a "
                "regular API key (the sk-ant-api03-... style key used elsewhere for chat completions) "
                "CANNOT call this endpoint and will fail with a 401 even if you set it here; it is a "
                "different credential, not just a different scope on the same key.\n\n"
                "To get one: you must hold the 'admin' role in this Anthropic organization, then go to "
                "Console -> Settings -> Admin keys and create a new key (prefix sk-ant-admin01-...). Put "
                "it in .env as ANTHROPIC_ADMIN_API_KEY=... (see .env.example) or export it as an "
                "environment variable, or pass --mock to run against synthetic data instead."
            )

        if not admin_key.startswith(ADMIN_KEY_PREFIX_HINT):
            print(
                f"[warn] ANTHROPIC_ADMIN_API_KEY does not start with '{ADMIN_KEY_PREFIX_HINT}' -- this "
                f"usually means a regular (non-admin) API key was set here by mistake. Proceeding anyway; "
                f"the API's own response is the real authority, not this heuristic.",
                file=sys.stderr,
            )

        try:
            import requests  # noqa: F401
        except ImportError:
            sys.exit(
                "Live mode needs the 'requests' package. Run: pip install requests\n"
                "(--mock mode needs nothing beyond the standard library.)"
            )

        try:
            report = build_live_report(admin_key, period)
        except AnthropicCostReportError as e:
            sys.exit(f"\n{e}\n")
        except Exception as e:  # anything unforeseen (network error, bad JSON, ...) -- still not zero
            sys.exit(f"\nUnexpected failure querying Anthropic's Cost Report API: {type(e).__name__}: {e}\n")

    if args.json:
        print(json.dumps(report.to_dict(), indent=2))
    else:
        print(render_human(report))


if __name__ == "__main__":
    main()
