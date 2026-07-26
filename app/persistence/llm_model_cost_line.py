"""BC5 -- idempotent per-(period, vendor, model) `llm_model_cost_line` writer
(R15, R16, R17, R19; plan.md Data Model Changes item 5; ADR-0033 SS2).

Table shape lives in `app/db/migrations/0012_daily_grain_and_llm_vendor_model.sql`
(BF2's scope: that migration owns the table shape; this module owns
population), mirroring the `azure_cost_line` precedent (ADR-0030) both in
schema shape and in this module's own write pattern -- see
`app/persistence/azure_cost_line.py::replace_period_lines`, which this
module's `replace_period_vendor_lines` closely follows.

Delete-then-insert per (period, vendor) (plan.md Data Model Changes item 5;
ADR-0033 SS2), mirroring `upsert_cost_facts`'s "caller controls the
transaction boundary" contract: `replace_period_vendor_lines` never calls
`conn.commit()`/`conn.rollback()` itself. That makes a re-run of the same
(period, vendor) idempotent (R3) two ways at once: (a) the row count for a
(period, vendor) never grows across re-runs (delete-then-insert, not
upsert-by-key -- there is no natural per-row identity to upsert on, since a
model's row here just IS this run's snapshot of that vendor's per-model
breakdown for that day), and (b) a model that dropped out of this run's
`by_model` list (e.g. no spend that day) leaves no stale row behind, because
the whole (period, vendor) pair was cleared first.

The DELETE is scoped to BOTH `period` AND `vendor` -- unlike
`azure_cost_line`'s single-dimension `period` scope -- because this table is
keyed per (period, vendor, model) (ADR-0033 SS2): a single call only ever
represents one vendor's model breakdown for one day, and must never touch
the other vendor's rows for that same day (each vendor's real-total ×
per-model breakdown is computed/blocked independently, R12/R13 -- clearing
the wrong vendor's rows on a re-run would be exactly the cross-vendor
contamination R12's independent-blocking guarantee forbids).

R19 / ADR-0011 (sole `cost_fact` writer contract): this module never writes
`cost_fact`. It is a distinct auxiliary detail table, written from
`run_orchestrator` the same documented way `unattributed_llm`/`azure_cost_line`
already are (plan.md C6/C10) -- not a second `cost_fact` writer. See
tests/test_llm_model_cost_line.py::
test_bc5_insert_into_cost_fact_resolves_to_exactly_one_production_module for
the whole-tree grep-based structural proof mirroring
tests/test_azure_cost_line.py's own equivalent check.

`LLMModelCostLine` (below) is this module's own input dataclass -- BC5 has
no dependency on BC1-BC4 (tasks.md), and the compute-layer producers that
will eventually build these lines (C3 `app/compute/anthropic_cost.py`, C4
`app/compute/openai_cost.py`) do not exist yet, so there is no upstream
compute dataclass to import (contra `azure_cost_line.py`, which imports
`AzureLineDetail` from the already-existing `app.compute.azure_infra_cost`).
Defining the row shape here keeps this module independently testable/usable
now; a future compute module may construct these directly or via its own
adapter shape without changing this module's contract. `vendor` is
deliberately NOT a field on `LLMModelCostLine` -- it is supplied once, at the
`replace_period_vendor_lines` call-site level (every line in a single call
belongs to that one call's vendor, matching the function's delete scope);
duplicating it per-line would let a batch silently mix vendors with no
compile-time signal.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Optional, Sequence

# Mirrors the DB CHECK constraints `llm_model_cost_line_vendor_check` /
# `llm_model_cost_line_method_check` (0012_daily_grain_and_llm_vendor_model.sql)
# as a first line of defense in Python -- same discipline `records.py`
# documents for `cost_fact`'s own CHECKs.
VALID_VENDORS = ("openai", "anthropic")

# AC3: distinguishes Anthropic's high-confidence per-model split
# ('admin_api_model', R15, from `aggregate_by_model`) from OpenAI's
# best-effort line-item split ('admin_api_lineitem_besteffort', R16, from
# verbatim line-item text) so a later ticket (BW3) can render the confidence
# difference honestly, never presenting the two as equal.
VALID_METHODS = ("admin_api_model", "admin_api_lineitem_besteffort")


class LLMModelCostLineValidationError(ValueError):
    pass


@dataclass(frozen=True)
class LLMModelCostLine:
    """One per-model breakdown line for a given (period, vendor) pair (R15/R16).

    `amount_usd` is this model's slice of that vendor's real Admin API total
    for the day; `SUM(lines) == that vendor's cost_fact slice total for the
    day == the vendor's real Admin total` is the R17 reconciliation invariant
    the caller (BC6) is responsible for holding, not this module.
    """

    model: str
    amount_usd: Decimal
    method: str
    note: str = ""

    def __post_init__(self) -> None:
        if self.method not in VALID_METHODS:
            raise LLMModelCostLineValidationError(
                f"invalid method: {self.method!r}, must be one of {VALID_METHODS}"
            )


_DELETE_SQL = "DELETE FROM llm_model_cost_line WHERE period = %(period)s AND vendor = %(vendor)s"

_INSERT_SQL = """
    INSERT INTO llm_model_cost_line (
        run_id, period, vendor, model, amount_usd, method, note, computed_at
    ) VALUES (
        %(run_id)s, %(period)s, %(vendor)s, %(model)s, %(amount_usd)s, %(method)s, %(note)s, now()
    )
"""


def _params(run_id: Optional[int], period: date, vendor: str, line: LLMModelCostLine) -> dict:
    return {
        "run_id": run_id,
        "period": period,
        "vendor": vendor,
        "model": line.model,
        "amount_usd": line.amount_usd,
        "method": line.method,
        "note": line.note,
    }


def replace_period_vendor_lines(
    conn,
    run_id: Optional[int],
    period: date,
    vendor: str,
    lines: Sequence[LLMModelCostLine],
) -> dict:
    """Delete `(period, vendor)`'s existing `llm_model_cost_line` rows, then
    insert `lines` (this run's full per-model breakdown for that vendor/day).

    Does not commit -- the caller (BC6's orchestrator wiring) controls the
    transaction boundary, exactly like `app.persistence.cost_fact.
    upsert_cost_facts` and `app.persistence.azure_cost_line.
    replace_period_lines`. On any exception the caller is expected to
    `conn.rollback()` the whole transaction (this delete + these inserts
    together), never leaving the (period, vendor) pair half-cleared.

    Never writes `cost_fact` (R19/ADR-0011) -- see this module's own
    docstring and tests/test_llm_model_cost_line.py for the structural proof.

    Returns a small stats dict (`deleted`, `inserted`) for observability --
    matching `replace_period_lines`'s own convention of returning concrete,
    queryable evidence rather than nothing.
    """
    if vendor not in VALID_VENDORS:
        raise LLMModelCostLineValidationError(
            f"invalid vendor: {vendor!r}, must be one of {VALID_VENDORS}"
        )
    with conn.cursor() as cur:
        cur.execute(_DELETE_SQL, {"period": period, "vendor": vendor})
        deleted = cur.rowcount
        for line in lines:
            cur.execute(_INSERT_SQL, _params(run_id, period, vendor, line))
    return {"deleted": deleted, "inserted": len(lines)}
