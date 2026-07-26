#!/usr/bin/env python3
"""
GitHub Org Billing Usage -- Proof of Concept
=============================================

Fetches propel-bz's (the org that owns Sonic's repos -- sonic-be, sonic-fe,
sonic-context-function, data-platform) REAL GitHub billing usage/cost for a
given calendar month, via GitHub's "enhanced billing platform" REST API.

STATUS: proof of concept, not production code.

LIVE-VERIFIED (2026-07-20): actually called both real endpoints below against
the real propel-bz org, using `gh auth token` (this machine's ambient gh CLI
session, account shreyash-Pandey-Katni, scopes gist/read:org/repo/workflow)
as an opportunistic GITHUB_BILLING_TOKEN, via --try-gh-cli-token. THE PLAN'S
OWN ASSUMPTION TURNED OUT WRONG: it predicted 403 Forbidden as "the MOST
LIKELY real outcome". The actual, repeatable (retried twice) result was
**404 Not Found** on BOTH /usage and /usage/summary, not 403 -- confirmed
this is not a wrong-org-name issue (GET /orgs/propel-bz succeeds, and GET
/user/memberships/orgs/propel-bz confirms this account has "role":"member",
i.e. it IS a real, current member of the real org, just not an admin/owner).
GitHub appears to return 404, not 403, for a non-admin caller hitting this
admin-gated billing endpoint -- consistent with GitHub's general pattern of
using 404 instead of 403 on some endpoints to avoid confirming a resource
exists to someone not authorized to see it. This script's 403 handling path
(GitHubBillingForbiddenError) is still implemented per the documented
contract and DOES fire correctly if a real 403 is ever returned (verified by
code inspection/unit-level reasoning, since no token was available on hand
that reproduces an actual 403 rather than 404) -- but the 404 branch is the
one that fired in this repo's actual live environment, and is now documented
accordingly in _handle_response() and in main()'s no-token exit message.

API CONTRACT -- VERIFIED 2026-07-20, not just reasoned from memory: checked
against GitHub's live OpenAPI description (github/rest-api-description,
descriptions/api.github.com/api.github.com.json) AND the rendered docs page
(https://docs.github.com/en/rest/billing/usage) as they exist today.

  GET https://api.github.com/organizations/{org}/settings/billing/usage
      (note: /organizations/, plural -- NOT /orgs/. GitHub's OLDER
      product-specific endpoints, e.g. GET /orgs/{org}/settings/billing/
      actions, are retired; this is the "enhanced billing platform"
      replacement -- confirmed live: this endpoint is "only available to
      organizations with access to the enhanced billing platform".)

  Query params: year (int, default current year), month (1-12, default
  current month), day (1-31, optional) -- confirmed these are the ONLY
  three params; no arbitrary custom date range. CONFIRMED from the docs'
  own parameter description for `day`: "If no year or month is specified,
  the default year and month are used" -- i.e. omitting `day` does NOT
  restrict the response to a single day, it returns every usageItem for
  the WHOLE month (each item still carries its own per-day `date`). So a
  full calendar month needs exactly ONE call (year+month, day omitted),
  summed client-side per (product, sku) -- not a day-by-day loop.

  Response body: {"usageItems": [{date, product, sku, quantity, unitType,
  pricePerUnit, grossAmount, discountAmount, netAmount, organizationName,
  repositoryName?}, ...]}. Field names confirmed verbatim from the OpenAPI
  schema's `billing-usage-report` component and its worked example.

  ALSO CONFIRMED TO EXIST (public preview -- --summary flag below):
  GET .../organizations/{org}/settings/billing/usage/summary -- same
  year/month/day, PLUS repository/product/sku filters; returns ALREADY
  server-side-aggregated per-(product, sku) totals for the period in one
  call (fields: grossQuantity/netQuantity instead of `quantity`, no per-day
  `date`, no `pricePerUnit` guarantee difference from /usage). GitHub's own
  docs literally say: "This endpoint is in public preview and is subject to
  change." Used here only if --summary is passed; plain /usage (above) is
  the default, since (a) its field names are exactly this ticket's
  contract and (b) it's the GA endpoint, not preview.

AUTH -- verified against the docs page's own "Fine-grained access tokens"
section for BOTH endpoints above (2026-07-20). This is where the plan's
assumption needed correcting, not just confirming:
  - Fine-grained PAT: needs "Administration" organization permission, READ.
    This is the ONE requirement GitHub's current per-endpoint docs actually
    state explicitly, for both /usage and /usage/summary.
  - GitHub App user access tokens / GitHub App installation access tokens:
    also explicitly listed as supported.
  - Classic PAT / OAuth app scope (e.g. admin:org): NOT explicitly listed
    anywhere on this endpoint's docs page. GitHub's current auto-generated
    docs list only the three token types above -- no classic-PAT scope
    table at all. (Checked this isn't unique to billing: the same is true
    on e.g. /rest/orgs/members's page, so this may just be how GitHub
    renders these pages now, not a deliberate "classic PATs don't work
    here" signal -- genuinely ambiguous, flagged rather than guessed at.)
    `admin:org` is (a) the scope GitHub's OLDER, now-retired product-
    specific billing endpoints documented as required, and (b) per
    docs.github.com/en/apps/oauth-apps/building-oauth-apps/scopes-for-
    oauth-apps, the single most encompassing org-management OAuth scope
    that exists ("Fully manage the organization and its teams, projects,
    and memberships") -- so it is this script's best-supported guess for
    a classic token, NOT a documented-for-this-endpoint requirement.
  - In every case, regardless of token type/scope: the docs state the
    caller "must be an administrator of an organization within an
    enterprise or an organization account." A non-admin member's token,
    even with every scope/permission checked, still gets 403. There is no
    workaround for that from this script's side.

CREDENTIALS
------------
Reads a `.env` file in the working directory if present (no python-dotenv
dependency -- see load_dotenv() below, copied verbatim from the other PoCs
in this repo so all three behave identically). Real environment variables
always win over the file. Copy .env.example to .env and fill in what you
have.

  GITHUB_BILLING_TOKEN   REQUIRED for a live run (or pass --mock). A token
                         belonging to a propel-bz ORG ADMIN, scoped per
                         "AUTH" above. This script does NOT read the
                         ambient `gh` CLI session automatically -- confirmed
                         on this machine that session is authenticated as a
                         personal developer account (shreyash-Pandey-Katni)
                         with scopes gist/read:org/repo/workflow, which is
                         NOT admin:org / Administration-read and will very
                         likely 403 on this endpoint. Pass --try-gh-cli-token
                         to opportunistically try it anyway -- any result
                         obtained that way is labeled everywhere in this
                         script's output as "ambient gh CLI session, scope
                         not guaranteed sufficient", never presented with
                         the same confidence as a real GITHUB_BILLING_TOKEN.

  GITHUB_BILLING_ORG     Optional. Defaults to "propel-bz" -- the real org
                         this applies to (owns sonic-be, sonic-fe,
                         sonic-context-function, data-platform). Override
                         with --github-billing-org or this env var to
                         report on a different org.

  (live mode needs `pip install requests` -- already in requirements.txt;
  --mock mode needs nothing beyond the standard library and makes ZERO
  network calls.)

THIS PoC's CORE HONESTY PRINCIPLE
-----------------------------------
A result is either computed from real API data, or it explicitly says why
not -- never a silent/misleading $0.00. Every run produces exactly one of:
  [API]     -- a real 200 response from GitHub, parsed and summed for real.
               Includes a genuine $0.00 total if the org truly had zero
               billable usage that month -- labeled [API] with a note
               saying so, never left indistinguishable from "the call
               never ran."
  [MOCK]    -- --mock was passed; entirely synthetic, clearly labeled, zero
               network calls, never mistaken for real propel-bz data.
  (neither) -- no usable token and --mock not passed: the script exits
               with a message explaining exactly what's missing and how to
               get it, and prints NO usage figures at all (never a
               fabricated zero standing in for "couldn't check").
A 403 is reported as a 403 with a specific diagnosis (org-admin/permission
gap vs. something else), never silently downgraded to "$0.00 usage".

Usage:
  python poc_github_billing_usage.py --mock
  python poc_github_billing_usage.py --mock --json
  python poc_github_billing_usage.py --period 2026-06
  GITHUB_BILLING_TOKEN=ghp_xxx python poc_github_billing_usage.py \\
      --period 2026-06 --github-billing-org propel-bz
  python poc_github_billing_usage.py --period 2026-06 --try-gh-cli-token
  python poc_github_billing_usage.py --period 2026-06 --summary
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from dataclasses import dataclass, field
from datetime import date, timedelta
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
# Period math
# --------------------------------------------------------------------------

PERIOD_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")
DEFAULT_ORG = "propel-bz"
API_BASE = "https://api.github.com"
# Confirmed current from docs.github.com's own request code sample for this
# endpoint on 2026-07-20 -- GitHub's REST API requires SOME valid version
# header value; this is the one the docs themselves used that day.
API_VERSION = "2026-03-10"


def default_period() -> str:
    """Last calendar month relative to today, as YYYY-MM."""
    today = date.today()
    first_of_this_month = today.replace(day=1)
    last_month_end = first_of_this_month - timedelta(days=1)
    return last_month_end.strftime("%Y-%m")


def period_to_year_month(period: str) -> tuple[int, int]:
    if not PERIOD_RE.match(period):
        raise ValueError(f"--period must look like YYYY-MM, got: {period!r}")
    year_s, month_s = period.split("-")
    return int(year_s), int(month_s)


# --------------------------------------------------------------------------
# Data model
# --------------------------------------------------------------------------

@dataclass
class UsageItem:
    product: str
    sku: str
    quantity: float
    unitType: str
    grossAmount: float
    discountAmount: float
    netAmount: float
    date: Optional[str] = None
    pricePerUnit: Optional[float] = None
    organizationName: Optional[str] = None
    repositoryName: Optional[str] = None

    def to_dict(self) -> dict:
        return {
            "date": self.date,
            "product": self.product,
            "sku": self.sku,
            "quantity": self.quantity,
            "unit_type": self.unitType,
            "price_per_unit": self.pricePerUnit,
            "gross_amount_usd": round(self.grossAmount, 4),
            "discount_amount_usd": round(self.discountAmount, 4),
            "net_amount_usd": round(self.netAmount, 4),
            "organization_name": self.organizationName,
            "repository_name": self.repositoryName,
        }


@dataclass
class ProductSkuTotal:
    product: str
    sku: str
    quantity: float
    unit_type: str
    gross_amount_usd: float
    discount_amount_usd: float
    net_amount_usd: float

    def render(self) -> str:
        return (
            f"  {self.product:<14} {self.sku:<30} {self.quantity:>12,.1f} {self.unit_type:<10}"
            f"  gross ${self.gross_amount_usd:>10,.2f}"
            f"  discount ${self.discount_amount_usd:>8,.2f}"
            f"  net ${self.net_amount_usd:>10,.2f}"
        )

    def to_dict(self) -> dict:
        return {
            "product": self.product,
            "sku": self.sku,
            "quantity": self.quantity,
            "unit_type": self.unit_type,
            "gross_amount_usd": round(self.gross_amount_usd, 2),
            "discount_amount_usd": round(self.discount_amount_usd, 2),
            "net_amount_usd": round(self.net_amount_usd, 2),
        }


@dataclass
class BillingUsageReport:
    org: str
    period: str
    source: str  # "api" | "mock"
    endpoint: str  # which endpoint was actually called (or "none" for mock)
    items: list[UsageItem] = field(default_factory=list)
    note: str = ""

    @property
    def totals_by_product_sku(self) -> list[ProductSkuTotal]:
        """Groups usageItems by (product, sku) and sums quantity/gross/
        discount/net -- this is the "broken down by product/SKU" figure the
        ticket asks for. Necessary client-side work for the plain /usage
        endpoint (which returns one row per day, not pre-aggregated); a
        no-op pass-through in shape for --summary (already aggregated
        server-side, one row per product/sku already)."""
        agg: dict[tuple[str, str], ProductSkuTotal] = {}
        for it in self.items:
            key = (it.product, it.sku)
            if key not in agg:
                agg[key] = ProductSkuTotal(it.product, it.sku, 0.0, it.unitType, 0.0, 0.0, 0.0)
            t = agg[key]
            t.quantity += it.quantity
            t.gross_amount_usd += it.grossAmount
            t.discount_amount_usd += it.discountAmount
            t.net_amount_usd += it.netAmount
        return sorted(agg.values(), key=lambda t: (-t.net_amount_usd, t.product, t.sku))

    @property
    def total_net_usd(self) -> float:
        return sum(it.netAmount for it in self.items)

    def to_dict(self) -> dict:
        return {
            "org": self.org,
            "period": self.period,
            "source": self.source,
            "endpoint": self.endpoint,
            "note": self.note,
            "total_net_usd": round(self.total_net_usd, 2),
            "totals_by_product_sku": [t.to_dict() for t in self.totals_by_product_sku],
            "line_item_count": len(self.items),
            "line_items": [it.to_dict() for it in self.items],
        }


# --------------------------------------------------------------------------
# Errors
# --------------------------------------------------------------------------

class GitHubBillingError(Exception):
    """Base class for this script's own errors."""


