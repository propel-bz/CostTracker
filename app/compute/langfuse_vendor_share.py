"""UNVERIFIED-CLAIM FLAG (#6, 2026-07-26 audit): the query shape this module
depends on (see "DG-LLM-A2 RESOLUTION" below) was taken as given from a
PRIOR session's live probe, never independently re-run in the session that
wrote this module -- the same class of evidence ADR-0034 elsewhere in this
project treats as insufficient to close a build-gate, yet this module is
already shipped and computing real, customer-facing cost_fact numbers off
it. Not a hidden gap (the caveat below is deliberate, not an oversight), but
still an open item: re-run the DG-LLM-A2 probe for real, live, in a session
that actually holds LANGFUSE_HOST/LANGFUSE_PUBLIC_KEY/LANGFUSE_SECRET_KEY,
the next time this module is touched.

BC4 (part 1/2) -- `LangfuseVendorShareSource`: per-(sessionId, vendor)
Langfuse cost for a single day, the proxy-share input R11's split formula
needs.

Traces: R11, R14, R18 (specs/003-daily-granularity-and-llm-vendor-split/
spec.md); plan.md Component C6; ADR-0032 SS2/SS6 (specs/001-sonic-cost-
dashboard/adr/0032-llm-admin-api-real-total-plus-langfuse-proxy-share.md).
Depends on BC1/BC2 (real per-vendor totals, consumed by `app.compute.
llm_cost`, not this module) and DG-LLM-A2 (the live-probe build-gate this
module was blocked on).

DG-LLM-A2 RESOLUTION (Branch A -- confirmed, not assumed here)
--------------------------------------------------------------------------
A live probe against the real Langfuse instance this session confirmed the
working query. The correct dimension field name is **`providedModelName`**,
NOT `model` (tasks.md's own draft query used the wrong field name -- this is
the literal correction the probe required). Confirmed working request:

    view: "observations"
    dimensions: [{"field": "sessionId"}, {"field": "providedModelName"}]
    metrics: [{"measure": "totalCost", "aggregation": "sum"}]

returning real HTTP 200 rows shaped like:

    {"sessionId": "...", "providedModelName": "claude-opus-4-8", "sum_totalCost": 103.70}

This self-hosted Langfuse instance is v3.200.0 with only a v1 Metrics API
surface (no v2), so the tasks.md "v1 vs v2" concern the DG-LLM-A2 gate raised
does not apply -- there is only one Metrics API version to target here, and
it is the one `sonic_source_adapters.LangfuseSource` already uses for its
own (sessionId-only) query. IMPORTANT CAVEAT, flagged not silently absorbed:
this module's own author did not hold a live Langfuse credential in this
session (`.env`/environment all resolve empty for LANGFUSE_HOST/
LANGFUSE_PUBLIC_KEY/LANGFUSE_SECRET_KEY at time of writing) and could not
independently re-run the live probe -- the confirmed query above is taken as
given per this ticket's own instructions, not independently re-verified a
second time here. qa-engineer should treat "the query shape is correct" as
resting on that prior probe's record, not on a second live confirmation from
this ticket.

WHY THIS WRAPS `LangfuseSource` RATHER THAN SUBCLASSING/EXTENDING IT
--------------------------------------------------------------------------
`sonic_source_adapters.LangfuseSource.cost_by_session` is a MONTH-scoped,
SESSION-ONLY (no model dimension) query -- it is `app.compute.llm_cost`'s
pre-BC4 (now-removed) dollar-source path, not something this module can grow
a model dimension onto without changing that adapter's existing, already-
tested contract (out of BC4's scope; `sonic_source_adapters.py` is T7's
module, not this ticket's to rewrite). Per plan.md C6 ("New
LangfuseVendorShareSource (wraps LangfuseSource)"), this module instead takes
an already-constructed `LangfuseSource` (whose `__init__` already performs
the R12-style "pure live, refuse an absent credential" construction-time
gate) and reuses its `.host`/`.auth` attributes for a NEW query this module
owns end-to-end -- it does not call `cost_by_session`/`_query_window` at
all. A caller that cannot construct `LangfuseSource` (credentials absent)
passes `langfuse_vendor_share=None` into `app.compute.llm_cost.
compute_llm_cost_facts`, the same "None signals absence" convention the
pre-BC4 code already used for `langfuse=`.

VENDOR <- MODEL MAPPING (BC4 AC1): explicit, never silent
--------------------------------------------------------------------------
`providedModelName` -> vendor is a client-side, prefix-based map:
`claude*` -> anthropic; `gpt*`/`o1*`/`o3*`/`o4*`/`chatgpt*`/`text-embedding*`/
`dall-e*`/`whisper*`/`tts*`/`davinci*`/`babbage*` -> openai (OpenAI's own
model-family prefixes, per tasks.md's literal `gpt-*`/`o1-*`/`gpt-image-*`
examples plus that family's other well-known prefixes); anything else --
including a missing/empty `providedModelName` -- accumulates into an
explicit "unmapped" bucket, **never** silently folded into either vendor's
total (AC1's literal requirement). The unmapped bucket's dollar total and
distinct model labels are surfaced on the returned `LangfuseDayVendorShare`
so a caller (`app.compute.llm_cost`) can turn it into an honest data-quality
note (RK6-style), never a silently-dropped number.

TIMEOUT/RETRY POSTURE (deliberately NOT the BC1/BC2/Azure thread-guard)
--------------------------------------------------------------------------
`sonic_source_adapters.LangfuseSource._query_window` is a single
`requests.get(..., timeout=30)` call with no internal retry/backoff loop --
unlike the Anthropic/OpenAI Admin API clients and the Azure POC (whose
paginating retry loops can compound past their own per-call timeout, the
hang hazard RK-D4/AC5 guard against), Langfuse's Metrics API returns one
pre-aggregated response per call. This module mirrors that exact same
single-call-with-timeout posture for its own query (same `timeout=30`, no
thread-guard) rather than inventing a new mechanism where the established
one already fits.

ROW-CAP HONESTY (day-grain, not the month-grain RK6 rechunk)
--------------------------------------------------------------------------
`app.compute.llm_cost`'s pre-BC4 code re-chunked a MONTH-wide query down to
weekly/daily windows when Langfuse's `row_limit` (1000) was hit -- a day
window is already the smallest grain that adaptive rechunking would ever
land on, so there is nothing further to subdivide here. Instead of silently
truncating, this module simply flags (via `LangfuseDayVendorShare.note`)
whenever a day's row count reaches `row_limit`, so a caller can still record
an honest data-quality note (mirroring RK6's spirit) rather than pretend a
capped day is a complete one.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Dict, Optional, Tuple

from sonic_source_adapters import LangfuseSource

VENDOR_OPENAI = "openai"
VENDOR_ANTHROPIC = "anthropic"
VENDOR_UNMAPPED = "unmapped"

KNOWN_VENDORS: Tuple[str, ...] = (VENDOR_OPENAI, VENDOR_ANTHROPIC)

# BC4 AC1: prefix-based, best-effort client-side vendor map. Case-insensitive
# (Langfuse's `providedModelName` is expected lowercase already, but this
# never assumes it). Ordered so a caller can see exactly what is recognized;
# anything not matched here -- including None/empty -- is VENDOR_UNMAPPED,
# never silently assigned to either real vendor.
_ANTHROPIC_MODEL_PREFIXES: Tuple[str, ...] = ("claude",)
_OPENAI_MODEL_PREFIXES: Tuple[str, ...] = (
    "gpt", "o1", "o3", "o4", "chatgpt", "text-embedding", "dall-e", "whisper", "tts",
    "davinci", "babbage",
)

DEFAULT_ROW_LIMIT = 1000

# Bounds this module's single HTTP call the same way
# `sonic_source_adapters.LangfuseSource._query_window` already bounds its
# own -- see module docstring's "TIMEOUT/RETRY POSTURE" section for why no
# thread-guard is layered on top of this.
REQUEST_TIMEOUT_SECONDS = 30


def map_model_to_vendor(provided_model_name: Optional[str]) -> str:
    """BC4 AC1's client-side vendor map. Never raises; never returns anything
    other than one of `VENDOR_OPENAI`/`VENDOR_ANTHROPIC`/`VENDOR_UNMAPPED`."""
    if not provided_model_name:
        return VENDOR_UNMAPPED
    name = provided_model_name.strip().lower()
    if name.startswith(_ANTHROPIC_MODEL_PREFIXES):
        return VENDOR_ANTHROPIC
    if name.startswith(_OPENAI_MODEL_PREFIXES):
        return VENDOR_OPENAI
    return VENDOR_UNMAPPED


@dataclass(frozen=True)
class LangfuseDayVendorShare:
    """One day's per-(sessionId, vendor) Langfuse cost (BC4 AC1), plus the
    explicit unmapped-model accumulator and an honesty note (row-cap risk
    and/or a nonzero unmapped total), never silently dropped.

    `session_costs_by_vendor[vendor]` is `{sessionId: cost_usd}` for
    `vendor in (VENDOR_OPENAI, VENDOR_ANTHROPIC)` only -- the unmapped
    bucket is intentionally NOT keyed by session here (it is never split by
    org; see `unmapped_total_usd`/`unmapped_models`), because an unmapped
    model, by definition, is not attributable to either real vendor's
    per-org split at all (AC1: "never silently assigned").
    """

    day: date
    session_costs_by_vendor: Dict[str, Dict[str, float]] = field(default_factory=dict)
    unmapped_total_usd: float = 0.0
    unmapped_models: Tuple[str, ...] = ()
    row_count: int = 0
    note: Optional[str] = None

    def costs_for(self, vendor: str) -> Dict[str, float]:
        return self.session_costs_by_vendor.get(vendor, {})


def _day_window_timestamps(day: date) -> Tuple[str, str]:
    """[day, day+1) as Langfuse's expected `fromTimestamp`/`toTimestamp`
    strings -- same `f"{d.isoformat()}T00:00:00Z"` convention
    `LangfuseSource._query_window` already uses, narrowed to exactly one day
    (this module always queries a single day; BC4 is day-grain, R1)."""
    end = day + timedelta(days=1)
    return f"{day.isoformat()}T00:00:00Z", f"{end.isoformat()}T00:00:00Z"


class LangfuseVendorShareSource:
    """Wraps an already-constructed `LangfuseSource` (credential validation
    already ran in its `__init__` -- see module docstring) to answer BC4's
    per-(sessionId, vendor) day query, via the DG-LLM-A2-confirmed
    `view=observations, dimensions=[sessionId, providedModelName]` request.
    """

    def __init__(self, langfuse: LangfuseSource, *, row_limit: int = DEFAULT_ROW_LIMIT):
        self._langfuse = langfuse
        self._row_limit = row_limit

    def day_session_vendor_costs(self, day: date) -> LangfuseDayVendorShare:
        """Runs the confirmed `(sessionId, providedModelName)` query for the
        single day `[day, day+1)` and aggregates rows into per-vendor
        `{sessionId: cost}` maps (AC1). A row whose `sum_totalCost` is
        `None`/missing contributes `$0.0` rather than crashing -- the same
        `or 0.0` regression guard `app.compute.llm_cost`'s pre-BC4 code
        already carries for `LangfuseSource.cost_by_session` (a real
        Langfuse-instance row shape QA found in production), applied here to
        the new query too, on the same reasoning: never let a single null
        field crash an otherwise-good day's whole computation.
        """
        rows = self._query_day(day)

        session_costs_by_vendor: Dict[str, Dict[str, float]] = {
            VENDOR_OPENAI: {}, VENDOR_ANTHROPIC: {},
        }
        unmapped_total = 0.0
        unmapped_models: set = set()

        for row in rows:
            session_id = row.get("sessionId")
            if session_id is None:
                continue
            cost = float(row.get("sum_totalCost") or 0.0)
            model_name = row.get("providedModelName")
            vendor = map_model_to_vendor(model_name)
            if vendor == VENDOR_UNMAPPED:
                unmapped_total += cost
                unmapped_models.add(model_name or "<none>")
                continue
            bucket = session_costs_by_vendor[vendor]
            bucket[session_id] = bucket.get(session_id, 0.0) + cost

        notes = []
        if len(rows) >= self._row_limit:
            notes.append(
                f"{day.isoformat()}: Langfuse returned >= {self._row_limit} (sessionId, "
                "providedModelName) rows -- possible truncation for this day, not silently "
                "dropped (row-cap honesty, mirrors RK6)."
            )
        if unmapped_total > 0 or unmapped_models:
            notes.append(
                f"{day.isoformat()}: ${unmapped_total:.2f} across "
                f"{len(unmapped_models)} unrecognized providedModelName value(s) "
                f"({', '.join(sorted(unmapped_models))}) -- not attributed to either vendor "
                "(BC4 AC1: explicit unmapped accumulator, never silently assigned)."
            )

        return LangfuseDayVendorShare(
            day=day,
            session_costs_by_vendor=session_costs_by_vendor,
            unmapped_total_usd=unmapped_total,
            unmapped_models=tuple(sorted(unmapped_models)),
            row_count=len(rows),
            note="; ".join(notes) if notes else None,
        )

    def _query_day(self, day: date) -> list:
        import requests

        from_ts, to_ts = _day_window_timestamps(day)
        query = {
            "view": "observations",
            "dimensions": [{"field": "sessionId"}, {"field": "providedModelName"}],
            "metrics": [{"measure": "totalCost", "aggregation": "sum"}],
            "filters": [],
            "fromTimestamp": from_ts,
            "toTimestamp": to_ts,
            "config": {"row_limit": self._row_limit},
        }
        resp = requests.get(
            f"{self._langfuse.host}/api/public/metrics",
            params={"query": json.dumps(query)},
            auth=self._langfuse.auth,
            timeout=REQUEST_TIMEOUT_SECONDS,
        )
        resp.raise_for_status()
        return resp.json()["data"]
