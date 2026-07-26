#!/usr/bin/env python3
"""
OpenAI Organization Cost Usage -- Proof of Concept
====================================================

Fetches OpenAI's own REAL dollar cost for a given calendar month, straight
from OpenAI's Organization Costs API. This is deliberately much thinner than
poc_azure_cost_usage.py: that script has to *estimate* Azure spend itself
(real usage x a live Retail Prices rate) because Azure Cost Management is
confirmed dead for that subscription. OpenAI's Costs endpoint instead
returns OpenAI's own authoritative billed dollar amount directly -- there is
no proxy/estimate spectrum here, just "did the real API answer, or not."

STATUS: proof of concept, not production code.

DOCS VERIFICATION CAVEAT -- READ BEFORE TRUSTING THE LIVE PATH
-----------------------------------------------------------------
The endpoint, param names, and response shape below are built from this
author's research/recollection of OpenAI's Costs API (developer platform
docs, roughly api-reference/usage/costs) as of this PoC's writing. THIS
IMPLEMENTATION ENVIRONMENT HAD NO WEB-BROWSING TOOL AVAILABLE, so the
contract below could NOT be independently re-verified against OpenAI's live
docs while writing this file, and -- since no OPENAI_ADMIN_API_KEY exists in
this environment either -- the live path has NEVER been exercised against
the real API. Only the request-shape construction and the response-parsing
logic were sanity-checked locally (argument-shape inspection plus a
monkeypatched `requests.get`, never a real network call -- see the handoff
notes accompanying this file for exactly what was and wasn't run). RE-CONFIRM
against https://platform.openai.com/docs/api-reference/usage before relying
on this for a real number. Specifically flagged as UNCONFIRMED:

  - Whether `group_by=api_key_id` is actually accepted by the COSTS endpoint
    specifically (vs. only the separate per-endpoint Usage API, e.g.
    /v1/organization/usage/completions). This script does NOT block it as a
    --group-by choice -- the real API is the final arbiter of what it
    accepts, and a rejection comes back as a clear, distinctly-labeled error
    (see OpenAICostError below), never a silent wrong answer -- but do not
    assume it works until you've confirmed it live.
  - The exact query-string serialization OpenAI expects for the `group_by`
    array parameter. This script sends it as a repeated `group_by=x&group_by=y`
    key (requests' default behavior for a list-valued param, and this
    author's best recollection of the docs' examples) -- NOT independently
    re-confirmed against a live call.
  - The exact pagination field names (`has_more` / `next_page`) and the
    per-bucket `results[].amount.{value,currency}` response shape below.
  - The exact 401 vs. 403 status OpenAI returns for "this is a regular
    project key, not an Admin key" -- this script treats both identically
    (same message, same fix), so getting the exact code wrong doesn't change
    behavior, but the specific code was not re-confirmed either.

CREDENTIALS
------------
Reads a `.env` file in the working directory if present (no python-dotenv
dependency -- see load_dotenv() below, copied verbatim from
poc_org_cost_allocation.py / poc_azure_cost_usage.py). Real environment
variables always win over the file. Copy .env.example to .env and fill in
what you have.

  OPENAI_ADMIN_API_KEY   REQUIRED for any live run. This is a DIFFERENT,
                         higher-privilege credential from a regular OpenAI
                         API key -- e.g. the OPENAI_API_KEY-style key this
                         org's sonic-be code uses elsewhere for chat
                         completions. A regular project API key CANNOT call
                         this endpoint at all (expect a 401/403 -- see
                         OpenAIAuthError below); it is not a matter of scope
                         or permission on the same key, it is a fundamentally
                         different credential type. Only a user holding the
                         Org Owner role can create an Admin key, at
                         platform.openai.com -> Settings -> Organization ->
                         Admin keys (platform.openai.com/settings/organization/admin-keys).
                         Sent as `Authorization: Bearer <key>`.
                         Missing this (and --mock not passed) -> the script
                         refuses to run live and says exactly what's missing
                         and how to get it, before making any network call.
                         It never silently reports $0.

  (live mode needs `pip install requests` -- already a dependency of this
  repo, see requirements.txt; --mock mode needs nothing beyond the standard
  library and makes ZERO network calls.)

THIS PoC's CORE HONESTY PRINCIPLE
------------------------------------
A result is either computed from real data, or it explicitly says why not --
never a silent/misleading $0.00. Concretely:
  - No OPENAI_ADMIN_API_KEY and no --mock -> clean exit explaining exactly
    what's missing, before any network call.
  - A successful API response -> every dollar figure printed is labeled
    `[API]`, since this IS OpenAI's own authoritative billed number, not an
    estimate computed by this script.
  - A genuine zero-usage period is still labeled `[API]` (a real, measured
    zero), distinguished in the output from a response that returned no
    buckets at all (which could indicate zero usage OR a malformed request --
    flagged explicitly rather than silently treated as "definitely zero").
  - An API error (401/403 wrong key type, 429 rate limited, or anything
    else unexpected) -> a distinct, explicit error message. Never treated as
    "$0 spent this period."
  - --mock -> clearly synthetic data, clearly labeled, zero network calls.

API CONTRACT (per the verification caveat above)
----------------------------------------------------
  GET https://api.openai.com/v1/organization/costs
  Auth: Authorization: Bearer {OPENAI_ADMIN_API_KEY}  (org-level Admin key)
  Params:
    start_time    Unix seconds, inclusive (period start, UTC midnight)
    end_time      Unix seconds, exclusive (first instant of the following month)
    bucket_width  fixed to "1d" (only supported value per this PoC's research)
    group_by      repeatable, e.g. project_id / line_item (api_key_id UNCONFIRMED
                  for this endpoint specifically -- see caveat above)
    limit         max buckets per page; this script requests enough to cover
                  the whole period in one page (capped at 180) and still
                  follows has_more/next_page pagination defensively
  Response: {"object": "page", "data": [{"object": "bucket", "start_time":,
             "end_time":, "results": [{"object": "organization.costs.result",
             "amount": {"value": <float>, "currency": "usd"}, "line_item":,
             "project_id":, ...}]}], "has_more": bool, "next_page": str|null}

Usage:
  python poc_openai_cost_usage.py --mock
  python poc_openai_cost_usage.py --mock --json
  python poc_openai_cost_usage.py --period 2026-06
  python poc_openai_cost_usage.py --period 2026-06 --group-by project_id --group-by line_item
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
# Copied verbatim from poc_org_cost_allocation.py / poc_azure_cost_usage.py
# so all three PoCs behave identically; do not let them drift apart.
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
# poc_azure_cost_usage.py's month_bounds(), converted to Unix timestamps
# here since that's what the Costs API's start_time/end_time want.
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


def unix_ts(dt: datetime) -> int:
    return int(dt.timestamp())


def _iso(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


# --------------------------------------------------------------------------
# Data model
# --------------------------------------------------------------------------

@dataclass
class CostBreakdownLine:
    group_key: str  # e.g. "line_item=gpt-5.5", or "(ungrouped -- org total)"
    amount_usd: float
    currency: str = "usd"

    def render(self) -> str:
        return f"  {self.group_key:<52} ${self.amount_usd:>14,.4f} {self.currency.upper()}"

    def to_dict(self) -> dict:
        return {
            "group_key": self.group_key,
            "amount_usd": round(self.amount_usd, 4),
            "currency": self.currency,
        }


@dataclass
class OpenAICostReport:
    period: str
    period_start: str
    period_end: str
    mock: bool
    group_by: list[str]
    total_usd: float
    breakdown: list[CostBreakdownLine] = field(default_factory=list)
    bucket_count: int = 0

    def to_dict(self) -> dict:
        return {
            "source": "mock" if self.mock else "openai_organization_costs_api",
            "period": self.period,
            "period_start": self.period_start,
            "period_end": self.period_end,
            "mock": self.mock,
            "group_by": self.group_by,
            "bucket_count": self.bucket_count,
            "total_usd": round(self.total_usd, 4),
            "breakdown": [b.to_dict() for b in self.breakdown],
        }


# --------------------------------------------------------------------------
# Errors -- one class per failure mode this script wants callers to be able
# to distinguish. Never collapsed into a generic exception higher up, so
# main() can print a message that actually explains what to do next.
# --------------------------------------------------------------------------

class OpenAICostError(Exception):
    """Base class for this script's own errors talking to the Costs API."""


