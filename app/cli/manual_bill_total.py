#!/usr/bin/env python3
"""Offline entry path for manual_bill_total (T14 AC1).

This is the ONLY sanctioned way to write manual_bill_total besides the
documented direct-insert SQL procedure in app/db/README.md. Per R6 / plan.md
Integration Point I5 ("Entered by finops via an offline path ... not
collected by the dashboard"), this script is a standalone CLI, never
imported by, wired into, or reachable from any web route (T14 AC3 -- see
tests/test_no_dashboard_manual_total_route.py, which fails if that ever
changes).

Usage:
    python -m app.cli.manual_bill_total \\
        --cost-type infra_storage \\
        --period 2026-07 \\
        --amount-usd 4200.00 \\
        --entered-by "finops@example.com" \\
        --source "Azure invoice INV-2026-07-storage.pdf"

    python -m app.cli.manual_bill_total \\
        --cost-type vendor_saas --vendor-slice hubspot \\
        --period 2026-07 --amount-usd 890.00 \\
        --entered-by "finops@example.com" \\
        --source "HubSpot invoice #4471"

Re-running with the same (cost_type, vendor_slice, period) UPDATES the
existing row in place (idempotent re-entry / correction), matching the
upsert discipline the rest of this app uses (plan.md C4). entered_at and
entered_by always reflect the most recent write.
"""
from __future__ import annotations

import argparse
import sys
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Optional

from app.db.connection import get_connection

COST_TYPES = ("infra_storage", "infra_shared", "data_pipeline", "vendor_saas")
VENDOR_SLICES = ("fathom", "notion", "hubspot", "customer_io")


class ManualBillTotalInputError(ValueError):
    pass


def _parse_period(value: str) -> date:
    """Accepts YYYY-MM or YYYY-MM-DD; always stored as the first of the month (ADR-0003)."""
    for fmt in ("%Y-%m", "%Y-%m-%d"):
        try:
            parsed = datetime.strptime(value, fmt).date()
            return parsed.replace(day=1)
        except ValueError:
            continue
    raise ManualBillTotalInputError(f"--period must be YYYY-MM or YYYY-MM-DD, got {value!r}")


def validate_args(cost_type: str, vendor_slice: Optional[str], amount_usd: str) -> Decimal:
    if cost_type not in COST_TYPES:
        raise ManualBillTotalInputError(
            f"--cost-type must be one of {COST_TYPES}, got {cost_type!r}"
        )
    if cost_type == "vendor_saas" and vendor_slice not in VENDOR_SLICES:
        raise ManualBillTotalInputError(
            f"--cost-type vendor_saas requires --vendor-slice in {VENDOR_SLICES}"
        )
    if cost_type != "vendor_saas" and vendor_slice is not None:
        raise ManualBillTotalInputError(
            f"--vendor-slice is only valid with --cost-type vendor_saas (cost_type={cost_type!r})"
        )
    try:
        amount = Decimal(amount_usd)
    except InvalidOperation as exc:
        raise ManualBillTotalInputError(f"--amount-usd must be a decimal number, got {amount_usd!r}") from exc
    return amount


def upsert_manual_bill_total(
    conn,
    *,
    cost_type: str,
    vendor_slice: Optional[str],
    period: date,
    amount_usd: Decimal,
    entered_by: str,
    source: str,
) -> None:
    """Insert or update a manual_bill_total row.

    entered_at is always set to now() by the database on every write
    (insert or update), so it always reflects the most recent offline entry.
    """
    if vendor_slice is not None:
        sql = """
            INSERT INTO manual_bill_total
                (cost_type, vendor_slice, period, amount_usd, entered_by, entered_at, source)
            VALUES (%(cost_type)s, %(vendor_slice)s, %(period)s, %(amount_usd)s, %(entered_by)s, now(), %(source)s)
            ON CONFLICT (cost_type, vendor_slice, period) WHERE vendor_slice IS NOT NULL
            DO UPDATE SET
                amount_usd = EXCLUDED.amount_usd,
                entered_by = EXCLUDED.entered_by,
                entered_at = now(),
                source = EXCLUDED.source
        """
    else:
        sql = """
            INSERT INTO manual_bill_total
                (cost_type, vendor_slice, period, amount_usd, entered_by, entered_at, source)
            VALUES (%(cost_type)s, NULL, %(period)s, %(amount_usd)s, %(entered_by)s, now(), %(source)s)
            ON CONFLICT (cost_type, period) WHERE vendor_slice IS NULL
            DO UPDATE SET
                amount_usd = EXCLUDED.amount_usd,
                entered_by = EXCLUDED.entered_by,
                entered_at = now(),
                source = EXCLUDED.source
        """
    with conn.cursor() as cur:
        cur.execute(
            sql,
            {
                "cost_type": cost_type,
                "vendor_slice": vendor_slice,
                "period": period,
                "amount_usd": amount_usd,
                "entered_by": entered_by,
                "source": source,
            },
        )
    conn.commit()


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Offline entry for manual_bill_total (finops-only; never called from the dashboard)."
    )
    parser.add_argument("--cost-type", required=True, choices=COST_TYPES)
    parser.add_argument("--vendor-slice", default=None, choices=VENDOR_SLICES)
    parser.add_argument("--period", required=True, help="YYYY-MM (or YYYY-MM-DD)")
    parser.add_argument("--amount-usd", required=True)
    parser.add_argument("--entered-by", required=True, help="finops identity/email entering this total")
    parser.add_argument("--source", required=True, help="what document/statement this total came from")
    parser.add_argument("--dsn", default=None, help="Override APP_DATABASE_URL for this run")
    return parser


def main(argv=None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    try:
        amount = validate_args(args.cost_type, args.vendor_slice, args.amount_usd)
        period = _parse_period(args.period)
    except ManualBillTotalInputError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    conn = get_connection(args.dsn)
    try:
        upsert_manual_bill_total(
            conn,
            cost_type=args.cost_type,
            vendor_slice=args.vendor_slice,
            period=period,
            amount_usd=amount,
            entered_by=args.entered_by,
            source=args.source,
        )
    finally:
        conn.close()

    slice_note = f"/{args.vendor_slice}" if args.vendor_slice else ""
    print(f"manual_bill_total written: {args.cost_type}{slice_note} {period.isoformat()} = ${amount}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
