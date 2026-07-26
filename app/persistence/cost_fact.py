"""Idempotent upsert of CostFactRecord batches into cost_fact (T15 AC1, AC2).

Upserts on the effective UNIQUE(org_id, cost_type, vendor_slice, period) key,
implemented as two partial unique indexes in
app/db/migrations/0003_cost_fact.sql (a plain multi-column UNIQUE cannot be
used here because vendor_slice is nullable and Postgres treats NULL <> NULL
for uniqueness purposes -- see that migration's header for why, and
app/db/migrations/0001_manual_bill_total.sql for the same pattern already
established by T14).

Running the same batch for the same period twice does not grow cost_fact's
row count for that period (R3/T15 AC1); a changed record for an existing key
(e.g. a Blocked cell flipping to Computed once a manual total arrives)
updates the existing row in place, never inserting a duplicate (T15 AC2).
"""
from __future__ import annotations

from typing import Sequence

from app.persistence.records import CostFactRecord

_COLUMNS_SQL = """
    org_id, cost_type, vendor_slice, period, state, amount_usd,
    method, proxy_metric, proxy_share, blocked_reason, pool_degraded,
    run_id, computed_at
"""

_VALUES_SQL = """
    %(org_id)s, %(cost_type)s, %(vendor_slice)s, %(period)s, %(state)s, %(amount_usd)s,
    %(method)s, %(proxy_metric)s, %(proxy_share)s, %(blocked_reason)s, %(pool_degraded)s,
    %(run_id)s, now()
"""

_DO_UPDATE_SQL = """
    state = EXCLUDED.state,
    amount_usd = EXCLUDED.amount_usd,
    method = EXCLUDED.method,
    proxy_metric = EXCLUDED.proxy_metric,
    proxy_share = EXCLUDED.proxy_share,
    blocked_reason = EXCLUDED.blocked_reason,
    pool_degraded = EXCLUDED.pool_degraded,
    run_id = EXCLUDED.run_id,
    computed_at = now()
"""

_UPSERT_VENDOR_SQL = f"""
    INSERT INTO cost_fact ({_COLUMNS_SQL}) VALUES ({_VALUES_SQL})
    ON CONFLICT (org_id, cost_type, vendor_slice, period) WHERE vendor_slice IS NOT NULL
    DO UPDATE SET {_DO_UPDATE_SQL}
    RETURNING (xmax = 0) AS inserted
"""

_UPSERT_NON_VENDOR_SQL = f"""
    INSERT INTO cost_fact ({_COLUMNS_SQL}) VALUES ({_VALUES_SQL})
    ON CONFLICT (org_id, cost_type, period) WHERE vendor_slice IS NULL
    DO UPDATE SET {_DO_UPDATE_SQL}
    RETURNING (xmax = 0) AS inserted
"""


def _params(rec: CostFactRecord, run_id: int) -> dict:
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
        "pool_degraded": rec.pool_degraded,
        "run_id": run_id,
    }


def upsert_cost_facts(conn, run_id: int, records: Sequence[CostFactRecord]) -> dict:
    """Upsert one run's batch of CostFactRecord. Returns a stats dict.

    Does not commit -- the caller controls the transaction boundary (see
    app.persistence.job_run.run_job, which wraps this together with job_run
    lifecycle recording).

    `inserted`/`updated` in the returned stats come straight from Postgres's
    `xmax = 0` upsert marker (true only for an actual INSERT), so they are
    concrete, queryable evidence of idempotency rather than a guess: running
    an identical batch a second time reports inserted=0 for every row.
    """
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
