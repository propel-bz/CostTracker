"""C1 -- In-scope org resolution + R5 exclusion.

Traces: R5 (spec.md); Component C1 (tasks.md, formerly "T8" in plan.md's
component numbering); ADR-0027 (`accepted`). Depends on F4
(`sonic_source_adapters.SonicDB`).

ADR-0027 CORRECTION -- READ BEFORE TOUCHING THIS MODULE
--------------------------------------------------------------------------
An earlier revision of this module (and of `sonic_source_adapters.py`)
excluded org 65/780 by hardcoded numeric `org_id` -- `R5_EXCLUDED_ORG_IDS =
{65, 780}`. ADR-0027 (accepted) found that filter matches **zero rows**
against the dev-host Sonic instance: `trypropelai` exists there as
`org_id=4`, not `65` -- org IDs are Postgres-serial values, independently
assigned per database instance, and simply do not carry over between the
dev and production Sonic connections (the numeric IDs 65/780 were confirmed
specifically against production, notes.md #11, and were never claimed to
hold anywhere else). On the dev host this meant R5's exclusion was a
complete no-op: Propel's own internal/test orgs were not excluded from any
shared-pool ratio -- exactly the distortion R5 exists to prevent.

The correction (ADR-0027 Decision #1), applied throughout this module:
**match by `sonic.organisation.domain`** (`"trypropelai"`, `"propelbz"`),
resolved against the live connection at query time -- correct regardless of
what numeric ID either org happens to have in whichever environment the
code runs against. This is a strict improvement, not a tradeoff: there is
no scenario where hardcoding an environment-specific numeric ID is
preferable to matching the stable, human-meaningful domain name.

Per ADR-0027 Decision #2, the exact in-scope org-COUNT (the spec's "13
orgs" framing) is deferred to V4, verified against real production data --
this module's job for v1 is to correctly apply the domain exclusion against
whatever set of orgs actually exists in the connected environment, not to
produce exactly 13 rows.

THE GAP THIS MODULE CLOSES (qa-engineer's retry-1 finding, pre-ADR-0027)
--------------------------------------------------------------------------
Before this module existed, "the two R5 orgs are excluded from every figure
and pool" was re-derived independently in (at time of writing) six separate
places: `sonic_source_adapters.py`'s own exclusion constant, plus
independently re-declared `EXCLUDED_ORG_IDS` constants in
`app/compute/vendor_saas.py`, `app/compute/storage_shared_infra.py`,
`app/compute/data_pipeline.py`, `app/verification/org_warehouse_verification
.py`, and `app/verification/sc2_coverage.py` -- one of which
(`org_warehouse_verification.py`) used `int` keys while the rest used `str`,
a latent type-mismatch risk. And no function anywhere *resolved* the
in-scope org list from scratch: `app/compute/orchestrator.py` only ever
accepted `in_scope_org_ids` as an externally-supplied parameter.

RETRY-2 CORRECTION (qa-engineer live-reproduced finding on C1)
--------------------------------------------------------------------------
A prior revision of this docstring claimed "every real call path already
applies the correct domain-based filter ... before `in_scope_org_ids` ever
reaches those [five] modules." That claim was FALSE for
`app/verification/org_warehouse_verification.py::in_scope_orgs`: it is not
fed a pre-filtered `in_scope_org_ids` at all -- its two real callers
(`app/cli/verify_org_warehouse_map.py` and `app/cli/sc2_coverage_check.py`)
each fetch the RAW, unfiltered `sonic.organisation` table directly and pass
it straight into `in_scope_orgs`, which then did its own (id-based, thus
no-op-on-dev-host) filtering with no `resolve_in_scope_org_ids` call
anywhere upstream. qa-engineer live-reproduced this on the dev host: org
4 (`trypropelai`) leaked into both CLIs' "in-scope" output. Fixed by making
`in_scope_orgs` itself filter by DOMAIN (`is_excluded_domain`, this
module's own function -- `SonicOrg` already carries `domain` at both call
sites, so no signature change or live `sonic_db` connection was needed
there), instead of the legacy numeric `EXCLUDED_ORG_IDS_INT`. See that
function's own docstring for detail. The "KNOWN RESIDUAL GAP" section below
is updated accordingly: `org_warehouse_verification.py` is no longer one of
the modules relying on the legacy id-based secondary filter.

This module is still the single fix for both problems, updated for
ADR-0027:

  - `R5_EXCLUDED_DOMAINS`: the ONE place the two R5 domains are declared,
    imported from `sonic_source_adapters.R5_EXCLUDED_DOMAINS` (F4's own
    adapter-level constant, already used to filter `SonicDB.get_all_orgs()`
    in SQL) so there is exactly one literal domain pair written down in the
    whole codebase.
  - `resolve_in_scope_org_ids`: the actual AC1 producer -- `sonic
    .organisation WHERE active = true` MINUS the two R5-excluded orgs,
    matched by domain -- built directly on top of F4's
    `SonicDB.get_all_orgs()`. Wired into `app.compute.orchestrator
    .run_orchestrator` as the org-list producer a caller gets for free when
    it doesn't already have one: pass `sonic_db=` and omit
    `in_scope_org_ids=` and the orchestrator resolves it itself, live, every
    run -- never a stale/hardcoded list.

R5's *pool-math* half (excluding the two orgs from both the numerator and
the denominator inside each shared pool) already lives in vendor_saas.py /
storage_shared_infra.py / data_pipeline.py's own `_compute_pool` engines --
this module does not re-implement that arithmetic. What C1 adds on top is:
one place the exclusion is actually derived from (by domain), plus live
verification (see this ticket's completion report) that the org-list half
here and the pool-math half in those three modules agree end-to-end -- a
hand-computed pool ratio for a remaining org, run against the real
production pool function, matches system output with the two excluded orgs
fully excluded from both sides of the ratio.

KNOWN RESIDUAL GAP -- flagged, not silently absorbed
--------------------------------------------------------------------------
Three downstream modules -- `app/compute/vendor_saas.py`,
`app/compute/storage_shared_infra.py`, and `app/compute/data_pipeline.py` --
only ever see a numeric `org_id` (never a `domain`) at their own call sites,
and have no live `sonic_db` connection available there to resolve one.
Their own internal "belt-and-suspenders" re-filter of an
`in_scope_org_ids`/`org_id` value they already receive pre-filtered
(correctly, by domain) from `resolve_in_scope_org_ids` (the three
`app/compute/*` producers) therefore CANNOT be made domain-based without a
signature change to each of those modules -- out of this ticket's scope (C1
is "org resolution + R5 exclusion", not a rewrite of C3/C4's pool
producers). See `R5_EXCLUDED_ORG_IDS` / `R5_EXCLUDED_ORG_IDS_INT` below for
how this is handled: a clearly-labelled legacy, production-only secondary
filter, kept only so those modules keep importing a valid name -- NOT the
authoritative exclusion mechanism, and a documented no-op on any Sonic
instance other than production.

V1 AC4 CORRECTION (qa-engineer live-reproduced finding on V1, 2026-07-19,
fixed 2026-07-20): a prior revision of this section also listed
`app/verification/sc2_coverage.py`'s own internal AC2 cost_fact-row scan as
a fourth module "by design" still comparing against the legacy numeric
`R5_EXCLUDED_ORG_IDS_INT` constant as a smoke test. That was the SAME
vacuous-pass bug class as the RETRY-2 CORRECTION above: on the dev host
`R5_EXCLUDED_ORG_IDS_INT` (`{65, 780}`) never matches the real R5-excluded
org (`org_id=4` there), so `sc2_coverage.py`'s `report.ac2_passed` read True
unconditionally regardless of whether a real leak existed. Fixed:
`sc2_coverage.py`'s AC2 check no longer imports or compares against this
module's numeric constant at all -- it now flags any org_id in the grid
that is not a member of the (already domain-resolved, via
`org_warehouse_verification.in_scope_orgs`) `in_scope_org_ids` it already
receives. `sc2_coverage.py` is therefore NO LONGER one of the modules
relying on the legacy id-based secondary filter described in this section;
see that module's own docstring for detail.

Every real call path now genuinely applies a domain-based filter before an
`in_scope_org_ids`/`org_id` list reaches any of those three: either
`resolve_in_scope_org_ids` (orchestrator-driven paths) or
`org_warehouse_verification.in_scope_orgs` (the CLI paths, fixed in the
RETRY-2 CORRECTION above) -- both anchored on this module's
`R5_EXCLUDED_DOMAINS` / `is_excluded_domain`. This does not reopen the bug
ADR-0027 fixes; it only means each of these three modules' own secondary
defense-in-depth layer is currently production-only.
"""
from __future__ import annotations

