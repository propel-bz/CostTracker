#!/usr/bin/env python3
"""
Stripe Processing Fees -- Proof of Concept
============================================

Fetches Stripe's REAL processing fees charged to this account for a given
calendar month, via the Balance Transactions API, and sums them broken down
by `fee_details[].type` (e.g. `stripe_fee`, `application_fee`, `tax`,
`payment_method_passthrough_fee`, `withheld_tax`).

STATUS: proof of concept, not production code.

DORMANT / LEGACY INTEGRATION -- READ THIS FIRST
-------------------------------------------------
This is Stripe used as THIS ORG'S OWN payment processor for its customers
(revenue-side processing fees), NOT a SaaS subscription line item the way
Fathom/Notion/HubSpot are billed to this org as a vendor. That distinction
matters for where a number this script produces should ultimately be
plugged into the cost model.

An earlier code review of `sonic-be` found the `stripe` package listed as a
dependency, plus DB schema columns that imply a Stripe integration was
planned (`stripe_product_id` etc.) -- but NO actual `new Stripe(...)` client
instantiation anywhere in that codebase. In other words: as of that review,
this integration appears DORMANT or LEGACY, not actively processing
payments. This script is built anyway so it is ready to run the moment (if
ever) that changes -- but until someone confirms `sonic-be` is actually
calling Stripe, treat any real output from this script as "what Stripe
WOULD report if this account has processed anything," not confirmation that
Sonic's payment flow is live. Confirm with engineering before wiring this
into the cost dashboard as a real, recurring category.

THIS PoC's CORE HONESTY PRINCIPLE
-----------------------------------
A result is either computed from real data, or it explicitly says why not.
Never a silent $0.00 that looks like a real answer:

  - STRIPE_SECRET_KEY unset and --mock not passed -> the script refuses to
    run and says exactly what's missing. It never proceeds as if fees were
    zero.
  - HTTP 401 (bad/revoked/wrong-scope key) -> reported as an auth failure,
    explicitly NOT a confirmed zero. Fees could not be verified this period.
  - A real account with genuinely zero Balance Transactions in the period
    (API call(s) succeeded, `data` was empty on every page) -> reported as
    a real, computed $0.00, labeled `[API]`, distinguishable in both the
    text and --json output from the two failure cases above.

CREDENTIALS / LIVE MODE
------------------------
Reads a `.env` file in the working directory if present (no python-dotenv
dependency -- see load_dotenv() below, copied verbatim from
poc_org_cost_allocation.py / poc_azure_cost_usage.py so all three PoCs
behave identically). Real environment variables always win over the file.
Copy .env.example to .env and fill in what you have.

  STRIPE_SECRET_KEY   REQUIRED for any live run. No default -- refuses to
                      guess or silently treat fees as zero if this is unset.
                      Not yet present anywhere in this project (confirmed:
                      grepped .env, unset).

                      RECOMMENDED PRACTICE (per Stripe's own dashboard UI):
                      use a RESTRICTED key scoped to READ-ONLY access on
                      "Balance transaction sources" / "Balance transactions"
                      only -- not a full secret key, and definitely not a
                      key with write scopes. Create one under Developers ->
                      API keys -> Create restricted key in the Stripe
                      Dashboard.

  (live mode needs `pip install requests`, already a project dependency;
  --mock mode needs nothing beyond the standard library and makes ZERO
  network calls -- see build_mock_report()/MockTransport below.)

API CONTRACT (see "WHAT COULD NOT BE VERIFIED LIVE" below for caveats)
--------------------------------------------------------------------------
  Endpoint:    GET https://api.stripe.com/v1/balance_transactions
  Filter:      created[gte] / created[lte], both Unix timestamps, giving the
               UTC calendar-month boundaries for --period (lte is the last
               second of the month, so the window is a closed interval and
               a transaction landing exactly on a month boundary is counted
               exactly once, never double-counted across two runs).
  Pagination:  cursor-based. Request `limit` (this script uses 100, Stripe's
               documented max page size for this endpoint) and, on every
               request after the first, `starting_after=<id of the last
               object in the previous page>`. The response is a Stripe
               "list" object: `{"object": "list", "data": [...],
               "has_more": bool}`. Keep requesting while `has_more` is true.
               This is the standard cursor-pagination contract Stripe has
               used across essentially all of its list endpoints for years
               -- NOT something specific to Balance Transactions.
  Auth:        `Authorization: Bearer <STRIPE_SECRET_KEY>`. Stripe's API
               also accepts HTTP Basic auth with the secret key as username
               and an empty password (`-u sk_live_xxx:` in curl) -- the two
               are equivalent; this script uses Bearer because it needs no
               second, empty credential to construct.
  Fee fields:  each balance transaction has a `fee` field (integer, smallest
               currency unit -- e.g. cents for USD) and a `fee_details[]`
               array of `{amount, currency, type, description}`. This
               script sums `fee_details[].amount` broken down by `type`
               (not just the flat `fee` total) because the breakdown is the
               actually useful signal (how much is Stripe's own cut vs.
               tax vs. an application/Connect fee vs. a payment-method
               passthrough fee) -- and cross-checks that
               sum(fee_details[].amount) == fee per transaction, surfacing a
               mismatch rather than silently trusting one field over the
               other if they ever disagree.
  Currencies:  fee_details entries carry their own `currency`; a multi-
               currency account's fees are NOT blended into one number here
               -- totals are kept separate per currency (see
               ZERO_DECIMAL_CURRENCIES) specifically so this script never
               silently adds e.g. JPY fee amounts to a USD total under a
               single "$" label.

WHAT COULD NOT BE VERIFIED LIVE (read before trusting the auth/pagination
mechanics above against a real key)
--------------------------------------------------------------------------
This sandbox has NO outbound network access (confirmed: `curl
https://api.stripe.com/...` timed out / connection failed) and no
STRIPE_SECRET_KEY was available to test against regardless. Everything above
about the endpoint shape, filter names, pagination cursor mechanics, fee /
fee_details fields, and the Bearer-vs-Basic auth equivalence reflects
Stripe's long-stable, well-documented API conventions as of this script's
training-data knowledge -- it has NOT been re-confirmed against Stripe's
live docs or a live call in this session. Before this script is ever run
against a real key, someone with network access should sanity-check
https://docs.stripe.com/api/balance_transactions/list and
https://docs.stripe.com/api/authentication once. What COULD be checked in
this environment: the request-construction logic itself (headers, params,
the starting_after cursor loop, the has_more termination condition) was
exercised locally against a monkeypatched `requests.get` that returns
synthetic multi-page responses -- see the verification command in the
handoff notes -- which confirms the *shape* of the pagination loop is
internally correct, independent of whether Stripe's real endpoint still
matches this exact contract.

POSSIBLE FUTURE IMPROVEMENT: Reports / Report Runs API
--------------------------------------------------------------------------
Stripe also exposes `POST /v1/reporting/report_runs` (report_type e.g.
`balance.summary.1` / `balance_change_from_activity.itemized.3`), which
computes a period summary server-side and hands back a downloadable file
once the run finishes, instead of a client-side pagination loop. That would
be a cleaner approach for a full month with many thousands of transactions
(one create call + a poll loop for run status, vs. potentially dozens of
list pages) -- but it's asynchronous (report runs are not instant, must be
polled for `status: succeeded` before the result file is fetchable) and
introduces its own set of edge cases (run failures, expiring result URLs).
This PoC deliberately implements the simpler paginated Balance Transactions
approach instead; switching to Report Runs is flagged here as a candidate
follow-up if/when Stripe volume in this account is large enough that
pagination becomes slow or hits rate limits.

Usage:
  python poc_stripe_fees_usage.py --mock
  python poc_stripe_fees_usage.py --mock --json
  python poc_stripe_fees_usage.py --period 2026-06
  python poc_stripe_fees_usage.py --period 2026-06 --json
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from typing import Optional


# --------------------------------------------------------------------------
# .env loading -- minimal, dependency-free. Real env vars always win.
# Copied verbatim from poc_org_cost_allocation.py / poc_azure_cost_usage.py
# so all three PoCs behave identically; do not let this drift.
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


def default_period() -> str:
    """Last calendar month relative to today, as YYYY-MM."""
    today = date.today()
    first_of_this_month = today.replace(day=1)
    last_month_end = first_of_this_month - timedelta(days=1)
    return last_month_end.strftime("%Y-%m")


def month_bounds_unix(period: str) -> tuple[int, int]:
    """(created_gte, created_lte) as Unix timestamps for the UTC calendar
    month `period` (YYYY-MM) -- a closed interval: created_lte is the last
    second of the month (first instant of the following month, minus one
    second), so a transaction landing exactly at a month boundary is
    counted in exactly one month's run, never zero or two."""
    if not PERIOD_RE.match(period):
        raise ValueError(f"--period must look like YYYY-MM, got: {period!r}")
    year, month = (int(p) for p in period.split("-"))
    start = datetime(year, month, 1, tzinfo=timezone.utc)
    next_month = (
        datetime(year + 1, 1, 1, tzinfo=timezone.utc)
        if month == 12
        else datetime(year, month + 1, 1, tzinfo=timezone.utc)
    )
    end_inclusive = next_month - timedelta(seconds=1)
    return int(start.timestamp()), int(end_inclusive.timestamp())


