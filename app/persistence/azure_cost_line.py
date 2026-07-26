"""AC2 -- idempotent per-period detail writer for `azure_cost_line` (R6, R13).

Table shape lives in `app/db/migrations/0011_azure_cost_line.sql` (AF2's
scope: that migration owns the table shape; this module owns population).
The rows this module writes are `app.compute.azure_infra_cost.AzureLineDetail`
(AC1's per-resource output, one per priced/excluded Azure line for a period)
-- this module does no classification/aggregation of its own, it only
persists what AC1 already computed.

Delete-then-insert per period (plan.md C5), mirroring `upsert_cost_facts`'s
"caller controls the transaction boundary" contract: `replace_period_lines`
never calls `conn.commit()`/`conn.rollback()` itself. That makes a re-run of
the same period idempotent (R13) two ways at once: (a) the row count for a
period never grows across re-runs (delete-then-insert, not upsert-by-key --
there is no natural per-row identity to upsert on, since a resource's
row here just IS this run's snapshot for that period), and (b) a resource
that dropped out of this run's line list (decommissioned, or reclassified
between buckets) leaves no stale row behind, because its whole period was
cleared first.

R11 / ADR-0011 (sole `cost_fact` writer contract): this module never writes
`cost_fact`. It is a distinct auxiliary table, written from
`run_orchestrator` the same documented way `unattributed_llm`/the RK6 note
already are (plan.md C5) -- not a second `cost_fact` writer. See
tests/test_azure_cost_line.py::test_ac3_this_module_never_writes_cost_fact_...
for the grep-based structural proof, and this ticket's completion report for
the same grep run against the whole tree.

DG-AZ-R3 (bucket=NULL audit rows): `AzureLineDetail.bucket` is `Optional[str]`
-- `None` for an R3-excluded (Azure OpenAI / AI-Foundry-Agents) line. This
module passes that value straight through to the `bucket` column untouched;
AF2's migration CHECK (`bucket IS NULL OR bucket IN (...)`) is what makes
persisting `NULL` here legal, so the excluded spend stays queryable/auditable
instead of being silently dropped or forced into a bucket it doesn't belong
in (DG-AZ-R3, sponsor-ratified).
"""
from __future__ import annotations

from datetime import date
from typing import Sequence

from app.compute.azure_infra_cost import AzureLineDetail

_DELETE_SQL = "DELETE FROM azure_cost_line WHERE period = %(period)s"

_INSERT_SQL = """
    INSERT INTO azure_cost_line (
        run_id, period, bucket, resource_name, resource_group, resource_type,
        category, method, amount_usd, note, computed_at
    ) VALUES (
        %(run_id)s, %(period)s, %(bucket)s, %(resource_name)s, %(resource_group)s,
        %(resource_type)s, %(category)s, %(method)s, %(amount_usd)s, %(note)s, now()
    )
"""


def _params(run_id: int, period: date, line: AzureLineDetail) -> dict:
    return {
        "run_id": run_id,
        "period": period,
        "bucket": line.bucket,  # None for an R3-excluded line -- DG-AZ-R3
        "resource_name": line.resource_name,
        "resource_group": line.resource_group,
        "resource_type": line.resource_type,
        "category": line.category,
        "method": line.method,
        "amount_usd": line.amount_usd,
        "note": line.note,
    }


def replace_period_lines(
    conn, run_id: int, period: date, lines: Sequence[AzureLineDetail]
) -> dict:
    """Delete `period`'s existing `azure_cost_line` rows, then insert
    `lines` (this run's full `AzureLineDetail` list for that period,
    including R3-excluded lines with `bucket=None`).

    Does not commit -- the caller (AC4's orchestrator wiring) controls the
    transaction boundary, exactly like `app.persistence.cost_fact.
    upsert_cost_facts`. On any exception the caller is expected to
    `conn.rollback()` the whole transaction (this delete + these inserts
    together), never leaving the period half-cleared.

    Returns a small stats dict (`deleted`, `inserted`) for observability --
    not required by any acceptance criterion, but cheap and matches the
    convention `upsert_cost_facts` already established of returning
    concrete, queryable evidence rather than nothing.
    """
    with conn.cursor() as cur:
        cur.execute(_DELETE_SQL, {"period": period})
        deleted = cur.rowcount
        for line in lines:
            cur.execute(_INSERT_SQL, _params(run_id, period, line))
    return {"deleted": deleted, "inserted": len(lines)}