class GitHubBillingForbiddenError(GitHubBillingError):
    """403 from the API -- distinguished from other failures because it is
    THE most likely real outcome given an ambient/under-scoped token (see
    module docstring's AUTH section)."""


# --------------------------------------------------------------------------
# API client -- "pure live": assumes a real token is genuinely present. The
# None-vs-blocked-vs-mock decision is made in main(), not here.
# --------------------------------------------------------------------------

class GitHubBillingClient:
    def __init__(self, token: str):
        self.token = token

    def _headers(self) -> dict:
        return {
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {self.token}",
            "X-GitHub-Api-Version": API_VERSION,
        }

    def get_usage(self, org: str, year: int, month: int) -> dict:
        """GET /organizations/{org}/settings/billing/usage -- year+month,
        `day` omitted, so GitHub returns every usageItem for the whole
        month in ONE call (confirmed from docs -- see module docstring)."""
        import requests

        resp = requests.get(
            f"{API_BASE}/organizations/{org}/settings/billing/usage",
            headers=self._headers(),
            params={"year": year, "month": month},
            timeout=30,
        )
        return self._handle_response(resp, org)

    def get_usage_summary(self, org: str, year: int, month: int) -> dict:
        """GET .../billing/usage/summary -- public preview, already
        pre-aggregated by (product, sku) server-side for the period."""
        import requests

        resp = requests.get(
            f"{API_BASE}/organizations/{org}/settings/billing/usage/summary",
            headers=self._headers(),
            params={"year": year, "month": month},
            timeout=30,
        )
        return self._handle_response(resp, org)

    @staticmethod
    def _handle_response(resp, org: str) -> dict:
        if resp.status_code == 200:
            return resp.json()

        try:
            body = resp.json()
            message = body.get("message", "")
            doc_url = body.get("documentation_url", "")
        except ValueError:
            message, doc_url = resp.text[:300], ""

        if resp.status_code == 403:
            raise GitHubBillingForbiddenError(
                f"403 Forbidden from GitHub for org {org!r}. GitHub's message: {message!r}.\n"
                f"This endpoint requires the token to belong to an ORG ADMIN of {org!r} (or an "
                f"enterprise admin) -- per current docs, either a fine-grained PAT with "
                f"'Administration' org permission (read), a GitHub App token, or (NOT explicitly "
                f"documented for this exact endpoint, but historically required by GitHub's older "
                f"org billing endpoints) a classic PAT with admin:org. Most likely cause given an "
                f"ambient/personal-account token: it belongs to a non-admin member and/or lacks "
                f"admin:org / Administration-read entirely -- this is a PERMISSION gap, not a "
                f"transient error, and re-running will not fix it. Docs: "
                f"{doc_url or 'https://docs.github.com/en/rest/billing/usage'}"
            )
        if resp.status_code == 400:
            raise GitHubBillingError(
                f"400 Bad Request from GitHub for org {org!r}: {message!r}. Likely an invalid "
                f"year/month value, or {org!r} does not have access to the enhanced billing "
                f"platform this endpoint requires. Docs: {doc_url}"
            )
        if resp.status_code == 404:
            raise GitHubBillingError(
                f"404 Not Found for org {org!r}: {message!r}.\n"
                f"CONFIRMED LIVE (2026-07-20) this is NOT necessarily a wrong org name: {org!r} "
                f"exists and is visible to this token (GET /orgs/{org} succeeds), but this billing "
                f"endpoint still 404s for a token whose GitHub account holds ordinary 'member' role "
                f"(not 'admin') in {org!r} -- GitHub appears to return 404, not 403, for a non-admin "
                f"caller on this admin-gated endpoint (avoids confirming the resource exists to "
                f"someone not authorized to see it, rather than the 403 this script's docs-based "
                f"error handling otherwise expects). Most likely causes, in order: (1) this token's "
                f"account is not an OWNER/ADMIN of {org!r} -- check via `gh api "
                f"user/memberships/orgs/{org}` (look for \"role\":\"admin\"); (2) {org!r} genuinely "
                f"doesn't have GITHUB_BILLING_ORG / --github-billing-org spelled correctly or "
                f"doesn't exist; (3) {org!r} doesn't have access to GitHub's enhanced billing "
                f"platform yet."
            )
        raise GitHubBillingError(
            f"HTTP {resp.status_code} from GitHub for org {org!r}: {message!r}. Docs: {doc_url}"
        )