# --------------------------------------------------------------------------
# Currency formatting -- Stripe's own documented "zero-decimal currency"
# list (amounts for these are NOT in a fractional smallest-unit -- e.g. JPY
# has no cents equivalent). Treating every currency as /100 would silently
# under-report these by 100x, which this script's honesty principle forbids.
# --------------------------------------------------------------------------

ZERO_DECIMAL_CURRENCIES = {
    "bif", "clp", "djf", "gnf", "jpy", "kmf", "krw", "mga", "pyg", "rwf",
    "ugx", "vnd", "vuv", "xaf", "xof", "xpf",
}


def format_amount(amount_minor: int, currency: str) -> str:
    currency = currency.lower()
    if currency in ZERO_DECIMAL_CURRENCIES:
        return f"{amount_minor:,} {currency.upper()}"
    return f"{amount_minor / 100:,.2f} {currency.upper()}"


def amount_major(amount_minor: int, currency: str) -> float:
    currency = currency.lower()
    divisor = 1 if currency in ZERO_DECIMAL_CURRENCIES else 100
    return amount_minor / divisor


# --------------------------------------------------------------------------
# Errors
# --------------------------------------------------------------------------

class StripeUsageError(Exception):
    """Base class for this script's own errors."""


class StripeAuthError(StripeUsageError):
    """The API rejected STRIPE_SECRET_KEY (HTTP 401). Distinct from a
    genuinely empty, successful result -- callers must never treat this the
    same as a confirmed $0.00."""


