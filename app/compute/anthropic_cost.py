"""BC1 -- the live Anthropic Admin Cost Report source, its day-window
adapter, and a per-run memoizing provider.

Traces: R10, R12, R15, R17, R20 (specs/003-daily-granularity-and-llm-vendor-
split/spec.md); plan.md Component C3; ADR-0032 SS5
(specs/001-sonic-cost-dashboard/adr/0032-llm-admin-api-real-total-plus-
langfuse-proxy-share.md). Depends on BF1 (worker/config.py's
`get_anthropic_admin_api_key`/`MissingLLMAdminCredentialError`, already
landed) and reuses BF2's `method='admin_api_model'` label
(app/db/migrations/0012_daily_grain_and_llm_vendor_model.sql's
`llm_model_cost_line.method` CHECK) as-is.

Placement rationale (mirrors app/compute/azure_infra_cost.py exactly): this
is a category producer's INPUT SOURCE, tightly coupled to the compute layer.
It is deliberately NOT forced into `sonic_source_adapters.py`'s per-org proxy
base -- this is a per-vendor, whole-Sonic-org aggregate (ADR-0032 F-1: the
Admin API has no per-org dimension at all; Langfuse is BC4's job, not this
module's).

F-1 DEVIATION FROM THE SPEC'S LITERAL WORDING (documented, not silent, per
ADR-0032 F-2 / plan.md's own "Read this first" F-1): spec 003 Dependencies
item 3 names `build_live_report` as the seam. `build_live_report` is
MONTH-aggregating -- it takes `period='YYYY-MM'`, fetches the whole month's
1d buckets, and flattens them into one month total, discarding the per-day
dimension entirely (verified by reading `poc_anthropic_cost_usage.py`'s own
`build_live_report`/`month_bounds`). This module therefore does NOT call
`build_live_report` at all. It calls the lower-level day-capable seam
directly -- `AnthropicCostReportClient.get_cost_results(starting_at=day,
ending_at=day+1d, group_by=DEFAULT_GROUP_BY, limit=1)` -- and reuses
`aggregate_total`/`aggregate_by_model` UNCHANGED on that single day's
results, exactly as plan.md C3 / ADR-0032 SS5 specify.

Cents->dollars conversion note (R15/R17): `aggregate_total`/
`aggregate_by_model` are called unchanged, so the POC's own existing
`_amount_usd` (divide the `amount` decimal-cents string by 100 -- see that
function's docstring in poc_anthropic_cost_usage.py) already performs the
correct conversion before this module ever sees a float. This module does
NOT re-derive or hardcode a new cents/dollars constant anywhere -- it only
converts the POC's already-correct float dollars into `Decimal` for the
persisted/aggregated shape (mirroring `azure_infra_cost.py::
_amount_to_decimal`'s identical `Decimal(str(round(amount, 4)))` idiom).

R20 evidence (import audit): this module imports only
`poc_anthropic_cost_usage`, the sonic-source-adapters missing-credential
contract, the worker config module's missing-LLM-credential contract, and
stdlib -- no Sonic prod connection helper (its dotted module path, its
connection-opening function, the Sonic database env-var names, or the raw
Postgres driver package) is imported or referenced anywhere in this file;
see tests/test_anthropic_cost.py::TestImportSafetyAudit for the same
grep-plus-AST proof `azure_infra_cost.py`'s own AC7 test class uses (that
test class's own forbidden-substring list spells the exact names out; this
docstring deliberately does not, so it cannot trip its own grep). The
missing-credential contract's import is safe for the identical reason
`azure_infra_cost.py`'s own docstring already establishes: the Sonic
connection opener is imported inside a function body (an `__init__`, not at
module top level) in the module that defines it -- so importing just the
exception class does not transitively load the Sonic connection helper.
`worker.config` itself imports only stdlib (`os`/`pathlib`/`typing`), so
importing its missing-LLM-credential exception is equally safe.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Callable, Dict, NamedTuple, Optional, Tuple

import poc_anthropic_cost_usage as _poc
from sonic_source_adapters import MissingCredentialError  # reuse the adapter contract, R12
from worker.config import MissingLLMAdminCredentialError  # BF1's required-getter raise; NOT Sonic-flavored

VENDOR_ANTHROPIC = "anthropic"

# BF2's llm_model_cost_line.method CHECK domain (app/db/migrations/
# 0012_daily_grain_and_llm_vendor_model.sql) -- Anthropic's per-model split is
# the high-confidence, real-per-model kind (R15), distinct from OpenAI's
# best-effort line-item split (R16, BC2's job). Reused verbatim, not
# redefined, by BC5's persistence writer.
METHOD_ADMIN_API_MODEL = "admin_api_model"

# "Within rounding" tolerance (R15/R17) for the sum(by_model) == total_usd
# reconciliation check below: `aggregate_by_model` groups the SAME
# `results` list `aggregate_total` sums, so the two are mathematically equal
# before rounding; converting each side to Decimal independently (per-model
# amounts rounded individually, vs. the total rounded once) can introduce at
# most a few ten-thousandths of a dollar of drift for a handful of model rows
# -- one cent is a generous, cent-level bound, consistent with this
# codebase's existing money-rounding convention (ROUND_HALF_UP to
# Decimal("0.01") in app/compute/vendor_saas.py /
# storage_shared_infra.py / data_pipeline.py).
RECONCILIATION_TOLERANCE_USD = Decimal("0.01")


class VendorReportError(Exception):
    """A real Anthropic Cost Report API failure (auth/HTTP/network/pagination
    from `poc_anthropic_cost_usage`), a day-boundary sanity-check failure
    (a single-day window returning != 1 day-bucket), or a per-model/total
    reconciliation failure. Distinct from `MissingCredentialError`: this is a
    genuine source/data-integrity failure, not an absent credential. Never
    trusts a 0- or 2-bucket day, or a mismatched reconciliation, silently."""


class VendorDataNotYetAvailableError(VendorReportError):
    """Raised ONLY by the "day hasn't closed yet" guard in `day_report`
    below -- never by any other failure path in this module (auth, HTTP,
    network, pagination, timeout, or the per-model/total reconciliation
    check all keep raising the plain `VendorReportError` unchanged).

    This is a distinct, catchable subclass so a caller (`app.compute.
    llm_cost.compute_llm_cost_facts`) can tell the difference between:
      - a permanent-for-today, KNOWN-safe-to-reason-about structural
        limitation (the Admin API has no finalized bucket for a day that
        hasn't closed yet -- this class), where falling back to a clearly
        labeled PROVISIONAL Langfuse-based estimate is safe because the real
        total is known to become available tomorrow, once this day is no
        longer "today"; versus
      - every other genuine failure (missing credential, real network error,
        actual outage, rate limiting, reconciliation mismatch, timeout) --
        all of which must keep Blocking exactly as before (R12), with no
        Langfuse-estimate substitution whatsoever.

    Being a `VendorReportError` subclass, this is still caught wherever
    existing code catches the plain `VendorReportError` (e.g.
    `AnthropicDayReportProvider.day_report`'s cache-and-reraise branch) --
    nothing about this module's existing exception handling had to change.
    A caller that wants the narrower distinction must catch THIS subclass
    explicitly and *before* the broader `VendorReportError` tuple (a
    `except VendorReportError` clause placed first would silently swallow
    this subclass too).

    Deliberately not Anthropic-specific in name or docstring wording, even
    though only Anthropic raises it today: OpenAI's Admin Cost API was
    live-probed this session and tolerates same-day queries fine (no
    equivalent guard exists in `app.compute.openai_cost`), so there is
    nothing to wire up there yet. If that vendor limitation is ever
    confirmed for OpenAI too, `app.compute.openai_cost` would define its own
    analogous subclass of ITS OWN `VendorReportError` (mirroring how
    `anthropic_cost.VendorReportError` and `openai_cost.VendorReportError`
    are already two structurally distinct classes, per
    `app.compute.llm_cost`'s own `_EXPECTED_VENDOR_ERRORS` tuple comment) --
    not a shared base class introduced speculatively now.
    """


class ModelAmount(NamedTuple):
    """One (model, amount, method) row of `VendorDayReport.by_model` (R15).
    A plain tuple subclass (NamedTuple) so `by_model` unpacks/compares
    exactly like the literal `(model, amount, method='admin_api_model')`
    3-tuple shape tasks.md/plan.md describe, while still being
    self-documenting at the field level."""

    model: str
    amount_usd: Decimal
    method: str


@dataclass(frozen=True)
class VendorDayReport:
    """One vendor's real-total-plus-per-model day report (R10/R15/R17).
    Deliberately vendor-generic (not Anthropic-only) so BC2's OpenAI adapter
    can produce the same shape with `vendor='openai'`/
    `method='admin_api_lineitem_besteffort'` rows.

    `__post_init__` enforces, at construction, the two invariants BC1's
    acceptance criteria state as properties of every report this module
    produces -- mirroring `azure_infra_cost.py::BucketBillState.__post_init__`'s
    fail-loud-at-construction discipline (never a silent property that only
    happens to hold when tests are well-behaved):
      1. `sum(amount for _, amount, _ in by_model) == total_usd` within
         `RECONCILIATION_TOLERANCE_USD` (R15/R17) -- a genuine per-model /
         total mismatch is a data-integrity bug, never silently accepted.
      2. `vendor` is a known LLM vendor and `total_usd`/each `by_model`
         amount is a `Decimal` (never a bare float slipping through).
    """

    vendor: str
    day: date
    total_usd: Decimal
    by_model: Tuple[ModelAmount, ...]

    def __post_init__(self) -> None:
        if self.vendor not in ("openai", "anthropic"):
            raise ValueError(f"unknown VendorDayReport vendor: {self.vendor!r}")
        if not isinstance(self.total_usd, Decimal):
            raise ValueError(
                f"VendorDayReport.total_usd must be a Decimal, got {type(self.total_usd).__name__}"
            )
        for entry in self.by_model:
            if not isinstance(entry.amount_usd, Decimal):
                raise ValueError(
                    "VendorDayReport.by_model amounts must be Decimal, got "
                    f"{type(entry.amount_usd).__name__} for model={entry.model!r}"
                )
        model_sum = sum((entry.amount_usd for entry in self.by_model), Decimal("0"))
        if abs(model_sum - self.total_usd) > RECONCILIATION_TOLERANCE_USD:
            raise VendorReportError(
                f"VendorDayReport reconciliation failed for vendor={self.vendor!r} day={self.day}: "
                f"sum(by_model)={model_sum} != total_usd={self.total_usd} "
                f"(tolerance={RECONCILIATION_TOLERANCE_USD}) -- R15/R17 requires these to match "
                "within rounding; never trusted silently."
            )


def _to_decimal(amount: float) -> Decimal:
    """POC amounts are floats (already correctly converted from cents via the
    POC's own `_amount_usd`, see module docstring); the persisted/aggregated
    shape is Decimal, matching `llm_model_cost_line.amount_usd`'s
    `NUMERIC(14, 4)` and `azure_infra_cost.py::_amount_to_decimal`'s
    identical idiom. Rounds through `str()` first so a summed total doesn't
    carry binary-float noise (e.g. `12.340000000000002`)."""
    return Decimal(str(round(amount, 4)))


def _day_window(day: date) -> Tuple[datetime, datetime]:
    """[day, day+1) as timezone-aware UTC datetimes -- the single-day window
    F-1/ADR-0032 SS5 requires, in place of `build_live_report`'s whole-month
    `month_bounds`."""
    starting_at = datetime(day.year, day.month, day.day, tzinfo=timezone.utc)
    ending_at = starting_at + timedelta(days=1)
    return starting_at, ending_at


# AC4 QA regression precedent (2026-07-20, specs/002-azure-live-cost-source
# /tasks.md), applied here per plan.md C3's explicit instruction to model this
# module's timeout guard on `AzureInfraCostSource.build`'s: Anthropic's Cost
# Report client has no CALLER-side bound on its own paginating retry/backoff
# loop (`AnthropicCostReportClient._request_page`'s 429/5xx backoff can sum to
# several minutes across `max_retries` attempts, on top of each individual
# `requests.get(..., timeout=60)` call) -- the same class of hang hazard AC5
# found for the Azure POC. R12's per-vendor isolation
# (app.compute.orchestrator.run_cells) only works when a producer RAISES; it
# cannot isolate a producer that simply never returns, so an unbounded call
# here could stall an entire scheduled tick or on-demand refresh indefinitely.
# Bounded generously above any expected single-day, single-page fetch
# (normally one HTTP round trip) while still well under the scheduler's
# DAY_GRAIN_JOB_RUN_MAX_AGE_HOURS default (1h) -- re-tune from real soak data;
# no code change beyond this constant is required to do so.
ANTHROPIC_DAY_REPORT_TIMEOUT_SECONDS = 90.0


class AnthropicCostSource:
    """Thin, pure-live wrapper around
    `poc_anthropic_cost_usage.AnthropicCostReportClient.get_cost_results`
    (NOT `build_live_report` -- see module docstring's F-1 deviation note).
    Mirrors `sonic_source_adapters`'s adapters / `AzureInfraCostSource`:
    construction requires a genuine, non-empty Admin API key (R12) -- never
    silently proceeds with an empty/placeholder one."""

    def __init__(self, admin_api_key: str):
        if not admin_api_key:
            raise MissingCredentialError(
                "ANTHROPIC_ADMIN_API_KEY not set -- refusing to construct an Anthropic cost "
                "source without a genuine Admin API key (R12; mirrors sonic_source_adapters.py's "
                "pure-live adapter contract, and azure_infra_cost.py::AzureInfraCostSource's "
                "identical construction-time guard)."
            )
        self.admin_api_key = admin_api_key

    def day_report(self, day: date) -> VendorDayReport:
        """Calls `get_cost_results` for the single-day `[day, day+1)` window
        (F-1/ADR-0032 SS5), bounded by `ANTHROPIC_DAY_REPORT_TIMEOUT_SECONDS`
        on a dedicated daemon thread (see that constant's comment, and
        `AzureInfraCostSource.build`'s identical DEVIATION note below for why
        a plain `threading.Thread(daemon=True)` is used instead of
        `concurrent.futures.ThreadPoolExecutor`), then reuses
        `aggregate_total`/`aggregate_by_model` UNCHANGED on the day's
        results. Asserts exactly one day-bucket was returned (never trusts a
        0- or 2-bucket day silently) before trusting the total.

        DEVIATION note (identical reasoning to
        `azure_infra_cost.py::AzureInfraCostSource.build`, not re-derived
        here): `concurrent.futures.ThreadPoolExecutor` registers an `atexit`
        hook that joins every worker thread it ever spawned before the
        interpreter exits, so a call that correctly raises
        `VendorReportError` after a timeout can still hang the WORKER
        PROCESS itself at shutdown if the underlying network call is still
        stuck. A plain `threading.Thread(daemon=True)` is never joined at
        interpreter exit, closing that gap -- see 002's AC5 finding.
        """
        today_utc = datetime.now(timezone.utc).date()
        if day >= today_utc:
            # Live-reproduced 2026-07-22 (see this module's docstring addendum
            # below): Anthropic's real Cost Report API rejects ANY window whose
            # `starting_at` falls on the current, still-in-progress UTC day --
            # regardless of what `ending_at` is (confirmed: `ending_at` = now,
            # now+1min, tomorrow-midnight, and even a 2-day-forward window all
            # produced the IDENTICAL HTTP 400 `"Invalid date range: ending date
            # must be after starting date"` -- a misleading message, since
            # `ending_at` chronologically IS after `starting_at` in every one of
            # those probes; the real constraint is that `bucket_width=1d` has no
            # bucket to return for a day that hasn't closed yet). A window
            # starting on any already-closed past day, even one whose `ending_at`
            # extends into "now" (partial current day), succeeds and returns
            # exactly the closed day's bucket. This is therefore a genuine vendor
            # limitation, not a date-construction bug in `_day_window` -- raised
            # here, before any network call, with an honest reason instead of
            # letting the raw, confusing HTTP 400 pass through.
            raise VendorDataNotYetAvailableError(
                f"Anthropic Admin Cost Report API has no finalized cost data for "
                f"{day.isoformat()} yet -- that UTC day has not closed. Anthropic's "
                "Cost Report API (bucket_width=1d) can only report on days that have "
                "already ended; querying today (or a future day) reliably fails with "
                "a misleading HTTP 400 'Invalid date range: ending date must be after "
                "starting date', even though the requested window is chronologically "
                "valid. This is a vendor limitation, not a code bug -- retry after "
                "this day has closed (UTC midnight)."
            )

        starting_at, ending_at = _day_window(day)
        client = _poc.AnthropicCostReportClient(self.admin_api_key)
        outcome: Dict[str, object] = {}

        def _run() -> None:
            try:
                outcome["result"] = client.get_cost_results(
                    starting_at, ending_at, _poc.DEFAULT_GROUP_BY, 1
                )
            except BaseException as exc:  # noqa: BLE001 -- forward whatever get_cost_results raised, unwrapped
                outcome["error"] = exc

        worker = threading.Thread(
            target=_run, name="anthropic-day-report-timeout-guard", daemon=True
        )
        worker.start()
        worker.join(timeout=ANTHROPIC_DAY_REPORT_TIMEOUT_SECONDS)

        if worker.is_alive():
            raise VendorReportError(
                f"Anthropic day report for {day.isoformat()} exceeded "
                f"{ANTHROPIC_DAY_REPORT_TIMEOUT_SECONDS:.0f}s -- treating as unavailable rather "
                "than hanging indefinitely (R12-style: a real, isolated source failure via "
                "run_cells's existing per-cell mechanism, never a silent drop)."
            )
        if "error" in outcome:
            error = outcome["error"]
            if isinstance(error, _poc.AnthropicCostReportError):
                raise VendorReportError(
                    f"Anthropic Cost Report API failed for {day.isoformat()}: {error}"
                ) from error
            raise error  # type: ignore[misc] -- anything unforeseen, unwrapped

        results, day_bucket_count, _pages = outcome["result"]  # type: ignore[misc]

        if day_bucket_count != 1:
            raise VendorReportError(
                f"Expected exactly 1 day-bucket for {day.isoformat()} (a single-day "
                f"[{day.isoformat()}, {(day + timedelta(days=1)).isoformat()}) window) but the "
                f"Anthropic Cost Report API returned {day_bucket_count} -- never trusting a 0- or "
                "2-bucket day silently (R12/R15)."
            )

        total_usd = _to_decimal(_poc.aggregate_total(results))
        by_model = tuple(
            ModelAmount(
                model=group.label,
                amount_usd=_to_decimal(group.amount_usd),
                method=METHOD_ADMIN_API_MODEL,
            )
            for group in _poc.aggregate_by_model(results)
        )
        return VendorDayReport(
            vendor=VENDOR_ANTHROPIC, day=day, total_usd=total_usd, by_model=by_model
        )


class AnthropicDayReportProvider:
    """Per-run, memoizing wrapper (one Admin API call per day per run, cached
    success OR failure) -- the LLM analogue of `AzureBucketReportProvider`.
    Cheap to construct (no I/O); the real call happens lazily on first
    `day_report()` for a given day and is cached for the life of this
    instance. Callers (BC6's orchestrator wiring) are expected to construct a
    fresh provider per orchestrator run, which is what makes "one Anthropic
    hit per (vendor, day) per run" hold.

    Failure contract (mirrors `AzureBucketReportProvider`'s AC6 exactly):
    only `MissingCredentialError` and `VendorReportError` are the *expected*
    failure modes and are cached + re-raised as-is on every subsequent call
    for the same day (no re-hit). Any other, truly-unforeseen exception is
    normalized to `VendorReportError` so a caller never has to guard against
    an open-ended exception surface.
    """

    def __init__(
        self,
        *,
        admin_api_key_getter: Callable[[], str],
        day_report_builder: Optional[Callable[[str, date], VendorDayReport]] = None,
    ) -> None:
        self._admin_api_key_getter = admin_api_key_getter
        self._day_report_builder = day_report_builder
        # day -> VendorDayReport on success, or the cached exception instance.
        self._cache: Dict[date, object] = {}

    def day_report(self, day: date) -> VendorDayReport:
        if day in self._cache:
            cached = self._cache[day]
            if isinstance(cached, BaseException):
                raise cached
            return cached  # type: ignore[return-value]

        try:
            try:
                admin_api_key = self._admin_api_key_getter()
            except MissingLLMAdminCredentialError as exc:
                # BF1's get_anthropic_admin_api_key raises its own
                # (worker.config-flavored) error on absence; normalize to the
                # sonic-flavored contract R12 specifies.
                raise MissingCredentialError(str(exc)) from exc

            # Constructed unconditionally (even when day_report_builder is
            # injected for a test double) so the R12 credential gate always
            # runs, exactly as it would in production.
            source = AnthropicCostSource(admin_api_key)
            if self._day_report_builder is not None:
                report = self._day_report_builder(admin_api_key, day)
            else:
                report = source.day_report(day)
        except MissingCredentialError as exc:
            self._cache[day] = exc
            raise
        except VendorReportError as exc:
            self._cache[day] = exc
            raise
        except Exception as exc:  # noqa: BLE001 -- deliberately broad, see class docstring
            wrapped = VendorReportError(
                f"Anthropic day report build failed for {day.isoformat()}: "
                f"{type(exc).__name__}: {exc}"
            )
            self._cache[day] = wrapped
            raise wrapped from exc

        self._cache[day] = report
        return report