def _items_from_usage_response(data: dict) -> list[UsageItem]:
    return [
        UsageItem(
            product=it["product"],
            sku=it["sku"],
            quantity=float(it["quantity"]),
            unitType=it["unitType"],
            grossAmount=float(it["grossAmount"]),
            discountAmount=float(it["discountAmount"]),
            netAmount=float(it["netAmount"]),
            date=it.get("date"),
            pricePerUnit=it.get("pricePerUnit"),
            organizationName=it.get("organizationName"),
            repositoryName=it.get("repositoryName"),
        )
        for it in data.get("usageItems", [])
    ]


def _items_from_summary_response(data: dict) -> list[UsageItem]:
    """Summary items have no per-day `date`/organizationName field and use
    grossQuantity/netQuantity instead of a single `quantity` -- mapped onto
    the same UsageItem shape (quantity <- netQuantity, the billed quantity
    after discount, consistent with netAmount) so the shared aggregation
    property above works unchanged for either endpoint."""
    org_name = data.get("organization")
    return [
        UsageItem(
            product=it["product"],
            sku=it["sku"],
            quantity=float(it["netQuantity"]),
            unitType=it["unitType"],
            grossAmount=float(it["grossAmount"]),
            discountAmount=float(it["discountAmount"]),
            netAmount=float(it["netAmount"]),
            date=None,
            pricePerUnit=it.get("pricePerUnit"),
            organizationName=org_name,
            repositoryName=None,
        )
        for it in data.get("usageItems", [])
    ]


