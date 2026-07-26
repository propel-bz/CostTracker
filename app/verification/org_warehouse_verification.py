"""Engineering verification for org -> warehouse-schema mapping (T4, RK3).

Replaces the PoC's `warehouse_schema_for()` domain-stripping derivation
(flagged unconfirmed in poc_org_cost_allocation.py and called out as RK3 in
plan.md: "There are 11 client warehouse schemas ... but 15 orgs, so
derivation is guaranteed wrong for some orgs") with an explicit, evidenced
verification pass against Sonic prod:

  1. `sonic.organisation.domain` is used as an *exact candidate string* --
     not run through any regex/stripping. Live introspection (T4 completion
     report) shows `domain` is already stored in schema-name shape (e.g.
     'tryedencom'), not as a dotted hostname ('tryeden.com' lives in
     `website_url` instead) -- so the PoC's `re.sub(r"[^a-z0-9]", "", ...)`
     was a no-op on this column. That is NOT what makes derivation safe:
     the actual risk RK3 flags -- an org whose candidate string does not
     correspond to a real, *populated* warehouse -- is exactly what this
     module checks for below.
  2. A schema name existing in `pg_namespace` is NOT by itself treated as
     "this org has a warehouse" -- see `verify_org`'s empty-schema branch.
  3. Where available, a direct `org_id` backlink recorded inside the
     candidate schema itself (e.g. `<schema>.customer_journey_websites`) is
     used as corroborating evidence; a *contradicting* backlink blocks the
     auto-map rather than silently trusting the string match.

This module performs no I/O: callers gather `SonicOrg`/`SchemaFacts` from a
live, read-only Sonic connection (see app/cli/verify_org_warehouse_map.py)
and pass them in here, so the verification *decision* is unit-testable
without a database (see tests/test_org_warehouse_map.py).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional

# R5: orgs excluded from every in-scope figure and pool (spec.md R5; plan.md
# C2/C3, "sonic.organisation WHERE active minus the two R5-excluded orgs").
# Fixed by the spec, not derived.
#
# ADR-0027 CORRECTION (qa-engineer retry-2 finding on C1): this module used
# to filter by the legacy hardcoded numeric `R5_EXCLUDED_ORG_IDS_INT =
# {65, 780}` -- a real, live-reproduced bypass on the dev host, where those
# two IDs match ZERO rows (trypropelai is org_id=4 here, not 65) so the
# filter below was a silent no-op and let the R5-excluded org leak straight
# into `in_scope_orgs`'s result for BOTH real callers of this function
# (app/cli/verify_org_warehouse_map.py and app/cli/sc2_coverage_check.py).
# Filtering now matches by DOMAIN (`is_excluded_domain` /
# `R5_EXCLUDED_DOMAINS`, the same environment-portable mechanism
# `app.compute.org_scope.resolve_in_scope_org_ids` already uses) instead of
# a hardcoded numeric org_id, so this module's own in-scope resolution is
# correct on any Sonic instance, not just production. `EXCLUDED_ORG_IDS` is
# kept as a re-export (now unused by `in_scope_orgs` itself) only because
# tests/test_org_warehouse_map.py still imports the name.
from app.compute.org_scope import R5_EXCLUDED_ORG_IDS_INT as EXCLUDED_ORG_IDS
from app.compute.org_scope import is_excluded_domain


@dataclass(frozen=True)
class SonicOrg:
    org_id: int
    domain: str
    name: str
    active: bool


@dataclass(frozen=True)
class SchemaFacts:
    """What live introspection of Sonic prod found for one candidate schema name."""

    exists_in_pg_namespace: bool
    table_count: int
    org_id_backlink: Optional[int] = None  # from customer_journey_websites, if present/unambiguous


@dataclass(frozen=True)
class VerifiedMapping:
    org_id: int
    warehouse_schema: Optional[str]  # None => no-schema state (T4 AC2/AC4)
    evidence: str  # human-readable justification for the audit trail / completion report.
    # NOT written to org_warehouse_map itself -- that table (T5's
    # migration) has no evidence column, only verified_by/verified_at.


def in_scope_orgs(all_orgs: List[SonicOrg]) -> List[SonicOrg]:
    """sonic.organisation WHERE active MINUS the two R5-excluded orgs,
    matched by DOMAIN (ADR-0027), never a hardcoded numeric org_id -- a
    numeric-id filter is a documented no-op against any Sonic instance other
    than production (see the ADR-0027 correction note above `EXCLUDED_ORG_IDS`
    in this module). Every `SonicOrg` this function receives already carries
    `domain` (both real call sites -- verify_org_warehouse_map.py and
    sc2_coverage_check.py -- select it directly off `sonic.organisation`), so
    there is no reason to fall back to the id-based check here."""
    return [o for o in all_orgs if o.active and not is_excluded_domain(o.domain)]


def verify_org(org: SonicOrg, schema_facts: Dict[str, SchemaFacts]) -> VerifiedMapping:
    """Decide org.org_id's warehouse_schema mapping from live-gathered facts.

    `schema_facts` maps a candidate schema name -> SchemaFacts, gathered by
    the caller for org.domain.
    """
    candidate = org.domain
    facts = schema_facts.get(candidate)

    if facts is None or not facts.exists_in_pg_namespace:
        return VerifiedMapping(
            org_id=org.org_id,
            warehouse_schema=None,
            evidence=(
                f"no pg_namespace schema named '{candidate}' (org.domain) exists in Sonic "
                f"prod as of verification time -- recorded as an explicit no-schema state, "
                f"not silently absent and not silently computed as 0 (T4 AC2/AC4)."
            ),
        )

    if facts.table_count == 0:
        return VerifiedMapping(
            org_id=org.org_id,
            warehouse_schema=None,
            evidence=(
                f"pg_namespace schema '{candidate}' exists but contains 0 tables "
                f"(information_schema.tables) -- an empty/placeholder namespace, not an "
                f"ingested client warehouse. Treated as no-schema so storage/shared-infra/"
                f"data-pipeline compute (T10/T11) blocks this org's cell instead of silently "
                f"computing pg_total_relation_size ~= 0 for an org with no real data "
                f"(this is exactly the RK2/RK3 risk one level down)."
            ),
        )

    if facts.org_id_backlink is not None and facts.org_id_backlink != org.org_id:
        return VerifiedMapping(
            org_id=org.org_id,
            warehouse_schema=None,
            evidence=(
                f"pg_namespace schema '{candidate}' exists with {facts.table_count} tables and "
                f"matches org.domain by string, but an org_id backlink recorded inside the "
                f"schema itself ({facts.org_id_backlink}) does NOT match sonic.organisation.id "
                f"({org.org_id}) -- contradicting evidence, NOT auto-mapped on a bare string "
                f"match; recorded as no-schema pending human review, per T4 AC1's "
                f"'engineering verification, not string derivation'."
            ),
        )

    backlink_note = ""
    if facts.org_id_backlink is not None:
        backlink_note = (
            f"; corroborated by an org_id backlink inside the schema itself "
            f"({facts.org_id_backlink}) matching sonic.organisation.id"
        )

    return VerifiedMapping(
        org_id=org.org_id,
        warehouse_schema=candidate,
        evidence=(
            f"pg_namespace schema '{candidate}' exists with {facts.table_count} tables "
            f"(information_schema.tables), matches org.domain exactly{backlink_note}"
        ),
    )


def verify_all(all_orgs: List[SonicOrg], schema_facts: Dict[str, SchemaFacts]) -> List[VerifiedMapping]:
    return [verify_org(o, schema_facts) for o in in_scope_orgs(all_orgs)]
