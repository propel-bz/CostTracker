"""T2 (specs/004-gap-vendor-cost-sources) -- Parallel.ai + E2B direct
usage x published-rate compute, the new `vendor_usage` cost_type.

Traces: spec 004 R1-R5, R9, R10, R11, R12; plan.md C5; ADR-0037 SS2/SS3.
Mirrors `app.compute.vendor_saas`'s resolve/compute shape MINUS the manual-
bill gate and the shared-pool denominator -- neither exists here (F-1):
Parallel.ai and E2B are billed directly off measured usage x a fixed
published rate, not a shared bill split across a proxy metric.

R12/ADR-0011: this module RETURNS records; it never writes `cost_fact`
itself -- the orchestrator's caller (`app.persistence.cost_fact.
upsert_cost_facts`) is the sole writer. R13: imports only `sonic_source_
adapters` (via the injected `sonic_db`), `app.compute.org_scope`, and
stdlib -- no direct DB-connection helper, no `cost_fact` write.

--------------------------------------------------------------------------
DG-E2B-SHAPE -- RESOLVED (Branch A), this ticket, live read-only Sonic probe
2026-07-24
--------------------------------------------------------------------------
T1 (`sonic_source_adapters.py::get_e2b_sandbox_histories`) sampled real
`sonic.chat_sessions.sandbox_history` data and found a genuine, unresolved
ambiguity: every entry carries `killed_at` (always) + `kill_reason` (always),
but only ~38% of entries also carry a `sandbox_id`/`started_at` pair; the
other ~62% carry `sandbox_id: None` and have NO `started_at` key at all. T1
could not determine from its own sample whether a `sandbox_id=None` kill
means "no sandbox was actually alive at that point" (safe as 0 uptime) or "a
real sandbox whose creation event wasn't recorded" (unknown non-zero uptime,
must block per R5) -- and flagged this explicitly as this ticket's job to
resolve BEFORE finalizing the parser.

This ticket ran four further live, read-only queries against the same Sonic
connection to find a corroborating signal (not just re-confirm the same two
counts T1 already had):

1. `kill_reason` distribution split by `sandbox_id IS NOT NULL`:
     (has_sandbox_id=False, kill_reason='session_inactive', n=1010)
     (has_sandbox_id=True,  kill_reason='session_inactive', n=591)
     (has_sandbox_id=True,  kill_reason='session_idle_swept', n=24)
   Every single `sandbox_id=None` entry (1010/1010) carries
   `kill_reason='session_inactive'` and NO other value -- this alone is not
   fully distinguishing (591 real entries share the same reason string), but
   combined with (2)-(4) below it is part of a consistent picture.

2. Ordering: for every session with BOTH a real (`sandbox_id` present) entry
   immediately followed by a `sandbox_id=None` entry (47 real occurrences
   sampled), the `None` entry's `killed_at` is NEVER earlier than the prior
   real entry's `killed_at` (0/47 violations) -- a `None` entry never falls
   inside, or before, a still-open real sandbox's own lifetime. It always
   occurs strictly AFTER the previous real sandbox had already been killed.

3. Cadence: the gap from a real entry's `killed_at` to the immediately-
   following `None` entry's `killed_at` (47 samples) has a MINIMUM of 36.3
   minutes and clusters tightly at small, round multiples of ~10 minutes
   (40, 40, 40, 40, 40, 40, 40.2, 50, 50, 50, 60, 60, 60, 60, 60, ... minutes
   -- histogram bucketed to the nearest 10 minutes: 40->7, 50->3, 60->5,
   70->1, 80->4, 90->1, 100->4, ...). `None`-to-`None` consecutive gaps
   (181 samples) show the identical clustering (median 150 min, min 30.2
   min). This is the signature of a periodic idle-sweep/poll job that fires
   on a fixed cadence and logs a "kill" entry EVERY time it runs, whether or
   not a sandbox actually exists to kill -- not the signature of an
   arbitrarily-timed real sandbox creation whose start event was merely lost.

4. 754 of 1242 sessions with any `sandbox_history` (~61%, re-verified
   2026-07-24 during this bug-fix pass -- corrects an earlier transposed
   figure that had swapped this count with the complementary one below) have
   EXCLUSIVELY `sandbox_id=None` entries -- i.e. entire sessions that, across
   their whole observed history, never once show a real sandbox, yet are
   repeatedly "killed" by the same sweep on the same cadence as (3). The
   remaining 488 of 1242 sessions (~39%) show at least one entry with a real
   `sandbox_id`/`started_at` pair. If the all-None sessions were real
   sandboxes with lost creation records, we would expect at least some of
   them to also show OTHER corroborating signs of a live sandbox (e.g.
   `chat_sessions.current_sandbox_id` populated) -- checked directly (query 3
   in this ticket's investigation script): EVERY session with any
   sandbox_history has `current_sandbox_id IS NULL` at query time, so that
   particular column carries no additional signal either way, but nothing
   else in the schema corroborates "a real sandbox existed" for the all-None
   sessions.

CLASSIFICATION RULE applied by `resolve_e2b_uptime_hours` below, per this
finding: a `sandbox_history` entry with `sandbox_id IS None` AND
`kill_reason == "session_inactive"` AND no `started_at` key is treated as a
periodic "checked for a live sandbox, found none" sweep marker -- it
contributes exactly 0 uptime seconds, and is safe to include in a computed
(not blocked) result. A confirmed-shape entry (`sandbox_id` + `started_at`
both present) contributes its clipped epoch-diff, per R4. ANY entry that
matches neither of these two confirmed shapes (e.g. `sandbox_id=None` with a
`kill_reason` other than `session_inactive`, a `sandbox_id` present without a
`started_at`, a missing `killed_at`, or an unparseable timestamp) is treated
as a genuinely unexpected shape and BLOCKS the whole `e2b` slice for the run,
per R5 -- never a silently fabricated 0 or a silently dropped entry.

The exact queries this finding rests on are preserved in this ticket's
completion report (not duplicated verbatim here to keep this module focused
on the compute logic); re-run them against a live read-only Sonic connection
to independently re-verify before relying on this classification in a
higher-stakes context than this dashboard's own honesty bar.

--------------------------------------------------------------------------
DG-E2B-SHAPE-STILL-OPEN -- fix, 2026-07-24
--------------------------------------------------------------------------
Live re-verification (2026-03-17, all 13 real in-scope orgs) surfaced a
THIRD real entry shape the classification above didn't yet cover: a
currently-open (not-yet-killed) sandbox -- `sandbox_id` + `started_at`
present, no `killed_at` key at all. This is expected, permanent, everyday
data (Sonic orgs run sandboxes continuously), NOT the unconfirmed-shape
error case it was previously (incorrectly) routed into. plan.md C5 always
specified this case explicitly: "an entry with no kill (still alive) clips
`end` to `day_end` (or `now` for the current day)". `_entry_uptime_seconds`
now treats `sandbox_id`+`started_at` present with `killed_at`
absent/null as CONFIRMED-shape variant 3: clip `end` to `min(day_end, now)`
and compute the normal overlap -- never an error, never a block. See that
function + `resolve_e2b_uptime_hours` for the still-genuinely-unparseable
cases that continue to block.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Callable, Dict, Iterable, List, Optional, Tuple

# T8/ADR-0027: single canonical source for the R5 exclusion, imported (not
# redeclared) exactly like `app.compute.vendor_saas` does.
from app.compute.org_scope import R5_EXCLUDED_ORG_IDS as EXCLUDED_ORG_IDS

# Rate constants -- module-level, with a provenance comment each (plan.md C5).
#
# STALENESS GUARD (#8, 2026-07-26 audit): unlike Azure's adapter, which polls
# prices.azure.com live, neither vendor here has a machine-checkable pricing
# API to poll -- Parallel.ai's rate is a tier off a docs.parallel.ai pricing
# PAGE (confirmed by hand, not an API response), and E2B's isn't a public
# price at all: it's this org's own per-hour cost derived from a template
# spec in a SIBLING repo (~/propel/sonic-be/e2b/build.prod.ts), so there is
# nothing external to fetch. A real live-fetch integration (the audit's own
# suggested fix) isn't available for either vendor -- so instead,
# RATE_LAST_VERIFIED_DATE + RATE_STALENESS_LIMIT_DAYS below give the same
# protection the audit was actually after ("a vendor price change silently
# skews cost_fact rows until someone manually notices"): once the limit
# elapses, tests/test_vendor_usage.py::test_rates_have_not_gone_stale FAILS,
# forcing a conscious re-check + bump of the date, rather than a rate drifting
# silently forever.
PARALLEL_AI_RATE_USD = Decimal("0.30")  # "ultra" tier; parallel.ai/pricing + docs.parallel.ai, confirmed 2026-07-24
E2B_RATE_USD_PER_HOUR = Decimal("0.1332")  # propel-ci 2vCPU/2048MiB template, e2b/build.prod.ts

RATE_LAST_VERIFIED_DATE = date(2026, 7, 24)
RATE_STALENESS_LIMIT_DAYS = 120

VENDOR_USAGE_SLICES = ("parallel_ai", "e2b")

# The confirmed-safe "no live sandbox at poll time" marker, per the
# DG-E2B-SHAPE resolution above. Any other `sandbox_id=None` shape is treated
# as unparseable (blocks the slice), never silently folded into this bucket.
_E2B_NULL_SANDBOX_SAFE_KILL_REASON = "session_inactive"


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _quantize_usd(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _scope(in_scope_org_ids: Iterable[str]) -> List[str]:
    return sorted({str(oid) for oid in in_scope_org_ids if str(oid) not in EXCLUDED_ORG_IDS}, key=int)


@dataclass
class CostFactRow:
    """Mirrors `cost_fact` (app/db/migrations/0003_cost_fact.sql,
    widened by 0015), scoped to cost_type='vendor_usage'.
    UNIQUE(org_id, cost_type, vendor_slice, period)."""

    org_id: str
    period: date
    vendor_slice: str
    state: str
    amount_usd: Optional[Decimal]
    method: Optional[str]
    proxy_metric: Optional[str]
    proxy_share: Optional[Decimal]
    blocked_reason: Optional[str]
    run_id: Optional[int]
    computed_at: str
    cost_type: str = "vendor_usage"
    pool_degraded: bool = False  # always False here -- no shared-pool denominator exists for vendor_usage (F-1)

    def __post_init__(self) -> None:
        if self.vendor_slice not in VENDOR_USAGE_SLICES:
            raise ValueError(f"unknown vendor_slice {self.vendor_slice!r}")
        if self.state not in ("computed", "blocked"):
            raise ValueError(f"unknown state {self.state!r}")
        is_blocked = self.state == "blocked"
        if is_blocked != (self.amount_usd is None):
            raise ValueError(
                "CHECK cost_fact_blocked_amount_null violated: "
                f"org={self.org_id} vendor_slice={self.vendor_slice} "
                f"state={self.state!r} amount_usd={self.amount_usd!r}"
            )
        if is_blocked != bool(self.blocked_reason):
            raise ValueError(
                "CHECK cost_fact_blocked_reason_null violated: "
                f"org={self.org_id} vendor_slice={self.vendor_slice} "
                f"state={self.state!r} blocked_reason={self.blocked_reason!r}"
            )


# --------------------------------------------------------------------------
# Parallel.ai -- task_count(day) x $0.30
# --------------------------------------------------------------------------

def resolve_parallel_ai_task_counts(
    sonic_db, in_scope_org_ids: Iterable[str], day: date,
) -> Tuple[Dict[str, int], Optional[str]]:
    """Returns ({org_id: task_count}, source_unavailable_reason).

    `sonic_db.get_parallel_ai_task_counts` is one batched call over
    `[day, day+1)`, mirroring `resolve_fathom_words`'s "no partial result to
    trust on a read error" posture: any exception blocks the WHOLE slice for
    every in-scope org for this day, rather than fabricating a partial
    per-org retry loop here. An org with no qualifying rows this day is a
    real, measured `0` (R2) -- distinct from a global read failure.
    """
    scoped = _scope(in_scope_org_ids)
    day_start = day
    day_end = day + timedelta(days=1)

    try:
        counts = sonic_db.get_parallel_ai_task_counts(day_start, day_end)
    except Exception as exc:  # noqa: BLE001 -- deliberately broad: any Sonic read failure blocks the slice
        return {}, f"Sonic read error while fetching Parallel.ai task counts: {exc}"

    org_counts: Dict[str, int] = {oid: 0 for oid in scoped}
    for org_id, count in counts.items():
        org_id = str(org_id)
        if org_id not in org_counts:
            continue
        org_counts[org_id] += int(count)
    return org_counts, None


def compute_parallel_ai_slice(
    period: date,
    in_scope_org_ids: Iterable[str],
    counts_by_org: Dict[str, int],
    run_id: Optional[int] = None,
    *,
    source_unavailable_reason: Optional[str] = None,
    now_fn: Callable[[], str] = _utc_now_iso,
) -> List[CostFactRow]:
    """One row per in-scope org (R5-excluded orgs dropped, R11): computed
    `amount_usd = task_count x $0.30` (quantized to cents), or -- when
    `source_unavailable_reason` is set -- every in-scope org's row is
    Blocked with that reason instead (per-slice independence: the `e2b`
    slice is a completely separate resolve/compute call, R10). Zero usage is
    a real, measured `$0.00`, never Blocked (R1/R10)."""
    scoped = _scope(in_scope_org_ids)
    computed_at = now_fn()

    if source_unavailable_reason:
        return [
            CostFactRow(
                org_id=oid, period=period, vendor_slice="parallel_ai", state="blocked",
                amount_usd=None, method="usage_x_published_rate", proxy_metric="task_count",
                proxy_share=None, blocked_reason=source_unavailable_reason,
                run_id=run_id, computed_at=computed_at,
            )
            for oid in scoped
        ]

    rows: List[CostFactRow] = []
    for oid in scoped:
        count = counts_by_org.get(oid, 0)
        amount = _quantize_usd(Decimal(count) * PARALLEL_AI_RATE_USD)
        rows.append(CostFactRow(
            org_id=oid, period=period, vendor_slice="parallel_ai", state="computed",
            amount_usd=amount, method="usage_x_published_rate", proxy_metric="task_count",
            proxy_share=None, blocked_reason=None, run_id=run_id, computed_at=computed_at,
        ))
    return rows


# --------------------------------------------------------------------------
# E2B -- uptime_hours(day) x $0.1332, DG-E2B-SHAPE-resolved parser
# --------------------------------------------------------------------------

def _parse_iso8601(ts: str) -> datetime:
    # Sample timestamps are ISO-8601 with a trailing "Z" (e.g.
    # "2026-05-29T08:49:00.130Z"), which `datetime.fromisoformat` (< 3.11)
    # does not accept directly -- normalize "Z" -> "+00:00" first.
    return datetime.fromisoformat(ts.replace("Z", "+00:00"))


def _entry_uptime_seconds(
    entry: dict, day_start: datetime, day_end: datetime, now: Optional[datetime] = None,
) -> Decimal:
    """Returns the within-`[day_start, day_end)` clipped uptime contribution
    of ONE raw `sandbox_history` entry, in seconds, per the DG-E2B-SHAPE
    classification rule (module docstring) plus the still-open-sandbox case
    (2026-07-24 fix, plan.md C5: "an entry with no kill (still alive) clips
    `end` to `day_end` (or `now` for the current day)"). Raises `ValueError`
    for any entry shape that does not match one of the confirmed variants --
    the caller treats that as "unparseable" and blocks the slice (R5), never
    silently drops or zeros the entry.
    """
    if not isinstance(entry, dict):
        raise ValueError(f"sandbox_history entry is not a JSON object: {entry!r}")

    allowed_keys = {"killed_at", "kill_reason", "sandbox_id", "started_at"}
    extra_keys = set(entry.keys()) - allowed_keys
    if extra_keys:
        raise ValueError(f"sandbox_history entry has unexpected key(s): {sorted(extra_keys)}")

    sandbox_id = entry.get("sandbox_id")
    kill_reason = entry.get("kill_reason")
    killed_at_raw = entry.get("killed_at")  # absent key AND explicit JSON null both -> None here

    if killed_at_raw is None:
        # Still-open case (2026-07-24 live-data fix): a real, currently-
        # running sandbox -- `sandbox_id` + `started_at` present, no
        # `killed_at` yet. This is NOT an error per plan.md C5's explicit
        # instruction (previously mis-implemented as a global block, see
        # DG-E2B-SHAPE-STILL-OPEN below) -- clip its effective `end` to
        # `min(day_end, now)` and fall through to the normal overlap math.
        if sandbox_id is not None and "started_at" in entry:
            started_at = _parse_iso8601(entry["started_at"])
            now_dt = now if now is not None else datetime.now(timezone.utc)
            start = started_at
            end = min(day_end, now_dt)
        else:
            # No confirmed "still alive" shape: a missing/null `killed_at`
            # combined with anything other than a real sandbox_id+started_at
            # pair has never been observed live and isn't safe to guess
            # (e.g. a sweep marker is ALWAYS observed WITH a `killed_at` per
            # T1's sample -- a sweep marker missing `killed_at` would be a
            # new, unconfirmed shape, not folded into the safe-0 bucket).
            raise ValueError(
                "sandbox_history entry missing 'killed_at' and is not a confirmed still-alive shape "
                f"(sandbox_id={sandbox_id!r}, 'started_at' in entry={'started_at' in entry}) -- "
                "unconfirmed shape, not blocked-safe to guess"
            )
    else:
        killed_at = _parse_iso8601(killed_at_raw)

        if sandbox_id is not None:
            # Confirmed-shape variant 1: a real, already-killed sandbox lifecycle.
            if "started_at" not in entry:
                raise ValueError(
                    f"sandbox_history entry has sandbox_id={sandbox_id!r} but no started_at "
                    "-- co-occurrence assumption (T1's 886-entry sample, 0 mismatches) violated"
                )
            started_at = _parse_iso8601(entry["started_at"])
            start = min(started_at, killed_at)
            end = max(started_at, killed_at)
        elif kill_reason == _E2B_NULL_SANDBOX_SAFE_KILL_REASON and "started_at" not in entry:
            # Confirmed-shape variant 2 (DG-E2B-SHAPE resolution): periodic
            # "no live sandbox to kill" sweep marker -- 0 uptime by construction,
            # never a guessed non-zero.
            return Decimal("0")
        else:
            # Neither confirmed shape -- e.g. sandbox_id=None with an
            # unclassified kill_reason, or a started_at key present alongside a
            # None sandbox_id. Never seen live; do not guess.
            raise ValueError(
                f"sandbox_history entry does not match either DG-E2B-SHAPE-confirmed variant: "
                f"sandbox_id={sandbox_id!r} kill_reason={kill_reason!r} keys={sorted(entry.keys())}"
            )

    overlap_start = max(start, day_start)
    overlap_end = min(end, day_end)
    if overlap_end <= overlap_start:
        return Decimal("0")
    return Decimal(str((overlap_end - overlap_start).total_seconds()))


def resolve_e2b_uptime_hours(
    sonic_db, in_scope_org_ids: Iterable[str], day: date,
    *, now_fn: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
) -> Tuple[Dict[str, Decimal], Optional[str]]:
    """Returns ({org_id: uptime_hours}, source_unavailable_reason).

    Calls `sonic_db.get_e2b_sandbox_histories(scoped)` (one batched read),
    then computes per-org uptime via a per-entry epoch-diff clipped to
    `[day_start, day_end)` (R4), per `_entry_uptime_seconds`'s
    DG-E2B-SHAPE-resolved classification rule (including the still-open-
    sandbox case, which clips to `min(day_end, now)` and is NOT an error --
    2026-07-24 fix). A Sonic read error OR a genuinely unparseable/unexpected
    entry shape (`_entry_uptime_seconds` raising `ValueError`) blocks the
    WHOLE `e2b` slice for every in-scope org this day -- never a silent
    per-entry `0` for a shape this module cannot confidently classify (R5).

    2026-07-24 GLOBAL-vs-PER-ORG BLOCKING re-check (per this bug-fix's
    instructions): kept GLOBAL, unchanged, deliberately. plan.md C5 states
    this resolver's contract verbatim as "an unparseable/unexpected entry
    shape -> `({}, reason)`" -- a single reason for the whole call, mirroring
    `resolve_parallel_ai_task_counts`'s "no partial result to trust on a read
    error" posture. R10's per-slice-independence guarantee ("parallel_ai and
    e2b block independently... a Sonic read failure for one slice blocks
    only that slice, not the other") is stated at the SLICE granularity, not
    per-org-within-a-slice; nothing in spec.md/plan.md asks for per-org
    scoping inside one resolver's single batched read. Narrowing to per-org
    here would be a real, uncalled-for design change beyond this ticket's
    scope (see task instructions: "if this is a materially different design
    change... keep it scoped/minimal and document reasoning"). Practically,
    this fix already eliminates the actual production trigger -- a live,
    not-yet-killed sandbox is no longer treated as unparseable at all, so it
    can no longer cause ANY block (global or per-org). What remains global is
    only the case R5 explicitly wants blocked hard: a truly unrecognized
    shape, where guessing which single org's figure to silently zero instead
    of blocking would itself be a fabrication risk.
    """
    scoped = _scope(in_scope_org_ids)
    day_start = datetime.combine(day, time.min, tzinfo=timezone.utc)
    day_end = day_start + timedelta(days=1)
    now = now_fn()

    try:
        histories = sonic_db.get_e2b_sandbox_histories(scoped)
    except Exception as exc:  # noqa: BLE001 -- deliberately broad: any Sonic read failure blocks the slice
        return {}, f"Sonic read error while fetching E2B sandbox_history: {exc}"

    org_uptime_seconds: Dict[str, Decimal] = {oid: Decimal("0") for oid in scoped}
    for org_id, sessions in histories.items():
        org_id = str(org_id)
        if org_id not in org_uptime_seconds:
            continue
        # `sonic_db.get_e2b_sandbox_histories` returns {org_id: [session,
        # ...]} where each `session` is ITSELF the raw list of per-entry
        # dicts for one `sonic.chat_sessions.sandbox_history` array (see its
        # docstring + `test_sonic_source_adapters.py`'s
        # `test_get_e2b_sandbox_histories_returns_raw_arrays_per_org`) --
        # a list of sessions, each a list of entries, not a flat list of
        # entries. Iterate one level deeper accordingly.
        for entries in sessions:
            for entry in entries:
                try:
                    org_uptime_seconds[org_id] += _entry_uptime_seconds(entry, day_start, day_end, now)
                except ValueError as exc:
                    return {}, (
                        f"E2B sandbox_history entry shape unparseable for org {org_id} on "
                        f"{day.isoformat()}: {exc} -- blocked per R5 rather than fabricating a "
                        "figure (see DG-E2B-SHAPE resolution in this module's docstring)"
                    )

    return {oid: seconds / Decimal("3600") for oid, seconds in org_uptime_seconds.items()}, None


def compute_e2b_slice(
    period: date,
    in_scope_org_ids: Iterable[str],
    uptime_hours_by_org: Dict[str, Decimal],
    run_id: Optional[int] = None,
    *,
    source_unavailable_reason: Optional[str] = None,
    now_fn: Callable[[], str] = _utc_now_iso,
) -> List[CostFactRow]:
    """Mirrors `compute_parallel_ai_slice`'s shape exactly: computed
    `amount_usd = uptime_hours x $0.1332` (quantized to cents), or every
    in-scope org Blocked with `source_unavailable_reason` when set."""
    scoped = _scope(in_scope_org_ids)
    computed_at = now_fn()

    if source_unavailable_reason:
        return [
            CostFactRow(
                org_id=oid, period=period, vendor_slice="e2b", state="blocked",
                amount_usd=None, method="usage_x_published_rate", proxy_metric="uptime_hours",
                proxy_share=None, blocked_reason=source_unavailable_reason,
                run_id=run_id, computed_at=computed_at,
            )
            for oid in scoped
        ]

    rows: List[CostFactRow] = []
    for oid in scoped:
        uptime_hours = uptime_hours_by_org.get(oid, Decimal("0"))
        amount = _quantize_usd(Decimal(uptime_hours) * E2B_RATE_USD_PER_HOUR)
        rows.append(CostFactRow(
            org_id=oid, period=period, vendor_slice="e2b", state="computed",
            amount_usd=amount, method="usage_x_published_rate", proxy_metric="uptime_hours",
            proxy_share=None, blocked_reason=None, run_id=run_id, computed_at=computed_at,
        ))
    return rows


# --------------------------------------------------------------------------
# Public top-level entry point
# --------------------------------------------------------------------------

def compute_vendor_usage_slices(
    sonic_db,
    period: date,
    in_scope_org_ids: Iterable[str],
    run_id: Optional[int] = None,
) -> List[CostFactRow]:
    """Top-level entry point, intended to be called by the orchestrator's
    per-cell producer (mirrors `compute_vendor_saas_slices`'s shape, MINUS
    `conn`, the manual-bill gate, and any proxy denominator -- neither
    exists for direct usage x rate billing, F-1).

    Re-derives the domain-scoped in-scope set defensively via `org_scope.
    resolve_in_scope_org_ids` (same belt-and-suspenders pattern
    `compute_vendor_saas_slices` uses), intersected with the caller-supplied
    `in_scope_org_ids` (narrowing only). `parallel_ai` and `e2b` are
    resolved via two entirely independent Sonic reads (R10): a failure in
    one never affects the other.

    R12/ADR-0011: RETURNS records; never writes `cost_fact`. No
    `result_sink`/informational-org path -- out of scope for `vendor_usage`
    this round (ADR-0038 SS4's posture applies here too).
    """
    from app.compute.org_scope import resolve_in_scope_org_ids

    domain_scoped_org_ids = set(resolve_in_scope_org_ids(sonic_db))
    scoped_in_scope_org_ids = sorted(
        {str(oid) for oid in in_scope_org_ids} & domain_scoped_org_ids, key=int
    )

    # `period` is the day this run targets (vendor_usage is day-grain, R9/
    # ADR-0031) -- vendor_usage carries no month-string convention mismatch
    # the way vendor_saas's Fathom/Notion resolvers do.
    computed_at = _utc_now_iso()

    counts_by_org, parallel_ai_reason = resolve_parallel_ai_task_counts(
        sonic_db, scoped_in_scope_org_ids, period
    )
    uptime_by_org, e2b_reason = resolve_e2b_uptime_hours(
        sonic_db, scoped_in_scope_org_ids, period
    )

    rows: List[CostFactRow] = []
    rows += compute_parallel_ai_slice(
        period, scoped_in_scope_org_ids, counts_by_org, run_id,
        source_unavailable_reason=parallel_ai_reason, now_fn=lambda: computed_at,
    )
    rows += compute_e2b_slice(
        period, scoped_in_scope_org_ids, uptime_by_org, run_id,
        source_unavailable_reason=e2b_reason, now_fn=lambda: computed_at,
    )
    return rows