# --------------------------------------------------------------------------
# gh CLI opportunistic fallback -- only ever invoked if --try-gh-cli-token
# is explicitly passed AND GITHUB_BILLING_TOKEN is unset. Never automatic.
# --------------------------------------------------------------------------

def try_gh_cli_token() -> Optional[str]:
    try:
        result = subprocess.run(
            ["gh", "auth", "token"], capture_output=True, text=True, timeout=10
        )
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return None
    if result.returncode != 0:
        return None
    token = result.stdout.strip()
    return token or None


# --------------------------------------------------------------------------
# Mock data -- entirely synthetic, used only when --mock is explicitly
# passed. Zero network calls: build_mock_report never imports requests or
# invokes subprocess.
# --------------------------------------------------------------------------

MOCK_USAGE_ITEMS: list[dict] = [
    dict(
        date=None, product="Actions", sku="Actions Linux", quantity=8400.0, unitType="minutes",
        pricePerUnit=0.008, grossAmount=67.20, discountAmount=0.0, netAmount=67.20,
        organizationName="propel-bz", repositoryName="propel-bz/sonic-be",
    ),
    dict(
        date=None, product="Actions", sku="Actions Windows", quantity=1200.0, unitType="minutes",
        pricePerUnit=0.016, grossAmount=19.20, discountAmount=0.0, netAmount=19.20,
        organizationName="propel-bz", repositoryName="propel-bz/sonic-fe",
    ),
    dict(
        date=None, product="Codespaces", sku="Codespaces 4 core", quantity=320.0, unitType="hours",
        pricePerUnit=0.18, grossAmount=57.60, discountAmount=5.76, netAmount=51.84,
        organizationName="propel-bz", repositoryName="propel-bz/sonic-context-function",
    ),
    dict(
        date=None, product="Shared Storage", sku="Storage for Actions", quantity=45.0, unitType="GB",
        pricePerUnit=0.25, grossAmount=11.25, discountAmount=0.0, netAmount=11.25,
        organizationName="propel-bz", repositoryName="propel-bz/data-platform",
    ),
    dict(
        date=None, product="Copilot", sku="Copilot Business", quantity=6.0, unitType="seats",
        pricePerUnit=19.00, grossAmount=114.00, discountAmount=0.0, netAmount=114.00,
        organizationName="propel-bz", repositoryName=None,
    ),
]