class OpenAIAuthError(OpenAICostError):
    """401/403 -- most commonly means OPENAI_ADMIN_API_KEY is a regular
    project API key, not an org-level Admin key. Only an Org Owner can
    create an Admin key."""


class OpenAIRateLimitError(OpenAICostError):
    """429, and retries were exhausted. OpenAI's Costs API has historically
    had rate/latency quirks -- this is a real, distinct failure mode, not
    treated as "zero cost this period."""


# --------------------------------------------------------------------------
# Live client -- "pure live": every method assumes admin_api_key is
# genuinely present. The None/blocked decision belongs to main(), not here
# (same separation of concerns as SonicDB/LangfuseSource in
# poc_org_cost_allocation.py, and AzureAuth/ARMClient in
# poc_azure_cost_usage.py).
# --------------------------------------------------------------------------

OPENAI_COSTS_URL = "https://api.openai.com/v1/organization/costs"


class OpenAICostsClient:
    def __init__(self, admin_api_key: str, max_retries: int = 5):
        self.admin_api_key = admin_api_key
        self.max_retries = max_retries

    def get_cost_buckets(
        self, start_time: int, end_time: int, group_by: Optional[list[str]], limit: int
    ) -> list[dict]:
        """Returns every daily bucket dict for [start_time, end_time),
        transparently following has_more/next_page pagination. `limit`
        (bucket count per page, capped at 180) is set by the caller to try
        to cover the whole requested window in a single page -- but this
        still loops on has_more/next_page defensively, since a heavily
        group_by-split response could in principle still paginate even
        within that cap, and this PoC would rather loop once too often than
        silently truncate a month's data."""
        buckets: list[dict] = []
        page_cursor: Optional[str] = None
        while True:
            data = self._request_page(start_time, end_time, group_by, limit, page_cursor)
            buckets.extend(data.get("data", []))
            if not data.get("has_more"):
                break
            page_cursor = data.get("next_page")
            if not page_cursor:
                # has_more=True but no cursor to follow -- can't continue safely.
                # Surfaced via bucket_count in the report rather than silently
                # looping forever or silently under-reporting without saying so.
                raise OpenAICostError(
                    "OpenAI's Costs API reported has_more=true but did not return a next_page cursor -- "
                    "cannot safely continue pagination. Partial data would silently understate the real "
                    "total, so this run has stopped instead of guessing. This may indicate the response "
                    "shape has changed since this PoC was written -- see the module docstring's "
                    "verification caveat."
                )
        return buckets

    def _request_page(
        self,
        start_time: int,
        end_time: int,
        group_by: Optional[list[str]],
        limit: int,
        page_cursor: Optional[str],
    ) -> dict:
        import requests

        params: dict = {
            "start_time": start_time,
            "end_time": end_time,
            "bucket_width": "1d",
            "limit": limit,
        }
        if group_by:
            params["group_by"] = group_by  # requests repeats the key per list item: group_by=a&group_by=b
        if page_cursor:
            params["page"] = page_cursor

        attempt = 0
        while True:
            attempt += 1
            resp = requests.get(
                OPENAI_COSTS_URL,
                headers={"Authorization": f"Bearer {self.admin_api_key}"},
                params=params,
                timeout=60,
            )
            if resp.status_code == 200:
                return resp.json()

            if resp.status_code == 429:
                if attempt > self.max_retries:
                    raise OpenAIRateLimitError(
                        f"Rate limited (429) by OpenAI's Costs API after {self.max_retries} retries. This "
                        f"endpoint has historically had rate/latency quirks -- try again later, or narrow "
                        f"--period."
                    )
                time.sleep(_parse_retry_after(resp.headers.get("Retry-After")))
                continue

            if resp.status_code in (401, 403):
                raise OpenAIAuthError(
                    f"OpenAI Costs API returned HTTP {resp.status_code}: {_error_detail(resp)}\n"
                    f"This almost always means OPENAI_ADMIN_API_KEY is a regular project API key, not an "
                    f"org-level Admin key -- this endpoint requires the latter. Only an Org Owner can create "
                    f"one, at platform.openai.com -> Settings -> Organization -> Admin keys."
                )

            if resp.status_code in (500, 502, 503, 504) and attempt <= self.max_retries:
                time.sleep(min(2 ** attempt, 30))
                continue

            raise OpenAICostError(
                f"OpenAI Costs API returned unexpected HTTP {resp.status_code}: {_error_detail(resp)}"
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
# Parsing -- shared by both the live and mock paths, so mock mode genuinely
# exercises the same aggregation logic a live response would go through.
# --------------------------------------------------------------------------

def _group_key_for_result(result: dict, group_by: list[str]) -> str:
    if not group_by:
        return "(ungrouped -- org total)"
    parts = [f"{dim}={result.get(dim, '(none)')}" for dim in group_by]
    return ", ".join(parts)


def parse_cost_buckets(buckets: list[dict], group_by: list[str]) -> tuple[float, list[CostBreakdownLine]]:
    totals: dict[str, float] = {}
    currency = "usd"
    for bucket in buckets:
        for result in bucket.get("results", []):
            amount = result.get("amount") or {}
            value = amount.get("value")
            if value is None:
                continue
            currency = amount.get("currency", currency)
            key = _group_key_for_result(result, group_by)
            totals[key] = totals.get(key, 0.0) + float(value)
    breakdown = [
        CostBreakdownLine(group_key=k, amount_usd=v, currency=currency)
        for k, v in sorted(totals.items(), key=lambda kv: -kv[1])
    ]
    return sum(totals.values()), breakdown


# --------------------------------------------------------------------------
# Live report
# --------------------------------------------------------------------------

def build_live_report(admin_api_key: str, period: str, group_by: list[str]) -> OpenAICostReport:
    period_start, period_end = month_bounds(period)
    days_in_period = max((period_end - period_start).days, 1)
    # 180 days is this endpoint's documented max window per this PoC's research (see module
    # docstring); a single calendar month is always well under that, so no multi-window chunking
    # is needed here -- only page-cursor pagination within the one window.
    client = OpenAICostsClient(admin_api_key)
    buckets = client.get_cost_buckets(
        start_time=unix_ts(period_start),
        end_time=unix_ts(period_end),
        group_by=group_by,
        limit=min(180, days_in_period),
    )
    total, breakdown = parse_cost_buckets(buckets, group_by)
    return OpenAICostReport(
        period=period,
        period_start=_iso(period_start),
        period_end=_iso(period_end),
        mock=False,
        group_by=group_by,
        total_usd=total,
        breakdown=breakdown,
        bucket_count=len(buckets),
    )


# --------------------------------------------------------------------------
# Mock report -- entirely synthetic, zero network calls. Flavored with
# model names this org's other code references (gpt-5.5, gpt-5.4-mini,
# gpt-5.4-nano) purely for illustration; the actual $ amounts here are made
# up and clearly labeled as such throughout.
# --------------------------------------------------------------------------

MOCK_MODELS = ["gpt-5.5", "gpt-5.4-mini", "gpt-5.4-nano"]
MOCK_PROJECT_ID = "proj_mock_sonic"

_MOCK_DAILY_RATE_USD = {
    "gpt-5.5": 42.10,
    "gpt-5.4-mini": 6.35,
    "gpt-5.4-nano": 0.85,
}


def build_mock_report(period: str, group_by: list[str]) -> OpenAICostReport:
    period_start, period_end = month_bounds(period)
    days_in_period = max((period_end - period_start).days, 1)

    buckets: list[dict] = []
    for d in range(days_in_period):
        day_start = period_start + timedelta(days=d)
        day_end = day_start + timedelta(days=1)
        results = []
        for i, model in enumerate(MOCK_MODELS):
            # Deterministic day-to-day variation so the mock doesn't look artificially flat.
            wobble = 1.0 + 0.15 * (((d + i) % 5) - 2) / 2.0
            value = round(_MOCK_DAILY_RATE_USD[model] * wobble, 4)
            result: dict = {"object": "organization.costs.result", "amount": {"value": value, "currency": "usd"}}
            if "line_item" in group_by:
                result["line_item"] = model
            if "project_id" in group_by:
                result["project_id"] = MOCK_PROJECT_ID
            for extra in group_by:
                if extra not in ("line_item", "project_id"):
                    result[extra] = f"mock_{extra}"
            results.append(result)
        buckets.append(
            {
                "object": "bucket",
                "start_time": unix_ts(day_start),
                "end_time": unix_ts(day_end),
                "results": results,
            }
        )

    total, breakdown = parse_cost_buckets(buckets, group_by)
    return OpenAICostReport(
        period=period,
        period_start=_iso(period_start),
        period_end=_iso(period_end),
        mock=True,
        group_by=group_by,
        total_usd=total,
        breakdown=breakdown,
        bucket_count=len(buckets),
    )


# --------------------------------------------------------------------------
# Rendering
# --------------------------------------------------------------------------

def render_human(report: OpenAICostReport) -> str:
    tag = "  [MOCK DATA]" if report.mock else "  [API]"
    group_label = ", ".join(report.group_by) if report.group_by else "(ungrouped)"
    out = [
        f"\nOpenAI organization cost -- {report.period} ({report.period_start} to {report.period_end}){tag}",
        "=" * 78,
        f"  Grouped by: {group_label}   ({report.bucket_count} daily bucket(s) returned)",
        "-" * 78,
    ]
    if not report.breakdown:
        out.append("  No cost buckets/results returned for this period.")
    for b in report.breakdown:
        out.append(b.render())
    out.append("-" * 78)
    out.append(f"  TOTAL{'':<48} ${report.total_usd:>14,.4f} USD")
    out.append("=" * 78)

    if report.mock:
        out.append(
            "\nAll figures above are synthetic (--mock), flavored with gpt-5.5/gpt-5.4-mini/gpt-5.4-nano "
            "model names for illustration only. No real OpenAI data was read and zero network calls were made."
        )
    else:
        out.append(
            "\n[API] = OpenAI's own authoritative billed dollar figure from the real Organization Costs API -- "
            "not an estimate computed by this script (contrast poc_azure_cost_usage.py, which must estimate via "
            "Retail Prices because Azure Cost Management is confirmed dead for that subscription)."
        )
        if report.bucket_count == 0:
            out.append(
                "\nNOTE: the API returned ZERO daily buckets for this entire period. That can mean genuinely "
                "zero recorded cost activity, but it can also indicate a malformed request (see this script's "
                "docstring verification caveat) -- sanity-check the period/credentials before trusting a $0.00 "
                "here."
            )
        elif report.total_usd == 0.0:
            out.append(
                "\nNOTE: total is $0.00 with real bucket data present (bucket_count > 0) -- this is a genuine "
                "measured zero from the API, not a silent/missing-data stub."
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
    parser.add_argument(
        "--group-by",
        action="append",
        default=None,
        help="Group-by dimension, repeatable (e.g. --group-by line_item --group-by project_id). Default: "
        "line_item. project_id and line_item are confirmed-supported per this PoC's research; api_key_id is "
        "accepted here but its support on this specific endpoint is UNCONFIRMED -- see module docstring.",
    )
    args = parser.parse_args()

    period = args.period or default_period()
    if not PERIOD_RE.match(period):
        sys.exit(f"--period must look like YYYY-MM, got: {period!r}")

    group_by = args.group_by or ["line_item"]

    if args.mock:
        report = build_mock_report(period, group_by)
    else:
        admin_key = os.environ.get("OPENAI_ADMIN_API_KEY")
        if not admin_key:
            sys.exit(
                "OPENAI_ADMIN_API_KEY is not set.\n\n"
                "This script needs an org-level Admin API key to call OpenAI's Organization Costs API -- a "
                "regular project API key (the OPENAI_API_KEY-style key used elsewhere in this org, e.g. "
                "sonic-be's chat completions) CANNOT call this endpoint and will fail with a 401/403 even if "
                "you set it here; it is a different credential, not just a different scope on the same key.\n\n"
                "To get one: you must hold the Org Owner role, then go to platform.openai.com -> Settings -> "
                "Organization -> Admin keys (platform.openai.com/settings/organization/admin-keys) and create a "
                "new Admin key. Put it in .env as OPENAI_ADMIN_API_KEY=... (see .env.example) or export it as an "
                "environment variable, or pass --mock to run against synthetic data instead."
            )

        try:
            import requests  # noqa: F401
        except ImportError:
            sys.exit(
                "Live mode needs the 'requests' package. Run: pip install requests\n"
                "(--mock mode needs nothing beyond the standard library.)"
            )

        try:
            report = build_live_report(admin_key, period, group_by)
        except OpenAICostError as e:
            sys.exit(f"\n{e}\n")
        except Exception as e:  # anything unforeseen (network error, bad JSON, ...) -- still not zero
            sys.exit(f"\nUnexpected failure querying OpenAI's Costs API: {type(e).__name__}: {e}\n")

    if args.json:
        print(json.dumps(report.to_dict(), indent=2))
    else:
        print(render_human(report))


if __name__ == "__main__":
    main()