# --------------------------------------------------------------------------
# Data model
# --------------------------------------------------------------------------

@dataclass
class FeeTypeLine:
    fee_type: str
    currency: str
    amount_minor: int  # smallest currency unit, e.g. cents for USD

    @property
    def amount_major(self) -> float:
        return amount_major(self.amount_minor, self.currency)

    def to_dict(self) -> dict:
        return {
            "type": self.fee_type,
            "currency": self.currency.lower(),
            "amount_minor": self.amount_minor,
            "amount_major": round(self.amount_major, 2),
        }


@dataclass
class StripeFeesReport:
    period: str
    period_start_unix: int
    period_end_unix: int
    mock: bool
    transaction_count: int
    pages_fetched: int
    lines: list[FeeTypeLine] = field(default_factory=list)
    sanity_warning: Optional[str] = None  # set iff sum(fee) != sum(fee_details[].amount)

    @property
    def total_by_currency(self) -> dict[str, int]:
        totals: dict[str, int] = {}
        for l in self.lines:
            totals[l.currency.lower()] = totals.get(l.currency.lower(), 0) + l.amount_minor
        return totals

    def to_dict(self) -> dict:
        return {
            "period": self.period,
            "period_start_unix": self.period_start_unix,
            "period_end_unix": self.period_end_unix,
            "period_start_iso": datetime.fromtimestamp(self.period_start_unix, tz=timezone.utc).isoformat(),
            "period_end_iso": datetime.fromtimestamp(self.period_end_unix, tz=timezone.utc).isoformat(),
            "mock": self.mock,
            "source": "mock" if self.mock else "api",
            "transaction_count": self.transaction_count,
            "pages_fetched": self.pages_fetched,
            "lines": [l.to_dict() for l in self.lines],
            "total_by_currency": {
                cur: {"amount_minor": minor, "amount_major": round(amount_major(minor, cur), 2)}
                for cur, minor in self.total_by_currency.items()
            },
            "sanity_warning": self.sanity_warning,
        }