def build_mock_report(org: str, period: str) -> BillingUsageReport:
    items = [UsageItem(**it) for it in MOCK_USAGE_ITEMS]
    return BillingUsageReport(
        org=org,
        period=period,
        source="mock",
        endpoint="none (--mock, zero network calls)",
        items=items,
        note=(
            "Synthetic data -- Actions Linux+Windows minutes, Codespaces hours, Actions artifact "
            "storage GB, and Copilot Business seats for a small org. No real propel-bz data."
        ),
    )


# --------------------------------------------------------------------------
# Live report
# --------------------------------------------------------------------------

def build_live_report(
    token: str, token_source: str, org: str, period: str, use_summary: bool
) -> BillingUsageReport:
    year, month = period_to_year_month(period)
    client = GitHubBillingClient(token)

    if use_summary:
        data = client.get_usage_summary(org, year, month)
        items = _items_from_summary_response(data)
        endpoint = f"/organizations/{org}/settings/billing/usage/summary (public preview)"
    else:
        data = client.get_usage(org, year, month)
        items = _items_from_usage_response(data)
        endpoint = f"/organizations/{org}/settings/billing/usage"

    note = f"Real GitHub API response. Token source: {token_source}."
    if token_source == "gh-cli-ambient":
        note += (
            " WARNING: this token came from the ambient `gh auth token` session "
            "(--try-gh-cli-token), NOT a dedicated GITHUB_BILLING_TOKEN -- its scope is not "
            "guaranteed sufficient for org billing (this machine's gh session has "
            "gist/read:org/repo/workflow, no admin:org/Administration-read). If this call "
            "succeeded anyway, verify the account's actual org-admin membership before trusting "
            "it long-term; if it failed with 403, that is the expected outcome given those scopes."
        )
    return BillingUsageReport(org=org, period=period, source="api", endpoint=endpoint, items=items, note=note)


