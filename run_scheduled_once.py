#!/usr/bin/env python3
"""One-shot manual production sweep: `RecomputeScheduler._run_scheduled()`.

################################################################################
# SPONSOR-ONLY. DO NOT RUN THIS FROM A SUBAGENT OR CI JOB.
#
# This script opens a REAL, LIVE connection to Sonic PRODUCTION (read-only)
# via SONIC_DATABASE_URL / SONIC_DATABASE_REPLICA_URL, and WRITES real rows
# into this app's own production `cost_fact` table via APP_DATABASE_URL.
# It is the honest, one-time trigger that produces the first real
# `vendor_usage` (Parallel.ai + E2B) and `vendor_saas` (fathom/notion/
# hubspot/customer_io) rows from specs/001-004, now that specs 001-004 are
# fully merged and QA-verified.
#
# Per specs/004-gap-vendor-cost-sources/tasks.md's closing section ("Final
# manual step (sponsor only -- NOT a developer/qa ticket)"): the sponsor
# must run this personally. No backend-developer, qa-engineer, or other
# automated actor should ever invoke this script or call
# `build_production_scheduler()._run_scheduled()` directly.
#
# PREREQUISITE -- Customer.io manual bill total:
#   The `customer_io` vendor_saas slice is manual-bill-gated (ADR-0038). If
#   no manual_bill_total row exists yet for the target month, this run will
#   come back with `customer_io` BLOCKED (reason: no manual total entered).
#   That is the correct, honest "no bill entered yet" behavior -- NOT an
#   error. Enter it first with the real CLI, e.g.:
#
#     python -m app.cli.manual_bill_total \\
#         --cost-type vendor_saas --vendor-slice customer_io \\
#         --period 2026-07 --amount-usd 1234.56 \\
#         --entered-by "you@example.com" \\
#         --source "Customer.io invoice INV-2026-07.pdf"
#
#   (See `app/cli/manual_bill_total.py` for the authoritative flag list --
#   VENDOR_SLICES there already includes "customer_io".)
################################################################################

This script does exactly, and only, what a normal scheduled tick does:

    scheduler = build_production_scheduler()   # app/web/refresh.py
    outcome = scheduler._run_scheduled()        # worker/scheduler.py

`_run_scheduled()` takes NO period argument -- it resolves its own two
windows internally (`sweep_days()` for the daily/`vendor_usage` half,
`sweep_periods()` for the monthly/`vendor_saas` half, both defined in
`worker/scheduler.py`), exactly as the real unattended ~6h cadence would.
This script does not invent, override, or narrow that period selection in
any way -- there is deliberately no `--period` flag here, because inventing
one would be a NEW period-selection path the real scheduled tick doesn't
have (see worker/scheduler.py::RecomputeScheduler._run_scheduled and
::sweep_days/::sweep_periods for the authoritative logic this mirrors).

`categories=None` is never passed/needed here either: `build_production_
scheduler()` already wires `daily_produce_records_factory` (restricted to
`orchestrator.DAILY_CATEGORIES`, which already includes `"vendor_usage"`)
and `monthly_produce_records_factory` (restricted to `{"vendor_saas"}`,
whose `CATEGORY_SLICES` entry already includes `"customer_io"`) -- see
`app/compute/orchestrator.py`. Specs 001-004 are merged, so this script
needs no code change to pick up all five `vendor_saas` slices (fathom,
notion, hubspot, customer_io) and both `vendor_usage` slices (parallel_ai,
e2b); it is a thin, unmodified pass-through to the real production wiring.

Usage:
    python run_scheduled_once.py

Preconditions:
  - SONIC_DATABASE_URL (or SONIC_DATABASE_REPLICA_URL) set in the real
    environment or in a repo-root `.env` -- the real Sonic production
    read-only credential (not a dev/test host).
  - APP_DATABASE_URL set the same way -- this app's own production
    datastore, migrations already applied (specs 001-004's migrations,
    including 0015).
  - Fathom/Notion/Anthropic/OpenAI/Langfuse credentials configured the same
    way as any other production run of this app (a missing one just means
    that one vendor's slice BLOCKS with a real reason -- R13 isolation --
    not that this script fails outright).
  - The Customer.io manual bill total for the target month already entered
    (see the banner above) -- otherwise `customer_io` blocks, honestly.
"""
from __future__ import annotations

