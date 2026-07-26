"""Persistence for `internal_org_cost_fact` -- org 65/780's own INFORMATIONAL
cost figures (additive/informational design (a); see `app.compute.
internal_org_cost`'s module docstring for the full design rationale and
`app/db/migrations/0014_internal_org_cost_fact.sql`'s header for why this is
a SEPARATE table rather than a reuse of `cost_fact`).

Mirrors `app.persistence.records.CostFactRecord` / `app.persistence.
cost_fact.upsert_cost_facts` closely (same computed-XOR-blocked invariant,
same two-partial-unique-index upsert-on-conflict pattern) -- deliberately NOT
the same table or the same writer function, so this can never accidentally
be reached by any of `cost_fact`'s existing callers/queries.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Optional, Sequence

VALID_ORG_IDS = (65, 780)
VALID_COST_TYPES = ("llm", "infra_storage", "infra_shared", "data_pipeline", "vendor_saas")
VENDOR_SAAS_SLICES = ("fathom", "notion", "hubspot")
LLM_VENDOR_SLICES = ("openai", "anthropic")
VALID_VENDOR_SLICES = VENDOR_SAAS_SLICES + LLM_VENDOR_SLICES
VALID_STATES = ("computed", "blocked")


class InternalOrgCostFactValidationError(ValueError):
    pass


@dataclass(frozen=True)
class InternalOrgCostFactRecord:
    """One informational computed-or-blocked outcome for org 65/780. Same
    computed-XOR-blocked discipline as `CostFactRecord` (R2's invariant,
    applied here for consistency even though these rows never feed a
    customer-facing pool)."""

    org_id: int
    cost_type: str
    period: date
    state: str
    vendor_slice: Optional[str] = None
    amount_usd: Optional[Decimal] = None
    method: Optional[str] = None
    proxy_metric: Optional[str] = None
    proxy_share: Optional[Decimal] = None
    blocked_reason: Optional[str] = None

    def __post_init__(self) -> None:
        if int(self.org_id) not in VALID_ORG_IDS:
            raise InternalOrgCostFactValidationError(
                f"internal_org_cost_fact is only for org_id in {VALID_ORG_IDS}, got {self.org_id!r}"
            )
        if self.cost_type not in VALID_COST_TYPES:
            raise InternalOrgCostFactValidationError(f"invalid cost_type: {self.cost_type!r}")
        if self.vendor_slice is not None and self.vendor_slice not in VALID_VENDOR_SLICES:
            raise InternalOrgCostFactValidationError(f"invalid vendor_slice: {self.vendor_slice!r}")

        if self.cost_type == "vendor_saas":
            if self.vendor_slice not in VENDOR_SAAS_SLICES:
                raise InternalOrgCostFactValidationError(
                    f"vendor_saas requires vendor_slice in {VENDOR_SAAS_SLICES}, got {self.vendor_slice!r}"
                )
        elif self.cost_type == "llm":
            if self.vendor_slice not in LLM_VENDOR_SLICES:
                raise InternalOrgCostFactValidationError(
                    f"llm requires vendor_slice in {LLM_VENDOR_SLICES}, got {self.vendor_slice!r}"
                )
        elif self.vendor_slice is not None:
            raise InternalOrgCostFactValidationError(
                f"{self.cost_type!r} must not carry a vendor_slice, got {self.vendor_slice!r}"
            )

        if self.state not in VALID_STATES:
            raise InternalOrgCostFactValidationError(f"invalid state: {self.state!r}")
        if self.state == "blocked":
            if self.amount_usd is not None:
                raise InternalOrgCostFactValidationError("a blocked record must not carry amount_usd")
            if not self.blocked_reason:
                raise InternalOrgCostFactValidationError("a blocked record must carry a blocked_reason")
        else:
            if self.amount_usd is None:
                raise InternalOrgCostFactValidationError("a computed record must carry amount_usd")
            if self.blocked_reason:
                raise InternalOrgCostFactValidationError("a computed record must not carry a blocked_reason")


_COLUMNS_SQL = """
    org_id, cost_type, vendor_slice, period, state, amount_usd,
    method, proxy_metric, proxy_share, blocked_reason, run_id, computed_at
"""

_VALUES_SQL = """
    %(org_id)s, %(cost_type)s, %(vendor_slice)s, %(period)s, %(state)s, %(amount_usd)s,
    %(method)s, %(proxy_metric)s, %(proxy_share)s, %(blocked_reason)s, %(run_id)s, now()
"""

_DO_UPDATE_SQL = """
    state = EXCLUDED.state,
    amount_usd = EXCLUDED.amount_usd,
    method = EXCLUDED.method,
    proxy_metric = EXCLUDED.proxy_metric,
    proxy_share = EXCLUDED.proxy_share,
    blocked_reason = EXCLUDED.blocked_reason,
    run_id = EXCLUDED.run_id,
    computed_at = now()
"""

_UPSERT_VENDOR_SQL = f"""
    INSERT INTO internal_org_cost_fact ({_COLUMNS_SQL}) VALUES ({_VALUES_SQL})
    ON CONFLICT (org_id, cost_type, vendor_slice, period) WHERE vendor_slice IS NOT NULL
    DO UPDATE SET {_DO_UPDATE_SQL}
    RETURNING (xmax = 0) AS inserted
"""

_UPSERT_NON_VENDOR_SQL = f"""
    INSERT INTO internal_org_cost_fact ({_COLUMNS_SQL}) VALUES ({_VALUES_SQL})
    ON CONFLICT (org_id, cost_type, period) WHERE vendor_slice IS NULL
    DO UPDATE SET {_DO_UPDATE_SQL}
    RETURNING (xmax = 0) AS inserted
"""


def _params(rec: InternalOrgCostFactRecord, run_id: Optional[int]) -> dict:
    return {
        "org_id": rec.org_id,
        "cost_type": rec.cost_type,
        "vendor_slice": rec.vendor_slice,
        "period": rec.period,
        "state": rec.state,
        "amount_usd": rec.amount_usd,
        "method": rec.method,
        "proxy_metric": rec.proxy_metric,
        "proxy_share": rec.proxy_share,
        "blocked_reason": rec.blocked_reason,
        "run_id": run_id,
    }


def upsert_internal_org_cost_facts(
    conn, run_id: Optional[int], records: Sequence[InternalOrgCostFactRecord]
) -> dict:
    """Idempotent upsert, mirroring `app.persistence.cost_fact.
    upsert_cost_facts`'s contract exactly (same xmax=0 insert/update
    accounting) -- does not commit; caller controls the transaction
    boundary."""
    inserted = 0
    updated = 0
    for rec in records:
        sql = _UPSERT_VENDOR_SQL if rec.vendor_slice is not None else _UPSERT_NON_VENDOR_SQL
        with conn.cursor() as cur:
            cur.execute(sql, _params(rec, run_id))
            (was_insert,) = cur.fetchone()
        if was_insert:
            inserted += 1
        else:
            updated += 1
    return {
        "total": len(records),
        "inserted": inserted,
        "updated": updated,
        "computed": sum(1 for r in records if r.state == "computed"),
        "blocked": sum(1 for r in records if r.state == "blocked"),
    }
