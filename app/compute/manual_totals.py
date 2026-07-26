"""Compute-layer read of manual_bill_total (T14 AC2).

R6 / plan.md I5: storage, shared-infra, data-pipeline, and each vendor/SaaS
slice are gated on a manually supplied monthly total. This module is the
single decision point future orchestrator cells (T9-T12) call to resolve
that gate: presence of a manual_bill_total row -- not its value, and never a
substituted default -- decides Computed vs Blocked.

Hard rule enforced here: a legitimately entered $0.00 total is Computed
(present, zero), and a missing row is Blocked (absent). Those must never be
conflated. In particular, callers must never do `if total:` (falsy on
Decimal('0.00')) -- always check `is None`.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Optional, Tuple

VALID_COST_TYPES = ("infra_storage", "infra_shared", "data_pipeline", "vendor_saas")
VALID_VENDOR_SLICES = ("fathom", "notion", "hubspot", "customer_io")


@dataclass(frozen=True)
class ManualBillTotal:
    cost_type: str
    vendor_slice: Optional[str]
    period: date
    amount_usd: Decimal
    entered_by: str
    entered_at: object
    source: str


def fetch_manual_bill_total(
    conn, cost_type: str, vendor_slice: Optional[str], period: date
) -> Optional[ManualBillTotal]:
    """Return the manual_bill_total row for (cost_type, vendor_slice, period).

    Returns None -- never a stub, never 0 -- when no row exists. This is the
    ONLY signal this module produces for "absent"; callers decide Blocked
    from `is None`, never from the truthiness of any returned value.
    """
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT cost_type, vendor_slice, period, amount_usd, entered_by, entered_at, source
            FROM manual_bill_total
            WHERE cost_type = %s
              AND vendor_slice IS NOT DISTINCT FROM %s
              AND period = %s
            """,
            (cost_type, vendor_slice, period),
        )
        row = cur.fetchone()
    if row is None:
        return None
    return ManualBillTotal(*row)


def resolve_category_total(
    conn, cost_type: str, vendor_slice: Optional[str], period: date
) -> Tuple[str, object]:
    """Resolve the Computed-or-Blocked outcome for a manual-total-gated cell.

    Returns:
        ("computed", amount_usd: Decimal)  -- row present, amount_usd may be
            0.00 and is still Computed.
        ("blocked", reason: str)           -- no row for this
            (cost_type, vendor_slice, period); reason names exactly what's
            missing (R9 gaps-view requirement, mirrored here so callers
            don't have to re-derive the message).

    This function makes the decision from presence/absence of the row alone
    -- it never inspects or defaults on amount_usd to decide the outcome.
    """
    total = fetch_manual_bill_total(conn, cost_type, vendor_slice, period)
    if total is None:
        slice_note = f" ({vendor_slice})" if vendor_slice else ""
        return (
            "blocked",
            f"no manual_bill_total entered for {cost_type}{slice_note} / {period.isoformat()}",
        )
    return ("computed", total.amount_usd)