from typing import List

from sonic_source_adapters import R5_EXCLUDED_DOMAINS

__all__ = [
    "R5_EXCLUDED_DOMAINS",
    "R5_EXCLUDED_ORG_IDS",
    "R5_EXCLUDED_ORG_IDS_INT",
    "is_excluded_domain",
    "is_excluded",
    "resolve_in_scope_orgs",
    "resolve_in_scope_org_ids",
]


def is_excluded_domain(domain) -> bool:
    """AC1 (ADR-0027): true iff `domain` (as stored on
    `sonic.organisation.domain`) is one of the two R5-excluded orgs' domains.
    This is the authoritative, environment-portable membership check --
    prefer this over any numeric org_id comparison."""
    return domain in R5_EXCLUDED_DOMAINS


def resolve_in_scope_orgs(sonic_db) -> List[dict]:
    """The full-row counterpart to `resolve_in_scope_org_ids` below: the same
    in-scope filter (active orgs minus the two R5-excluded domains), but
    returning the whole `SonicDB.get_all_orgs()` row per org (org_id, domain,
    name) instead of collapsing it down to a bare org_id.

    Added for the org-name gap closure: `app.compute.orchestrator.
    run_orchestrator` calls this (not `resolve_in_scope_org_ids` directly)
    when it needs to resolve the org list live, so it can also persist each
    org's `name` (`app.persistence.org_name.upsert_org_names`) as a side
    effect of this SAME `get_all_orgs()` read -- without this, the name would
    have to be fetched via a second, redundant Sonic query.
    `resolve_in_scope_org_ids` is now defined in terms of this function, so
    both share exactly one `get_all_orgs()` call.
    """
    orgs = sonic_db.get_all_orgs()
    return [o for o in orgs if o.get("domain") not in R5_EXCLUDED_DOMAINS]