import sys


def _require_env(name: str) -> None:
    """Fails loudly (before anything touches Sonic or the app DB) if a
    required credential env var is missing from both the real environment
    and `.env`. Mirrors `worker.config.load_dotenv`'s own
    "env vars win, .env is a local-dev convenience" precedence -- this
    check runs AFTER `load_dotenv()` has already had a chance to populate
    `os.environ`, so it is checking the same effective value the rest of
    the app would see.
    """
    import os

    if not os.environ.get(name, "").strip():
        print(
            f"error: {name} is not set (checked process environment and repo-root .env). "
            "This script requires the REAL production credential -- refusing to guess or "
            "silently proceed. See this script's own module docstring for what is required.",
            file=sys.stderr,
        )
        sys.exit(2)


def _print_banner() -> None:
    print("=" * 78)
    print("SPONSOR-ONLY ONE-SHOT PRODUCTION SWEEP")
    print("This will connect to REAL Sonic production (read-only) and WRITE real")
    print("rows into this app's real cost_fact table. Must be run personally by")
    print("the sponsor -- never by an automated agent.")
    print("If the Customer.io manual bill total has not been entered for the")
    print("target month yet, the customer_io slice will come back BLOCKED -- that")
    print("is the correct, honest behavior, not an error. See this script's module")
    print("docstring for the exact `python -m app.cli.manual_bill_total ...` command.")
    print("=" * 78)


def _summarize_sweep(label: str, sweep) -> None:
    """Human-readable summary of one `SweepOutcome` (`worker/scheduler.py`)
    -- printed so the sponsor can eyeball success/failure without reading
    logs, per this script's own requirement."""
    print(f"\n--- {label} sweep: status={sweep.status} ---")
    if not sweep.periods:
        print("  (no periods attempted)")
        return
    for period_outcome in sweep.periods:
        stats = period_outcome.run_result.stats if period_outcome.run_result else {}
        computed = stats.get("computed")
        blocked = stats.get("blocked")
        total = stats.get("total")
        inserted = stats.get("inserted")
        updated = stats.get("updated")
        line = (
            f"  period={period_outcome.period.isoformat()} "
            f"status={period_outcome.status} "
            f"total={total} computed={computed} blocked={blocked} "
            f"inserted={inserted} updated={updated}"
        )
        if period_outcome.error:
            line += f" ERROR={period_outcome.error!r}"
        print(line)


def main() -> int:
    _print_banner()

    from worker.config import load_dotenv

    load_dotenv()
    _require_env("SONIC_DATABASE_URL")
    _require_env("APP_DATABASE_URL")

    from app.web.refresh import build_production_scheduler

    print("\nConstructing production scheduler via build_production_scheduler() ...")
    scheduler = build_production_scheduler()

    print("Running scheduler._run_scheduled() -- the real dual-cadence tick ...")
    print("(daily sweep first: llm/infra_storage/infra_shared/data_pipeline/vendor_usage;")
    print(" then monthly sweep: vendor_saas [fathom/notion/hubspot/customer_io])\n")
    outcome = scheduler._run_scheduled()

    _summarize_sweep("DAILY (vendor_usage + llm/infra_storage/infra_shared/data_pipeline)", outcome.daily)
    _summarize_sweep("MONTHLY (vendor_saas incl. customer_io)", outcome.monthly)

    overall_ok = outcome.daily.status in ("completed",) and outcome.monthly.status in ("completed",)
    print("\n" + "=" * 78)
    if outcome.daily.status == "skipped_concurrent" and outcome.monthly.status == "skipped_concurrent":
        print("RESULT: skipped_concurrent -- another run/sweep held the recompute lock. "
              "Nothing was attempted. Re-run this script once that run finishes.")
    elif overall_ok:
        print("RESULT: both sweeps completed cleanly. See per-period stats above; any "
              "'blocked' counts there (e.g. customer_io before its manual bill total is "
              "entered) are real, honest blocks, not errors.")
    else:
        print("RESULT: at least one sweep did NOT complete cleanly "
              f"(daily={outcome.daily.status}, monthly={outcome.monthly.status}). "
              "Inspect the per-period lines above for status/ERROR detail.")
    print("=" * 78)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
