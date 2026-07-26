"""T29 -- SC2 coverage verification query.

Traces: SC2 (spec.md); Requirement Traceability (plan.md: "cost_fact CHECK +
coverage query over in-scope grid").

WHAT THIS MODULE IS
--------------------------------------------------------------------------
plan.md's Requirement Traceability table names the exact verification
mechanism for SC2: "`cost_fact` CHECK + coverage query over in-scope grid."
The CHECK half already exists (`app/db/migrations/0003_cost_fact.sql`:
state/amount_usd/blocked_reason null-iff-blocked constraints -- these make a
row that is BOTH computed-with-no-amount or blocked-with-an-amount
physically unrepresentable). This module is the "coverage query" half: it
proves, for one period, that every (in-scope org x cost_type x vendor_slice)
combination the grid is supposed to have appears in `cost_fact` EXACTLY
ONCE (T29 AC1: zero missing, zero duplicated, zero unexpected, zero
non-computed/blocked state), and that no row exists for an excluded org
(T29 AC2 / R5).

`SC2_COVERAGE_SQL` is literal SQL qa-engineer can run directly against the
app-owned datastore (psql or any client), independent of this Python
wrapper -- matching plan.md's "coverage query" phrasing exactly.
`evaluate_sc2_coverage` is that same query's result set evaluated against
the AC1/AC2 invariant, factored out from any DB I/O so the invariant logic
itself is unit-testable without a database (see tests/test_sc2_coverage.py)
-- same split `app.verification.org_warehouse_verification` (T4) uses.
`run_sc2_coverage_query` wires the two together against a live connection.

WHAT THIS MODULE DOES NOT DO, AND WHY (READ BEFORE TREATING T29 AS CLOSED)
--------------------------------------------------------------------------
Per T29 AC3 and constitution rule 3 ("no actor marks its own work as
verified"), the developer implementing this ticket does not run this query
against a real production grid and declare AC1/AC2 satisfied -- qa-engineer
does, independently. This module is the tool qa-engineer runs, not a
self-certification, and nothing in this module or its tests asserts that
T29's AC1/AC2 are met.

Separately, and independently of who runs it: as of this writing (see this
ticket's completion report for the full evidence trail) there is no real
current-period grid for anyone to run this query against yet --
- No `APP_DATABASE_URL` is configured (`.env` has none), so there is no
  persistent app-owned Postgres instance. `cost_fact` exists only as a
  migration definition, applied so far only to disposable containers spun
  up for test runs.
- `app/compute/orchestrator.py` (T13) is real, independently-tested code
  (tests/test_orchestrator.py) that correctly enforces the
  computed-or-blocked coverage invariant in memory, but it wires in an
  honest placeholder for infra_storage/infra_shared/data_pipeline
  (`NotYetImplementedCategory`) because T10/T11's pool arithmetic does not
  exist anywhere in this repo yet, blocked on T2's still-unresolved
  ADR-0004 product-owner ruling (tasks.md T2 status: "NOT ACHIEVABLE BY
  DEVELOPER/QA ACTORS", 2 attempts, 2026-07-18).
- `LANGFUSE_PUBLIC_KEY`/`LANGFUSE_SECRET_KEY`/`FATHOM_API_KEY`/
  `NOTION_API_KEY` are all unset in `.env`, so even T9 (llm) and T12
  (vendor_saas) -- which ARE implemented and tested -- would report every
  org Blocked for missing credentials in a live run today, not a real
  Computed figure.
A literal run against today's repo state would therefore technically
satisfy the coverage invariant (every cell computed-or-blocked, zero
fabricated) but VACUOUSLY, with every cell Blocked by construction rather
than by a real per-cell outcome. That is not a meaningful SC2 verification
run, and this module does not claim to have performed one.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Dict, List, Optional, Sequence, Tuple

# Single source of truth for grid shape (13 in-scope orgs x 5 categories,
# vendor_saas expanded to 3 slices), shared with app.compute.orchestrator
# (T13) so this verification query can never silently drift from what the
# orchestrator actually produces.
from app.compute.orchestrator import CATEGORY_SLICES

# R5 / AC2 FIX (V1 AC4, 2026-07-19/20 -- read before touching this again):
# This module used to import `app.compute.org_scope.R5_EXCLUDED_ORG_IDS_INT`
# (the legacy hardcoded `frozenset({65, 780})`, real only against production)
# and flag a row as the AC2/R5 violation iff `org_id in` that frozenset.
# org_scope.py's own docstring documents that constant as "a harmless NO-OP
# on any Sonic instance other than production" -- on this dev host the real
# R5-excluded org is org_id=4 (`trypropelai`, resolved by domain per
# ADR-0027/C1), which is never in {65, 780}. That made `report.ac2_passed`
# read True UNCONDITIONALLY here regardless of whether a real R5 leak
# existed -- the same vacuous-pass failure mode C1's QA pass already found
# and fixed once in `org_warehouse_verification.in_scope_orgs` (see that
# module's RETRY-2 CORRECTION docstring for the precedent).
#
# Fixed: AC2 no longer imports or compares against any hardcoded numeric id.
# `in_scope_org_ids` (this function's own parameter, below) already arrives
# domain-resolved -- its one real caller
# (`app/cli/sc2_coverage_check.py::fetch_in_scope_org_ids`) builds it via
# `org_warehouse_verification.in_scope_orgs`, which filters by
# `is_excluded_domain` (org_scope.py), not by numeric id. So any org_id
# present in the grid that is NOT a member of that domain-resolved in-scope
# set is now the AC2/R5 violation signal -- correct on every environment,
# not just production, and requires no new parameter since
# `in_scope_org_ids` was already threaded through that call site.
CoverageKey = Tuple[int, str, Optional[str]]

# The literal SQL this module evaluates. No WHERE org_id filter on purpose --
# T29 AC2 requires PROVING every domain-excluded R5 org has zero rows, which
# requires scanning every org present for the period, not just the expected
# in-scope set.
SC2_COVERAGE_SQL = """
    SELECT org_id, cost_type, vendor_slice, state, amount_usd, count(*) AS n
    FROM cost_fact
    WHERE period = %(period)s
    GROUP BY org_id, cost_type, vendor_slice, state, amount_usd