# --------------------------------------------------------------------------
# Balance Transactions client -- "pure live": assumes a genuinely present
# secret key. Fully paginates; never silently stops at page 1.
# --------------------------------------------------------------------------

BALANCE_TRANSACTIONS_URL = "https://api.stripe.com/v1/balance_transactions"
PAGE_LIMIT = 100  # Stripe's documented max page size for list endpoints


class BalanceTransactionsClient:
    def __init__(self, secret_key: str):
        self._secret_key = secret_key

    def list_all_in_range(self, created_gte: int, created_lte: int) -> tuple[list[dict], int]:
        """Fully paginates GET /v1/balance_transactions for created in
        [created_gte, created_lte] (both inclusive, Unix timestamps).
        Returns (all_transactions, pages_fetched).

        Raises StripeAuthError on HTTP 401 (bad/revoked/wrong-scope key).
        Raises StripeUsageError on any other non-2xx response.
        """
        import requests

        all_txns: list[dict] = []
        starting_after: Optional[str] = None
        pages = 0
        while True:
            params: dict = {
                "created[gte]": created_gte,
                "created[lte]": created_lte,
                "limit": PAGE_LIMIT,
            }
            if starting_after:
                params["starting_after"] = starting_after
            resp = requests.get(
                BALANCE_TRANSACTIONS_URL,
                headers={"Authorization": f"Bearer {self._secret_key}"},
                params=params,
                timeout=30,
            )
            pages += 1
            if resp.status_code == 401:
                raise StripeAuthError(
                    "Stripe rejected STRIPE_SECRET_KEY with HTTP 401 Unauthorized -- the key is "
                    "missing, revoked, or lacks permission to read Balance Transactions. Fees for "
                    "this period could NOT be verified -- this is NOT the same as a confirmed $0.00. "
                    "Check the key in the Stripe Dashboard (Developers -> API keys) and, if using a "
                    "restricted key, confirm it has read access to Balance Transactions."
                )
            if not resp.ok:
                raise StripeUsageError(
                    f"Stripe API returned HTTP {resp.status_code} on page {pages} of "
                    f"/v1/balance_transactions: {resp.text[:500]}"
                )
            data = resp.json()
            batch = data.get("data", [])
            all_txns.extend(batch)
            if not data.get("has_more") or not batch:
                break
            starting_after = batch[-1]["id"]
        return all_txns, pages


# --------------------------------------------------------------------------
# Aggregation -- shared by both the live and mock paths, so both are
# exercised through the exact same summing/cross-check logic.
# --------------------------------------------------------------------------

def aggregate_fee_lines(transactions: list[dict]) -> tuple[list[FeeTypeLine], Optional[str]]:
    """Sums fee_details[].amount by (type, currency) across every
    transaction. Also cross-checks sum(fee_details[].amount) against the
    transaction's own flat `fee` field per Stripe's documented invariant
    that the two should agree; a mismatch is surfaced as a sanity_warning
    string rather than silently trusting one field over the other."""
    totals: dict[tuple[str, str], int] = {}
    mismatches: list[str] = []

    for tx in transactions:
        details = tx.get("fee_details") or []
        detail_sum = 0
        for fd in details:
            fee_type = fd.get("type") or "unknown"
            currency = (fd.get("currency") or tx.get("currency") or "usd").lower()
            amt = int(fd.get("amount") or 0)
            totals[(fee_type, currency)] = totals.get((fee_type, currency), 0) + amt
            detail_sum += amt
        flat_fee = int(tx.get("fee") or 0)
        if flat_fee != detail_sum:
            mismatches.append(
                f"{tx.get('id', '(no id)')}: fee={flat_fee} vs sum(fee_details.amount)={detail_sum}"
            )

    lines = [
        FeeTypeLine(fee_type=t, currency=c, amount_minor=amt)
        for (t, c), amt in sorted(totals.items())
    ]
    warning = None
    if mismatches:
        shown = "; ".join(mismatches[:5])
        more = f" (+{len(mismatches) - 5} more)" if len(mismatches) > 5 else ""
        warning = (
            f"{len(mismatches)} transaction(s) where fee != sum(fee_details.amount): {shown}{more}. "
            f"Totals below are computed from fee_details (the breakdown), not the flat fee field."
        )
    return lines, warning


