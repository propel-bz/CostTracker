#!/usr/bin/env python3
"""T29 -- SC2 coverage verification CLI.

Runs `app.verification.sc2_coverage.run_sc2_coverage_query` for one period
against the app-owned datastore and prints a pass/fail report covering:
  AC1: every (in-scope org x cost_type x vendor_slice) cell for the period
       is Computed or Blocked exactly once -- zero missing, zero duplicated,
       zero unexpected, zero non-computed/blocked state, zero silent $0.00.
  AC2: the two R5-excluded orgs (resolved by DOMAIN per ADR-0027/C1, never a
       hardcoded numeric id -- see sc2_coverage.py's V1 AC4 fix note) have
       zero rows for the period.

Exits 0 iff both pass; exits 1 otherwise, printing every violation found.

Per T29 AC3 / constitution rule 3 ("no actor marks its own work as
verified"): this script is the tool qa-engineer runs independently. The
developer implementing T29 does not run this against a real grid and
declare it passed -- see app/verification/sc2_coverage.py's module
docstring for why no real current-period grid exists to run this against
yet (T2/T10/T11 unresolved; no APP_DATABASE_URL configured; no source
credentials configured).

Usage:
    python -m app.cli.sc2_coverage_check --period 2026-07-01 [--dsn APP_DATABASE_URL]

In-scope org IDs are resolved live from Sonic the same way C1/T4 does
(`sonic.organisation WHERE active` minus the two R5-excluded orgs, matched
by domain -- ADR-0027) -- never hardcoded, so this check can never silently
drift from the real active-org list, and correctly derives AC2's R5 signal
on any environment, not just production.
"""
from __future__ import annotations

import argparse
import sys
from datetime import date, datetime

from app.db.connection import get_connection
from app.verification.org_warehouse_verification import SonicOrg, in_scope_orgs
from app.verification.sc2_coverage import run_sc2_coverage_query
from worker.db.sonic import sonic_connection


def fetch_in_scope_org_ids() -> list:
    with sonic_connection() as sonic_conn, sonic_conn.cursor() as cur:
        cur.execute("SELECT id, domain, name, active FROM sonic.organisation ORDER BY id")
        all_orgs = [SonicOrg(org_id=r[0], domain=r[1], name=r[2], active=r[3]) for r in cur.fetchall()]
    return [o.org_id for o in in_scope_orgs(all_orgs)]


def _parse_period(raw: str) -> date:
    d = datetime.strptime(raw, "%Y-%m-%d").date()
    if d != d.replace(day=1):
        raise argparse.ArgumentTypeError(f"period must be a month start (ADR-0003), got {raw}")
    return d


def run(period: date, dsn: str | None) -> int:
    in_scope_org_ids = fetch_in_scope_org_ids()
    conn = get_connection(dsn)
    try:
        report = run_sc2_coverage_query(conn, in_scope_org_ids=in_scope_org_ids, period=period)
    finally:
        conn.close()

    print(report.summary())
    return 0 if report.passed else 1


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--period", type=_parse_period, required=True, help="Month start, e.g. 2026-07-01")
    parser.add_argument("--dsn", default=None, help="Override APP_DATABASE_URL for this run.")
    args = parser.parse_args(argv)
    return run(args.period, args.dsn)


if __name__ == "__main__":
    sys.exit(main())
