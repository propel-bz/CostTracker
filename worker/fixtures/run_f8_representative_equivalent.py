#!/usr/bin/env python3
"""F8 AC2 -- end-to-end proof that a non-`llm` category actually Computes
through the real compute/persistence pipeline against the representative-
equivalent Fathom/Notion fixture server.

This is a standing verification/evidence-gathering tool for F8's own AC2
(devops-owned, per AC5), NOT a production entry point -- there is no
scheduler (C8, not started) or CLI wiring `app.compute.orchestrator
.run_orchestrator` to `app.persistence.job_run.run_job` anywhere else in this
repository yet. This script does exactly what that future wiring will do,
using every real, already-shipped, independently-tested piece:

  - `sonic_source_adapters.SonicDB` -- real, live read-only connection to the
    Sonic dev host (F2/ADR-0024), for the org list, sonic.client_meetings,
    and sonic.client_notion reads.
  - `sonic_source_adapters.FathomSource` / `NotionSource` -- real adapter
    classes, unmodified except for F8's new `base_url` override, pointed (via
    FATHOM_API_KEY/FATHOM_API_BASE_URL/NOTION_API_KEY/NOTION_API_BASE_URL in
    .env) at the local representative-equivalent fixture server
    (`mock_vendor_server.py`) instead of the real vendor hosts.
  - `app.compute.org_scope.resolve_in_scope_org_ids` -- real C1 in-scope org
    resolution (R5 exclusion by domain, ADR-0027).
  - `app.compute.orchestrator.run_orchestrator` -- the real C6 orchestrator,
    wiring all five real category producers (including `vendor_saas`).
  - `app.persistence.job_run.run_job` -- the real C7 sole-writer persistence
    path (`job_run` lifecycle + `cost_fact` upsert).

Nothing here writes a cost_fact row, an amount, or a word count directly --
every number that ends up in `cost_fact` was computed by the real pipeline
from what the fixture server returned over real HTTP calls the real adapter
classes made.

Usage:
    python -m worker.fixtures.run_f8_representative_equivalent --period 2026-07
    python -m worker.fixtures.run_f8_representative_equivalent --period 2026-06

Preconditions (see worker/DEPLOYMENT.md "F8 AC2"):
  - worker/fixtures/mock_vendor_server.py running on the host:port named by
    FATHOM_API_BASE_URL/NOTION_API_BASE_URL in .env (default 127.0.0.1:8899).
  - APP_DATABASE_URL reachable with F1's migrations applied.
  - SONIC_DATABASE_URL reachable (real dev-host credential, F2/ADR-0024).
  - manual_bill_total seeded for the target period (F5 CLI;
    app.compute.manual_totals.resolve_category_total gates each cell).
"""
from __future__ import annotations

import argparse
import sys
from datetime import date, datetime

import psycopg2

from worker.config import load_dotenv


def _parse_period(value: str) -> date:
    return datetime.strptime(value, "%Y-%m").date().replace(day=1)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--period", required=True, help="YYYY-MM")
    parser.add_argument(
        "--triggered-by", default="f8-representative-equivalent-verification"
    )
    args = parser.parse_args(argv)
    period = _parse_period(args.period)

    load_dotenv()
    import os

    from app.compute.org_scope import resolve_in_scope_org_ids
    from app.compute.orchestrator import run_orchestrator
    from app.persistence.job_run import run_job
    from sonic_source_adapters import FathomSource, MissingCredentialError, NotionSource, SonicDB

    app_dsn = os.environ.get("APP_DATABASE_URL")
    if not app_dsn:
        print("error: APP_DATABASE_URL not set", file=sys.stderr)
        return 2

    sonic_db = SonicDB()
    print(f"[1/5] Connected to Sonic dev host (F2/ADR-0024, read-only).")

    in_scope_org_ids = resolve_in_scope_org_ids(sonic_db)
    print(f"[2/5] Resolved {len(in_scope_org_ids)} in-scope org(s) (C1, R5-excluded orgs removed).")

    fathom_key = os.environ.get("FATHOM_API_KEY", "")
    notion_key = os.environ.get("NOTION_API_KEY", "")
    try:
        fathom_source = FathomSource(fathom_key)
        notion_source = NotionSource(notion_key)
    except MissingCredentialError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print(
        f"[3/5] FathomSource base_url={fathom_source.base_url!r} "
        f"NotionSource base_url={notion_source.base_url!r} "
        "(representative-equivalent fixture server, F8 AC2)."
    )

    conn = psycopg2.connect(app_dsn)
    try:
        print(f"[4/5] Running orchestrator + job_run persistence for period={period.isoformat()} ...")
        result = run_job(
            conn,
            trigger="manual",
            triggered_by=args.triggered_by,
            period=period,
            # BC6 (specs/003-daily-granularity-and-llm-vendor-split/tasks.md):
            # `run_orchestrator`'s `langfuse=` parameter was removed (BC4
            # rewrote `compute_llm_cost_facts`'s signature entirely). This
            # script carries forward the exact same "llm Blocks honestly, no
            # live LLM credential wired here" limitation it already documented
            # under the old parameter -- simply omitting `anthropic_provider`/
            # `openai_provider`/`langfuse_vendor_share` achieves the identical
            # observable effect (every llm vendor slice Blocks with a real,
            # honest "not configured for this run" reason) as the old
            # `langfuse=None` did, via the new per-vendor R12 isolation path.
            produce_records=lambda p, run_id: run_orchestrator(
                in_scope_org_ids=in_scope_org_ids,
                period=p,
                run_id=run_id,
                conn=conn,
                sonic_db=sonic_db,
                fathom_source=fathom_source,
                notion_source=notion_source,
            ).records,
        )
        print(f"[5/5] run_job result: run_id={result.run_id} status={result.status} stats={result.stats}")

        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT vendor_slice, state, count(*), COALESCE(SUM(amount_usd), 0)
                FROM cost_fact
                WHERE run_id = %(run_id)s AND cost_type = 'vendor_saas'
                GROUP BY vendor_slice, state
                ORDER BY vendor_slice, state
                """,
                {"run_id": result.run_id},
            )
            print("\nvendor_saas rows written by this run, by (vendor_slice, state):")
            for vendor_slice, state, n, total in cur.fetchall():
                print(f"  {vendor_slice:8s} {state:9s} count={n:4d} sum(amount_usd)={total}")

            cur.execute(
                """
                SELECT org_id, vendor_slice, amount_usd, proxy_share, method
                FROM cost_fact
                WHERE run_id = %(run_id)s AND cost_type = 'vendor_saas'
                  AND state = 'computed' AND vendor_slice IN ('fathom', 'notion')
                ORDER BY vendor_slice, amount_usd DESC NULLS LAST
                LIMIT 10
                """,
                {"run_id": result.run_id},
            )
            print("\nsample computed fathom/notion rows (top 10 by amount):")
            for org_id, vendor_slice, amount_usd, proxy_share, method in cur.fetchall():
                print(f"  org={org_id:>8} slice={vendor_slice:7s} amount_usd={amount_usd} proxy_share={proxy_share} method={method}")
    finally:
        conn.close()
        sonic_db.close()

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
