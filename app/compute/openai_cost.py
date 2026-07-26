"""BC2 -- OpenAI real-total + best-effort per-model day adapter.

Traces: R9, R12, R16, R17, R20 (specs/003-daily-granularity-and-llm-vendor-
split/spec.md); plan.md Component C4; ADR-0032 s.5
(specs/001-sonic-cost-dashboard/adr/0032-llm-admin-api-real-total-plus-
langfuse-proxy-share.md). Carries decision gate DG-LLM-KEYS-SMOKE
(specs/003-daily-granularity-and-llm-vendor-split/tasks.md) -- OpenAI's Admin
Cost API has never been exercised live against a real key from this codebase
before this ticket; sign-off on that probe is separate from this module's own
implementation/tests.

Structurally mirrors `app/compute/azure_infra_cost.py`'s
build-once-per-run/memoize + `threading.Thread(daemon=True)` timeout-guard
shape (ADR-0032 s.5: "the LLM analogue of AzureInfraCostSource/
AzureBucketReportProvider"), and is intended to be shape-symmetric with the
sibling Anthropic adapter (`app/compute/anthropic_cost.py`, BC1, built in
parallel by another ticket) -- this module does not import from or depend on
that file.

F-1/F-2 (ADR-0032): `poc_openai_cost_usage.build_live_report` takes a whole
calendar month and flattens every daily bucket into one month total,
discarding `bucket["start_time"]` -- it cannot produce a per-day figure and
is therefore NOT used here. The day-capable seam is the lower-level
`OpenAICostsClient.get_cost_buckets`, called with a single-day
`[day, day+1)` window; `parse_cost_buckets` (the same function
`build_live_report` itself calls) is reused UNCHANGED to turn that window's
raw bucket(s) into a real day total plus a per-line-item breakdown.

R16 "best-effort" framing: OpenAI's Costs API has no per-model dimension,
only `line_item` -- a free-text billing label, not a normalized model id
(see poc_openai_cost_usage.py's own docstring/caveats). Every `by_model`
entry this module returns therefore carries the VERBATIM `line_item` text
OpenAI returned, tagged with `method='admin_api_lineitem_besteffort'` so
BW3's dashboard can mark it with a distinct (lower) confidence than
Anthropic's true per-model breakdown (`method='admin_api_model'`, R15) --
never normalized, merged, or re-labeled here. The confidence-marker/copy
itself is BW3's job, not this module's (BC2 AC3).

R20 import-safety note (stated, not assumed -- see this module's own grep
evidence and tests/test_openai_cost.py::TestImportSafetyAudit, mirroring
tests/test_azure_infra_cost.py::TestAC7ImportSafetyAudit): this module never
imports the Sonic prod connection module, its connection-opening function,
the Sonic database-URL env-var name, or the raw Postgres driver package. It
reuses `sonic_source_adapters.MissingCredentialError` for the R12 contract;
that import is safe because, in `sonic_source_adapters.py`, the import of
the Sonic connection opener is a function-local import inside
`SonicDB.__init__` (verified by reading that file), not a module-level
import -- so importing `MissingCredentialError` from that module does not
transitively load the Sonic connection helper.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Callable, Dict, List, Optional, Tuple

import poc_openai_cost_usage as _poc
from sonic_source_adapters import MissingCredentialError  # reuse the adapter contract, R12
from worker.config import MissingLLMAdminCredentialError  # BF1's required-getter raise; NOT Sonic-flavored

VENDOR = "openai"

# Fixed per plan.md C4's literal call shape: `get_cost_buckets(..., group_by=
# ['line_item'], limit=1)`. Never widened here -- a caller wanting a
# different breakdown dimension is out of this ticket's scope (R16 is
# specifically about the line_item best-effort label).
DEFAULT_GROUP_BY: Tuple[str, ...] = ("line_item",)

METHOD_LINEITEM_BESTEFFORT = "admin_api_lineitem_besteffort"

# Sensible, not-yet-production-tuned starting point (mirrors
# AZURE_BUILD_TIMEOUT_SECONDS's own framing in azure_infra_cost.py).
# OpenAICostsClient's own retry/backoff loop (poc_openai_cost_usage.py::
# _request_page) can itself run for tens of seconds across 429/5xx retries
# (each HTTP call already carries its own 60s requests timeout) before this
# guard's wall-clock budget is exhausted; this bounds the CALLER's wait so a
# genuinely stuck call Blocks the day's OpenAI slice rather than hanging the
# whole scheduled tick indefinitely (identical rationale to
# AzureInfraCostSource.build's guard). Re-tune from real soak timing; no
# code change beyond this constant is required to do so.
OPENAI_DAY_REPORT_TIMEOUT_SECONDS = 90.0

# R17 "within rounding" tolerance for the sum(by_model amounts) == total_usd
# invariant: each by_model amount is independently rounded to 4dp, while
# total_usd is rounded once from parse_cost_buckets's own float sum -- this
# absorbs compounding per-line-item rounding noise, not a real accounting
# discrepancy.
SUM_TOLERANCE_USD = Decimal("0.01")


class VendorReportError(Exception):
    """The Admin API call itself failed, or the single-day window came back
    with a bucket count other than exactly 1 -- never trusted silently.
    Mirrors `AzureReportError`'s "real source failure, never a silent drop"
    contract; distinct from `MissingCredentialError` (absent key, not a
    report failure)."""


@dataclass(frozen=True)
class VendorDayReport:
    """One vendor's real Admin-API total for exactly one day, plus its
    per-model (here: best-effort per-line-item, R16) breakdown. Structurally
    mirrors the sibling Anthropic adapter's `VendorDayReport` (BC1) -- this
    module's instances always carry `vendor == "openai"`.
    """

    vendor: str
    day: date
    total_usd: Decimal
    by_model: List[Tuple[str, Decimal, str]]  # (verbatim label, amount_usd, method)

    def __post_init__(self) -> None:
        if self.vendor != VENDOR:
            raise ValueError(f"VendorDayReport.vendor must be {VENDOR!r}, got {self.vendor!r}")
        for label, _amount, method in self.by_model:
            if method != METHOD_LINEITEM_BESTEFFORT:
                raise ValueError(
                    f"OpenAI by_model entries must all carry method={METHOD_LINEITEM_BESTEFFORT!r} "
                    f"(R16), got {method!r} for label {label!r}"
                )
        modeled_sum = sum((amount for _label, amount, _method in self.by_model), Decimal("0"))
        if abs(modeled_sum - self.total_usd) > SUM_TOLERANCE_USD:
            raise ValueError(
                "VendorDayReport invariant violated: sum(by_model amounts) must equal total_usd "
                f"within rounding (R17); got sum(by_model)={modeled_sum!r} total_usd={self.total_usd!r}"
            )


def _day_bounds_unix(day: date) -> Tuple[int, int]:
    """[day, day+1) as Unix seconds, UTC midnight boundaries -- same
    start/end convention `poc_openai_cost_usage.py`'s own `month_bounds`/
    `unix_ts` use, narrowed to a single day (F-1/F-2: the day-window client
    method, never `build_live_report`'s whole-month flattening)."""
    start = datetime(day.year, day.month, day.day, tzinfo=timezone.utc)
    end = start + timedelta(days=1)
    return _poc.unix_ts(start), _poc.unix_ts(end)


def _verbatim_label(group_key: str) -> str:
    """Recovers the verbatim `line_item` text from `parse_cost_buckets`'s own
    `group_key` formatting (`"line_item=<value>"`, built by that function's
    private `_group_key_for_result` for `group_by=["line_item"]`) -- this
    module reuses `parse_cost_buckets` UNCHANGED (BC2 AC1-2/4-5) rather than
    re-implementing its aggregation, and only strips the fixed
    `"line_item="` prefix that function itself adds; the text after it is
    exactly what OpenAI returned, never normalized or merged (R16)."""
    prefix = "line_item="
    if group_key.startswith(prefix):
        return group_key[len(prefix):]
    return group_key  # defensive: unexpected group_key shape, surfaced as-is rather than raised


def _amount_to_decimal(amount: float) -> Decimal:
    """Mirrors `azure_infra_cost.py::_amount_to_decimal`: POC amounts are
    floats; the aggregated shape here is Decimal."""
    return Decimal(str(round(amount, 4)))


class OpenAICostSource:
    """Thin, pure-live wrapper around `poc_openai_cost_usage`'s day-window
    client method (F-1/F-2: NOT `build_live_report`, which flattens a whole
    month into one total). Mirrors `AzureInfraCostSource`/
    `sonic_source_adapters`'s adapters: construction requires a genuine,
    non-empty Admin API key (R12) -- never silently proceeds with a
    placeholder one."""

    def __init__(self, admin_api_key: str):
        if not admin_api_key:
            raise MissingCredentialError(
                "OPENAI_ADMIN_API_KEY not set -- refusing to construct an OpenAI cost source "
                "without a genuine Admin API key (R12; mirrors sonic_source_adapters.py's "
                "pure-live adapter contract -- see FathomSource/NotionSource -- and "
                "AzureInfraCostSource's identical R7 contract)."
            )
        self.admin_api_key = admin_api_key

    def day_report(self, day: date) -> VendorDayReport:
        """Calls `OpenAICostsClient.get_cost_buckets` with a single-day
        `[day, day+1)` window (F-1/F-2), then reuses `parse_cost_buckets`
        UNCHANGED for both the real day total and the per-line-item
        breakdown. Bounded by `OPENAI_DAY_REPORT_TIMEOUT_SECONDS` via a
        daemon-thread guard identical in shape to
        `AzureInfraCostSource.build`'s (see that method's docstring for why
        plain `threading.Thread(daemon=True)` is used instead of
        `concurrent.futures.ThreadPoolExecutor` -- the same atexit-hang
        hazard applies here: a still-stuck HTTP call must never block
        process shutdown).

        Asserts exactly one bucket was returned for the day, else raises
        `VendorReportError` -- never trusts a 0- or 2-bucket day silently
        (mirrors the sibling Anthropic adapter's `day_bucket_count == 1`
        assertion).
        """
        start_time, end_time = _day_bounds_unix(day)
        group_by = list(DEFAULT_GROUP_BY)
        client = _poc.OpenAICostsClient(self.admin_api_key)

        outcome: Dict[str, object] = {}

        def _run() -> None:
            try:
                outcome["buckets"] = client.get_cost_buckets(
                    start_time=start_time, end_time=end_time, group_by=group_by, limit=1
                )
            except BaseException as exc:  # noqa: BLE001 -- forward whatever the client raised, unwrapped
                outcome["error"] = exc

        worker = threading.Thread(target=_run, name="openai-day-report-timeout-guard", daemon=True)
        worker.start()
        worker.join(timeout=OPENAI_DAY_REPORT_TIMEOUT_SECONDS)

        if worker.is_alive():
            raise VendorReportError(
                f"OpenAI day report for {day.isoformat()} exceeded "
                f"{OPENAI_DAY_REPORT_TIMEOUT_SECONDS:.0f}s -- treating as unavailable rather than "
                "hanging indefinitely (mirrors AzureInfraCostSource.build's identical guard)."
            )
        if "error" in outcome:
            raise outcome["error"]  # type: ignore[misc] -- unwrapped, same contract as Azure's guard

        buckets = outcome["buckets"]  # type: ignore[assignment]
        if len(buckets) != 1:  # type: ignore[arg-type]
            raise VendorReportError(
                f"expected exactly one day-bucket for {day.isoformat()} (bucket_width=1d, window "
                f"[day, day+1)), got {len(buckets)} -- never trusting a 0- or 2-bucket day silently "  # type: ignore[arg-type]
                "(mirrors the Anthropic adapter's day_bucket_count == 1 assertion)."
            )

        total, breakdown = _poc.parse_cost_buckets(buckets, group_by)  # type: ignore[arg-type]
        by_model = [
            (_verbatim_label(line.group_key), _amount_to_decimal(line.amount_usd), METHOD_LINEITEM_BESTEFFORT)
            for line in breakdown
        ]
        return VendorDayReport(
            vendor=VENDOR, day=day, total_usd=_amount_to_decimal(total), by_model=by_model
        )


class OpenAIDayReportProvider:
    """Per-run, memoizing wrapper -- mirrors `AzureBucketReportProvider`'s
    shape exactly, narrowed to a single vendor (openai) keyed by day. Cheap
    to construct (no I/O); the single Admin API call happens lazily on first
    `day_report_for()` and is cached (success OR failure) for the life of
    this instance -- callers (BC6's orchestrator wiring) are expected to
    construct a fresh provider per run, which is what makes "one OpenAI
    Admin API hit per (vendor, day) per run" hold.

    Failure contract: `MissingCredentialError` and `VendorReportError` are
    the *expected* failure modes and are cached + re-raised as-is on every
    subsequent call for the same day (no re-hit). Any other, truly-unforeseen
    exception is normalized to `VendorReportError` so a caller never has to
    guard against an open-ended exception surface (mirrors
    `AzureBucketReportProvider`'s identical normalization).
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

    def _ensure_built(self, day: date) -> VendorDayReport:
        if day in self._cache:
            cached = self._cache[day]
            if isinstance(cached, BaseException):
                raise cached
            return cached  # type: ignore[return-value]

        try:
            try:
                admin_api_key = self._admin_api_key_getter()
            except MissingLLMAdminCredentialError as exc:
                # BF1's get_openai_admin_api_key raises its own (worker.config-flavored)
                # error on absence; normalize to the sonic-flavored contract R12 specifies.
                raise MissingCredentialError(str(exc)) from exc

            # Constructed unconditionally (even when day_report_builder is injected for a
            # test double) so the R12 credential gate always runs, exactly as it would in
            # production -- mirrors AzureBucketReportProvider's identical rationale.
            source = OpenAICostSource(admin_api_key)
            if self._day_report_builder is not None:
                result = self._day_report_builder(admin_api_key, day)
            else:
                result = source.day_report(day)
        except MissingCredentialError as exc:
            self._cache[day] = exc
            raise
        except VendorReportError as exc:
            self._cache[day] = exc
            raise
        except Exception as exc:  # noqa: BLE001 -- deliberately broad, see class docstring
            wrapped = VendorReportError(f"OpenAI day report build failed: {type(exc).__name__}: {exc}")
            self._cache[day] = wrapped
            raise wrapped from exc

        self._cache[day] = result
        return result

    def day_report_for(self, day: date) -> VendorDayReport:
        return self._ensure_built(day)