# --------------------------------------------------------------------------
# Mock data -- entirely synthetic, used only when --mock is explicitly
# passed. Realistic mix of stripe_fee / tax / application_fee /
# payment_method_passthrough_fee across a handful of small transactions.
# Makes ZERO network calls (no `requests` import anywhere on this path).
# --------------------------------------------------------------------------

def build_mock_transactions(period: str) -> list[dict]:
    start, end = month_bounds_unix(period)
    midpoint = start + (end - start) // 2

    return [
        {
            "id": "txn_mock_001", "object": "balance_transaction", "type": "charge",
            "amount": 5000, "currency": "usd", "fee": 175, "net": 4825,
            "created": start + 3_600,
            "fee_details": [
                {"amount": 145, "currency": "usd", "type": "stripe_fee", "description": "Stripe processing fee"},
                {"amount": 30, "currency": "usd", "type": "tax", "description": "Tax on Stripe fee"},
            ],
        },
        {
            "id": "txn_mock_002", "object": "balance_transaction", "type": "charge",
            "amount": 12000, "currency": "usd", "fee": 378, "net": 11622,
            "created": start + 90_000,
            "fee_details": [
                {"amount": 348, "currency": "usd", "type": "stripe_fee", "description": "Stripe processing fee"},
                {"amount": 30, "currency": "usd", "type": "tax", "description": "Tax on Stripe fee"},
            ],
        },
        {
            "id": "txn_mock_003", "object": "balance_transaction", "type": "charge",
            "amount": 25000, "currency": "usd", "fee": 825, "net": 24175,
            "created": midpoint,
            "fee_details": [
                {"amount": 745, "currency": "usd", "type": "stripe_fee", "description": "Stripe processing fee"},
                {"amount": 50, "currency": "usd", "type": "application_fee", "description": "Connect application fee"},
                {"amount": 30, "currency": "usd", "type": "tax", "description": "Tax on Stripe fee"},
            ],
        },
        {
            "id": "txn_mock_004", "object": "balance_transaction", "type": "charge",
            "amount": 3200, "currency": "usd", "fee": 148, "net": 3052,
            "created": midpoint + 200_000,
            "fee_details": [
                {"amount": 122, "currency": "usd", "type": "stripe_fee", "description": "Stripe processing fee"},
                {"amount": 16, "currency": "usd", "type": "payment_method_passthrough_fee", "description": "ACH passthrough fee"},
                {"amount": 10, "currency": "usd", "type": "tax", "description": "Tax on Stripe fee"},
            ],
        },
        {
            "id": "txn_mock_005", "object": "balance_transaction", "type": "payout",
            "amount": -45348, "currency": "usd", "fee": 0, "net": -45348,
            "created": end - 400_000,
            "fee_details": [],
        },
        {
            "id": "txn_mock_006", "object": "balance_transaction", "type": "charge",
            "amount": 8000, "currency": "usd", "fee": 262, "net": 7738,
            "created": end - 3_600,
            "fee_details": [
                {"amount": 232, "currency": "usd", "type": "stripe_fee", "description": "Stripe processing fee"},
                {"amount": 30, "currency": "usd", "type": "tax", "description": "Tax on Stripe fee"},
            ],
        },
    ]


def build_mock_report(period: str) -> StripeFeesReport:
    start, end = month_bounds_unix(period)
    transactions = build_mock_transactions(period)
    lines, warning = aggregate_fee_lines(transactions)
    return StripeFeesReport(
        period=period,
        period_start_unix=start,
        period_end_unix=end,
        mock=True,
        transaction_count=len(transactions),
        pages_fetched=1,
        lines=lines,
        sanity_warning=warning,
    )