def resolve_in_scope_org_ids(sonic_db) -> List[str]:
    """AC1: the canonical in-scope org-id producer -- `sonic.organisation
    WHERE active = true` MINUS the two R5-excluded orgs, matched by DOMAIN
    (ADR-0027), never a hardcoded numeric org_id. The exact resulting count
    is environment-dependent and NOT asserted here (ADR-0027 Decision #2:
    exact in-scope org-count verification against real production data is
    deferred to V4) -- this function's job is to correctly apply the
    exclusion against whatever set of orgs actually exists in the connected
    environment.

    Built on `resolve_in_scope_orgs` above (itself built on `sonic_db.
    get_all_orgs()`, F4's real adapter read, which already applies the R5
    domain filter in its own SQL -- see `sonic_source_adapters.py`'s module
    docstring). This function re-applies the filter in Python too (belt-and-
    suspenders, same pattern the PoC used) so that this one function -- the
    one `app.compute.orchestrator.run_orchestrator` actually calls -- enforces
    R5 even if a future edit ever loosened `get_all_orgs`'s own SQL filter.

    Returns the sorted list of org_id strings, matching
    `SonicDB.get_all_orgs()`'s `org_id` field shape (str).
    """
    orgs = resolve_in_scope_orgs(sonic_db)
    org_ids = {str(o["org_id"]) for o in orgs}
    return sorted(org_ids, key=int)


# --------------------------------------------------------------------------
# LEGACY, PRODUCTION-ONLY NUMERIC-ID VIEW.
#
# Retained ONLY for backward compatibility with modules built before
# ADR-0027 that do their own redundant "belt-and-suspenders" id-based
# re-filter of an `in_scope_org_ids`/`org_id` value they already receive
# pre-filtered (correctly, by domain): `app/compute/vendor_saas.py`,
# `app/compute/storage_shared_infra.py`, `app/compute/data_pipeline.py`
# (fed by `resolve_in_scope_org_ids` above via the orchestrator), and
# `app/verification/sc2_coverage.py`'s own internal AC2 cost_fact-row scan
# (fed by `org_warehouse_verification.in_scope_orgs`, which -- as of the
# RETRY-2 correction in this module's docstring -- now filters by domain
# itself; `sc2_coverage.py`'s AC2 scan additionally, separately, checks
# `cost_fact` rows against these literal production ids as a smoke test,
# by design, not as the in-scope-set gate).
# `app/verification/org_warehouse_verification.py::in_scope_orgs` is NO
# LONGER one of these -- it was fixed to filter by domain directly (see
# that module and this module's RETRY-2 CORRECTION section above); it no
# longer imports or uses this legacy numeric view for its own filtering.
#
# This is a SECONDARY defense-in-depth layer, NOT the authoritative
# exclusion mechanism -- see ADR-0027 and the module docstring's "KNOWN
# RESIDUAL GAP" section. It is intentionally still the literal numeric IDs
# `{65, 780}` (the real, confirmed production org_ids for
# trypropelai/propelbz -- notes.md #11), NOT resolved live, because these
# modules only ever see a numeric org_id (no domain) and have no live
# sonic_db connection available at their call sites to resolve one.
#
# Consequence, flagged explicitly rather than silently absorbed: this
# secondary filter is a harmless NO-OP on any Sonic instance other than
# production (e.g. the dev host, where trypropelai/propelbz have different
# serial org_ids) -- it never ADDS an org back in, it only ever removes, and
# it is redundant with (never a substitute for) the domain-based primary
# filter above, which every real call path now genuinely applies before
# `in_scope_org_ids` reaches these modules. Do not add new call sites
# against these two constants -- use `resolve_in_scope_org_ids` /
# `R5_EXCLUDED_DOMAINS` / `is_excluded_domain` instead.
# --------------------------------------------------------------------------
R5_EXCLUDED_ORG_IDS_INT: frozenset = frozenset({65, 780})
R5_EXCLUDED_ORG_IDS: frozenset = frozenset({"65", "780"})


def is_excluded(org_id) -> bool:
    """DEPRECATED (ADR-0027): true iff org_id (str or int) is one of the
    production org_ids historically assigned to the two R5-excluded orgs.
    Only correct against production; a no-op against any other Sonic
    instance. Prefer `is_excluded_domain` wherever a domain is available,
    and `resolve_in_scope_org_ids` for the real in-scope-set computation."""
    return str(org_id) in R5_EXCLUDED_ORG_IDS