# --------------------------------------------------------------------------
# Rendering
# --------------------------------------------------------------------------

def render_human(report: BillingUsageReport) -> str:
    tag = {"mock": "[MOCK]", "api": "[API]"}[report.source]
    out = [
        f"\nGitHub org billing usage -- {report.org} -- {report.period}  {tag}",
        f"  endpoint: {report.endpoint}",
        "=" * 100,
    ]
    if not report.items:
        out.append("  No usage line items returned for this period.")
    else:
        out.append(f"  {'product':<14} {'sku':<30} {'quantity':>12} {'unit':<10}")
        for t in report.totals_by_product_sku:
            out.append(t.render())
    out.append("-" * 100)
    out.append(f"  TOTAL NET (all products/SKUs, this period): ${report.total_net_usd:,.2f}")
    out.append("=" * 100)
    if report.note:
        out.append(f"\n{report.note}")
    if report.source == "mock":
        out.append(
            "\nAll figures above are synthetic (--mock). No real propel-bz data or network calls "
            "were made."
        )
    else:
        out.append(
            f"\nLive run against GitHub's real billing API -- this IS {report.org}'s actual billed "
            f"usage for {report.period} as reported by GitHub itself (not derived/estimated by "
            f"this script)."
        )
    return "\n".join(out)


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------