# --------------------------------------------------------------------------
# Live report
# --------------------------------------------------------------------------

def build_live_report(period: str, secret_key: str) -> StripeFeesReport:
    created_gte, created_lte = month_bounds_unix(period)
    client = BalanceTransactionsClient(secret_key)
    transactions, pages = client.list_all_in_range(created_gte, created_lte)
    lines, warning = aggregate_fee_lines(transactions)
    return StripeFeesReport(
        period=period,
        period_start_unix=created_gte,
        period_end_unix=created_lte,
        mock=False,
        transaction_count=len(transactions),
        pages_fetched=pages,
        lines=lines,
        sanity_warning=warning,
    )


# --------------------------------------------------------------------------
# Rendering
# --------------------------------------------------------------------------

def render_human(report: StripeFeesReport) -> str:
    tag = "  [MOCK DATA]" if report.mock else "  [API]"
    start_iso = datetime.fromtimestamp(report.period_start_unix, tz=timezone.utc).strftime("%Y-%m-%d")
    end_iso = datetime.fromtimestamp(report.period_end_unix, tz=timezone.utc).strftime("%Y-%m-%d")

    out = [
        f"\nStripe processing fees -- {report.period} ({start_iso} to {end_iso}, UTC, inclusive){tag}",
        "=" * 78,
    ]
    if not report.lines:
        out.append(
            f"  No fee_details entries across {report.transaction_count} transaction(s) / "
            f"{report.pages_fetched} page(s) this period."
        )
        if report.transaction_count == 0:
            out.append(
                "  Confirmed-zero: the API call(s) succeeded and returned zero Balance Transactions "
                "for this period. This is a real measured result, not a fallback default."
                if not report.mock else "  (mock data)"
            )
    else:
        for l in report.lines:
            out.append(f"  {l.fee_type:<36} {format_amount(l.amount_minor, l.currency):>18}")

    out.append("-" * 78)
    for currency, minor in sorted(report.total_by_currency.items()):
        out.append(f"  TOTAL ({currency.upper()}):{' ' * 24}{format_amount(minor, currency):>18}")
    out.append(f"  Transactions scanned: {report.transaction_count}  (pages fetched: {report.pages_fetched})")
    if report.sanity_warning:
        out.append(f"  [warn] {report.sanity_warning}")
    out.append("=" * 78)

    if report.mock:
        out.append("\nAll figures above are synthetic (--mock). No real Stripe data was queried (zero network calls).")
    else:
        out.append(
            "\nLive run. Figures above are real Stripe Balance Transactions data, labeled [API]. See this "
            "script's module docstring (DORMANT / LEGACY INTEGRATION section) before treating this as a "
            "confirmed, actively-used revenue-processing category -- sonic-be was found with no actual "
            "Stripe client instantiation as of the last code review."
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
        secret_key = os.environ.get("STRIPE_SECRET_KEY")
        if not secret_key:
            sys.exit(
                "STRIPE_SECRET_KEY is not set. This is required for any live run -- without it, this "
                "script refuses to run rather than silently reporting $0.00 in fees.\n"
                "Either set it (e.g. in a .env file -- see .env.example; a RESTRICTED key scoped to "
                "read-only Balance Transactions access is the recommended practice) or pass --mock to "
                "run against synthetic data.\n"
                "Note: as of the last code review, no `new Stripe(...)` client instantiation was found "
                "anywhere in sonic-be -- this integration may be dormant. See this script's module "
                "docstring."
            )

        try:
            import requests  # noqa: F401
        except ImportError:
            sys.exit(
                "Live mode needs the `requests` package, not installed in this environment.\n"
                "Run: pip install requests\n"
                "(--mock mode needs nothing beyond the standard library.)"
            )

        try:
            report = build_live_report(period, secret_key)
        except StripeUsageError as e:
            sys.exit(f"\n{e}\n")
        except Exception as e:  # anything unforeseen (network error, bad JSON, ...) -- still not zero
            sys.exit(f"\nUnexpected failure querying Stripe: {type(e).__name__}: {e}\n")

    if args.json:
        print(json.dumps(report.to_dict(), indent=2))
    else:
        print(render_human(report))


if __name__ == "__main__":
    main()