"""


@dataclass
class SC2CoverageReport:
    period: date
    in_scope_org_ids: Tuple[int, ...]
    # AC1 violations
    missing: List[CoverageKey] = field(default_factory=list)
    duplicated: Dict[CoverageKey, int] = field(default_factory=dict)
    unexpected_in_scope: List[CoverageKey] = field(default_factory=list)
    bad_state_rows: List[Tuple[int, str, Optional[str], str]] = field(default_factory=list)
    zero_dollar_not_computed_rows: List[Tuple[int, str, Optional[str], str, object]] = field(
        default_factory=list
    )
    # AC2 violation (R5): rows whose org_id is not a member of the
    # domain-resolved in_scope_org_ids this report was built from.
    excluded_org_rows: List[CoverageKey] = field(default_factory=list)

    @property
    def ac1_passed(self) -> bool:
        return not (
            self.missing
            or self.duplicated
            or self.unexpected_in_scope
            or self.bad_state_rows
            or self.zero_dollar_not_computed_rows
        )

    @property
    def ac2_passed(self) -> bool:
        return not self.excluded_org_rows

    @property
    def passed(self) -> bool:
        return self.ac1_passed and self.ac2_passed

    def summary(self) -> str:
        if self.passed:
            return (
                f"SC2 coverage PASSED for period={self.period}: "
                f"{len(self.in_scope_org_ids)} in-scope orgs, "
                f"{len(self.in_scope_org_ids) * sum(len(v) for v in CATEGORY_SLICES.values())} "
                "expected cells, zero missing/duplicated/unexpected/malformed, "
                "zero rows for any org outside the domain-resolved in-scope set (R5)."
            )
        lines = [f"SC2 coverage FAILED for period={self.period}:"]
        if self.missing:
            lines.append(f"  missing cells ({len(self.missing)}): {sorted(self.missing)}")
        if self.duplicated:
            lines.append(f"  duplicated cells: {self.duplicated}")
        if self.unexpected_in_scope:
            lines.append(f"  unexpected in-scope cells: {sorted(self.unexpected_in_scope)}")
        if self.bad_state_rows:
            lines.append(f"  rows with state not in (computed, blocked): {self.bad_state_rows}")
        if self.zero_dollar_not_computed_rows:
            lines.append(
                f"  $0.00 rows NOT state='computed' (silent-zero bug): "
                f"{self.zero_dollar_not_computed_rows}"
            )
        if self.excluded_org_rows:
            lines.append(
                f"  R5 VIOLATION -- rows present for orgs outside the domain-resolved "
                f"in-scope set: {sorted(self.excluded_org_rows)}"
            )
        return "\n".join(lines)


def evaluate_sc2_coverage(
    rows: Sequence[Tuple[int, str, Optional[str], str, object, int]],
    *,
    in_scope_org_ids: Sequence[int],
    period: date,
) -> SC2CoverageReport:
    """Pure evaluation of SC2_COVERAGE_SQL's result rows against T29's
    AC1 (every in-scope cell computed-or-blocked exactly once, no fabricated
    $0.00) and AC2 (the two R5-excluded orgs have zero rows -- caller-supplied
    `in_scope_org_ids` IS the domain-resolved set (ADR-0027/C1), so any
    org_id seen here that is not a member of it is the AC2/R5 violation;
    see the module-level comment above `CoverageKey` for the V1 AC4 fix
    history). `rows` is
    (org_id, cost_type, vendor_slice, state, amount_usd, count) tuples --
    exactly SC2_COVERAGE_SQL's projection, grouped -- so this function never
    touches a database connection and is fully exercisable with synthetic
    fixtures (tests/test_sc2_coverage.py).
    """
    in_scope = frozenset(int(oid) for oid in in_scope_org_ids)
    expected: set = {
        (oid, cost_type, slice_)
        for oid in in_scope
        for cost_type, slices in CATEGORY_SLICES.items()
        for slice_ in slices
    }

    report = SC2CoverageReport(period=period, in_scope_org_ids=tuple(sorted(in_scope)))
    seen_in_scope: Dict[CoverageKey, int] = {}

    for org_id, cost_type, vendor_slice, state, amount_usd, n in rows:
        org_id = int(org_id)
        key: CoverageKey = (org_id, cost_type, vendor_slice)

        if org_id not in in_scope:
            # AC2 (R5): org_id is not a member of the domain-resolved
            # in-scope set this function was called with -- this row alone
            # is the violation -- do not also fold it into AC1's
            # expected/unexpected accounting (that accounting is for
            # combos *within* the in-scope grid; an org that shouldn't be
            # in cost_fact at all is always an AC2 finding, never AC1's).
            report.excluded_org_rows.append(key)
            continue

        seen_in_scope[key] = seen_in_scope.get(key, 0) + n

        if state not in ("computed", "blocked"):
            report.bad_state_rows.append((org_id, cost_type, vendor_slice, state))

        # Defense in depth: cost_fact's CHECK constraints already make
        # state='blocked' AND amount_usd IS NOT NULL physically
        # unrepresentable, so this branch should be unreachable against a
        # real cost_fact table. Checked anyway so this query is a correct,
        # freestanding proof of R2/SC2's silent-$0.00 invariant even if
        # ever pointed at a row that bypassed the CHECK (e.g. a raw insert
        # against a differently-migrated database).
        if amount_usd is not None and amount_usd == 0 and state != "computed":
            report.zero_dollar_not_computed_rows.append(
                (org_id, cost_type, vendor_slice, state, amount_usd)
            )

        if key not in expected:
            report.unexpected_in_scope.append(key)

    report.missing = sorted(expected - set(seen_in_scope))
    report.duplicated = {k: n for k, n in seen_in_scope.items() if n > 1}
    return report


def run_sc2_coverage_query(
    conn, *, in_scope_org_ids: Sequence[int], period: date
) -> SC2CoverageReport:
    """Execute SC2_COVERAGE_SQL against a live connection to the app-owned
    datastore and evaluate the result. This is the function T29 AC3 assigns
    to qa-engineer, not the implementer -- see module docstring.
    """
    with conn.cursor() as cur:
        cur.execute(SC2_COVERAGE_SQL, {"period": period})
        rows = cur.fetchall()
    return evaluate_sc2_coverage(rows, in_scope_org_ids=in_scope_org_ids, period=period)