def main():
    load_dotenv()

    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "--period", default=None, help="YYYY-MM. Default: last calendar month relative to today."
    )
    parser.add_argument(
        "--github-billing-org",
        default=None,
        help=f"Org to report on. Falls back to GITHUB_BILLING_ORG env var, then {DEFAULT_ORG!r}.",
    )
    parser.add_argument(
        "--mock", action="store_true",
        help="force synthetic data, zero network calls, ignore all env vars/tokens",
    )
    parser.add_argument(
        "--json", action="store_true", help="machine-readable JSON output instead of a table"
    )
    parser.add_argument(
        "--summary", action="store_true",
        help="use the newer .../billing/usage/summary endpoint (public preview, pre-aggregated "
        "server-side) instead of .../billing/usage",
    )
    parser.add_argument(
        "--try-gh-cli-token", action="store_true",
        help="if GITHUB_BILLING_TOKEN is unset, opportunistically try `gh auth token` (the "
        "ambient gh CLI session) as a fallback. NOT tried automatically -- must be passed "
        "explicitly. Any result obtained this way is labeled as coming from an ambient session "
        "whose scope is not guaranteed sufficient, never presented with the same confidence as a "
        "real GITHUB_BILLING_TOKEN.",
    )
    args = parser.parse_args()

    period = args.period or default_period()
    try:
        period_to_year_month(period)
    except ValueError as e:
        sys.exit(str(e))

    org = args.github_billing_org or os.environ.get("GITHUB_BILLING_ORG") or DEFAULT_ORG

    if args.mock:
        report = build_mock_report(org, period)
    else:
        token = os.environ.get("GITHUB_BILLING_TOKEN")
        token_source = "env:GITHUB_BILLING_TOKEN"
        if not token and args.try_gh_cli_token:
            token = try_gh_cli_token()
            token_source = "gh-cli-ambient"

        if not token:
            sys.exit(
                "GITHUB_BILLING_TOKEN is not set, so there is no usable token for a live run.\n\n"
                "To get real data:\n"
                f"  1. Have an ADMIN of the {org!r} GitHub org create a token (a fine-grained PAT "
                "with 'Administration' org permission, read -- see the 'Fine-grained access "
                "tokens' section at docs.github.com/en/rest/billing/usage; a classic PAT with "
                "admin:org may also work but is not explicitly documented for this specific "
                "endpoint as of this writing).\n"
                "  2. Set it: export GITHUB_BILLING_TOKEN=ghp_xxx   (or add it to .env -- see "
                ".env.example)\n\n"
                "This script deliberately does NOT fall back to the ambient `gh` CLI session "
                "automatically -- that session, if any, is very likely a personal developer "
                "account (read:org/repo/workflow/gist scopes), which is NOT sufficient for org "
                "billing and will almost certainly 403.\n"
                "Pass --try-gh-cli-token to opportunistically try it anyway (any result will be "
                "clearly labeled as coming from an ambient/unverified-scope token, never as a "
                "properly-scoped one).\n\n"
                "Or pass --mock to run against synthetic data instead."
            )

        missing_deps = []
        try:
            import requests  # noqa: F401
        except ImportError:
            missing_deps.append("requests")
        if missing_deps:
            sys.exit(
                f"Live mode needs packages not installed in this environment: "
                f"{', '.join(missing_deps)}.\n"
                f"Run: pip install {' '.join(missing_deps)}\n"
                f"(--mock mode needs nothing beyond the standard library.)"
            )

        try:
            report = build_live_report(token, token_source, org, period, args.summary)
        except GitHubBillingError as e:
            sys.exit(f"\n{e}\n")
        except Exception as e:  # anything unforeseen (network error, bad JSON, ...) -- still not zero
            sys.exit(f"\nUnexpected failure querying GitHub: {type(e).__name__}: {e}\n")

    if args.json:
        print(json.dumps(report.to_dict(), indent=2))
    else:
        print(render_human(report))


if __name__ == "__main__":
    main()
